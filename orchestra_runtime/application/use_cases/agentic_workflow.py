from __future__ import annotations

from typing import Any, Iterable, Mapping

from ...domain.adaptive import (
    TaskProfile,
    build_selection_trace,
    derive_task_profile,
    minimum_task_audit_depth,
    parse_authority_view,
    select_agentic_workflow,
)
from ...domain.adaptive.agentic_workflow import (
    _build_candidate_freshness_binding,
    _resolve_assurance_requirement_union,
)
from ...domain.adaptive.intake import _reconcile_task_profile_claim
from ...domain.execution.capability_execution import (
    CapabilityAvailabilityState,
    InMemoryEvidenceReplayGuard,
    ModelEvidence,
    ModelInstructionCandidate,
    ModelVerificationStatus,
    ScopedOwnerException,
    resolve_model_instruction_precedence,
    TrustedRuntimeEvidence,
    TrustedRuntimeEvidencePort,
    verify_trusted_runtime_evidence,
)
from ...domain.orchestration.capability_routing import (
    ExecutionStage,
    ModeResolution,
    OrchestrationModeState,
    evaluate_stage_gate,
    resolve_orchestration_mode,
    select_capability_aware_route,
    should_refresh_capabilities,
)
from ...domain.orchestration.execution_efficiency import validate_execution_budget


_TRUSTED_RUNTIME_EVIDENCE_REPLAY_GUARD = InMemoryEvidenceReplayGuard()


def _validate_registry(
    specialist_registry: Mapping[str, Any],
    authority_slugs: set[str],
) -> None:
    raw_specialists = specialist_registry.get("specialists")
    if not isinstance(raw_specialists, list):
        raise TypeError("specialist registry specialists must be a list")
    registry_slugs = {
        str(item.get("slug", "")).strip().casefold()
        for item in raw_specialists
        if isinstance(item, Mapping)
    }
    if registry_slugs != authority_slugs:
        raise ValueError(
            "authority view and canonical specialist registry must have identical specialist sets"
        )


def _resolve_mode_resolution(capability_context: Mapping[str, Any]) -> ModeResolution:
    mode_state = capability_context.get("mode_state")
    if not isinstance(mode_state, OrchestrationModeState):
        established_mode = capability_context.get("established_mode")
        mode_state = OrchestrationModeState(
            selected_mode=established_mode,
            concurrency_cap=capability_context.get("concurrency_cap"),
            established=bool(established_mode),
            prompt_count=int(capability_context.get("mode_prompt_count", 0)),
        )
    return resolve_orchestration_mode(
        mode_state,
        requested_mode=capability_context.get("requested_mode"),
        requested_cap=capability_context.get("requested_cap"),
    )


def _resolve_swarm_parallelism(
    swarm_context: Mapping[str, Any] | None,
) -> tuple[str | None, int | None, str]:
    context = swarm_context or {}
    raw_mode = context.get("swarm_mode")
    raw_cap = context.get("swarm_concurrency_cap")
    if raw_mode is None:
        disposition = (
            "UNBOUND_SWARM_CAP_IGNORED"
            if raw_cap is not None
            else "SWARM_MODE_NOT_SELECTED"
        )
        return None, None, disposition
    if not isinstance(raw_mode, str):
        raise TypeError("swarm_mode must be a string")
    mode = raw_mode.strip().upper()
    if mode not in {"SAVER", "STANDARD", "EXTREME"}:
        raise ValueError("swarm_mode must be SAVER, STANDARD, or EXTREME")
    if raw_cap is None:
        return mode, None, "SWARM_CAP_UNKNOWN"
    if isinstance(raw_cap, bool) or not isinstance(raw_cap, int):
        raise TypeError("swarm_concurrency_cap must be an integer")
    if raw_cap < 1:
        raise ValueError("swarm_concurrency_cap must be positive")
    return mode, raw_cap, "EXPLICIT_SWARM_CAP"


