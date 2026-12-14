from __future__ import annotations

from copy import deepcopy
from typing import Any


HEALTH = "inspect_snapshot_health"
MANIFESTS = "compare_manifests"
SKIPS = "inspect_skip_reasons"
SETS = "compare_symbol_sets"

PUBLIC_TOOLS = (HEALTH, MANIFESTS, SKIPS, SETS)

MAX_COUNT = 10**12
MAX_LIMITATIONS = 8

COUNT_FIELDS = (
    "requested",
    "output",
    "shortfall",
    "snapshot_universe",
    "collection_available",
    "collection_missing",
    "overlap",
    "no_data",
    "universe_delta",
)

COVERAGE_FIELDS = (
    "requested",
    "collection_accounted",
    "collection_available",
)

SKIP_FIELDS = (
    "already_processed",
    "no_data",
    "collection_missing",
)

MANIFEST_FIELDS = (
    "available_not_output",
    "output_not_available",
    "collection_missing",
    "requested_not_in_snapshot_universe",
    "prior_processed_in_universe",
)

SET_FIELDS = (
    "requested_not_output",
    "output_not_requested",
    "overlap",
    "universe_delta",
    "collection_missing",
    "no_data",
    "unexplained",
)

RECONCILIATION_FIELDS = (
    "output",
    "overlap",
    "universe_delta",
    "collection_missing",
    "no_data",
    "accounted_requested",
    "requested",
)

PUBLIC_LIMITATIONS = {
    "Synthetic evidence only.": "synthetic_evidence",
    (
        "Filed dates are unavailable; point-in-time validity "
        "is not established."
    ): "pit_unverified",
    "No backtest validity is asserted.": "backtest_unverified",
    "Missing or invalid evidence cannot exclude any cause.": (
        "cannot_exclude_causes"
    ),
    "No diagnosis or recovery conclusion is supported.": (
        "conclusions_unsupported"
    ),
}


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _counts(
    source: Any,
    fields: tuple[str, ...],
    *,
    nested: bool = False,
) -> dict[str, int]:
    source = _mapping(source)
    result = {}

    for field in fields:
        value = source.get(field)
        if nested:
            value = _mapping(value).get("count")

        if type(value) is int and 0 <= value <= MAX_COUNT:
            result[field] = value

    return result


def _limitations(raw: dict[str, Any]) -> list[str]:
    values = raw.get("limitations")
    result = set()

    if isinstance(values, (list, tuple)):
        for value in values[:32]:
            if not isinstance(value, str):
                continue

            if value.startswith("missing:"):
                result.add("missing_evidence")
            elif value in PUBLIC_LIMITATIONS:
                result.add(PUBLIC_LIMITATIONS[value])
            else:
                result.add("other_limitation")

    if raw.get("truncated") is not False:
        result.add("truncated_or_unknown")

    if (
        raw.get("complete") is not True
        or raw.get("evidence_complete") is not True
        or raw.get("status") != "complete"
    ):
        result.add("incomplete_evidence")

    return sorted(result)[:MAX_LIMITATIONS]


