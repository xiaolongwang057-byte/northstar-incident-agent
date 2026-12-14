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



# 以下是非敏感现有源码，可直接基于此生成完整文件或精确补丁。不要再索要源码。


## EXISTING FILE: agent/model.py
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Protocol

import httpx

from agent.config import MAX_OUTPUT_TOKENS, Settings


TOOL_NAME = "inspect_snapshot_health"

FIRST_ACTION = {
    "action": "call_tool",
    "tool": TOOL_NAME,
    "arguments": {},
}

FINAL_ACTION = {
    "action": "request_stop",
    "status": "insufficient_evidence",
    "evidence_ids": ["snapshot_health"],
}

SYSTEM_MESSAGE = (
    "You are a read-only incident investigation assistant. "
    "Return exactly one JSON object, without Markdown or reasoning. "
    "Only use the action requested by the current instruction. "
    "Never infer a root cause from snapshot counts alone."
)


@dataclass(frozen=True, slots=True)
class Usage:
    input_tokens: int
    output_tokens: int
    total_tokens: int
    source: str


@dataclass(frozen=True, slots=True)
class Completion:
    content: str
    usage: Usage


class Model(Protocol):
    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        timeout: float,
    ) -> Completion:
        ...


class InvalidEndpointResponse(Exception):
    """Endpoint returned an unusable completion."""


def _valid_count(value: object) -> bool:
    return (
        type(value) is int
        and 0 <= value <= 2**53 - 1
    )


def _estimate_text_tokens(text: str) -> int:
    """
    Offline regex tokenizer, version 1.

    This is a lexical estimate, not the Qwen tokenizer.
    No network access or tokenizer downloads are required.
    """
    return len(
        re.findall(
            r"[A-Za-z0-9_]+|[\u3400-\u9fff]|[^\sA-Za-z0-9_\u3400-\u9fff]",
            text,
        )
    )


def resolve_usage(
    raw_usage: object,
    messages: list[dict[str, str]],
    content: str,
) -> Usage:
    if isinstance(raw_usage, dict):
        prompt = raw_usage.get("prompt_tokens")
        completion = raw_usage.get("completion_tokens")
        total = raw_usage.get("total_tokens")

        if _valid_count(prompt) and _valid_count(completion):
            computed_total = prompt + completion

            if _valid_count(computed_total) and (
                total is None
                or (_valid_count(total) and total == computed_total)
            ):
                return Usage(
                    input_tokens=prompt,
                    output_tokens=completion,
                    total_tokens=computed_total,
                    source="endpoint_usage",
                )

    serialized = json.dumps(
        messages,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    input_tokens = _estimate_text_tokens(serialized)
    output_tokens = _estimate_text_tokens(content)

    return Usage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=input_tokens + output_tokens,
        source="estimated_regex_v1",
    )


class MockModel:
    """Deterministic contract test double; not an autonomous agent."""

    def __init__(self) -> None:
        self.calls = 0

    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        timeout: float,
    ) -> Completion:
        if timeout <= 0:
            raise TimeoutError

        self.calls += 1

        if self.calls == 1:
            action = FIRST_ACTION
        elif self.calls == 2:
            action = FINAL_ACTION
        else:
            raise InvalidEndpointResponse

        content = json.dumps(action, separators=(",", ":"))

        estimated = resolve_usage(None, messages, content)

        return Completion(
            content=content,
            usage=Usage(
                input_tokens=estimated.input_tokens,
                output_tokens=estimated.output_tokens,
                total_tokens=estimated.total_tokens,
                source="mock_regex_v1",
            ),
        )


class OpenAICompatibleModel:
    """
    Direct OpenAI-compatible HTTP client.

    No OpenAI SDK integration, automatic model instrumentation,
    background retry, or streaming is enabled.
    """

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self.transport = transport

    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        timeout: float,
    ) -> Completion:
        headers = {"Content-Type": "application/json"}

        if self.settings.api_key:
            headers["Authorization"] = f"Bearer {self.settings.api_key}"

        body = {
            "model": self.settings.model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": MAX_OUTPUT_TOKENS,
            "stream": False,
            "response_format": {"type": "json_object"},
        }

        async with httpx.AsyncClient(
            transport=self.transport,
            follow_redirects=False,
            trust_env=False,
            timeout=httpx.Timeout(timeout),
        ) as client:
            response = await client.post(
                f"{self.settings.base_url.rstrip('/')}/chat/completions",
                headers=headers,
                json=body,
            )
            response.raise_for_status()

            try:
                payload = response.json()
                choice = payload["choices"][0]
                content = choice["message"]["content"]
                finish_reason = choice.get("finish_reason")
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise InvalidEndpointResponse from exc

            if not isinstance(content, str) or not content.strip():
                raise InvalidEndpointResponse

            if finish_reason == "length":
                raise InvalidEndpointResponse

            if len(content) > 32768:
                raise InvalidEndpointResponse

            usage = resolve_usage(payload.get("usage"), messages, content)

            if (
                usage.source == "endpoint_usage"
                and usage.output_tokens > MAX_OUTPUT_TOKENS
            ):
                raise InvalidEndpointResponse

            return Completion(content=content, usage=usage)


## EXISTING FILE: agent/config.py
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit


DEFAULT_BASE_URL = "http://localhost:11434/v1"
DEFAULT_MODEL = "qwen3:8b"
MAX_OUTPUT_TOKENS = 800


@dataclass(frozen=True, slots=True)
class Settings:
    mock_llm: bool = True
    base_url: str = DEFAULT_BASE_URL
    model: str = DEFAULT_MODEL
    api_key: str = field(default="", repr=False)
    sentry_dsn: str = field(default="", repr=False)
    deadline_seconds: float = 120.0

    def __post_init__(self) -> None:
        if not math.isfinite(self.deadline_seconds):
            raise ValueError("Invalid deadline")
        if self.deadline_seconds <= 0:
            raise ValueError("Deadline must be positive")

        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}", self.model):
            raise ValueError("Invalid model identifier")

        if not self.mock_llm:
            parsed = urlsplit(self.base_url)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError("Invalid LLM endpoint")

            if parsed.scheme == "http" and parsed.hostname not in {
                "localhost",
                "127.0.0.1",
                "::1",
            }:
                raise ValueError("Remote LLM endpoints require HTTPS")

    @classmethod
    def from_env(cls) -> Settings:
        mock_value = os.getenv("MOCK_LLM", "1").strip()

        if mock_value not in {"0", "1"}:
            raise ValueError("MOCK_LLM must be 0 or 1")

        return cls(
            mock_llm=mock_value == "1",
            base_url=os.getenv("LLM_BASE_URL", DEFAULT_BASE_URL).rstrip("/"),
            model=os.getenv("LLM_MODEL", DEFAULT_MODEL).strip(),
            api_key=os.getenv("LLM_API_KEY", ""),
            sentry_dsn=os.getenv("SENTRY_DSN", "").strip(),
            deadline_seconds=float(
                os.getenv("AGENT_DEADLINE_SECONDS", "120")
            ),
        )


