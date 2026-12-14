# NorthStar Incident Agent

NorthStar Incident Agent 是一个面向故障分析场景的 Agent 项目，当前处于
P0 + P0.5 骨架与可观测性垂直切片验证阶段。

当前重点是验证模型调用、工具调用、执行流程和遥测记录之间的最小闭环，
而不是交付可直接用于生产环境的自动故障诊断系统。

## 1. 当前状态

| 项目 | 状态 |
| --- | --- |
| Agent 基础骨架 | 已完成代码生成 |
| 配置、模型、工具及执行模块 | 已完成代码生成 |
| Telemetry 模块 | 已完成代码生成 |
| 依赖安装 | 已实际执行 |
| 自动化测试 | 48 passed, 6 warnings |
| Mock vertical demo | 已实际运行成功 |
| Local JSON telemetry | 已通过 Mock demo 验证 |
| 真实 Qwen endpoint | 待验证 |
| 真实 Ollama 模型调用 | 待验证 |
| 真实 Sentry DSN | 待验证 |
| Sentry Trace UI | 待验证 |
| P0.5 整体验收 | 尚未完全通过 |

重要说明：

- Mock demo 验证的是受控输入下的执行链路。
- Mock 模型输出不代表真实 Qwen 的推理结果。
- Mock 工具调用不代表真实生产环境的数据查询。
- Local JSON telemetry 成功不代表 Sentry 已成功接收事件。
- 当前没有经过验证的生产诊断准确率、延迟或成本数据。

## 2. 项目结构

    agent/
        config.py          配置模块
        model.py           模型调用模块
        tools.py           工具模块
        telemetry.py       遥测模块
        runner.py          Agent 执行模块
    demo_vertical.py       垂直切片演示入口
    runs/                  本地运行产物目录
    docs/
        challenge-requirements.md
        sentry-vertical-slice.md
    P0_P05_REPORT.md

项目另包含两组自动化测试。具体测试文件名及位置以仓库实际内容为准。

## 3. 安装

### 3.1 创建虚拟环境

在项目根目录执行：

    python -m venv .venv

Linux / macOS：

    source .venv/bin/activate

Windows PowerShell：

    .venv\Scripts\Activate.ps1

确认解释器与包管理器：

    python --version
    python -m pip --version

Python 版本约束以仓库依赖声明为准。当前文档不声明未经验证的最低
Python 版本。

### 3.2 安装依赖

优先使用仓库实际提供的依赖声明。

如果仓库提供 requirements.txt：

    python -m pip install -r requirements.txt

如果仓库提供可安装的 pyproject.toml：

    python -m pip install -e .

如果测试依赖独立声明，还需要安装对应的测试依赖。

上述命令是按常见 Python 项目布局提供的安装说明，不代表已经确认仓库
同时存在这些依赖文件。

主 Agent 已实际完成依赖安装，但本次状态记录未提供完整安装命令、
依赖锁定文件或版本清单。

### 3.3 运行自动化测试

    python -m pytest

已记录的实际测试结果：

    48 passed, 6 warnings

注意：

- 6 条 warnings 尚不能视为已解决。
- 当前没有记录测试覆盖率。
- 测试通过不能替代真实模型与真实遥测后端的集成验收。

## 4. 运行 Mock 垂直切片

### 4.1 运行目的

Mock 模式用于验证：

1. Agent 执行流程能够启动。
2. 模型调用与工具调用能够形成最小执行链路。
3. 执行结果能够提供结构化状态。
4. 调用次数能够被记录。
5. 遥测结果能够写入本地 JSON 文件。

Mock 模式不依赖真实模型推理结果，也不应被用作真实故障诊断证据。

### 4.2 运行方式

在项目根目录使用演示入口：

    python demo_vertical.py

如入口提供显式 Mock 模式参数或依赖环境变量，请按照
demo_vertical.py 和 agent/config.py 中的实际定义启用 Mock 模式。

