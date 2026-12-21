#!/usr/bin/env python3
"""Export every cited trace's span tree from Sentry into a static HTML page.

Why this exists: the Sentry UI links need access to the org, so a reader
without it cannot open a single trace. These pages carry the same span rows
(op, description, duration, input/output tokens, timestamp) pulled from the
Sentry API, so turns, token sums, tool kinds and root duration can be checked
against the JSONL row without a login.

Inputs:
  repeat_runs.jsonl                 qwen3:8b, naive + runbook arms, 60 runs
  scale_runs.jsonl                  qwen3:14b, naive arm only, 30 runs
  ../alert_drill/drill_runs.jsonl   concurrency-drill runs (optional)
  extra_traces.json                 traces cited in the post with no JSONL row

Output:
  docs/eval/traces/<trace_id>.html   one self-contained page per trace

Run from anywhere; paths resolve relative to this file.

Env:
  SENTRY_AUTH_TOKEN   required, org:read + project:read
  SENTRY_ORG          optional, defaults to this project's org slug
  SENTRY_START/END    optional ISO window, defaults to the experiment window
"""
import html
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT_DIR = ROOT / "docs" / "eval" / "traces"
DRILL = HERE.parent / "alert_drill" / "drill_runs.jsonl"
EXTRA = HERE / "extra_traces.json"

ORG = os.environ.get("SENTRY_ORG", "8878561e63cc")
TOKEN = os.environ.get("SENTRY_AUTH_TOKEN", "")
START = os.environ.get("SENTRY_START", "2026-12-01T00:00:00")
END = os.environ.get("SENTRY_END", "2026-12-18T00:00:00")
API = f"https://sentry.io/api/0/organizations/{ORG}/events/"
SENTRY_UI = f"https://{ORG}.sentry.io/explore/traces/trace/"
FIELDS = [
    "span.op",
    "span.description",
    "span.duration",
    "timestamp",
    "gen_ai.usage.input_tokens",
    "gen_ai.usage.output_tokens",
    "gen_ai.request.model",
    "gen_ai.provider.name",
    "gen_ai.conversation.id",
]
RECORDED_FIELDS = ("turns", "input_tokens", "output_tokens", "tool_calls", "secs")


def load(name, default_model):
    path = HERE / name
    rows = []
    if not path.exists():
        return rows
    for line in path.read_text().splitlines():
        if line.strip():
            row = json.loads(line)
            row.setdefault("model", default_model)
            rows.append(row)
    return rows


def load_drill():
    rows = []
    if not DRILL.exists():
        return rows
    for line in DRILL.read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        row["arm"] = "naive, concurrency drill"
        row["run"] = row.get("idx")
        rows.append(row)
    return rows


def load_extra():
    if not EXTRA.exists():
        return []
    return json.loads(EXTRA.read_text())


def fetch_spans(trace_id):
    params = {
        "dataset": "spans",
        "query": f"trace:{trace_id}",
        "per_page": "100",
        "start": START,
        "end": END,
    }
    url = API + "?" + urllib.parse.urlencode(params) + "".join(
        "&field=" + urllib.parse.quote(f) for f in FIELDS
    )
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "User-Agent": "northstar-eval-export",
        },
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        payload = json.load(response)
    return payload.get("data", [])


def summarise(spans):
    chat = [s for s in spans if (s.get("span.op") or "").endswith("gen_ai.chat")]
    tools = [s for s in spans if (s.get("span.op") or "").endswith("execute_tool")]
    roots = [s for s in spans if (s.get("span.op") or "").endswith("invoke_agent")]
    tool_names = sorted(
        {
            (s.get("span.description") or "").replace("execute_tool ", "").strip()
            for s in tools
        }
    )
    return {
        "n_spans": len(spans),
        "n_chat": len(chat),
        "tool_names": tool_names,
        "in_sum": sum(int(s.get("gen_ai.usage.input_tokens") or 0) for s in chat),
        "out_sum": sum(int(s.get("gen_ai.usage.output_tokens") or 0) for s in chat),
        "root_ms": max((float(s.get("span.duration") or 0) for s in roots), default=0.0),
        "model": next(
            (s.get("gen_ai.request.model") for s in chat if s.get("gen_ai.request.model")),
            "—",
        ),
        "provider": next(
            (s.get("gen_ai.provider.name") for s in chat if s.get("gen_ai.provider.name")),
            "—",
        ),
        "conversation": next(
            (s.get("gen_ai.conversation.id") for s in spans if s.get("gen_ai.conversation.id")),
            None,
        ),
    }