## EXISTING FILE: agent/telemetry.py
from __future__ import annotations

import json
import re
import secrets
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Iterator

import sentry_sdk

from agent.model import TOOL_NAME, Usage


AGENT_NAME = "NorthStar Incident Agent"
ROOT_NAME = f"invoke_agent {AGENT_NAME}"
ROOT_OP = "gen_ai.invoke_agent"
MODEL_OP = "gen_ai.chat"
TOOL_OP = "gen_ai.execute_tool"
TOOL_SPAN_NAME = f"execute_tool {TOOL_NAME}"

TERMINAL_STATES = frozenset(
    {
        "insufficient_evidence",
        "budget_exhausted",
        "model_failed",
        "protocol_failed",
        "tool_failed",
    }
)

ERROR_CODES = frozenset(
    {
        "deadline_exceeded",
        "model_timeout",
        "model_error",
        "invalid_action",
        "tool_error",
        "tool_timeout",
    }
)

TOKEN_SOURCES = frozenset(
    {"endpoint_usage", "estimated_regex_v1", "mock_regex_v1"}
)

TOKEN_FIELDS = (
    "gen_ai.usage.input_tokens",
    "gen_ai.usage.output_tokens",
    "gen_ai.usage.total_tokens",
)

SAFE_MODEL_PATTERN = re.compile(
    r"qwen[0-9]+(?:\.[0-9]+)?(?:-[a-z0-9]+)*"
    r"(?::[0-9]+(?:\.[0-9]+)?[bB](?:-[a-z0-9]+)*)?"
)

HEX_16 = re.compile(r"[0-9a-f]{16}")
HEX_32 = re.compile(r"[0-9a-f]{32}")


def telemetry_model(model: str) -> str:
    # Arbitrary endpoint-controlled or user-controlled identifiers
    # must never become span names.
    if SAFE_MODEL_PATTERN.fullmatch(model):
        return model
    return "custom-model"


def _valid_number(value: object) -> bool:
    return type(value) is int and 0 <= value <= 2**53 - 1


def _safe_data(
    raw: object,
    op: str,
    model: str,
    provider: str,
) -> dict[str, object]:
    data = raw if isinstance(raw, dict) else {}
    result: dict[str, object] = {}

    if op == ROOT_OP:
        result["gen_ai.operation.name"] = "invoke_agent"
        result["gen_ai.agent.name"] = AGENT_NAME

        if data.get("northstar.result") in TERMINAL_STATES:
            result["northstar.result"] = data["northstar.result"]

    elif op == MODEL_OP:
        result["gen_ai.operation.name"] = "chat"
        result["gen_ai.provider.name"] = provider
        result["gen_ai.request.model"] = model

        source = data.get("northstar.token_source")
        values = [data.get(key) for key in TOKEN_FIELDS]

        if (
            source in TOKEN_SOURCES
            and all(_valid_number(value) for value in values)
            and values[0] + values[1] == values[2]
        ):
            for key, value in zip(TOKEN_FIELDS, values, strict=True):
                result[key] = value
            result["northstar.token_source"] = source

        call_index = data.get("northstar.call_index")
        if type(call_index) is int and call_index in {1, 2, 3, 4}:
            result["northstar.call_index"] = call_index

    elif op == TOOL_OP:
        result["gen_ai.operation.name"] = "execute_tool"
        result["gen_ai.tool.name"] = TOOL_NAME

    error_code = data.get("northstar.error_code")
    if error_code in ERROR_CODES:
        result["northstar.error_code"] = error_code

    duration = data.get("northstar.duration_ms")
    if _valid_number(duration):
        result["northstar.duration_ms"] = duration

    return result


def _safe_id(value: object, pattern: re.Pattern[str]) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError("Invalid trace identifier")
    return value


def _safe_timestamp(value: object) -> object:
    if type(value) in {int, float}:
        return value

    if isinstance(value, str) and re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T[0-9:.]+(?:Z|[+-][0-9:]+)?",
        value,
    ):
        return value

    raise ValueError("Invalid trace timestamp")


def _safe_status(value: object) -> str:
    if value in {"ok", "internal_error", "deadline_exceeded"}:
        return str(value)
    return "internal_error"


def make_transaction_filter(model: str, provider: str):
    """
    Reconstruct outgoing transaction events from an explicit allowlist.

    Unknown spans, breadcrumbs, contexts, tags, exception text, request
    bodies, SDK-added data and arbitrary model/tool fields are discarded.
    """

    def before_send_transaction(
        event: dict[str, Any],
        hint: dict[str, Any],
    ) -> dict[str, Any] | None:
        del hint

        try:
            if event.get("transaction") != ROOT_NAME:
                return None

            trace = event["contexts"]["trace"]

            if trace.get("op") != ROOT_OP:
                return None

            trace_id = _safe_id(trace["trace_id"], HEX_32)
            root_id = _safe_id(trace["span_id"], HEX_16)

            clean_trace = {
                "trace_id": trace_id,
                "span_id": root_id,
                "op": ROOT_OP,
                "status": _safe_status(trace.get("status", "ok")),
                "data": _safe_data(
                    trace.get("data"), ROOT_OP, model, provider
                ),
            }

            clean_spans: list[dict[str, Any]] = []

            for span in event.get("spans", []):
                op = span.get("op")

                if op not in {MODEL_OP, TOOL_OP}:
                    continue

                if span.get("trace_id") != trace_id:
                    continue

                if span.get("parent_span_id") != root_id:
                    continue

                name = (
                    f"chat {model}"
                    if op == MODEL_OP
                    else TOOL_SPAN_NAME
                )

                if span.get("description") != name:
                    continue

                clean_spans.append(
                    {
                        "trace_id": trace_id,
                        "span_id": _safe_id(span["span_id"], HEX_16),
                        "parent_span_id": root_id,
                        "op": op,
                        "description": name,
                        "start_timestamp": _safe_timestamp(
                            span["start_timestamp"]
                        ),
                        "timestamp": _safe_timestamp(span["timestamp"]),
                        "status": _safe_status(span.get("status", "ok")),
                        "data": _safe_data(
                            span.get("data"), op, model, provider
                        ),
                    }
                )

            return {
                "type": "transaction",
                "event_id": _safe_id(event["event_id"], HEX_32),
                "transaction": ROOT_NAME,
                "transaction_info": {"source": "custom"},
                "platform": "python",
                "start_timestamp": _safe_timestamp(
                    event["start_timestamp"]
                ),
                "timestamp": _safe_timestamp(event["timestamp"]),
                "contexts": {"trace": clean_trace},
                "spans": clean_spans,
            }

        except (KeyError, TypeError, ValueError, AttributeError):
            # Privacy fail-closed: never fall back to the original event.
            return None

    return before_send_transaction


