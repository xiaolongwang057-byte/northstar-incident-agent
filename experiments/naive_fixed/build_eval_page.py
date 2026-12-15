#!/usr/bin/env python3
"""Build the public eval page (single self-contained HTML) from repeat_runs.jsonl."""
import json, statistics
from pathlib import Path

ROOT = Path("/home/ubuntu/northstar-incident-agent")
OUT = ROOT / "docs" / "eval" / "index.html"
ORG = "https://8878561e63cc.sentry.io/traces/trace/"
REPO = "https://github.com/xiaolongwang057-byte/northstar-incident-agent"
DEV = "https://dev.to/xiaolong_208ee1253b5cbd6d_51/i-traced-my-llm-incident-agent-with-sentry-the-fix-was-not-a-bigger-model-5cfe"
YOUTUBE = "https://youtu.be/tntBFe6MiL8"
EXPECTED = {"real_overlap": "overlap_collection", "upstream_gap": "upstream_collection_gap"}

runs = [json.loads(l) for l in (ROOT / "experiments/naive_fixed/repeat_runs.jsonl").read_text().splitlines() if l.strip()]

def correct(r):
    if r.get("error"):
        return False
    if r["fixture"] == "missing_manifest":
        return r["status"] == "insufficient_evidence"
    return r["status"] == "diagnosed" and r.get("diagnosis") == EXPECTED[r["fixture"]]

def stats(group):
    ok = sum(1 for r in group if correct(r))
    secs = sorted(r["secs"] for r in group if "secs" in r)
    toks = sorted(r["input_tokens"] for r in group if "input_tokens" in r)
    turns = sorted(r["turns"] for r in group if "turns" in r)
    def rng(v):
        return f"{statistics.median(v):g} (range {min(v):g}–{max(v):g})" if v else "—"
    return {"n": len(group), "ok": ok, "secs": rng(secs), "toks": rng(toks), "turns": rng(turns)}

fixtures = ["real_overlap", "upstream_gap", "missing_manifest"]
summary = {}
for fx in fixtures:
    for arm in ("naive", "runbook"):
        g = [r for r in runs if r["fixture"] == fx and r["arm"] == arm]
        summary[(fx, arm)] = stats(g)

def pct(s):
    return f"{s['ok']}/{s['n']}"

naive_total = sum(summary[(fx, "naive")]["ok"] for fx in fixtures)
naive_n = sum(summary[(fx, "naive")]["n"] for fx in fixtures)
rb_total = sum(summary[(fx, "runbook")]["ok"] for fx in fixtures)
rb_n = sum(summary[(fx, "runbook")]["n"] for fx in fixtures)

rows = []
for r in sorted(runs, key=lambda x: (x["fixture"], x["arm"], x["run"])):
    good = correct(r)
    cls = "ok" if good else "bad"
    verdict = "correct refusal" if r["fixture"] == "missing_manifest" and r["status"] == "insufficient_evidence" else r.get("diagnosis") or r["status"]
    trace = f"<a href=\"{ORG}{r['trace_id']}\" target=\"_blank\" rel=\"noopener\">{r['trace_id'][:8]}</a>" if r.get("trace_id") else "—"
    rows.append(
        f"<tr class=\"{cls}\"><td>{r['fixture']}</td><td>{r['arm']}</td><td>#{r['run']}</td>"
        f"<td><span class=\"pill {cls}\">{'PASS' if good else 'FAIL'}</span></td>"
        f"<td>{verdict}</td><td>{r.get('turns','—')}</td><td>{r.get('secs','—')}s</td>"
        f"<td>{r.get('input_tokens','—')}</td><td>{r.get('output_tokens','—')}</td><td>{trace}</td></tr>")

stat_rows = []
for fx in fixtures:
    for arm in ("naive", "runbook"):
        s = summary[(fx, arm)]
        stat_rows.append(
            f"<tr><td>{fx}</td><td>{arm}</td><td>{pct(s)}</td><td>{s['turns']}</td>"
            f"<td>{s['secs']}</td><td>{s['toks']}</td></tr>")

html = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>NorthStar Incident Agent — Public Eval Results</title>
<style>
:root {{ --bg:#0d0b16; --panel:#17131f; --ink:#eae6f5; --muted:#a49dbc; --accent:#8b7cf0; --ok:#2fbf71; --bad:#e5534b; --line:#2b2438; }}
* {{ box-sizing: border-box; }}
body {{ margin:0; background:var(--bg); color:var(--ink); font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif; }}
main {{ max-width:1180px; margin:0 auto; padding:32px 20px 60px; }}
h1 {{ font-size:26px; margin:0 0 6px; }}
h2 {{ font-size:19px; margin:36px 0 12px; color:var(--accent); }}
.sub {{ color:var(--muted); margin:0 0 20px; }}
a {{ color:var(--accent); }}
.cards {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(220px,1fr)); gap:14px; margin:22px 0; }}
.card {{ background:var(--panel); border:1px solid var(--line); border-radius:12px; padding:16px 18px; }}
.card .big {{ font-size:30px; font-weight:700; }}
.card .ok {{ color:var(--ok); }} .card .bad {{ color:var(--bad); }}
.card .label {{ color:var(--muted); font-size:13px; }}
table {{ width:100%; border-collapse:collapse; background:var(--panel); border-radius:10px; overflow:hidden; font-size:13.5px; }}
.scroll {{ overflow-x:auto; border:1px solid var(--line); border-radius:10px; }}
th, td {{ padding:8px 12px; text-align:left; border-bottom:1px solid var(--line); white-space:nowrap; }}
th {{ color:var(--muted); font-weight:600; font-size:12px; text-transform:uppercase; letter-spacing:.4px; }}
tr:last-child td {{ border-bottom:none; }}
.pill {{ padding:1px 8px; border-radius:20px; font-size:11px; font-weight:700; }}
.pill.ok {{ background:rgba(47,191,113,.15); color:var(--ok); }}
.pill.bad {{ background:rgba(229,83,75,.12); color:var(--bad); }}
tr.bad td {{ opacity:.75; }}
.note {{ background:var(--panel); border-left:3px solid var(--accent); padding:12px 16px; border-radius:0 10px 10px 0; color:var(--muted); }}
@media print {{ body {{ background:#fff; color:#111; }} .card, table, .note {{ background:#fff; border-color:#ccc; }} a {{ color:#3347bb; }} }}
</style>
</head>
<body>
<main>
<h1>NorthStar Incident Agent — Public Eval Results</h1>
<p class="sub">Local qwen3:8b (Ollama), temperature 0 · 3 incident fixtures × 2 arms × {rb_n // 3} repeated runs · every row links to its real Sentry trace</p>
<p><a href="{REPO}">GitHub repo</a> · <a href="{DEV}">DEV article</a> · <a href="{YOUTUBE}">50s video</a></p>

<div class="cards">
<div class="card"><div class="big bad">{naive_total}/{naive_n}</div><div class="label">naive correct verdicts (its only passes are correct refusals on the incomplete-evidence fixture)</div></div>
<div class="card"><div class="big ok">{rb_total}/{rb_n}</div><div class="label">runbook correct verdicts across all three fixtures</div></div>
<div class="card"><div class="big">{len(runs)}</div><div class="label">traced investigations, one Sentry trace per run</div></div>
</div>

<h2>Per-fixture statistics (median, with full range)</h2>
<div class="scroll"><table>
<thead><tr><th>Fixture</th><th>Arm</th><th>Correct</th><th>Turns</th><th>Wall time (s)</th><th>Input tokens</th></tr></thead>
<tbody>{''.join(stat_rows)}</tbody>
</table></div>

<h2>Every run, every trace</h2>
<div style="margin-bottom:10px;font-size:13px">
  <select id="fFixture"><option value="">All fixtures</option><option>real_overlap</option><option>upstream_gap</option><option>missing_manifest</option></select>
  <select id="fArm"><option value="">Both arms</option><option>naive</option><option>runbook</option></select>
  <select id="fStatus"><option value="">Any outcome</option><option>diagnosed</option><option>budget_exhausted</option><option>insufficient_evidence</option></select>
  <button id="btnCompare" style="margin-left:8px">Compare naive vs runbook (same fixture)</button>
</div>
<div class="scroll"><table>
<thead><tr><th>Fixture</th><th>Arm</th><th>Run</th><th>Verdict</th><th>Detail</th><th>Turns</th><th>Time</th><th>In tok</th><th>Out tok</th><th>Sentry trace</th></tr></thead>
<tbody>{''.join(rows)}</tbody>
</table></div>

<h2>Method</h2>
<p class="note">naive arm: original prompt, original duplicate feedback, untouched. runbook arm: diagnosis enum + deterministic evidence rule + anti-loop feedback. Same fixtures, same model, same temperature. real_overlap and upstream_gap are diagnosed only when both status and diagnosis match the evidence; missing_manifest passes only when the agent refuses with insufficient_evidence. Raw data: experiments/naive_fixed/repeat_runs.jsonl in the repo.</p>
</main>
<script>
function applyFilter(){{
  const f=document.getElementById('fFixture').value,a=document.getElementById('fArm').value,st=document.getElementById('fStatus').value;
  document.querySelectorAll('tbody tr').forEach(tr=>{{
    let ok=true;
    if(f&&tr.dataset.fixture!==f)ok=false;
    if(a&&tr.dataset.arm!==a)ok=false;
    if(st&&tr.dataset.outcome!==st)ok=false;
    tr.style.display=ok?'':'none';
  }});
}}
['fFixture','fArm','fStatus'].forEach(id=>document.getElementById(id).addEventListener('change',applyFilter));
document.getElementById('btnCompare').addEventListener('click',()=>{{
  const f=document.getElementById('fFixture').value||'real_overlap';
  document.getElementById('fFixture').value=f;
  document.getElementById('fArm').value='';
  document.getElementById('fStatus').value='';
  applyFilter();
}});
</script>
</body>
</html>"""
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(html)
print("written:", OUT, len(html), "bytes;", len(runs), "runs; naive", naive_total, "/", naive_n, "runbook", rb_total, "/", rb_n)
