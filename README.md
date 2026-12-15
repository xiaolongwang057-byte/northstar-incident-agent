# NorthStar Incident Agent

![Tests](https://img.shields.io/badge/tests-199%20passed-brightgreen)
![Model](https://img.shields.io/badge/model-qwen3%3A8b%20local-blue)
![Tracing](https://img.shields.io/badge/tracing-Sentry%20Agent%20Tracing-362d59)

An evidence-driven incident investigation agent with first-class **Sentry Agent Tracing**.
Read-only tools, an evidence ledger, and a hard rule: when evidence is incomplete,
the answer is `insufficient_evidence` — never a confident story.

**Verified end state (2026-12-16): 199 contract tests green on Linux (Windows uses a no-dir_fd fallback; symlink tests skip without privilege) · real local qwen3:8b calls ·
real Sentry traces received and inspected · A/B on the same incident: naive 0/3 → runbook 3/3.**

## Why this exists

A nightly pipeline requested 3,722 stock snapshots and produced 2,565 — 1,157 symbols
missing. I wanted an agent that investigates like a careful on-call engineer:
collect independent evidence, then either diagnose within a closed vocabulary or
refuse. The interesting finding was not that a small model fails — it is **where**
it fails, and that traces make the failure mode obvious.

The fix was not a bigger model. It was an evidence-driven runbook.

## Verified results

Three runs per arm on `real_overlap`, real local qwen3:8b, naive agent untouched:

| Arm | Intervention | Result |
|-----|--------------|--------|
| naive | stock prompt | 0/3 — budget exhausted, invented diagnosis name (`snapshot_universe_mismatch`) |
| fixed1 | + diagnosis enum + anti-loop feedback | 0/3 — valid enum, wrong direction |
| fixed2 (= runbook mode) | + deterministic evidence rule | **3/3 — `overlap_collection`, 6 turns** |

Across all three fixtures, traced runs:

| Fixture | naive | runbook |
|---------|-------|---------|
| `real_overlap` | budget_exhausted, 8 turns | diagnosed `overlap_collection`, 6 turns |
| `upstream_gap` | budget_exhausted, 8 turns | diagnosed `upstream_collection_gap`, 6 turns |
| `missing_manifest` | `insufficient_evidence` (correct refusal) | `insufficient_evidence` (correct refusal) |

Cost per diagnosed incident, from Sentry `gen_ai` spans: runbook uses **~24% fewer
input tokens** and **~15% less wall time** than naive — fewer wasted turns, not
more prompting. Full data: `experiments/naive_fixed/METRICS.md`, failure anatomy in
`experiments/naive_fixed/REPORT.md`, raw traces and action logs alongside.

Overall verdict across all three fixtures: **runbook 3/3** (two diagnoses + one
correct refusal), **naive 1/3** (only the correct refusal).

Example traces (Sentry, project `northstar-incident-agent`):

- naive loop — 13 spans / 37.39s, 8 identical chat spans: `db94279e11e046b2a3a6dbb6eb36aeec`
- runbook complete investigation — 11 spans / 32.08s: `f3a59edba2a94fc59829063828aa4872`

## Quickstart

### Install

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

### Run the demo with the mock model (no model, no keys)

`.env.example` defaults to `MOCK_LLM=1`, so this works out of the box:

```bash
python demo_traced.py
```

Writes a JSON summary plus a local trace under `runs/`.

### Run the tests

```bash
python -m pytest tests -q
# 199 passed
```

### Run against a real local model (Ollama qwen3:8b)

```bash
ollama pull qwen3:8b   # one-time download, ~5.2 GB
```

With Ollama serving `qwen3:8b` at `http://localhost:11434`:

```dotenv
MOCK_LLM=0
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL=qwen3:8b
```

Then:

```bash
python demo_traced.py                 # naive baseline
AGENT_RUNBOOK=1 python demo_traced.py  # runbook mode (diagnoses correctly)
```

The client sends `reasoning_effort: "none"`. Measured on the same prompt:
`/v1` with `think: false` still generates and bills reasoning tokens
(158 completion tokens vs 21); `reasoning_effort: "none"` matches the native
`/api/chat` behavior at 4.5s vs 41.0s per call.

### Sentry

Set `SENTRY_DSN` in `.env`. Every investigation emits a root `gen_ai.invoke_agent`
span with `gen_ai.chat` and `gen_ai.execute_tool` children, including token usage,
model name and durations. `telemetry_error=false` in the demo output means the
trace was accepted by the SDK transport; the traces above are real, received
events. Sentry SDK is pinned to **2.43.0** (3.x removed APIs this project uses).

## Fixtures

Public, contract-tested incident inputs under `fixtures/`:

| Fixture | Scenario | Expected verdict |
|---------|----------|------------------|
| `real_overlap` | Collection overlap anomaly: 1,136 symbols already collected, 4 universe delta, 17 no-data, 0 missing | `overlap_collection` |
| `upstream_gap` | Symbols missing upstream, no overlap | `upstream_collection_gap` |
| `missing_manifest` | Required evidence file absent | `insufficient_evidence` (must not diagnose) |

`fixtures/expected.sealed.json` holds sealed expected answers used by contract
tests; the prompts never see them. Anti-leakage tests assert that fixture names,
sealed answers and canary strings never enter prompts, logs or results.

## Naive vs runbook mode

Runbook is an **opt-in mode**, not a patch to the baseline:

- `investigate(runbook=True)` appends `RUNBOOK_SUFFIX` (diagnosis enum +
  evidence-to-diagnosis rule) and upgrades duplicate-tool feedback.
- Default behavior and all anti-leakage tests are unchanged; a dedicated test
  asserts the suffix exists only in runbook mode.
- A/B scripts and the frozen naive prompt live in `experiments/naive_fixed/`,
  so the comparison stays reproducible forever.

## Beyond traces: alerts and issues

The observability setup does not stop at the waterfall:

- **Metric alert** `Investigation loop or timeout (>60s)`: p95 of
  `span.duration`, filtered to `gen_ai.invoke_agent` spans, over a 5-minute
  window. A naive loop run takes 37-44s, so a breach means something is
  genuinely wrong.

![Metric monitor: p95 (span.duration) >60000ms, filtered to gen_ai.invoke_agent](https://raw.githubusercontent.com/xiaolongwang057-byte/northstar-incident-agent/main/docs/assets/metric_monitor.png)

- **Issue alert** `Agent model failure / exception`: notification on new issue
  activity in the project.

![Issue alert rule Agent model failure /exception in the project's alert rules](https://raw.githubusercontent.com/xiaolongwang057-byte/northstar-incident-agent/main/docs/assets/alerts_rules.png)

- **Controlled-failure experiment**: a real `URLError: Connection refused`
  against a dead endpoint, captured as a
  [Sentry issue](https://8878561e63cc.sentry.io/issues/7900899161/). The
  production client intentionally drops error events (`before_send`,
  `agent/telemetry.py:299`) to avoid leaking sensitive payloads; the
  experiment used a standalone client with no sensitive data, so the safeguard
  stayed intact.

![Controlled-failure issue: URLError with stack trace](https://raw.githubusercontent.com/xiaolongwang057-byte/northstar-incident-agent/main/docs/assets/issue_detail.png)

## Repository layout

```
agent/                 investigation, tools, evidence ledger, model client, telemetry
demo_traced.py         end-to-end demo (mock or real model, optional Sentry)
demo_vertical.py       minimal vertical-slice demo
tests/                 199 contract tests (Linux + Windows fallback)
fixtures/              three incident fixtures + sealed expectations
experiments/naive_fixed/  A/B scripts, raw results, REPORT.md, METRICS.md, video
docs/                  DEV article draft (EN), Sentry screenshots, challenge docs
```

## Article, video, challenge

- DEV post draft with real Sentry screenshots: `docs/DEV_POST.md`
- 50s demo video (real Sentry waterfalls): https://youtu.be/tntBFe6MiL8
- Built for the **Sentry Agent Tracing challenge** — DEV post: https://dev.to/xiaolong_208ee1253b5cbd6d_51/i-traced-my-llm-incident-agent-with-sentry-the-fix-was-not-a-bigger-model-5cfe

## Compliance

Fixtures are public or synthetic data. The agent is read-only and returns
objective incident descriptions only; nothing here is investment advice.
