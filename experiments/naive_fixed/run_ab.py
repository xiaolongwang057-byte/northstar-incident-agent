import asyncio, json, sys, time
from pathlib import Path
sys.path.insert(0, "/home/ubuntu/northstar-incident-agent")
from dotenv import load_dotenv
from agent.config import Settings
from agent.model import OpenAICompatibleModel
from agent import investigation as inv

ROOT = Path("/home/ubuntu/northstar-incident-agent")
FIXTURE = ROOT / "fixtures" / "real_overlap"
REPEATS = 3

FIXED_PROMPT = inv.SYSTEM_PROMPT + (
    " Valid diagnosis values: overlap_collection, upstream_collection_gap. "
    "No other diagnosis string is accepted. "
    "When all four tools are complete, submit_diagnosis immediately."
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

async def one(settings, arm, idx):
    original_prompt = inv.SYSTEM_PROMPT
    original_scheduler = inv._Scheduler
    if arm == "fixed":
        inv.SYSTEM_PROMPT = FIXED_PROMPT
        inv._Scheduler = FixedScheduler
    try:
        model = OpenAICompatibleModel(settings)
        t0 = time.time()
        r = await inv.investigate(model, FIXTURE, settings=settings)
        return {
            "arm": arm, "run": idx, "status": r.status,
            "diagnosis": r.diagnosis, "turns": r.turns,
            "tool_calls": r.tool_calls, "secs": round(time.time()-t0, 1),
            "action_log": r.action_log,
        }
    finally:
        inv.SYSTEM_PROMPT = original_prompt
        inv._Scheduler = original_scheduler

async def main():
    load_dotenv(dotenv_path=ROOT / ".env", override=False)
    settings = Settings.from_env()
    results = []
    for arm in ("naive", "fixed"):
        for i in range(1, REPEATS+1):
            r = await one(settings, arm, i)
            results.append(r)
            print("%s #%d -> %s | diagnosis=%s | turns=%d | %.1fs" % (
                arm, i, r["status"], r["diagnosis"], r["turns"], r["secs"]), flush=True)
    out = ROOT / "experiments" / "naive_fixed" / "ab_results.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1))
    print("saved:", out)

asyncio.run(main())
