from __future__ import annotations

import copy
from pathlib import Path
import subprocess
import pytest

from adapters.codex import export_native_agents, route_plan

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_SHA = "90345318fa93a6f2874ded1cd03ecfa9fe760bc2"
SAMPLE_TREE = "b8cace9d81204ed1e6b0b6e2967f961eba3e21ce"


def _patch_clean_git(monkeypatch, commit: str = SAMPLE_SHA, tree: str = SAMPLE_TREE) -> None:
    def fake_git(_root: Path, *args: str) -> str:
        if args == ("status", "--porcelain=v1"):
            return ""
        if args == ("rev-parse", "HEAD"):
            return commit
        if args == ("rev-parse", "HEAD^{tree}"):
            return tree
        raise AssertionError(f"Unexpected git args: {args}")

    monkeypatch.setattr(route_plan, "_git_stdout", fake_git)


def test_codex_route_plan_ci_and_freshness_validation(monkeypatch):
    _patch_clean_git(monkeypatch)
    plan = route_plan.build_codex_route_plan(
        "Audit redundant CI tests and optimize CI runtime.",
        source_root=ROOT,
        source_commit=SAMPLE_SHA,
        source_tree=SAMPLE_TREE,
    )
    validated = route_plan.validate_route_plan(
        plan,
        expected_source_commit=SAMPLE_SHA,
        expected_source_tree=SAMPLE_TREE,
        source_root=ROOT,
    )
    assert validated["schema_version"] == route_plan.SCHEMA_VERSION
    assert validated["route_only"] is True
    assert validated["advisory_only"] is True
    assert validated["authorizes_execution"] is False
    assert validated["governance_clearance"] is False
    assert validated["source_tree"] == SAMPLE_TREE
    assert validated["primary_owner"] == "overseer"
    assert validated["required_specialists"] == ["overseer"]
    assert validated["sequence"] == [
        {
            "slug": "overseer",
            "native_agent_name": "kaos_overseer",
            "native_dispatch_eligible": True,
            "eligibility_policy": "ELIGIBLE",
        }
    ]

    verified = route_plan.verify_route_plan_for_prompt(
        plan,
        prompt="Audit redundant CI tests and optimize CI runtime.",
        source_root=ROOT,
        expected_source_commit=SAMPLE_SHA,
        expected_source_tree=SAMPLE_TREE,
    )
    assert verified == validated


def test_codex_route_plan_negative_hardening_cases(monkeypatch):
    _patch_clean_git(monkeypatch)
    plan = route_plan.build_codex_route_plan(
        "Audit CI tests; no permission/config changes.",
        source_root=ROOT,
    )
    assert plan["primary_owner"] == "overseer"

    # 1. Forged explicit source_commit / source_tree rejected at build time
    with pytest.raises(ValueError, match="Explicit source_commit"):
        route_plan.build_codex_route_plan("Audit CI tests.", source_root=ROOT, source_commit="0" * 40)
    with pytest.raises(ValueError, match="Explicit source_tree"):
        route_plan.build_codex_route_plan("Audit CI tests.", source_root=ROOT, source_tree="0" * 40)

    # 2. Mismatched commit or tree rejected at validation time
    with pytest.raises(ValueError, match="source_commit mismatch"):
        route_plan.validate_route_plan(plan, expected_source_commit="0" * 40, source_root=ROOT)
    with pytest.raises(ValueError, match="source_tree mismatch"):
        route_plan.validate_route_plan(
            plan, expected_source_commit=SAMPLE_SHA, expected_source_tree="0" * 40, source_root=ROOT
        )

    # 3. Advisory/route-only invariants tampered
    tampered = copy.deepcopy(plan)
    tampered["authorizes_execution"] = True
    with pytest.raises(ValueError, match="invariants"):
        route_plan.validate_route_plan(tampered, expected_source_commit=SAMPLE_SHA, source_root=ROOT)

    # 4. Extra or missing top-level keys rejected
    extra_key = copy.deepcopy(plan)
    extra_key["unexpected"] = "bad"
    with pytest.raises(ValueError, match="unexpected top-level keys"):
        route_plan.validate_route_plan(extra_key, expected_source_commit=SAMPLE_SHA, source_root=ROOT)

    # 5. Unknown role slug / wrong alias / duplicate / inconsistent primary/required/sequence
    unknown_role = copy.deepcopy(plan)
    unknown_role["required_specialists"] = ["invented-role"]
    unknown_role["sequence"] = [
        {"slug": "invented-role", "native_agent_name": "kaos_invented_role", "native_dispatch_eligible": True, "eligibility_policy": "ELIGIBLE"}
    ]
    with pytest.raises(ValueError, match="unknown specialist"):
        route_plan.validate_route_plan(unknown_role, expected_source_commit=SAMPLE_SHA, source_root=ROOT)

    wrong_alias = copy.deepcopy(plan)
    wrong_alias["sequence"][0]["native_agent_name"] = "kaos_wrong"
    with pytest.raises(ValueError, match="Mismatched slug/native_agent_name"):
        route_plan.validate_route_plan(wrong_alias, expected_source_commit=SAMPLE_SHA, source_root=ROOT)

    dup_role = copy.deepcopy(plan)
    dup_role["required_specialists"] = ["overseer", "overseer"]
    with pytest.raises(ValueError, match="duplicate"):
        route_plan.validate_route_plan(dup_role, expected_source_commit=SAMPLE_SHA, source_root=ROOT)

    set_mismatch = copy.deepcopy(plan)
    set_mismatch["required_specialists"] = ["overseer", "clockwork"]
    with pytest.raises(ValueError, match="sets disagree"):
        route_plan.validate_route_plan(set_mismatch, expected_source_commit=SAMPLE_SHA, source_root=ROOT)

    primary_missing = copy.deepcopy(plan)
    primary_missing["primary_owner"] = "clockwork"
    with pytest.raises(ValueError, match="primary_owner must appear in sequence"):
        route_plan.validate_route_plan(primary_missing, expected_source_commit=SAMPLE_SHA, source_root=ROOT)

    # 6. Bad enums / human_gate consistency
    bad_enum = copy.deepcopy(plan)
    bad_enum["risk_level"] = "EXTREME"
    with pytest.raises(ValueError, match="Invalid risk_level"):
        route_plan.validate_route_plan(bad_enum, expected_source_commit=SAMPLE_SHA, source_root=ROOT)

    bad_gate = copy.deepcopy(plan)
    bad_gate["human_gate_required"] = True
    bad_gate["escalation_reasons"] = []
    with pytest.raises(ValueError, match="non-empty escalation_reasons"):
        route_plan.validate_route_plan(bad_gate, expected_source_commit=SAMPLE_SHA, source_root=ROOT)

    # 7. Prompt mismatch fails verify_route_plan_for_prompt
    with pytest.raises(ValueError, match="does not match fresh source derivation"):
        route_plan.verify_route_plan_for_prompt(
            plan,
            prompt="Review architecture and dependency direction of a synthetic component.",
            source_root=ROOT,
            expected_source_commit=SAMPLE_SHA,
            expected_source_tree=SAMPLE_TREE,
        )


