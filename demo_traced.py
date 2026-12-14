from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

import sentry_sdk
from dotenv import load_dotenv

from agent.config import Settings
from agent.investigation import DIAGNOSES
from agent.model import (
    Completion,
    Model,
    OpenAICompatibleModel,
    Usage,
    resolve_usage,
)
from agent.telemetry import init_sentry, telemetry_model
from agent.traced_investigation import run_traced_investigation


ROOT = Path(__file__).resolve().parent
FIXTURE_DIR = ROOT / "fixtures" / "real_overlap"
OUTPUT_DIR = ROOT / "runs"


def _counts(value: Any, key: str) -> set[int]:
    found: set[int] = set()

    if isinstance(value, dict):
        for name, item in value.items():
            if name == key:
                if type(item) is int and item >= 0:
                    found.add(item)
                elif isinstance(item, dict):
                    count = item.get("count")
                    if type(count) is int and count >= 0:
                        found.add(count)

            found.update(_counts(item, key))

    elif isinstance(value, list):
        for item in value:
            found.update(_counts(item, key))

    return found


def _count(evidence: Any, *keys: str) -> int | None:
    values: set[int] = set()

    for key in keys:
        values.update(_counts(evidence, key))

    if len(values) != 1:
        return None

    return next(iter(values))


def _candidate(evidence: Any) -> str | None:
    overlap = _count(
        evidence,
        "overlap",
        "already_processed",
        "prior_processed_in_universe",
    )
    missing = _count(
        evidence,
        "collection_missing",
        "missing_from_collection",
    )

    if overlap is None or missing is None:
        return None

    if overlap > 0 and missing == 0:
        return "overlap_collection"

    if missing > 0 and overlap == 0:
        return "upstream_collection_gap"

    return None


class InvestigationMockModel:
    """Deterministic evidence-driven action policy for the demo."""

    def __init__(self) -> None:
        self._requested: set[str] = set()

    def _tool(self, name: str) -> dict[str, object]:
        self._requested.add(name)
        return {
            "action": "call_tool",
            "tool": name,
            "arguments": {},
        }

    def _action(self, state: dict[str, Any]) -> dict[str, object]:
        evidence = state["evidence"]

        if state.get("remaining_turns", 0) < 1:
            return {"action": "request_stop"}

        if "inspect_snapshot_health" not in self._requested:
            return self._tool("inspect_snapshot_health")

        if "compare_manifests" not in self._requested:
            return self._tool("compare_manifests")

        missing = _count(evidence, "collection_missing")

        if missing is not None and missing > 0:
            next_tools = (
                "compare_symbol_sets",
                "inspect_skip_reasons",
            )
        else:
            next_tools = (
                "inspect_skip_reasons",
                "compare_symbol_sets",
            )

        for tool in next_tools:
            if tool not in self._requested:
                return self._tool(tool)

        candidate = _candidate(evidence)

        if candidate in DIAGNOSES:
            return {
                "action": "submit_diagnosis",
                "diagnosis": candidate,
            }

        return {"action": "request_stop"}

    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        timeout: float,
    ) -> Completion:
        if timeout <= 0:
            raise TimeoutError

        state = json.loads(messages[-1]["content"])
        action = self._action(state)
        content = json.dumps(action, separators=(",", ":"))
        usage = resolve_usage(None, messages, content)

        return Completion(
            content=content,
            usage=Usage(
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                total_tokens=usage.total_tokens,
                source="mock_regex_v1",
            ),
        )


def write_local_trace(trace: dict[str, object]) -> Path:
    if OUTPUT_DIR.is_symlink():
        raise ValueError("Unsafe output directory")

    OUTPUT_DIR.mkdir(exist_ok=True)

    trace_id = trace["trace_id"]

    if (
        not isinstance(trace_id, str)
        or len(trace_id) != 32
        or any(char not in "0123456789abcdef" for char in trace_id)
    ):
        raise ValueError("Invalid trace identifier")

    destination = OUTPUT_DIR / f"investigation_{trace_id}.json"
    temporary = OUTPUT_DIR / f"investigation_{trace_id}.json.tmp"

    if destination.is_symlink() or temporary.is_symlink():
        raise ValueError("Unsafe output file")

    text = json.dumps(
        trace,
        ensure_ascii=False,
        allow_nan=False,
        indent=2,
    )

    with temporary.open("x", encoding="utf-8") as handle:
        handle.write(text)
        handle.write("\n")

    temporary.replace(destination)
    return destination


async def main() -> int:
    load_dotenv(dotenv_path=ROOT / ".env", override=False)
    settings = Settings.from_env()

    model: Model

    if settings.mock_llm:
        model = InvestigationMockModel()
    else:
        model = OpenAICompatibleModel(settings)

    sentry_enabled = bool(settings.sentry_dsn)
    sentry_guard = None

    if sentry_enabled:
        sentry_guard = init_sentry(
            settings.sentry_dsn,
            telemetry_model(settings.model),
            "mock" if settings.mock_llm else "openai",
        )

    try:
        result, trace = await run_traced_investigation(
            model,
            FIXTURE_DIR,
            settings=settings,
            sentry_enabled=sentry_enabled,
            runbook=os.getenv("AGENT_RUNBOOK", "0") == "1",
        )

        if sentry_enabled:
            try:
                sentry_sdk.flush(timeout=5)
            except Exception:
                trace["telemetry_error"] = True

        trace_file = write_local_trace(trace)

        summary: dict[str, object] = {
            "mode": "mock" if settings.mock_llm else "qwen",
            "runbook": os.getenv("AGENT_RUNBOOK", "0") == "1",
            "result": {
                "status": result.status,
                "diagnosis": result.diagnosis,
                "turns": result.turns,
                "tool_calls": result.tool_calls,
            },
            "trace_id": trace["trace_id"],
            "trace_file": trace_file.relative_to(ROOT).as_posix(),
            "telemetry": (
                "sentry_attempted" if sentry_enabled else "local_json"
            ),
            "telemetry_error": trace["telemetry_error"],
        }

        if sentry_enabled:
            summary["delivery_verified"] = False

        print(
            json.dumps(
                summary,
                ensure_ascii=False,
                allow_nan=False,
                indent=2,
            )
        )

        if trace["telemetry_error"]:
            return 2

        return 0 if result.status == "diagnosed" else 1

    finally:
        if sentry_guard is not None:
            try:
                sentry_sdk.get_client().close(timeout=5)
            except Exception:
                pass


if __name__ == "__main__":
    try:
        exit_code = asyncio.run(main())
    except KeyboardInterrupt:
        exit_code = 130
    except Exception:
        print(
            json.dumps({"error": "demo_failed"}),
            file=sys.stderr,
        )
        exit_code = 2

    raise SystemExit(exit_code)
