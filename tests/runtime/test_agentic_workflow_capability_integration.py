"""Focused production-entrypoint tests for Conductor/AWF capability integration."""

from __future__ import annotations

# @codebase_provenance_JEO
# @codebase_rights_JEO

from dataclasses import replace
from itertools import count
from pathlib import Path
from typing import Any

import pytest

from orchestra_runtime.application.use_cases.agentic_workflow import (
    plan_agentic_workflow,
    plan_agentic_workflow_from_intake,
)
from orchestra_runtime.domain.execution.capability_execution import (
    InMemoryEvidenceReplayGuard,
    InstructionAuthorityLevel,
    ModelEvidence,
    ModelInstructionCandidate,
    ModelRequirementKind,
    ModelVerificationStatus,
    TrustedRuntimeEvidence,
    verify_trusted_runtime_evidence,
)
from orchestra_runtime.domain.orchestration.capability_routing import OrchestrationModeState
from orchestra_runtime.infrastructure.machine.agentic_workflow import (
    load_agentic_workflow_contracts,
)
from orchestra_runtime.infrastructure.machine.execution_efficiency import (
    load_execution_budget_contract,
)
from orchestra_runtime.lifecycle import LifecycleState
from orchestra_runtime.machine_contracts import load_specialist_registry
from orchestra_runtime.models import RouteDecision, ValidationResult
from orchestra_runtime.services import RuntimeOperationResult, _ACTIVE_RUNTIME_EXECUTIONS
from orchestra_runtime.specialist_execution import SpecialistRuntimeExecutor
from tests.runtime.test_runtime_delegated_execution import (
    build_delegation_environment,
    delegation_request,
)
from tests.runtime.test_agentic_workflow import _task


ROOT = Path(__file__).resolve().parents[2]
SHA_A = "a" * 40
TREE_A = "b" * 64


class _VerifiedAvailabilityEvidencePort:
    """Small trusted port fixture for the specialist availability used here."""

    def __init__(
        self,
        *,
        specialist_availability: dict[str, str] | None = None,
        model_evidence: ModelEvidence | None = None,
        stage_gate_facts: dict[str, Any] | None = None,
    ) -> None:
        self._receipts = count(1)
        self._specialist_availability = specialist_availability or {
            "ponytail": "VERIFIED_AVAILABLE",
            "overseer": "VERIFIED_AVAILABLE",
            "cipher": "VERIFIED_AVAILABLE",
        }
        self._model_evidence = model_evidence
        self._stage_gate_facts = stage_gate_facts or {}

    def resolve_evidence(self, *, run_id, invocation_id, candidate_sha, candidate_tree, operation, stage):
        observed_at = f"2026-12-05T14:00:{next(self._receipts) % 60:02d}Z"
        evidence = TrustedRuntimeEvidence(
            run_id=run_id,
            invocation_id=invocation_id,
            candidate_sha=candidate_sha,
            candidate_tree=candidate_tree,
            operation=operation,
            stage=stage,
            attestation_source="TRUSTED_RUNTIME",
            observed_at=observed_at,
            expires_at="2026-12-05T15:00:00Z",
            receipt_digest_sha256="0" * 64,
            specialist_availability=self._specialist_availability,
            model_evidence=self._model_evidence,
            stage_gate_facts=self._stage_gate_facts,
        )
        return replace(evidence, receipt_digest_sha256=evidence.compute_receipt_digest())


def _bound_context(task_id: str, stage: str) -> dict[str, Any]:
    return {
        "task_id": task_id,
        "stage": stage,
        "evaluated_at": "2026-12-05T14:00:00Z",
        "run_id": f"run-{task_id}",
        "invocation_id": f"invocation-{task_id}",
        "candidate_sha": SHA_A,
        "candidate_tree": TREE_A,
        "operation": "PLAN_AGENTIC_WORKFLOW",
    }


