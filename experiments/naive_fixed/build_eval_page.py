#!/usr/bin/env python3
"""Build the public eval page (single self-contained HTML).

Inputs (same directory):
  repeat_runs.jsonl   qwen3:8b, naive + runbook arms, 60 runs
  scale_runs.jsonl    qwen3:14b, naive arm only, 30 runs (scale control)
  ../alert_drill/drill_runs.jsonl   concurrency-drill runs (optional)
  extra_traces.json                 traces cited in the post with no JSONL row

Run from anywhere: paths are resolved relative to this file.
"""
import json
import statistics
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "docs" / "eval" / "index.html"
# Each row links to a static export of its span tree, so the numbers can be
# checked without Sentry access. The Sentry UI link needs org access.
TRACE_DIR = "traces/"
SENTRY_UI = "https://8878561e63cc.sentry.io/explore/traces/trace/"
REPO = "https://github.com/xiaolongwang057-byte/northstar-incident-agent"
DEV = "https://dev.to/xiaolong_208ee1253b5cbd6d_51/i-traced-my-llm-incident-agent-with-sentry-the-fix-was-not-a-bigger-model-5cfe"
YOUTUBE = "https://youtu.be/tntBFe6MiL8"
EXPECTED = {"real_overlap": "overlap_collection", "upstream_gap": "upstream_collection_gap"}
FIXTURES = ["real_overlap", "upstream_gap", "missing_manifest"]
SMALL = "qwen3:8b"
LARGE = "qwen3:14b"
DRILL = HERE.parent / "alert_drill" / "drill_runs.jsonl"
EXTRA = HERE / "extra_traces.json"


def load(name, default_model):
    path = HERE / name
    if not path.exists():
        return []
    out = []
    for line in path.read_text().splitlines():
        if line.strip():
            row = json.loads(line)
            row.setdefault("model", default_model)
            out.append(row)
    return out


runs = load("repeat_runs.jsonl", SMALL) + load("scale_runs.jsonl", LARGE)


def cited():
    """Traces the post links that are not part of the 90-run dataset."""
    out = []
    if DRILL.exists():
        for line in DRILL.read_text().splitlines():
            if line.strip():
                row = json.loads(line)
                out.append(
                    {
                        "what": f"Concurrency drill, run #{row.get('idx')}",
                        "trace_id": row["trace_id"],
                        "turns": row.get("turns", "—"),
                        "secs": row.get("secs"),
                        "note": row.get("status", ""),
                    }
                )
    if EXTRA.exists():
        for row in json.loads(EXTRA.read_text()):
            out.append(
                {
                    "what": row.get("label", "extra trace"),
                    "trace_id": row["trace_id"],
                    "turns": "—",
                    "secs": None,
                    "note": "no JSONL row",
                }
            )
    return out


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


def group_runs(model, fixture, arm):
    return [
        r for r in runs
        if r["model"] == model and r["fixture"] == fixture and r["arm"] == arm
    ]


def totals(model, arm):
    g = [r for r in runs if r["model"] == model and r["arm"] == arm]
    return sum(1 for r in g if correct(r)), len(g)


naive8_ok, naive8_n = totals(SMALL, "naive")
rb8_ok, rb8_n = totals(SMALL, "runbook")
naive14_ok, naive14_n = totals(LARGE, "naive")
diag14 = [r for r in runs if r["model"] == LARGE and r["fixture"] != "missing_manifest"]
diag14_ok = sum(1 for r in diag14 if correct(r))
refuse14 = [r for r in runs if r["model"] == LARGE and r["fixture"] == "missing_manifest"]
refuse14_ok = sum(1 for r in refuse14 if correct(r))

rows = []
for r in sorted(runs, key=lambda x: (x["model"], x["fixture"], x["arm"], x["run"])):
    good = correct(r)
    cls = "ok" if good else "bad"
    verdict = (
        "correct refusal"
        if r["fixture"] == "missing_manifest" and r["status"] == "insufficient_evidence"
        else r.get("diagnosis") or r["status"]
    )
    trace = (
        f'<a href="{TRACE_DIR}{r["trace_id"]}.html">{r["trace_id"][:8]}</a>'
        f' <a class="ui" href="{SENTRY_UI}{r["trace_id"]}/" target="_blank" rel="noopener noreferrer"'
        f' title="same trace in the Sentry UI (requires access to this org)">Sentry</a>'
        if r.get("trace_id") else "—"
    )
    rows.append(
        f'<tr class="{cls}" data-fixture="{r["fixture"]}" data-arm="{r["arm"]}" '
        f'data-outcome="{r["status"]}" data-model="{r["model"]}">'
        f'<td>{r["model"]}</td><td>{r["fixture"]}</td><td>{r["arm"]}</td><td>#{r["run"]}</td>'
        f'<td><span class="pill {cls}">{"PASS" if good else "FAIL"}</span></td>'
        f'<td>{verdict}</td><td>{r.get("turns", "—")}</td><td>{r.get("secs", "—")}s</td>'
        f'<td>{r.get("input_tokens", "—")}</td><td>{r.get("output_tokens", "—")}</td>'
        f'<td>{trace}</td></tr>'
    )

