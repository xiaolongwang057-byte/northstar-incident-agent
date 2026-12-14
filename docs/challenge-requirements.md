# NorthStar Incident Agent — Challenge Requirements

## 1. 文档目的

本文件用于整理官方活动的参与条件、技术要求、Required / Bonus、
提交物、演示要求及验收证据。

参考访问日期：2026-12-14

核验声明：

当前未提供可逐项核对的官方活动页面内容，也未完成官方页面的独立
逐项访问核验。因此，本文件中涉及活动规则、日期、模型限制、
harness 限制、评分条件及提交物强制性的内容均标记为 UNVERIFIED。

2026-12-14 为指定的参考访问日期，不作为已经成功打开并核验官方页面
的证明。

不得将本文件中的项目准备建议直接引用为官方规则。

## 2. 状态定义

| 状态 | 含义 |
| --- | --- |
| VERIFIED | 已通过官方原文或可复查的实际执行证据确认 |
| UNVERIFIED | 尚未打开官方页面逐项确认 |
| PENDING | 项目侧尚未完成相应交付或验收 |
| NOT_APPLICABLE | 经官方规则确认后判定不适用 |

规则是否已核验与项目是否已经实现是两个独立维度。

例如，项目完成 Mock demo，并不意味着官方一定接受 Mock demo 作为
有效提交证据。

## 3. 官方来源登记

| 来源 | 用途 | 核验状态 |
| --- | --- | --- |
| 官方活动首页 | 活动名称、主办方、时间范围 | UNVERIFIED |
| 官方 Rules 页面 | 资格、地区、团队及限制 | UNVERIFIED |
| 官方 Requirements 页面 | Required 与 Bonus | UNVERIFIED |
| 官方 Judging Criteria | 评分维度与权重 | UNVERIFIED |
| 官方 Submission 页面 | 提交字段、文件格式及链接要求 | UNVERIFIED |
| 官方 FAQ | 特殊情况、测试账号及演示说明 | UNVERIFIED |
| 官方模型说明 | Qwen 型号、版本及部署限制 | UNVERIFIED |
| 官方 harness 说明 | 指定或允许的 Agent harness | UNVERIFIED |
| 官方 Sentry 集成说明 | 可观测性及证据要求 | UNVERIFIED |

官方活动 URL：UNVERIFIED

当前没有足够信息确定具体活动页面地址，不填写推测性链接。

正式提交前，应为每条强制要求补充官方原文位置、页面 URL、
最后核验日期及对应项目证据。

## 4. 活动日期

所有时间均需以官方活动页面公布的时间及其时区为准。

| 时间节点 | 官方日期 | 状态 |
| --- | --- | --- |
| 活动开始 | 待核验 | UNVERIFIED |
| 报名开始 | 待核验 | UNVERIFIED |
| 报名截止 | 待核验 | UNVERIFIED |
| 有效开发时间范围 | 待核验 | UNVERIFIED |
| 提交开始 | 待核验 | UNVERIFIED |
| 提交截止 | 待核验 | UNVERIFIED |
| 评审开始 | 待核验 | UNVERIFIED |
| 评审结束 | 待核验 | UNVERIFIED |
| 获奖结果公布 | 待核验 | UNVERIFIED |
| 官方时区 | 待核验 | UNVERIFIED |

日期处理原则：

- 不根据参考访问日期推断活动截止日期。
- 不默认官方时间为 UTC 或本地时间。
- 核实提交截止与报名截止是否不同。
- 核实截止后是否允许更新代码、视频或演示链接。
- 核实既有项目、历史代码及活动前开发成果是否允许使用。

以上规则均为 UNVERIFIED，直至完成官方页面核对。

## 5. Required — 必选要求核验清单

以下为待核验的 Required 候选项，不代表官方已经明确要求全部内容。