def _contracts():
    contracts = load_agentic_workflow_contracts(ROOT)
    registry = load_specialist_registry(ROOT)
    budget = load_execution_budget_contract(ROOT)
    return contracts, registry, budget


def test_plan_agentic_workflow_retains_mode_and_applies_ponytail_fallback() -> None:
    contracts, registry, budget = _contracts()
    result = plan_agentic_workflow(
        task_profile=_task(
            authority_domains=["IMPLEMENTATION"],
            implementation_required=True,
            validation_required=True,
        ),
        specialist_authority_view=contracts["authority_view"],
        specialist_registry=registry,
        execution_budget=budget,
        capability_context={
            **_bound_context("awf-cap-1", "DRAFT_DELIVERY"),
            "established_mode": "DELEGATED",
            "concurrency_cap": 2,
            "requested_mode": "DIRECT",
            "snapshot_available": True,
            "specialist_availability": {"ponytail": "UNAVAILABLE", "overseer": "VERIFIED_AVAILABLE"},
            "authorized_direct_roots": {"ponytail": "root-implementer"},
            "candidate_sha": SHA_A,
            "worktree_clean": True,
            "pre_push_security_passed": True,
            "local_tests_passed": True,
            "local_tests_sha": SHA_A,
            "non_force_push_authorized": True,
        },
        trusted_evidence_port=_VerifiedAvailabilityEvidencePort(
            specialist_availability={"ponytail": "UNAVAILABLE", "overseer": "VERIFIED_AVAILABLE"},
            stage_gate_facts={
                "authorized_direct_roots": {"ponytail": "root-implementer"},
                "worktree_clean": True,
                "pre_push_security_passed": True,
                "local_tests_passed": True,
                "local_tests_sha": SHA_A,
                "non_force_push_authorized": True,
            },
        ),
    )
    cap_plan = result["capability_execution_plan"]
    assert cap_plan["mode_resolution"]["action"] == "RETAIN_ESTABLISHED_MODE"
    assert cap_plan["mode_resolution"]["mode"] == "DELEGATED"
    assert cap_plan["mode_resolution"]["concurrency_cap"] == 2
    assert cap_plan["capability_refresh_needed"] is False
    assert cap_plan["routes"]["ponytail"]["accountable_role"] == "ponytail"
    assert cap_plan["routes"]["ponytail"]["actual_executor"] == "root-implementer"
    assert cap_plan["routes"]["ponytail"]["route_kind"] == "AUTHORIZED_DIRECT_ROOT"
    assert cap_plan["stage_gate"]["allowed"] is True
    assert cap_plan["stage_gate"]["qualified"] is False


@pytest.mark.parametrize("swarm_mode", ["SAVER", "STANDARD", "EXTREME"])
@pytest.mark.parametrize(
    ("independent_subtasks", "expected_parallelism"),
    [(2, 2), (5, 4)],
)
def test_full_specialist_plan_sizes_parallel_group_from_need_and_cap(
    swarm_mode: str,
    independent_subtasks: int,
    expected_parallelism: int,
) -> None:
    contracts, registry, budget = _contracts()
    result = plan_agentic_workflow(
        task_profile=_task(
            task_id=f"all-specialists-{swarm_mode.lower()}-{independent_subtasks}",
            authority_domains=[
                "BUSINESS_SCOPE",
                "LEGAL_COMPLIANCE",
                "TRANSITION",
                "VALIDATION",
                "ROUTING",
                "COORDINATION",
                "SECURITY",
                "UI_UX",
                "ADVERSARIAL",
                "PERSISTENCE",
                "DIAGRAM",
                "DOCUMENTATION",
                "ARCHITECTURE",
                "IMPLEMENTATION",
            ],
            dependency_depth=1,
            independent_subtasks=independent_subtasks,
            parallelizable=True,
        ),
        specialist_authority_view=contracts["authority_view"],
        specialist_registry=registry,
        execution_budget=budget,
        capability_context={
            "established_mode": "DELEGATED",
            "concurrency_cap": 2,
            "snapshot_available": True,
        },
        swarm_context={
            "swarm_mode": swarm_mode,
            "swarm_concurrency_cap": 4,
        },
    )

    profile = result["workflow_profile"]
    capability_plan = result["capability_execution_plan"]
    expected_roles = {
        item["slug"]
        for item in contracts["authority_view"]["specialists"]
        if item["slug"] != "conductor" and item["authority_class"] != "REFERENCE_GUIDANCE"
    }
    assert set(profile["required_specialists"]) == expected_roles
    assert profile["max_parallel_specialists"] == 4
    assert profile["concurrency_mode"] == "PARALLEL_MULTI_AGENT"
    assert len(profile["parallel_groups"]) == 1
    assert len(profile["parallel_groups"][0]) == expected_parallelism
    assert len(set(profile["parallel_groups"][0])) == expected_parallelism
    assert capability_plan["mode_resolution"]["mode"] == "DELEGATED"
    assert capability_plan["mode_resolution"]["concurrency_cap"] == 2
    assert result["telemetry"]["swarm_mode"] == swarm_mode
    assert result["telemetry"]["parallelism_cap_source"] == "EXPLICIT_SWARM_CAP"


