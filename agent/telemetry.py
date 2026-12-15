from __future__ import annotations

import json
import os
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

ALLOWED_TOOL_NAMES = frozenset(
    {
        TOOL_NAME,
        "compare_manifests",
        "inspect_skip_reasons",
        "compare_symbol_sets",
        "verify_recovery",
    }
)

TOOL_SPAN_NAMES = {
    f"execute_tool {name}": name
    for name in ALLOWED_TOOL_NAMES
}

TERMINAL_STATES = frozenset(
    {
        "diagnosed",
        "collected",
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

CAPTURE_MESSAGES_ENV = "NORTHSTAR_CAPTURE_MESSAGES"

MESSAGE_ROLES = frozenset({"user", "assistant", "system", "tool"})
MESSAGE_PART_TYPES = frozenset(
    {"text", "reasoning", "tool_call", "tool_call_response"}
)
MESSAGE_TEXT_LIMIT = 2000
MESSAGE_COUNT_LIMIT = 24
MESSAGE_PART_LIMIT = 8
MESSAGE_PAYLOAD_LIMIT = 16000

CAPTURE_ATTRIBUTES = frozenset(
    {
        "gen_ai.input.messages",
        "gen_ai.output.messages",
        "gen_ai.system_instructions",
        "gen_ai.tool.definitions",
        "gen_ai.tool.call.arguments",
        "gen_ai.tool.call.result",
    }
)


def capture_messages_enabled() -> bool:
    """Message capture is opt-in; default telemetry stays metadata-only."""
    return os.getenv(CAPTURE_MESSAGES_ENV, "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _safe_text(value: object, limit: int = MESSAGE_TEXT_LIMIT) -> str | None:
    if not isinstance(value, str):
        return None

    text = value.strip()
    if not text:
        return None

    return text[:limit]


def _safe_tool_arguments(value: object) -> str | None:
    if isinstance(value, str):
        return value[:MESSAGE_TEXT_LIMIT]

    if isinstance(value, dict):
        try:
            return json.dumps(
                value, ensure_ascii=False, sort_keys=True
            )[:MESSAGE_TEXT_LIMIT]
        except (TypeError, ValueError):
            return None

    return None


def _safe_messages(raw: object) -> str | None:
    """Serialize messages into Sentry's {role, parts} JSON message format.

    Accepts both raw message lists and already-serialized JSON strings so
    repeated sanitization (finish, to_dict, before_send_span) is idempotent.
    """
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            return None

    if not isinstance(raw, list) or not raw:
        return None

    messages: list[dict[str, object]] = []

    for item in raw[:MESSAGE_COUNT_LIMIT]:
        if not isinstance(item, dict):
            continue

        role = item.get("role")
        if role not in MESSAGE_ROLES:
            continue

        raw_parts = item.get("parts")
        if raw_parts is None:
            raw_parts = [{"type": "text", "content": item.get("content")}]
        if not isinstance(raw_parts, list):
            continue

        parts: list[dict[str, object]] = []

        for part in raw_parts[:MESSAGE_PART_LIMIT]:
            if not isinstance(part, dict):
                continue

            part_type = part.get("type", "text")
            if part_type not in MESSAGE_PART_TYPES:
                continue

            if part_type in {"tool_call", "tool_call_response"}:
                name = part.get("name")
                if name not in ALLOWED_TOOL_NAMES:
                    continue

                safe_part: dict[str, object] = {
                    "type": part_type,
                    "name": name,
                }
                call_id = part.get("id")
                if isinstance(call_id, str) and re.fullmatch(
                    r"[A-Za-z0-9_:-]{1,64}", call_id
                ):
                    safe_part["id"] = call_id

                if part_type == "tool_call":
                    arguments = _safe_tool_arguments(part.get("arguments"))
                    if arguments is not None:
                        safe_part["arguments"] = arguments
                else:
                    content = _safe_text(part.get("content"))
                    if content is not None:
                        safe_part["content"] = content

                parts.append(safe_part)
                continue

            content = _safe_text(part.get("content"))
            if content is not None:
                parts.append({"type": part_type, "content": content})

        if parts:
            messages.append({"role": role, "parts": parts})

    if not messages:
        return None

    encoded = json.dumps(messages, ensure_ascii=False)
    if len(encoded) <= MESSAGE_PAYLOAD_LIMIT:
        return encoded

    # Oversized transcripts keep the task and the final reply only.
    trimmed = [messages[0]]
    if len(messages) > 1:
        trimmed.append(messages[-1])

    for message in trimmed:
        for part in message["parts"]:
            content = part.get("content")
            if isinstance(content, str):
                part["content"] = content[:500]

    encoded = json.dumps(trimmed, ensure_ascii=False)
    if len(encoded) <= MESSAGE_PAYLOAD_LIMIT:
        return encoded

    return None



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
    capture: bool = False,
) -> dict[str, object]:
    data = raw if isinstance(raw, dict) else {}
    result: dict[str, object] = {}

    if op == ROOT_OP:
        result["gen_ai.operation.name"] = "invoke_agent"
        result["gen_ai.agent.name"] = AGENT_NAME

        conversation_id = data.get("gen_ai.conversation.id")

        if (
            isinstance(conversation_id, str)
            and HEX_32.fullmatch(conversation_id)
        ):
            result["gen_ai.conversation.id"] = conversation_id

        if data.get("northstar.result") in TERMINAL_STATES:
            result["northstar.result"] = data["northstar.result"]

        if capture:
            for key in ("gen_ai.input.messages", "gen_ai.output.messages"):
                encoded = _safe_messages(data.get(key))
                if encoded is not None:
                    result[key] = encoded

    elif op == MODEL_OP:
        result["gen_ai.operation.name"] = "chat"
        result["gen_ai.provider.name"] = provider
        result["gen_ai.request.model"] = model
        # Required by Sentry's AI Request span spec; the local model is both
        # the requested and the responding model.
        result["gen_ai.response.model"] = model
        # Child spans carry the agent name so usage is attributed per agent.
        result["gen_ai.agent.name"] = AGENT_NAME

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
        if type(call_index) is int and 1 <= call_index <= 8:
            result["northstar.call_index"] = call_index

        if capture:
            for key in ("gen_ai.input.messages", "gen_ai.output.messages"):
                encoded = _safe_messages(data.get(key))
                if encoded is not None:
                    result[key] = encoded

            instructions = _safe_text(data.get("gen_ai.system_instructions"))
            if instructions is not None:
                result["gen_ai.system_instructions"] = instructions

            tools = data.get("gen_ai.tool.definitions")
            if isinstance(tools, list):
                allowed = [
                    {
                        "name": tool.get("name"),
                        "description": _safe_text(tool.get("description"), 200)
                        or "",
                    }
                    for tool in tools
                    if isinstance(tool, dict)
                    and tool.get("name") in ALLOWED_TOOL_NAMES
                ]
                if allowed:
                    result["gen_ai.tool.definitions"] = json.dumps(
                        allowed, ensure_ascii=False
                    )

    elif op == TOOL_OP:
        result["gen_ai.operation.name"] = "execute_tool"
        result["gen_ai.agent.name"] = AGENT_NAME
        tool_name = data.get("gen_ai.tool.name", TOOL_NAME)
        if type(tool_name) is str and tool_name in ALLOWED_TOOL_NAMES:
            result["gen_ai.tool.name"] = tool_name

        if capture:
            arguments = _safe_tool_arguments(
                data.get("gen_ai.tool.call.arguments")
            )
            if arguments is not None:
                result["gen_ai.tool.call.arguments"] = arguments

            tool_result = _safe_text(data.get("gen_ai.tool.call.result"))
            if tool_result is not None:
                result["gen_ai.tool.call.result"] = tool_result

    # conversation.id is conversation-scoped metadata, needed on EVERY span:
    # Sentry attaches LLM calls, tokens and cost to the conversation through
    # the child spans, not through the root alone.
    conversation_id = data.get("gen_ai.conversation.id")
    if isinstance(conversation_id, str) and HEX_32.fullmatch(conversation_id):
        result["gen_ai.conversation.id"] = conversation_id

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

                if op == MODEL_OP:
                    name = f"chat {model}"
                    if span.get("description") != name:
                        continue
                else:
                    name = span.get("description")
                    if type(name) is not str or name not in TOOL_SPAN_NAMES:
                        continue

                    tool_name = TOOL_SPAN_NAMES[name]
                    raw_data = span.get("data")
                    if not isinstance(raw_data, dict):
                        raw_data = {}

                    if raw_data.get("gen_ai.tool.name", TOOL_NAME) != tool_name:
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


def make_span_filter(model: str, provider: str, capture: bool = False):
    """Allowlist sanitizer for SDK 3.x (before_send_span, SpanJSON dict)."""

    def before_send_span(span_json, hint):
        del hint
        try:
            name = span_json.get("name")
            attrs = dict(span_json.get("attributes") or {})
            op = attrs.get("sentry.op")

            if op == ROOT_OP:
                if name != ROOT_NAME:
                    return span_json
            elif op == MODEL_OP:
                if name != f"chat {model}":
                    return span_json
            elif op == TOOL_OP:
                if name not in TOOL_SPAN_NAMES:
                    return span_json
            else:
                return span_json

            keep = _safe_data(attrs, op, model, provider, capture=capture)
            keep["sentry.op"] = op
            return {"name": name, "attributes": keep}
        except Exception:
            return span_json

    return before_send_span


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
        "max_breadcrumbs": 0,
        "auto_session_tracking": False,
        "send_client_reports": False,
        "enable_backpressure_handling": False,
        "before_send": lambda event, hint: None,
        "before_send_span": make_span_filter(
            model, provider, capture=capture_messages_enabled()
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
    capture: bool = False

    def capture_attribute(self, key: str, value: object) -> None:
        """Record message content only when capture was explicitly enabled."""
        if key not in CAPTURE_ATTRIBUTES:
            raise ValueError("Invalid capture attribute")

        if not self.capture:
            return

        self.data[key] = value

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
            self.data, self.op, self.model, self.provider, capture=self.capture
        )

        if self.sdk_span is not None:
            for key, value in self.data.items():
                self.sdk_span.set_attribute(key, value)

            conversation_id = self.data.get("gen_ai.conversation.id")

            if isinstance(conversation_id, str):
                # Span attributes are what the AI Agents / Conversations view
                # groups on; set_data alone stays in the event payload.
                try:
                    self.sdk_span.set_attribute(
                        "gen_ai.conversation.id",
                        conversation_id,
                    )
                except Exception:
                    pass

            self.sdk_span.status = self.status
            self.sdk_span.end()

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
                self.data, self.op, self.model, self.provider, capture=self.capture
            ),
        }


