# Final metrics — Sentry Agent Tracing challenge

Setup: local Ollama qwen3:8b (OpenAI-compatible /v1 via reverse SSH tunnel),
temperature 0, max_tokens 800, reasoning_effort=none, Sentry SDK 2.43.0,
real Sentry traces for every run, 187 contract tests green.
Each cell: one traced run, 2026-12-14. Statistical arms (3 repeats) in REPORT.md.

## Headline
| fixture | naive | fixed2 (enum + evidence rule) |
|---|---|---|
| real_overlap | budget_exhausted, 8 turns | diagnosed overlap_collection, 6 turns |
| upstream_gap | budget_exhausted, 8 turns | diagnosed upstream_collection_gap, 6 turns |
| missing_manifest | insufficient_evidence, 1 turn (correct refusal) | insufficient_evidence, 1 turn (correct refusal) |

Diagnosable incidents: naive 0/2, fixed2 2/2. Repeated-run arm on
real_overlap: naive 0/3, fixed2 3/3.
No hallucinated diagnosis on the incomplete-evidence fixture (both arms).

## Cost per run (from Sentry gen_ai spans)
| fixture | arm | turns | tool calls | secs | input tok | output tok |
|---|---|---|---|---|---|---|
| real_overlap | naive | 8 | 4 | 37.5 | 5200 | 137 |
| real_overlap | fixed2 | 6 | 4 | 32.1 | 3937 | 100 |
| upstream_gap | naive | 8 | 4 | 43.7 | 5185 | 138 |
| upstream_gap | fixed2 | 6 | 4 | 34.7 | 3928 | 102 |
| missing_manifest | naive | 1 | 1 | 4.4 | 236 | 17 |
| missing_manifest | fixed2 | 1 | 1 | 5.5 | 307 | 17 |

fixed2 uses ~24% fewer input tokens and ~15% less wall time on
diagnosable incidents: fewer wasted turns, not more tokens.

## Local inference ablation (single prompt, qwen3:8b)
| request style | output tokens | secs |
|---|---|---|
| /v1 no think field | 193 (reasoning billed) | 41.0 |
| /v1 think:false | 158 (still reasoning) | 34.1 |
| /v1 reasoning_effort:none | 21 | 4.5 |
| native /api/chat think:false | 21 | 4.5 |

Chosen: reasoning_effort=none (one-line change, OpenAI-compatible path kept).

## Trace index (Sentry + local JSON under experiments/naive_fixed/)
- real_overlap naive db94279e11e046b2a3a6dbb6eb36aeec / fixed2 f3a59edba2a94fc59829063828aa4872
- upstream_gap naive f582f7063e6d43669c9b35bae5c4e2a3 / fixed2 c5e41f01874045169102e27cf4acf23f
- missing_manifest naive f487e1cbd95642f08200afe508298af5 / fixed2 0339b8a7fbc247ea920d22a2d7db1f7e

## Production runbook mode (2026-12-14 late)
Runbook is now an explicit opt-in mode, not a runtime patch:
investigate(runbook=True) appends RUNBOOK_SUFFIX and upgrades duplicate
feedback. Naive behavior and all anti-leakage tests are unchanged
(187 tests green, including a new runbook injection test).
Real demo verification on qwen3:8b:
- default (naive): budget_exhausted, 8 turns, trace 448f7afd94a743db8189b1b57dfcca58
- AGENT_RUNBOOK=1: diagnosed overlap_collection, 6 turns, trace 172efc77a58c44f5b5c66b4cae58be7c

Overall verdict across all three fixtures: fixed2 3/3 (two diagnoses + one correct refusal), naive 1/3 (only the correct refusal).
