from __future__ import annotations

import asyncio
import json

import httpx
import pytest
import sentry_sdk
from sentry_sdk.transport import Transport

from agent.config import Settings
from agent.model import (
    FINAL_ACTION,
    FIRST_ACTION,
    Completion,
    OpenAICompatibleModel,
    Usage,
)
from agent.runner import run_vertical
from agent.telemetry import (
    MODEL_OP,
    ROOT_NAME,
    ROOT_OP,
    TOKEN_FIELDS,
    TOOL_OP,
    init_sentry,
    make_transaction_filter,
    telemetry_model,
)
from agent.tools import Snapshot, inspect_snapshot_health


CANARY = "CANARY_SECRET_DO_NOT_SEND"
TEST_DSN = "https://public@example.invalid/1"


def execute(coroutine):
    return asyncio.run(coroutine)


def assert_clean(payload):
    serialized = json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
    )
    assert CANARY not in serialized


class RecordingTransport(Transport):
    """Capture SDK envelopes in memory without any network request."""

    def __init__(self):
        super().__init__()
        self.envelopes = []
        self.events = []

    def capture_envelope(self, envelope):
        self.envelopes.append(envelope.serialize())

        for item in envelope.items:
            if item.headers.get("type") == "transaction":
                self.events.append(json.loads(item.get_bytes()))
            elif item.headers.get("type") == "span":
                payload = json.loads(item.get_bytes())
                self.events.extend(payload.get("items", []))


def test_normal_model_prompt_and_tool_arguments_do_not_leak():
    seen = {"prompt": False, "tool": False}

    class CanaryModel:
        def __init__(self):
            self.calls = 0

        async def complete(self, messages, *, timeout):
            self.calls += 1

            if CANARY in json.dumps(messages):
                seen["prompt"] = True

            action = FIRST_ACTION if self.calls == 1 else FINAL_ACTION

            return Completion(
                content=json.dumps(action),
                usage=Usage(10, 5, 15, "endpoint_usage"),
            )

    async def canary_tool(snapshot, *, timeout):
        assert snapshot.opaque_label == CANARY
        seen["tool"] = True

        evidence = await inspect_snapshot_health(
            snapshot,
            timeout=timeout,
        )
        evidence["private_observation"] = CANARY
        return evidence

    run = execute(
        run_vertical(
            Settings(),
            model=CanaryModel(),
            incident_context=CANARY,
            snapshot=Snapshot(opaque_label=CANARY),
            tool=canary_tool,
        )
    )

    assert seen == {"prompt": True, "tool": True}
    assert run.result.status == "insufficient_evidence"
    assert_clean(run.to_dict())
    assert CANARY not in run.trace.to_json()


def test_raw_invalid_model_response_is_not_in_local_payload():
    class BadModel:
        async def complete(self, messages, *, timeout):
            return Completion(
                content=json.dumps(
                    {
                        "action": "call_tool",
                        "tool": "inspect_snapshot_health",
                        "arguments": {"private": CANARY},
                    }
                ),
                usage=Usage(10, 5, 15, "endpoint_usage"),
            )

    run = execute(run_vertical(Settings(), model=BadModel()))

    assert run.result.status == "protocol_failed"
    assert run.result.tool_calls == 0
    assert_clean(run.to_dict())


@pytest.mark.parametrize("failure", ["model", "tool"])
def test_exception_messages_are_not_in_local_payload(failure):
    class BadModel:
        async def complete(self, messages, *, timeout):
            raise RuntimeError(CANARY)

    async def bad_tool(snapshot, *, timeout):
        raise ValueError(CANARY)

    if failure == "model":
        run = execute(run_vertical(Settings(), model=BadModel()))
        assert run.result.status == "model_failed"
    else:
        run = execute(run_vertical(Settings(), tool=bad_tool))
        assert run.result.status == "tool_failed"

    assert_clean(run.to_dict())
    assert CANARY not in run.trace.to_json()


