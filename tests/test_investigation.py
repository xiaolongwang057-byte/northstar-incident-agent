from __future__ import annotations

import asyncio
import json
import time
from copy import deepcopy
from dataclasses import asdict, dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent import investigation as inv
from agent.evidence import (
    HEALTH,
    MANIFESTS,
    PUBLIC_TOOLS,
    SETS,
    SKIPS,
    EvidenceLedger,
)


CANARY = "PRIVATE_CANARY_NEVER_EXPOSE_8f41"
PRIVATE_ANSWER = "PRIVATE_EXPECTED_ANSWER_017be"
PRIVATE_PATH = "/private/fixtures/expected.sealed"


@dataclass(frozen=True)
class FakeUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    source: str = "mock"


@dataclass(frozen=True)
class FakeCompletion:
    content: str
    usage: FakeUsage = FakeUsage()


def call(tool: str) -> str:
    return json.dumps({
        "action": "call_tool",
        "tool": tool,
        "arguments": {},
    })


def submit(diagnosis: str) -> str:
    return json.dumps({
        "action": "submit_diagnosis",
        "diagnosis": diagnosis,
    })


def stop() -> str:
    return json.dumps({"action": "request_stop"})


class ScriptedModel:
    def __init__(self, *actions: object) -> None:
        self.actions = list(actions)
        self.messages: list[list[dict[str, str]]] = []
        self.timeouts: list[float] = []

    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        timeout: float,
    ) -> FakeCompletion:
        self.messages.append(deepcopy(messages))
        self.timeouts.append(timeout)

        if not self.actions:
            raise AssertionError("unexpected model turn")

        action = self.actions.pop(0)

        if isinstance(action, BaseException):
            raise action

        if callable(action):
            action = action(messages)

        assert isinstance(action, str)
        return FakeCompletion(action)


class AdaptiveModel:
    def __init__(self) -> None:
        self.messages: list[list[dict[str, str]]] = []

    async def complete(
        self,
        messages: list[dict[str, str]],
        *,
        timeout: float,
    ) -> FakeCompletion:
        assert timeout > 0
        self.messages.append(deepcopy(messages))

        state = json.loads(messages[-1]["content"])
        observations = {
            item["tool"]: item
            for item in state["evidence"]["observations"]
        }

        if HEALTH not in observations:
            return FakeCompletion(call(HEALTH))

        health = observations[HEALTH]

        if not health["complete"]:
            return FakeCompletion(stop())

        counts = health["counts"]

        if counts["collection_missing"] > 0:
            if MANIFESTS not in observations:
                return FakeCompletion(call(MANIFESTS))

            return FakeCompletion(
                submit("upstream_collection_gap")
            )

        if SKIPS not in observations:
            return FakeCompletion(call(SKIPS))

        if SETS not in observations:
            return FakeCompletion(call(SETS))

        return FakeCompletion(submit("overlap_collection"))


def run(awaitable):
    return asyncio.run(awaitable)


def difference(count: int) -> dict:
    return {
        "count": count,
        "sample": [CANARY, PRIVATE_ANSWER, PRIVATE_PATH],
        "sample_limit": 8,
        "sample_is_exhaustive": False,
    }