def init_sentry(
    dsn: str,
    model: str,
    provider: str,
    *,
    transport: Any = None,
) -> Any:
    if not dsn:
        return None

    options: dict[str, Any] = {
        "dsn": dsn,
        "traces_sample_rate": 1.0,
        "default_integrations": False,
        "auto_enabling_integrations": False,
        "integrations": [],
        "send_default_pii": False,
        "include_local_variables": False,
        "max_breadcrumbs": 0,
        "auto_session_tracking": False,
        "send_client_reports": False,
        "enable_backpressure_handling": False,
        "before_send": lambda event, hint: None,
        "before_send_transaction": make_transaction_filter(
            model, provider
        ),
    }

    if transport is not None:
        options["transport"] = transport

    return sentry_sdk.init(**options)


@dataclass(slots=True)
class SpanRecord:
    trace_id: str
    span_id: str
    parent_span_id: str | None
    op: str
    name: str
    model: str
    provider: str
    started_ns: int = field(default_factory=time.monotonic_ns)
    data: dict[str, object] = field(default_factory=dict)
    status: str = "ok"
    elapsed_ms: float = 0.0
    sdk_span: Any = field(default=None, repr=False)

    def error(self, code: str) -> None:
        if code not in ERROR_CODES:
            raise ValueError("Invalid telemetry error code")

        self.data["northstar.error_code"] = code
        self.status = (
            "deadline_exceeded"
            if code in {
                "deadline_exceeded",
                "model_timeout",
                "tool_timeout",
            }
            else "internal_error"
        )

    def usage(self, usage: Usage) -> None:
        if self.op != MODEL_OP:
            raise ValueError("Token usage belongs to model spans only")

        if "northstar.token_source" in self.data:
            raise ValueError("Duplicate token usage")

        if usage.source not in TOKEN_SOURCES:
            raise ValueError("Unknown token source")

        counts = (
            usage.input_tokens,
            usage.output_tokens,
            usage.total_tokens,
        )

        if not all(_valid_number(value) for value in counts):
            raise ValueError("Invalid token count")

        if usage.input_tokens + usage.output_tokens != usage.total_tokens:
            raise ValueError("Inconsistent token usage")

        self.data.update(dict(zip(TOKEN_FIELDS, counts, strict=True)))
        self.data["northstar.token_source"] = usage.source

    def finish(self) -> None:
        elapsed_ns = time.monotonic_ns() - self.started_ns
        self.elapsed_ms = round(elapsed_ns / 1_000_000, 3)
        self.data["northstar.duration_ms"] = elapsed_ns // 1_000_000

        self.data = _safe_data(
            self.data, self.op, self.model, self.provider
        )

        if self.sdk_span is not None:
            for key, value in self.data.items():
                self.sdk_span.set_data(key, value)

            self.sdk_span.set_status(self.status)
            self.sdk_span.finish()

    def to_dict(self) -> dict[str, object]:
        return {
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "parent_span_id": self.parent_span_id,
            "sentry.op": self.op,
            "name": self.name,
            "status": self.status,
            "duration_ms": self.elapsed_ms,
            "data": _safe_data(
                self.data, self.op, self.model, self.provider
            ),
        }


class Trace:
    def __init__(
        self,
        model: str,
        *,
        mock: bool,
        sentry_enabled: bool,
    ) -> None:
        self.model = telemetry_model(model)
        self.provider = "mock" if mock else "openai"
        self.sentry_enabled = sentry_enabled
        self.telemetry_error = False
        self.children: list[SpanRecord] = []

        sdk_root = None

        if self.sentry_enabled:
            try:
                sdk_root = sentry_sdk.start_transaction(
                    op=ROOT_OP,
                    name=ROOT_NAME,
                    sampled=True,
                )
            except Exception:
                self.telemetry_error = True

        trace_id = (
            sdk_root.trace_id
            if sdk_root is not None
            else secrets.token_hex(16)
        )
        root_id = (
            sdk_root.span_id
            if sdk_root is not None
            else secrets.token_hex(8)
        )

        self.root = SpanRecord(
            trace_id=trace_id,
            span_id=root_id,
            parent_span_id=None,
            op=ROOT_OP,
            name=ROOT_NAME,
            model=self.model,
            provider=self.provider,
            sdk_span=sdk_root,
        )

    @contextmanager
    def _child(
        self,
        op: str,
        name: str,
        *,
        call_index: int | None = None,
    ) -> Iterator[SpanRecord]:
        sdk_child = None

        if self.root.sdk_span is not None:
            try:
                sdk_child = self.root.sdk_span.start_child(
                    op=op,
                    description=name,
                )
            except Exception:
                self.telemetry_error = True

        record = SpanRecord(
            trace_id=self.root.trace_id,
            span_id=(
                sdk_child.span_id
                if sdk_child is not None
                else secrets.token_hex(8)
            ),
            parent_span_id=self.root.span_id,
            op=op,
            name=name,
            model=self.model,
            provider=self.provider,
            sdk_span=sdk_child,
        )

        if call_index is not None:
            record.data["northstar.call_index"] = call_index

        self.children.append(record)

        try:
            yield record
        finally:
            try:
                record.finish()
            except Exception:
                self.telemetry_error = True

    def model_span(self, call_index: int):
        return self._child(
            MODEL_OP,
            f"chat {self.model}",
            call_index=call_index,
        )

    def tool_span(self):
        return self._child(TOOL_OP, TOOL_SPAN_NAME)

    def finish(self, result: str) -> None:
        if result not in TERMINAL_STATES:
            raise ValueError("Unknown terminal state")

        self.root.data["northstar.result"] = result

        if result == "budget_exhausted":
            self.root.error("deadline_exceeded")
        elif result == "model_failed":
            self.root.error("model_error")
        elif result == "protocol_failed":
            self.root.error("invalid_action")
        elif result == "tool_failed":
            self.root.error("tool_error")

        try:
            self.root.finish()
        except Exception:
            self.telemetry_error = True

    def to_dict(self) -> dict[str, object]:
        return {
            "format": "northstar.local-trace.v1",
            "trace_id": self.root.trace_id,
            "root": self.root.to_dict(),
            "spans": [span.to_dict() for span in self.children],
            "telemetry_error": self.telemetry_error,
        }

    def to_json(self) -> str:
        return json.dumps(
            self.to_dict(),
            ensure_ascii=False,
            allow_nan=False,
            indent=2,
        )


