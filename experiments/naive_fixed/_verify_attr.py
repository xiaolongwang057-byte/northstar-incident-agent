"""Offline check: does gen_ai.conversation.id actually reach the Sentry envelope?

Uses an in-memory transport, so nothing leaves the machine and no real DSN is
needed. Prints where the attribute landed inside the transaction event.
"""

import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import sentry_sdk
from sentry_sdk.transport import Transport
from agent.telemetry import Trace, init_sentry


class Recorder(Transport):
    def __init__(self):
        super().__init__()
        self.events = []

    def capture_envelope(self, envelope):
        for item in envelope.items:
            if item.headers.get("type") == "transaction":
                self.events.append(json.loads(item.get_bytes()))


recorder = Recorder()
init_sentry(
    "https://public@example.invalid/1",
    "qwen3:8b",
    "openai",
    transport=recorder,
)

trace = Trace("qwen3:8b", mock=True, sentry_enabled=True)
trace.finish("insufficient_evidence")
sentry_sdk.flush(timeout=5)

print("conversation_id:", trace.conversation_id)
print("events captured:", len(recorder.events))

for event in recorder.events:
    blob = json.dumps(event, ensure_ascii=False)
    print("--- event", event.get("type"), "---")
    print("attribute present in envelope:", trace.conversation_id in blob)
    print("contexts.trace.data:", json.dumps(
        (event.get("contexts") or {}).get("trace", {}).get("data"), indent=1
    ))
