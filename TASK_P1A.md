# P1A：合成事故 fixtures 与确定性证据工具（仅本阶段）

在 /home/ubuntu/northstar-incident-agent 内实现，保持现有 48 项测试和 demo_vertical.py 不变。不要修改生产、不要部署、不要接真实账户。由 GPT6.3 Astra 生成代码，输出 FILE blocks 供主 Agent 落盘。

## 范围
只做合成 fixture 生成器、只读证据工具及测试；不做动态 Agent、不修改现有 runner.py/model.py/telemetry.py、不做 naive/fixed 实验、不写投稿文章。

## 三个场景
使用 fixtures/build_fixtures.py 以紧凑定义生成完整合成数据，避免手工输出几千个 ticker。每个场景目录包含 incident.json、collection_manifest.json、snapshot_manifest.json（missing_manifest 场景刻意缺失）、symbols.json、expected.sealed.json、recovery.sealed.json（若适用）。sealed 文件只能被测试读取，证据工具禁止读取。

1. real_overlap：requested=3722，异常 snapshot output=2565；overlap=1136；no_data=17；universe_delta=4；恢复 output=3705。集合分配为 baseline 2565 + overlap 1136 + delta 4 + no_data 17 = 3722。恢复集合=baseline+overlap+delta，恰好 3705。用 S00001 等合成代码生成，不包含真实 ticker。
2. upstream_gap：初始 requested/output 与 real_overlap 相同，但 overlap=0；存在上游 coverage gap/collection missing 证据，预期根因不同。恢复文件可存在但封存。
3. missing_manifest：关键 snapshot_manifest.json 缺失，工具必须返回不完整证据，不能推断 overlap 或给出恢复结论。

## 工具
新增 agent/incident_tools.py，不读取 sealed 文件，不联网、不执行代码：
- inspect_snapshot_health(fixture_dir)
- compare_manifests(fixture_dir)
- inspect_skip_reasons(fixture_dir)
- compare_symbol_sets(fixture_dir)
- verify_recovery(fixture_dir) 仅在参数 diagnosis_frozen=True 时可用，否则抛 EvidenceSealedError。

返回结构化、截断安全的结果：证据是否完整、计数字段、skip分类、集合差异、coverage、limitations；不得返回 expected.sealed 中的结论。缺文件或输出截断必须标 incomplete，不能用缺证据否定根因。

## 数学与 PIT
- real_overlap 必须解释 2565+1136=3701，与恢复 3705 的 4 只差异来自 universe_delta。
- as_of、filed 分离；该 fixture 不用真实 filing 日期，不宣称回测有效性。

## 测试
新增 tests/test_incident_tools.py，至少覆盖：三场景证据完整性、overlap 与 upstream 路径输出不同、4只集合对账、no_data 17、sealed 访问拒绝、诊断冻结前 verify_recovery 拒绝、冻结后可验证、缺 manifest 不输出根因、canary/任意路径不泄露。保留现有测试全绿。

## 文件格式
### FILE: relative/path
```python或json或markdown
内容
```
