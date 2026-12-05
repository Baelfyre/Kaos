"""Pure orchestration-domain contracts for capability-aware routing, stage gates, and receipts."""

# @codebase_provenance_JEO
# @codebase_rights_JEO

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Mapping

from ...shared.canonicalization import normalize_git_sha, normalize_timestamp, receipt_digest
from ..adaptive.capability_inventory import (
    CapabilityDiscoveryDisposition,
    CapabilityDiscoveryTrigger,
    CapabilityInventoryDescriptor,
    CapabilityInventoryIdentity,
    plan_capability_discovery,
)
from ..execution.capability_execution import (
    CapabilityAvailabilityState,
    ModelEvidence,
    ModelPolicyDecision,
    ScopedOwnerException,
    evaluate_model_policy,
)


class ExecutionStage(str, Enum):
    PLAN = "PLAN"
    IMPLEMENT = "IMPLEMENT"
    DEVELOPMENT_CANDIDATE = "DEVELOPMENT_CANDIDATE"
    DRAFT_DELIVERY = "DRAFT_DELIVERY"
    QUALIFICATION = "QUALIFICATION"
    PROTECTED_ACTION = "PROTECTED_ACTION"


class ExecutionReceiptStatus(str, Enum):
    ROUTE_ACKNOWLEDGED = "ROUTE_ACKNOWLEDGED"
    EXECUTION_STARTED = "EXECUTION_STARTED"
    EXECUTED_WITH_EVIDENCE = "EXECUTED_WITH_EVIDENCE"
    FAILED = "FAILED"
    BLOCKED_CAPABILITY = "BLOCKED_CAPABILITY"
    BLOCKED_POLICY = "BLOCKED_POLICY"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    REVIEW_COMPLETED = "REVIEW_COMPLETED"
    NOT_APPLICABLE_WITH_RATIONALE = "NOT_APPLICABLE_WITH_RATIONALE"


class RouteKind(str, Enum):
    SPECIALIST_EXECUTION = "SPECIALIST_EXECUTION"
    EQUIVALENT_AUTHORIZED_SPECIALIST = "EQUIVALENT_AUTHORIZED_SPECIALIST"
    AUTHORIZED_DIRECT_ROOT = "AUTHORIZED_DIRECT_ROOT"
    ROUTE_ONLY_ACKNOWLEDGMENT = "ROUTE_ONLY_ACKNOWLEDGMENT"
    MANUAL_OWNER_HANDOFF = "MANUAL_OWNER_HANDOFF"
    BLOCKED = "BLOCKED"