def public_output(
    tool: str,
    scenario: str = "real_overlap",
) -> dict:
    assert tool in PUBLIC_TOOLS

    base = {
        "tool": tool,
        "complete": True,
        "evidence_complete": True,
        "status": "complete",
        "truncated": False,
        "limitations": [
            "Synthetic evidence only.",
            (
                "Filed dates are unavailable; point-in-time "
                "validity is not established."
            ),
            "No backtest validity is asserted.",
        ],
        "as_of": "2025-01-15T16:00:00Z",
        "filed": None,
        "pit_validated": False,
        "raw_log": CANARY,
        "private_answer": PRIVATE_ANSWER,
        "path": PRIVATE_PATH,
    }

    if scenario == "missing_manifest":
        base.update({
            "complete": False,
            "evidence_complete": False,
            "status": "incomplete",
            "counts": {},
            "coverage": None,
        })

        base["limitations"].extend([
            "missing:snapshot_manifest.json",
            "Missing or invalid evidence cannot exclude any cause.",
            "No diagnosis or recovery conclusion is supported.",
        ])

        return base

    assert scenario in ("real_overlap", "upstream_gap")

    upstream = scenario == "upstream_gap"

    overlap = 0 if upstream else 1136
    missing = 1140 if upstream else 0
    delta = 0 if upstream else 4
    available = 2565 if upstream else 3705
    accounted = 2582 if upstream else 3722

    base["counts"] = {
        "requested": 3722,
        "output": 2565,
        "shortfall": 1157,
        "snapshot_universe": 3722 - delta,
        "collection_available": available,
        "collection_missing": missing,
        "overlap": overlap,
        "no_data": 17,
        "universe_delta": delta,
    }

    base["coverage"] = {
        "requested": 3722,
        "collection_accounted": accounted,
        "collection_accounted_ratio": accounted / 3722,
        "collection_available": available,
        "collection_available_ratio": available / 3722,
        "snapshot_output_ratio": 2565 / 3722,
    }

    if tool == HEALTH:
        base["output_shortfall"] = 1157
        base["output_outside_requested"] = difference(0)

    elif tool == MANIFESTS:
        base["differences"] = {
            "available_not_output": difference(
                0 if upstream else 1140
            ),
            "output_not_available": difference(0),
            "collection_missing": difference(missing),
            "requested_not_in_snapshot_universe": difference(delta),
            "prior_processed_in_universe": difference(overlap),
        }

    elif tool == SKIPS:
        base["skip_counts"] = {
            "already_processed": overlap,
            "no_data": 17,
            "collection_missing": missing,
        }

        base["skip_categories"] = {
            key: difference(value)
            for key, value in base["skip_counts"].items()
        }

        base["outside_snapshot_universe"] = difference(delta)

    elif tool == SETS:
        base["differences"] = {
            "requested_not_output": difference(1157),
            "output_not_requested": difference(0),
            "overlap": difference(overlap),
            "universe_delta": difference(delta),
            "collection_missing": difference(missing),
            "no_data": difference(17),
            "unexplained": difference(0),
        }

        base["reconciliation"] = {
            "output": 2565,
            "overlap": overlap,
            "output_plus_overlap": 2565 + overlap,
            "universe_delta": delta,
            "output_plus_overlap_plus_delta": (
                2565 + overlap + delta
            ),
            "collection_missing": missing,
            "no_data": 17,
            "accounted_requested": 3722,
            "requested": 3722,
            "disjoint_partition": True,
            "balanced": True,
        }

    return base


@pytest.fixture
def tools(monkeypatch):
    history = []

    def install(name):
        def fake(fixture_dir):
            assert isinstance(fixture_dir, Path)
            history.append((fixture_dir, name))
            return public_output(name, fixture_dir.name)

        monkeypatch.setattr(
            inv.incident_tools,
            name,
            fake,
        )

    for name in PUBLIC_TOOLS:
        install(name)

    def forbidden(*args, **kwargs):
        history.append(("forbidden", "verify_recovery"))
        raise AssertionError("recovery must not be executed")

    monkeypatch.setattr(
        inv.incident_tools,
        "verify_recovery",
        forbidden,
    )

    return history


def tool_path(result):
    return [
        item["tool"]
        for item in result.action_log
        if item["action"] == "call_tool"
        and item.get("outcome") == "observed"
    ]


def assert_private_data_absent(value):
    encoded = json.dumps(value, ensure_ascii=True)

    for forbidden in (
        CANARY,
        PRIVATE_ANSWER,
        PRIVATE_PATH,
        "expected.sealed",
        "snapshot_manifest.json",
    ):
        assert forbidden not in encoded


def test_real_overlap_diagnosed(tools):
    model = AdaptiveModel()

    result = run(inv.investigate(model, Path("real_overlap")))

    assert result.status == "diagnosed"
    assert result.diagnosis == "overlap_collection"
    assert result.diagnosis_frozen is True
    assert result.turns == 4
    assert result.tool_calls == 3
    assert tool_path(result) == [HEALTH, SKIPS, SETS]
    assert len(tools) == 3

    assert result.action_log[-1] == {
        "action": "submit_diagnosis",
        "outcome": "accepted",
        "evidence_ids": ["E01", "E03", "E04"],
    }


