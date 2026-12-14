import asyncio
import json
from pathlib import Path

import pytest

from agent import incident_tools
from agent.config import Settings
from agent.tool_telemetry import current_trace
from agent.traced_investigation import (
    run_traced_fixed_order,
    run_traced_investigation,
)
from demo_traced import InvestigationMockModel


FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
REAL = FIXTURES / "real_overlap"
MISSING = FIXTURES / "missing_manifest"
ROOT_OP = "gen_ai.invoke_agent"
MODEL_OP = "gen_ai.chat"
TOOL_OP = "gen_ai.execute_tool"


def settings():
    return Settings(mock_llm=True, model="qwen3:8b")


def dynamic(fixture=REAL, model=None):
    return asyncio.run(
        run_traced_investigation(
            model or InvestigationMockModel(),
            fixture,
            settings=settings(),
            sentry_enabled=False,
        )
    )


def spans(trace, op):
    return [s for s in trace["spans"] if s["sentry.op"] == op]


def test_dynamic_real_overlap_trace_and_tokens():
    result, trace = dynamic()
    assert result.status == "diagnosed"
    assert result.diagnosis == "overlap_collection"
    assert trace["telemetry_error"] is False
    assert trace["root"]["sentry.op"] == ROOT_OP

    models = spans(trace, MODEL_OP)
    tools = spans(trace, TOOL_OP)
    assert len(models) == result.turns == 5
    assert len(tools) == result.tool_calls == 4
    assert [s["data"]["northstar.call_index"] for s in models] == [1, 2, 3, 4, 5]

    for span in trace["spans"]:
        assert span["parent_span_id"] == trace["root"]["span_id"]
    for span in models:
        data = span["data"]
        assert data["gen_ai.usage.input_tokens"] >= 0
        assert data["gen_ai.usage.output_tokens"] >= 0
        assert data["gen_ai.usage.total_tokens"] == (
            data["gen_ai.usage.input_tokens"]
            + data["gen_ai.usage.output_tokens"]
        )


def test_fixed_order_has_only_tool_spans():
    result, trace = asyncio.run(
        run_traced_fixed_order(REAL, settings=settings(), sentry_enabled=False)
    )
    assert result.status == "collected"
    assert not spans(trace, MODEL_OP)
    assert spans(trace, TOOL_OP)


def test_missing_manifest_has_no_diagnosis():
    result, trace = dynamic(MISSING)
    assert result.status == "insufficient_evidence"
    assert result.diagnosis is None
    assert trace["root"]["data"]["northstar.result"] == "insufficient_evidence"


def test_model_failure_is_sanitized():
    canary = "MODEL_CANARY_NEVER_SEND"

    class FailingModel(InvestigationMockModel):
        async def complete(self, *args, **kwargs):
            raise RuntimeError(canary)

    result, trace = dynamic(model=FailingModel())
    assert result.status == "model_failed"
    assert trace["root"]["data"]["northstar.error_code"] == "model_error"
    assert canary not in json.dumps(trace)


def test_tool_failure_is_sanitized(monkeypatch):
    canary = "TOOL_CANARY_NEVER_SEND"

    def fail(*args, **kwargs):
        raise RuntimeError(canary)

    monkeypatch.setattr(incident_tools, "compare_manifests", fail)
    result, trace = dynamic()
    assert result.status == "tool_failed"
    assert canary not in json.dumps(trace)


def test_trace_context_is_reset_after_success_and_failure():
    class FailingModel(InvestigationMockModel):
        async def complete(self, *args, **kwargs):
            raise RuntimeError("private failure")

    assert current_trace.get() is None
    dynamic()
    assert current_trace.get() is None
    dynamic(model=FailingModel())
    assert current_trace.get() is None


def test_local_trace_is_json_serializable_and_secret_free(monkeypatch):
    monkeypatch.setenv("SENTRY_DSN", "https://secret@example.invalid/1")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-never-send")
    result, trace = dynamic()
    text = json.dumps(trace)
    assert result.status == "diagnosed"
    assert "secret@example.invalid" not in text
    assert "sk-secret-never-send" not in text
    assert "expected.sealed" not in text
    assert "recovery.sealed" not in text


def test_incident_tools_transparent_without_trace():
    assert current_trace.get() is None
    result = incident_tools.inspect_snapshot_health(REAL)
    assert result["complete"] is True
    assert current_trace.get() is None