def test_model_identifier_canary_is_not_used_as_span_name():
    settings = Settings(model=CANARY)

    run = execute(run_vertical(settings))

    assert run.result.status == "insufficient_evidence"
    assert telemetry_model(CANARY) == "custom-model"
    assert_clean(run.to_dict())


def test_environment_credentials_and_endpoint_are_not_traced():
    settings = Settings(
        mock_llm=False,
        api_key=CANARY,
        base_url=f"https://example.invalid/{CANARY}/v1",
    )

    async def handler(request):
        assert request.headers["authorization"] == f"Bearer {CANARY}"
        assert CANARY in str(request.url)

        return httpx.Response(
            500,
            json={"error": {"message": CANARY}},
        )

    model = OpenAICompatibleModel(
        settings,
        transport=httpx.MockTransport(handler),
    )

    run = execute(run_vertical(settings, model=model))

    assert run.result.status == "model_failed"
    assert_clean(run.to_dict())


def test_local_file_payload_has_no_canary(tmp_path, monkeypatch):
    import demo_vertical

    monkeypatch.chdir(tmp_path)

    run = execute(
        run_vertical(
            Settings(),
            incident_context=CANARY,
            snapshot=Snapshot(opaque_label=CANARY),
        )
    )

    path = demo_vertical.write_local_run(
        run.to_dict(),
        mock=True,
    )
    content = path.read_text(encoding="utf-8")

    assert CANARY not in content
    assert json.loads(content)["result"]["model_calls"] == 2


def test_transaction_filter_drops_untrusted_and_automatic_fields():
    trace_id = "a" * 32
    root_id = "b" * 16

    event = {
        "type": "transaction",
        "event_id": "c" * 32,
        "transaction": ROOT_NAME,
        "start_timestamp": 1000.0,
        "timestamp": 1001.0,
        "extra": {"secret": CANARY},
        "request": {"data": CANARY},
        "breadcrumbs": {"values": [{"message": CANARY}]},
        "user": {"email": CANARY},
        "contexts": {
            "trace": {
                "trace_id": trace_id,
                "span_id": root_id,
                "op": ROOT_OP,
                "data": {
                    "gen_ai.system_instructions": CANARY,
                    "gen_ai.input.messages": CANARY,
                },
            },
            "untrusted": {"value": CANARY},
        },
        "spans": [
            {
                "trace_id": trace_id,
                "span_id": "d" * 16,
                "parent_span_id": root_id,
                "op": MODEL_OP,
                "description": "chat qwen3:8b",
                "start_timestamp": 1000.1,
                "timestamp": 1000.5,
                "data": {
                    "gen_ai.input.messages": CANARY,
                    "gen_ai.output.messages": CANARY,
                    "gen_ai.usage.input_tokens": 10,
                    "gen_ai.usage.output_tokens": 5,
                    "gen_ai.usage.total_tokens": 15,
                    "northstar.token_source": "endpoint_usage",
                },
            },
            {
                "trace_id": trace_id,
                "span_id": "e" * 16,
                "parent_span_id": root_id,
                "op": "http.client",
                "description": CANARY,
                "data": {"http.request.body": CANARY},
            },
            {
                "trace_id": trace_id,
                "span_id": "f" * 16,
                "parent_span_id": root_id,
                "op": MODEL_OP,
                "description": CANARY,
                "data": {"gen_ai.input.messages": CANARY},
            },
        ],
    }

    filter_event = make_transaction_filter("qwen3:8b", "openai")
    clean = filter_event(event, {})

    assert clean is not None
    assert_clean(clean)
    assert len(clean["spans"]) == 1
    assert clean["spans"][0]["data"]["gen_ai.usage.total_tokens"] == 15

    assert "request" not in clean
    assert "user" not in clean
    assert "breadcrumbs" not in clean
    assert "extra" not in clean


def test_unknown_transaction_is_dropped():
    filter_event = make_transaction_filter("qwen3:8b", "openai")

    assert filter_event(
        {"transaction": CANARY},
        {},
    ) is None


