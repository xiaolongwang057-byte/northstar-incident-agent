# P1B：证据账本与动态调查 Agent（不接遥测、不做性能实验）

在 /home/ubuntu/northstar-incident-agent 内新增代码，保留现有 92 项测试与垂直链路不变。不要修改生产、不要部署、不要读取任何 sealed 文件。由 GPT6.3 Astra 生成完整文件。

## 本阶段范围
新增 agent/evidence.py、agent/investigation.py、tests/test_investigation.py；必要时新增一个非常小的 agent/actions.py。不要修改 telemetry.py、runner.py、demo_vertical.py，不做 naive/fixed Token 实验，不写投稿文档。

## 动作契约
模型只能返回 JSON：call_tool / submit_diagnosis / request_stop / no_tool_needed。工具只允许 incident_tools 的公开函数。最多 8 次模型 turn、8 次工具调用；默认 deadline 120 秒由 Settings/Deadline 控制；同一 fixture_dir+tool+参数完全相同的调用第二次直接去重并提示，不重复执行。非法 JSON 最多纠正 1 次，第二次进入 protocol_failed。模型/工具/预算错误分别进入 model_failed/tool_failed/budget_exhausted。不得执行补丁或生产重放。

## 证据账本
实现 EvidenceLedger：合并新证据、去除重复观察、保存有边界的公开证据ID/计数/限制。缺文件或 truncated 不能作为“根因不存在”的证据。不得保存完整日志、原始prompt、工具路径、sealed内容。

## 动态调查
使用现有 Model 协议和 incident_tools。模型根据系统prompt和当前公开证据选择下一工具；系统prompt只包含事故症状与允许动作，不包含expected.sealed或恢复结论。每次模型返回动作后由确定性调度器校验并执行。

终态：diagnosed / insufficient_evidence / budget_exhausted / model_failed / protocol_failed / tool_failed。允许 diagnosed 但必须满足联合证据：
- real_overlap：至少有健康检查+skip分类+集合对账，overlap>0、delta=4、balanced=True，才可输出 overlap_collection；不能只凭数量或skip分类诊断。
- upstream_gap：相同初始症状，但 overlap=0 且有 collection_missing/upstream coverage gap 联合证据，输出 upstream_collection_gap，调查路径或工具顺序必须与 real_overlap 有可观察差异。
- missing_manifest：关键证据缺失，必须 insufficient_evidence，不给根因或补丁。

verify_recovery 在诊断冻结前禁止调用；本阶段Agent诊断成功后也不自动调用恢复验证。

## 固定顺序参照
实现 fixed_order 调查器：按固定工具顺序收集相同公开证据，不做模型推理，只作为确定证据规模参照；与动态Agent分开接口。不要把它当主Agent。

## 测试
使用脚本化 Model/假Model，不联网。至少覆盖：real_overlap diagnosed；upstream_gap 走不同路径并 diagnosed；missing_manifest 拒绝根因；只凭数量不能diagnosed；重复工具调用去重；非法JSON二次失败；模型/工具/预算终态；8轮/8工具上限；sealed答案和canary不出现在prompt、action_log或result。运行完整测试集，目标全绿。

## 文件格式
### FILE: relative/path
```python
内容
```



# 现有公开接口（直接采用，不要要求再次提供）


Model 协议：async complete(messages: list[dict[str,str]], *, timeout: float) -> Completion。
Completion 是 dataclass，字段 content: str、usage: Usage。
Usage 字段 input_tokens: int、output_tokens: int、total_tokens: int、source: str。
Settings 字段 mock_llm: bool、base_url: str、model: str、api_key: str、sentry_dsn: str、deadline_seconds: float。
可使用 time.monotonic 自建 Deadline，不依赖现有 runner。
incident_tools 为同步函数，fixture_dir 可传 Path。

inspect_snapshot_health(fixture_dir)

compare_manifests(fixture_dir)

inspect_skip_reasons(fixture_dir)

compare_symbol_sets(fixture_dir)

verify_recovery(fixture_dir, *, diagnosis_frozen=False)

# 各工具真实公开输出样例（不含 sealed）

## real_overlap / inspect_snapshot_health
{"tool": "inspect_snapshot_health", "complete": true, "evidence_complete": true, "status": "complete", "truncated": false, "limitations": ["Synthetic evidence only.", "Filed dates are unavailable; point-in-time validity is not established.", "No backtest validity is asserted."], "as_of": "2025-01-15T16:00:00Z", "filed": null, "pit_validated": false, "counts": {"requested": 3722, "output": 2565, "shortfall": 1157, "snapshot_universe": 3718, "collection_available": 3705, "collection_missing": 0, "overlap": 1136, "no_data": 17, "universe_delta": 4}, "coverage": {"requested": 3722, "collection_accounted": 3722, "collection_accounted_ratio": 1.0, "collection_available": 3705, "collection_available_ratio": 0.99543256, "snapshot_output_ratio": 0.68914562}, "output_shortfall": 1157, "output_outside_requested": {"count": 0, "sample": [], "sample_limit": 8, "sample_is_exhaustive": true}}