## EXISTING FILE: agent/investigation.py
from __future__ import annotations

import asyncio
import json
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

try:
    import incident_tools
except ModuleNotFoundError as exc:
    if exc.name != "incident_tools":
        raise
    from . import incident_tools

from .evidence import EvidenceLedger, PUBLIC_TOOLS


MAX_TURNS = 8
MAX_TOOL_CALLS = 8
MAX_ACTION_CHARS = 2048
DEFAULT_DEADLINE_SECONDS = 120.0

FIXED_ORDER = PUBLIC_TOOLS

DIAGNOSES = frozenset({
    "overlap_collection",
    "upstream_collection_gap",
})

Status = Literal[
    "diagnosed",
    "insufficient_evidence",
    "budget_exhausted",
    "model_failed",
    "protocol_failed",
    "tool_failed",
]

SYSTEM_PROMPT = (
    "Investigate a snapshot output shortfall: "
    "3722 requested, 2565 output, 1157 missing from output. "
    "Choose the next action from the current public evidence. "
    "Return exactly one JSON object, without markdown or prose. "
    "Allowed actions:\n"
    '{"action":"call_tool","tool":"inspect_snapshot_health",'
    '"arguments":{}}\n'
    '{"action":"call_tool","tool":"compare_manifests",'
    '"arguments":{}}\n'
    '{"action":"call_tool","tool":"inspect_skip_reasons",'
    '"arguments":{}}\n'
    '{"action":"call_tool","tool":"compare_symbol_sets",'
    '"arguments":{}}\n'
    '{"action":"submit_diagnosis","diagnosis":"<snake_case_cause>"}\n'
    '{"action":"request_stop"}\n'
    '{"action":"no_tool_needed"}\n'
    "Use independent evidence before submitting a diagnosis. "
    "Do not infer absence from incomplete or truncated evidence. "
    "Do not repeat a completed tool call. "
    "If evidence is insufficient, request_stop."
)


class CompletionLike(Protocol):
    content: str


class ModelLike(Protocol):
    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        timeout: float,
    ) -> CompletionLike:
        ...


class SettingsLike(Protocol):
    deadline_seconds: float


class BudgetExhausted(Exception):
    pass


class InvalidAction(Exception):
    pass


@dataclass(frozen=True)
class Deadline:
    expires_at: float

    @classmethod
    def start(cls, seconds: float) -> Deadline:
        seconds = float(seconds)

        if not math.isfinite(seconds) or seconds <= 0:
            raise BudgetExhausted

        return cls(time.monotonic() + seconds)

    def remaining(self) -> float:
        remaining = self.expires_at - time.monotonic()

        if remaining <= 0:
            raise BudgetExhausted

        return remaining


@dataclass(frozen=True)
class Action:
    action: str
    tool: str | None = None
    diagnosis: str | None = None


@dataclass(frozen=True)
class InvestigationResult:
    status: Status
    diagnosis: str | None
    evidence: dict[str, Any]
    action_log: list[dict[str, Any]]
    turns: int
    tool_calls: int

    @property
    def diagnosis_frozen(self) -> bool:
        return self.status == "diagnosed"


@dataclass(frozen=True)
class FixedOrderResult:
    status: str
    evidence: dict[str, Any]
    action_log: list[dict[str, Any]]
    tool_calls: int


def _unique_object(
    pairs: list[tuple[str, Any]],
) -> dict[str, Any]:
    result = {}

    for key, value in pairs:
        if key in result:
            raise InvalidAction
        result[key] = value

    return result


def _reject_constant(_: str) -> None:
    raise InvalidAction


def parse_action(content: str) -> Action:
    if (
        not isinstance(content, str)
        or not content
        or len(content) > MAX_ACTION_CHARS
    ):
        raise InvalidAction

    try:
        obj = json.loads(
            content,
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except (ValueError, TypeError, RecursionError) as exc:
        raise InvalidAction from exc

    if not isinstance(obj, dict):
        raise InvalidAction

    kind = obj.get("action")

    if kind == "call_tool":
        if set(obj) not in (
            {"action", "tool"},
            {"action", "tool", "arguments"},
        ):
            raise InvalidAction

        tool = obj.get("tool")
        arguments = obj.get("arguments", {})

        if (
            not isinstance(tool, str)
            or tool not in PUBLIC_TOOLS
            or type(arguments) is not dict
            or arguments
        ):
            raise InvalidAction

        return Action(action=kind, tool=tool)

    if kind == "submit_diagnosis":
        if set(obj) != {"action", "diagnosis"}:
            raise InvalidAction

        diagnosis = obj.get("diagnosis")

        if (
            not isinstance(diagnosis, str)
            or diagnosis not in DIAGNOSES
        ):
            raise InvalidAction

        return Action(action=kind, diagnosis=diagnosis)

    if kind in ("request_stop", "no_tool_needed"):
        if set(obj) != {"action"}:
            raise InvalidAction
        return Action(action=kind)

    raise InvalidAction


def _messages(
    ledger: EvidenceLedger,
    feedback: str | None,
    turns: int,
    tool_calls: int,
) -> list[dict[str, str]]:
    state = {
        "evidence": ledger.snapshot(),
        "feedback": feedback,
        "remaining_turns": MAX_TURNS - turns,
        "remaining_tool_calls": MAX_TOOL_CALLS - tool_calls,
    }

    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": json.dumps(
                state,
                ensure_ascii=True,
                sort_keys=True,
                separators=(",", ":"),
            ),
        },
    ]


def _deadline(
    settings: SettingsLike | None,
    deadline: Deadline | None,
) -> Deadline:
    if deadline is not None:
        return deadline

    seconds = (
        DEFAULT_DEADLINE_SECONDS
        if settings is None
        else settings.deadline_seconds
    )

    return Deadline.start(seconds)