def _build_capability_execution_plan(
    *,
    required_specialists: tuple[str, ...],
    capability_context: Mapping[str, Any],
    trusted_evidence_port: TrustedRuntimeEvidencePort | None = None,
    mode_resolution: ModeResolution | None = None,
) -> dict[str, Any]:
    evaluated_at = str(capability_context.get("evaluated_at") or "2026-12-05T00:00:00Z")
    task_id = str(capability_context.get("task_id") or "awf-task")
    stage_raw = capability_context.get("stage", ExecutionStage.IMPLEMENT.value)
    stage = stage_raw if isinstance(stage_raw, ExecutionStage) else ExecutionStage(str(stage_raw))

    expected_evidence = {
        "run_id": capability_context.get("run_id"),
        "invocation_id": capability_context.get("invocation_id"),
        "candidate_sha": capability_context.get("candidate_sha"),
        "candidate_tree": capability_context.get("candidate_tree"),
        "operation": capability_context.get("operation"),
        "stage": stage.value,
    }
    trusted_evidence: TrustedRuntimeEvidence | None = None
    evidence_verified = False
    if trusted_evidence_port is not None and all(
        isinstance(value, str) and value.strip() for value in expected_evidence.values()
    ):
        try:
            trusted_evidence = trusted_evidence_port.resolve_evidence(**expected_evidence)
            evidence_verified, _ = verify_trusted_runtime_evidence(
                trusted_evidence,
                expected_run_id=expected_evidence["run_id"],
                expected_invocation_id=expected_evidence["invocation_id"],
                expected_candidate_sha=expected_evidence["candidate_sha"],
                expected_candidate_tree=expected_evidence["candidate_tree"],
                expected_operation=expected_evidence["operation"],
                expected_stage=expected_evidence["stage"],
                evaluated_at=evaluated_at,
                replay_guard=_TRUSTED_RUNTIME_EVIDENCE_REPLAY_GUARD,
            )
        except Exception:
            trusted_evidence = None
            evidence_verified = False
    trusted_facts: Mapping[str, Any] = (
        trusted_evidence.stage_gate_facts
        if evidence_verified and trusted_evidence is not None
        else {}
    )

    if mode_resolution is None:
        mode_resolution = _resolve_mode_resolution(capability_context)

    refresh_needed = should_refresh_capabilities(
        snapshot_available=bool(capability_context.get("snapshot_available", False)),
        trigger=capability_context.get("discovery_trigger"),
        cached_observations=capability_context.get("cached_observations", ()),
        current_identities=capability_context.get("current_identities", ()),
        evaluated_at=evaluated_at,
    )

    candidates_raw = capability_context.get("model_candidates", ())
    candidates = tuple(
        c if isinstance(c, ModelInstructionCandidate) else ModelInstructionCandidate(**c)
        for c in candidates_raw
    )
    precedence = resolve_model_instruction_precedence(candidates)

    model_evidence = (
        trusted_evidence.model_evidence
        if evidence_verified and trusted_evidence is not None
        else None
    )
    if not isinstance(model_evidence, ModelEvidence):
        model_evidence = ModelEvidence(verification_status=ModelVerificationStatus.NOT_OBSERVABLE)

    exception = trusted_facts.get("owner_exception")
    if isinstance(exception, Mapping):
        exception = ScopedOwnerException(**exception)
    if not isinstance(exception, ScopedOwnerException):
        exception = None

    availability_map: Mapping[str, Any] = (
        trusted_evidence.specialist_availability
        if evidence_verified and trusted_evidence is not None
        else {}
    )
    equivalent_map = trusted_facts.get("equivalent_executors", {})
    root_map = trusted_facts.get("authorized_direct_roots", {})
    if not isinstance(equivalent_map, Mapping):
        equivalent_map = {}
    if not isinstance(root_map, Mapping):
        root_map = {}
    route_only_raw = trusted_facts.get("route_only_specialists", ())
    route_only_set = (
        set(route_only_raw)
        if isinstance(route_only_raw, (list, tuple, set, frozenset))
        else set()
    )
    review_roles_raw = trusted_facts.get("independent_review_roles", ())
    review_roles = (
        set(review_roles_raw)
        if isinstance(review_roles_raw, (list, tuple, set, frozenset))
        else set()
    )
    impl_author = trusted_facts.get("implementation_author")
    higher_restriction_raw = trusted_facts.get("higher_priority_restriction")
    higher_restriction = higher_restriction_raw if isinstance(higher_restriction_raw, str) else None

    routes: dict[str, dict[str, Any]] = {}
    for role in required_specialists:
        avail_raw = availability_map.get(role, CapabilityAvailabilityState.UNKNOWN)
        avail = (
            avail_raw
            if isinstance(avail_raw, CapabilityAvailabilityState)
            else CapabilityAvailabilityState(str(avail_raw))
        )
        decision = select_capability_aware_route(
            accountable_role=role,
            task_id=task_id,
            stage=stage,
            preferred_availability=avail,
            model_evidence=model_evidence,
            evaluated_at=evaluated_at,
            equivalent_executor=equivalent_map.get(role),
            authorized_direct_root=root_map.get(role),
            implementation_author=impl_author,
            requires_independent_review=role in review_roles,
            route_only_surface=role in route_only_set,
            exception=exception,
            higher_priority_restriction=higher_restriction,
        )
        routes[role] = {
            "conductor_dispatched": decision.conductor_dispatched,
            "accountable_role": decision.accountable_role,
            "actual_executor": decision.actual_executor,
            "route_kind": decision.route_kind.value,
            "status": decision.status.value,
            "fallback_reason": decision.fallback_reason,
            "blocking_gate": decision.blocking_gate,
            "next_eligible_action": decision.next_eligible_action,
        }

    stage_gate = None
    if capability_context.get("candidate_sha"):
        gate_candidate_sha = (
            trusted_evidence.candidate_sha
            if evidence_verified and trusted_evidence is not None
            else str(capability_context["candidate_sha"])
        )
        gate_eval = evaluate_stage_gate(
            stage=stage,
            candidate_sha=gate_candidate_sha,
            worktree_clean=trusted_facts.get("worktree_clean") is True,
            pre_push_security_passed=trusted_facts.get("pre_push_security_passed") is True,
            local_tests_passed=trusted_facts.get("local_tests_passed") is True,
            local_tests_sha=trusted_facts.get("local_tests_sha"),
            hosted_ci_passed=trusted_facts.get("hosted_ci_passed") is True,
            hosted_ci_sha=trusted_facts.get("hosted_ci_sha"),
            independent_review_passed=trusted_facts.get("independent_review_passed") is True,
            independent_review_sha=trusted_facts.get("independent_review_sha"),
            non_force_push_authorized=trusted_facts.get("non_force_push_authorized") is True,
            owner_protected_approval=trusted_facts.get("owner_protected_approval") is True,
        )
        stage_gate = {
            "stage": gate_eval.stage.value,
            "allowed": gate_eval.allowed,
            "qualified": gate_eval.qualified,
            "candidate_sha": gate_eval.candidate_sha,
            "blocking_gates": list(gate_eval.blocking_gates),
            "next_eligible_action": gate_eval.next_eligible_action,
        }

    return {
        "mode_resolution": {
            "action": mode_resolution.action,
            "mode": mode_resolution.mode,
            "concurrency_cap": mode_resolution.concurrency_cap,
            "retained": mode_resolution.retained,
            "reason_code": mode_resolution.reason_code,
        },
        "capability_refresh_needed": refresh_needed,
        "model_precedence_status": precedence.status,
        "routes": routes,
        "stage_gate": stage_gate,
    }