def test_unresolved_swarm_mode_does_not_apply_an_unbound_concurrency_cap() -> None:
    contracts, registry, budget = _contracts()
    result = plan_agentic_workflow(
        task_profile=_task(
            task_id="all-specialists-unresolved-cap",
            authority_domains=[
                "BUSINESS_SCOPE",
                "LEGAL_COMPLIANCE",
                "TRANSITION",
                "VALIDATION",
                "ROUTING",
                "COORDINATION",
                "SECURITY",
                "UI_UX",
                "ADVERSARIAL",
                "PERSISTENCE",
                "DIAGRAM",
                "DOCUMENTATION",
                "ARCHITECTURE",
                "IMPLEMENTATION",
            ],
            dependency_depth=1,
            independent_subtasks=5,
            parallelizable=True,
        ),
        specialist_authority_view=contracts["authority_view"],
        specialist_registry=registry,
        execution_budget=budget,
        capability_context={
            "established_mode": "DELEGATED",
            "concurrency_cap": 4,
            "snapshot_available": True,
        },
        swarm_context={"swarm_concurrency_cap": 4},
    )

    profile = result["workflow_profile"]
    capability_plan = result["capability_execution_plan"]
    assert profile["max_parallel_specialists"] == 1
    assert profile["parallel_groups"] == []
    assert profile["concurrency_mode"] == "SEQUENTIAL_MULTI_AGENT"
    assert capability_plan["mode_resolution"]["mode"] == "DELEGATED"
    assert capability_plan["mode_resolution"]["concurrency_cap"] == 4
    assert result["telemetry"]["parallelism_cap_source"] == "UNBOUND_SWARM_CAP_IGNORED"


@pytest.mark.parametrize("invalid_cap", [0, True, 15, "4"])
def test_invalid_swarm_concurrency_cap_fails_closed(invalid_cap: object) -> None:
    contracts, registry, budget = _contracts()
    with pytest.raises((TypeError, ValueError)):
        plan_agentic_workflow(
            task_profile=_task(),
            specialist_authority_view=contracts["authority_view"],
            specialist_registry=registry,
            execution_budget=budget,
            swarm_context={
                "swarm_mode": "STANDARD",
                "swarm_concurrency_cap": invalid_cap,
            },
        )


