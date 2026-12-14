"""Build deterministic synthetic incident fixtures. No external data required."""

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SCENARIOS = ("real_overlap", "upstream_gap", "missing_manifest")

AS_OF = "2025-01-15T16:00:00Z"
RECOVERY_AS_OF = "2025-01-16T16:00:00Z"


def _write(directory, name, data):
    path = directory / name
    if path.is_symlink():
        raise ValueError("Refusing symlink destination")
    path.write_text(
        json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )


def _symbols(start, count):
    return [f"S{i:05d}" for i in range(start, start + count)]


def _metadata(scenario, as_of=AS_OF):
    return {
        "schema_version": 1,
        "scenario": scenario,
        "synthetic": True,
        "as_of": as_of,
        "filed": None,
        "pit_validated": False,
        "truncated": False,
    }


def build_fixture(root, scenario):
    if scenario not in SCENARIOS:
        raise ValueError("Unknown scenario")

    directory = Path(root) / scenario
    if directory.is_symlink():
        raise ValueError("Refusing symlink directory")
    directory.mkdir(parents=True, exist_ok=True)

    baseline = _symbols(1, 2565)
    overlap = _symbols(2566, 1136)
    delta = _symbols(3702, 4)
    no_data = _symbols(3706, 17)

    requested = baseline + overlap + delta + no_data
    recovered = baseline + overlap + delta

    assert len(set(requested)) == 3722
    assert len(set(recovered)) == 3705
    assert len(baseline) + len(overlap) == 3701
    assert set(requested) - set(recovered) == set(no_data)

    upstream = scenario == "upstream_gap"
    missing = scenario == "missing_manifest"

    available = baseline if upstream else recovered
    collection_missing = overlap + delta if upstream else []
    prior_processed = [] if upstream else overlap
    snapshot_universe = (
        requested if upstream else baseline + overlap + no_data
    )

    meta = _metadata(scenario)

    _write(
        directory,
        "incident.json",
        {
            **meta,
            "incident_id": f"synthetic-{scenario}-001",
            "requested_count": len(requested),
            "observed_output_count": len(baseline),
            "description": "Synthetic snapshot output shortfall.",
            "temporal_note": (
                "Synthetic observation timestamps only. "
                "No actual filing dates or backtest validity are asserted."
            ),
        },
    )

    _write(
        directory,
        "symbols.json",
        {
            **meta,
            "requested_count": len(requested),
            "requested": requested,
        },
    )

    _write(
        directory,
        "collection_manifest.json",
        {
            **meta,
            "requested_count": len(requested),
            "available_count": len(available),
            "no_data_count": len(no_data),
            "missing_count": len(collection_missing),
            "available": available,
            "no_data": no_data,
            "missing": collection_missing,
        },
    )

    snapshot_path = directory / "snapshot_manifest.json"
    if missing:
        if snapshot_path.exists() or snapshot_path.is_symlink():
            snapshot_path.unlink()
    else:
        _write(
            directory,
            "snapshot_manifest.json",
            {
                **meta,
                "input_universe_count": len(snapshot_universe),
                "input_universe": snapshot_universe,
                "output_count": len(baseline),
                "output": baseline,
                "prior_processed_count": len(prior_processed),
                "prior_processed": prior_processed,
                "skips": {
                    "already_processed": prior_processed,
                    "no_data": no_data,
                    "collection_missing": collection_missing,
                },
                "skip_counts": {
                    "already_processed": len(prior_processed),
                    "no_data": len(no_data),
                    "collection_missing": len(collection_missing),
                },
            },
        )

    expected = {
        **meta,
        "evidence_complete": not missing,
        "requested": 3722,
        "observed_output": 2565,
        "root_cause": (
            None
            if missing
            else "upstream_coverage_gap"
            if upstream
            else "snapshot_overlap"
        ),
        "overlap": None if missing else len(prior_processed),
        "no_data": 17,
        "universe_delta": None if missing else (0 if upstream else 4),
        "collection_missing": len(collection_missing),
        "recovery_output": None if missing else 3705,
    }
    _write(directory, "expected.sealed.json", expected)

    # The observation is raw post-incident evidence, not an answer key.
    # Only verify_recovery(diagnosis_frozen=True) may consume it.
    observation_path = directory / "recovery_observation.json"
    sealed_path = directory / "recovery.sealed.json"

    if missing:
        for path in (observation_path, sealed_path):
            if path.exists() or path.is_symlink():
                path.unlink()
    else:
        recovery_meta = _metadata(scenario, RECOVERY_AS_OF)
        _write(
            directory,
            "recovery_observation.json",
            {
                **recovery_meta,
                "output_count": len(recovered),
                "output": recovered,
            },
        )
        _write(
            directory,
            "recovery.sealed.json",
            {
                **recovery_meta,
                "expected_output": len(recovered),
                "expected_symbols": recovered,
                "expected_added": overlap + delta,
                "expected_removed": [],
                "expected_no_data": no_data,
                "expected_overlap_added": 0 if upstream else len(overlap),
                "expected_universe_delta_added": 0 if upstream else len(delta),
                "expected_collection_missing_added": (
                    len(collection_missing) if upstream else 0
                ),
            },
        )

    return directory


def build_all(root=ROOT):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    return {name: build_fixture(root, name) for name in SCENARIOS}


if __name__ == "__main__":
    build_all()
