"""Pure domain contracts for capability availability, model evidence, and bounded failure handling."""

# @codebase_provenance_JEO
# @codebase_rights_JEO

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field as dataclass_field, fields, is_dataclass
from datetime import datetime
from enum import Enum
from threading import Lock
from types import MappingProxyType
from typing import Any, Iterable, Mapping, Protocol

from ...shared.canonicalization import (
    normalize_sha256,
    normalize_timestamp,
    receipt_digest,
)
from ..adaptive.capability_inventory import (
    CapabilityInventoryDescriptor,
    InventoryObservationStatus,
    OperationPermissionStatus,
)


PROHIBITED_EXCEPTION_ACTIONS = frozenset(
    {
        "merge",
        "release",
        "deploy",
        "deployment",
        "global_install",
        "global_plugin_update",
        "security_bypass",
        "security_exception",
        "self_approval",
        "scope_expansion",
    }
)

_SELF_REPORTED_ATTESTATION_SOURCES = frozenset({"self_report", "self_reported", "unverified_self"})
TRUSTED_RUNTIME_ATTESTATION_SOURCES = frozenset(
    {"trusted_runtime", "trusted_host_adapter", "runtime_composition"}
)


def _json_serializable(value: object) -> object:
    if is_dataclass(value) and not isinstance(value, type):
        return {item.name: _json_serializable(getattr(value, item.name)) for item in fields(value)}
    if isinstance(value, Enum):
        return _json_serializable(value.value)
    if isinstance(value, Mapping):
        return {str(key): _json_serializable(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_json_serializable(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return sorted(
            (_json_serializable(item) for item in value),
            key=lambda item: json.dumps(item, sort_keys=True, separators=(",", ":")),
        )
    return value


def _freeze_fact_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze_fact_value(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze_fact_value(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(_freeze_fact_value(item) for item in value)
    return value


class CapabilityAvailabilityState(str, Enum):
    VERIFIED_AVAILABLE = "VERIFIED_AVAILABLE"
    REPORTED_AVAILABLE = "REPORTED_AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"
    UNKNOWN = "UNKNOWN"
    POLICY_DENIED = "POLICY_DENIED"


class ModelVerificationStatus(str, Enum):
    VERIFIED_MATCH = "VERIFIED_MATCH"
    VERIFIED_MISMATCH = "VERIFIED_MISMATCH"
    REQUEST_ACCEPTED_RUNTIME_UNVERIFIED = "REQUEST_ACCEPTED_RUNTIME_UNVERIFIED"
    NOT_OBSERVABLE = "NOT_OBSERVABLE"
    NOT_REQUESTED = "NOT_REQUESTED"
    POLICY_CONFLICT = "POLICY_CONFLICT"


class ModelRequirementKind(str, Enum):
    PREFERRED = "PREFERRED"
    MANDATORY_VERIFIED = "MANDATORY_VERIFIED"


class InstructionAuthorityLevel(str, Enum):
    PROTECTED_GOVERNANCE = "PROTECTED_GOVERNANCE"
    SECURITY_HOST_BOUNDARY = "SECURITY_HOST_BOUNDARY"
    OWNER_TASK = "OWNER_TASK"
    REPO_LOCAL_POLICY = "REPO_LOCAL_POLICY"
    HOST_USER_DEFAULT = "HOST_USER_DEFAULT"


_AUTHORITY_ORDER = {
    InstructionAuthorityLevel.PROTECTED_GOVERNANCE: 0,
    InstructionAuthorityLevel.SECURITY_HOST_BOUNDARY: 1,
    InstructionAuthorityLevel.OWNER_TASK: 2,
    InstructionAuthorityLevel.REPO_LOCAL_POLICY: 3,
    InstructionAuthorityLevel.HOST_USER_DEFAULT: 4,
}


class FailureClassification(str, Enum):
    TRANSIENT_FAULT = "TRANSIENT_FAULT"
    DETERMINISTIC_CAPABILITY = "DETERMINISTIC_CAPABILITY"
    DETERMINISTIC_ATTESTATION = "DETERMINISTIC_ATTESTATION"
    RESOURCE_CONFLICT = "RESOURCE_CONFLICT"
    INSTRUCTION_BUDGET = "INSTRUCTION_BUDGET"
    POLICY_DENIED = "POLICY_DENIED"


def _nonempty(value: object, field_name: str) -> str:
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must be a non-empty string")
    return cleaned


def _optional_text(value: object, field_name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a string or None")
    cleaned = value.strip()
    return cleaned or None


def availability_from_inventory(
    descriptor: CapabilityInventoryDescriptor,
    *,
    operation_id: str | None = None,
    verified_host_proof: bool = False,
) -> CapabilityAvailabilityState:
    """Map an inventory descriptor to a capability availability state."""
    if not isinstance(descriptor, CapabilityInventoryDescriptor):
        raise TypeError("descriptor must be CapabilityInventoryDescriptor")
    if operation_id is not None:
        target = _nonempty(operation_id, "operation_id")
        for perm in descriptor.permissions:
            if perm.operation_id == target and perm.status is OperationPermissionStatus.DENIED:
                return CapabilityAvailabilityState.POLICY_DENIED
    if descriptor.observation is InventoryObservationStatus.ABSENT:
        return CapabilityAvailabilityState.UNAVAILABLE
    if descriptor.observation in {InventoryObservationStatus.UNKNOWN, InventoryObservationStatus.UNSUPPORTED}:
        return CapabilityAvailabilityState.UNKNOWN
    return (
        CapabilityAvailabilityState.VERIFIED_AVAILABLE
        if verified_host_proof
        else CapabilityAvailabilityState.REPORTED_AVAILABLE
    )


@dataclass(frozen=True, slots=True)
class ModelEvidence:
    requested_model: str | None = None
    requested_effort: str | None = None
    configured_model: str | None = None
    configured_effort: str | None = None
    observed_runtime_model: str | None = None
    observed_runtime_effort: str | None = None
    attestation_source: str | None = None
    attestation_scope: str | None = None
    requirement_kind: ModelRequirementKind = ModelRequirementKind.PREFERRED
    verification_status: ModelVerificationStatus = ModelVerificationStatus.NOT_REQUESTED

    def __post_init__(self) -> None:
        for field_name in (
            "requested_model",
            "requested_effort",
            "configured_model",
            "configured_effort",
            "observed_runtime_model",
            "observed_runtime_effort",
            "attestation_source",
            "attestation_scope",
        ):
            object.__setattr__(self, field_name, _optional_text(getattr(self, field_name), field_name))

        req = (
            self.requirement_kind
            if isinstance(self.requirement_kind, ModelRequirementKind)
            else ModelRequirementKind(str(self.requirement_kind))
        )
        status = (
            self.verification_status
            if isinstance(self.verification_status, ModelVerificationStatus)
            else ModelVerificationStatus(str(self.verification_status))
        )
        object.__setattr__(self, "requirement_kind", req)
        object.__setattr__(self, "verification_status", status)

        if status in {ModelVerificationStatus.VERIFIED_MATCH, ModelVerificationStatus.VERIFIED_MISMATCH}:
            if not self.observed_runtime_model:
                raise ValueError("verified model status requires observed_runtime_model")
            if not self.attestation_source:
                raise ValueError("verified model status requires attestation_source")
            if self.attestation_source.lower() in _SELF_REPORTED_ATTESTATION_SOURCES:
                raise ValueError("self-reported attestation_source cannot produce verified model status")

    def to_dict(self) -> dict[str, object]:
        return {
            "requested_model": self.requested_model,
            "requested_effort": self.requested_effort,
            "configured_model": self.configured_model,
            "configured_effort": self.configured_effort,
            "observed_runtime_model": self.observed_runtime_model,
            "observed_runtime_effort": self.observed_runtime_effort,
            "attestation_source": self.attestation_source,
            "attestation_scope": self.attestation_scope,
            "requirement_kind": self.requirement_kind.value,
            "verification_status": self.verification_status.value,
        }


@dataclass(frozen=True, slots=True)
class TrustedRuntimeEvidence:
    run_id: str
    invocation_id: str
    candidate_sha: str
    candidate_tree: str
    operation: str
    stage: str
    attestation_source: str
    observed_at: str
    expires_at: str
    receipt_digest_sha256: str
    specialist_availability: Mapping[str, CapabilityAvailabilityState] = dataclass_field(default_factory=dict)
    model_evidence: ModelEvidence | None = None
    stage_gate_facts: Mapping[str, object] = dataclass_field(default_factory=dict)

    def compute_receipt_digest(self) -> str:
        payload = {
            item.name: _json_serializable(getattr(self, item.name))
            for item in fields(self)
            if item.name != "receipt_digest_sha256"
        }
        canonical_json = json.dumps(
            payload,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
        return hashlib.sha256(canonical_json).hexdigest()

    def __post_init__(self) -> None:
        for field_name in (
            "run_id",
            "invocation_id",
            "candidate_sha",
            "candidate_tree",
            "operation",
            "stage",
            "attestation_source",
        ):
            object.__setattr__(self, field_name, _nonempty(getattr(self, field_name), field_name))
        object.__setattr__(self, "observed_at", normalize_timestamp(self.observed_at, "observed_at"))
        object.__setattr__(self, "expires_at", normalize_timestamp(self.expires_at, "expires_at"))
        object.__setattr__(
            self,
            "receipt_digest_sha256",
            normalize_sha256(self.receipt_digest_sha256, "receipt_digest_sha256"),
        )
        if not isinstance(self.specialist_availability, Mapping):
            raise TypeError("specialist_availability must be a mapping")
        availability = {
            _nonempty(role, "specialist_availability role"):
            (state if isinstance(state, CapabilityAvailabilityState) else CapabilityAvailabilityState(str(state)))
            for role, state in self.specialist_availability.items()
        }
        if self.model_evidence is not None and not isinstance(self.model_evidence, ModelEvidence):
            raise TypeError("model_evidence must be ModelEvidence or None")
        if not isinstance(self.stage_gate_facts, Mapping):
            raise TypeError("stage_gate_facts must be a mapping")
        object.__setattr__(self, "specialist_availability", MappingProxyType(availability))
        object.__setattr__(self, "stage_gate_facts", _freeze_fact_value(self.stage_gate_facts))


class TrustedRuntimeEvidencePort(Protocol):
    def resolve_evidence(
        self,
        *,
        run_id: str,
        invocation_id: str,
        candidate_sha: str,
        candidate_tree: str,
        operation: str,
        stage: str,
    ) -> TrustedRuntimeEvidence | None: ...


class InMemoryEvidenceReplayGuard:
    """Thread-safe in-memory single-use receipt guard scoped by run and invocation."""

    def __init__(self) -> None:
        self._consumed: set[tuple[str, str, str]] = set()
        self._lock = Lock()

    def consume(self, run_id: str, invocation_id: str, receipt_digest_sha256: str) -> bool:
        key = (
            _nonempty(run_id, "run_id"),
            _nonempty(invocation_id, "invocation_id"),
            normalize_sha256(receipt_digest_sha256, "receipt_digest_sha256"),
        )
        with self._lock:
            if key in self._consumed:
                return False
            self._consumed.add(key)
            return True


def verify_trusted_runtime_evidence(
    evidence: TrustedRuntimeEvidence | None,
    *,
    expected_run_id: str,
    expected_invocation_id: str,
    expected_candidate_sha: str,
    expected_candidate_tree: str,
    expected_operation: str,
    expected_stage: str,
    evaluated_at: str,
    replay_guard: InMemoryEvidenceReplayGuard | None = None,
) -> tuple[bool, str]:
    """Verify identity-bound, unexpired runtime evidence and consume its receipt."""
    if evidence is None:
        return False, "TRUSTED_RUNTIME_EVIDENCE_MISSING"
    if not isinstance(evidence, TrustedRuntimeEvidence):
        return False, "TRUSTED_RUNTIME_EVIDENCE_INVALID"
    try:
        expected = {
            "run_id": _nonempty(expected_run_id, "expected_run_id"),
            "invocation_id": _nonempty(expected_invocation_id, "expected_invocation_id"),
            "candidate_sha": _nonempty(expected_candidate_sha, "expected_candidate_sha"),
            "candidate_tree": _nonempty(expected_candidate_tree, "expected_candidate_tree"),
            "operation": _nonempty(expected_operation, "expected_operation"),
            "stage": _nonempty(expected_stage, "expected_stage"),
        }
        for field_name, expected_value in expected.items():
            if getattr(evidence, field_name) != expected_value:
                return False, f"TRUSTED_RUNTIME_EVIDENCE_{field_name.upper()}_MISMATCH"
        if evidence.attestation_source.lower() in _SELF_REPORTED_ATTESTATION_SOURCES:
            return False, "TRUSTED_RUNTIME_EVIDENCE_SELF_REPORTED"
        if evidence.attestation_source.lower() not in TRUSTED_RUNTIME_ATTESTATION_SOURCES:
            return False, "TRUSTED_RUNTIME_EVIDENCE_UNTRUSTED_SOURCE"
        if evidence.receipt_digest_sha256 != evidence.compute_receipt_digest():
            return False, "TRUSTED_RUNTIME_EVIDENCE_DIGEST_MISMATCH"
        expires_at = normalize_timestamp(evidence.expires_at, "expires_at")
        now = normalize_timestamp(evaluated_at, "evaluated_at")
        if expires_at <= now:
            return False, "TRUSTED_RUNTIME_EVIDENCE_EXPIRED"
        if replay_guard is not None and not replay_guard.consume(
            evidence.run_id,
            evidence.invocation_id,
            evidence.receipt_digest_sha256,
        ):
            return False, "TRUSTED_RUNTIME_EVIDENCE_REPLAYED"
    except (TypeError, ValueError):
        return False, "TRUSTED_RUNTIME_EVIDENCE_INVALID"
    return True, "TRUSTED_RUNTIME_EVIDENCE_VERIFIED"


@dataclass(frozen=True, slots=True)
class ModelInstructionCandidate:
    authority_level: InstructionAuthorityLevel
    model: str
    effort: str | None = None
    source_ref: str = "unspecified"
    requirement_kind: ModelRequirementKind = ModelRequirementKind.PREFERRED

    def __post_init__(self) -> None:
        level = (
            self.authority_level
            if isinstance(self.authority_level, InstructionAuthorityLevel)
            else InstructionAuthorityLevel(str(self.authority_level))
        )
        req = (
            self.requirement_kind
            if isinstance(self.requirement_kind, ModelRequirementKind)
            else ModelRequirementKind(str(self.requirement_kind))
        )
        object.__setattr__(self, "authority_level", level)
        object.__setattr__(self, "model", _nonempty(self.model, "model"))
        object.__setattr__(self, "effort", _optional_text(self.effort, "effort"))
        object.__setattr__(self, "source_ref", _nonempty(self.source_ref, "source_ref"))
        object.__setattr__(self, "requirement_kind", req)


@dataclass(frozen=True, slots=True)
class PrecedenceResolution:
    status: str
    selected: ModelInstructionCandidate | None
    verification_status: ModelVerificationStatus
    conflict_details: tuple[str, ...] = ()


def resolve_model_instruction_precedence(
    candidates: Iterable[ModelInstructionCandidate],
) -> PrecedenceResolution:
    """Resolve model/effort instructions deterministically; fail closed on same-level conflict."""
    items = tuple(candidates)
    if not items:
        return PrecedenceResolution(
            status="NOT_REQUESTED",
            selected=None,
            verification_status=ModelVerificationStatus.NOT_REQUESTED,
        )
    highest_rank = min(_AUTHORITY_ORDER[item.authority_level] for item in items)
    top_items = tuple(item for item in items if _AUTHORITY_ORDER[item.authority_level] == highest_rank)
    distinct_specs = {(item.model, item.effort, item.requirement_kind) for item in top_items}
    if len(distinct_specs) > 1:
        details = tuple(
            sorted(f"{item.authority_level.value}:{item.source_ref}:{item.model}/{item.effort or 'default'}" for item in top_items)
        )
        return PrecedenceResolution(
            status="POLICY_CONFLICT",
            selected=None,
            verification_status=ModelVerificationStatus.POLICY_CONFLICT,
            conflict_details=details,
        )
    return PrecedenceResolution(
        status="RESOLVED",
        selected=top_items[0],
        verification_status=ModelVerificationStatus.NOT_OBSERVABLE,
    )


@dataclass(frozen=True, slots=True)
class ScopedOwnerException:
    exception_id: str
    task_id: str
    stage: str
    authority: str
    scope_summary: str
    expires_at: str
    revoked: bool = False
    requested_action: str = "execution_fallback"

    def __post_init__(self) -> None:
        object.__setattr__(self, "exception_id", _nonempty(self.exception_id, "exception_id"))
        object.__setattr__(self, "task_id", _nonempty(self.task_id, "task_id"))
        object.__setattr__(self, "stage", _nonempty(self.stage, "stage"))
        object.__setattr__(self, "authority", _nonempty(self.authority, "authority"))
        object.__setattr__(self, "scope_summary", _nonempty(self.scope_summary, "scope_summary"))
        object.__setattr__(self, "expires_at", normalize_timestamp(self.expires_at, "expires_at"))
        object.__setattr__(self, "requested_action", _nonempty(self.requested_action, "requested_action"))

    def is_valid_for(self, *, task_id: str, stage: str, evaluated_at: str) -> tuple[bool, str]:
        if self.revoked:
            return False, "OWNER_EXCEPTION_REVOKED"
        if self.requested_action.lower() in PROHIBITED_EXCEPTION_ACTIONS:
            return False, "OWNER_EXCEPTION_PROHIBITED_ACTION"
        if self.task_id != task_id or self.stage != stage:
            return False, "OWNER_EXCEPTION_SCOPE_MISMATCH"
        now_dt = datetime.fromisoformat(normalize_timestamp(evaluated_at, "evaluated_at").replace("Z", "+00:00"))
        exp_dt = datetime.fromisoformat(self.expires_at.replace("Z", "+00:00"))
        if exp_dt <= now_dt:
            return False, "OWNER_EXCEPTION_EXPIRED"
        return True, "OWNER_EXCEPTION_VALID"


@dataclass(frozen=True, slots=True)
class ModelPolicyDecision:
    allowed: bool
    reason_code: str
    verification_status: ModelVerificationStatus
    used_exception_id: str | None = None


def evaluate_model_policy(
    evidence: ModelEvidence,
    *,
    task_id: str,
    stage: str,
    evaluated_at: str,
    exception: ScopedOwnerException | None = None,
    higher_priority_restriction: str | None = None,
) -> ModelPolicyDecision:
    """Evaluate model policy with Adjustment 1: higher-priority security/host/governance rules prevail."""
    if higher_priority_restriction is not None and higher_priority_restriction.strip():
        return ModelPolicyDecision(
            allowed=False,
            reason_code="HIGHER_PRIORITY_POLICY_DENIED",
            verification_status=evidence.verification_status,
        )
    status = evidence.verification_status
    if status is ModelVerificationStatus.POLICY_CONFLICT:
        return ModelPolicyDecision(allowed=False, reason_code="MODEL_POLICY_CONFLICT", verification_status=status)
    if status is ModelVerificationStatus.VERIFIED_MATCH or status is ModelVerificationStatus.NOT_REQUESTED:
        return ModelPolicyDecision(allowed=True, reason_code="MODEL_POLICY_SATISFIED", verification_status=status)

    if evidence.requirement_kind is ModelRequirementKind.PREFERRED and status in {
        ModelVerificationStatus.NOT_OBSERVABLE,
        ModelVerificationStatus.REQUEST_ACCEPTED_RUNTIME_UNVERIFIED,
    }:
        return ModelPolicyDecision(
            allowed=True,
            reason_code="PREFERRED_MODEL_UNVERIFIED_ALLOWED",
            verification_status=status,
        )

    if exception is not None:
        valid, reason = exception.is_valid_for(task_id=task_id, stage=stage, evaluated_at=evaluated_at)
        if valid:
            return ModelPolicyDecision(
                allowed=True,
                reason_code="SCOPED_OWNER_EXCEPTION_APPLIED",
                verification_status=status,
                used_exception_id=exception.exception_id,
            )
        return ModelPolicyDecision(allowed=False, reason_code=reason, verification_status=status)

    return ModelPolicyDecision(
        allowed=False,
        reason_code="MANDATORY_MODEL_VERIFICATION_FAILED",
        verification_status=status,
    )


@dataclass(frozen=True, slots=True)
class BoundedFailureDecision:
    classification: FailureClassification
    retry_allowed: bool
    max_retries: int
    reason_code: str
    guidance: str
    failure_signature: str


def classify_and_bound_failure(
    classification: FailureClassification | str,
    *,
    validator_id: str,
    reason_code: str,
    evidence_digest: str,
    attempt_count: int = 1,
) -> BoundedFailureDecision:
    """Classify failure deterministically and cap retries (1 transient, 0 deterministic)."""
    kind = (
        classification
        if isinstance(classification, FailureClassification)
        else FailureClassification(str(classification))
    )
    if attempt_count < 1:
        raise ValueError("attempt_count must be >= 1")
    sig = receipt_digest(
        {
            "validator_id": _nonempty(validator_id, "validator_id"),
            "reason_code": _nonempty(reason_code, "reason_code"),
            "evidence_digest": normalize_sha256(evidence_digest, "evidence_digest"),
        }
    )
    if kind is FailureClassification.TRANSIENT_FAULT:
        retry_allowed = attempt_count <= 1
        return BoundedFailureDecision(
            classification=kind,
            retry_allowed=retry_allowed,
            max_retries=1,
            reason_code="TRANSIENT_RETRY_AVAILABLE" if retry_allowed else "TRANSIENT_RETRY_EXHAUSTED",
            guidance="Allow at most one bounded retry, then classify and fallback.",
            failure_signature=sig,
        )
    guidance_map = {
        FailureClassification.DETERMINISTIC_CAPABILITY: "Do not retry deterministic capability gap; select eligible fallback or report BLOCKED_CAPABILITY.",
        FailureClassification.DETERMINISTIC_ATTESTATION: "Do not retry missing/mismatched attestation without new evidence; apply model policy.",
        FailureClassification.RESOURCE_CONFLICT: "Use isolated/configurable port or serial run; never kill unrelated processes.",
        FailureClassification.INSTRUCTION_BUDGET: "Compact task-specific instruction bundle preserving mandatory policy; never trigger unauthorized upgrade.",
        FailureClassification.POLICY_DENIED: "Fail closed; do not retry or bypass policy.",
    }
    return BoundedFailureDecision(
        classification=kind,
        retry_allowed=False,
        max_retries=0,
        reason_code=f"{kind.value}_NO_RETRY",
        guidance=guidance_map[kind],
        failure_signature=sig,
    )


__all__ = [
    "BoundedFailureDecision",
    "CapabilityAvailabilityState",
    "FailureClassification",
    "InMemoryEvidenceReplayGuard",
    "InstructionAuthorityLevel",
    "ModelEvidence",
    "ModelInstructionCandidate",
    "ModelPolicyDecision",
    "ModelRequirementKind",
    "ModelVerificationStatus",
    "PROHIBITED_EXCEPTION_ACTIONS",
    "PrecedenceResolution",
    "ScopedOwnerException",
    "TrustedRuntimeEvidence",
    "TrustedRuntimeEvidencePort",
    "availability_from_inventory",
    "classify_and_bound_failure",
    "evaluate_model_policy",
    "resolve_model_instruction_precedence",
    "verify_trusted_runtime_evidence",
]