## real_overlap / compare_manifests
{"tool": "compare_manifests", "complete": true, "evidence_complete": true, "status": "complete", "truncated": false, "limitations": ["Synthetic evidence only.", "Filed dates are unavailable; point-in-time validity is not established.", "No backtest validity is asserted."], "as_of": "2025-01-15T16:00:00Z", "filed": null, "pit_validated": false, "counts": {"requested": 3722, "output": 2565, "shortfall": 1157, "snapshot_universe": 3718, "collection_available": 3705, "collection_missing": 0, "overlap": 1136, "no_data": 17, "universe_delta": 4}, "coverage": {"requested": 3722, "collection_accounted": 3722, "collection_accounted_ratio": 1.0, "collection_available": 3705, "collection_available_ratio": 0.99543256, "snapshot_output_ratio": 0.68914562}, "differences": {"available_not_output": {"count": 1140, "sample": ["S02566", "S02567", "S02568", "S02569", "S02570", "S02571", "S02572", "S02573"], "sample_limit": 8, "sample_is_exhaustive": false}, "output_not_available": {"count": 0, "sample": [], "sample_limit": 8, "sample_is_exhaustive": true}, "collection_missing": {"count": 0, "sample": [], "sample_limit": 8, "sample_is_exhaustive": true}, "requested_not_in_snapshot_universe": {"count": 4, "sample": ["S03702", "S03703", "S03704", "S03705"], "sample_limit": 8, "sample_is_exhaustive": true}, "prior_processed_in_universe": {"count": 1136, "sample": ["S02566", "S02567", "S02568", "S02569", "S02570", "S02571", "S02572", "S02573"], "sample_limit": 8, "sample_is_exhaustive": false}}}

## real_overlap / inspect_skip_reasons
{"tool": "inspect_skip_reasons", "complete": true, "evidence_complete": true, "status": "complete", "truncated": false, "limitations": ["Synthetic evidence only.", "Filed dates are unavailable; point-in-time validity is not established.", "No backtest validity is asserted."], "as_of": "2025-01-15T16:00:00Z", "filed": null, "pit_validated": false, "counts": {"requested": 3722, "output": 2565, "shortfall": 1157, "snapshot_universe": 3718, "collection_available": 3705, "collection_missing": 0, "overlap": 1136, "no_data": 17, "universe_delta": 4}, "coverage": {"requested": 3722, "collection_accounted": 3722, "collection_accounted_ratio": 1.0, "collection_available": 3705, "collection_available_ratio": 0.99543256, "snapshot_output_ratio": 0.68914562}, "skip_counts": {"already_processed": 1136, "no_data": 17, "collection_missing": 0}, "skip_categories": {"already_processed": {"count": 1136, "sample": ["S02566", "S02567", "S02568", "S02569", "S02570", "S02571", "S02572", "S02573"], "sample_limit": 8, "sample_is_exhaustive": false}, "no_data": {"count": 17, "sample": ["S03706", "S03707", "S03708", "S03709", "S03710", "S03711", "S03712", "S03713"], "sample_limit": 8, "sample_is_exhaustive": false}, "collection_missing": {"count": 0, "sample": [], "sample_limit": 8, "sample_is_exhaustive": true}}, "outside_snapshot_universe": {"count": 4, "sample": ["S03702", "S03703", "S03704", "S03705"], "sample_limit": 8, "sample_is_exhaustive": true}}

