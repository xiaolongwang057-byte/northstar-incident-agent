"""Why does qwen3:14b trip protocol_failed on the naive arm?

Runs ONE naive investigation with a logging wrapper around the model so we
can see the raw content of every turn. Prints whether the violation is
"prose / markdown instead of JSON" (the finding still supports the title)
or "chat-template mismatch" (the experiment would need a re-run).

    python experiments\\naive_fixed\\diag_14b.py qwen3:14b real_overlap
"""

import asyncio, sys
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
from agent.config import Settings
from agent.model import OpenAICompatibleModel
from agent.traced_investigation import run_traced_investigation


class LoggingModel:
    def __init__(self, inner):
        self.inner = inner
        self.n = 0

    async def complete(self, messages, *, timeout):
        self.n += 1
        c = await self.inner.complete(messages, timeout=timeout)
        print("\n--- turn %d | in=%d out=%d ---" % (
            self.n, c.usage.input_tokens, c.usage.output_tokens), flush=True)
        print("RAW:", repr(c.content)[:2000], flush=True)
        return c


async def main():
    model_name = sys.argv[1] if len(sys.argv) > 1 else "qwen3:14b"
    fixture = sys.argv[2] if len(sys.argv) > 2 else "real_overlap"
    load_dotenv(dotenv_path=ROOT / ".env", override=False)
    settings = replace(Settings.from_env(), model=model_name)
    m = LoggingModel(OpenAICompatibleModel(settings))
    result, trace = await run_traced_investigation(
        m, ROOT / "fixtures" / fixture, settings=settings, sentry_enabled=False)
    print("\n=== RESULT ===")
    print("status:", result.status, "turns:", result.turns,
          "diagnosis:", result.diagnosis)
    print("trace_id:", trace["trace_id"])


asyncio.run(main())
