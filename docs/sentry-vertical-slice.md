# Sentry Vertical Slice

## 运行基线

- Python：3.9
- Sentry SDK：2.43.0
- 埋点方式：手工创建 transaction/span

## Span 层级

    root transaction
    ├── model span
    └── tool span

| 层级 | 记录内容 |
|---|---|
| root | Agent 执行、最终结果、调用统计 |
| model | 模型调用、Token 用量 |
| tool | 工具调用、执行结果状态 |

手工埋点使用 `op`、`description` 和 `set_data()` 记录操作类型、描述及业务字段。

Token 字段覆盖输入、输出及总 Token 数；具体字段名以当前实现为准。

## 隐私与降级

- 默认禁用自动集成，避免额外的数据采集。
- 使用 `send_default_pii=False` 禁用默认 PII 采集。
- 使用 `before_send_transaction` 执行上报前隐私过滤。
- Sentry 不可用时降级至本地 JSON，不阻断 Agent 主流程。

## 已验证范围

Mock demo 成功，遥测结果：

- `telemetry=local_json`
- `trace_file=runs/mock_vertical.json`
- `telemetry_error=false`

真实 DSN、真实 Qwen 和 Sentry UI 尚未验证。

## SDK 兼容性

当前实现使用 Sentry SDK 2.43.0。

SDK 3.1.0 因移除 `start_transaction`、`send_default_pii` 和 `before_send_transaction` 导致运行失败。

已回退至 2.43.0 并重新通过测试。当前实现不兼容 SDK 3.x，迁移作为独立后续工作。
