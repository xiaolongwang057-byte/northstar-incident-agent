from __future__ import annotations

import json
import os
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
            "reasoning_effort": "none",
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
