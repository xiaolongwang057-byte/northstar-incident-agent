import asyncio, json, sys, time
from pathlib import Path
sys.path.insert(0, "/home/ubuntu/northstar-incident-agent")
import sentry_sdk
from dotenv import load_dotenv
from agent.config import Settings
from agent.model import OpenAICompatibleModel
from agent import investigation as inv
from agent.traced_investigation import run_traced_investigation
from agent.telemetry import init_sentry, telemetry_model

ROOT = Path("/home/ubuntu/northstar-incident-agent")
FIXTURES = ["real_overlap", "upstream_gap", "missing_manifest"]
REPEATS = 10

FIXED_PROMPT = inv.SYSTEM_PROMPT + (
    " Valid diagnosis values: overlap_collection, upstream_collection_gap. "
    "No other diagnosis string is accepted. "
    "When all four tools are complete, submit_diagnosis immediately. "
    "Diagnosis rule from evidence counts: "
    "if overlap > 0 and collection_missing == 0, diagnosis is overlap_collection; "
    "if collection_missing > 0 and overlap == 0, diagnosis is upstream_collection_gap."
)
DUPLICATE_FEEDBACK = (
    "duplicate_tool_call: this tool is already complete. "
    "Use current evidence to submit_diagnosis "
    "(allowed: overlap_collection, upstream_collection_gap) or request_stop."
)

class FixedScheduler(inv._Scheduler):
    async def call(self, tool):
        result = await super().call(tool)
        return DUPLICATE_FEEDBACK if result == "duplicate_tool_call" else result

def trace_tokens(trace):
    inp = out = 0
    for s in trace["spans"]:
        d = s.get("data") or {}
        if d.get("gen_ai.operation.name") == "chat":
            inp += int(d.get("gen_ai.usage.input_tokens") or 0)
            out += int(d.get("gen_ai.usage.output_tokens") or 0)
    return inp, out

async def one(settings, fixture, arm, idx):
    original_prompt = inv.SYSTEM_PROMPT
    original_scheduler = inv._Scheduler
    if arm == "runbook":
        inv.SYSTEM_PROMPT = FIXED_PROMPT
        inv._Scheduler = FixedScheduler
    try:
        model = OpenAICompatibleModel(settings)
        t0 = time.time()
        result, trace = await run_traced_investigation(
            model, ROOT / "fixtures" / fixture,
            settings=settings, sentry_enabled=True)
        sentry_sdk.flush(timeout=3)
        inp, out = trace_tokens(trace)
        return {"fixture": fixture, "arm": arm, "run": idx,
                "status": result.status, "diagnosis": result.diagnosis,
                "turns": result.turns, "tool_calls": result.tool_calls,
                "secs": round(time.time()-t0, 1),
                "input_tokens": inp, "output_tokens": out,
                "trace_id": trace["trace_id"]}
    finally:
        inv.SYSTEM_PROMPT = original_prompt
        inv._Scheduler = original_scheduler

async def main():
    load_dotenv(dotenv_path=ROOT / ".env", override=False)
    settings = Settings.from_env()
    init_sentry(settings.sentry_dsn, telemetry_model(settings.model), "openai")
    out = ROOT / "experiments" / "naive_fixed" / "repeat_runs.jsonl"
    done = set()
    if out.exists():
        for line in out.read_text().splitlines():
            r = json.loads(line)
            done.add((r["fixture"], r["arm"], r["run"]))
    with out.open("a") as f:
        for fixture in FIXTURES:
            for arm in ("naive", "runbook"):
                for i in range(1, REPEATS+1):
                    if (fixture, arm, i) in done:
                        continue
                    try:
                        r = await one(settings, fixture, arm, i)
                    except Exception as e:
                        r = {"fixture": fixture, "arm": arm, "run": i, "error": str(e)[:200]}
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
                    f.flush()
                    print("%s %s #%d -> %s %s" % (fixture, arm, i, r.get("status"), r.get("diagnosis") or ""), flush=True)
    print("ALL_DONE")

asyncio.run(main())
