# NorthStar Incident Agent 实施计划书 v1.2

日期：2026-12-14  
状态：GPT6.3 Astra 复审 PASS，主人已授权开工，**P0 进行中**

## v1.2 强制契约补充（与后文冲突时以本节为准）

### A. 冻结实验矩阵与配对反事实
- 从现有 fixture 派生至少一组配对反事实：除移除/替换一项关键证据外，其他输入、模型、采样、工具和评分规则完全一致；预先声明预期结论或停止行为变化。不增加第四类事故。
- `naive`=未优化动态 Agent；`fixed`=优化后的动态 Agent；`fixed_order_baseline` 与 `fixed` 仅调查调度策略不同，其他工具、证据策略、模型和输入一致。
- 安全预算、隐私、证据门槛不可关闭，不作为实验变量。单变量性能修复选“工具输出裁剪”；去重若列为安全策略则不得同时作为修复变量。冻结模型版本、采样参数、输入、重复次数和评分规则。

### B. 根因证据判定表与恢复信息隔离
P1 为每场景建立机器可验证表：必要证据、联合成立谓词、反证、缺失时最高结论等级和预期终态。
- overlap：必须联合证明唯一股票集合异常、实际跳过机制、对应执行证据；仅凭集合重合、日志或代码存在不能确定根因。
- upstream_gap：必须有上游失败/覆盖缺失及其与下游未生成集合的对应；排除“无 overlap 即上游故障”。
- missing evidence：只允许证据支持的最高等级结论，等价证据存在时不得机械拒答。
诊断冻结前，恢复摘要、修复后测试、修复后代码及可揭示答案的元数据全部密封；`verify_recovery` 在诊断阶段不可调用，冻结后独立开放验证。P1 反泄露测试覆盖文件、工具返回、异常和 metadata 旁路。

### C. 硬停止、截断语义与遥测允许清单
- 使用全局单调时钟 deadline；模型、工具和重试仅获得剩余时间，支持超时取消。重试计入总预算；单次模型输出最多 800 Token。
- 终态补充 `model_failed`、`protocol_failed`；连续 2 次非法动作进入 protocol_failed，模型重试耗尽进入 model_failed。主动停止按证据给 diagnosed/partial/insufficient； deadline 到达且诊断未冻结为 budget_exhausted；工具异常为 tool_failed。已冻结的有效诊断不被后续遥测异常改写。
- 工具输出截断必须带 `incomplete=true`；截断结果不得证明集合完整、事实不存在或恢复完成。
- 遥测使用允许字段清单，不依赖“默认不采集”。P0.5 在正常模型调用、工具参数、异常消息和自动 instrumentation 中放入合成敏感 canary，检查实际发送 payload/事件，确认 canary 不泄露，而非只检查配置。

---

## 1. 核心定位与合规基线

交付开源 Python 项目 **Evidence-Gated Incident Agent**：Agent 在有限预算内根据证据动态选择调查动作；确定性代码负责计算与证据裁决；证据不足停止；不提供生产修改能力。

官方依据：
- 活动：https://dev.to/devteam/join-the-sentry-agent-tracing-challenge-3000-in-prizes-across-three-winners-45a4
- 截止：2026-12-27 23:59 PST；文章需 `#sentrychallenge`。
- 必须：模型/工具/Token Trace、性能（延迟/Token/成本）、故障与修复、Sentry 截图、视频或可访问 Demo。
- Conversations/坏工具调用/浪费 Token 为 Bonus；open-weight 模型与开源 harness 为“fit well”，不表述为硬性资格。
- 最终 Demo 采用开源权重模型 + 开源 Python harness；GPT6.3 Astra 仅做设计评审。

P0 建 `docs/challenge-requirements.md`，记录官方 URL、访问日期、Required/Bonus/Optional/Unverified、SDK 文档版本和交付映射；影响资格或主要交付的 Unverified 不得进入开发。

## 2. 实施顺序（前置消除外部风险）

- **P0**：规则、公开数据权、计划审批；准备 Sentry 项目与 DSN。
- **P0.5 最小垂直链路**：真实选定模型 → 一次只读工具 → 真实模型第二次调用 → 真实 Sentry。
- **P1**：fixture、确定性工具、证据契约。
- **P2**：Agent 动作契约、安全状态机、固定顺序对照。
- **P3**：Trace 驱动 Agent 修复、对照实验与恢复复验。
- **P4**：公开 Demo、截图、文章和干净环境复现。

P0.5 未通过，不扩展完整 Agent。验收：真实模型与工具出现在目标 Agent 视图；父子/顺序正确；Token 来源可追溯且无重复统计；延迟可读；无 DSN 仍可本地运行；版本锁定；默认不上传完整 prompt/工具输出。

## 3. 职责与动作契约

LLM 只负责：提出候选假设、选择调查优先级和下一工具、在新证据下调整路径、解释已证实结论。
确定性代码负责：manifest 解析、数量/集合计算、引用校验、证据门槛、预算、终止和恢复断言。系统不提供 Shell、任意 Python、任意路径读取或生产写操作。

工具最多 7 个：`inspect_snapshot_health`、`compare_manifests`、`inspect_skip_reasons`、`inspect_upstream_coverage`、`inspect_revision_policy`、`compare_symbol_sets`、`verify_recovery`。测试产物若来自历史，必须标注 historical，不冒充本次执行。

模型只允许：`call_tool`、`submit_diagnosis`、`request_stop`。每次调用记录 `hypothesis_id`、`decision_basis(evidence_ids)`、`expected_observation`；Harness 校验合法性，不保存私有长思维链。

## 4. 三场景与反泄露

统一使用无语义 `case_id`，模型和工具看不到目录语义、预期根因或 evaluation oracle。真实脱敏/派生/合成来源、业务时间、统计单位、转换和 checksum 写入 metadata；评测答案独立存放。

