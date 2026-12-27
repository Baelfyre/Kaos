from argparse import Namespace

import pytest

from scripts.dagger_guardrail import build_report


@pytest.mark.parametrize(
    ("overrides", "expected", "reason"),
    [
        ({}, "allowed", "Simulation-only request passed"),
        ({"confirm": False}, "blocked", "Explicit confirmation is missing"),
        ({"dry_run": False}, "blocked", "Live destructive execution is blocked"),
        ({"rollback_plan": ""}, "blocked", "Rollback or backup instructions are missing"),
        ({"target_path": "../outside"}, "blocked", "Parent traversal is blocked"),
        ({"target_path": ".git/config"}, "blocked", "Protected directories"),
        ({"action": "inspect"}, "blocked", "Action type is unclear"),
    ],
)
def test_dagger_guardrail_simulates_only(tmp_path, overrides, expected, reason):
    fields = {
        "project_root": str(tmp_path),
        "action": "delete_fixture",
        "target_path": "fixtures/example.txt",
        "confirm": True,
        "dry_run": True,
        "rollback_plan": "Restore the synthetic fixture from its backup",
    }
    fields.update(overrides)
    report = build_report(Namespace(**fields))
    assert report["decision"] == expected
    assert reason in report["reason"]
    assert report["execution_mode"] == "validation_only"
    assert report["live_execution"] == "blocked"
    assert not (tmp_path / "fixtures/example.txt").exists()