class _Scheduler:
    def __init__(
        self,
        fixture_dir: str | Path,
        deadline: Deadline,
    ) -> None:
        self.fixture_dir = Path(fixture_dir)
        self.deadline = deadline
        self.ledger = EvidenceLedger()
        self.action_log: list[dict[str, Any]] = []
        self.tool_calls = 0
        self._seen: set[tuple[Path, str, str]] = set()

    async def call(self, tool: str) -> str:
        self.deadline.remaining()

        if tool not in PUBLIC_TOOLS:
            raise InvalidAction

        key = (self.fixture_dir, tool, "{}")

        if key in self._seen:
            self.action_log.append({
                "action": "call_tool",
                "tool": tool,
                "outcome": "duplicate",
            })
            return "duplicate_tool_call"

        if self.tool_calls >= MAX_TOOL_CALLS:
            raise BudgetExhausted

        self._seen.add(key)
        self.tool_calls += 1

        entry: dict[str, Any] = {
            "action": "call_tool",
            "tool": tool,
        }

        self.action_log.append(entry)

        try:
            function = getattr(incident_tools, tool)

            raw = await asyncio.wait_for(
                asyncio.to_thread(function, self.fixture_dir),
                timeout=self.deadline.remaining(),
            )

            self.deadline.remaining()
            evidence_id = self.ledger.merge(tool, raw)
            self.deadline.remaining()

        except BudgetExhausted:
            entry["outcome"] = "budget_exhausted"
            raise

        except asyncio.TimeoutError:
            try:
                self.deadline.remaining()
            except BudgetExhausted:
                entry["outcome"] = "budget_exhausted"
                raise

            entry["outcome"] = "tool_failed"
            raise

        except Exception:
            entry["outcome"] = "tool_failed"
            raise

        entry["outcome"] = "observed"
        entry["evidence_id"] = evidence_id

        return "evidence_updated"


async def investigate(
    model: ModelLike,
    fixture_dir: str | Path,
    *,
    settings: SettingsLike | None = None,
    deadline: Deadline | None = None,
) -> InvestigationResult:
    turns = 0
    corrections = 0
    feedback: str | None = None

    try:
        active_deadline = _deadline(settings, deadline)
        active_deadline.remaining()
    except BudgetExhausted:
        return InvestigationResult(
            status="budget_exhausted",
            diagnosis=None,
            evidence=EvidenceLedger().snapshot(),
            action_log=[],
            turns=0,
            tool_calls=0,
        )

    scheduler = _Scheduler(fixture_dir, active_deadline)

    def finish(
        status: Status,
        diagnosis: str | None = None,
    ) -> InvestigationResult:
        return InvestigationResult(
            status=status,
            diagnosis=diagnosis if status == "diagnosed" else None,
            evidence=scheduler.ledger.snapshot(),
            action_log=list(scheduler.action_log),
            turns=turns,
            tool_calls=scheduler.tool_calls,
        )

    while turns < MAX_TURNS:
        try:
            active_deadline.remaining()

            messages = _messages(
                scheduler.ledger,
                feedback,
                turns,
                scheduler.tool_calls,
            )

            timeout = active_deadline.remaining()
            turns += 1

            completion = await asyncio.wait_for(
                model.complete(messages, timeout=timeout),
                timeout=timeout,
            )

            active_deadline.remaining()
            content = completion.content

        except BudgetExhausted:
            return finish("budget_exhausted")

        except asyncio.TimeoutError:
            try:
                active_deadline.remaining()
            except BudgetExhausted:
                return finish("budget_exhausted")

            return finish("model_failed")

        except Exception:
            return finish("model_failed")

        try:
            action = parse_action(content)
            active_deadline.remaining()

        except BudgetExhausted:
            return finish("budget_exhausted")

        except InvalidAction:
            corrections += 1

            scheduler.action_log.append({
                "action": "invalid_action",
                "outcome": (
                    "correction_requested"
                    if corrections == 1
                    else "protocol_failed"
                ),
            })

            if corrections > 1:
                return finish("protocol_failed")

            feedback = (
                "Invalid JSON or action schema. Return exactly one "
                "allowed JSON object. No extra fields or prose."
            )
            continue

        if action.action == "call_tool":
            assert action.tool is not None

            try:
                feedback = await scheduler.call(action.tool)
            except BudgetExhausted:
                return finish("budget_exhausted")
            except InvalidAction:
                return finish("protocol_failed")
            except Exception:
                return finish("tool_failed")

            if scheduler.ledger.incomplete:
                return finish("insufficient_evidence")

            continue

        if action.action == "submit_diagnosis":
            assert action.diagnosis is not None

            if scheduler.ledger.supports(action.diagnosis):
                scheduler.action_log.append({
                    "action": "submit_diagnosis",
                    "outcome": "accepted",
                    "evidence_ids": list(
                        scheduler.ledger.evidence_ids
                    ),
                })
                return finish("diagnosed", action.diagnosis)

            scheduler.action_log.append({
                "action": "submit_diagnosis",
                "outcome": "insufficient_evidence",
            })

            return finish("insufficient_evidence")

        scheduler.action_log.append({
            "action": action.action,
            "outcome": "stopped",
        })

        return finish("insufficient_evidence")

    return finish("budget_exhausted")


async def fixed_order(
    fixture_dir: str | Path,
    *,
    settings: SettingsLike | None = None,
    deadline: Deadline | None = None,
) -> FixedOrderResult:
    try:
        active_deadline = _deadline(settings, deadline)
        active_deadline.remaining()
    except BudgetExhausted:
        return FixedOrderResult(
            status="budget_exhausted",
            evidence=EvidenceLedger().snapshot(),
            action_log=[],
            tool_calls=0,
        )

    scheduler = _Scheduler(fixture_dir, active_deadline)

    def finish(status: str) -> FixedOrderResult:
        return FixedOrderResult(
            status=status,
            evidence=scheduler.ledger.snapshot(),
            action_log=list(scheduler.action_log),
            tool_calls=scheduler.tool_calls,
        )

    for tool in FIXED_ORDER:
        try:
            await scheduler.call(tool)
        except BudgetExhausted:
            return finish("budget_exhausted")
        except Exception:
            return finish("tool_failed")

    if scheduler.ledger.incomplete:
        return finish("insufficient_evidence")

    return finish("collected")


## EXISTING FILE: agent/incident_tools.py
"""Read-only, deterministic evidence tools for synthetic incident fixtures."""

import json
import os
import re
import stat
from datetime import datetime
from pathlib import Path


_FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "fixtures"
_SCENARIOS = frozenset(
    {"real_overlap", "upstream_gap", "missing_manifest"}
)
_PUBLIC_FILES = frozenset(
    {
        "incident.json",
        "collection_manifest.json",
        "snapshot_manifest.json",
        "symbols.json",
    }
)
_RECOVERY_FILE = "recovery_observation.json"

