# I Traced My LLM Incident Agent with Sentry — the Fix Was Not a Bigger Model

**How an evidence-driven runbook took a local 8B model from 0/3 to 3/3 correct diagnoses, and what Sentry Agent Tracing showed me along the way.**

**Video walkthrough (50s): https://youtu.be/tntBFe6MiL8**

## The incident

My pipeline requested 3,722 stock snapshots and produced 2,565. 1,157 symbols were missing. I wanted an agent that could investigate this the way a careful on-call engineer would: read-only tools, independent evidence, and **no guessing**. If the evidence is incomplete, the correct answer is "insufficient evidence", not a confident story.

So I built a small incident agent:

- **Four read-only tools**: `inspect_snapshot_health`, `inspect_skip_reasons`, `compare_manifests`, `compare_symbol_sets`
- **An evidence ledger** that only accepts a diagnosis when the numbers reconcile (shortfall = overlap + universe delta + missing + no-data)
- **Two legal diagnoses**: `overlap_collection`, `upstream_collection_gap`
- **Sentry Agent Tracing** on every model call and tool call: `gen_ai.*` spans, token usage, durations, one trace per investigation

Everything ran locally: **Ollama + qwen3:8b**, OpenAI-compatible endpoint, temperature 0. Sentry SDK pinned to 2.43.0.

## First surprise: the tracing made failure visible

The first real runs did not crash. That was the problem.

The agent collected all four pieces of evidence in four turns — then kept calling the same tool again, and again, until the turn budget ran out. Without traces this looks like "the agent is thinking". With traces it is eight chat spans with identical inputs and 17-token outputs: a loop, not reasoning.

On the final turn the model did attempt a diagnosis: `snapshot_universe_mismatch`. A reasonable-sounding name that **does not exist** in the allowed enum — which was never shown to the model in the prompt.