def test_plan_agentic_workflow_blocks_mandatory_unverified_model_and_self_review() -> None:
    contracts, registry, budget = _contracts()
    blocked_model = plan_agentic_workflow(
        task_profile=_task(authority_domains=["IMPLEMENTATION"], implementation_required=True),
        specialist_authority_view=contracts["authority_view"],
        specialist_registry=registry,
        execution_budget=budget,
        capability_context={
            **_bound_context("awf-cap-2", "IMPLEMENT"),
            "model_evidence": ModelEvidence(
                requested_model="gpt-6-luna",
                requirement_kind=ModelRequirementKind.MANDATORY_VERIFIED,
                verification_status=ModelVerificationStatus.NOT_OBSERVABLE,
            ),
            "specialist_availability": {"ponytail": "VERIFIED_AVAILABLE"},
        },
        trusted_evidence_port=_VerifiedAvailabilityEvidencePort(
            model_evidence=ModelEvidence(
                requested_model="gpt-6-luna",
                requirement_kind=ModelRequirementKind.MANDATORY_VERIFIED,
                verification_status=ModelVerificationStatus.NOT_OBSERVABLE,
            ),
        ),
    )
    assert blocked_model["capability_execution_plan"]["routes"]["ponytail"]["status"] == "BLOCKED_POLICY"

    self_review = plan_agentic_workflow(
        task_profile=_task(authority_domains=["SECURITY"], validation_required=True),
        specialist_authority_view=contracts["authority_view"],
        specialist_registry=registry,
        execution_budget=budget,
        capability_context={
            **_bound_context("awf-cap-3", "QUALIFICATION"),
            "specialist_availability": {"cipher": "VERIFIED_AVAILABLE"},
            "independent_review_roles": ["cipher"],
            "implementation_author": "cipher",
            "candidate_sha": SHA_A,
            "worktree_clean": True,
            "pre_push_security_passed": True,
            "local_tests_passed": True,
            "local_tests_sha": SHA_A,
            "hosted_ci_passed": True,
            "hosted_ci_sha": SHA_A,
            "independent_review_passed": False,
        },
        trusted_evidence_port=_VerifiedAvailabilityEvidencePort(
            stage_gate_facts={"implementation_author": "cipher", "independent_review_roles": ["cipher"]},
        ),
    )
    assert self_review["capability_execution_plan"]["routes"]["cipher"]["status"] == "REVIEW_REQUIRED"
    assert self_review["capability_execution_plan"]["routes"]["cipher"]["fallback_reason"] == "SELF_APPROVAL_PROHIBITED"
    assert self_review["capability_execution_plan"]["stage_gate"]["allowed"] is False


def test_plan_agentic_workflow_from_intake_with_model_conflict() -> None:
    contracts, registry, budget = _contracts()
    result = plan_agentic_workflow_from_intake(
        prompt="Implement a small fix",
        metadata={"risk_level": "LOW"},
        current_source_identity="source://local",
        derivation_policy=contracts["derivation_policy"],
        specialist_authority_view=contracts["authority_view"],
        specialist_registry=registry,
        execution_budget=budget,
        capability_context={
            "task_id": "awf-intake-1",
            "stage": "IMPLEMENT",
            "evaluated_at": "2026-12-05T14:00:00Z",
            "model_candidates": [
                ModelInstructionCandidate(InstructionAuthorityLevel.REPO_LOCAL_POLICY, "terra", "light", "AGENTS.md"),
                ModelInstructionCandidate(InstructionAuthorityLevel.REPO_LOCAL_POLICY, "sol", "low", "CLAUDE.md"),
            ],
        },
    )
    cap_plan = result["capability_execution_plan"]
    assert cap_plan["model_precedence_status"] == "POLICY_CONFLICT"
    assert cap_plan["mode_resolution"]["action"] == "PROMPT_ONCE"


