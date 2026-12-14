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
