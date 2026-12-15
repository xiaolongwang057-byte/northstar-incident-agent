"""Deterministic synthetic incident evidence and isolation tests."""

import importlib.util
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent import incident_tools as tools


_PROJECT_ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "_synthetic_incident_fixture_builder",
    _PROJECT_ROOT / "fixtures" / "build_fixtures.py",
)
_BUILDER = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_BUILDER)

_PUBLIC_TOOLS = (
    tools.inspect_snapshot_health,
    tools.compare_manifests,
    tools.inspect_skip_reasons,
    tools.compare_symbol_sets,
)


def _symlinks_allowed():
    """Windows needs SeCreateSymbolicLinkPrivilege (or Developer Mode)."""
    if os.name != "nt":
        return True

    probe = Path(tempfile.mkdtemp())
    try:
        (probe / "probe_link").symlink_to(
            probe / "probe_target", target_is_directory=True
        )
        return True
    except OSError:
        return False
    finally:
        shutil.rmtree(probe, ignore_errors=True)


_SYMLINKS_ALLOWED = _symlinks_allowed()


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path, data):
    path.write_text(
        json.dumps(data, sort_keys=True),
        encoding="utf-8",
    )


class IncidentToolsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.workspace = Path(temporary.name)
        self.root = self.workspace / "fixtures"
        self.directories = _BUILDER.build_all(self.root)

        fixture_root = patch.object(tools, "_FIXTURE_ROOT", self.root)
        fixture_root.start()
        self.addCleanup(fixture_root.stop)

        self.real = self.directories["real_overlap"]
        self.upstream = self.directories["upstream_gap"]
        self.missing = self.directories["missing_manifest"]

    def test_fixture_generation_is_deterministic(self):
        def contents():
            return {
                str(path.relative_to(self.root)): path.read_bytes()
                for path in self.root.rglob("*.json")
            }

        before = contents()
        _BUILDER.build_all(self.root)
        self.assertEqual(before, contents())

    def test_fixture_inventory(self):
        for scenario, directory in self.directories.items():
            with self.subTest(scenario=scenario):
                for name in (
                    "incident.json",
                    "collection_manifest.json",
                    "symbols.json",
                    "expected.sealed.json",
                ):
                    self.assertTrue((directory / name).is_file())

                available = scenario != "missing_manifest"
                for name in (
                    "snapshot_manifest.json",
                    "recovery.sealed.json",
                    "recovery_observation.json",
                ):
                    self.assertEqual(
                        (directory / name).is_file(),
                        available,
                    )

    def test_synthetic_symbols_only(self):
        expected = [f"S{i:05d}" for i in range(1, 3723)]
        for directory in self.directories.values():
            symbols = _read(directory / "symbols.json")
            self.assertEqual(symbols["requested"], expected)
            self.assertEqual(len(set(symbols["requested"])), 3722)

    def test_three_scenarios_evidence_completeness(self):
        for name, directory in self.directories.items():
            expected = _read(directory / "expected.sealed.json")
            for tool in _PUBLIC_TOOLS:
                with self.subTest(scenario=name, tool=tool.__name__):
                    result = tool(directory)
                    self.assertEqual(
                        result["complete"],
                        expected["evidence_complete"],
                    )
                    self.assertEqual(
                        result["evidence_complete"],
                        expected["evidence_complete"],
                    )
                    self.assertEqual(
                        result["status"],
                        (
                            "complete"
                            if expected["evidence_complete"]
                            else "incomplete"
                        ),
                    )
                    self.assertTrue(result["limitations"])
                    self.assertNotIn("root_cause", result)

    def test_initial_observations_are_identical(self):
        real = tools.inspect_snapshot_health(self.real)
        upstream = tools.inspect_snapshot_health(self.upstream)

        for result in (real, upstream):
            self.assertTrue(result["complete"])
            self.assertEqual(result["counts"]["requested"], 3722)
            self.assertEqual(result["counts"]["output"], 2565)
            self.assertEqual(result["counts"]["shortfall"], 1157)
            self.assertEqual(result["output_shortfall"], 1157)
            self.assertEqual(
                result["output_outside_requested"]["count"], 0
            )

        self.assertEqual(
            real["coverage"]["snapshot_output_ratio"],
            upstream["coverage"]["snapshot_output_ratio"],
        )

    def test_overlap_and_upstream_have_distinct_manifest_evidence(self):
        real = tools.compare_manifests(self.real)
        upstream = tools.compare_manifests(self.upstream)

        self.assertEqual(real["counts"]["overlap"], 1136)
        self.assertEqual(real["counts"]["collection_missing"], 0)
        self.assertEqual(real["counts"]["collection_available"], 3705)
        self.assertEqual(real["counts"]["universe_delta"], 4)

        self.assertEqual(upstream["counts"]["overlap"], 0)
        self.assertEqual(upstream["counts"]["collection_missing"], 1140)
        self.assertEqual(
            upstream["counts"]["collection_available"], 2565
        )
        self.assertEqual(upstream["counts"]["universe_delta"], 0)

        self.assertEqual(
            real["differences"]["available_not_output"]["count"], 1140
        )
        self.assertEqual(
            upstream["differences"]["available_not_output"]["count"], 0
        )
        self.assertEqual(
            real["differences"]["prior_processed_in_universe"]["count"],
            1136,
        )
        self.assertEqual(
            upstream["differences"]["collection_missing"]["count"],
            1140,
        )
        self.assertNotEqual(real["differences"], upstream["differences"])

    def test_collection_coverage(self):
        real = tools.compare_manifests(self.real)["coverage"]
        upstream = tools.compare_manifests(self.upstream)["coverage"]

        self.assertEqual(real["collection_accounted"], 3722)
        self.assertEqual(real["collection_accounted_ratio"], 1.0)
        self.assertEqual(real["collection_available"], 3705)
        self.assertEqual(upstream["collection_accounted"], 2582)
        self.assertLess(upstream["collection_accounted_ratio"], 1.0)
        self.assertEqual(
            upstream["collection_accounted_ratio"],
            round(2582 / 3722, 8),
        )

    def test_skip_categories_and_no_data(self):
        real = tools.inspect_skip_reasons(self.real)
        upstream = tools.inspect_skip_reasons(self.upstream)

        self.assertEqual(
            real["skip_counts"],
            {
                "already_processed": 1136,
                "no_data": 17,
                "collection_missing": 0,
            },
        )
        self.assertEqual(
            upstream["skip_counts"],
            {
                "already_processed": 0,
                "no_data": 17,
                "collection_missing": 1140,
            },
        )

        for result in (real, upstream):
            self.assertEqual(result["counts"]["no_data"], 17)
            self.assertEqual(
                result["skip_categories"]["no_data"]["count"], 17
            )

        self.assertEqual(
            real["outside_snapshot_universe"]["count"], 4
        )
        self.assertEqual(
            upstream["outside_snapshot_universe"]["count"], 0
        )

    def test_real_overlap_four_symbol_reconciliation(self):
        result = tools.compare_symbol_sets(self.real)
        reconciliation = result["reconciliation"]

        self.assertTrue(result["complete"])
        self.assertEqual(reconciliation["output"], 2565)
        self.assertEqual(reconciliation["overlap"], 1136)
        self.assertEqual(reconciliation["output_plus_overlap"], 3701)
        self.assertEqual(reconciliation["universe_delta"], 4)
        self.assertEqual(
            reconciliation["output_plus_overlap_plus_delta"], 3705
        )
        self.assertEqual(reconciliation["no_data"], 17)
        self.assertEqual(reconciliation["accounted_requested"], 3722)
        self.assertTrue(reconciliation["balanced"])
        self.assertTrue(reconciliation["disjoint_partition"])

        delta = result["differences"]["universe_delta"]
        self.assertEqual(delta["count"], 4)
        self.assertEqual(
            delta["sample"],
            ["S03702", "S03703", "S03704", "S03705"],
        )
        self.assertTrue(delta["sample_is_exhaustive"])
        self.assertEqual(
            result["differences"]["unexplained"]["count"], 0
        )

    def test_upstream_reconciliation(self):
        result = tools.compare_symbol_sets(self.upstream)
        reconciliation = result["reconciliation"]

        self.assertEqual(reconciliation["output"], 2565)
        self.assertEqual(reconciliation["overlap"], 0)
        self.assertEqual(reconciliation["output_plus_overlap"], 2565)
        self.assertEqual(reconciliation["universe_delta"], 0)
        self.assertEqual(reconciliation["collection_missing"], 1140)
        self.assertEqual(reconciliation["no_data"], 17)
        self.assertEqual(reconciliation["accounted_requested"], 3722)
        self.assertTrue(reconciliation["balanced"])

    def test_missing_manifest_cannot_support_diagnosis(self):
        for tool in _PUBLIC_TOOLS:
            with self.subTest(tool=tool.__name__):
                result = tool(self.missing)
                self.assertFalse(result["complete"])
                self.assertEqual(result["status"], "incomplete")
                self.assertEqual(result["counts"], {})
                self.assertIsNone(result["coverage"])
                self.assertNotIn("root_cause", result)
                self.assertNotIn("overlap", result["counts"])
                self.assertNotIn("reconciliation", result)
                self.assertNotIn("recovery_verified", result)
                self.assertIn(
                    "missing:snapshot_manifest.json",
                    result["limitations"],
                )

    def test_missing_manifest_cannot_verify_recovery(self):
        result = tools.verify_recovery(
            self.missing, diagnosis_frozen=True
        )
        self.assertFalse(result["complete"])
        self.assertNotIn("recovery_verified", result)
        self.assertNotIn("recovery_output", result)
        self.assertNotIn("root_cause", result)

    def test_recovery_requires_explicit_boolean_freeze(self):
        for directory in self.directories.values():
            with self.subTest(directory=directory.name):
                with self.assertRaises(tools.EvidenceSealedError):
                    tools.verify_recovery(directory)

                for value in (False, None, 0, 1, "true", [], {}):
                    with self.assertRaises(tools.EvidenceSealedError):
                        tools.verify_recovery(
                            directory, diagnosis_frozen=value
                        )

    def test_freeze_check_precedes_all_file_access(self):
        with patch.object(
            tools,
            "_read_json",
            side_effect=AssertionError("Unexpected file access"),
        ):
            with self.assertRaises(tools.EvidenceSealedError):
                tools.verify_recovery(self.real)

    def test_real_recovery_after_freeze(self):
        expected = _read(self.real / "recovery.sealed.json")
        result = tools.verify_recovery(
            self.real, diagnosis_frozen=True
        )

        self.assertTrue(result["complete"])
        self.assertTrue(result["recovery_verified"])
        self.assertEqual(
            result["recovery_output"], expected["expected_output"]
        )
        self.assertEqual(result["recovery_output"], 3705)
        self.assertEqual(
            result["differences"]["added"]["count"],
            len(expected["expected_added"]),
        )
        self.assertEqual(result["differences"]["added"]["count"], 1140)
        self.assertEqual(result["differences"]["removed"]["count"], 0)
        self.assertEqual(
            result["differences"]["overlap_added"]["count"], 1136
        )
        self.assertEqual(
            result["differences"]["universe_delta_added"]["count"], 4
        )
        self.assertEqual(
            result["differences"]["collection_missing_added"]["count"],
            0,
        )
        self.assertEqual(
            result["differences"]["requested_not_recovered"]["count"],
            17,
        )
        self.assertEqual(
            result["reconciliation"]["initial_plus_overlap"], 3701
        )
        self.assertEqual(
            result["reconciliation"][
                "initial_plus_overlap_plus_delta"
            ],
            3705,
        )
        self.assertTrue(result["reconciliation"]["balanced"])
        self.assertEqual(
            result["recovery_coverage"]["eligible_ratio"], 1.0
        )

    def test_upstream_recovery_after_freeze(self):
        expected = _read(self.upstream / "recovery.sealed.json")
        result = tools.verify_recovery(
            self.upstream, diagnosis_frozen=True
        )

        self.assertTrue(result["complete"])
        self.assertTrue(result["recovery_verified"])
        self.assertEqual(
            result["recovery_output"], expected["expected_output"]
        )
        self.assertEqual(
            result["differences"]["overlap_added"]["count"], 0
        )
        self.assertEqual(
            result["differences"]["universe_delta_added"]["count"], 0
        )
        self.assertEqual(
            result["differences"]["collection_missing_added"]["count"],
            1140,
        )

    def test_recovery_is_verified_from_observation_not_answer_key(self):
        path = self.real / "recovery_observation.json"
        observation = _read(path)
        observation["output"].pop()
        observation["output_count"] -= 1
        _write(path, observation)

        result = tools.verify_recovery(
            self.real, diagnosis_frozen=True
        )

        self.assertTrue(result["complete"])
        self.assertFalse(result["recovery_verified"])
        self.assertEqual(result["recovery_output"], 3704)
        self.assertEqual(
            result["differences"]["unresolved"]["count"], 1
        )

    def test_missing_recovery_observation_is_incomplete(self):
        (self.real / "recovery_observation.json").unlink()

        result = tools.verify_recovery(
            self.real, diagnosis_frozen=True
        )
        self.assertFalse(result["complete"])
        self.assertNotIn("recovery_verified", result)
        self.assertNotIn("recovery_output", result)

    def test_sealed_files_are_always_rejected(self):
        for filename in (
            "expected.sealed.json",
            "recovery.sealed.json",
            "other.sealed.json",
        ):
            for frozen in (False, True):
                with self.subTest(filename=filename, frozen=frozen):
                    with self.assertRaises(tools.EvidenceSealedError):
                        tools._read_json(
                            self.real,
                            filename,
                            diagnosis_frozen=frozen,
                        )

    def test_recovery_observation_is_gated(self):
        with self.assertRaises(tools.EvidenceSealedError):
            tools._read_json(
                self.real,
                "recovery_observation.json",
            )

    def test_public_tools_do_not_read_sealed_or_recovery_files(self):
        opened = []
        original_open = os.open

        def guarded_open(path, *args, **kwargs):
            name = os.fspath(path)
            if isinstance(name, str) and name.endswith(".json"):
                opened.append(name)
                if os.path.basename(name) not in {
                    "incident.json",
                    "symbols.json",
                    "collection_manifest.json",
                    "snapshot_manifest.json",
                }:
                    raise AssertionError("Unauthorized evidence read")
            return original_open(path, *args, **kwargs)

        with patch.object(tools.os, "open", side_effect=guarded_open):
            for tool in _PUBLIC_TOOLS:
                self.assertTrue(tool(self.real)["complete"])

        self.assertTrue(opened)
        self.assertFalse(any("sealed" in name for name in opened))
        self.assertFalse(any("recovery" in name for name in opened))

    def test_frozen_verification_never_reads_sealed_files(self):
        opened = []
        original_open = os.open

        def guarded_open(path, *args, **kwargs):
            name = os.fspath(path)
            if isinstance(name, str) and name.endswith(".json"):
                opened.append(name)
                if "sealed" in name:
                    raise AssertionError("Sealed evidence was accessed")
            return original_open(path, *args, **kwargs)

        with patch.object(tools.os, "open", side_effect=guarded_open):
            result = tools.verify_recovery(
                self.real, diagnosis_frozen=True
            )

        self.assertTrue(result["recovery_verified"])
        self.assertTrue(
            any(
                os.path.basename(name) == "recovery_observation.json"
                for name in opened
            )
        )
        self.assertFalse(any("sealed" in name for name in opened))

    def test_sealed_canary_cannot_change_tool_outputs(self):
        canary = "SEALED_CANARY_71D6B49E"
        before = [tool(self.real) for tool in _PUBLIC_TOOLS]
        before_recovery = tools.verify_recovery(
            self.real, diagnosis_frozen=True
        )

        for filename in ("expected.sealed.json", "recovery.sealed.json"):
            _write(
                self.real / filename,
                {"canary": canary, "root_cause": canary},
            )

        after = [tool(self.real) for tool in _PUBLIC_TOOLS]
        after_recovery = tools.verify_recovery(
            self.real, diagnosis_frozen=True
        )

        self.assertEqual(before, after)
        self.assertEqual(before_recovery, after_recovery)
        self.assertNotIn(
            canary, json.dumps([after, after_recovery])
        )

    def test_arbitrary_filename_and_traversal_are_rejected(self):
        canary = self.workspace / "canary.json"
        _write(canary, {"secret": "ARBITRARY_PATH_CANARY"})

        for filename in (
            "canary.json",
            "../canary.json",
            "../../canary.json",
            str(canary),
            "/etc/passwd",
            "./incident.json",
            "nested/incident.json",
            "incident.json\x00",
        ):
            with self.subTest(filename=filename):
                with self.assertRaises(tools.EvidenceSealedError):
                    tools._read_json(
                        self.real,
                        filename,
                        diagnosis_frozen=True,
                    )

    def test_arbitrary_fixture_directories_are_rejected(self):
        external = self.workspace / "external" / "real_overlap"
        external.mkdir(parents=True)
        _write(
            external / "incident.json",
            {"canary": "UNAUTHORIZED_DIRECTORY_CANARY"},
        )

        invalid = (
            external,
            self.workspace,
            self.root,
            self.root / "unknown",
            self.real / ".." / "real_overlap",
            self.real / "expected.sealed.json",
            self.real / "recovery.sealed.json",
            Path("/"),
        )

        for directory in invalid:
            for tool in _PUBLIC_TOOLS:
                with self.subTest(
                    directory=str(directory), tool=tool.__name__
                ):
                    with self.assertRaises(tools.EvidenceSealedError):
                        tool(directory)

            with self.assertRaises(tools.EvidenceSealedError):
                tools.verify_recovery(
                    directory, diagnosis_frozen=True
                )

    @unittest.skipUnless(
        _SYMLINKS_ALLOWED, "creating symlinks requires privilege on Windows"
    )
    def test_symlink_fixture_directory_is_rejected(self):
        target = self.workspace / "moved_real_overlap"
        self.real.rename(target)
        self.real.symlink_to(target, target_is_directory=True)

        with self.assertRaises(tools.EvidenceSealedError):
            tools.inspect_snapshot_health(self.real)

    @unittest.skipUnless(
        _SYMLINKS_ALLOWED, "creating symlinks requires privilege on Windows"
    )
    def test_symlink_manifest_cannot_leak_canary(self):
        canary = "SYMLINK_CANARY_D843"
        target = self.workspace / "canary.json"
        _write(target, {"secret": canary})

        manifest = self.real / "snapshot_manifest.json"
        manifest.unlink()
        manifest.symlink_to(target)

        for tool in _PUBLIC_TOOLS:
            result = tool(self.real)
            self.assertFalse(result["complete"])
            self.assertNotIn(canary, json.dumps(result))
            self.assertNotIn(str(target), json.dumps(result))

    def test_windows_fallback_reads_valid_evidence(self):
        """Exercise the no-dir_fd path on any platform."""
        with patch.object(tools, "_SUPPORTS_DIR_FD", False):
            for tool in _PUBLIC_TOOLS:
                with self.subTest(tool=tool.__name__):
                    result = tool(self.real)
                    self.assertTrue(result["complete"])

    @unittest.skipUnless(
        _SYMLINKS_ALLOWED, "creating symlinks requires privilege on Windows"
    )
    def test_windows_fallback_symlink_cannot_leak_canary(self):
        canary = "SYMLINK_CANARY_D843"
        target = self.workspace / "canary.json"
        _write(target, {"secret": canary})

        manifest = self.real / "snapshot_manifest.json"
        manifest.unlink()
        manifest.symlink_to(target)

        with patch.object(tools, "_SUPPORTS_DIR_FD", False):
            for tool in _PUBLIC_TOOLS:
                result = tool(self.real)
                self.assertFalse(result["complete"])
                self.assertNotIn(canary, json.dumps(result))
                self.assertNotIn(str(target), json.dumps(result))

    def test_windows_fallback_hardlink_is_rejected(self):
        source = self.real / "expected.sealed.json"
        destination = self.real / "snapshot_manifest.json"
        destination.unlink()
        os.link(source, destination)

        with patch.object(tools, "_SUPPORTS_DIR_FD", False):
            with self.assertRaises(tools.EvidenceSealedError):
                tools.compare_manifests(self.real)

    def test_hardlinked_evidence_is_rejected(self):
        source = self.real / "expected.sealed.json"
        destination = self.real / "snapshot_manifest.json"
        destination.unlink()
        os.link(source, destination)

        with self.assertRaises(tools.EvidenceSealedError):
            tools.compare_manifests(self.real)

    def test_untrusted_extra_fields_are_not_returned(self):
        canary = "UNTRUSTED_EXTRA_FIELD_CANARY"
        path = self.real / "incident.json"
        incident = _read(path)
        incident["description"] = canary
        incident["root_cause"] = canary
        incident["arbitrary_path"] = str(self.workspace / canary)
        _write(path, incident)

        for tool in _PUBLIC_TOOLS:
            result = tool(self.real)
            self.assertTrue(result["complete"])
            self.assertNotIn(canary, json.dumps(result))
            self.assertNotIn("root_cause", result)

    def test_invalid_symbol_does_not_leak_value(self):
        canary = "INVALID_SYMBOL_CANARY"
        path = self.real / "symbols.json"
        symbols = _read(path)
        symbols["requested"][0] = canary
        _write(path, symbols)

        result = tools.compare_symbol_sets(self.real)
        self.assertFalse(result["complete"])
        self.assertNotIn(canary, json.dumps(result))

    def test_missing_required_public_files_are_incomplete(self):
        for filename in (
            "incident.json",
            "symbols.json",
            "collection_manifest.json",
            "snapshot_manifest.json",
        ):
            with self.subTest(filename=filename):
                _BUILDER.build_fixture(self.root, "real_overlap")
                (self.real / filename).unlink()
                result = tools.compare_symbol_sets(self.real)
                self.assertFalse(result["complete"])
                self.assertEqual(result["counts"], {})
                self.assertNotIn("reconciliation", result)
                self.assertIn(
                    f"missing:{filename}", result["limitations"]
                )

    def test_explicit_truncation_is_incomplete(self):
        path = self.real / "snapshot_manifest.json"
        data = _read(path)
        data["truncated"] = True
        _write(path, data)

        for tool in _PUBLIC_TOOLS:
            result = tool(self.real)
            self.assertFalse(result["complete"])
            self.assertTrue(result["truncated"])
            self.assertNotIn("overlap", result["counts"])

    def test_malformed_json_is_incomplete(self):
        path = self.real / "snapshot_manifest.json"
        path.write_text('{"output":["S00001"', encoding="utf-8")

        result = tools.compare_manifests(self.real)
        self.assertFalse(result["complete"])
        self.assertNotIn("differences", result)

    def test_silent_symbol_list_truncation_is_incomplete(self):
        path = self.real / "snapshot_manifest.json"
        snapshot = _read(path)
        snapshot["output"].pop()
        _write(path, snapshot)

        result = tools.compare_symbol_sets(self.real)
        self.assertFalse(result["complete"])
        self.assertNotIn("reconciliation", result)

    def test_count_consistent_but_incomplete_partition_is_rejected(self):
        path = self.real / "snapshot_manifest.json"
        snapshot = _read(path)
        snapshot["skips"]["already_processed"].pop()
        snapshot["skip_counts"]["already_processed"] -= 1
        _write(path, snapshot)

        result = tools.inspect_skip_reasons(self.real)
        self.assertFalse(result["complete"])
        self.assertNotIn("skip_counts", result)

    def test_duplicate_symbols_are_incomplete(self):
        path = self.real / "symbols.json"
        symbols = _read(path)
        symbols["requested"][1] = symbols["requested"][0]
        _write(path, symbols)

        result = tools.inspect_snapshot_health(self.real)
        self.assertFalse(result["complete"])
        self.assertIn("duplicate_symbol", result["limitations"])

    def test_oversized_file_is_not_partially_processed(self):
        path = self.real / "snapshot_manifest.json"
        path.write_bytes(b" " * (tools._MAX_FILE_BYTES + 1))

        result = tools.compare_manifests(self.real)
        self.assertFalse(result["complete"])
        self.assertTrue(result["truncated"])
        self.assertEqual(result["counts"], {})

    def test_truncated_recovery_never_supports_verification(self):
        path = self.real / "recovery_observation.json"
        observation = _read(path)
        observation["truncated"] = True
        _write(path, observation)

        result = tools.verify_recovery(
            self.real, diagnosis_frozen=True
        )
        self.assertFalse(result["complete"])
        self.assertTrue(result["truncated"])
        self.assertNotIn("recovery_verified", result)

    def test_bounded_samples_preserve_exact_aggregate_counts(self):
        result = tools.compare_symbol_sets(self.real)
        overlap = result["differences"]["overlap"]

        self.assertTrue(result["complete"])
        self.assertFalse(result["truncated"])
        self.assertEqual(overlap["count"], 1136)
        self.assertLessEqual(len(overlap["sample"]), 8)
        self.assertFalse(overlap["sample_is_exhaustive"])
        self.assertEqual(
            overlap["sample"],
            [f"S{i:05d}" for i in range(2566, 2574)],
        )

        for tool in _PUBLIC_TOOLS:
            serialized = json.dumps(tool(self.real), sort_keys=True)
            self.assertLess(len(serialized), 5000)

    def test_temporal_fields_are_separate_and_not_pit_claims(self):
        for directory in self.directories.values():
            for filename in (
                "incident.json",
                "symbols.json",
                "collection_manifest.json",
                "snapshot_manifest.json",
                "recovery_observation.json",
            ):
                path = directory / filename
                if not path.exists():
                    continue
                with self.subTest(path=filename):
                    data = _read(path)
                    self.assertIn("as_of", data)
                    self.assertIn("filed", data)
                    self.assertIsNone(data["filed"])
                    self.assertFalse(data["pit_validated"])
                    self.assertTrue(data["synthetic"])

        result = tools.inspect_snapshot_health(self.real)
        self.assertIsNone(result["filed"])
        self.assertFalse(result["pit_validated"])
        self.assertTrue(
            any(
                "backtest validity" in message
                for message in result["limitations"]
            )
        )

    def test_mismatched_as_of_is_incomplete(self):
        path = self.real / "collection_manifest.json"
        collection = _read(path)
        collection["as_of"] = "2025-01-17T16:00:00Z"
        _write(path, collection)

        result = tools.compare_manifests(self.real)
        self.assertFalse(result["complete"])
        self.assertIn("inconsistent_as_of", result["limitations"])

    def test_recovery_must_be_later_than_incident(self):
        path = self.real / "recovery_observation.json"
        observation = _read(path)
        observation["as_of"] = _BUILDER.AS_OF
        _write(path, observation)

        result = tools.verify_recovery(
            self.real, diagnosis_frozen=True
        )
        self.assertFalse(result["complete"])
        self.assertNotIn("recovery_verified", result)

    def test_tools_do_not_modify_fixture_files(self):
        def contents():
            return {
                str(path.relative_to(self.root)): path.read_bytes()
                for path in self.root.rglob("*.json")
            }

        before = contents()
        for directory in self.directories.values():
            for tool in _PUBLIC_TOOLS:
                tool(directory)
            tools.verify_recovery(directory, diagnosis_frozen=True)

        self.assertEqual(before, contents())

    def test_tool_outputs_are_deterministic_and_json_serializable(self):
        for directory in self.directories.values():
            for tool in _PUBLIC_TOOLS:
                first = tool(directory)
                second = tool(directory)
                self.assertEqual(first, second)
                self.assertEqual(json.loads(json.dumps(first)), first)

            first = tools.verify_recovery(
                directory, diagnosis_frozen=True
            )
            second = tools.verify_recovery(
                directory, diagnosis_frozen=True
            )
            self.assertEqual(first, second)
            self.assertEqual(json.loads(json.dumps(first)), first)


if __name__ == "__main__":
    unittest.main()