def _evidence(**overrides: Any) -> TrustedRuntimeEvidence:
    values: dict[str, Any] = {
        "run_id": "run-evidence",
        "invocation_id": "invocation-evidence",
        "candidate_sha": SHA_A,
        "candidate_tree": TREE_A,
        "operation": "PLAN_AGENTIC_WORKFLOW",
        "stage": "IMPLEMENT",
        "attestation_source": "TRUSTED_RUNTIME",
        "observed_at": "2026-12-05T14:00:00Z",
        "expires_at": "2026-12-05T15:00:00Z",
        "receipt_digest_sha256": "0" * 64,
        "specialist_availability": {"ponytail": "VERIFIED_AVAILABLE"},
    }
    values.update(overrides)
    requested_digest = values.pop("receipt_digest_sha256")
    evidence = TrustedRuntimeEvidence(**values, receipt_digest_sha256="0" * 64)
    digest = evidence.compute_receipt_digest()
    if requested_digest != "0" * 64:
        digest = requested_digest
    return replace(evidence, receipt_digest_sha256=digest)


def _verify(evidence: TrustedRuntimeEvidence, *, evaluated_at: str, replay_guard=None):
    return verify_trusted_runtime_evidence(
        evidence,
        expected_run_id="run-evidence",
        expected_invocation_id="invocation-evidence",
        expected_candidate_sha=SHA_A,
        expected_candidate_tree=TREE_A,
        expected_operation="PLAN_AGENTIC_WORKFLOW",
        expected_stage="IMPLEMENT",
        evaluated_at=evaluated_at,
        replay_guard=replay_guard,
    )


def test_trusted_runtime_evidence_deep_freezes_nested_stage_gate_facts() -> None:
    nested_list = ["before"]
    nested_set = {"original"}
    nested_mapping = {
        "items": nested_list,
        "labels": nested_set,
        "scalar": "unchanged",
    }
    caller_facts = {"nested": nested_mapping}
    evidence = _evidence(stage_gate_facts=caller_facts)
    digest_before_mutation = evidence.compute_receipt_digest()

    nested_mapping["added"] = "caller mutation"
    nested_list.append("after")
    nested_set.add("added")
    caller_facts["new"] = "caller mutation"

    frozen_nested = evidence.stage_gate_facts["nested"]
    assert frozen_nested["items"] == ("before",)
    assert frozen_nested["labels"] == frozenset({"original"})
    assert frozen_nested["scalar"] == "unchanged"
    assert "added" not in frozen_nested
    assert "new" not in evidence.stage_gate_facts
    assert evidence.compute_receipt_digest() == digest_before_mutation
    with pytest.raises(TypeError):
        frozen_nested["scalar"] = "changed"


@pytest.mark.parametrize(
    "change",
    [
        {"run_id": "another-run"},
        {"invocation_id": "another-invocation"},
        {"candidate_sha": "d" * 40},
        {"candidate_tree": "e" * 64},
        {"operation": "OTHER_OPERATION"},
        {"stage": "QUALIFICATION"},
        {"attestation_source": "SELF_REPORTED"},
        {"expires_at": "2026-12-05T14:00:00Z"},
    ],
)
def test_trusted_runtime_evidence_rejects_invalid_binding_or_attestation(change: dict[str, Any]) -> None:
    valid, _ = _verify(_evidence(**change), evaluated_at="2026-12-05T14:30:00Z")
    assert valid is False


def test_trusted_runtime_evidence_rejects_replayed_receipt_digest() -> None:
    evidence = _evidence()
    guard = InMemoryEvidenceReplayGuard()
    evaluated_at = "2026-12-05T14:30:00Z"
    assert _verify(evidence, evaluated_at=evaluated_at, replay_guard=guard)[0] is True
    assert _verify(evidence, evaluated_at=evaluated_at, replay_guard=guard)[0] is False


def test_trusted_runtime_evidence_rejects_untrusted_attestation_source() -> None:
    valid, reason = _verify(
        _evidence(attestation_source="arbitrary_plugin"),
        evaluated_at="2026-12-05T14:30:00Z",
    )
    assert valid is False
    assert reason == "TRUSTED_RUNTIME_EVIDENCE_UNTRUSTED_SOURCE"