def _plan(
    *,
    task: TaskProfile,
    specialist_authority_view: Mapping[str, Any],
    specialist_registry: Mapping[str, Any],
    execution_budget: Mapping[str, Any],
    source: str,
    matched_signals: Iterable[dict[str, object]] = (),
    derivation_reasons: Iterable[str] = (),
    risk_reconciliation: Mapping[str, object] | None = None,
    capability_context: Mapping[str, Any] | None = None,
    swarm_context: Mapping[str, Any] | None = None,
    trusted_evidence_port: TrustedRuntimeEvidencePort | None = None,
) -> dict[str, Any]:
    authorities = parse_authority_view(specialist_authority_view)
    budget = validate_execution_budget(execution_budget)
    _validate_registry(specialist_registry, set(authorities))

    mode_resolution = (
        _resolve_mode_resolution(capability_context)
        if capability_context is not None
        else None
    )
    swarm_mode, parallelism_cap, parallelism_cap_source = _resolve_swarm_parallelism(
        swarm_context
    )
    profile, critic = select_agentic_workflow(
        task,
        authorities,
        budget,
        parallelism_cap=parallelism_cap,
    )
    risk_depth_floor = minimum_task_audit_depth(task)
    task_risk_floor = {
        "source": "TASK_PROFILE_RISK_LEVEL",
        "risk_level": task.risk_level,
        "audit_depth": risk_depth_floor,
        "targeted_verification_required": risk_depth_floor != "LIGHT",
    }
    requirement_union = _resolve_assurance_requirement_union(task_risk_floor)
    if risk_reconciliation is None:
        risk_reconciliation = {
            "declared_profile_risk": task.risk_level,
            "derived_prompt_risk": None,
            "resolved_risk": task.risk_level,
            "resolution": "DECLARED_PROFILE_ONLY",
            "profile_claims_untrusted": True,
        }
    parallel_peak = max((len(group) for group in profile.parallel_groups), default=1)
    trace = build_selection_trace(
        task=task,
        profile=profile,
        source=source,
        matched_signals=matched_signals,
        derivation_reasons=derivation_reasons,
    )
    return {
        "task_profile": task.to_dict(),
        "task_profile_source": source,
        "assurance_plan": {
            "schema_version": "orchestra.agentic-assurance-plan.v2",
            "composition_contract": "machine/adaptive/evidence-gated-decision-hierarchy.v1.json",
            "composition_contract_version": "orchestra.evidence-gated-decision-hierarchy.v1",
            "risk_level": task.risk_level,
            "risk_reconciliation": dict(risk_reconciliation),
            "task_risk_floor": task_risk_floor,
            "requirement_resolution_state": requirement_union["resolution_state"],
            "resolved_assurance_requirements": requirement_union[
                "resolved_assurance_requirements"
            ],
            "known_requirement_union": requirement_union["known_requirement_union"],
            "requirement_sources": requirement_union["required_sources"],
            "available_requirement_sources": requirement_union["available_sources"],
            "unresolved_requirement_sources": requirement_union["unresolved_sources"],
            "targeted_verification_required": requirement_union[
                "targeted_verification_required"
            ],
            "candidate_freshness": _build_candidate_freshness_binding(None),
            "assessor_may_self_verify": False,
            "evidence_sufficiency_owner": (
                "overseer"
                if requirement_union["targeted_verification_required"] is not False
                else None
            ),
            "authority_model": "EVIDENCE_ONLY_NON_AUTHORIZING",
            "may_authorize": False,
            "is_authorization_source": False,
        },
        "workflow_profile": profile.to_dict(),
        "critic_contract": None if critic is None else critic.to_dict(),
        "selection_trace": trace,
        "telemetry": {
            "specialist_count": len(profile.required_specialists),
            "pattern_count": len(profile.selected_patterns),
            "parallel_specialist_peak": parallel_peak,
            "max_parallel_specialists": profile.max_parallel_specialists,
            "swarm_mode": swarm_mode,
            "parallelism_cap_source": parallelism_cap_source,
            "human_gate_required": profile.human_gate_required,
            "topology_effective": profile.topology_effective,
            "reentry_specialist_count": len(task.reentry_specialists),
            "task_profile_source": source,
        },
        "authority_rule": "WORKFLOW_TOPOLOGY_CHANGE != AUTHORITY_EXPANSION",
        **(
            {
                "capability_execution_plan": _build_capability_execution_plan(
                    required_specialists=profile.required_specialists,
                    capability_context=capability_context,
                    trusted_evidence_port=trusted_evidence_port,
                    mode_resolution=mode_resolution,
                )
            }
            if capability_context is not None
            else {}
        ),
    }


