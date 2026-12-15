"""Read-only, deterministic evidence tools for synthetic incident fixtures."""

import json
import os
import re
import stat
from datetime import datetime
from pathlib import Path

from agent.tool_telemetry import trace_tool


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


_O_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_O_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_O_BINARY = getattr(os, "O_BINARY", 0)

# Windows offers neither dir_fd nor O_NOFOLLOW. Evidence opening falls back
# to lstat + post-open fstat checks there; POSIX keeps the dir_fd path.
_SUPPORTS_DIR_FD = os.open in os.supports_dir_fd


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
        if _SUPPORTS_DIR_FD:
            directory_fd = os.open(
                directory,
                os.O_RDONLY | _O_DIRECTORY | _O_NOFOLLOW | _O_BINARY,
            )
            file_fd = os.open(
                filename,
                os.O_RDONLY | _O_NOFOLLOW | _O_NONBLOCK | _O_BINARY,
                dir_fd=directory_fd,
            )
        else:
            # Windows fallback: refuse symlinked evidence up front, then rely
            # on the post-open fstat checks below (regular file, one link).
            target = directory / filename
            if target.is_symlink():
                # Same outcome as POSIX O_NOFOLLOW: unreadable evidence,
                # reported as incomplete rather than leaking the target.
                raise OSError("symlinked evidence is not readable")

            file_fd = os.open(target, os.O_RDONLY | _O_BINARY)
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


@trace_tool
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


@trace_tool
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


@trace_tool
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


@trace_tool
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


@trace_tool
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