| ID | 待核验要求 | 官方状态 | 项目现状 |
| --- | --- | --- | --- |
| R01 | 提交可运行的 Agent 项目 | UNVERIFIED | Mock 骨架已运行 |
| R02 | 使用指定或允许的 Qwen 模型 | UNVERIFIED | 真实模型待验证 |
| R03 | 使用指定或允许的 Agent harness | UNVERIFIED | 合规性待核验 |
| R04 | 展示模型与工具调用闭环 | UNVERIFIED | Mock 链路已运行 |
| R05 | 集成 Sentry 可观测性 | UNVERIFIED | 真实 DSN 待验证 |
| R06 | 提供 Sentry Trace 截图 | UNVERIFIED | 待真实 Trace |
| R07 | 提供项目源码或仓库链接 | UNVERIFIED | 提交链接待准备 |
| R08 | 提供安装及运行说明 | UNVERIFIED | README 文档准备中 |
| R09 | 提供视频或有效 Demo | UNVERIFIED | 正式提交物待准备 |
| R10 | 提供必要的测试账号说明 | UNVERIFIED | 视演示方式决定 |
| R11 | 提供项目介绍及使用场景 | UNVERIFIED | 待整理正式版本 |
| R12 | 满足活动时间及原创性要求 | UNVERIFIED | 待核验 |
| R13 | 满足参与资格和团队限制 | UNVERIFIED | 待核验 |
| R14 | 满足许可证及第三方依赖要求 | UNVERIFIED | 待核验 |

Required 的最终列表必须由官方页面逐项确认，不得根据本表自行认定。

## 6. Bonus — 加分项核验清单

以下内容仅作为项目可选增强方向。

是否属于官方 Bonus、是否有额外分值以及具体评分标准，均为
UNVERIFIED。

| ID | 候选增强方向 | 官方状态 | 项目状态 |
| --- | --- | --- | --- |
| B01 | 更完整的 Agent Trace 可视化 | UNVERIFIED | 待真实 Sentry |
| B02 | 模型、工具及根 span 的清晰关联 | UNVERIFIED | 待真实 Trace |
| B03 | 真实模型 Token 使用统计 | UNVERIFIED | 待验证 |
| B04 | 基于证据的诊断结果与不确定性表达 | UNVERIFIED | 仅有 Mock 状态证据 |
| B05 | 可复现的多场景演示 | UNVERIFIED | 待准备 |
| B06 | 故障处理与降级行为展示 | UNVERIFIED | 待准备 |
| B07 | 隐私保护与遥测数据最小化 | UNVERIFIED | 待实际审查 |
| B08 | 自动化测试及工程质量 | UNVERIFIED | 48 passed, 6 warnings |
| B09 | 可访问的在线交互 Demo | UNVERIFIED | 待准备 |
| B10 | 可量化的真实评估结果 | UNVERIFIED | 尚无已验证数据 |

不得将本表作为官方评分标准，也不得声明已经获得任何 Bonus 分值。

## 7. 模型要求

### 7.1 官方要求待核验

- [ ] 是否必须使用 Qwen。
- [ ] 是否限定具体 Qwen 型号或版本。
- [ ] 是否限定模型参数规模。
- [ ] 是否允许本地部署。
- [ ] 是否允许 Ollama。
- [ ] 是否允许 OpenAI-compatible endpoint。
- [ ] 是否必须使用指定云端模型服务。
- [ ] 是否允许使用多个模型。
- [ ] 是否允许模型 fallback。
- [ ] 是否要求公开模型配置。
- [ ] 是否要求展示真实模型调用证据。
- [ ] 是否允许仅使用 Mock 模型完成部分演示。

以上项目全部为 UNVERIFIED。

### 7.2 本项目计划

NorthStar Incident Agent 的计划方向是接入真实 Qwen 模型，并验证
模型与工具之间的执行闭环。

候选接入路径：

1. 本地 Ollama 运行 Qwen。
2. 使用兼容现有模型适配器的真实 Qwen endpoint。

上述路径是否满足官方活动规则：UNVERIFIED。

项目当前已验证的是 Mock 模式，不是实际 Qwen 推理。

### 7.3 真实模型证据建议

正式演示时建议准备：

- 模型名称与版本。
- 模型服务类型。
- 模型调用次数。
- 工具调用次数。
- 脱敏后的执行状态。
- 可关联到同一次执行的 Sentry Trace。
- 在实际响应提供时记录 Token 使用量。