def _nonempty(value: object, field_name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must be a non-empty string")
    return cleaned


@dataclass(frozen=True, slots=True)
class OrchestrationModeState:
    selected_mode: str | None
    concurrency_cap: int | None
    established: bool = False
    prompt_count: int = 0


@dataclass(frozen=True, slots=True)
class ModeResolution:
    action: str
    mode: str | None
    concurrency_cap: int | None
    retained: bool
    reason_code: str


def resolve_orchestration_mode(
    state: OrchestrationModeState,
    *,
    requested_mode: str | None = None,
    requested_cap: int | None = None,
) -> ModeResolution:
    """Retain established mode throughout task; prompt once only when genuinely missing."""
    if state.established and state.selected_mode:
        return ModeResolution(
            action="RETAIN_ESTABLISHED_MODE",
            mode=state.selected_mode,
            concurrency_cap=state.concurrency_cap,
            retained=True,
            reason_code="EXISTING_MODE_RETAINED",
        )
    if requested_mode and requested_mode.strip():
        cap = requested_cap if requested_cap is not None else state.concurrency_cap
        return ModeResolution(
            action="ESTABLISH_MODE",
            mode=requested_mode.strip(),
            concurrency_cap=cap,
            retained=False,
            reason_code="OWNER_SELECTED_MODE",
        )
    if state.prompt_count == 0:
        return ModeResolution(
            action="PROMPT_ONCE",
            mode=None,
            concurrency_cap=state.concurrency_cap,
            retained=False,
            reason_code="MODE_SELECTION_REQUIRED",
        )
    return ModeResolution(
        action="BLOCKED_MISSING_MODE",
        mode=None,
        concurrency_cap=state.concurrency_cap,
        retained=False,
        reason_code="MODE_PROMPT_ALREADY_ISSUED",
    )


def classify_route_only_response(
    raw_status: str,
    *,
    applicable_rule: str | None = None,
    rationale: str | None = None,
) -> tuple[ExecutionReceiptStatus, bool]:
    """Classify route-only responses truthfully; never equate to execution or review completion."""
    normalized = _nonempty(raw_status, "raw_status").upper()
    if normalized == "NOT_REQUIRED" and applicable_rule and applicable_rule.strip() and rationale and rationale.strip():
        return ExecutionReceiptStatus.NOT_APPLICABLE_WITH_RATIONALE, False
    return ExecutionReceiptStatus.ROUTE_ACKNOWLEDGED, False


def should_refresh_capabilities(
    *,
    snapshot_available: bool,
    trigger: CapabilityDiscoveryTrigger | None,
    cached_observations: Iterable[CapabilityInventoryDescriptor] = (),
    current_identities: Iterable[CapabilityInventoryIdentity] = (),
    evaluated_at: str,
) -> bool:
    """Refresh only during preflight (missing snapshot) or when trigger/evidence warrants it."""
    if not snapshot_available:
        return True
    if trigger is None:
        return False
    plan = plan_capability_discovery(
        trigger,
        cached_observations=cached_observations,
        current_identities=current_identities,
        evaluated_at=evaluated_at,
    )
    return plan.disposition is CapabilityDiscoveryDisposition.TARGETED_DISCOVERY


@dataclass(frozen=True, slots=True)
class CapabilityRouteDecision:
    conductor_dispatched: bool
    accountable_role: str
    actual_executor: str | None
    route_kind: RouteKind
    status: ExecutionReceiptStatus
    fallback_reason: str | None
    model_decision: ModelPolicyDecision
    blocking_gate: str | None = None
    next_eligible_action: str = "PROCEED"


def select_capability_aware_route(
    *,
    accountable_role: str,
    task_id: str,
    stage: ExecutionStage,
    preferred_availability: CapabilityAvailabilityState,
    model_evidence: ModelEvidence,
    evaluated_at: str,
    equivalent_executor: str | None = None,
    authorized_direct_root: str | None = None,
    implementation_author: str | None = None,
    requires_independent_review: bool = False,
    route_only_surface: bool = False,
    exception: ScopedOwnerException | None = None,
    higher_priority_restriction: str | None = None,
) -> CapabilityRouteDecision:
    """Select smallest safe route under Conductor while preserving accountability and independence."""
    role = _nonempty(accountable_role, "accountable_role")
    role_norm = role.lower()
    author_norm = (
        implementation_author.strip().lower()
        if implementation_author and implementation_author.strip()
        else None
    )
    model_decision = evaluate_model_policy(
        model_evidence,
        task_id=task_id,
        stage=stage.value,
        evaluated_at=evaluated_at,
        exception=exception,
        higher_priority_restriction=higher_priority_restriction,
    )
    if not model_decision.allowed:
        return CapabilityRouteDecision(
            conductor_dispatched=True,
            accountable_role=role,
            actual_executor=None,
            route_kind=RouteKind.BLOCKED,
            status=ExecutionReceiptStatus.BLOCKED_POLICY,
            fallback_reason=model_decision.reason_code,
            model_decision=model_decision,
            blocking_gate="MODEL_POLICY",
            next_eligible_action="REQUEST_SCOPED_OWNER_DECISION",
        )

    if requires_independent_review:
        if preferred_availability is CapabilityAvailabilityState.VERIFIED_AVAILABLE and not route_only_surface:
            if author_norm and author_norm == role_norm:
                return CapabilityRouteDecision(
                    conductor_dispatched=True,
                    accountable_role=role,
                    actual_executor=None,
                    route_kind=RouteKind.BLOCKED,
                    status=ExecutionReceiptStatus.REVIEW_REQUIRED,
                    fallback_reason="SELF_APPROVAL_PROHIBITED",
                    model_decision=model_decision,
                    blocking_gate="INDEPENDENT_REVIEW",
                    next_eligible_action="ASSIGN_INDEPENDENT_REVIEWER",
                )
            return CapabilityRouteDecision(
                conductor_dispatched=True,
                accountable_role=role,
                actual_executor=role,
                route_kind=RouteKind.SPECIALIST_EXECUTION,
                status=ExecutionReceiptStatus.EXECUTION_STARTED,
                fallback_reason=None,
                model_decision=model_decision,
            )
        if equivalent_executor and equivalent_executor.strip() and equivalent_executor.strip().lower() != author_norm:
            return CapabilityRouteDecision(
                conductor_dispatched=True,
                accountable_role=role,
                actual_executor=equivalent_executor.strip(),
                route_kind=RouteKind.EQUIVALENT_AUTHORIZED_SPECIALIST,
                status=ExecutionReceiptStatus.EXECUTION_STARTED,
                fallback_reason=f"PREFERRED_REVIEWER_{preferred_availability.value}",
                model_decision=model_decision,
            )
        return CapabilityRouteDecision(
            conductor_dispatched=True,
            accountable_role=role,
            actual_executor=None,
            route_kind=RouteKind.MANUAL_OWNER_HANDOFF,
            status=ExecutionReceiptStatus.REVIEW_REQUIRED,
            fallback_reason="INDEPENDENT_REVIEWER_UNAVAILABLE",
            model_decision=model_decision,
            blocking_gate="INDEPENDENT_REVIEW",
            next_eligible_action="MANUAL_INDEPENDENT_REVIEW_REQUIRED",
        )

    if route_only_surface and preferred_availability is CapabilityAvailabilityState.VERIFIED_AVAILABLE:
        return CapabilityRouteDecision(
            conductor_dispatched=True,
            accountable_role=role,
            actual_executor=role,
            route_kind=RouteKind.ROUTE_ONLY_ACKNOWLEDGMENT,
            status=ExecutionReceiptStatus.ROUTE_ACKNOWLEDGED,
            fallback_reason="ROUTE_ONLY_PLUGIN_SURFACE",
            model_decision=model_decision,
            blocking_gate="EXECUTION_CAPABILITY",
            next_eligible_action="SELECT_EXECUTION_CAPABLE_FALLBACK",
        )

    if preferred_availability is CapabilityAvailabilityState.VERIFIED_AVAILABLE:
        return CapabilityRouteDecision(
            conductor_dispatched=True,
            accountable_role=role,
            actual_executor=role,
            route_kind=RouteKind.SPECIALIST_EXECUTION,
            status=ExecutionReceiptStatus.EXECUTION_STARTED,
            fallback_reason=None,
            model_decision=model_decision,
        )

    if preferred_availability is CapabilityAvailabilityState.POLICY_DENIED:
        return CapabilityRouteDecision(
            conductor_dispatched=True,
            accountable_role=role,
            actual_executor=None,
            route_kind=RouteKind.BLOCKED,
            status=ExecutionReceiptStatus.BLOCKED_POLICY,
            fallback_reason="CAPABILITY_POLICY_DENIED",
            model_decision=model_decision,
            blocking_gate="CAPABILITY_POLICY",
            next_eligible_action="STOP",
        )

    if equivalent_executor and equivalent_executor.strip():
        return CapabilityRouteDecision(
            conductor_dispatched=True,
            accountable_role=role,
            actual_executor=equivalent_executor.strip(),
            route_kind=RouteKind.EQUIVALENT_AUTHORIZED_SPECIALIST,
            status=ExecutionReceiptStatus.EXECUTION_STARTED,
            fallback_reason=f"PREFERRED_ROUTE_{preferred_availability.value}",
            model_decision=model_decision,
        )

    if authorized_direct_root and authorized_direct_root.strip() and role_norm in {"ponytail", "scribe"}:
        return CapabilityRouteDecision(
            conductor_dispatched=True,
            accountable_role=role,
            actual_executor=authorized_direct_root.strip(),
            route_kind=RouteKind.AUTHORIZED_DIRECT_ROOT,
            status=ExecutionReceiptStatus.EXECUTION_STARTED,
            fallback_reason=f"PREFERRED_ROUTE_{preferred_availability.value}",
            model_decision=model_decision,
        )

    return CapabilityRouteDecision(
        conductor_dispatched=True,
        accountable_role=role,
        actual_executor=None,
        route_kind=RouteKind.BLOCKED,
        status=ExecutionReceiptStatus.BLOCKED_CAPABILITY,
        fallback_reason=f"NO_ELIGIBLE_EXECUTOR_{preferred_availability.value}",
        model_decision=model_decision,
        blocking_gate="EXECUTION_CAPABILITY",
        next_eligible_action="MANUAL_OWNER_HANDOFF",
    )


@dataclass(frozen=True, slots=True)
class StageGateEvaluation:
    stage: ExecutionStage
    allowed: bool
    qualified: bool
    candidate_sha: str
    blocking_gates: tuple[str, ...]
    next_eligible_action: str


def evaluate_stage_gate(
    *,
    stage: ExecutionStage,
    candidate_sha: str,
    worktree_clean: bool,
    pre_push_security_passed: bool,
    local_tests_passed: bool,
    local_tests_sha: str | None = None,
    hosted_ci_passed: bool = False,
    hosted_ci_sha: str | None = None,
    independent_review_passed: bool = False,
    independent_review_sha: str | None = None,
    non_force_push_authorized: bool = False,
    owner_protected_approval: bool = False,
) -> StageGateEvaluation:
    """Evaluate stage-specific delivery gates without circular draft-CI deadlocks."""
    sha = normalize_git_sha(candidate_sha, "candidate_sha")
    blockers: list[str] = []

    if stage in {ExecutionStage.DEVELOPMENT_CANDIDATE, ExecutionStage.DRAFT_DELIVERY, ExecutionStage.QUALIFICATION, ExecutionStage.PROTECTED_ACTION}:
        if not pre_push_security_passed:
            blockers.append("PRE_PUSH_SECURITY_PRIVACY_CHECK")
        if not local_tests_passed or local_tests_sha is None or normalize_git_sha(local_tests_sha, "local_tests_sha") != sha:
            blockers.append("LOCAL_TESTS_EXACT_SHA")
        if not worktree_clean:
            blockers.append("DIRTY_WORKTREE")

    if stage is ExecutionStage.DRAFT_DELIVERY:
        if not non_force_push_authorized:
            blockers.append("NON_FORCE_PUSH_AUTHORIZATION")
        return StageGateEvaluation(
            stage=stage,
            allowed=not blockers,
            qualified=False,
            candidate_sha=sha,
            blocking_gates=tuple(blockers),
            next_eligible_action="PUSH_DRAFT_FOR_HOSTED_CI" if not blockers else "RESOLVE_PRE_PUSH_BLOCKERS",
        )

    if stage in {ExecutionStage.QUALIFICATION, ExecutionStage.PROTECTED_ACTION}:
        if not hosted_ci_passed or hosted_ci_sha is None or normalize_git_sha(hosted_ci_sha, "hosted_ci_sha") != sha:
            blockers.append("HOSTED_CI_EXACT_SHA")
        if not independent_review_passed or independent_review_sha is None or normalize_git_sha(independent_review_sha, "independent_review_sha") != sha:
            blockers.append("INDEPENDENT_REVIEW_EXACT_SHA")

    if stage is ExecutionStage.PROTECTED_ACTION and not owner_protected_approval:
        blockers.append("OWNER_PROTECTED_APPROVAL_G3")

    allowed = not blockers
    qualified = allowed and stage in {ExecutionStage.QUALIFICATION, ExecutionStage.PROTECTED_ACTION}
    next_action = (
        "EXECUTE_PROTECTED_ACTION"
        if allowed and stage is ExecutionStage.PROTECTED_ACTION
        else "AWAITING_G3_OWNER_APPROVAL"
        if allowed and stage is ExecutionStage.QUALIFICATION
        else "RESOLVE_BLOCKING_GATES"
    )
    return StageGateEvaluation(
        stage=stage,
        allowed=allowed,
        qualified=qualified,
        candidate_sha=sha,
        blocking_gates=tuple(blockers),
        next_eligible_action=next_action,
    )


@dataclass(frozen=True, slots=True)
class CapabilityExecutionReceipt:
    run_id: str
    task_id: str
    stage: ExecutionStage
    accountable_role: str
    actual_executor: str | None
    route_kind: RouteKind
    capability_snapshot_ref: str
    model_evidence: ModelEvidence
    policy_rule_and_authority: str
    fallback_reason: str | None
    owner_exception_ref: str | None
    attempt_count: int
    status: ExecutionReceiptStatus
    artifact_or_findings_refs: tuple[str, ...]
    candidate_sha: str
    candidate_tree: str
    recorded_at: str
    blocking_gate: str | None = None
    next_eligible_action: str = "PROCEED"
    receipt_digest_sha256: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "run_id", _nonempty(self.run_id, "run_id"))
        object.__setattr__(self, "task_id", _nonempty(self.task_id, "task_id"))
        object.__setattr__(self, "accountable_role", _nonempty(self.accountable_role, "accountable_role"))
        object.__setattr__(self, "capability_snapshot_ref", _nonempty(self.capability_snapshot_ref, "capability_snapshot_ref"))
        object.__setattr__(self, "policy_rule_and_authority", _nonempty(self.policy_rule_and_authority, "policy_rule_and_authority"))
        object.__setattr__(self, "candidate_sha", normalize_git_sha(self.candidate_sha, "candidate_sha"))
        object.__setattr__(self, "candidate_tree", normalize_git_sha(self.candidate_tree, "candidate_tree"))
        object.__setattr__(self, "recorded_at", normalize_timestamp(self.recorded_at, "recorded_at"))
        if self.attempt_count < 1:
            raise ValueError("attempt_count must be >= 1")
        if not self.receipt_digest_sha256:
            object.__setattr__(self, "receipt_digest_sha256", self.compute_digest())

    def body_dict(self) -> dict[str, object]:
        return {
            "run_id": self.run_id,
            "task_id": self.task_id,
            "stage": self.stage.value,
            "accountable_role": self.accountable_role,
            "actual_executor": self.actual_executor,
            "route_kind": self.route_kind.value,
            "capability_snapshot_ref": self.capability_snapshot_ref,
            "model_evidence": self.model_evidence.to_dict(),
            "policy_rule_and_authority": self.policy_rule_and_authority,
            "fallback_reason": self.fallback_reason,
            "owner_exception_ref": self.owner_exception_ref,
            "attempt_count": self.attempt_count,
            "status": self.status.value,
            "artifact_or_findings_refs": list(self.artifact_or_findings_refs),
            "candidate_sha": self.candidate_sha,
            "candidate_tree": self.candidate_tree,
            "recorded_at": self.recorded_at,
            "blocking_gate": self.blocking_gate,
            "next_eligible_action": self.next_eligible_action,
        }

    def compute_digest(self) -> str:
        return receipt_digest(self.body_dict())