def test_upstream_gap_uses_observably_different_path(tools):
    first_model = AdaptiveModel()
    second_model = AdaptiveModel()

    overlap = run(
        inv.investigate(first_model, Path("real_overlap"))
    )
    upstream = run(
        inv.investigate(second_model, Path("upstream_gap"))
    )

    assert overlap.status == "diagnosed"
    assert upstream.status == "diagnosed"
    assert upstream.diagnosis == "upstream_collection_gap"

    assert tool_path(overlap) == [HEALTH, SKIPS, SETS]
    assert tool_path(upstream) == [HEALTH, MANIFESTS]
    assert tool_path(overlap) != tool_path(upstream)

    assert first_model.messages[0] == second_model.messages[0]

    assert upstream.turns == 3
    assert upstream.tool_calls == 2


def test_missing_manifest_refuses_diagnosis(tools):
    model = ScriptedModel(
        call(HEALTH),
        submit("overlap_collection"),
    )

    result = run(
        inv.investigate(model, Path("missing_manifest"))
    )

    assert result.status == "insufficient_evidence"
    assert result.diagnosis is None
    assert not result.diagnosis_frozen
    assert result.evidence["incomplete"] is True
    assert result.tool_calls == 1
    assert result.turns == 1

    assert "missing_evidence" in result.evidence["limitations"]
    assert "patch" not in asdict(result)
    assert len(tools) == 1


@pytest.mark.parametrize(
    "selected",
    [
        [],
        [HEALTH],
        [SKIPS],
        [SETS],
        [HEALTH, SKIPS],
        [HEALTH, SETS],
        [SKIPS, SETS],
        [HEALTH, MANIFESTS],
    ],
)
def test_overlap_requires_joint_evidence(tools, selected):
    model = ScriptedModel(
        *(call(tool) for tool in selected),
        submit("overlap_collection"),
    )

    result = run(
        inv.investigate(model, Path("real_overlap"))
    )

    assert result.status == "insufficient_evidence"
    assert result.diagnosis is None
    assert result.tool_calls == len(selected)


def test_upstream_counts_alone_are_insufficient(tools):
    model = ScriptedModel(
        call(HEALTH),
        submit("upstream_collection_gap"),
    )

    result = run(
        inv.investigate(model, Path("upstream_gap"))
    )

    assert result.status == "insufficient_evidence"
    assert result.diagnosis is None


def test_wrong_diagnosis_is_not_rewritten(tools):
    model = ScriptedModel(
        call(HEALTH),
        call(SKIPS),
        call(SETS),
        submit("upstream_collection_gap"),
    )

    result = run(
        inv.investigate(model, Path("real_overlap"))
    )

    assert result.status == "insufficient_evidence"
    assert result.diagnosis is None


@pytest.mark.parametrize(
    ("section", "field", "value"),
    [
        ("reconciliation", "balanced", False),
        ("reconciliation", "balanced", 1),
        ("reconciliation", "disjoint_partition", False),
        ("reconciliation", "overlap", 0),
        ("reconciliation", "universe_delta", 3),
        ("reconciliation", "accounted_requested", 3721),
        ("differences", "unexplained", {"count": 1}),
        ("differences", "overlap", {"count": 0}),
        ("differences", "universe_delta", {"count": 5}),
    ],
)
def test_invalid_reconciliation_rejected(
    tools,
    monkeypatch,
    section,
    field,
    value,
):
    def invalid(_):
        raw = public_output(SETS)
        raw[section][field] = value
        return raw

    monkeypatch.setattr(inv.incident_tools, SETS, invalid)

    result = run(
        inv.investigate(AdaptiveModel(), Path("real_overlap"))
    )

    assert result.status == "insufficient_evidence"
    assert result.diagnosis is None


def test_inconsistent_skip_classification_rejected(
    tools,
    monkeypatch,
):
    def invalid(_):
        raw = public_output(SKIPS)
        raw["skip_counts"]["already_processed"] = 100
        return raw

    monkeypatch.setattr(inv.incident_tools, SKIPS, invalid)

    result = run(
        inv.investigate(AdaptiveModel(), Path("real_overlap"))
    )

    assert result.status == "insufficient_evidence"
    assert result.diagnosis is None


def test_upstream_requires_matching_coverage_gap(
    tools,
    monkeypatch,
):
    def invalid(_):
        raw = public_output(HEALTH, "upstream_gap")
        raw["coverage"]["collection_accounted"] = 3722
        return raw

    monkeypatch.setattr(inv.incident_tools, HEALTH, invalid)

    result = run(
        inv.investigate(AdaptiveModel(), Path("upstream_gap"))
    )

    assert result.status == "insufficient_evidence"
    assert result.diagnosis is None


