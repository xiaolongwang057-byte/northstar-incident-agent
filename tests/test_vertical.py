from __future__ import annotations

import asyncio
import json
from dataclasses import replace

import httpx
import pytest

from agent.config import MAX_OUTPUT_TOKENS, Settings
from agent.model import (
    FINAL_ACTION,
    FIRST_ACTION,
    Completion,
    MockModel,
    OpenAICompatibleModel,
    Usage,
    resolve_usage,
)
from agent.runner import run_vertical
from agent.telemetry import (
    MODEL_OP,
    ROOT_NAME,
    ROOT_OP,
    TOKEN_FIELDS,
    TOOL_OP,
    TOOL_SPAN_NAME,
    Trace,
)
from agent.tools import Snapshot, inspect_snapshot_health


def execute(coroutine):
    return asyncio.run(coroutine)


def completion(content: str) -> Completion:
    return Completion(
        content=content,
        usage=Usage(
            input_tokens=10,
            output_tokens=5,
            total_tokens=15,
            source="endpoint_usage",
        ),
    )


def test_mock_vertical_has_exact_span_order_and_parentage():
    run = execute(run_vertical(Settings()))
    output = run.to_dict()

    assert output["result"] == {
        "status": "insufficient_evidence",
        "evidence_ids": ["snapshot_health"],
        "model_calls": 2,
        "tool_calls": 1,
    }

    trace = output["trace"]
    root = trace["root"]
    spans = trace["spans"]

    assert trace["telemetry_error"] is False
    assert root["sentry.op"] == ROOT_OP
    assert root["name"] == ROOT_NAME
    assert root["data"]["gen_ai.operation.name"] == "invoke_agent"

    assert [item["sentry.op"] for item in spans] == [
        MODEL_OP,
        TOOL_OP,
        MODEL_OP,
    ]

    assert [item["name"] for item in spans] == [
        "chat qwen3:8b",
        TOOL_SPAN_NAME,
        "chat qwen3:8b",
    ]

    assert len({span["span_id"] for span in spans}) == 3

    for span in spans:
        assert span["trace_id"] == root["trace_id"]
        assert span["parent_span_id"] == root["span_id"]
        assert span["duration_ms"] >= 0
        assert span["status"] == "ok"

    assert spans[1]["data"]["gen_ai.tool.name"] == (
        "inspect_snapshot_health"
    )

    for span in (spans[0], spans[2]):
        data = span["data"]
        assert data["gen_ai.operation.name"] == "chat"
        assert data["gen_ai.request.model"] == "qwen3:8b"
        assert data["gen_ai.provider.name"] == "mock"
        assert data["northstar.token_source"] == "mock_regex_v1"

        assert (
            data[TOKEN_FIELDS[0]] + data[TOKEN_FIELDS[1]]
            == data[TOKEN_FIELDS[2]]
        )

    for span in (root, spans[1]):
        assert not set(TOKEN_FIELDS).intersection(span["data"])