def plan_agentic_workflow(
    *,
    task_profile: Mapping[str, Any],
    specialist_authority_view: Mapping[str, Any],
    specialist_registry: Mapping[str, Any],
    execution_budget: Mapping[str, Any],
    capability_context: Mapping[str, Any] | None = None,
    swarm_context: Mapping[str, Any] | None = None,
    trusted_evidence_port: TrustedRuntimeEvidencePort | None = None,
) -> dict[str, Any]:
    """Build an execution-effective topology from an explicit structured TaskProfile."""

    task = TaskProfile.from_mapping(task_profile)
    return _plan(
        task=task,
        specialist_authority_view=specialist_authority_view,
        specialist_registry=specialist_registry,
        execution_budget=execution_budget,
        source="STRUCTURED_TASK_PROFILE",
        derivation_reasons=("STRUCTURED_TASK_PROFILE_ACCEPTED",),
        capability_context=capability_context,
        swarm_context=swarm_context,
        trusted_evidence_port=trusted_evidence_port,
    )


def plan_agentic_workflow_from_intake(
    *,
    prompt: str,
    metadata: Mapping[str, Any],
    current_source_identity: str,
    derivation_policy: Mapping[str, Any],
    specialist_authority_view: Mapping[str, Any],
    specialist_registry: Mapping[str, Any],
    execution_budget: Mapping[str, Any],
    task_profile_claim: Mapping[str, Any] | None = None,
    capability_context: Mapping[str, Any] | None = None,
    swarm_context: Mapping[str, Any] | None = None,
    trusted_evidence_port: TrustedRuntimeEvidencePort | None = None,
) -> dict[str, Any]:
    """Derive a TaskProfile from ordinary intake and build the authority-safe topology."""

    derivation = derive_task_profile(
        prompt=prompt,
        metadata=metadata,
        current_source_identity=current_source_identity,
        policy=derivation_policy,
    )
    task = derivation.task_profile
    source = "DERIVED_INTAKE"
    reasons = list(derivation.derivation_reasons)
    if task_profile_claim is None:
        risk_reconciliation = {
            "declared_profile_risk": None,
            "derived_prompt_risk": task.risk_level,
            "resolved_risk": task.risk_level,
            "resolution": "MAXIMUM_APPLICABLE_RISK",
            "profile_claims_untrusted": False,
        }
    else:
        claim = TaskProfile.from_mapping(task_profile_claim)
        risk_reconciliation = {
            "declared_profile_risk": claim.risk_level,
            "derived_prompt_risk": task.risk_level,
            "resolved_risk": max(
                (claim.risk_level, task.risk_level),
                key=("LOW", "MEDIUM", "HIGH", "CRITICAL").index,
            ),
            "resolution": "MAXIMUM_APPLICABLE_RISK",
            "profile_claims_untrusted": True,
        }
        task = _reconcile_task_profile_claim(task, claim)
        reasons.append("UNTRUSTED_TASK_PROFILE_CLAIM_RECONCILED_UPWARD")
    return _plan(
        task=task,
        specialist_authority_view=specialist_authority_view,
        specialist_registry=specialist_registry,
        execution_budget=execution_budget,
        source=source,
        matched_signals=(item.to_dict() for item in derivation.matched_signals),
        derivation_reasons=reasons,
        risk_reconciliation=risk_reconciliation,
        capability_context=capability_context,
        swarm_context=swarm_context,
        trusted_evidence_port=trusted_evidence_port,
    )


__all__ = [
    "plan_agentic_workflow",
    "plan_agentic_workflow_from_intake",
]
