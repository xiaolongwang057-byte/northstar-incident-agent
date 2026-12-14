# NorthStar Incident Agent — P0 / P0.5 验收报告

## 1. 完成文件

- `fixtures/vertical_health.json`：垂直链路合成输入，含不进入遥测的 canary。
- `docs/sentry-vertical-slice.md`：Sentry 埋点、隐私过滤、降级及兼容性说明。
- `P0_P05_REPORT.md`：阶段验收报告。

## 2. 测试验证

| 项目 | 结果 |
|---|---|
| Python | 3.9 |
| Sentry SDK | 2.43.0 |
| 测试命令 | `.venv/bin/python -m pytest -q` |
| 测试结果 | 48 passed, 6 warnings |

## 3. Mock Demo

执行命令：`MOCK_LLM=1 .venv/bin/python demo_vertical.py`。

执行结果：成功。

    result=insufficient_evidence
    evidence_ids=[snapshot_health]
    model_calls=2
    tool_calls=1
    telemetry=local_json
    trace_file=runs/mock_vertical.json
    telemetry_error=false

## 4. 验收状态

| 阶段 | 状态 | 验收范围 |
|---|---|---|
| P0 | 通过（本地） | 自动化测试及 Mock Agent 主流程 |
| P0.5 | 通过 | Mock、本地JSON、真实Sentry与Qwen3-14B垂直链路均验证 |
| 真实端到端验证 | 通过（Qwen3-14B替代验证） | Sentry UI 已确认 Agent、2次模型、1次工具、Token与延迟；8B本地复现待后续 |

## 5. SDK 3.x 尝试

曾尝试 Sentry SDK 3.1.0，因以下 API 或配置项被移除而失败：

- `start_transaction`
- `send_default_pii`
- `before_send_transaction`

已回退至 2.43.0，重新验证结果为 48 passed, 6 warnings。

当前不兼容 SDK 3.x，迁移为独立后续工作。

## 5.1 真实 Sentry / Qwen 验收

- Trace ID：`ae25d034414c40f0be5bc4d0f15c819f`。
- Sentry UI 已显示 `invoke_agent NorthStar Incident Agent`，根耗时 3.03s。
- 子节点：2 次 `gen_ai.chat`，1 次 `gen_ai.execute_tool`。
- 选中模型 span：输入 201、输出 26、总 Token 227；Issues=0。
- 真实模型为 OpenRouter 的开源权重 Qwen3-14B；不是 Qwen3-8B，8B/Ollama 复现仍未执行。
- P0.5 垂直链路通过；模型尺寸替代已明确记录。

## 6. 剩余阻塞

- Qwen3-8B/Ollama 的精确模型尺寸复现。
- 后续 P1 fixture、动态 Agent、naive/fixed 对照实验尚未实施。

## 7. 生产声明

本阶段仅完成本地测试与 Mock 验证，未触碰生产环境，未执行部署。