证据不得包含：

- API Key 或其他认证凭据。
- 真实邮箱。
- 服务器 IP。
- 完整 prompt。
- 完整模型 response。
- 原始事故日志。

## 8. Agent harness 要求

harness 在本文件中指负责组织模型调用、工具执行、状态管理及执行
流程的 Agent 运行框架或执行层。

### 8.1 官方限制待核验

| 问题 | 状态 |
| --- | --- |
| 是否必须使用官方指定 harness | UNVERIFIED |
| 是否允许自定义 Python runner | UNVERIFIED |
| 是否允许第三方 Agent 框架 | UNVERIFIED |
| 是否允许直接使用模型 SDK | UNVERIFIED |
| 是否要求多步工具调用 | UNVERIFIED |
| 是否要求特定工具协议 | UNVERIFIED |
| 是否要求公开 harness 源码 | UNVERIFIED |
| 是否要求执行过程可观测 | UNVERIFIED |
| 是否限制模型调用或工具调用次数 | UNVERIFIED |

### 8.2 本项目当前实现范围

已生成的相关模块：

    agent/model.py
    agent/tools.py
    agent/runner.py
    agent/telemetry.py

Mock demo 实际记录：

    model_calls=2
    tool_calls=1

上述结果只能证明本次受控演示记录了相应调用次数，不能证明：

- 已满足官方 harness 限制。
- 已完成真实模型工具调用。
- 已完成官方要求的全部 Agent 行为。
- 已通过活动评审。

## 9. Sentry Trace 截图

### 9.1 官方要求

是否强制提交 Sentry Trace 截图：UNVERIFIED。

以下细节均待确认：

- 截图数量。
- 文件格式。
- 分辨率或尺寸限制。
- 是否要求完整 Trace waterfall。
- 是否要求显示模型名称。
- 是否要求显示工具调用。
- 是否要求显示 Token 使用情况。
- 是否要求显示异常或错误处理。
- 是否允许通过视频替代截图。
- 是否要求提供可访问的 Sentry 链接。

### 9.2 项目建议证据

真实 DSN 验收通过后，建议准备以下截图：

截图 A：Agent Trace 总览

- 一个可识别的根执行 span。
- 模型及工具 span。
- 正确的父子关系。
- 可读的执行顺序。

截图 B：模型调用详情

- 模型名称。
- 调用类型。
- 调用状态。
- 实际可获得的 Token 字段。
- 不显示完整输入或输出。

截图 C：工具调用详情

- 工具名称。
- 工具调用状态。
- 与 Agent 执行的关联关系。
- 不显示敏感参数或原始工具结果。

截图 D：可选异常或证据不足场景

- 实际发生的受控状态。
- 可验证的处理结果。
- 不将正常的 insufficient_evidence 状态伪装成系统异常。

当前状态：所有真实 Sentry 截图均待准备。

本地 runs/mock_vertical.json 不能冒充 Sentry Trace UI 截图。

## 10. 视频或有效 Demo

### 10.1 官方要求待核验

| 要求 | 状态 |
| --- | --- |
| 是否必须提交视频 | UNVERIFIED |
| 是否允许有效 Demo 替代视频 | UNVERIFIED |
| 是否要求同时提供视频和 Demo | UNVERIFIED |
| 视频时长与格式 | UNVERIFIED |
| 视频托管平台要求 | UNVERIFIED |
| Demo 是否必须在线部署 | UNVERIFIED |
| Demo 是否必须无需登录 | UNVERIFIED |
| Demo 有效访问期限 | UNVERIFIED |
| 是否允许本地运行演示 | UNVERIFIED |
| 是否要求使用真实模型 | UNVERIFIED |

不得在官方规则核验之前假设“视频或 Demo”已经构成官方认可的
二选一关系。

### 10.2 建议演示流程

1. 简要介绍 NorthStar Incident Agent 的使用场景。
2. 展示经过脱敏的模拟事故输入。
3. 启动一次真实模型 Agent 执行。
4. 展示模型调用与工具调用。
5. 展示结构化执行结果。
6. 展示与同一次执行关联的真实 Sentry Trace。
7. 说明证据不足时的处理方式。
8. 说明项目当前能力及限制。