_MAX_FILE_BYTES = 2 * 1024 * 1024
_MAX_SYMBOLS = 10000
_SAMPLE_LIMIT = 8
_SYMBOL = re.compile(r"S[0-9]{5}\Z")
_SKIP_KEYS = ("already_processed", "no_data", "collection_missing")

_BASE_LIMITATIONS = (
    "Synthetic evidence only.",
    "Filed dates are unavailable; point-in-time validity is not established.",
    "No backtest validity is asserted.",
)


class EvidenceSealedError(PermissionError):
    """Access to sealed or otherwise unauthorized evidence was requested."""


class _IncompleteEvidence(Exception):
    """Evidence is missing, malformed, truncated, or inconsistent."""


def _fixture_dir(fixture_dir):
    if not isinstance(fixture_dir, (str, Path)):
        raise EvidenceSealedError("Unauthorized fixture directory")

    try:
        supplied = Path(fixture_dir)
        if ".." in supplied.parts:
            raise EvidenceSealedError("Unauthorized fixture directory")
        candidate = supplied.absolute()
        root = _FIXTURE_ROOT.absolute()
    except (TypeError, ValueError, OSError):
        raise EvidenceSealedError("Unauthorized fixture directory") from None

    if (
        candidate.parent != root
        or candidate.name not in _SCENARIOS
        or root.is_symlink()
        or candidate.is_symlink()
    ):
        raise EvidenceSealedError("Unauthorized fixture directory")

    return candidate


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise _IncompleteEvidence("duplicate_json_key")
        result[key] = value
    return result


def _reject_constant(_value):
    raise _IncompleteEvidence("invalid_json_number")


def _read_json(fixture_dir, filename, *, diagnosis_frozen=False):
    if filename not in _PUBLIC_FILES:
        if filename != _RECOVERY_FILE or diagnosis_frozen is not True:
            raise EvidenceSealedError("Evidence access denied")

    directory = _fixture_dir(fixture_dir)
    directory_fd = None
    file_fd = None

    try:
        directory_fd = os.open(
            directory,
            os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
        )
        file_fd = os.open(
            filename,
            os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
            dir_fd=directory_fd,
        )
        info = os.fstat(file_fd)

        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise EvidenceSealedError("Unauthorized evidence file")

        if info.st_size > _MAX_FILE_BYTES:
            raise _IncompleteEvidence(f"oversized:{filename}")

        with os.fdopen(file_fd, "rb") as stream:
            file_fd = None
            raw = stream.read(_MAX_FILE_BYTES + 1)

        if len(raw) != info.st_size or len(raw) > _MAX_FILE_BYTES:
            raise _IncompleteEvidence(f"truncated:{filename}")

        data = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
    except FileNotFoundError:
        raise _IncompleteEvidence(f"missing:{filename}") from None
    except (UnicodeError, ValueError, RecursionError):
        raise _IncompleteEvidence(f"invalid_json:{filename}") from None
    except EvidenceSealedError:
        raise
    except OSError:
        raise _IncompleteEvidence(f"unreadable:{filename}") from None
    finally:
        if file_fd is not None:
            os.close(file_fd)
        if directory_fd is not None:
            os.close(directory_fd)

    if not isinstance(data, dict):
        raise _IncompleteEvidence(f"invalid_document:{filename}")

    if data.get("truncated") is not False:
        raise _IncompleteEvidence(f"truncated_or_unknown:{filename}")

    if (
        type(data.get("schema_version")) is not int
        or data["schema_version"] != 1
        or data.get("scenario") != directory.name
        or data.get("synthetic") is not True
        or data.get("pit_validated") is not False
        or "filed" not in data
        or data["filed"] is not None
    ):
        raise _IncompleteEvidence(f"invalid_metadata:{filename}")

    timestamp = data.get("as_of")
    if not isinstance(timestamp, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z",
        timestamp,
    ):
        raise _IncompleteEvidence(f"invalid_as_of:{filename}")

    try:
        datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise _IncompleteEvidence(f"invalid_as_of:{filename}") from None

    return data


def _count(document, key):
    value = document.get(key)
    if type(value) is not int or not 0 <= value <= _MAX_SYMBOLS:
        raise _IncompleteEvidence("invalid_count")
    return value


def _symbol_set(document, key, count=None):
    values = document.get(key)
    if not isinstance(values, list) or len(values) > _MAX_SYMBOLS:
        raise _IncompleteEvidence("invalid_symbol_list")

    if any(
        not isinstance(value, str) or _SYMBOL.fullmatch(value) is None
        for value in values
    ):
        raise _IncompleteEvidence("invalid_symbol")

    symbols = frozenset(values)
    if len(symbols) != len(values):
        raise _IncompleteEvidence("duplicate_symbol")
    if count is not None and len(symbols) != count:
        raise _IncompleteEvidence("symbol_count_mismatch")
    return symbols


def _partition(universe, *groups):
    combined = frozenset().union(*groups)
    if (
        combined != universe
        or sum(len(group) for group in groups) != len(combined)
    ):
        raise _IncompleteEvidence("inconsistent_partition")


def _summary(symbols):
    ordered = sorted(symbols)
    return {
        "count": len(ordered),
        "sample": ordered[:_SAMPLE_LIMIT],
        "sample_limit": _SAMPLE_LIMIT,
        "sample_is_exhaustive": len(ordered) <= _SAMPLE_LIMIT,
    }


def _result(tool, complete, *, limitations=(), **fields):
    return {
        "tool": tool,
        "complete": complete,
        "evidence_complete": complete,
        "status": "complete" if complete else "incomplete",
        "truncated": False,
        "limitations": [*_BASE_LIMITATIONS, *limitations],
        **fields,
    }


def _incomplete(tool, error):
    reason = str(error)
    result = _result(
        tool,
        False,
        limitations=(
            reason,
            "Missing or invalid evidence cannot exclude any cause.",
            "No diagnosis or recovery conclusion is supported.",
        ),
        counts={},
        coverage=None,
    )
    result["truncated"] = reason.startswith(
        ("truncated:", "truncated_or_unknown:", "oversized:")
    )
    return result


