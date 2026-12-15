"""Opt-in message capture for the Sentry Conversations view.

Default telemetry remains metadata-only; content is recorded only when
NORTHSTAR_CAPTURE_MESSAGES (or capture_messages=True) enables it.
"""

import asyncio
import json
from pathlib import Path

import pytest

from agent.config import Settings
from agent.telemetry import (
    CAPTURE_MESSAGES_ENV,
    MODEL_OP,
    ROOT_OP,
    TOOL_OP,
    Trace,
    make_span_filter,
)
from agent.traced_investigation import run_traced_investigation
from demo_traced import InvestigationMockModel

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
REAL = FIXTURES / "real_overlap"


def traced(capture):
    return asyncio.run(
        run_traced_investigation(
            InvestigationMockModel(),
            REAL,
            settings=Settings(mock_llm=True, model="qwen3:8b"),
            sentry_enabled=False,
        )
    )


def test_default_trace_carries_no_message_content(monkeypatch):
    monkeypatch.delenv(CAPTURE_MESSAGES_ENV, raising=False)
    result, trace = traced(False)

    assert result.status == "diagnosed"
    for span in [trace["root"], *trace["spans"]]:
        for key in span["data"]:
            assert not key.startswith("gen_ai.input")
            assert not key.startswith("gen_ai.output")
            assert key != "gen_ai.system_instructions"
            assert not key.startswith("gen_ai.tool.call")


def test_opt_in_trace_carries_conversation_messages(monkeypatch):
    monkeypatch.setenv(CAPTURE_MESSAGES_ENV, "1")
    result, trace = traced(True)

    root = trace["root"]["data"]
    task = json.loads(root["gen_ai.input.messages"])
    reply = json.loads(root["gen_ai.output.messages"])

    assert task[0]["role"] == "user"
    assert "real_overlap" in task[0]["parts"][0]["content"]
    assert "naive" in task[0]["parts"][0]["content"]
    assert reply[0]["role"] == "assistant"
    assert "diagnosed" in reply[0]["parts"][0]["content"]
    assert "overlap_collection" in reply[0]["parts"][0]["content"]

    models = [s for s in trace["spans"] if s["sentry.op"] == MODEL_OP]
    assert models
    for span in models:
        sent = json.loads(span["data"]["gen_ai.input.messages"])
        answered = json.loads(span["data"]["gen_ai.output.messages"])
        assert [m["role"] for m in sent] == ["system", "user"]
        assert all("parts" in m for m in sent)
        assert answered[0]["role"] == "assistant"
        assert span["data"]["gen_ai.system_instructions"]

    tools = [s for s in trace["spans"] if s["sentry.op"] == TOOL_OP]
    assert tools
    for span in tools:
        assert "gen_ai.tool.call.result" in span["data"]


def test_capture_attribute_rejects_unknown_keys():
    trace = Trace("qwen3:8b", mock=True, sentry_enabled=False, capture_messages=True)
    with pytest.raises(ValueError):
        trace.root.capture_attribute("gen_ai.request.model", "raw")


def test_capture_is_disabled_by_default_and_env_is_opt_in(monkeypatch):
    monkeypatch.delenv(CAPTURE_MESSAGES_ENV, raising=False)
    assert Trace("qwen3:8b", mock=True, sentry_enabled=False).capture_messages is False

    monkeypatch.setenv(CAPTURE_MESSAGES_ENV, "true")
    assert Trace("qwen3:8b", mock=True, sentry_enabled=False).capture_messages is True


def test_message_sanitizer_drops_unknown_roles_and_tools():
    trace = Trace("qwen3:8b", mock=True, sentry_enabled=False, capture_messages=True)
    trace.root.capture_attribute(
        "gen_ai.input.messages",
        [
            {"role": "root", "content": "ignored"},
            {"role": "user", "content": "  real task  "},
            {
                "role": "assistant",
                "parts": [
                    {
                        "type": "tool_call",
                        "name": "drop_database",
                        "arguments": {"x": 1},
                    },
                    {
                        "type": "tool_call",
                        "name": "inspect_snapshot_health",
                        "id": "call_1",
                        "arguments": {},
                    },
                ],
            },
            {"role": "user", "parts": [{"type": "image", "content": "x"}]},
        ],
    )

    data = trace.to_dict()["root"]["data"]
    messages = json.loads(data["gen_ai.input.messages"])

    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[0]["parts"][0]["content"] == "real task"
    parts = messages[1]["parts"]
    assert len(parts) == 1
    assert parts[0]["name"] == "inspect_snapshot_health"
    assert parts[0]["id"] == "call_1"


def test_message_text_is_truncated():
    trace = Trace("qwen3:8b", mock=True, sentry_enabled=False, capture_messages=True)
    trace.root.capture_attribute(
        "gen_ai.input.messages",
        [{"role": "user", "content": "x" * 10000}],
    )

    data = trace.to_dict()["root"]["data"]
    content = json.loads(data["gen_ai.input.messages"])[0]["parts"][0]["content"]
    assert len(content) == 2000


def test_span_filter_preserves_messages_only_when_capture_enabled():
    attrs = {
        "sentry.op": ROOT_OP,
        "gen_ai.conversation.id": "a" * 32,
        "gen_ai.input.messages": json.dumps(
            [{"role": "user", "parts": [{"type": "text", "content": "task"}]}]
        ),
    }
    span_json = {"name": "invoke_agent NorthStar Incident Agent", "attributes": attrs}

    dropped = make_span_filter("qwen3:8b", "openai")(span_json, {})
    assert "gen_ai.input.messages" not in dropped["attributes"]

    kept = make_span_filter("qwen3:8b", "openai", capture=True)(span_json, {})
    assert "gen_ai.input.messages" in kept["attributes"]
    assert kept["attributes"]["gen_ai.conversation.id"] == "a" * 32
