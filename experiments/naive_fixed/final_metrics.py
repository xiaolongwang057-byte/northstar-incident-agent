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
        if result == "duplicate_tool_call":
            return DUPLICATE_FEEDBACK
        return result

def trace_tokens(trace):
    inp = out = 0
    for s in trace["spans"]:
        d = s.get("data") or {}
        if d.get("gen_ai.operation.name") == "chat":
            inp += int(d.get("gen_ai.usage.input_tokens") or 0)
            out += int(d.get("gen_ai.usage.output_tokens") or 0)
    return inp, out

async def one(settings, fixture, arm):
    original_prompt = inv.SYSTEM_PROMPT
    original_scheduler = inv._Scheduler
    if arm == "fixed2":
        inv.SYSTEM_PROMPT = FIXED_PROMPT
        inv._Scheduler = FixedScheduler
    try:
        model = OpenAICompatibleModel(settings)
        t0 = time.time()
        result, trace = await run_traced_investigation(
            model, ROOT / "fixtures" / fixture,
            settings=settings, sentry_enabled=True)
        sentry_sdk.flush(timeout=5)
        secs = round(time.time()-t0, 1)
        inp, out = trace_tokens(trace)
        dest = ROOT / "experiments" / "naive_fixed" / ("trace_%s_%s.json" % (fixture, arm))
        dest.write_text(json.dumps(trace, ensure_ascii=False, indent=1))
        return {"fixture": fixture, "arm": arm, "status": result.status,
                "diagnosis": result.diagnosis, "turns": result.turns,
                "tool_calls": result.tool_calls, "secs": secs,
                "input_tokens": inp, "output_tokens": out,
                "trace_id": trace["trace_id"],
                "telemetry_error": trace["telemetry_error"]}
    finally:
        inv.SYSTEM_PROMPT = original_prompt
        inv._Scheduler = original_scheduler

async def main():
    load_dotenv(dotenv_path=ROOT / ".env", override=False)
    settings = Settings.from_env()
    init_sentry(settings.sentry_dsn, telemetry_model(settings.model), "openai")
    results = []
    for fixture in FIXTURES:
        for arm in ("naive", "fixed2"):
            try:
                r = await one(settings, fixture, arm)
            except Exception as e:
                r = {"fixture": fixture, "arm": arm, "error": str(e)[:200]}
            results.append(r)
            print(json.dumps(r, ensure_ascii=False), flush=True)
    out = ROOT / "experiments" / "naive_fixed" / "final_metrics.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1))
    print("saved:", out)

asyncio.run(main())
