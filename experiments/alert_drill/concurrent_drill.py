"""Alert drill: drive the p95(span.duration) monitor over its threshold with real traffic.

Fires N naive investigations concurrently against one Ollama instance. Ollama
serves a limited number of model slots, so the later investigations queue behind
the earlier ones and their `gen_ai.invoke_agent` transactions grow well past the
60s threshold the metric monitor watches.

This is not a synthetic span: every investigation here is a real agent run with
real tool calls, real tokens and a real Sentry trace. Only the arrival pattern
(concurrency) is deliberate.

    python experiments\\alert_drill\\concurrent_drill.py 4

Writes experiments/alert_drill/drill_runs.jsonl, one row per investigation.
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

OUT = ROOT / "experiments" / "alert_drill" / "drill_runs.jsonl"
DEADLINE = 600.0          # intentionally generous: we want queueing, not budget exhaustion
FIXTURE = "real_overlap"


async def one(settings, idx, model_name):
    model = OpenAICompatibleModel(settings)
    t0 = time.time()
    try:
        result, trace = await run_traced_investigation(
            model,
            ROOT / "fixtures" / FIXTURE,
            settings=settings,
            sentry_enabled=True,
        )
        status, tid, turns = result.status, trace["trace_id"], result.turns
    except Exception as exc:  # a drill must record failures, not swallow them
        status, tid, turns = "error: %s" % str(exc)[:160], None, 0
    return {
        "drill": True,
        "idx": idx,
        "fixture": FIXTURE,
        "model": model_name,
        "status": status,
        "turns": turns,
        "secs": round(time.time() - t0, 1),
        "trace_id": tid,
    }


async def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 4
    model_name = sys.argv[2] if len(sys.argv) > 2 else "qwen3:8b"

    load_dotenv(dotenv_path=ROOT / ".env", override=False)
    base = Settings.from_env()
    settings = replace(base, model=model_name, deadline_seconds=DEADLINE)
    init_sentry(settings.sentry_dsn, telemetry_model(settings.model), "openai")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    print("firing %d concurrent investigations on %s (deadline %.0fs)"
          % (n, model_name, DEADLINE), flush=True)

    rows = await asyncio.gather(
        *[one(settings, i, model_name) for i in range(1, n + 1)]
    )
    sentry_sdk.flush(timeout=8)

    with OUT.open("a", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(json.dumps(row, ensure_ascii=False), flush=True)

    secs = sorted(r["secs"] for r in rows)
    print("\nwall clock: %.1fs" % (time.time() - started))
    print("per-investigation duration: %s" % secs)
    print("over 60s: %d/%d" % (sum(1 for s in secs if s >= 60), len(secs)))
    print("DRILL_DONE")


asyncio.run(main())