def test_upstream_requires_matching_manifest_gap(
    tools,
    monkeypatch,
):
    def invalid(_):
        raw = public_output(MANIFESTS, "upstream_gap")
        raw["differences"]["collection_missing"]["count"] = 0
        return raw

    monkeypatch.setattr(
        inv.incident_tools,
        MANIFESTS,
        invalid,
    )

    result = run(
        inv.investigate(AdaptiveModel(), Path("upstream_gap"))
    )

    assert result.status == "insufficient_evidence"
    assert result.diagnosis is None


def test_truncated_evidence_cannot_exclude_causes(
    tools,
    monkeypatch,
):
    def truncated(_):
        raw = public_output(HEALTH)
        raw["truncated"] = True
        return raw

    monkeypatch.setattr(
        inv.incident_tools,
        HEALTH,
        truncated,
    )

    model = ScriptedModel(
        call(HEALTH),
        submit("overlap_collection"),
    )

    result = run(
        inv.investigate(model, Path("real_overlap"))
    )

    assert result.status == "insufficient_evidence"
    assert result.diagnosis is None

    observation = result.evidence["observations"][0]

    assert observation["truncated"] is True
    assert observation["complete"] is False
    assert "counts" not in observation


def test_duplicate_tool_call_is_not_executed_twice(tools):
    model = ScriptedModel(
        call(HEALTH),
        json.dumps({
            "tool": HEALTH,
            "action": "call_tool",
        }),
        call(SKIPS),
        call(SETS),
        submit("overlap_collection"),
    )

    result = run(
        inv.investigate(model, Path("real_overlap"))
    )

    assert result.status == "diagnosed"
    assert result.turns == 5
    assert result.tool_calls == 3

    assert [name for _, name in tools].count(HEALTH) == 1

    assert result.action_log[1] == {
        "action": "call_tool",
        "tool": HEALTH,
        "outcome": "duplicate",
    }

    state = json.loads(model.messages[2][-1]["content"])
    assert state["feedback"] == "duplicate_tool_call"
    assert len(result.evidence["observations"]) == 3


def test_duplicate_cache_is_investigation_local(tools):
    for scenario in ("real_overlap", "upstream_gap"):
        result = run(
            inv.investigate(
                ScriptedModel(call(HEALTH), stop()),
                Path(scenario),
            )
        )

        assert result.tool_calls == 1

    assert len(tools) == 2
    assert tools[0][0] != tools[1][0]


def test_invalid_json_second_failure_is_terminal(tools):
    model = ScriptedModel(
        "not json",
        '{"action":',
        call(HEALTH),
    )

    result = run(
        inv.investigate(model, Path("real_overlap"))
    )

    assert result.status == "protocol_failed"
    assert result.turns == 2
    assert result.tool_calls == 0
    assert not tools

    assert result.action_log[0]["outcome"] == (
        "correction_requested"
    )
    assert result.action_log[1]["outcome"] == "protocol_failed"


def test_invalid_json_one_correction_can_recover(tools):
    model = ScriptedModel(
        "invalid",
        call(HEALTH),
        call(SKIPS),
        call(SETS),
        submit("overlap_collection"),
    )

    result = run(
        inv.investigate(model, Path("real_overlap"))
    )

    assert result.status == "diagnosed"
    assert result.turns == 5
    assert result.tool_calls == 3

    feedback = json.loads(
        model.messages[1][-1]["content"]
    )["feedback"]

    assert "Invalid JSON" in feedback


def test_correction_budget_does_not_reset(tools):
    model = ScriptedModel(
        "invalid",
        call(HEALTH),
        "invalid again",
        stop(),
    )

    result = run(
        inv.investigate(model, Path("real_overlap"))
    )

    assert result.status == "protocol_failed"
    assert result.turns == 3
    assert result.tool_calls == 1