def test_no_dsn_never_starts_sentry(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Unexpected Sentry call")

    monkeypatch.setattr(
        "agent.telemetry.sentry_sdk.start_transaction",
        forbidden,
    )
    monkeypatch.setattr(
        "agent.telemetry.sentry_sdk.init",
        forbidden,
    )

    run = execute(run_vertical(Settings(sentry_dsn="")))

    assert run.result.status == "insufficient_evidence"
    assert run.trace.telemetry_error is False


def test_no_dsn_cli_writes_actual_json(tmp_path, monkeypatch, capsys):
    import demo_vertical

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MOCK_LLM", "1")
    monkeypatch.setenv("SENTRY_DSN", "")
    monkeypatch.setenv("LLM_MODEL", "qwen3:8b")
    monkeypatch.setenv("AGENT_DEADLINE_SECONDS", "5")

    exit_code = execute(demo_vertical.main())
    stdout = json.loads(capsys.readouterr().out)

    assert exit_code == 0
    assert stdout["telemetry"] == "local_json"
    assert stdout["trace_file"] == "runs/mock_vertical.json"

    path = tmp_path / "runs" / "mock_vertical.json"
    saved = json.loads(path.read_text(encoding="utf-8"))

    assert saved["result"]["model_calls"] == 2
    assert saved["trace"]["trace_id"] == stdout["trace_id"]
    assert len(saved["trace"]["spans"]) == 3


def test_tool_is_deterministic_and_read_only():
    snapshot = Snapshot(expected_count=3, observed_count=2)

    first = execute(inspect_snapshot_health(snapshot, timeout=1))
    second = execute(inspect_snapshot_health(snapshot, timeout=1))

    assert first == second
    assert first["counts_match"] is False
    assert first["incomplete"] is False
    assert snapshot == Snapshot(expected_count=3, observed_count=2)


def test_model_timeout_cancels_pending_work():
    class SlowModel:
        cancelled = False

        async def complete(self, messages, *, timeout):
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                self.cancelled = True
                raise

    model = SlowModel()

    run = execute(
        run_vertical(
            Settings(deadline_seconds=0.05),
            model=model,
        )
    )

    assert model.cancelled is True
    assert run.result.status == "budget_exhausted"
    assert run.result.model_calls == 1
    assert run.result.tool_calls == 0
    assert run.trace.children[0].status == "deadline_exceeded"


def test_tool_timeout_cancels_pending_work():
    cancelled = []

    async def slow_tool(snapshot, *, timeout):
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

    run = execute(
        run_vertical(
            Settings(deadline_seconds=0.05),
            tool=slow_tool,
        )
    )

    assert cancelled == [True]
    assert run.result.status == "budget_exhausted"
    assert run.result.tool_calls == 1
    assert run.result.model_calls == 1


def test_calls_share_one_decreasing_deadline():
    observed_timeouts = []

    class RecordingModel(MockModel):
        async def complete(self, messages, *, timeout):
            observed_timeouts.append(timeout)
            await asyncio.sleep(0.01)
            return await super().complete(messages, timeout=timeout)

    async def recording_tool(snapshot, *, timeout):
        observed_timeouts.append(timeout)
        await asyncio.sleep(0.01)
        return await inspect_snapshot_health(snapshot, timeout=timeout)

    run = execute(
        run_vertical(
            Settings(deadline_seconds=5),
            model=RecordingModel(),
            tool=recording_tool,
        )
    )

    assert run.result.status == "insufficient_evidence"
    assert len(observed_timeouts) == 3
    assert 5 >= observed_timeouts[0] > observed_timeouts[1]
    assert observed_timeouts[1] > observed_timeouts[2] > 0


@pytest.mark.parametrize(
    "invalid",
    [
        "not JSON",
        "[]",
        "null",
        '{"action":"unknown"}',
        '{"action":"call_tool","tool":"other","arguments":{}}',
        '{"action":"call_tool","action":"call_tool",'
        '"tool":"inspect_snapshot_health","arguments":{}}',
        '{"action":"call_tool","tool":"inspect_snapshot_health",'
        '"arguments":{"path":"untrusted"}}',
    ],
)
def test_two_consecutive_invalid_actions_are_protocol_failed(invalid):
    class InvalidModel:
        async def complete(self, messages, *, timeout):
            return completion(invalid)

    run = execute(
        run_vertical(
            Settings(),
            model=InvalidModel(),
        )
    )

    assert run.result.status == "protocol_failed"
    assert run.result.model_calls == 2
    assert run.result.tool_calls == 0
    assert len(run.trace.children) == 2

    for span in run.trace.children:
        assert span.data["northstar.error_code"] == "invalid_action"


def test_invalid_action_retry_can_recover():
    class RetryModel:
        def __init__(self):
            self.responses = iter(
                [
                    "{",
                    json.dumps(FIRST_ACTION),
                    json.dumps(FINAL_ACTION),
                ]
            )

        async def complete(self, messages, *, timeout):
            return completion(next(self.responses))

    run = execute(
        run_vertical(
            Settings(),
            model=RetryModel(),
        )
    )

    assert run.result.status == "insufficient_evidence"
    assert run.result.model_calls == 3
    assert run.result.tool_calls == 1

    assert [
        span.op for span in run.trace.children
    ] == [MODEL_OP, MODEL_OP, TOOL_OP, MODEL_OP]


def test_model_error_has_no_hidden_transport_retries():
    class BrokenModel:
        async def complete(self, messages, *, timeout):
            raise RuntimeError("Untrusted upstream error")

    run = execute(run_vertical(Settings(), model=BrokenModel()))

    assert run.result.status == "model_failed"
    assert run.result.model_calls == 1
    assert run.result.tool_calls == 0


def test_tool_failure_stops_before_second_model_call():
    async def broken_tool(snapshot, *, timeout):
        raise ValueError("Untrusted tool error")

    run = execute(run_vertical(Settings(), tool=broken_tool))

    assert run.result.status == "tool_failed"
    assert run.result.model_calls == 1
    assert run.result.tool_calls == 1


@pytest.mark.parametrize(
    "observation",
    [
        {
            "evidence_id": "snapshot_health",
            "incomplete": True,
        },
        {
            "evidence_id": "snapshot_health",
            "incomplete": False,
            "payload": "x" * 4001,
        },
        {
            "evidence_id": "wrong_evidence",
            "incomplete": False,
        },
    ],
)
def test_incomplete_or_oversized_evidence_is_rejected(observation):
    async def invalid_tool(snapshot, *, timeout):
        return observation

    run = execute(run_vertical(Settings(), tool=invalid_tool))

    assert run.result.status == "tool_failed"
    assert run.result.model_calls == 1
    assert run.result.evidence_ids == ()


def test_endpoint_usage_has_priority():
    usage = resolve_usage(
        {
            "prompt_tokens": 100,
            "completion_tokens": 12,
            "total_tokens": 112,
        },
        [],
        "irrelevant",
    )

    assert usage == Usage(100, 12, 112, "endpoint_usage")


def test_missing_total_is_derived_from_endpoint_counts():
    usage = resolve_usage(
        {
            "prompt_tokens": 7,
            "completion_tokens": 3,
        },
        [],
        "ignored",
    )

    assert usage == Usage(7, 3, 10, "endpoint_usage")


@pytest.mark.parametrize(
    "bad_usage",
    [
        None,
        {},
        {"prompt_tokens": 7},
        {"prompt_tokens": True, "completion_tokens": 1},
        {"prompt_tokens": -1, "completion_tokens": 1},
        {
            "prompt_tokens": 10,
            "completion_tokens": 2,
            "total_tokens": 900,
        },
    ],
)
def test_usage_fallback_does_not_mix_sources(bad_usage):
    messages = [{"role": "user", "content": "synthetic test"}]

    usage = resolve_usage(bad_usage, messages, "ok")
    fallback = resolve_usage(None, messages, "ok")

    assert usage == fallback
    assert usage.source == "estimated_regex_v1"
    assert usage.total_tokens == usage.input_tokens + usage.output_tokens


def test_duplicate_token_recording_is_rejected():
    trace = Trace("qwen3:8b", mock=True, sentry_enabled=False)
    usage = Usage(10, 5, 15, "endpoint_usage")

    with trace.model_span(1) as span:
        span.usage(usage)

        with pytest.raises(ValueError, match="Duplicate"):
            span.usage(usage)


def test_real_client_contract_with_local_http_transport():
    requests = []

    async def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        requests.append(payload)

        assert request.url.path == "/v1/chat/completions"
        assert request.method == "POST"
        assert request.headers["Authorization"] == "Bearer test-key"
        assert payload["model"] == "qwen3:8b"
        assert payload["temperature"] == 0
        assert payload["max_tokens"] == MAX_OUTPUT_TOKENS
        assert payload["stream"] is False
        assert payload["response_format"] == {"type": "json_object"}

        action = FIRST_ACTION if len(requests) == 1 else FINAL_ACTION

        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"content": json.dumps(action)},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 20,
                    "completion_tokens": 5,
                    "total_tokens": 25,
                },
            },
        )

    settings = Settings(mock_llm=False, api_key="test-key")
    client = OpenAICompatibleModel(
        settings,
        transport=httpx.MockTransport(handler),
    )

    run = execute(run_vertical(settings, model=client))

    assert run.result.status == "insufficient_evidence"
    assert len(requests) == 2
    assert "snapshot_health" in requests[1]["messages"][-1]["content"]

    model_spans = [
        span for span in run.trace.children if span.op == MODEL_OP
    ]

    assert len(model_spans) == 2
    assert sum(
        span.data["gen_ai.usage.total_tokens"]
        for span in model_spans
    ) == 50

    for span in model_spans:
        assert span.data["northstar.token_source"] == "endpoint_usage"


