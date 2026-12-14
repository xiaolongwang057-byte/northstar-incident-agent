from __future__ import annotations

import asyncio
from pathlib import Path

from agent import investigation
from agent.config import Settings
from agent.model import Completion, Model
from agent.telemetry import Trace
from agent.tool_telemetry import trace_scope


class TracedModel:
    def __init__(self, model: Model, trace: Trace) -> None:
        self._model = model
        self._trace = trace
        self._calls = 0

    @property
    def calls(self) -> int:
        return self._calls

    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        timeout: float,
    ) -> Completion:
        self._calls += 1

        with self._trace.model_span(self._calls) as span:
            try:
                completion = await self._model.complete(
                    messages,
                    timeout=timeout,
                )
            except (TimeoutError, asyncio.CancelledError):
                span.error("model_timeout")
                raise
            except Exception:
                span.error("model_error")
                raise

            try:
                span.usage(completion.usage)
            except (AttributeError, TypeError, ValueError):
                # Invalid telemetry must not change investigation behavior.
                self._trace.telemetry_error = True

            return completion


async def run_traced_investigation(
    model: Model,
    fixture_dir: str | Path,
    *,
    settings: Settings,
    sentry_enabled: bool = False,
    runbook: bool = False,
) -> tuple[investigation.InvestigationResult, dict[str, object]]:
    trace = Trace(
        settings.model,
        mock=settings.mock_llm,
        sentry_enabled=sentry_enabled,
    )

    traced_model = TracedModel(model, trace)

    with trace_scope(trace):
        try:
            result = await investigation.investigate(
                traced_model,
                fixture_dir,
                settings=settings,
                runbook=runbook,
            )
        except asyncio.CancelledError:
            trace.finish("budget_exhausted")
            raise
        except Exception:
            trace.finish("protocol_failed")
            raise

        trace.finish(result.status)

    return result, trace.to_dict()


async def run_traced_fixed_order(
    fixture_dir: str | Path,
    *,
    settings: Settings,
    sentry_enabled: bool = False,
) -> tuple[investigation.FixedOrderResult, dict[str, object]]:
    trace = Trace(
        settings.model,
        mock=settings.mock_llm,
        sentry_enabled=sentry_enabled,
    )

    with trace_scope(trace):
        try:
            result = await investigation.fixed_order(
                fixture_dir,
                settings=settings,
            )
        except asyncio.CancelledError:
            trace.finish("budget_exhausted")
            raise
        except Exception:
            trace.finish("tool_failed")
            raise

        trace.finish(result.status)

    return result, trace.to_dict()