@pytest.mark.parametrize(
    "bad_action",
    [
        "[]",
        "null",
        "true",
        "NaN",
        '```json\n{"action":"request_stop"}\n```',
        '{"action":"request_stop","action":"no_tool_needed"}',
        '{"action":"execute_patch"}',
        '{"action":"replay_production"}',
        '{"action":"call_tool","tool":"verify_recovery"}',
        '{"action":"call_tool","tool":"__dict__"}',
        '{"action":"request_stop","reason":"unexpected"}',
        '{"action":"submit_diagnosis","diagnosis":"unknown"}',
        json.dumps({
            "action": "call_tool",
            "tool": HEALTH,
            "arguments": {"fixture_dir": "/tmp/other"},
        }),
        json.dumps({
            "action": "call_tool",
            "tool": HEALTH,
            "arguments": {"diagnosis_frozen": True},
        }),
        json.dumps({
            "action": "call_tool",
            "tool": HEALTH,
            "arguments": [],
        }),
        json.dumps({
            "action": "call_tool",
            "tool": HEALTH,
            "patch": "forbidden",
        }),
        "x" * (inv.MAX_ACTION_CHARS + 1),
    ],
)
def test_invalid_actions_never_execute(tools, bad_action):
    model = ScriptedModel(bad_action, bad_action)

    result = run(
        inv.investigate(model, Path("real_overlap"))
    )

    assert result.status == "protocol_failed"
    assert result.tool_calls == 0
    assert not tools


def test_recovery_never_called_after_diagnosis(tools):
    model = ScriptedModel(
        call(HEALTH),
        call(SKIPS),
        call(SETS),
        submit("overlap_collection"),
        call("verify_recovery"),
    )

    result = run(
        inv.investigate(model, Path("real_overlap"))
    )

    assert result.status == "diagnosed"
    assert result.turns == 4
    assert len(model.actions) == 1
    assert all(name != "verify_recovery" for _, name in tools)


@pytest.mark.parametrize("kind", ["request_stop", "no_tool_needed"])
def test_explicit_stop_without_diagnosis(tools, kind):
    model = ScriptedModel(json.dumps({"action": kind}))

    result = run(
        inv.investigate(model, Path("real_overlap"))
    )

    assert result.status == "insufficient_evidence"
    assert result.diagnosis is None
    assert result.turns == 1
    assert not tools


def test_model_failure_is_terminal_and_sanitized(tools):
    model = ScriptedModel(
        RuntimeError(f"{CANARY} {PRIVATE_PATH}")
    )

    result = run(
        inv.investigate(model, Path("real_overlap"))
    )

    assert result.status == "model_failed"
    assert result.diagnosis is None
    assert result.turns == 1
    assert result.tool_calls == 0
    assert_private_data_absent(asdict(result))


def test_tool_failure_is_terminal_and_sanitized(
    tools,
    monkeypatch,
):
    def broken(_):
        raise RuntimeError(f"{CANARY} {PRIVATE_PATH}")

    monkeypatch.setattr(inv.incident_tools, HEALTH, broken)

    result = run(
        inv.investigate(
            ScriptedModel(call(HEALTH)),
            Path("real_overlap"),
        )
    )

    assert result.status == "tool_failed"
    assert result.tool_calls == 1
    assert result.turns == 1
    assert result.action_log[-1]["outcome"] == "tool_failed"
    assert_private_data_absent(asdict(result))


@pytest.mark.parametrize(
    "response",
    [
        None,
        [],
        {"tool": "unknown"},
        {"tool": SETS, "complete": True},
    ],
)
def test_malformed_tool_envelope_is_tool_failure(
    tools,
    monkeypatch,
    response,
):
    monkeypatch.setattr(
        inv.incident_tools,
        HEALTH,
        lambda _: response,
    )

    result = run(
        inv.investigate(
            ScriptedModel(call(HEALTH)),
            Path("real_overlap"),
        )
    )

    assert result.status == "tool_failed"
    assert result.diagnosis is None


def test_expired_deadline_prevents_model_and_tool_calls(tools):
    model = ScriptedModel(call(HEALTH))

    result = run(
        inv.investigate(
            model,
            Path("real_overlap"),
            deadline=inv.Deadline(time.monotonic() - 1),
        )
    )

    assert result.status == "budget_exhausted"
    assert result.turns == 0
    assert result.tool_calls == 0
    assert not model.messages
    assert not tools