def _load(fixture_dir):
    directory = _fixture_dir(fixture_dir)
    incident = _read_json(directory, "incident.json")
    symbols = _read_json(directory, "symbols.json")
    collection = _read_json(directory, "collection_manifest.json")
    snapshot = _read_json(directory, "snapshot_manifest.json")

    if len(
        {
            incident["as_of"],
            symbols["as_of"],
            collection["as_of"],
            snapshot["as_of"],
        }
    ) != 1:
        raise _IncompleteEvidence("inconsistent_as_of")

    requested_count = _count(incident, "requested_count")
    observed_count = _count(incident, "observed_output_count")

    if requested_count == 0:
        raise _IncompleteEvidence("empty_universe")

    if not (
        requested_count
        == _count(symbols, "requested_count")
        == _count(collection, "requested_count")
    ):
        raise _IncompleteEvidence("requested_count_mismatch")

    requested = _symbol_set(symbols, "requested", requested_count)
    available = _symbol_set(
        collection, "available", _count(collection, "available_count")
    )
    no_data = _symbol_set(
        collection, "no_data", _count(collection, "no_data_count")
    )
    missing = _symbol_set(
        collection, "missing", _count(collection, "missing_count")
    )
    _partition(requested, available, no_data, missing)

    universe = _symbol_set(
        snapshot,
        "input_universe",
        _count(snapshot, "input_universe_count"),
    )
    output = _symbol_set(
        snapshot, "output", _count(snapshot, "output_count")
    )
    prior = _symbol_set(
        snapshot,
        "prior_processed",
        _count(snapshot, "prior_processed_count"),
    )

    if (
        len(output) != observed_count
        or not universe <= requested
        or not output <= available
        or not prior <= available
    ):
        raise _IncompleteEvidence("snapshot_collection_mismatch")

    skip_lists = snapshot.get("skips")
    skip_counts = snapshot.get("skip_counts")
    if (
        not isinstance(skip_lists, dict)
        or not isinstance(skip_counts, dict)
        or set(skip_lists) != set(_SKIP_KEYS)
        or set(skip_counts) != set(_SKIP_KEYS)
    ):
        raise _IncompleteEvidence("invalid_skip_categories")

    skips = {
        key: _symbol_set(skip_lists, key, _count(skip_counts, key))
        for key in _SKIP_KEYS
    }

    _partition(universe, output, *skips.values())

    overlap = prior & universe
    delta = requested - universe

    if (
        skips["already_processed"] != overlap
        or skips["no_data"] != no_data & universe
        or skips["collection_missing"] != missing & universe
        or not delta <= available
    ):
        raise _IncompleteEvidence("inconsistent_skip_evidence")

    _partition(requested, output, overlap, delta, missing, no_data)

    return {
        "directory": directory,
        "as_of": incident["as_of"],
        "requested": requested,
        "available": available,
        "no_data": no_data,
        "collection_missing": missing,
        "universe": universe,
        "output": output,
        "overlap": overlap,
        "universe_delta": delta,
        "skips": skips,
    }


def _coverage(evidence):
    requested = len(evidence["requested"])
    available = len(evidence["available"])
    missing = len(evidence["collection_missing"])
    output = len(evidence["output"])
    return {
        "requested": requested,
        "collection_accounted": requested - missing,
        "collection_accounted_ratio": round(
            (requested - missing) / requested, 8
        ),
        "collection_available": available,
        "collection_available_ratio": round(available / requested, 8),
        "snapshot_output_ratio": round(output / requested, 8),
    }


def _counts(evidence):
    return {
        "requested": len(evidence["requested"]),
        "output": len(evidence["output"]),
        "shortfall": len(evidence["requested"] - evidence["output"]),
        "snapshot_universe": len(evidence["universe"]),
        "collection_available": len(evidence["available"]),
        "collection_missing": len(evidence["collection_missing"]),
        "overlap": len(evidence["overlap"]),
        "no_data": len(evidence["no_data"]),
        "universe_delta": len(evidence["universe_delta"]),
    }


def _complete(tool, evidence, **fields):
    return _result(
        tool,
        True,
        as_of=evidence["as_of"],
        filed=None,
        pit_validated=False,
        counts=_counts(evidence),
        coverage=_coverage(evidence),
        **fields,
    )


def inspect_snapshot_health(fixture_dir):
    """Inspect snapshot counts against validated collection evidence."""
    tool = "inspect_snapshot_health"
    try:
        evidence = _load(fixture_dir)
        requested = evidence["requested"]
        output = evidence["output"]
        return _complete(
            tool,
            evidence,
            output_shortfall=len(requested - output),
            output_outside_requested=_summary(output - requested),
        )
    except _IncompleteEvidence as error:
        return _incomplete(tool, error)


def compare_manifests(fixture_dir):
    """Compare collection and snapshot manifests without diagnosing cause."""
    tool = "compare_manifests"
    try:
        evidence = _load(fixture_dir)
        available = evidence["available"]
        output = evidence["output"]
        return _complete(
            tool,
            evidence,
            differences={
                "available_not_output": _summary(available - output),
                "output_not_available": _summary(output - available),
                "collection_missing": _summary(
                    evidence["collection_missing"]
                ),
                "requested_not_in_snapshot_universe": _summary(
                    evidence["universe_delta"]
                ),
                "prior_processed_in_universe": _summary(
                    evidence["overlap"]
                ),
            },
        )
    except _IncompleteEvidence as error:
        return _incomplete(tool, error)


def inspect_skip_reasons(fixture_dir):
    """Return observed skip classifications, not causal conclusions."""
    tool = "inspect_skip_reasons"
    try:
        evidence = _load(fixture_dir)
        skips = evidence["skips"]
        return _complete(
            tool,
            evidence,
            skip_counts={key: len(skips[key]) for key in _SKIP_KEYS},
            skip_categories={
                key: _summary(skips[key]) for key in _SKIP_KEYS
            },
            outside_snapshot_universe=_summary(
                evidence["universe_delta"]
            ),
        )
    except _IncompleteEvidence as error:
        return _incomplete(tool, error)


def compare_symbol_sets(fixture_dir):
    """Perform exact set arithmetic before producing bounded samples."""
    tool = "compare_symbol_sets"
    try:
        evidence = _load(fixture_dir)
        requested = evidence["requested"]
        output = evidence["output"]
        overlap = evidence["overlap"]
        delta = evidence["universe_delta"]
        missing = evidence["collection_missing"]
        no_data = evidence["no_data"]

        subtotal = output | overlap
        accounted_available = subtotal | delta
        accounted_requested = accounted_available | missing | no_data

        return _complete(
            tool,
            evidence,
            differences={
                "requested_not_output": _summary(requested - output),
                "output_not_requested": _summary(output - requested),
                "overlap": _summary(overlap),
                "universe_delta": _summary(delta),
                "collection_missing": _summary(missing),
                "no_data": _summary(no_data),
                "unexplained": _summary(
                    requested - accounted_requested
                ),
            },
            reconciliation={
                "output": len(output),
                "overlap": len(overlap),
                "output_plus_overlap": len(subtotal),
                "universe_delta": len(delta),
                "output_plus_overlap_plus_delta": len(
                    accounted_available
                ),
                "collection_missing": len(missing),
                "no_data": len(no_data),
                "accounted_requested": len(accounted_requested),
                "requested": len(requested),
                "disjoint_partition": True,
                "balanced": accounted_requested == requested,
            },
        )
    except _IncompleteEvidence as error:
        return _incomplete(tool, error)