1. **overlap 案例**：保留异常/正常 manifest、日志、代码/历史测试和恢复摘要。
2. **上游缺失案例**：有独立上游失败证据及“上游缺失集合→下游未生成集合”的对应，不能仅凭“无 overlap”判根因。
3. **缺证据案例**：明确哪项关键事实因 manifest 缺失而不可证明，并排除等价副本/恢复摘要旁路；若剩余证据仍可独立证明，则允许部分诊断而非机械拒答。

Mock 只验证功能/契约，不能作为 Agent 自主性证据。至少两个场景的真实模型运行须出现由证据驱动的不同调查路径；证据变化后至少一次合理调整假设。

## 5. 数据与证据契约

证据项含：`evidence_id`、来源、业务时间、统计单位、支持的事实、限制。结论含：`claim_type(fact/inference/unknown)`、证据引用、适用条件、未知项。文件存在、事实成立、因果成立分开校验；证据不足不能进入确定根因。

overlap 集合对账至少计算 A（异常快照唯一股票）、O（overlap 唯一股票）、R（恢复集合）的交集/并集/差集、重复与其他排除原因。只有口径、时间、唯一性一致时才描述净差 4；否则保留 unknown，不宣称完全恢复。

PIT 验收明确快照截止、修订可用时间、默认拒绝边界、accept_revisions 语义及是否属于事后重述；缺时间字段则标 `unverified`，不得宣称无未来信息或原时点完全恢复。

## 6. Agent 真实性与固定顺序对照

增加轻量 `fixed_order_baseline`，复用相同工具/证据策略，仅按固定顺序调查。比较诊断正确性、工具尝试/执行数、无关检查、停止正确率、延迟与模型开销；若固定顺序更好必须如实报告，不强行证明 LLM 优越。

模型不得读取 oracle，Harness 不按 fixture 名称选根因。真实模型记录须证明路径差异，不把预设三分支包装成自主调查。

## 7. naive/fixed 实验与指标口径

先冻结一个合理 naive 基线，不刻意制造稻草人。至少保留一个由 Sentry 发现直接对应的**单变量修复**（例如仅裁剪工具输出或仅去重重复调用），再展示组合 fixed；避免把全部改进混为因果。

每个场景重复运行并保存原始 runs，报告次数、中位数和波动，不以单次结果证明稳定性。Mock 与真实模型结果分开。

- Token：优先 endpoint `usage`；无 usage 时用明确 tokenizer 估算并标注，禁止混算/重复累计。
- 延迟：端到端、模型、工具、重试分别用 wall-clock 记录。
- 成本：本地模型 API 边际费用记 $0，但不宣称推理无成本；可选记录硬件/耗电，不套商业单价冒充实际费用。
- 质量：根因/停止/集合不变量由独立 oracle 和确定性断言评分。

## 8. 安全状态与硬预算

系统仅是本地只读调查器，不含生产 patch/replay 能力。沙箱测试与重放是独立 fixture 工具，人工批准只是记录，不暗示生产执行。

统一终态：`diagnosed`、`partial_diagnosis`、`insufficient_evidence`、`budget_exhausted`、`tool_failed`。naive 也不能执行写操作或绕过隐私约束；其“越权建议”仅作为文本错误评分。

初始预算（P0.5/P1 可校准）：最多 8 次模型调用、10 次工具调用、单工具输出 4000 字符、相同调用去重、单场景 120 秒；超限进入明确终态，不无限重试。

## 9. Sentry 与可观测性

P0.5 按当前官方文档确定 span，不预写字段。完整阶段覆盖：Agent Run、规划、模型调用、工具调用、错误/重试、历史或本次测试标识、恢复验证。Token、成本、延迟只记录可追溯口径；默认不上传完整 prompt/response。

无 DSN 输出本地 JSON Trace；有 DSN 输出真实 Trace ID。截图至少对应：总览性能、naive waterfall、fixed waterfall、错误/重试或 Issue；Conversations 仅在真实可用时作为 Bonus。

## 10. 交付与公开要求

- MIT 或明确开源许可证；依赖/模型/数据许可与版本锁定。
- 三 fixture、七个以内工具、Agent、fixed-order baseline、naive/fixed、本地 JSON Trace、pytest。
- `MOCK_LLM=1` 无 Key 复现；真实模型路径单独验证。
- README 干净环境复现、限制、成本口径、证据与 PIT 语义。
- **实际演示视频或可公开访问 Demo**，视频脚本不算完成；评委无需私有登录。
- DEV 文章数字必须来自对应版本 runs；真实证据不能公开时改用明确标注的合成 replay，并撤销“生产原始证据”表述。

## 11. 验收门与分工

- P0：官方矩阵、公开数据权、计划通过、主人批准。
- P0.5：真实模型/工具/Sentry 垂直链路全部通过，否则停止扩展。
- P1：fixture 校验、反泄露、集合/PIT 语义、敏感扫描通过。
- P2：真实模型路径差异、固定顺序对照、预算与终态通过。
- P3：单变量修复与对照实验可复现，所有性能数字有 runs。
- P4：干净环境复现、真实 Sentry 截图、可访问 Demo、文章一致。

主人只负责：计划批准、P0.5 前提供 Sentry DSN/登录协助、GitHub/DEV 发布确认。其余由 Agent 实施。

## 12. 停止条件

模型无法稳定遵循动作契约则缩小决策范围或更换开源权重模型，不用脚本冒充；Sentry 目标视图/Token 不可验证则停在 P0.5；证据无法公开则用合成 replay；范围膨胀时砍面板、通用平台和生产自动化，保三场景、真实 Trace、对照实验与可访问 Demo。