@pytest.mark.parametrize(
    "seconds",
    [0, -1, float("inf"), float("nan")],
)
def test_invalid_deadline_budget(tools, seconds):
    model = ScriptedModel(stop())

    result = run(
        inv.investigate(
            model,
            Path("real_overlap"),
            settings=SimpleNamespace(deadline_seconds=seconds),
        )
    )

    assert result.status == "budget_exhausted"
    assert result.turns == 0
    assert not model.messages


def test_settings_deadline_is_forwarded_to_model(tools):
    model = ScriptedModel(call(HEALTH), stop())

    result = run(
        inv.investigate(
            model,
            Path("real_overlap"),
            settings=SimpleNamespace(deadline_seconds=7.5),
        )
    )

    assert result.status == "insufficient_evidence"
    assert len(model.timeouts) == 2
    assert 0 < model.timeouts[1] <= model.timeouts[0] <= 7.5


def test_default_deadline_is_120_seconds(tools):
    model = ScriptedModel(stop())

    result = run(
        inv.investigate(model, Path("real_overlap"))
    )

    assert result.status == "insufficient_evidence"
    assert inv.DEFAULT_DEADLINE_SECONDS == 120.0
    assert 0 < model.timeouts[0] <= 120


def test_model_deadline_timeout(tools):
    class SlowModel:
        async def complete(self, messages, *, timeout):
            await asyncio.sleep(1)
            return FakeCompletion(stop())

    result = run(
        inv.investigate(
            SlowModel(),
            Path("real_overlap"),
            settings=SimpleNamespace(deadline_seconds=0.02),
        )
    )

    assert result.status == "budget_exhausted"
    assert result.turns == 1
    assert result.tool_calls == 0


def test_tool_deadline_timeout(tools, monkeypatch):
    def slow(_):
        time.sleep(0.08)
        return public_output(HEALTH)

    monkeypatch.setattr(inv.incident_tools, HEALTH, slow)

    result = run(
        inv.investigate(
            ScriptedModel(call(HEALTH)),
            Path("real_overlap"),
            settings=SimpleNamespace(deadline_seconds=0.02),
        )
    )

    assert result.status == "budget_exhausted"
    assert result.tool_calls == 1


def test_eight_turn_hard_limit(tools):
    model = ScriptedModel(
        *([call(HEALTH)] * 9),
        submit("overlap_collection"),
    )

    result = run(
        inv.investigate(model, Path("real_overlap"))
    )

    assert inv.MAX_TURNS == 8
    assert result.status == "budget_exhausted"
    assert result.turns == 8
    assert len(model.messages) == 8
    assert result.tool_calls == 1
    assert len(tools) == 1

    duplicates = [
        item
        for item in result.action_log
        if item.get("outcome") == "duplicate"
    ]

    assert len(duplicates) == 7


def test_eighth_turn_can_submit_valid_diagnosis(tools):
    model = ScriptedModel(
        call(HEALTH),
        call(HEALTH),
        call(SKIPS),
        call(SKIPS),
        call(SETS),
        call(SETS),
        call(HEALTH),
        submit("overlap_collection"),
    )

    result = run(
        inv.investigate(model, Path("real_overlap"))
    )

    assert result.status == "diagnosed"
    assert result.turns == 8
    assert result.tool_calls == 3


def test_eight_tool_call_guard_is_independent_of_turn_limit(
    tools,
):
    assert inv.MAX_TOOL_CALLS == 8

    scheduler = inv._Scheduler(
        Path("real_overlap"),
        inv.Deadline.start(120),
    )

    scheduler.tool_calls = inv.MAX_TOOL_CALLS - 1

    assert run(scheduler.call(HEALTH)) == "evidence_updated"
    assert scheduler.tool_calls == 8

    with pytest.raises(inv.BudgetExhausted):
        run(scheduler.call(SKIPS))

    assert scheduler.tool_calls == 8
    assert len(tools) == 1


def test_tool_budget_terminal_status(tools, monkeypatch):
    monkeypatch.setattr(inv, "MAX_TOOL_CALLS", 2)

    model = ScriptedModel(
        call(HEALTH),
        call(SKIPS),
        call(SETS),
        submit("overlap_collection"),
    )

    result = run(
        inv.investigate(model, Path("real_overlap"))
    )

    assert result.status == "budget_exhausted"
    assert result.tool_calls == 2
    assert result.turns == 3
    assert len(tools) == 2


