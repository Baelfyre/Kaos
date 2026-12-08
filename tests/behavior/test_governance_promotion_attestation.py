#!/usr/bin/env python3
# @codebase_provenance_JEO
# @codebase_rights_JEO
from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "promotion_attestation",
    ROOT / "scripts" / "validate_governance_promotion_attestation.py",
)
mod = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(mod)

BASE = "1" * 40
SOURCE = "2" * 40
TREE = "3" * 40
CARRIER = "4" * 40
CANONICAL = "5" * 40
MATERIALIZE_REF = "materialize/example"
SPECIALIZED_WORKFLOWS = (
    ROOT / ".github" / "workflows" / "prai.yml",
    ROOT / ".github" / "workflows" / "qa-compliance.yml",
    ROOT / ".github" / "workflows" / "aq6-gate-coverage.yml",
    ROOT / ".github" / "workflows" / "cosmic-ray-confidence.yml",
)
GENERIC_METADATA_TRIGGER_PATHS = ("CHANGELOG.md", "README.json")


def pr(number, base_ref, base_sha, head_ref, head_sha, *, merged=False, merge_sha=None):
    return {
        "number": number,
        "base": {"ref": base_ref, "sha": base_sha},
        "head": {"ref": head_ref, "sha": head_sha},
        "merged_at": "2026-09-11T00:00:00Z" if merged else None,
        "merge_commit_sha": merge_sha,
    }


SOURCE_PR = pr(10, "main", BASE, "feature/source", SOURCE)
MAT_PR = pr(11, MATERIALIZE_REF, BASE, "feature/source", SOURCE, merged=True, merge_sha=CARRIER)
CANONICAL_PR = pr(12, "main", BASE, MATERIALIZE_REF, CARRIER, merged=True, merge_sha=CANONICAL)

CHECKS = [
    {"id": idx, "name": name, "head_sha": SOURCE, "status": "completed", "conclusion": "success", "app": {"id": 15368}}
    for idx, name in enumerate(mod.REQUIRED_SOURCE_CHECKS, start=10)
] + [{"id": 99, "name": "CodeQL", "head_sha": SOURCE, "status": "completed", "conclusion": "success", "app": {"id": 57789}}]

RUNS = [
    {"id": 201, "name": "validate", "head_sha": SOURCE, "status": "completed", "conclusion": "success"},
    {"id": 202, "name": "Governance Check", "head_sha": SOURCE, "status": "completed", "conclusion": "success"},
]

DYNAMIC_RUNS = [
    {
        "id": 500,
        "name": "PR #10",
        "path": "dynamic/github-code-scanning/codeql",
        "event": "dynamic",
        "head_sha": SOURCE,
        "run_number": 1,
        "run_attempt": 1,
        "status": "completed",
        "conclusion": "success",
    }
]


def api_fixture(*, source_tree=TREE, carrier_tree=TREE, canonical_tree=TREE, carrier_verified=True, source_checks=None, dynamic_runs=None):
    return {
        f"/git/commits/{SOURCE}": {"tree": {"sha": source_tree}, "parents": [{"sha": BASE}], "verification": {"verified": False, "reason": "unsigned"}},
        f"/git/commits/{CARRIER}": {"tree": {"sha": carrier_tree}, "parents": [{"sha": BASE}], "verification": {"verified": carrier_verified, "reason": "valid" if carrier_verified else "unsigned"}},
        f"/git/commits/{CANONICAL}": {"tree": {"sha": canonical_tree}, "parents": [{"sha": BASE}], "verification": {"verified": True, "reason": "valid"}},
        f"/commits/{SOURCE}/pulls?per_page=100": [SOURCE_PR],
        f"/commits/{CANONICAL}/pulls?per_page=100": [CANONICAL_PR],
        "/pulls?state=closed&base=materialize%2Fexample&per_page=100&sort=updated&direction=desc": [MAT_PR],
        "/pulls/10/files?per_page=100": [{"filename": "README.json"}, {"filename": "scripts/example.py"}],
        "/pulls/12/files?per_page=100": [{"filename": "scripts/example.py"}, {"filename": "README.json"}],
        f"/commits/{SOURCE}/check-runs?per_page=100": {"check_runs": source_checks if source_checks is not None else CHECKS},
        f"/actions/runs?head_sha={SOURCE}&event=pull_request&per_page=100": {"workflow_runs": RUNS},
        f"/actions/runs?head_sha={SOURCE}&event=dynamic&per_page=100": {"workflow_runs": dynamic_runs if dynamic_runs is not None else DYNAMIC_RUNS},
    }


