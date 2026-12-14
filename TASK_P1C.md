# P1C：动态调查与 fixed_order 的遥测接入

在 /home/ubuntu/northstar-incident-agent 内实现。保留现有 178 项测试与 demo_vertical.py。由 GPT6.3 Astra 生成代码。不要生产操作、不要部署、不做 naive/fixed 实验（下一阶段）。

## 已知接口
- investigation.investigate(model, fixture_dir, *, settings=None, deadline=None) 返回 InvestigationResult，字段 status/diagnosis/evidence/action_log/turns/tool_calls。
- investigation.fixed_order(fixture_dir, *, settings=None, deadline=None) 返回 FixedOrderResult。
- Model 协议：async complete(messages, *, timeout)->Completion；Completion.content/usage，Usage 可传给 SpanRecord.usage。
- telemetry.Trace(model, mock=..., sentry_enabled=...) 有 model_span(call_index)、tool_span()、finish(result)、to_dict()。当前 tool_span 固定 vertical 工具名，需要兼容扩展但默认不变。
- incident_tools 的公开同步函数为 inspect_snapshot_health、compare_manifests、inspect_skip_reasons、compare_symbol_sets、verify_recovery。

## 架构
新增 agent/tool_telemetry.py：用 ContextVar 保存当前 Trace，提供 @trace_tool 装饰器。无当前Trace时完全透明；有Trace时用 trace.tool_span(tool_name) 包裹工具，异常只记错误类型，不记录参数、路径、原始输出。incident_tools 公开函数加装饰器，函数签名与返回不变。

新增 agent/traced_investigation.py：
- TracedModel 包装现有 Model，每次 complete 用 trace.model_span(call_index) 记录 usage，模型错误只记类型。
- run_traced_investigation(model, fixture_dir, *, settings, sentry_enabled=False) 创建 Trace、设置ContextVar、调用 investigation.investigate、按结果 finish，并返回 result 与本地 trace dict。
- run_traced_fixed_order 同理，但无模型 span。
- 本地 trace 始终可序列化；Sentry 是否启用由显式参数控制，不自动init DSN。
- 工具名必须在允许列表，模型调用序号支持1–8；根终态允许 diagnosed 以及现有失败状态。

## 小补丁
可以提供 p1c_telemetry_patch.py 和 p1c_incident_tools_patch.py，用精确字符串替换完成小改动，主Agent审查后执行；不要重写大文件。要求默认 vertical 行为不变。

## 演示与测试
新增 demo_traced.py：默认 MOCK_LLM=1，对 real_overlap 运行动态调查并输出 result、trace_id、trace JSON路径；有 SENTRY_DSN 时显式启用真实Sentry，否则本地JSON。不要自己硬编码诊断结论，使用现有调查器和适当Mock模型。

新增 tests/test_traced_investigation.py，覆盖：真实公开工具调用被记录、模型usage、工具名、diagnosed/insufficient Evidence、模型/工具失败、无Trace透明、canary/path/raw output不泄露、fixed_order只有工具span、vertical旧测试不受影响。运行完整测试集。

## 文件格式
### FILE: relative/path
```python
内容
```