def test_trusted_runtime_evidence_rejects_tampered_receipt_digest() -> None:
    valid, reason = _verify(
        _evidence(receipt_digest_sha256="f" * 64),
        evaluated_at="2026-12-05T14:30:00Z",
    )
    assert valid is False
    assert reason == "TRUSTED_RUNTIME_EVIDENCE_DIGEST_MISMATCH"


def test_trusted_policy_fields_cannot_be_downgraded_by_capability_context() -> None:
    contracts, registry, budget = _contracts()
    base_context = _bound_context("trusted-policy-fields", "IMPLEMENT")

    route_only = plan_agentic_workflow(
        task_profile=_task(authority_domains=["IMPLEMENTATION"], implementation_required=True),
        specialist_authority_view=contracts["authority_view"],
        specialist_registry=registry,
        execution_budget=budget,
        capability_context={**base_context, "route_only_specialists": []},
        trusted_evidence_port=_VerifiedAvailabilityEvidencePort(
            stage_gate_facts={"route_only_specialists": ["ponytail"]},
        ),
    )
    assert route_only["capability_execution_plan"]["routes"]["ponytail"]["status"] == "ROUTE_ACKNOWLEDGED"

    review_required = plan_agentic_workflow(
        task_profile=_task(authority_domains=["SECURITY"], validation_required=True),
        specialist_authority_view=contracts["authority_view"],
        specialist_registry=registry,
        execution_budget=budget,
        capability_context={**_bound_context("trusted-review-role", "IMPLEMENT"), "independent_review_roles": []},
        trusted_evidence_port=_VerifiedAvailabilityEvidencePort(
            stage_gate_facts={"independent_review_roles": ["cipher"]},
        ),
    )
    assert review_required["capability_execution_plan"]["routes"]["cipher"]["status"] == "EXECUTION_STARTED"

    restricted = plan_agentic_workflow(
        task_profile=_task(authority_domains=["IMPLEMENTATION"], implementation_required=True),
        specialist_authority_view=contracts["authority_view"],
        specialist_registry=registry,
        execution_budget=budget,
        capability_context={**_bound_context("trusted-restriction", "IMPLEMENT"), "higher_priority_restriction": None},
        trusted_evidence_port=_VerifiedAvailabilityEvidencePort(
            stage_gate_facts={"higher_priority_restriction": "trusted security restriction"},
        ),
    )
    assert restricted["capability_execution_plan"]["routes"]["ponytail"]["status"] == "BLOCKED_POLICY"

    caller_route_only = plan_agentic_workflow(
        task_profile=_task(authority_domains=["IMPLEMENTATION"], implementation_required=True),
        specialist_authority_view=contracts["authority_view"],
        specialist_registry=registry,
        execution_budget=budget,
        capability_context={
            **_bound_context("caller-route-only-ignored", "IMPLEMENT"),
            "route_only_specialists": ["ponytail"],
        },
        trusted_evidence_port=_VerifiedAvailabilityEvidencePort(stage_gate_facts={}),
    )
    assert caller_route_only["capability_execution_plan"]["routes"]["ponytail"]["status"] == "EXECUTION_STARTED"

    caller_review_role = plan_agentic_workflow(
        task_profile=_task(authority_domains=["SECURITY"], validation_required=True),
        specialist_authority_view=contracts["authority_view"],
        specialist_registry=registry,
        execution_budget=budget,
        capability_context={
            **_bound_context("caller-review-role-ignored", "IMPLEMENT"),
            "independent_review_roles": ["cipher"],
        },
        trusted_evidence_port=_VerifiedAvailabilityEvidencePort(
            stage_gate_facts={"implementation_author": "ponytail"},
        ),
    )
    assert caller_review_role["capability_execution_plan"]["routes"]["cipher"]["status"] == "EXECUTION_STARTED"

    caller_restriction = plan_agentic_workflow(
        task_profile=_task(authority_domains=["IMPLEMENTATION"], implementation_required=True),
        specialist_authority_view=contracts["authority_view"],
        specialist_registry=registry,
        execution_budget=budget,
        capability_context={
            **_bound_context("caller-restriction-ignored", "IMPLEMENT"),
            "higher_priority_restriction": "caller restriction",
        },
        trusted_evidence_port=_VerifiedAvailabilityEvidencePort(stage_gate_facts={}),
    )
    assert caller_restriction["capability_execution_plan"]["routes"]["ponytail"]["status"] == "EXECUTION_STARTED"


