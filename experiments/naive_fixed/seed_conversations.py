"""Send REAL-model traces with Conversations message capture enabled.

These are verification runs for the Conversations view, not part of the
90-run eval dataset. Screenshot the naive/real_overlap conversation detail
(8 turns: three repeated identical tool calls, then a forced submit).

Prereqs: repo .env with MOCK_LLM=0, LLM_BASE_URL/LLM_MODEL for the local
Ollama instance, and SENTRY_DSN. Message capture is switched on inside this
script via NORTHSTAR_CAPTURE_MESSAGES=1.

Usage (from the repo root):
    python experiments/naive_fixed/seed_conversations.py real_overlap naive
    python experiments/naive_fixed/seed_conversations.py real_overlap runbook
    python experiments/naive_fixed/seed_conversations.py upstream_gap runbook
    python experiments/naive_fixed/seed_conversations.py missing_manifest naive
"""

import asyncio
import json
import os
import sys
from pathlib import Path

import sentry_sdk
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from agent.config import Settings  # noqa: E402
from agent.model import OpenAICompatibleModel  # noqa: E402
from agent.telemetry import init_sentry, telemetry_model  # noqa: E402
from agent.traced_investigation import run_traced_investigation  # noqa: E402

FIXTURES = {"real_overlap", "upstream_gap", "missing_manifest"}


async def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] not in FIXTURES:
        print(__doc__)
        return 2

    fixture, arm = sys.argv[1], sys.argv[2]
    if arm not in {"naive", "runbook"}:
        raise SystemExit("arm must be naive or runbook")

    os.environ["NORTHSTAR_CAPTURE_MESSAGES"] = "1"
    load_dotenv(dotenv_path=ROOT / ".env", override=False)
    settings = Settings.from_env()

    if settings.mock_llm:
        raise SystemExit("MOCK_LLM=0 required: these must be real model runs")
    if not settings.sentry_dsn:
        raise SystemExit("SENTRY_DSN required in .env")

    init_sentry(
        settings.sentry_dsn, telemetry_model(settings.model), "openai"
    )

    result, trace = await run_traced_investigation(
        OpenAICompatibleModel(settings),
        ROOT / "fixtures" / fixture,
        settings=settings,
        sentry_enabled=True,
        runbook=(arm == "runbook"),
    )
    sentry_sdk.flush(timeout=5)

    print(json.dumps({
        "fixture": fixture,
        "arm": arm,
        "model": settings.model,
        "status": result.status,
        "diagnosis": result.diagnosis,
        "turns": result.turns,
        "tool_calls": result.tool_calls,
        "trace_id": trace["trace_id"],
        "conversation_id": trace["root"]["data"].get("gen_ai.conversation.id"),
        "telemetry_error": trace["telemetry_error"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
