"""Conversation grouping must reach child spans, not just the root.

Sentry's conversation detail aggregates LLM calls, tokens and cost from the
spans that carry gen_ai.conversation.id. A root-only id yields an empty
conversation (LLM Calls 0, Tokens 0) even though the list title looks right.
"""

import asyncio
import json
from pathlib import Path

import sentry_sdk
from sentry_sdk.transport import Transport

from agent.config import Settings
from agent.telemetry import AGENT_NAME, init_sentry
from agent.traced_investigation import run_traced_investigation
from demo_traced import InvestigationMockModel

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "real_overlap"
TEST_DSN = "https://public@example.invalid/1"


class RecordingTransport(Transport):
    def __init__(self):
        super().__init__()
        self.spans = []

    def capture_envelope(self, envelope):
        for item in envelope.items:
            if item.headers.get("type") == "span":
                payload = json.loads(item.get_bytes())
                self.spans.extend(payload.get("items", []))


def test_every_span_shares_one_conversation_id_by_default():
    result, trace = asyncio.run(
        run_traced_investigation(
            InvestigationMockModel(),
            FIXTURE,
            settings=Settings(mock_llm=True, model="qwen3:8b"),
            sentry_enabled=False,
        )
    )

    assert result.status == "diagnosed"
    conversation_id = trace["root"]["data"]["gen_ai.conversation.id"]
    assert trace["spans"], "expected model and tool spans"
    for span in trace["spans"]:
        assert span["data"]["gen_ai.conversation.id"] == conversation_id


def test_sdk_envelope_spans_all_carry_the_conversation_id():
    transport = RecordingTransport()
    init_sentry(TEST_DSN, "qwen3:8b", "mock", transport=transport)

    async def run():
        with sentry_sdk.isolation_scope() as scope:
            scope.clear()
            await run_traced_investigation(
                InvestigationMockModel(),
                FIXTURE,
                settings=Settings(
                    mock_llm=True, model="qwen3:8b", sentry_dsn=TEST_DSN
                ),
                sentry_enabled=True,
            )

    asyncio.run(run())
    sentry_sdk.flush(timeout=2)

    assert transport.spans, "no span envelopes captured"
    ids = set()
    for span in transport.spans:
        attributes = span.get("attributes", {})
        value = attributes["gen_ai.conversation.id"]["value"]
        ids.add(value)

    assert len(ids) == 1

    chat_spans = [s for s in transport.spans if s["name"].startswith("chat ")]
    assert chat_spans
    for span in chat_spans:
        attrs = span["attributes"]
        assert attrs["gen_ai.agent.name"]["value"] == AGENT_NAME
        assert attrs["gen_ai.response.model"]["value"] == "qwen3:8b"
        assert attrs["gen_ai.usage.total_tokens"]["value"] > 0
