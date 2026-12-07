from __future__ import annotations

import copy
from pathlib import Path
import pytest

from adapters.codex import export_native_agents, route_plan

ROOT = Path(__file__).resolve().parents[2]
SAMPLE_SHA = "90345318fa93a6f2874ded1cd03ecfa9fe760bc2"


def test_codex_route_plan_ci_and_freshness_validation():
    plan = route_plan.build_codex_route_plan(
        "Audit redundant CI tests and optimize CI runtime.",
        source_root=ROOT,
        source_commit=SAMPLE_SHA,
    )
    validated = route_plan.validate_route_plan(plan, expected_source_commit=SAMPLE_SHA)
    assert validated["schema_version"] == route_plan.SCHEMA_VERSION
    assert validated["route_only"] is True
    assert validated["advisory_only"] is True
    assert validated["authorizes_execution"] is False
    assert validated["governance_clearance"] is False
    assert validated["primary_owner"] == "overseer"
    assert validated["sequence"] == [
        {
            "slug": "overseer",
            "native_agent_name": "kaos_overseer",
            "native_dispatch_eligible": True,
            "eligibility_policy": "ELIGIBLE",
        }
    ]

    with pytest.raises(ValueError, match="mismatch"):
        route_plan.validate_route_plan(plan, expected_source_commit="0" * 40)

    tampered = copy.deepcopy(plan)
    tampered["authorizes_execution"] = True
    with pytest.raises(ValueError, match="invariants"):
        route_plan.validate_route_plan(tampered, expected_source_commit=SAMPLE_SHA)


def test_codex_route_plan_preserves_dagger_and_scribe_eligibility_boundaries():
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
