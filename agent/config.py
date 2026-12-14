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