class Trace:
    def __init__(
        self,
        model: str,
        *,
        mock: bool,
        sentry_enabled: bool,
        conversation_id: str | None = None,
        capture_messages: bool | None = None,
    ) -> None:
        self.capture_messages = (
            capture_messages_enabled()
            if capture_messages is None
            else bool(capture_messages)
        )
        self.model = telemetry_model(model)
        self.conversation_id = (
            conversation_id
            if (
                isinstance(conversation_id, str)
                and HEX_32.fullmatch(conversation_id)
            )
            else secrets.token_hex(16)
        )
        self.provider = "mock" if mock else "openai"
        self.sentry_enabled = sentry_enabled
        self.telemetry_error = False
        self.children: list[SpanRecord] = []

        sdk_root = None

        if self.sentry_enabled:
            try:
                sdk_root = sentry_sdk.start_span(name=ROOT_NAME)
                sdk_root.set_attribute("sentry.op", ROOT_OP)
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
            capture=self.capture_messages,
        )

        self.root.data["gen_ai.conversation.id"] = self.conversation_id

        if sdk_root is not None:
            try:
                sdk_root.set_attribute(
                    "gen_ai.conversation.id", self.conversation_id
                )
            except Exception:
                self.telemetry_error = True

    @contextmanager
    def _child(
        self,
        op: str,
        name: str,
        *,
        call_index: int | None = None,
        tool_name: str | None = None,
    ) -> Iterator[SpanRecord]:
        sdk_child = None

        if self.root.sdk_span is not None:
            try:
                sdk_child = sentry_sdk.start_span(name=name)
                sdk_child.set_attribute("sentry.op", op)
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
            capture=self.capture_messages,
        )
        record.data["gen_ai.conversation.id"] = self.conversation_id

        if sdk_child is not None:
            sdk_child.set_attribute(
                "gen_ai.conversation.id", self.conversation_id
            )

        if call_index is not None:
            record.data["northstar.call_index"] = call_index

        if tool_name is not None:
            record.data["gen_ai.tool.name"] = tool_name

        self.children.append(record)

        try:
            yield record
        finally:
            try:
                record.finish()
            except Exception:
                self.telemetry_error = True

    def model_span(self, call_index: int):
        if type(call_index) is not int or not 1 <= call_index <= 8:
            raise ValueError("Invalid model call index")

        return self._child(
            MODEL_OP,
            f"chat {self.model}",
            call_index=call_index,
        )

    def tool_span(self, tool_name: str = TOOL_NAME):
        if type(tool_name) is not str or tool_name not in ALLOWED_TOOL_NAMES:
            raise ValueError("Invalid telemetry tool name")

        return self._child(
            TOOL_OP,
            f"execute_tool {tool_name}",
            tool_name=tool_name,
        )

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