def test_codex_route_plan_refuses_dirty_worktree(tmp_path: Path):
    subprocess.run(["git", "init", str(tmp_path)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "config", "user.name", "Test"], check=True)
    (tmp_path / "f.txt").write_text("a\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "f.txt"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "commit", "-m", "init"], check=True, capture_output=True)
    (tmp_path / "f.txt").write_text("dirty\n", encoding="utf-8")
    with pytest.raises(ValueError, match="dirty"):
        route_plan._resolve_source_identity(tmp_path)


def test_codex_route_plan_refuses_unsuccessful_executor_result(monkeypatch):
    _patch_clean_git(monkeypatch)

    class _FailValidation:
        allowed = False
        status = "BLOCKED_POLICY"

    class _FailResult:
        success = False
        validation = _FailValidation()
        route = None

    class _FakeExecutor:
        def execute(self, *_args, **_kwargs):
            return _FailResult()

    class _FakeTransport:
        def _runtime_factory(self):
            return _FakeExecutor(), object()

    monkeypatch.setattr(route_plan, "build_mcp_stdio_transport", lambda *_a, **_kw: _FakeTransport())
    with pytest.raises(ValueError, match="Conductor route rejected"):
        route_plan.build_codex_route_plan("Attempt blocked route", source_root=ROOT)


def test_codex_route_plan_preserves_dagger_and_scribe_eligibility_boundaries(monkeypatch):
    _patch_clean_git(monkeypatch)
    dagger_plan = route_plan.build_codex_route_plan(
        "Plan a guarded resilience scenario using synthetic data only; do not execute.",
        source_root=ROOT,
        source_commit=SAMPLE_SHA,
    )
    assert dagger_plan["primary_owner"] == "dagger"
    assert dagger_plan["sequence"][0]["native_dispatch_eligible"] is False
    assert dagger_plan["sequence"][0]["eligibility_policy"] == "PLAN_ONLY_GATED"

    scribe_plan = route_plan.build_codex_route_plan(
        "Review a README sentence mentioning security, without assessing controls.",
        source_root=ROOT,
        source_commit=SAMPLE_SHA,
    )
    assert scribe_plan["primary_owner"] == "scribe"
    assert scribe_plan["sequence"][0]["native_dispatch_eligible"] is False
    assert scribe_plan["sequence"][0]["eligibility_policy"] == "EXECUTION_DISABLED_BY_DEFAULT"


def test_codex_native_exporter_conductor_and_non_conductor_instructions():
    conductor_toml = export_native_agents.render("conductor", "Routing layer").decode("utf-8")
    assert "adapters/codex/route_plan.py" in conductor_toml
    assert "independently verifying host permissions, approvals, and governance gates" in conductor_toml

    overseer_toml = export_native_agents.render("overseer", "QA specialist").decode("utf-8")
    assert "adapters/codex/route_plan.py" not in overseer_toml
    assert "Do not dispatch other specialists" in overseer_toml