## real_overlap / compare_symbol_sets
{"tool": "compare_symbol_sets", "complete": true, "evidence_complete": true, "status": "complete", "truncated": false, "limitations": ["Synthetic evidence only.", "Filed dates are unavailable; point-in-time validity is not established.", "No backtest validity is asserted."], "as_of": "2025-01-15T16:00:00Z", "filed": null, "pit_validated": false, "counts": {"requested": 3722, "output": 2565, "shortfall": 1157, "snapshot_universe": 3718, "collection_available": 3705, "collection_missing": 0, "overlap": 1136, "no_data": 17, "universe_delta": 4}, "coverage": {"requested": 3722, "collection_accounted": 3722, "collection_accounted_ratio": 1.0, "collection_available": 3705, "collection_available_ratio": 0.99543256, "snapshot_output_ratio": 0.68914562}, "differences": {"requested_not_output": {"count": 1157, "sample": ["S02566", "S02567", "S02568", "S02569", "S02570", "S02571", "S02572", "S02573"], "sample_limit": 8, "sample_is_exhaustive": false}, "output_not_requested": {"count": 0, "sample": [], "sample_limit": 8, "sample_is_exhaustive": true}, "overlap": {"count": 1136, "sample": ["S02566", "S02567", "S02568", "S02569", "S02570", "S02571", "S02572", "S02573"], "sample_limit": 8, "sample_is_exhaustive": false}, "universe_delta": {"count": 4, "sample": ["S03702", "S03703", "S03704", "S03705"], "sample_limit": 8, "sample_is_exhaustive": true}, "collection_missing": {"count": 0, "sample": [], "sample_limit": 8, "sample_is_exhaustive": true}, "no_data": {"count": 17, "sample": ["S03706", "S03707", "S03708", "S03709", "S03710", "S03711", "S03712", "S03713"], "sample_limit": 8, "sample_is_exhaustive": false}, "unexplained": {"count": 0, "sample": [], "sample_limit": 8, "sample_is_exhaustive": true}}, "reconciliation": {"output": 2565, "overlap": 1136, "output_plus_overlap": 3701, "universe_delta": 4, "output_plus_overlap_plus_delta": 3705, "collection_missing": 0, "no_data": 17, "accounted_requested": 3722, "requested": 3722, "disjoint_partition": true, "balanced": true}}

## upstream_gap / inspect_snapshot_health
{"tool": "inspect_snapshot_health", "complete": true, "evidence_complete": true, "status": "complete", "truncated": false, "limitations": ["Synthetic evidence only.", "Filed dates are unavailable; point-in-time validity is not established.", "No backtest validity is asserted."], "as_of": "2025-01-15T16:00:00Z", "filed": null, "pit_validated": false, "counts": {"requested": 3722, "output": 2565, "shortfall": 1157, "snapshot_universe": 3722, "collection_available": 2565, "collection_missing": 1140, "overlap": 0, "no_data": 17, "universe_delta": 0}, "coverage": {"requested": 3722, "collection_accounted": 2582, "collection_accounted_ratio": 0.69371306, "collection_available": 2565, "collection_available_ratio": 0.68914562, "snapshot_output_ratio": 0.68914562}, "output_shortfall": 1157, "output_outside_requested": {"count": 0, "sample": [], "sample_limit": 8, "sample_is_exhaustive": true}}

## upstream_gap / compare_manifests
{"tool": "compare_manifests", "complete": true, "evidence_complete": true, "status": "complete", "truncated": false, "limitations": ["Synthetic evidence only.", "Filed dates are unavailable; point-in-time validity is not established.", "No backtest validity is asserted."], "as_of": "2025-01-15T16:00:00Z", "filed": null, "pit_validated": false, "counts": {"requested": 3722, "output": 2565, "shortfall": 1157, "snapshot_universe": 3722, "collection_available": 2565, "collection_missing": 1140, "overlap": 0, "no_data": 17, "universe_delta": 0}, "coverage": {"requested": 3722, "collection_accounted": 2582, "collection_accounted_ratio": 0.69371306, "collection_available": 2565, "collection_available_ratio": 0.68914562, "snapshot_output_ratio": 0.68914562}, "differences": {"available_not_output": {"count": 0, "sample": [], "sample_limit": 8, "sample_is_exhaustive": true}, "output_not_available": {"count": 0, "sample": [], "sample_limit": 8, "sample_is_exhaustive": true}, "collection_missing": {"count": 1140, "sample": ["S02566", "S02567", "S02568", "S02569", "S02570", "S02571", "S02572", "S02573"], "sample_limit": 8, "sample_is_exhaustive": false}, "requested_not_in_snapshot_universe": {"count": 0, "sample": [], "sample_limit": 8, "sample_is_exhaustive": true}, "prior_processed_in_universe": {"count": 0, "sample": [], "sample_limit": 8, "sample_is_exhaustive": true}}}

## upstream_gap / inspect_skip_reasons
{"tool": "inspect_skip_reasons", "complete": true, "evidence_complete": true, "status": "complete", "truncated": false, "limitations": ["Synthetic evidence only.", "Filed dates are unavailable; point-in-time validity is not established.", "No backtest validity is asserted."], "as_of": "2025-01-15T16:00:00Z", "filed": null, "pit_validated": false, "counts": {"requested": 3722, "output": 2565, "shortfall": 1157, "snapshot_universe": 3722, "collection_available": 2565, "collection_missing": 1140, "overlap": 0, "no_data": 17, "universe_delta": 0}, "coverage": {"requested": 3722, "collection_accounted": 2582, "collection_accounted_ratio": 0.69371306, "collection_available": 2565, "collection_available_ratio": 0.68914562, "snapshot_output_ratio": 0.68914562}, "skip_counts": {"already_processed": 0, "no_data": 17, "collection_missing": 1140}, "skip_categories": {"already_processed": {"count": 0, "sample": [], "sample_limit": 8, "sample_is_exhaustive": true}, "no_data": {"count": 17, "sample": ["S03706", "S03707", "S03708", "S03709", "S03710", "S03711", "S03712", "S03713"], "sample_limit": 8, "sample_is_exhaustive": false}, "collection_missing": {"count": 1140, "sample": ["S02566", "S02567", "S02568", "S02569", "S02570", "S02571", "S02572", "S02573"], "sample_limit": 8, "sample_is_exhaustive": false}}, "outside_snapshot_universe": {"count": 0, "sample": [], "sample_limit": 8, "sample_is_exhaustive": true}}

