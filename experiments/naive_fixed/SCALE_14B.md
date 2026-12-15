# Scale arm: does a bigger model fix the naive agent?

The article's title claims the fix was **not** a bigger model. This directory holds
the experiment that tests it: the naive arm re-run on `qwen3:14b` (a 75% parameter
increase over `qwen3:8b`), everything else held constant.

## What was held constant

- the naive prompt (`naive_prompt.txt`), unchanged from the 8B arm
- the three fixtures: `real_overlap`, `upstream_gap`, `missing_manifest`
- the four read-only tools and the evidence ledger
- `AGENT_DEADLINE_SECONDS=120`, temperature 0
- the same laptop (GTX 1650 4 GB, Ollama, no cloud inference)

Only `LLM_MODEL` changed. Ten repeats per fixture, 30 traced investigations.
The falsification condition for the title was **30/30 correct**; anything less
leaves the title standing.

## Result

| Fixture | qwen3:8b naive | qwen3:14b naive |
|---|---|---|
| `real_overlap` | `budget_exhausted` 10/10 · med 37.4s · 5,200 tok | `protocol_failed` 10/10 · med 39.2s · 2,452 tok |
| `upstream_gap` | `budget_exhausted` 10/10 · med 37.1s · 5,185 tok | `protocol_failed` 10/10 · med 37.6s · 2,443 tok |
| `missing_manifest` | `insufficient_evidence` 10/10 · 4.4s · 236 tok | `insufficient_evidence` 10/10 · 7.2s · 236 tok |
| **correct on diagnosable incidents** | **0/20** | **0/20** |

Every run is in `scale_runs.jsonl` (one JSON object per line, with `trace_id`).

## Why the bigger model failed, in its own words

`diag_14b.py` wraps the model client and prints the raw content of every turn.
Same fixture (`real_overlap`), same prompt, nothing edited.

qwen3:8b — collects all four evidence pieces, loops three times, then invents a cause:

```
1  {"action":"call_tool","tool":"inspect_snapshot_health","arguments":{}}
2  {"action":"call_tool","tool":"inspect_skip_reasons","arguments":{}}
3  {"action":"call_tool","tool":"compare_manifests","arguments":{}}
4  {"action":"call_tool","tool":"compare_symbol_sets","arguments":{}}
5  {"action":"call_tool","tool":"inspect_snapshot_health","arguments":{}}
6  {"action":"call_tool","tool":"inspect_snapshot_health","arguments":{}}
7  {"action":"call_tool","tool":"inspect_snapshot_health","arguments":{}}
8  {"action":"submit_diagnosis","diagnosis":"snapshot_universe_mismatch"}
```

qwen3:14b — collects three pieces, submits immediately, then repeats itself verbatim:

```
1  {"action":"call_tool","tool":"inspect_snapshot_health","arguments":{}}
2  {"action":"call_tool","tool":"compare_manifests","arguments":{}}
3  {"action":"call_tool","tool":"inspect_skip_reasons","arguments":{}}
4  {"action":"submit_diagnosis","diagnosis":"snapshot_universe_mismatch"}
5  {"action":"submit_diagnosis","diagnosis":"snapshot_universe_mismatch"}
```

Both models manufacture the **same** diagnosis name, which does not exist in
`DIAGNOSES` and is never shown to the model by the naive prompt. 8B gets there by
looping; 14B gets there directly and does not revise after the correction.

On `upstream_gap` the 14B arm is even more informative: first attempt
`snapshot_universe_mismatch`, second attempt `collection_missing` — a real field in
the manifest evidence, but not a legal diagnosis (`upstream_collection_gap` is).
The model read the evidence correctly and still invented a label, because the prompt
offered `"diagnosis":"<snake_case_cause>"` and never offered the vocabulary.

## What this does and does not show

- It does **not** show 14B is worse than 8B. It uses less than half the input
  tokens to reach the same wrong answer; per-turn latency is higher.
- It does not show that no model succeeds. It shows that a 75% parameter increase
  moved the score from 0/20 to 0/20.
- The failure path differs (budget exhaustion vs. two rejected illegal names), but
  the measured quantity — did the agent deliver the correct diagnosis — is zero in
  both arms.
- 14B was not short of time: it submitted around 39s into a 120s budget.

## Reproduce

```bash
python experiments/naive_fixed/scale_arm.py qwen3:14b        # 30 traced runs, resumable
python experiments/naive_fixed/diag_14b.py qwen3:14b real_overlap   # raw per-turn output
```

`scale_arm.py` appends to `scale_runs.jsonl` and skips runs already present, so an
interrupted sweep resumes instead of restarting. `scale_14b_summary.json` holds the
aggregated numbers; `diag_raw.txt` holds the raw transcripts quoted above.

## Note for the eval page

`scale_runs.jsonl` uses the same row schema as `repeat_runs.jsonl`
(`model, fixture, arm, run, status, diagnosis, invented_diagnosis, turns,
tool_calls, secs, input_tokens, output_tokens, trace_id`), so a 14B group can be
rendered by feeding both files to `build_eval_page.py` and filtering on `model`.
