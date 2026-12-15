"""Scale arm: does a BIGGER model fix the naive agent?

Same fixtures, same naive prompt, same scheduler — only the model changes.
If qwen3:14b naive still fails, the article's title stops being an
assertion and becomes a measured result.

Run on the machine that serves Ollama:
    python experiments\\naive_fixed\\scale_arm.py qwen3:14b

Nothing here is assumed: the script records whatever happens, including
the case where the bigger model succeeds. Falsification condition for the
article's title is naive == 30/30 on this arm.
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

FIXTURES = ["real_overlap", "upstream_gap", "missing_manifest"]
REPEATS = 10
OUT = ROOT / "experiments" / "naive_fixed" / "scale_runs.jsonl"

# the legal vocabulary, used only to detect invented diagnosis names
LEGAL = {"overlap_collection", "upstream_collection_gap", "insufficient_evidence"}


def trace_tokens(trace):
    inp = out = 0
    for s in trace["spans"]:
        d = s.get("data") or {}
        if d.get("gen_ai.operation.name") == "chat":
            inp += int(d.get("gen_ai.usage.input_tokens") or 0)
            out += int(d.get("gen_ai.usage.output_tokens") or 0)
    return inp, out


async def one(settings, fixture, model_name, idx):
    """Naive arm only: no prompt patch, no scheduler patch."""
    model = OpenAICompatibleModel(settings)
    t0 = time.time()
    result, trace = await run_traced_investigation(
        model, ROOT / "fixtures" / fixture,
        settings=settings, sentry_enabled=True)
    sentry_sdk.flush(timeout=3)
    inp, out = trace_tokens(trace)
    diag = result.diagnosis
    return {
        "model": model_name, "fixture": fixture, "arm": "naive", "run": idx,
        "status": result.status, "diagnosis": diag,
        "invented_diagnosis": bool(diag) and diag not in LEGAL,
        "turns": result.turns, "tool_calls": result.tool_calls,
        "secs": round(time.time() - t0, 1),
        "input_tokens": inp, "output_tokens": out,
        "trace_id": trace["trace_id"],
    }


async def main():
    model_name = sys.argv[1] if len(sys.argv) > 1 else "qwen3:14b"
    load_dotenv(dotenv_path=ROOT / ".env", override=False)
    base = Settings.from_env()
    settings = replace(base, model=model_name)
    init_sentry(settings.sentry_dsn, telemetry_model(settings.model), "openai")

    done = set()
    if OUT.exists():
        for line in OUT.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                done.add((r["model"], r["fixture"], r["run"]))

    with OUT.open("a", encoding="utf-8") as f:
        for fixture in FIXTURES:
            for i in range(1, REPEATS + 1):
                if (model_name, fixture, i) in done:
                    continue
                try:
                    r = await one(settings, fixture, model_name, i)
                except Exception as e:
                    r = {"model": model_name, "fixture": fixture, "arm": "naive",
                         "run": i, "error": str(e)[:200]}
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
                f.flush()
                print("%s %s #%d -> %s %s" % (
                    model_name, fixture, i, r.get("status"),
                    r.get("diagnosis") or r.get("error") or ""), flush=True)

    # summary for this model
    rows = [json.loads(l) for l in OUT.read_text(encoding="utf-8").splitlines() if l.strip()]
    rows = [r for r in rows if r.get("model") == model_name and "error" not in r]
    total_correct = 0
    print("\n=== %s naive summary ===" % model_name)
    for fixture in FIXTURES:
        rs = [r for r in rows if r["fixture"] == fixture]
        if not rs:
            continue
        correct = sum(1 for r in rs
                      if r["status"] == "diagnosed" and not r["invented_diagnosis"])
        total_correct += correct
        invented = sum(1 for r in rs if r["invented_diagnosis"])
        refused = sum(1 for r in rs if r["status"] != "diagnosed")
        avg_turns = sum(r["turns"] for r in rs) / len(rs)
        avg_in = sum(r["input_tokens"] for r in rs) / len(rs)
        print("%-18s correct %d/%d | invented name %d | no diagnosis %d | "
              "avg turns %.1f | avg input tokens %.0f" % (
                  fixture, correct, len(rs), invented, refused, avg_turns, avg_in))
    print("TOTAL correct: %d/%d  (title holds unless this is %d)" % (
        total_correct, len(rows), len(rows)))
    print("SCALE_ARM_DONE")


asyncio.run(main())