def test_all_public_tools_are_deduplicated(tools):
    model = ScriptedModel(
        *(call(tool) for tool in PUBLIC_TOOLS),
        *(call(tool) for tool in PUBLIC_TOOLS),
    )

    result = run(
        inv.investigate(model, Path("real_overlap"))
    )

    assert result.status == "budget_exhausted"
    assert result.turns == 8
    assert result.tool_calls == 4
    assert len(tools) == 4
    assert len(result.evidence["observations"]) == 4


def test_ledger_deduplicates_identical_observations():
    ledger = EvidenceLedger()
    raw = public_output(HEALTH)

    first = ledger.merge(HEALTH, raw)
    second = ledger.merge(HEALTH, deepcopy(raw))

    assert first == second == "E01"
    assert len(ledger) == 1
    assert not ledger.incomplete


def test_ledger_conflicting_observations_block_diagnosis():
    ledger = EvidenceLedger()

    ledger.merge(HEALTH, public_output(HEALTH))
    ledger.merge(SKIPS, public_output(SKIPS))
    ledger.merge(SETS, public_output(SETS))

    assert ledger.supported_diagnosis() == "overlap_collection"

    changed = public_output(HEALTH)
    changed["counts"]["overlap"] = 0

    ledger.merge(HEALTH, changed)

    assert ledger.incomplete
    assert ledger.supported_diagnosis() is None
    assert "conflicting_evidence" in ledger.snapshot()[
        "limitations"
    ]


def test_cross_tool_count_conflict_blocks_diagnosis():
    ledger = EvidenceLedger()

    ledger.merge(HEALTH, public_output(HEALTH))

    raw = public_output(SKIPS)
    raw["counts"]["requested"] = 9999

    ledger.merge(SKIPS, raw)
    ledger.merge(SETS, public_output(SETS))

    assert ledger.incomplete
    assert ledger.supported_diagnosis() is None


def test_ledger_snapshot_is_not_mutable_state():
    ledger = EvidenceLedger()

    raw = public_output(HEALTH)
    ledger.merge(HEALTH, raw)

    raw["counts"]["output"] = 0

    snapshot = ledger.snapshot()
    snapshot["observations"][0]["counts"]["output"] = 1

    assert ledger.snapshot()["observations"][0]["counts"][
        "output"
    ] == 2565


def test_ledger_rejects_unknown_source():
    ledger = EvidenceLedger()

    with pytest.raises(ValueError):
        ledger.merge("verify_recovery", {})

    assert len(ledger) == 0


def test_ledger_rejects_untrusted_count_types():
    ledger = EvidenceLedger()
    raw = public_output(HEALTH)

    raw["counts"]["requested"] = True
    raw["counts"]["output"] = "2565"
    raw["counts"]["overlap"] = -1
    raw["counts"]["shortfall"] = 10**100

    ledger.merge(HEALTH, raw)

    counts = ledger.snapshot()["observations"][0]["counts"]

    assert "requested" not in counts
    assert "output" not in counts
    assert "overlap" not in counts
    assert "shortfall" not in counts
    assert ledger.supported_diagnosis() is None


def test_ledger_is_bounded_and_does_not_retain_raw_evidence():
    ledger = EvidenceLedger()

    for tool in PUBLIC_TOOLS:
        raw = public_output(tool)
        raw["raw_log"] = CANARY * 10000
        raw["limitations"].extend(
            [f"{PRIVATE_PATH}-{i}" for i in range(1000)]
        )
        raw["counts"][CANARY] = 100
        raw["counts"]["secret"] = PRIVATE_ANSWER

        ledger.merge(tool, raw)

    snapshot = ledger.snapshot()

    assert len(snapshot["observations"]) == 4
    assert len(snapshot["limitations"]) <= 8
    assert len(json.dumps(snapshot)) < 8192
    assert_private_data_absent(snapshot)

    for item in snapshot["observations"]:
        assert "raw_log" not in item
        assert "sample" not in json.dumps(item)
        assert "path" not in item
        assert len(item["limitations"]) <= 8


