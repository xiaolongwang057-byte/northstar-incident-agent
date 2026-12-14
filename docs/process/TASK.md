# 任务：NorthStar Incident Agent P0 + P0.5 骨架

同意你就改，不同意说明理由。只允许在 `/home/ubuntu/northstar-incident-agent/` 内创建/修改文件；禁止触碰生产文件、服务、crontab，禁止部署。严格按 `/tmp/NorthStar_Incident_Agent_plan.md` v1.2 执行，不扩大范围。

## 本阶段只做
1. 写 `docs/challenge-requirements.md`：官方活动、Required/Bonus、日期、截图/Demo、模型/harness、访问日期；未实际核验项标 UNVERIFIED。
2. 写 `docs/sentry-vertical-slice.md`：依据官方 Python Manual Instrumentation 与 OpenAI 文档，记录访问日期、当前字段、验收清单和待 DSN 验证项。
3. 建 Python 3.11+ 项目骨架：`pyproject.toml` 或 requirements、`.env.example`、`.gitignore`、README、`agent/`、`tests/`、`demo_vertical.py`。
4. 最小链路：Agent Run → 模型调用#1 → 一个确定性只读工具 `inspect_snapshot_health` → 模型调用#2 → 结构化结果。
5. 支持 `MOCK_LLM=1` 无 Key 运行；真实模式用 OpenAI-compatible endpoint，默认 `LLM_BASE_URL=http://localhost:11434/v1`、`LLM_MODEL=qwen3:8b`。
6. 无 DSN 写本地 JSON Trace；有 DSN 用 Sentry Python SDK 发送真实 Trace。手动 span 按官方文档，不凭猜：
   - root：`sentry.op=gen_ai.invoke_agent`，name=`invoke_agent NorthStar Incident Agent`，`gen_ai.operation.name=invoke_agent`。
   - model：`sentry.op=gen_ai.chat`，name=`chat {model}`，设置 provider/request.model；Token 用 `gen_ai.usage.input_tokens/output_tokens/total_tokens`。
   - tool：`sentry.op=gen_ai.execute_tool`，name=`execute_tool inspect_snapshot_health`，设置 tool.name。
   - 复杂值 JSON string；默认不写完整 prompt/response/tool 输出，只写允许字段、Token、延迟、摘要和错误。
7. 自动 OpenAI integration 与手动 model span 不得重复记录：选择一种策略并写清楚、测试。
8. 全局 monotonic deadline，模型/工具使用剩余超时；本地 Mock 测试超时、非法 JSON、Token 来源与无 DSN。
9. 加遥测 canary 测试：正常、工具参数、异常消息和本地事件 payload 不得泄露 `CANARY_SECRET_DO_NOT_SEND`。真实 Sentry payload 验证标为待 DSN，不宣称通过。
10. 运行 pytest 和 Mock demo，保存实际输出到 `runs/mock_vertical.json`；README 写明真实 Qwen/Sentry 尚未验证及所需配置。

## 不做
三个完整 fixture、完整 Agent、naive/fixed、fixed_order、生产 patch/replay、部署、真实 Trace 伪造、未经运行的性能数字。

## 官方文档
- https://docs.sentry.io/platforms/python/agent-tracing/manual-instrumentation/
- https://docs.sentry.io/platforms/python/agent-tracing/openai/
- 活动：https://dev.to/devteam/join-the-sentry-agent-tracing-challenge-3000-in-prizes-across-three-winners-45a4

## 交付
完成后创建 `P0_P05_REPORT.md`，列出文件、实际测试命令与结果、Mock 运行结果、未完成/待 DSN 项。不要声称 P0.5 真实链路已通过；那需要主人提供 DSN 和可用 Qwen endpoint 后验收。