def validate_receipt_integrity(
    receipt: CapabilityExecutionReceipt,
    *,
    expected_run_id: str,
    expected_candidate_sha: str,
    utm_verdict: Mapping[str, object] | None = None,
) -> tuple[bool, str]:
    """Reject malformed, stale, cross-run, or forged receipts; verify UTM SHA alignment."""
    if not isinstance(receipt, CapabilityExecutionReceipt):
        return False, "MALFORMED_RECEIPT"
    if receipt.receipt_digest_sha256 != receipt.compute_digest():
        return False, "FORGED_RECEIPT_DIGEST"
    if receipt.run_id != _nonempty(expected_run_id, "expected_run_id"):
        return False, "CROSS_RUN_RECEIPT"
    if receipt.candidate_sha != normalize_git_sha(expected_candidate_sha, "expected_candidate_sha"):
        return False, "STALE_CANDIDATE_SHA"
    if utm_verdict is not None:
        utm_sha = str(utm_verdict.get("subject_sha") or "").strip().lower()
        if utm_sha != receipt.candidate_sha:
            return False, "UTM_SHA_MISMATCH"
    return True, "RECEIPT_VALID"


__all__ = [
    "CapabilityExecutionReceipt",
    "CapabilityRouteDecision",
    "ExecutionReceiptStatus",
    "ExecutionStage",
    "ModeResolution",
    "OrchestrationModeState",
    "RouteKind",
    "StageGateEvaluation",
    "classify_route_only_response",
    "evaluate_stage_gate",
    "resolve_orchestration_mode",
    "select_capability_aware_route",
    "should_refresh_capabilities",
    "validate_receipt_integrity",
]
