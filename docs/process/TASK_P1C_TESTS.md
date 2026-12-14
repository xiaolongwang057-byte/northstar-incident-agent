# 仅补 tests/test_traced_investigation.py

基于 /home/ubuntu/northstar-incident-agent 当前实现写一个完整 pytest 文件，不改其他文件，不虚构结果。现有公开接口：
- demo_traced.InvestigationMockModel 可在 real_overlap 上驱动 diagnosed=overlap_collection。
- traced_investigation.run_traced_investigation(model, fixture_dir, *, settings, sentry_enabled=False) 返回 (result, trace_dict)。
- run_traced_fixed_order(fixture_dir, *, settings, sentry_enabled=False) 返回 (result, trace_dict)。
- Settings.from_env 或 Settings(mock_llm=True, model='qwen3:8b')。
- fixture 根目录为 Path(__file__).resolve().parents[1]/fixtures。
- trace_dict 结构 format/trace_id/root/spans/telemetry_error，spans 每项 op/name/data/parent_span_id 等。

至少测试：
1. real_overlap 动态调查 diagnosed=overlap_collection，模型 span 与4个工具 span 均存在，模型 span 有 Token 字段且父子关系正确。
2. fixed_order 无模型 span，只有工具 span。
3. missing_manifest 返回 insufficient_evidence，不给 diagnosis。
4. 自定义失败 Model 时返回 model_failed，trace 有错误码但不泄露异常文本。
5. 工具失败时 tool_failed，路径/canary/原始输出不出现在 trace JSON。
6. ContextVar 在运行后复位，无 Trace 时 incident_tools 保持透明。
7. 模型 Token 不重复计数，call_index 连续。
8. 本地 trace 可 JSON 序列化且不包含 .env、DSN、API key、sealed 内容。

使用 asyncio.run 或 pytest 现有风格，不依赖网络、真实DSN、真实模型。输出格式：
### FILE: tests/test_traced_investigation.py
```python
完整代码
```
