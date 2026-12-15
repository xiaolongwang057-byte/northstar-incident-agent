from __future__ import annotations

import json
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from typing import Callable, Iterator, ParamSpec, TypeVar

from agent.telemetry import ALLOWED_TOOL_NAMES, Trace


P = ParamSpec("P")
R = TypeVar("R")

current_trace: ContextVar[Trace | None] = ContextVar(
    "northstar_current_trace",
    default=None,
)


@contextmanager
def trace_scope(trace: Trace) -> Iterator[Trace]:
    token = current_trace.set(trace)

    try:
        yield trace
    finally:
        current_trace.reset(token)


def trace_tool(function: Callable[P, R]) -> Callable[P, R]:
    tool_name = function.__name__

    if tool_name not in ALLOWED_TOOL_NAMES:
        raise ValueError("Invalid telemetry tool name")

    @wraps(function)
    def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
        trace = current_trace.get()

        if trace is None:
            return function(*args, **kwargs)

        with trace.tool_span(tool_name) as span:
            span.capture_attribute(
                "gen_ai.tool.call.arguments",
                kwargs if kwargs else (list(args) if args else {}),
            )

            try:
                result = function(*args, **kwargs)
                if isinstance(result, str):
                    payload = result
                else:
                    try:
                        payload = json.dumps(result, default=str)
                    except (TypeError, ValueError):
                        payload = str(result)
                span.capture_attribute("gen_ai.tool.call.result", payload)
                return result
            except TimeoutError:
                span.error("tool_timeout")
                raise
            except Exception:
                span.error("tool_error")
                raise

    return wrapped