@pytest.mark.parametrize("status_code", [401, 429, 500])
def test_endpoint_http_error_is_model_failed(status_code):
    requests = []

    async def handler(request):
        requests.append(request)
        return httpx.Response(status_code, json={"error": "upstream"})

    settings = Settings(mock_llm=False)
    model = OpenAICompatibleModel(
        settings,
        transport=httpx.MockTransport(handler),
    )

    run = execute(run_vertical(settings, model=model))

    assert run.result.status == "model_failed"
    assert len(requests) == 1


def test_endpoint_truncated_completion_is_rejected():
    async def handler(request):
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(FIRST_ACTION)
                        },
                        "finish_reason": "length",
                    }
                ],
            },
        )

    settings = Settings(mock_llm=False)
    model = OpenAICompatibleModel(
        settings,
        transport=httpx.MockTransport(handler),
    )

    run = execute(run_vertical(settings, model=model))

    assert run.result.status == "model_failed"
    assert run.result.tool_calls == 0


def test_invalid_deadline_and_endpoint_are_rejected():
    with pytest.raises(ValueError):
        Settings(deadline_seconds=0)

    with pytest.raises(ValueError):
        Settings(deadline_seconds=float("nan"))

    with pytest.raises(ValueError):
        Settings(mock_llm=False, base_url="http://example.invalid/v1")

    with pytest.raises(ValueError):
        Settings(
            mock_llm=False,
            base_url="https://user:password@example.invalid/v1",
        )


def test_telemetry_failure_does_not_rewrite_frozen_result():
    class FailingSdkSpan:
        def set_data(self, key, value):
            raise RuntimeError("Telemetry unavailable")

    trace = Trace("qwen3:8b", mock=True, sentry_enabled=False)
    trace.root.sdk_span = FailingSdkSpan()

    run = execute(run_vertical(Settings()))
    result = replace(run.result)

    trace.finish(result.status)

    assert trace.telemetry_error is True
    assert result.status == "insufficient_evidence"