def verify_recovery(fixture_dir, *, diagnosis_frozen=False):
    """Compare independently observed recovery output after diagnosis freeze."""
    if diagnosis_frozen is not True:
        raise EvidenceSealedError(
            "Recovery evidence requires a frozen diagnosis"
        )

    tool = "verify_recovery"
    try:
        evidence = _load(fixture_dir)
        observation = _read_json(
            evidence["directory"],
            _RECOVERY_FILE,
            diagnosis_frozen=True,
        )

        if observation["as_of"] <= evidence["as_of"]:
            raise _IncompleteEvidence("invalid_recovery_as_of")

        recovered = _symbol_set(
            observation,
            "output",
            _count(observation, "output_count"),
        )

        requested = evidence["requested"]
        output = evidence["output"]
        no_data = evidence["no_data"]
        overlap = evidence["overlap"]
        delta = evidence["universe_delta"]
        missing = evidence["collection_missing"]

        added = recovered - output
        removed = output - recovered
        eligible = requested - no_data
        unresolved = eligible - recovered
        unexpected = recovered - eligible

        return _complete(
            tool,
            evidence,
            recovery_as_of=observation["as_of"],
            diagnosis_frozen=True,
            recovery_output=len(recovered),
            recovery_verified=(
                recovered == eligible and not removed
            ),
            recovery_coverage={
                "eligible": len(eligible),
                "observed": len(recovered),
                "eligible_observed": len(recovered & eligible),
                "eligible_ratio": (
                    round(len(recovered & eligible) / len(eligible), 8)
                    if eligible
                    else None
                ),
            },
            differences={
                "added": _summary(added),
                "removed": _summary(removed),
                "overlap_added": _summary(added & overlap),
                "universe_delta_added": _summary(added & delta),
                "collection_missing_added": _summary(added & missing),
                "unresolved": _summary(unresolved),
                "unexpected": _summary(unexpected),
                "requested_not_recovered": _summary(
                    requested - recovered
                ),
            },
            reconciliation={
                "initial_output": len(output),
                "initial_plus_overlap": len(output | overlap),
                "universe_delta": len(delta),
                "initial_plus_overlap_plus_delta": len(
                    output | overlap | delta
                ),
                "collection_missing_added": len(added & missing),
                "added": len(added),
                "removed": len(removed),
                "observed_recovery_output": len(recovered),
                "balanced": (
                    len(output) + len(added) - len(removed)
                    == len(recovered)
                ),
            },
        )
    except _IncompleteEvidence as error:
        return _incomplete(tool, error)


## EXISTING FILE: demo_vertical.py
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import sentry_sdk
from dotenv import load_dotenv

from agent.config import Settings
from agent.runner import run_vertical
from agent.telemetry import init_sentry, telemetry_model
from agent.tools import Snapshot


OUTPUT_DIR = Path("runs")


def write_local_run(
    payload: dict[str, object],
    *,
    mock: bool,
) -> Path:
    if OUTPUT_DIR.is_symlink():
        raise ValueError("Unsafe output directory")

    OUTPUT_DIR.mkdir(exist_ok=True)

    filename = "mock_vertical.json" if mock else "qwen_vertical.json"
    destination = OUTPUT_DIR / filename
    temporary = OUTPUT_DIR / f"{filename}.tmp"

    if destination.is_symlink() or temporary.is_symlink():
        raise ValueError("Unsafe output file")

    text = json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
        indent=2,
    )

    with temporary.open("x", encoding="utf-8") as handle:
        handle.write(text)
        handle.write("\n")

    temporary.replace(destination)
    return destination


async def main() -> int:
    load_dotenv(dotenv_path=Path(".env"), override=False)
    settings = Settings.from_env()

    sentry_guard = None
    sentry_enabled = bool(settings.sentry_dsn)

    if sentry_enabled:
        sentry_guard = init_sentry(
            settings.sentry_dsn,
            telemetry_model(settings.model),
            "mock" if settings.mock_llm else "openai",
        )

    try:
        fixture_path = Path(__file__).resolve().parent / "fixtures/vertical_health.json"
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
        snapshot = Snapshot(
            expected_count=fixture["expected_count"],
            observed_count=fixture["observed_count"],
            opaque_label=fixture.get("opaque_label", ""),
        )
        run = await run_vertical(
            settings,
            sentry_enabled=sentry_enabled,
            snapshot=snapshot,
        )

        summary: dict[str, object] = {
            "mode": "mock" if settings.mock_llm else "qwen",
            "result": run.result.to_dict(),
            "trace_id": run.trace.root.trace_id,
        }

        if not sentry_enabled:
            path = write_local_run(
                run.to_dict(),
                mock=settings.mock_llm,
            )
            summary["telemetry"] = "local_json"
            summary["trace_file"] = path.as_posix()
        else:
            summary["telemetry"] = "sentry_attempted"
            summary["delivery_verified"] = False

            try:
                sentry_sdk.flush(timeout=5)
            except Exception:
                run.trace.telemetry_error = True

        summary["telemetry_error"] = run.trace.telemetry_error

        print(
            json.dumps(
                summary,
                ensure_ascii=False,
                allow_nan=False,
                indent=2,
            )
        )

        if run.result.status != "insufficient_evidence":
            return 1

        if run.trace.telemetry_error:
            return 2

        return 0

    finally:
        if sentry_guard is not None:
            try:
                sentry_sdk.get_client().close(timeout=5)
            except Exception:
                pass


if __name__ == "__main__":
    try:
        exit_code = asyncio.run(main())
    except KeyboardInterrupt:
        exit_code = 130
    except Exception:
        # Never print upstream exceptions, credentials or raw payloads.
        print(
            json.dumps({"error": "demo_failed"}),
            file=sys.stderr,
        )
        exit_code = 2

    raise SystemExit(exit_code)


## EXISTING FILE: requirements.txt
httpx==0.28.1
python-dotenv==1.1.1
sentry-sdk==2.43.0
pytest==8.4.2