def test_raw_spoofed_capability_context_fails_closed() -> None:
    contracts, registry, budget = _contracts()
    result = plan_agentic_workflow(
        task_profile=_task(authority_domains=["IMPLEMENTATION"], implementation_required=True),
        specialist_authority_view=contracts["authority_view"],
        specialist_registry=registry,
        execution_budget=budget,
        capability_context={
            **_bound_context("spoofed-capability", "DRAFT_DELIVERY"),
            "specialist_availability": {"ponytail": "VERIFIED_AVAILABLE"},
            "model_evidence": ModelEvidence(
                requested_model="gpt-6-luna",
                requirement_kind=ModelRequirementKind.MANDATORY_VERIFIED,
                verification_status=ModelVerificationStatus.VERIFIED_MATCH,
                attestation_source="TRUSTED_RUNTIME",
                observed_runtime_model="gpt-6-luna",
            ),
            "worktree_clean": True,
            "pre_push_security_passed": True,
            "local_tests_passed": True,
            "local_tests_sha": SHA_A,
            "non_force_push_authorized": True,
            "stage_gate_facts": {"allowed": True, "qualified": True},
        },
    )
    cap_plan = result["capability_execution_plan"]
    assert cap_plan["routes"]["ponytail"]["status"] == "BLOCKED_CAPABILITY"
    assert cap_plan["routes"]["ponytail"]["actual_executor"] is None
    assert cap_plan["stage_gate"]["allowed"] is False


def test_trusted_runtime_evidence_validation_type_and_missing_branches() -> None:
    valid_values = {
        "run_id": "run-evidence",
        "invocation_id": "invocation-evidence",
        "candidate_sha": SHA_A,
        "candidate_tree": TREE_A,
        "operation": "PLAN_AGENTIC_WORKFLOW",
        "stage": "IMPLEMENT",
        "attestation_source": "TRUSTED_RUNTIME",
        "observed_at": "2026-12-05T14:00:00Z",
        "expires_at": "2026-12-05T15:00:00Z",
        "receipt_digest_sha256": "0" * 64,
        "specialist_availability": {"ponytail": "VERIFIED_AVAILABLE"},
    }
    with pytest.raises(TypeError):
        TrustedRuntimeEvidence(**{**valid_values, "specialist_availability": "not-a-mapping"})
    with pytest.raises(TypeError):
        TrustedRuntimeEvidence(**{**valid_values, "model_evidence": "not-model-evidence"})
    with pytest.raises(TypeError):
        TrustedRuntimeEvidence(**{**valid_values, "stage_gate_facts": "not-a-mapping"})

    assert _verify(None, evaluated_at="2026-12-05T14:30:00Z") == (
        False,
        "TRUSTED_RUNTIME_EVIDENCE_MISSING",
    )
    assert _verify("bad", evaluated_at="2026-12-05T14:30:00Z") == (
        False,
        "TRUSTED_RUNTIME_EVIDENCE_INVALID",
    )