def test_sealed_and_canary_never_enter_prompt_log_or_result(
    tools,
    monkeypatch,
):
    def contaminated_health(_):
        raw = public_output(HEALTH)

        raw["limitations"].extend([
            CANARY,
            PRIVATE_ANSWER,
            PRIVATE_PATH,
        ])

        raw["prompt"] = CANARY
        raw["log"] = PRIVATE_ANSWER
        raw["counts"]["unknown"] = CANARY
        raw["coverage"]["unknown"] = PRIVATE_PATH

        return raw

    monkeypatch.setattr(
        inv.incident_tools,
        HEALTH,
        contaminated_health,
    )

    model = AdaptiveModel()

    result = run(
        inv.investigate(
            model,
            Path("/private") / CANARY / "real_overlap",
        )
    )

    assert result.status == "diagnosed"

    assert_private_data_absent(model.messages)
    assert_private_data_absent(result.action_log)
    assert_private_data_absent(asdict(result))

    for messages in model.messages:
        assert len(messages) == 2
        assert messages[0]["role"] == "system"
        assert messages[1]["role"] == "user"

        system = messages[0]["content"]

        assert "real_overlap" not in system
        assert "upstream_gap" not in system
        assert "missing_manifest" not in system
        assert "overlap_collection" not in system
        assert "upstream_collection_gap" not in system
        assert "verify_recovery" not in system


def test_invalid_model_output_is_not_echoed_or_retained(tools):
    model = ScriptedModel(
        f"{CANARY} {PRIVATE_ANSWER} {PRIVATE_PATH}",
        stop(),
    )

    result = run(
        inv.investigate(model, Path("real_overlap"))
    )

    assert result.status == "insufficient_evidence"
    assert_private_data_absent(model.messages)
    assert_private_data_absent(result.action_log)
    assert_private_data_absent(asdict(result))


@pytest.mark.parametrize(
    "scenario",
    ["real_overlap", "upstream_gap"],
)
def test_fixed_order_collects_public_evidence_without_model(
    tools,
    scenario,
):
    result = run(inv.fixed_order(Path(scenario)))

    assert result.status == "collected"
    assert result.tool_calls == 4
    assert tool_path(result) == list(PUBLIC_TOOLS)
    assert [tool for _, tool in tools] == list(PUBLIC_TOOLS)

    assert len(result.evidence["observations"]) == 4
    assert not hasattr(result, "diagnosis")
    assert not hasattr(result, "turns")

    assert_private_data_absent(asdict(result))


def test_fixed_order_missing_manifest_is_incomplete(tools):
    result = run(inv.fixed_order(Path("missing_manifest")))

    assert result.status == "insufficient_evidence"
    assert result.tool_calls == 4
    assert result.evidence["incomplete"] is True
    assert tool_path(result) == list(PUBLIC_TOOLS)
    assert_private_data_absent(asdict(result))


def test_fixed_order_tool_failure(tools, monkeypatch):
    def broken(_):
        raise RuntimeError(CANARY)

    monkeypatch.setattr(
        inv.incident_tools,
        MANIFESTS,
        broken,
    )

    result = run(inv.fixed_order(Path("real_overlap")))

    assert result.status == "tool_failed"
    assert result.tool_calls == 2
    assert_private_data_absent(asdict(result))


def test_fixed_order_expired_budget(tools):
    result = run(
        inv.fixed_order(
            Path("real_overlap"),
            deadline=inv.Deadline(time.monotonic() - 1),
        )
    )

    assert result.status == "budget_exhausted"
    assert result.tool_calls == 0
    assert not tools


def test_fixed_and_dynamic_share_evidence_projection(tools):
    dynamic = run(
        inv.investigate(AdaptiveModel(), Path("real_overlap"))
    )

    fixed = run(inv.fixed_order(Path("real_overlap")))

    fixed_by_tool = {
        item["tool"]: item
        for item in fixed.evidence["observations"]
    }

    for observation in dynamic.evidence["observations"]:
        assert observation == fixed_by_tool[observation["tool"]]

    assert dynamic.tool_calls < fixed.tool_calls


def test_runbook_suffix_only_in_runbook_mode(tools):
    naive_model = ScriptedModel(stop())
    run(inv.investigate(naive_model, Path("real_overlap")))
    naive_system = naive_model.messages[0][0]["content"]
    assert "Valid diagnosis values" not in naive_system

    rb_model = ScriptedModel(stop())
    run(inv.investigate(rb_model, Path("real_overlap"), runbook=True))
    rb_system = rb_model.messages[0][0]["content"]
    assert "Valid diagnosis values" in rb_system
    assert "real_overlap" not in rb_system