stat_rows = []
for model in (SMALL, LARGE):
    for fx in FIXTURES:
        for arm in ("naive", "runbook"):
            g = group_runs(model, fx, arm)
            if not g:
                continue
            s = stats(g)
            stat_rows.append(
                f'<tr><td>{model}</td><td>{fx}</td><td>{arm}</td>'
                f'<td>{s["ok"]}/{s["n"]}</td><td>{s["turns"]}</td>'
                f'<td>{s["secs"]}</td><td>{s["toks"]}</td></tr>'
            )

cited_rows = []
for r in cited():
    link = (
        f'<a href="{TRACE_DIR}{r["trace_id"]}.html">{r["trace_id"][:8]}</a>'
        f' <a class="ui" href="{SENTRY_UI}{r["trace_id"]}/" target="_blank" rel="noopener noreferrer"'
        f' title="same trace in the Sentry UI (requires access to this org)">Sentry</a>'
    )
    secs = f'{r["secs"]}s' if r["secs"] is not None else "—"
    cited_rows.append(
        f'<tr><td>{r["what"]}</td><td>{link}</td><td>{r["turns"]}</td>'
        f'<td>{secs}</td><td>{r["note"]}</td></tr>'
    )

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
a.ui {{ font-size:11px; opacity:.7; }}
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
select, button {{ background:var(--panel); color:var(--ink); border:1px solid var(--line); border-radius:6px; padding:4px 8px; font:inherit; font-size:13px; }}
button {{ cursor:pointer; }}
button:hover {{ border-color:var(--accent); }}
@media print {{ body {{ background:#fff; color:#111; }} .card, table, .note {{ background:#fff; border-color:#ccc; }} a {{ color:#3347bb; }} }}
</style>
</head>
<body>
<main>
<h1>NorthStar Incident Agent — Public Eval Results</h1>
<p class="sub">Local Ollama, temperature 0 · {len(runs)} traced investigations · qwen3:8b (naive + runbook, 60 runs) and qwen3:14b (naive only, 30 runs) · every row links to a static export of its Sentry span tree, no login needed</p>
<p><a href="{REPO}" target="_blank" rel="noopener noreferrer">GitHub repo</a> · <a href="{DEV}" target="_blank" rel="noopener noreferrer">DEV article</a> · <a href="{YOUTUBE}" target="_blank" rel="noopener noreferrer">demo video</a></p>

<div class="cards">
<div class="card"><div class="big bad">{naive8_ok}/{naive8_n}</div><div class="label">qwen3:8b naive correct verdicts — its only passes are correct refusals on the incomplete-evidence fixture</div></div>
<div class="card"><div class="big ok">{rb8_ok}/{rb8_n}</div><div class="label">qwen3:8b runbook correct verdicts across all three fixtures</div></div>
<div class="card"><div class="big bad">{diag14_ok}/{len(diag14)}</div><div class="label">qwen3:14b naive on the diagnosable incidents — a bigger model does not fix the loop</div></div>
<div class="card"><div class="big ok">{refuse14_ok}/{len(refuse14)}</div><div class="label">qwen3:14b naive still refuses correctly when evidence is missing</div></div>
</div>

<h2>The scale control: 8B vs 14B, same naive arm</h2>
<p class="note">Both models invent the same non-existent diagnosis, <code>snapshot_universe_mismatch</code>. The 8B loops until the turn budget runs out (budget_exhausted); the 14B makes its three tool calls and submits an invented diagnosis on the first try — no retries, no loop (protocol_failed). Median wall time on 14B naive: real_overlap 39.2s, upstream_gap 37.55s (means 46.7s / 40.2s — one 96.3s outlier pulls the mean up). Median input tokens on real_overlap: 2,452 (14B naive) vs 5,200 (8B naive). On upstream_gap, after rejection, the 14B swaps to collection_missing — a real manifest field, but not a legal diagnosis. Raw transcripts: experiments/naive_fixed/diag_raw.txt — two diagnostic re-runs written by diag_14b.py with sentry_enabled=False, so the trace id printed at the bottom of each dump is a local id that was never sent to Sentry. The dataset traces 935b16dba5e74591a4e56afd59dbd858 (8B real_overlap) and 95e71403daf2425c828fc33282d664ac (14B upstream_gap) carry the same per-turn input/output tokens in the same order, with the same tool sequence; temperature 0 makes the runs deterministic, so the dump and the traced run are identical turn for turn. Per-run numbers: scale_14b_summary.json.</p>

<h2>Per-fixture statistics (median, with full range)</h2>
<div class="scroll"><table>
<thead><tr><th>Model</th><th>Fixture</th><th>Arm</th><th>Correct</th><th>Turns</th><th>Wall time (s)</th><th>Input tokens</th></tr></thead>
<tbody>{''.join(stat_rows)}</tbody>
</table></div>

<h2>Every run, every trace</h2>
<div style="margin-bottom:10px;font-size:13px">
  <select id="fModel" aria-label="Filter by model"><option value="">Both models</option><option value="{SMALL}">qwen3:8b</option><option value="{LARGE}">qwen3:14b</option></select>
  <select id="fFixture" aria-label="Filter by fixture"><option value="">All fixtures</option><option>real_overlap</option><option>upstream_gap</option><option>missing_manifest</option></select>
  <select id="fArm" aria-label="Filter by arm"><option value="">Both arms</option><option>naive</option><option>runbook</option></select>
  <select id="fStatus" aria-label="Filter by outcome"><option value="">Any outcome</option><option>diagnosed</option><option>budget_exhausted</option><option>protocol_failed</option><option>insufficient_evidence</option></select>
  <button id="btnCompare" style="margin-left:8px">Compare naive vs runbook (same fixture)</button>
  <button id="btnScale">Compare 8B vs 14B (naive)</button>
</div>
<div class="scroll"><table>
<thead><tr><th>Model</th><th>Fixture</th><th>Arm</th><th>Run</th><th>Verdict</th><th>Detail</th><th>Turns</th><th>Time</th><th>In tok</th><th>Out tok</th><th>Sentry trace</th></tr></thead>
<tbody>{''.join(rows)}</tbody>
</table></div>

<h2>Traces cited in the post that are outside the 90-run dataset</h2>
<p class="note">The concurrency drill behind the alert section and the Conversations seeding run in Postscript 2 are not part of the dataset above, but they are exported the same way, so the ids in the article open without a login too. The post cites the four drill runs at 161.0s / 164.2s / 153.4s / 157.2s; the earlier 132.2s / 125.0s / 135.9s / 128.4s batch is listed for completeness. The seeding run has no JSONL row, so its page reports what the spans say instead of reconciling against a log line.</p>
<div class="scroll"><table>
<thead><tr><th>What</th><th>Sentry trace</th><th>Turns</th><th>Wall time</th><th>Outcome</th></tr></thead>
<tbody>{''.join(cited_rows)}</tbody>
</table></div>

<h2>Method</h2>
<p class="note">naive arm: original prompt, original duplicate feedback, untouched. runbook arm: diagnosis enum + deterministic evidence rule + anti-loop feedback. Same fixtures, same temperature, same machine. real_overlap and upstream_gap are diagnosed only when both status and diagnosis match the sealed evidence; missing_manifest passes only when the agent refuses with insufficient_evidence. The 14B control runs the naive arm only, since that is the arm the article's claim is about. Raw data: experiments/naive_fixed/repeat_runs.jsonl (8B) and experiments/naive_fixed/scale_runs.jsonl (14B) in the repo. Excluded: three Conversations plumbing checks that used the deterministic mock policy in demo_traced.py (gen_ai.provider.name=mock) — they are not in this dataset and are not linked here; the northstar.token_source tag on them is redacted by Sentry's sensitive-key scrubber, so filter on the provider instead. Every trace id in the table above opens a static span export written by experiments/naive_fixed/export_spans.py, so each number on this page can be checked without access to the Sentry org.</p>
</main>
<script>
function applyFilter(){{
  const m=document.getElementById('fModel').value,f=document.getElementById('fFixture').value,
        a=document.getElementById('fArm').value,st=document.getElementById('fStatus').value;
  document.querySelectorAll('tbody tr[data-fixture]').forEach(tr=>{{
    let ok=true;
    if(m&&tr.dataset.model!==m)ok=false;
    if(f&&tr.dataset.fixture!==f)ok=false;
    if(a&&tr.dataset.arm!==a)ok=false;
    if(st&&tr.dataset.outcome!==st)ok=false;
    tr.style.display=ok?'':'none';
  }});
}}
['fModel','fFixture','fArm','fStatus'].forEach(id=>document.getElementById(id).addEventListener('change',applyFilter));
document.getElementById('btnCompare').addEventListener('click',()=>{{
  document.getElementById('fModel').value='{SMALL}';
  document.getElementById('fFixture').value=document.getElementById('fFixture').value||'real_overlap';
  document.getElementById('fArm').value='';
  document.getElementById('fStatus').value='';
  applyFilter();
}});
document.getElementById('btnScale').addEventListener('click',()=>{{
  document.getElementById('fModel').value='';
  document.getElementById('fArm').value='naive';
  document.getElementById('fStatus').value='';
  applyFilter();
}});
</script>
</body>
</html>"""

OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(html)
print(
    "written:", OUT, len(html), "bytes;", len(runs), "runs;",
    "8B naive", naive8_ok, "/", naive8_n,
    "8B runbook", rb8_ok, "/", rb8_n,
    "14B naive", naive14_ok, "/", naive14_n,
    "14B diagnosable", diag14_ok, "/", len(diag14),
)
