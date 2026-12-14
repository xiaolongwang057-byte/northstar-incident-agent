# Naive vs Fixed A/B — real_overlap incident, local qwen3:8b

Date: 2026-12-14. Model: local Ollama qwen3:8b via reverse SSH tunnel,
OpenAI-compatible /v1, temperature 0, max_tokens 800, reasoning_effort none.
Naive arm: investigation.py untouched. Fixed arms: runtime patch only,
experiment code in this directory, no production file modified.

## Arms
- naive: stock SYSTEM_PROMPT, stock duplicate feedback.
- fixed1: prompt + valid diagnosis enum + submit immediately when 4 tools done;
  duplicate feedback guides to submit or stop.
- fixed2: fixed1 + deterministic evidence rule
  (overlap>0 and collection_missing==0 -> overlap_collection;
   collection_missing>0 and overlap==0 -> upstream_collection_gap).

## Results (3 runs each, same fixture real_overlap)
| arm | diagnosed | other | turns | mean secs |
|-----|-----------|-------|-------|-----------|
| naive  | 0/3 | budget_exhausted x3 | 8 | 39.9 |
| fixed1 | 0/3 | insufficient_evidence x3 | 6 | 34.8 |
| fixed2 | 3/3 overlap_collection | - | 6 | 34.5 |

## Failure anatomy (raw model outputs, /tmp probe + ab_results.json)
- naive: 4 tools collected by turn 4, then repeated inspect_snapshot_health
  turns 5-7, turn 8 submitted invented diagnosis snapshot_universe_mismatch
  which is outside the allowed enum -> invalid, budget exhausted.
- fixed1: submitted a valid enum value at turn 6 but the WRONG direction
  (ledger rejected: evidence overlap=1136, collection_missing=0 supports
  overlap_collection only; shortfall 1157 = 1136 overlap + 4 universe_delta
  + 17 no_data + 0 missing).
- fixed2: correct overlap_collection at turn 6 in all runs.

## Conclusion
The binding constraint was not model stability or tool access.
Enum visibility alone did not fix diagnosis; the deterministic
evidence-to-diagnosis rule did. Evidence-driven runbook prompting,
not model size, closed the loop for this incident.

## Reproduce
MOCK_LLM=0 in .env; tunnel: ssh -N -R 11434:127.0.0.1:11434 ubuntu@SERVER
.venv/bin/python experiments/naive_fixed/run_ab.py
.venv/bin/python experiments/naive_fixed/run_fixed2.py
Raw: ab_results.json, fixed2_results.json.