def check(label, observed, recorded, tolerance=None):
    if recorded is None:
        return f"<tr><td>{label}</td><td>{observed}</td><td>—</td><td>—</td></tr>"
    if tolerance is not None:
        delta = abs(float(observed) - float(recorded))
        ok = delta <= tolerance
        mark = f"✓ (Δ {delta:.2f}s)" if ok else "✗"
    else:
        ok = str(observed) == str(recorded)
        mark = "✓" if ok else "✗"
    return (
        f"<tr><td>{label}</td><td>{observed}</td><td>{recorded}</td>"
        f'<td class="{"ok" if ok else "bad"}">{mark}</td></tr>'
    )


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Trace {short} — NorthStar eval</title>
<style>
:root {{ color-scheme: dark; }}
body {{ margin:0; padding:24px; background:#12141a; color:#e6e8ee;
  font:14px/1.55 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; }}
main {{ max-width:1080px; margin:0 auto; }}
h1 {{ font-size:20px; margin:0 0 4px; }}
h2 {{ font-size:16px; margin:24px 0 8px; }}
.sub {{ color:#9aa3b2; margin:0 0 6px; }}
a {{ color:#7aa2ff; }}
code {{ background:#1b1f29; padding:1px 5px; border-radius:4px; }}
table {{ width:100%; border-collapse:collapse; margin:12px 0 24px; }}
th,td {{ border-bottom:1px solid #262b36; padding:6px 8px; text-align:left; }}
th {{ color:#9aa3b2; font-weight:600; font-size:12px; text-transform:uppercase; }}
td.num {{ text-align:right; font-variant-numeric:tabular-nums; }}
.ok {{ color:#4ade80; }} .bad {{ color:#f87171; }}
.note {{ background:#1b1f29; border-left:3px solid #7aa2ff; padding:10px 14px;
  border-radius:0 8px 8px 0; color:#b6bfce; }}
</style></head><body><main>
<h1>Trace <code>{trace_id}</code></h1>
<p class="sub">{headline}</p>
<p class="sub">{n_spans} spans · provider {provider} · tools: {tools}{conversation}</p>
<p><a href="../index.html">← eval page</a> · <a href="{sentry_ui}" target="_blank" rel="noopener noreferrer">open in Sentry (requires org access)</a></p>
<h2>{checks_title}</h2>
<table><thead><tr><th>What</th><th>From the spans</th><th>From the JSONL row</th><th></th></tr></thead>
<tbody>{checks}</tbody></table>
<p class="note">{checks_note}</p>
<h2>Every span the API returned</h2>
<table><thead><tr><th>#</th><th>op</th><th>description</th><th class="num">duration (ms)</th>
<th class="num">in</th><th class="num">out</th><th>timestamp</th></tr></thead>
<tbody>{span_rows}</tbody></table>
<p class="sub">Source: {source} · generated by experiments/naive_fixed/export_spans.py</p>
</main></body></html>
"""


def headline(row, summary):
    parts = [summary["model"]]
    if row.get("fixture"):
        parts.append(row["fixture"])
    if row.get("arm"):
        parts.append(f"{row['arm']} arm" if "drill" not in row["arm"] else row["arm"])
    if row.get("run") is not None:
        parts.append(f"run #{row['run']}")
    if row.get("status"):
        parts.append(row["status"])
    if row.get("diagnosis"):
        parts.append(row["diagnosis"])
    if row.get("label"):
        parts.append(row["label"])
    return " · ".join(str(p) for p in parts)


def render(row, spans, summary, source):
    has_recorded = any(row.get(f) is not None for f in RECORDED_FIELDS)
    checks = "".join(
        [
            check("turns (chat spans)", summary["n_chat"], row.get("turns")),
            check("input tokens (sum)", summary["in_sum"], row.get("input_tokens")),
            check("output tokens (sum)", summary["out_sum"], row.get("output_tokens")),
            check("distinct tools", len(summary["tool_names"]), row.get("tool_calls")),
            check(
                "root span duration (s)",
                round(summary["root_ms"] / 1000, 2),
                row.get("secs"),
                tolerance=0.6,
            ),
        ]
    )
    span_rows = []
    for index, span in enumerate(spans, 1):
        op = (span.get("span.op") or "").replace("gen_ai.", "")
        description = (span.get("span.description") or "").replace("execute_tool ", "")
        duration = span.get("span.duration")
        duration = f"{float(duration):.0f}" if duration else "—"
        span_rows.append(
            "<tr>"
            f'<td class="num">{index}</td>'
            f"<td>{html.escape(op)}</td>"
            f"<td>{html.escape(description)}</td>"
            f'<td class="num">{duration}</td>'
            f'<td class="num">{span.get("gen_ai.usage.input_tokens") or "—"}</td>'
            f'<td class="num">{span.get("gen_ai.usage.output_tokens") or "—"}</td>'
            f'<td>{html.escape(str(span.get("timestamp") or ""))}</td>'
            "</tr>"
        )
    if has_recorded:
        checks_title = "Checks against the JSONL row"
        checks_note = (
            "Spans pulled from the Sentry API (dataset=spans, window "
            f"{START} → {END}). Turn count is the number of "
            "<code>gen_ai.chat</code> spans; tool kinds are the distinct "
            "<code>gen_ai.execute_tool</code> descriptions; input/output tokens are "
            "summed over chat spans; root duration is the longest "
            "<code>gen_ai.invoke_agent</code> span. Wall time in the JSONL is measured "
            "by the harness, so it can differ from the root span by a few tenths of a "
            "second."
        )
    else:
        checks_title = "What the spans say"
        checks_note = (
            "No JSONL row exists for this trace, so there is nothing to reconcile "
            "against — the middle column is what the spans themselves report. Spans "
            f"pulled from the Sentry API (dataset=spans, window {START} → {END})."
        )
    conversation = (
        f' · conversation <code>{summary["conversation"]}</code>'
        if summary.get("conversation")
        else ""
    )
    return PAGE.format(
        short=row["trace_id"][:8],
        trace_id=row["trace_id"],
        headline=headline(row, summary),
        n_spans=summary["n_spans"],
        provider=summary["provider"],
        tools=", ".join(summary["tool_names"]) or "—",
        conversation=conversation,
        sentry_ui=f"{SENTRY_UI}{row['trace_id']}/",
        checks_title=checks_title,
        checks=checks,
        checks_note=checks_note,
        span_rows="".join(span_rows),
        source=source,
    )


def collect():
    runs = load("repeat_runs.jsonl", "qwen3:8b")
    pairs = [(row, "experiments/naive_fixed/repeat_runs.jsonl") for row in runs]
    pairs += [
        (row, "experiments/naive_fixed/scale_runs.jsonl")
        for row in load("scale_runs.jsonl", "qwen3:14b")
    ]
    pairs += [
        (row, "experiments/alert_drill/drill_runs.jsonl") for row in load_drill()
    ]
    pairs += [
        (row, row.get("source", "experiments/naive_fixed/extra_traces.json"))
        for row in load_extra()
    ]
    return pairs


def main():
    if not TOKEN:
        raise SystemExit("SENTRY_AUTH_TOKEN is required (org:read + project:read)")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    written = skipped = failed = 0
    for row, source in collect():
        trace_id = row.get("trace_id")
        if not trace_id:
            skipped += 1
            continue
        target = OUT_DIR / f"{trace_id}.html"
        try:
            spans = fetch_spans(trace_id)
        except urllib.error.HTTPError as error:
            print(f"HTTP {error.code} for {trace_id}", flush=True)
            failed += 1
            continue
        if not spans:
            print(f"no spans for {trace_id}", flush=True)
            failed += 1
            continue
        spans.sort(key=lambda s: s.get("timestamp") or "")
        target.write_text(render(row, spans, summarise(spans), source))
        written += 1
        time.sleep(0.2)
    print(f"written={written} skipped={skipped} failed={failed}", flush=True)


if __name__ == "__main__":
    main()