def getter(mapping):
    def get(path):
        if path not in mapping:
            raise AssertionError(f"unexpected API path: {path}")
        return mapping[path]
    return get


class PromotionAttestationTests(unittest.TestCase):
    def test_ordinary_source_pr_requires_full_assurance(self):
        event = {"pull_request": pr(20, "main", BASE, "feature/ordinary", SOURCE)}
        mode, evidence = mod.determine_mode("pull_request", event, get=getter({}))
        self.assertEqual(mod.MODE_FULL, mode)
        self.assertIsNone(evidence)

    def test_signed_tree_identical_promotion_is_attested(self):
        event = {"pull_request": pr(12, "main", BASE, MATERIALIZE_REF, CARRIER)}
        mode, evidence = mod.determine_mode("pull_request", event, get=getter(api_fixture()))
        self.assertEqual(mod.MODE_ATTESTED, mode)
        self.assertEqual(SOURCE, evidence["source_sha"])
        self.assertEqual(TREE, evidence["source_tree"])
        self.assertEqual(CARRIER, evidence["carrier_sha"])
        self.assertEqual(TREE, evidence["carrier_tree"])
        self.assertEqual(["README.json", "scripts/example.py"], evidence["changed_paths"])

    def test_tree_change_fails_closed(self):
        event = {"pull_request": pr(12, "main", BASE, MATERIALIZE_REF, CARRIER)}
        with self.assertRaises(mod.PromotionAttestationError):
            mod.determine_mode(
                "pull_request",
                event,
                get=getter(api_fixture(carrier_tree="6" * 40)),
            )

    def test_unsigned_carrier_fails_closed(self):
        event = {"pull_request": pr(12, "main", BASE, MATERIALIZE_REF, CARRIER)}
        with self.assertRaises(mod.PromotionAttestationError):
            mod.determine_mode(
                "pull_request",
                event,
                get=getter(api_fixture(carrier_verified=False)),
            )

    def test_missing_required_source_check_fails_closed(self):
        event = {"pull_request": pr(12, "main", BASE, MATERIALIZE_REF, CARRIER)}
        checks = [run for run in CHECKS if run["name"] != "runtime-tests"]
        with self.assertRaises(mod.PromotionAttestationError):
            mod.determine_mode(
                "pull_request",
                event,
                get=getter(api_fixture(source_checks=checks)),
            )

    def test_spoofed_check_app_id_and_failed_codeql_fail_closed(self):
        event = {"pull_request": pr(12, "main", BASE, MATERIALIZE_REF, CARRIER)}
        spoofed = [
            {**run, "app": {"id": 99999}} if run["name"] == "Analyze (python)" else dict(run)
            for run in CHECKS
        ]
        with self.assertRaises(mod.PromotionAttestationError):
            mod.determine_mode(
                "pull_request",
                event,
                get=getter(api_fixture(source_checks=spoofed)),
            )

        failed_codeql = [
            {**run, "conclusion": "failure"} if run["name"] == "CodeQL" else dict(run)
            for run in CHECKS
        ]
        with self.assertRaises(mod.PromotionAttestationError):
            mod.determine_mode(
                "pull_request",
                event,
                get=getter(api_fixture(source_checks=failed_codeql)),
            )

    def test_missing_malformed_or_confused_app_id_fails_closed(self):
        event = {"pull_request": pr(12, "main", BASE, MATERIALIZE_REF, CARRIER)}
        for bad_app in (None, "github-actions", {}, {"id": None}, {"id": "15368"}):
            bad_checks = [
                {k: v for k, v in run.items() if k != "app"} if bad_app is None and run["name"] == "validate"
                else ({**run, "app": bad_app} if run["name"] == "validate" else dict(run))
                for run in CHECKS
            ]
            with self.assertRaises(mod.PromotionAttestationError):
                mod.determine_mode("pull_request", event, get=getter(api_fixture(source_checks=bad_checks)))

        # CodeQL summary check must use app 57789, never 15368
        confused = [
            {**run, "app": {"id": 15368}} if run["name"] == "CodeQL" else dict(run)
            for run in CHECKS
        ]
        with self.assertRaises(mod.PromotionAttestationError):
            mod.determine_mode("pull_request", event, get=getter(api_fixture(source_checks=confused)))

        # Missing CodeQL summary check fails closed
        no_codeql = [dict(run) for run in CHECKS if run["name"] != "CodeQL"]
        with self.assertRaises(mod.PromotionAttestationError):
            mod.determine_mode("pull_request", event, get=getter(api_fixture(source_checks=no_codeql)))

    def test_stale_head_newer_failure_and_duplicate_id_fail_closed(self):
        event = {"pull_request": pr(12, "main", BASE, MATERIALIZE_REF, CARRIER)}
        stale = [
            {**run, "head_sha": BASE} if run["name"] == "validate" else dict(run)
            for run in CHECKS
        ]
        with self.assertRaises(mod.PromotionAttestationError):
            mod.determine_mode("pull_request", event, get=getter(api_fixture(source_checks=stale)))

        # Newer failed check run supersedes older successful check run
        superseded = [dict(run) for run in CHECKS] + [
            {"id": 999, "name": "validate", "head_sha": SOURCE, "status": "completed", "conclusion": "failure", "app": {"id": 15368}}
        ]
        with self.assertRaises(mod.PromotionAttestationError):
            mod.determine_mode("pull_request", event, get=getter(api_fixture(source_checks=superseded)))

        # Duplicate check run ID fails closed
        dup_id = [dict(run) for run in CHECKS] + [dict(CHECKS[0])]
        with self.assertRaises(mod.PromotionAttestationError):
            mod.determine_mode("pull_request", event, get=getter(api_fixture(source_checks=dup_id)))

    def test_missing_or_failed_dynamic_codeql_workflow_fails_closed(self):
        event = {"pull_request": pr(12, "main", BASE, MATERIALIZE_REF, CARRIER)}
        with self.assertRaises(mod.PromotionAttestationError):
            mod.determine_mode("pull_request", event, get=getter(api_fixture(dynamic_runs=[])))

        failed_dyn = [{**DYNAMIC_RUNS[0], "conclusion": "failure"}]
        with self.assertRaises(mod.PromotionAttestationError):
            mod.determine_mode("pull_request", event, get=getter(api_fixture(dynamic_runs=failed_dyn)))

        wrong_path_dyn = [{**DYNAMIC_RUNS[0], "name": "CodeQL", "path": "dynamic/custom/codeql"}]
        with self.assertRaises(mod.PromotionAttestationError):
            mod.determine_mode("pull_request", event, get=getter(api_fixture(dynamic_runs=wrong_path_dyn)))

    def test_failed_required_source_check_fails_closed(self):
        event = {"pull_request": pr(12, "main", BASE, MATERIALIZE_REF, CARRIER)}
        checks = [dict(run) for run in CHECKS]
        for run in checks:
            if run["name"] == "validate":
                run["conclusion"] = "failure"
        with self.assertRaises(mod.PromotionAttestationError):
            mod.determine_mode(
                "pull_request",
                event,
                get=getter(api_fixture(source_checks=checks)),
            )

    def test_canonical_push_reuses_same_tree_assurance(self):
        event = {"ref": "refs/heads/main", "before": BASE, "after": CANONICAL}
        mode, evidence = mod.determine_mode("push", event, get=getter(api_fixture()))
        self.assertEqual(mod.MODE_ATTESTED, mode)
        self.assertEqual(CANONICAL, evidence["canonical_sha"])
        self.assertEqual(TREE, evidence["canonical_tree"])
        self.assertEqual(BASE, evidence["canonical_parent"])

    def test_unrecognized_main_push_runs_full_assurance(self):
        mapping = {f"/commits/{CANONICAL}/pulls?per_page=100": []}
        event = {"ref": "refs/heads/main", "before": BASE, "after": CANONICAL}
        mode, evidence = mod.determine_mode("push", event, get=getter(mapping))
        self.assertEqual(mod.MODE_FULL, mode)
        self.assertIsNone(evidence)

    def test_specialized_assurance_workflows_preserve_full_and_attested_modes(self):
        for path in SPECIALIZED_WORKFLOWS:
            text = path.read_text(encoding="utf-8")
            self.assertIn("promotion-assurance:", text, path.name)
            self.assertIn("validate_governance_promotion_attestation.py", text, path.name)
            self.assertIn("mode != 'TREE_ATTESTED'", text, path.name)
            self.assertIn("tree-attested-assurance:", text, path.name)
            self.assertIn("mode == 'TREE_ATTESTED'", text, path.name)

    def test_specialized_assurance_workflows_ignore_generic_metadata_triggers(self):
        for path in SPECIALIZED_WORKFLOWS:
            text = path.read_text(encoding="utf-8")
            trigger_block = text.split("permissions:", 1)[0]
            trigger_paths = {
                line.strip()[1:].strip().strip("\"'")
                for line in trigger_block.splitlines()
                if line.strip().startswith("-")
            }
            for generic_path in GENERIC_METADATA_TRIGGER_PATHS:
                self.assertNotIn(
                    generic_path,
                    trigger_paths,
                    f"{path.name} must not trigger solely on generic metadata path {generic_path}",
                )


if __name__ == "__main__":
    unittest.main()