当前记录确认 Mock demo 已成功运行，但未提供当时使用的完整 CLI
参数，因此不将未经确认的参数写成已验证运行命令。

### 4.3 已验证的 Mock 输出

以下是本次实际运行结果的字段摘要，不是原始日志：

    status=insufficient_evidence
    model_calls=2
    tool_calls=1
    telemetry=local_json
    trace_file=runs/mock_vertical.json
    telemetry_error=false

字段说明：

| 字段 | 含义 |
| --- | --- |
| status | 本次执行返回的结构化状态 |
| model_calls | 本次执行记录的模型调用次数 |
| tool_calls | 本次执行记录的工具调用次数 |
| telemetry | 本次实际使用的遥测后端 |
| trace_file | 本地 Trace 产物路径 |
| telemetry_error | 本次执行报告的遥测错误标志 |

本次返回 insufficient_evidence，表示该演示场景下返回证据不足状态。

这不是对真实事故的诊断结论，也不能据此评价真实模型的诊断能力。

### 4.4 检查本地产物

确认本地文件存在并可解析：

    python -c "import json; from pathlib import Path; p=Path('runs/mock_vertical.json'); json.loads(p.read_text(encoding='utf-8')); print('JSON readable')"

该命令是建议的复核步骤，不是本次新增的已执行测试记录。

本地 Trace 只应保存经过约束和脱敏的数据。提交仓库、分享截图或制作
演示视频之前，应检查产物中是否包含敏感信息。

## 5. 配置真实 Qwen / Ollama

### 5.1 配置原则

真实模型接入需要确认以下配置：

| 配置项 | 用途 |
| --- | --- |
| 模型运行模式 | 选择 Mock 或真实模型 |
| 模型名称 | 指定实际部署的 Qwen 模型 |
| Base URL | 指向模型服务提供的 API 基础地址 |
| API credential | 在服务要求认证时提供凭据 |
| Timeout | 限制模型请求等待时间 |
| Tool calling | 确认模型及服务支持所需工具调用协议 |

实际环境变量名称、默认值、模式选择方式及配置优先级必须以
agent/config.py 和 agent/model.py 为准。

以下内容是接入配置示意，不是对现有代码配置接口的已核验声明。

### 5.2 使用 Ollama 提供 Qwen 模型

安装并启动 Ollama 后，选择本地实际可用的 Qwen 模型。

示例：

    ollama list

如果需要下载模型：

    ollama pull <QWEN_MODEL_TAG>

确认模型能够独立加载：

    ollama run <QWEN_MODEL_TAG>

模型标签应替换为实际可用且符合活动要求的版本。

如果模型适配器使用 OpenAI-compatible API，可采用 Ollama 对应的
兼容接口，例如：

    http://localhost:11434/v1

如果模型适配器使用 Ollama 原生 API，则应使用对应的原生接口配置，
不能直接假设两种协议可以互换。

### 5.3 配置示意

以下键名用于表达配置意图，复制前必须与实际配置模块逐项对照：

    MODEL_PROVIDER=<REAL_PROVIDER>
    MODEL_NAME=<QWEN_MODEL_TAG>
    MODEL_BASE_URL=http://localhost:11434/v1
    MODEL_API_KEY=<INJECT_AT_RUNTIME>

不得将真实凭据写入 README、源码、测试夹具或版本控制中的配置文件。

对于无需认证的本地服务，按照实际客户端和适配器的要求处理认证字段，
不要假设必须配置真实 API Key。

### 5.4 真实模型验收

接入真实模型后，至少完成以下检查：

- [ ] 确认执行路径未使用 Mock 模型。
- [ ] 确认实际模型名称与部署模型一致。
- [ ] 确认 endpoint 可用且协议匹配。
- [ ] 确认模型能够返回应用所需的结构化结果。
- [ ] 确认工具调用请求能够被正确解析。
- [ ] 确认工具结果能够参与后续模型调用。
- [ ] 确认调用上限、超时和异常行为符合项目设计。
- [ ] 确认模型调用计数与实际执行一致。
- [ ] 确认 Token 数据来自实际模型响应或明确标识的统计来源。
- [ ] 确认未记录完整 prompt、response 或原始工具日志。