真实模型或 Sentry 尚未完成验收时，只能明确标注为 Mock 演示，
不得通过配音、字幕或剪辑暗示已经完成真实集成。

### 10.3 有效 Demo 建议检查项

- [ ] 链接能够正常打开。
- [ ] 评审人员具备必要的访问权限。
- [ ] 不依赖开发者本机的私有网络环境。
- [ ] 演示数据经过脱敏。
- [ ] 不要求评审人员提供自己的生产凭据。
- [ ] 若需登录，已准备受限测试账号。
- [ ] 真实依赖服务在评审期间可用。
- [ ] 错误信息不泄露内部配置。
- [ ] README 包含可复现的使用说明。
- [ ] 视频与 Demo 所展示的功能和实际代码一致。

以上为项目交付建议，不是已经核验的官方强制要求。

## 11. 测试账号说明

### 11.1 官方要求

是否必须提供测试账号：UNVERIFIED。

需要进一步确认：

- 是否允许需要登录的 Demo。
- 是否必须提供用户名及密码。
- 是否允许临时访问凭据。
- 是否存在专用的私密提交字段。
- 是否要求匿名访问。
- 是否限制第三方登录。

### 11.2 项目建议

如果 Demo 无需登录，可在正式提交说明中写明：

    Authentication: Not required.
    Demo data: Synthetic and sanitized.

如果 Demo 需要登录，可采用以下说明模板：

    Authentication: Required.
    Test account: Provided through the designated private channel.
    Access scope: Restricted demonstration environment.
    Data: Synthetic and sanitized.
    Expiration: Defined for the evaluation period.

安全要求：

- 不在公开 README 中写入账号密码。
- 不在公开仓库中提交访问凭据。
- 不使用真实个人邮箱作为公开测试账号说明。
- 不向评审人员提供生产环境权限。
- 不共享开发者个人 Sentry 凭据。
- 评审结束后撤销或轮换临时访问权限。

当前没有已记录的测试账号交付结果。

## 12. 提交物准备清单

| 提交物 | 当前项目状态 | 官方要求状态 |
| --- | --- | --- |
| 项目名称及简介 | 待整理正式版本 | UNVERIFIED |
| 源码仓库链接 | 待确认 | UNVERIFIED |
| README | 文档准备中 | UNVERIFIED |
| 安装说明 | 文档准备中 | UNVERIFIED |
| 真实 Qwen 执行证据 | PENDING | UNVERIFIED |
| harness 合规说明 | PENDING | UNVERIFIED |
| Sentry Trace 截图 | PENDING | UNVERIFIED |
| 演示视频 | PENDING | UNVERIFIED |
| 有效 Demo 链接 | PENDING | UNVERIFIED |
| 测试账号说明 | 视演示方式决定 | UNVERIFIED |
| 测试结果 | 已记录 48 passed, 6 warnings | UNVERIFIED |
| 隐私与数据处理说明 | 待实际审查 | UNVERIFIED |
| 许可证及第三方声明 | 待核验 | UNVERIFIED |

## 13. 最终核验门槛

在声明项目满足官方活动要求之前，必须完成：

1. 确认官方活动名称及页面 URL。
2. 逐项核实 Required。
3. 逐项核实 Bonus。
4. 核实活动日期、时区及提交截止时间。
5. 核实 Qwen 型号、部署方式及模型服务限制。
6. 核实 harness 要求。
7. 核实 Sentry Trace 的截图及展示要求。
8. 核实视频与有效 Demo 的提交关系。
9. 核实测试账号及访问权限要求。
10. 为每项强制要求关联实际可复查的证据。
11. 检查所有公开材料中的敏感信息。
12. 将无法确认的规则继续保留为 UNVERIFIED。

当前结论：

官方活动规则尚未完成逐项核验，不能声明 NorthStar Incident Agent
已经满足全部 Required、获得 Bonus 或具备最终提交资格。