@pytest.mark.parametrize("failure", [None, "model", "tool"])
def test_actual_sdk_envelope_is_sanitized_and_not_double_counted(failure):
    """
    Exercise the real SDK serialization and transport boundary locally.

    This is not a hosted Sentry ingestion or UI acceptance test.
    """
    transport = RecordingTransport()

    previous_client = sentry_sdk.get_client()

    guard = init_sentry(
        TEST_DSN,
        "qwen3:8b",
        "openai",
        transport=transport,
    )

    try:
        client = sentry_sdk.get_client()

        assert client.options["default_integrations"] is False
        assert client.options["auto_enabling_integrations"] is False
        assert not client.integrations

        requests = []

        async def handler(request):
            requests.append(request)

            assert CANARY in request.headers["authorization"]
            assert CANARY in request.content.decode()

            if failure == "model":
                return httpx.Response(
                    500,
                    json={"error": {"message": CANARY}},
                )

            action = FIRST_ACTION if len(requests) == 1 else FINAL_ACTION

            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(action),
                                "reasoning_content": CANARY,
                            },
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 10,
                        "completion_tokens": 5,
                        "total_tokens": 15,
                    },
                    "private_metadata": CANARY,
                },
            )

        async def tool(snapshot, *, timeout):
            assert snapshot.opaque_label == CANARY

            if failure == "tool":
                raise RuntimeError(CANARY)

            result = await inspect_snapshot_health(
                snapshot,
                timeout=timeout,
            )
            result["private_output"] = CANARY
            return result

        settings = Settings(
            mock_llm=False,
            api_key=CANARY,
            sentry_dsn=TEST_DSN,
        )

        model = OpenAICompatibleModel(
            settings,
            transport=httpx.MockTransport(handler),
        )

        run = execute(
            run_vertical(
                settings,
                model=model,
                tool=tool,
                snapshot=Snapshot(opaque_label=CANARY),
                incident_context=CANARY,
                sentry_enabled=True,
            )
        )

        sentry_sdk.flush(timeout=2)

        assert run.trace.telemetry_error is False
        assert_clean(run.to_dict())

        assert transport.envelopes
        assert sum(1 for s in transport.events if s.get("is_segment")) == 1

        for envelope in transport.envelopes:
            assert CANARY.encode() not in envelope

        root = next(s for s in transport.events if s.get("is_segment"))
        assert_clean(root)

        assert root["trace_id"] == run.trace.root.trace_id
        assert root["attributes"]["sentry.op"]["value"] == ROOT_OP
        assert root["name"] == ROOT_NAME

        children = [s for s in transport.events if not s.get("is_segment")]

        assert all(
            span["parent_span_id"] == root["span_id"]
            for span in children
        )

        if failure is None:
            assert run.result.status == "insufficient_evidence"

            assert [span["attributes"]["sentry.op"]["value"] for span in children] == [
                MODEL_OP,
                TOOL_OP,
                MODEL_OP,
            ]

            model_spans = [
                span for span in children if span["attributes"]["sentry.op"]["value"] == MODEL_OP
            ]

            assert len(model_spans) == len(requests) == 2

            assert sum(
                span["attributes"]["gen_ai.usage.total_tokens"]["value"]
                for span in model_spans
            ) == 30

            for span in model_spans:
                assert span["attributes"]["northstar.token_source"]["value"] == (
                    "endpoint_usage"
                )

            assert not set(TOKEN_FIELDS).intersection(root["attributes"])

            tool_span = children[1]
            assert not set(TOKEN_FIELDS).intersection(tool_span["attributes"])

        elif failure == "model":
            assert run.result.status == "model_failed"
            assert [span["attributes"]["sentry.op"]["value"] for span in children] == [MODEL_OP]

        else:
            assert run.result.status == "tool_failed"
            assert [span["attributes"]["sentry.op"]["value"] for span in children] == [
                MODEL_OP,
                TOOL_OP,
            ]

    finally:
        if guard is not None:
            sentry_sdk.get_client().close(timeout=2)
        sentry_sdk.get_global_scope().set_client(previous_client)
