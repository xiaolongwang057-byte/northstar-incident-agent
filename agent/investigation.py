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

RUNBOOK_SUFFIX = (
    " Valid diagnosis values: overlap_collection, upstream_collection_gap. "
    "No other diagnosis string is accepted. "
    "When all four tools are complete, submit_diagnosis immediately. "
    "Diagnosis rule from evidence counts: "
    "if overlap > 0 and collection_missing == 0, diagnosis is overlap_collection; "
    "if collection_missing > 0 and overlap == 0, diagnosis is upstream_collection_gap."
)

RUNBOOK_DUPLICATE_FEEDBACK = (
    "duplicate_tool_call: this tool is already complete. "
    "Use current evidence to submit_diagnosis "
    "(allowed: overlap_collection, upstream_collection_gap) or request_stop."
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
    runbook: bool = False,
) -> list[dict[str, str]]:
    state = {
        "evidence": ledger.snapshot(),
        "feedback": feedback,
        "remaining_turns": MAX_TURNS - turns,
        "remaining_tool_calls": MAX_TOOL_CALLS - tool_calls,
    }

    return [
        {
            "role": "system",
            "content": SYSTEM_PROMPT + (RUNBOOK_SUFFIX if runbook else ""),
        },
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
        runbook: bool = False,
    ) -> None:
        self.runbook = runbook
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
            return (
                RUNBOOK_DUPLICATE_FEEDBACK
                if self.runbook
                else "duplicate_tool_call"
            )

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
    runbook: bool = False,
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

    scheduler = _Scheduler(
        fixture_dir, active_deadline, runbook=runbook
    )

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
                runbook=runbook,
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