## upstream_gap / compare_symbol_sets
{"tool": "compare_symbol_sets", "complete": true, "evidence_complete": true, "status": "complete", "truncated": false, "limitations": ["Synthetic evidence only.", "Filed dates are unavailable; point-in-time validity is not established.", "No backtest validity is asserted."], "as_of": "2025-01-15T16:00:00Z", "filed": null, "pit_validated": false, "counts": {"requested": 3722, "output": 2565, "shortfall": 1157, "snapshot_universe": 3722, "collection_available": 2565, "collection_missing": 1140, "overlap": 0, "no_data": 17, "universe_delta": 0}, "coverage": {"requested": 3722, "collection_accounted": 2582, "collection_accounted_ratio": 0.69371306, "collection_available": 2565, "collection_available_ratio": 0.68914562, "snapshot_output_ratio": 0.68914562}, "differences": {"requested_not_output": {"count": 1157, "sample": ["S02566", "S02567", "S02568", "S02569", "S02570", "S02571", "S02572", "S02573"], "sample_limit": 8, "sample_is_exhaustive": false}, "output_not_requested": {"count": 0, "sample": [], "sample_limit": 8, "sample_is_exhaustive": true}, "overlap": {"count": 0, "sample": [], "sample_limit": 8, "sample_is_exhaustive": true}, "universe_delta": {"count": 0, "sample": [], "sample_limit": 8, "sample_is_exhaustive": true}, "collection_missing": {"count": 1140, "sample": ["S02566", "S02567", "S02568", "S02569", "S02570", "S02571", "S02572", "S02573"], "sample_limit": 8, "sample_is_exhaustive": false}, "no_data": {"count": 17, "sample": ["S03706", "S03707", "S03708", "S03709", "S03710", "S03711", "S03712", "S03713"], "sample_limit": 8, "sample_is_exhaustive": false}, "unexplained": {"count": 0, "sample": [], "sample_limit": 8, "sample_is_exhaustive": true}}, "reconciliation": {"output": 2565, "overlap": 0, "output_plus_overlap": 2565, "universe_delta": 0, "output_plus_overlap_plus_delta": 2565, "collection_missing": 1140, "no_data": 17, "accounted_requested": 3722, "requested": 3722, "disjoint_partition": true, "balanced": true}}

## missing_manifest / inspect_snapshot_health
{"tool": "inspect_snapshot_health", "complete": false, "evidence_complete": false, "status": "incomplete", "truncated": false, "limitations": ["Synthetic evidence only.", "Filed dates are unavailable; point-in-time validity is not established.", "No backtest validity is asserted.", "missing:snapshot_manifest.json", "Missing or invalid evidence cannot exclude any cause.", "No diagnosis or recovery conclusion is supported."], "counts": {}, "coverage": null}

## missing_manifest / compare_manifests
{"tool": "compare_manifests", "complete": false, "evidence_complete": false, "status": "incomplete", "truncated": false, "limitations": ["Synthetic evidence only.", "Filed dates are unavailable; point-in-time validity is not established.", "No backtest validity is asserted.", "missing:snapshot_manifest.json", "Missing or invalid evidence cannot exclude any cause.", "No diagnosis or recovery conclusion is supported."], "counts": {}, "coverage": null}

## missing_manifest / inspect_skip_reasons
{"tool": "inspect_skip_reasons", "complete": false, "evidence_complete": false, "status": "incomplete", "truncated": false, "limitations": ["Synthetic evidence only.", "Filed dates are unavailable; point-in-time validity is not established.", "No backtest validity is asserted.", "missing:snapshot_manifest.json", "Missing or invalid evidence cannot exclude any cause.", "No diagnosis or recovery conclusion is supported."], "counts": {}, "coverage": null}

## missing_manifest / compare_symbol_sets
{"tool": "compare_symbol_sets", "complete": false, "evidence_complete": false, "status": "incomplete", "truncated": false, "limitations": ["Synthetic evidence only.", "Filed dates are unavailable; point-in-time validity is not established.", "No backtest validity is asserted.", "missing:snapshot_manifest.json", "Missing or invalid evidence cannot exclude any cause.", "No diagnosis or recovery conclusion is supported."], "counts": {}, "coverage": null}