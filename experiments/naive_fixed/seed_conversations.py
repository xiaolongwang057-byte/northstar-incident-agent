"""Seed the Sentry AI Agents / Conversations view with real, traced runs.

Each investigation is one conversation: the root span now carries a
`gen_ai.conversation.id` attribute (32 hex, generated per run), so the
Conversations view can group the chat turns and tool calls of that run.

    python experiments\\conversations\\seed_conversations.py

Nothing is faked: every row below is a full investigation against the real
fixtures, with real model calls over Ollama and real tool executions.
"""

import asyncio, json, sys, time
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import sentry_sdk
from dotenv import load_dotenv
from agent.config import Settings
from agent.model import OpenAICompatibleModel
from agent.traced_investigation import run_traced_investigation
from agent.telemetry import init_sentry, telemetry_model

OUT = ROOT / "experiments" / "conversations" / "seeded_runs.jsonl"

# (fixture, runbook) — the same three fixtures the article uses
PLAN = [
    ("real_overlap", False),
    ("real_overlap", True),
    ("upstream_gap", True),
    ("missing_manifest", False),
]


async def one(settings, fixture, runbook, idx):
    model = OpenAICompatibleModel(settings)
    started = time.time()
    result, trace = await run_traced_investigation(
        model,
        ROOT / "fixtures" / fixture,
        settings=settings,
        sentry_enabled=True,
        runbook=runbook,
    )
    return {
        "idx": idx,
        "fixture": fixture,
        "arm": "runbook" if runbook else "naive",
        "status": result.status,
        "diagnosis": result.diagnosis,
        "turns": result.turns,
        "secs": round(time.time() - started, 1),
        "trace_id": trace["trace_id"],
        "conversation_id": trace["spans"][0]["data"].get(
            "gen_ai.conversation.id"
        ),
    }


async def main():
    load_dotenv(dotenv_path=ROOT / ".env", override=False)
    settings = Settings.from_env()
    init_sentry(settings.sentry_dsn, telemetry_model(settings.model), "openai")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for i, (fixture, runbook) in enumerate(PLAN, start=1):
        row = await one(settings, fixture, runbook, i)
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False), flush=True)

    sentry_sdk.flush(timeout=8)

    with OUT.open("a", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    print("\nseeded %d conversations" % len(rows))
    print("SEED_DONE")


asyncio.run(main())