class EvidenceLedger:
    """Bounded, allowlisted public evidence for one investigation."""

    def __init__(self) -> None:
        self._observations: dict[str, dict[str, Any]] = {}
        self._limitations: set[str] = set()
        self._incomplete = False
        self._conflict = False

    @property
    def incomplete(self) -> bool:
        return self._incomplete or self._conflict

    @property
    def evidence_ids(self) -> tuple[str, ...]:
        return tuple(
            item["id"] for item in self._observations.values()
        )

    def __len__(self) -> int:
        return len(self._observations)

    def merge(self, tool: str, raw: dict[str, Any]) -> str:
        if tool not in PUBLIC_TOOLS:
            raise ValueError("unsupported evidence source")

        if not isinstance(raw, dict) or raw.get("tool") != tool:
            raise ValueError("invalid tool response")

        limitations = _limitations(raw)
        complete = (
            raw.get("complete") is True
            and raw.get("evidence_complete") is True
            and raw.get("status") == "complete"
            and raw.get("truncated") is False
            and "missing_evidence" not in limitations
            and "conclusions_unsupported" not in limitations
            and "cannot_exclude_causes" not in limitations
        )

        observation: dict[str, Any] = {
            "id": f"E{PUBLIC_TOOLS.index(tool) + 1:02d}",
            "tool": tool,
            "complete": complete,
            "truncated": raw.get("truncated") is not False,
            "limitations": limitations,
        }

        self._limitations.update(limitations)

        if not complete:
            self._incomplete = True
        else:
            observation["counts"] = _counts(
                raw.get("counts"), COUNT_FIELDS
            )

            if tool == HEALTH:
                observation["coverage"] = _counts(
                    raw.get("coverage"), COVERAGE_FIELDS
                )

            elif tool == SKIPS:
                observation["skip_counts"] = _counts(
                    raw.get("skip_counts"), SKIP_FIELDS
                )

            elif tool == MANIFESTS:
                observation["differences"] = _counts(
                    raw.get("differences"),
                    MANIFEST_FIELDS,
                    nested=True,
                )

            elif tool == SETS:
                observation["differences"] = _counts(
                    raw.get("differences"),
                    SET_FIELDS,
                    nested=True,
                )

                source = _mapping(raw.get("reconciliation"))
                reconciliation: dict[str, Any] = _counts(
                    source, RECONCILIATION_FIELDS
                )

                for field in ("balanced", "disjoint_partition"):
                    value = source.get(field)
                    if type(value) is bool:
                        reconciliation[field] = value

                observation["reconciliation"] = reconciliation

        previous = self._observations.get(tool)

        if previous is not None:
            if previous != observation:
                self._conflict = True
                self._limitations.add("conflicting_evidence")
            return previous["id"]

        if complete:
            counts = observation["counts"]

            for existing in self._observations.values():
                other = existing.get("counts", {})

                if any(
                    counts[key] != other[key]
                    for key in counts.keys() & other.keys()
                ):
                    self._conflict = True
                    self._limitations.add("conflicting_evidence")

        self._observations[tool] = observation
        return observation["id"]

    def snapshot(self) -> dict[str, Any]:
        return {
            "observations": deepcopy(
                list(self._observations.values())
            ),
            "limitations": sorted(self._limitations)[
                :MAX_LIMITATIONS
            ],
            "incomplete": self.incomplete,
        }

    def _get(self, tool: str, field: str) -> dict[str, Any]:
        return self._observations.get(tool, {}).get(field, {})

    def supported_diagnosis(self) -> str | None:
        """Require independent public observations, never counts alone."""

        if self.incomplete or HEALTH not in self._observations:
            return None

        counts = self._get(HEALTH, "counts")
        coverage = self._get(HEALTH, "coverage")

        required = {
            "requested",
            "output",
            "shortfall",
            "overlap",
            "collection_missing",
            "universe_delta",
            "no_data",
        }

        if not required.issubset(counts):
            return None

        requested = counts["requested"]
        output = counts["output"]
        shortfall = counts["shortfall"]
        overlap = counts["overlap"]
        missing = counts["collection_missing"]
        delta = counts["universe_delta"]
        no_data = counts["no_data"]

        if (
            requested <= 0
            or shortfall <= 0
            or requested - output != shortfall
            or coverage.get("requested") != requested
        ):
            return None

        accounted = coverage.get("collection_accounted")

        if accounted is None or accounted + missing != requested:
            return None

        if shortfall != overlap + delta + missing + no_data:
            return None

        skips = self._get(SKIPS, "skip_counts")
        manifests = self._get(MANIFESTS, "differences")
        differences = self._get(SETS, "differences")
        reconciliation = self._get(SETS, "reconciliation")

        if SKIPS in self._observations and (
            skips.get("already_processed") != overlap
            or skips.get("collection_missing") != missing
            or skips.get("no_data") != no_data
        ):
            return None

        if MANIFESTS in self._observations and (
            manifests.get("collection_missing") != missing
            or manifests.get("prior_processed_in_universe") != overlap
            or manifests.get(
                "requested_not_in_snapshot_universe"
            ) != delta
        ):
            return None

        if SETS in self._observations:
            if (
                reconciliation.get("balanced") is not True
                or reconciliation.get("disjoint_partition") is not True
                or reconciliation.get("requested") != requested
                or reconciliation.get("accounted_requested") != requested
                or reconciliation.get("output") != output
                or reconciliation.get("overlap") != overlap
                or reconciliation.get("universe_delta") != delta
                or reconciliation.get("collection_missing") != missing
                or reconciliation.get("no_data") != no_data
                or differences.get("overlap") != overlap
                or differences.get("universe_delta") != delta
                or differences.get("collection_missing") != missing
                or differences.get("no_data") != no_data
                or differences.get("unexplained") != 0
                or differences.get("requested_not_output") != shortfall
                or differences.get("output_not_requested") != 0
            ):
                return None

        if (
            SKIPS in self._observations
            and SETS in self._observations
            and overlap > 0
            and delta == 4
            and missing == 0
            and accounted == requested
            and skips.get("already_processed") == overlap
            and reconciliation.get("balanced") is True
        ):
            return "overlap_collection"

        if (
            MANIFESTS in self._observations
            and overlap == 0
            and missing > 0
            and accounted < requested
            and requested - accounted == missing
            and manifests.get("collection_missing") == missing
            and manifests.get("prior_processed_in_universe") == 0
        ):
            return "upstream_collection_gap"

        return None

    def supports(self, diagnosis: str) -> bool:
        return (
            isinstance(diagnosis, str)
            and diagnosis == self.supported_diagnosis()
        )