当前状态：待验证。

## 6. 配置 Sentry DSN

### 6.1 准备工作

1. 准备可用于演示的 Sentry 项目。
2. 获取对应项目的 DSN。
3. 通过运行时环境变量或安全的凭据管理机制注入 DSN。
4. 确认 agent/telemetry.py 中的初始化逻辑、采样配置及后端选择条件。
5. 确认 Sentry Python SDK 的实际安装版本。

DSN 配置示意：

    SENTRY_DSN=<INJECT_AT_RUNTIME>

SENTRY_DSN 是常见的 Sentry SDK 配置方式。项目是否还需要显式选择
telemetry 后端，应以 agent/config.py 和 agent/telemetry.py 为准。

本项目文档不包含实际 DSN。

### 6.2 真实 Sentry 验收目标

启用真实 Sentry 后，需要在 Sentry UI 中确认：

- 存在与一次 Agent 执行对应的根 Trace。
- 模型调用具有可识别的模型 span。
- 工具调用具有可识别的工具 span。
- span 父子关系和执行顺序正确。
- 同一次模型调用没有重复的自动与手动 instrumentation。
- Token 字段在数据源实际提供时可用。
- 遥测数据不包含完整 prompt、response、凭据或原始日志。
- SDK 能在短生命周期演示进程退出前完成必要的数据发送。

详细验收方案见：

    docs/sentry-vertical-slice.md

当前状态：真实 DSN 与 Sentry Trace UI 均待验证。

## 7. 输出与隐私边界

当前已确认的本地演示产物：

    runs/mock_vertical.json

建议对运行产物采用以下约束：

- 默认不提交本地运行目录。
- 不保存认证凭据。
- 不保存真实用户邮箱。
- 不保存服务器 IP。
- 不保存完整 prompt 或模型 response。
- 不保存未经脱敏的事故日志。
- Trace 优先记录枚举状态、调用计数、耗时和非敏感元数据。
- 仅使用实际可获得的 Token 和性能数据。

在公开演示之前，应分别检查终端输出、本地 JSON、Sentry 页面、
截图和视频画面。

## 8. 当前边界

当前能够确认：

- Agent 骨架相关代码已经生成。
- 主 Agent 已实际安装依赖。
- 自动化测试已实际运行，结果为 48 passed, 6 warnings。
- Mock 垂直切片已实际运行成功。
- Mock 运行返回了 local_json 遥测结果。

当前不能确认：

- 真实 Qwen endpoint 已成功接入。
- 真实 Ollama 模型完成了工具调用闭环。
- 真实 Sentry 项目已收到 Trace。
- Sentry UI 中的模型与工具 span 已符合活动要求。
- Token 统计已通过真实模型响应验证。
- 项目已满足全部官方活动要求。
- 项目具备生产级故障诊断能力。
- P0.5 已完全通过。

## 9. 相关文档

- docs/challenge-requirements.md
  官方活动要求核验清单及提交物规划。

- docs/sentry-vertical-slice.md
  Sentry instrumentation 设计、字段约定与真实 DSN 验收清单。

- P0_P05_REPORT.md
  当前阶段实际完成情况、测试结果及待验证事项。

## Runbook mode (real local model)
Default investigation keeps the naive prompt (baseline). To enable the
evidence-driven runbook (diagnosis enum + evidence rule + anti-loop feedback):
AGENT_RUNBOOK=1 .venv/bin/python demo_traced.py
Requires local Ollama reachable at LLM_BASE_URL and MOCK_LLM=0 in .env.
A/B artifacts: experiments/naive_fixed/ (REPORT.md, METRICS.md, raw traces).
