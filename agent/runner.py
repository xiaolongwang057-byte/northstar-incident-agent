from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx

from agent.config import Settings
from agent.model import (
    FINAL_ACTION,
    FIRST_ACTION,
    SYSTEM_MESSAGE,
    MockModel,
    Model,
    OpenAICompatibleModel,
)
from agent.telemetry import Trace
from agent.tools import Snapshot, inspect_snapshot_health


MAX_TOOL_OUTPUT_CHARS = 4000
MAX_INVALID_ACTIONS = 2
MAX_MODEL_CALLS = 4

Tool = Callable[..., Awaitable[dict[str, object]]]


class BudgetExhausted(Exception):
    pass


class ModelFailed(Exception):
    pass


class ProtocolFailed(Exception):
    pass


class ToolFailed(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Deadline:
    expires_at: float

    @classmethod
    def after(cls, seconds: float) -> Deadline:
        return cls(time.monotonic() + seconds)

    def remaining(self) -> float:
        value = self.expires_at - time.monotonic()
        if value <= 0:
            raise BudgetExhausted
        return value


@dataclass(frozen=True, slots=True)
class RunResult:
    status: str
    evidence_ids: tuple[str, ...]
    model_calls: int
    tool_calls: int

    def to_dict(self) -> dict[str, object]:
        return {
            "status": self.status,
            "evidence_ids": list(self.evidence_ids),
            "model_calls": self.model_calls,
            "tool_calls": self.tool_calls,
        }


@dataclass(slots=True)
class Run:
    result: RunResult
    trace: Trace

    def to_dict(self) -> dict[str, object]:
        return {
            "result": self.result.to_dict(),
            "trace": self.trace.to_dict(),
        }


def _reject_duplicate_keys(
    pairs: list[tuple[str, Any]],
) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _valid_action(content: str, expected: dict[str, object]) -> bool:
    try:
        parsed = json.loads(
            content,
            object_pairs_hook=_reject_duplicate_keys,
        )
    except (ValueError, TypeError, RecursionError):
        return False

    return type(parsed) is dict and parsed == expected


def _validate_tool_output(
    evidence: dict[str, object],
) -> str:
    if not isinstance(evidence, dict):
        raise ToolFailed

    try:
        serialized = json.dumps(
            evidence,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        )
    except (ValueError, TypeError, RecursionError) as exc:
        raise ToolFailed from exc

    if len(serialized) > MAX_TOOL_OUTPUT_CHARS:
        # No truncated evidence is passed to the model in P0.5.
        # Reject instead of silently treating partial data as complete.
        raise ToolFailed

    if evidence.get("incomplete") is not False:
        raise ToolFailed

    if evidence.get("evidence_id") != "snapshot_health":
        raise ToolFailed

    return serialized


async def run_vertical(
    settings: Settings,
    *,
    model: Model | None = None,
    snapshot: Snapshot | None = None,
    tool: Tool = inspect_snapshot_health,
    incident_context: str = "Inspect the synthetic snapshot.",
    sentry_enabled: bool = False,
) -> Run:
    """
    Fixed P0.5 protocol probe, not a general-purpose agent.

    Sentry initialization is owned by the CLI or the embedding caller.
    Only the explicit sentry_enabled switch permits SDK span creation.
    """
    deadline = Deadline.after(settings.deadline_seconds)

    trace = Trace(
        settings.model,
        mock=settings.mock_llm,
        sentry_enabled=sentry_enabled,
    )

    if model is None:
        model = (
            MockModel()
            if settings.mock_llm
            else OpenAICompatibleModel(settings)
        )

    if snapshot is None:
        snapshot = Snapshot()

    model_calls = 0
    tool_calls = 0
    evidence_ids: tuple[str, ...] = ()

    messages = [
        {"role": "system", "content": SYSTEM_MESSAGE},
        {
            "role": "user",
            "content": (
                f"{incident_context}\n"
                "Request the read-only snapshot health tool. "
                "Return this exact JSON action: "
                + json.dumps(FIRST_ACTION, separators=(",", ":"))
            ),
        },
    ]

    async def request_action(expected: dict[str, object]) -> None:
        nonlocal model_calls

        invalid_actions = 0

        while invalid_actions < MAX_INVALID_ACTIONS:
            deadline.remaining()

            if model_calls >= MAX_MODEL_CALLS:
                raise ProtocolFailed

            model_calls += 1

            with trace.model_span(model_calls) as span:
                try:
                    remaining = deadline.remaining()

                    async with asyncio.timeout(remaining):
                        completion = await model.complete(
                            list(messages),
                            timeout=remaining,
                        )

                    deadline.remaining()
                    span.usage(completion.usage)

                except BudgetExhausted:
                    span.error("deadline_exceeded")
                    raise

                except (TimeoutError, httpx.TimeoutException) as exc:
                    span.error("model_timeout")

                    if time.monotonic() >= deadline.expires_at:
                        raise BudgetExhausted from exc

                    raise ModelFailed from exc

                except Exception as exc:
                    span.error("model_error")

                    if time.monotonic() >= deadline.expires_at:
                        raise BudgetExhausted from exc

                    raise ModelFailed from exc

                if _valid_action(completion.content, expected):
                    deadline.remaining()
                    return

                span.error("invalid_action")
                invalid_actions += 1

            deadline.remaining()

            if invalid_actions < MAX_INVALID_ACTIONS:
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "Invalid action. Return only the requested "
                            "JSON object with the exact allowed fields."
                        ),
                    }
                )

        raise ProtocolFailed

    try:
        await request_action(FIRST_ACTION)

        messages.append(
            {
                "role": "assistant",
                "content": json.dumps(
                    FIRST_ACTION,
                    separators=(",", ":"),
                ),
            }
        )

        deadline.remaining()
        tool_calls += 1

        with trace.tool_span() as span:
            try:
                remaining = deadline.remaining()

                async with asyncio.timeout(remaining):
                    evidence = await tool(
                        snapshot,
                        timeout=remaining,
                    )
                    tool_output = _validate_tool_output(evidence)

                deadline.remaining()

            except BudgetExhausted:
                span.error("deadline_exceeded")
                raise

            except TimeoutError as exc:
                span.error("tool_timeout")

                if time.monotonic() >= deadline.expires_at:
                    raise BudgetExhausted from exc

                raise ToolFailed from exc

            except Exception as exc:
                span.error("tool_error")

                if time.monotonic() >= deadline.expires_at:
                    raise BudgetExhausted from exc

                raise ToolFailed from exc

        evidence_ids = ("snapshot_health",)

        messages.append(
            {
                "role": "user",
                "content": (
                    "Read-only tool observation: "
                    + tool_output
                    + "\nCounts are not proof of causality. "
                    "Stop without declaring a root cause. "
                    "Return this exact JSON action: "
                    + json.dumps(FINAL_ACTION, separators=(",", ":"))
                ),
            }
        )

        await request_action(FINAL_ACTION)
        deadline.remaining()

        status = "insufficient_evidence"

    except BudgetExhausted:
        status = "budget_exhausted"
    except ModelFailed:
        status = "model_failed"
    except ProtocolFailed:
        status = "protocol_failed"
    except ToolFailed:
        status = "tool_failed"

    # Freeze the structured outcome before telemetry finalization.
    result = RunResult(
        status=status,
        evidence_ids=evidence_ids,
        model_calls=model_calls,
        tool_calls=tool_calls,
    )

    trace.finish(result.status)

    return Run(result=result, trace=trace)