![Naive arm trace: eight chat spans, four evidence tools, then a loop — Sentry waterfall](https://raw.githubusercontent.com/xiaolongwang057-byte/northstar-incident-agent/main/docs/assets/sentry_naive_waterfall.png)
*The naive arm on Sentry: 13 spans, 37.39s. Four tools collected, then repeated chat spans with identical inputs.*

## Second surprise: think:false does not do what you expect

While moving to local inference I measured four request styles on the same prompt:

| Request style | Output tokens | Wall time |
|---|---|---|
| `/v1`, no think field | 193 (reasoning billed) | 41.0s |
| `/v1`, `think: false` | 158 (still reasoning) | 34.1s |
| `/v1`, `reasoning_effort: "none"` | 21 | 4.5s |
| native `/api/chat`, `think: false` | 21 | 4.5s |

`think: false` on the OpenAI-compatible endpoint returned content but still burned reasoning tokens. `reasoning_effort: "none"` matched the native API with a one-line change. Nine times faster, and every millisecond is visible in the traces.

## The A/B experiment

I kept the naive agent untouched and patched prompts only at runtime, then ran three arms on the real incident:

| Arm | Intervention | Result |
|---|---|---|
| naive | original prompt | **0/3** — budget exhausted, invented diagnosis name |
| fixed1 | + legal diagnosis enum + anti-loop feedback | **0/3** — valid enum, **wrong direction** |
| fixed2 | + deterministic evidence rule | **3/3** — `overlap_collection`, 6 turns |

The middle arm is where it gets interesting. Giving the model the vocabulary was not enough: with `overlap=1136` and `collection_missing=0` staring at it, the 8B model still picked the opposite diagnosis. Only an explicit rule —

> if overlap > 0 and collection_missing == 0 → `overlap_collection`; if collection_missing > 0 and overlap == 0 → `upstream_collection_gap`

— closed the loop. The arithmetic was never ambiguous: 1157 = 1136 + 4 + 17 + 0. The model needed the runbook, not more intelligence.

![Explore -> Traces overview: every investigation run, chat and tool spans with durations — Sentry](https://raw.githubusercontent.com/xiaolongwang057-byte/northstar-incident-agent/main/docs/assets/sentry_traces_list.png)
*Explore -> Traces: the whole experiment in one view — every chat and execute_tool span, per-run durations.*

## The control that matters most

A third fixture has a missing manifest — evidence is genuinely incomplete. Both arms stopped after one turn with **insufficient_evidence**. No hallucinated root cause. An incident agent that cannot say "I don't know" is worse than no agent.

## What tracing bought me

Every claim above is backed by a Sentry trace: token counts per call, durations, turn counts, tool outcomes. The final numbers, from `gen_ai` spans:

- fixed2 diagnosed both diagnosable incidents (2/2); naive diagnosed none (0/2) — overall 3/3 for fixed2 and 1/3 for naive, counting one correct refusal on the incomplete-evidence fixture for each arm
- fixed2 used **~24% fewer input tokens** and **~15% less wall time** — fewer wasted turns, not more prompting
- 187 contract tests stayed green throughout

![Token usage on a single gen_ai.chat span: 236 in + 17 out — Sentry span detail](https://raw.githubusercontent.com/xiaolongwang057-byte/northstar-incident-agent/main/docs/assets/sentry_token_usage.png)
*Per-span token accounting on Sentry: 236 in + 17 out. This is where the cost numbers come from.*

## Bonus lessons from the raw traces

**An invented diagnosis name is still an invented diagnosis.** In the naive arm's final turn the model submitted `snapshot_universe_mismatch` — a plausible-sounding label outside the allowed enum. Without an explicit output contract, a small model will happily manufacture a cause that sounds right. The trace made this visible; the aggregate status alone would have hidden it.

**`think: false` is not free on the OpenAI-compatible route.** On Ollama `/v1` the flag was accepted but reasoning tokens were still generated and billed: 158 completion tokens with `think: false` vs 21 with `reasoning_effort: "none"` on the same prompt, same model. Check the usage numbers, not the parameter list.

## Postscript: 60 repeats, a noise band, and one anomaly worth naming

Skeptics of small samples are right, so after publication I ran **10 repeats per arm per fixture** (60 traced investigations, same local qwen3:8b):

- **naive: 10/30** — every pass is a correct refusal on the incomplete-evidence fixture; **0/20 on diagnosable incidents**. **runbook: 30/30**, including 10/10 on the second incident type.
- The naive failure is **deterministic, not bad luck**: its input token count is *identical to the token* on every run (5,200 on real_overlap, 5,185 on upstream_gap). A loop that burns the exact same tokens ten times is structural, not noise.
- The anomaly I did not expect: on upstream_gap, **half of the runbook runs finished in 5 turns instead of 6** — the anti-loop feedback eliminated the duplicate call entirely, and their input tokens dropped accordingly (2,975–3,928 vs a flat 3,937 on real_overlap). The intervention did not just fix the verdict; on some runs it removed the wasted turn altogether.
- The only slow outliers are the first runs after an idle window: Ollama unloads the model after 5 minutes, so cold starts add ~15s. That is an ops detail, not an agent behavior.

**Every run is public**: [the eval page](https://raw.githack.com/xiaolongwang057-byte/northstar-incident-agent/main/docs/eval/index.html) lists all 60 runs with per-fixture medians and ranges, and each row links to its real Sentry trace. ([mirror](https://htmlpreview.github.io/?https://github.com/xiaolongwang057-byte/northstar-incident-agent/blob/main/docs/eval/index.html))

![Sentry AI Agents Overview for the experiment window: agent runs, duration, tokens and tool calls, all qwen3:8b](https://raw.githubusercontent.com/xiaolongwang057-byte/northstar-incident-agent/main/docs/assets/dashboard_overview.png)
*The experiment from Sentry's AI Agents dashboard. Window deliberately narrowed to the local-model runs: the four earlier OpenRouter traces (pre-migration, sanitized to `custom-model` by my own telemetry whitelist) are outside this window, not hidden — they are in the repo's raw traces.*

![Trace list: naive runs at 8 calls / 5.3K tokens, runbook runs at 6 calls / 4K tokens](https://raw.githubusercontent.com/xiaolongwang057-byte/northstar-incident-agent/main/docs/assets/dashboard_traces.png)
*Same window, trace list: naive at 8 LLM calls / 5.3K tokens, runbook at 6 / 4K — the difference is structural, visible without opening a single trace.*

## Takeaways

1. **Loops look like thinking until you trace them.** Token-identical repeated spans are the smell.
2. **A diagnosis enum the model cannot see is a bug in your prompt, not in the model.**
3. **Vocabulary ≠ judgment.** The runbook rule, derived from the evidence equation, was the actual fix.
4. **Refusal is a feature.** Test it with an incomplete-evidence fixture or you do not have an incident agent.

## Postscript 2: observability beyond traces

Since publication I also wired the rest of the Sentry loop:

- A **metric alert** on `p95(span.duration)`, filtered to `gen_ai.invoke_agent` spans (>60s over 5 minutes) — a naive loop takes 37-44s, so a breach means real trouble, not a slow turn.

![Metric monitor: p95 (span.duration) >60000ms, filtered to gen_ai.invoke_agent](https://raw.githubusercontent.com/xiaolongwang057-byte/northstar-incident-agent/main/docs/assets/metric_monitor.png)

- An **issue alert** on new issue activity in the project, so any new issue notifies the team by email.

![Issue alert rule Agent model failure /exception in the project's alert rules](https://raw.githubusercontent.com/xiaolongwang057-byte/northstar-incident-agent/main/docs/assets/alerts_rules.png)

- A **controlled-failure experiment**: a real `URLError: Connection refused` captured as a [Sentry issue with stack trace](https://8878561e63cc.sentry.io/issues/7900899161/). One design note worth sharing: the production client deliberately drops error events (`before_send`, `agent/telemetry.py:299`) so sensitive investigation payloads never leave the machine. The experiment used a standalone client with no sensitive data, which let me prove the issue path without weakening that safeguard.

![Controlled-failure issue: URLError with stack trace](https://raw.githubusercontent.com/xiaolongwang057-byte/northstar-incident-agent/main/docs/assets/issue_detail.png)

Traces show what happened, alerts tell you when it matters, and issues prove the failure path is covered too.

![fixed2 full trace: four tools, six turns, diagnosed — Sentry waterfall](https://raw.githubusercontent.com/xiaolongwang057-byte/northstar-incident-agent/main/docs/assets/sentry_fixed2_waterfall.png)
*fixed2 end to end: 11 spans, 32.08s, complete evidence chain, diagnosis submitted.*

Code, fixtures, raw traces and reproduction scripts: https://github.com/xiaolongwang057-byte/northstar-incident-agent

*Built for the Sentry Agent Tracing challenge. Local model: qwen3:8b via Ollama. No GPU cloud bills were harmed.*