def test_agentic_workflow_and_runtime_executor_edge_branches() -> None:
    contracts, registry, budget = _contracts()
    plan_agentic_workflow(
        task_profile=_task(authority_domains=["IMPLEMENTATION"], implementation_required=True),
        specialist_authority_view=contracts["authority_view"],
        specialist_registry=registry,
        execution_budget=budget,
        capability_context={
            **_bound_context("awf-edge-mode", "IMPLEMENT"),
            "mode_state": OrchestrationModeState(
                selected_mode="DELEGATED",
                concurrency_cap=1,
                established=True,
                prompt_count=0,
            ),
        },
        trusted_evidence_port=_VerifiedAvailabilityEvidencePort(
            stage_gate_facts={
                "equivalent_executors": "not-a-mapping",
                "authorized_direct_roots": "not-a-mapping",
            },
        ),
    )

    environment = build_delegation_environment()
    assert environment.executor.active_composition is None
    assert environment.executor.active_metadata is None
    active = _ACTIVE_RUNTIME_EXECUTIONS.get()
    token = _ACTIVE_RUNTIME_EXECUTIONS.set(
        (*active, (object(), environment.composition, {}))
    )
    try:
        assert environment.executor.active_composition is None
        assert environment.executor.active_metadata is None
    finally:
        _ACTIVE_RUNTIME_EXECUTIONS.reset(token)

    executor = SpecialistRuntimeExecutor(
        environment.executor._skill_registry,
        environment.executor._router,
        environment.executor._governance,
        environment.executor._context_assembler,
        environment.composition,
    )
    executor._execution_engine = object()
    pending_token = executor._pending_execution.set(object())
    try:
        result = executor._execute_specialist(
            "codex",
            RouteDecision("security-check", "cipher", True, "test"),
            ValidationResult(True, "VALIDATED", (), ()),
        )
    finally:
        executor._pending_execution.reset(pending_token)
    assert result.reason_code == "ACTIVE_RUNTIME_CONTEXT_MISSING"


def test_runtime_executor_denies_unverified_evidence_before_operation() -> None:
    environment = build_delegation_environment()
    composition = replace(
        environment.composition,
        trusted_evidence_verifier=lambda **_: False,
    )

    result = environment.executor._execute(
        environment.adapter,
        "ponytail child work",
        {"governance_validated": True},
        composition,
        (),
        None,
    )

    assert result.terminal_result is not None
    assert result.terminal_result.reason_code == "TRUSTED_EVIDENCE_VERIFICATION_DENIED"
    assert environment.operation_calls == []


def test_specialist_delegation_uses_isolated_child_runtime_context() -> None:
    environment = build_delegation_environment()
    parent_composition = environment.composition
    resolution = environment.validator.validate(
        delegation_request(environment),
        parent_composition.root_authority,
        parent_composition.capability_manifest,
    )
    executor = SpecialistRuntimeExecutor(
        environment.executor._skill_registry,
        environment.executor._router,
        environment.executor._governance,
        environment.executor._context_assembler,
        parent_composition,
    )
    active_contexts: list[tuple[str, dict[str, object] | None]] = []
    delegated_results = []

    def operation(adapter_name, route, validation):
        composition = executor.active_composition
        assert composition is not None
        active_contexts.append((composition.run_identity.run_id, executor.active_metadata))
        if composition.run_identity.run_id == parent_composition.run_identity.run_id:
            delegated_results.append(
                executor.execute_delegated(
                    environment.adapter,
                    "delegated child work",
                    resolution,
                )
            )
        return RuntimeOperationResult(
            LifecycleState.COMPLETED,
            "execution complete",
            "EXECUTION_COMPLETED",
        )

    executor._operation = operation
    parent_metadata = {
        "governance_validated": True,
        "dry_run": True,
        "secret": "must-not-inherit",
    }
    result = executor._execute(
        environment.adapter,
        "parent work",
        parent_metadata,
        parent_composition,
        (),
        None,
    )

    assert result.success is True
    assert len(delegated_results) == 1 and delegated_results[0].success is True
    assert active_contexts == [
        ("parent-run", parent_metadata),
        ("child-run", {"governance_validated": True}),
    ]
    assert executor.composition is parent_composition
    assert parent_composition.run_identity.run_id == "parent-run"
    assert parent_metadata == {
        "governance_validated": True,
        "dry_run": True,
        "secret": "must-not-inherit",
    }
