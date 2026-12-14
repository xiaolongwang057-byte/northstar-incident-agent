import asyncio, json, sys, time
from pathlib import Path
sys.path.insert(0, "/home/ubuntu/northstar-incident-agent")
from dotenv import load_dotenv
from agent.config import Settings
from agent.model import OpenAICompatibleModel
from agent import investigation as inv

ROOT = Path("/home/ubuntu/northstar-incident-agent")
FIXTURE = ROOT / "fixtures" / "real_overlap"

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

class Rec:
    def __init__(self, inner):
        self.inner = inner
        self.log = []
    async def complete(self, messages, *, timeout):
        c = await self.inner.complete(messages, timeout=timeout)
        self.log.append(c.content)
        return c

async def one(settings, idx):
    original_prompt = inv.SYSTEM_PROMPT
    original_scheduler = inv._Scheduler
    inv.SYSTEM_PROMPT = FIXED_PROMPT
    inv._Scheduler = FixedScheduler
    try:
        rec = Rec(OpenAICompatibleModel(settings))
        t0 = time.time()
        r = await inv.investigate(rec, FIXTURE, settings=settings)
        return {"arm": "fixed2", "run": idx, "status": r.status,
                "diagnosis": r.diagnosis, "turns": r.turns,
                "tool_calls": r.tool_calls, "secs": round(time.time()-t0,1),
                "raw_actions": rec.log, "action_log": r.action_log}
    finally:
        inv.SYSTEM_PROMPT = original_prompt
        inv._Scheduler = original_scheduler

async def main():
    load_dotenv(dotenv_path=ROOT / ".env", override=False)
    settings = Settings.from_env()
    results = []
    for i in range(1, 4):
        r = await one(settings, i)
        results.append(r)
        print("fixed2 #%d -> %s | diagnosis=%s | turns=%d | %.1fs" % (
            i, r["status"], r["diagnosis"], r["turns"], r["secs"]), flush=True)
        print("  last raw:", r["raw_actions"][-1][:160], flush=True)
    out = ROOT / "experiments" / "naive_fixed" / "fixed2_results.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=1))
    print("saved:", out)

asyncio.run(main())
