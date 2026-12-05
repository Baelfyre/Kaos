"""Tests for KAOS_CAPABILITY_AWARE_EXECUTION_REMEDIATION_01 (KAR03-KAR06)."""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import unittest

from orchestra_runtime.application.ports.capability_inventory_producer import (
    CapabilityInventoryReadResult,
    CapabilityInventoryReadStatus,
)
from orchestra_runtime.domain.adaptive.capability_inventory import (
    CapabilityDiscoveryTrigger,
    CapabilityDiscoveryTriggerKind,
    CapabilityInventoryDescriptor,
    CapabilityInventoryIdentity,
    CapabilityResourceKind,
    InventoryCompatibilityStatus,
    InventoryObservationStatus,
    OperationPermissionObservation,
    OperationPermissionStatus,
)
from orchestra_runtime.domain.execution.capability_execution import (
    CapabilityAvailabilityState,
    FailureClassification,
    InstructionAuthorityLevel,
    ModelEvidence,
    ModelInstructionCandidate,
    ModelRequirementKind,
    ModelVerificationStatus,
    ScopedOwnerException,
    availability_from_inventory,
    classify_and_bound_failure,
    evaluate_model_policy,
    resolve_model_instruction_precedence,
)
from orchestra_runtime.domain.orchestration.capability_routing import (
    CapabilityExecutionReceipt,
    ExecutionReceiptStatus,
    ExecutionStage,
    OrchestrationModeState,
    RouteKind,
    classify_route_only_response,
    evaluate_stage_gate,
    resolve_orchestration_mode,
    select_capability_aware_route,
    should_refresh_capabilities,
    validate_receipt_integrity,
)
from orchestra_runtime.infrastructure.hosts.capability_inventory import (
    PreflightCapabilityInventoryProducer,
    UnavailableCapabilityInventoryProducer,
)
from orchestra_runtime.unified_testing import (
    SCHEMA_VERSION as UTM_SCHEMA_VERSION,
    STAGE_IDS as UTM_STAGE_IDS,
    STAGE_NAMES as UTM_STAGE_NAMES,
    STAGE_OWNERS as UTM_STAGE_OWNERS,
    aggregate_packet,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
SHA_A = "a" * 40
SHA_B = "b" * 40
TREE_A = "c" * 40
DIGEST_1 = "d" * 64


def _sample_descriptor(*, observation: InventoryObservationStatus = InventoryObservationStatus.PRESENT, denied_op: bool = False) -> CapabilityInventoryDescriptor:
    identity = CapabilityInventoryIdentity(
        host_id="codex-cli",
        user_scope_id="user-1",
        workspace_scope_id="ws-1",
        resource_id="ponytail-exec",
        source_id="host-inventory",
    )
    perms = (
        (
            OperationPermissionObservation(
                operation_id="ponytail_edit",
                status=OperationPermissionStatus.DENIED,
                evidence_refs=("ev://perm/1",),
            ),
        )
        if denied_op
        else ()
    )
    return CapabilityInventoryDescriptor(
        identity=identity,
        resource_kind=CapabilityResourceKind.REGISTERED_SPECIALIST,
        observation=observation,
        compatibility=InventoryCompatibilityStatus.COMPATIBLE,
        permissions=perms,
        observation_evidence_refs=("ev://obs/1",) if observation in {InventoryObservationStatus.PRESENT, InventoryObservationStatus.ABSENT} else (),
        compatibility_evidence_refs=("ev://compat/1",),
        observed_at="2026-12-05T09:00:00Z",
        valid_until="2026-12-05T11:00:00Z",
    )


class CapabilityAwareExecutionTests(unittest.TestCase):
    def test_01_preferred_specialist_available_and_verified_preserves_route(self) -> None:
        evidence = ModelEvidence(
            requested_model="gpt-6-luna",
            requested_effort="max",
            observed_runtime_model="gpt-6-luna",
            observed_runtime_effort="max",
            attestation_source="host_runtime_metadata",
            attestation_scope="turn",
            requirement_kind=ModelRequirementKind.MANDATORY_VERIFIED,
            verification_status=ModelVerificationStatus.VERIFIED_MATCH,
        )
        decision = select_capability_aware_route(
            accountable_role="ponytail",
            task_id="task-1",
            stage=ExecutionStage.IMPLEMENT,
            preferred_availability=CapabilityAvailabilityState.VERIFIED_AVAILABLE,
            model_evidence=evidence,
            evaluated_at="2026-12-05T10:00:00Z",
        )
        self.assertTrue(decision.conductor_dispatched)
        self.assertEqual(decision.route_kind, RouteKind.SPECIALIST_EXECUTION)
        self.assertEqual(decision.accountable_role, "ponytail")
        self.assertEqual(decision.actual_executor, "ponytail")
        self.assertEqual(decision.status, ExecutionReceiptStatus.EXECUTION_STARTED)

    def test_02_request_accepted_without_runtime_attestation_stays_unverified(self) -> None:
        evidence = ModelEvidence(
            requested_model="gpt-6-luna",
            requested_effort="max",
            configured_model="gpt-6-luna",
            attestation_source="subagent_default_config",
            requirement_kind=ModelRequirementKind.PREFERRED,
            verification_status=ModelVerificationStatus.REQUEST_ACCEPTED_RUNTIME_UNVERIFIED,
        )
        self.assertEqual(evidence.verification_status, ModelVerificationStatus.REQUEST_ACCEPTED_RUNTIME_UNVERIFIED)
        with self.assertRaises(ValueError):
            ModelEvidence(
                requested_model="gpt-6-luna",
                observed_runtime_model="gpt-6-luna",
                attestation_source="self_reported",
                verification_status=ModelVerificationStatus.VERIFIED_MATCH,
            )

    def test_03_mandatory_attestation_unavailable_or_mismatch_blocks_without_valid_exception(self) -> None:
        mismatch = ModelEvidence(
            requested_model="gpt-6-luna",
            observed_runtime_model="terra",
            attestation_source="host_runtime_metadata",
            requirement_kind=ModelRequirementKind.MANDATORY_VERIFIED,
            verification_status=ModelVerificationStatus.VERIFIED_MISMATCH,
        )
        blocked = evaluate_model_policy(
            mismatch,
            task_id="task-3",
            stage="IMPLEMENT",
            evaluated_at="2026-12-05T10:00:00Z",
        )
        self.assertFalse(blocked.allowed)
        self.assertEqual(blocked.reason_code, "MANDATORY_MODEL_VERIFICATION_FAILED")

        exc = ScopedOwnerException(
            exception_id="exc-1",
            task_id="task-3",
            stage="IMPLEMENT",
            authority="owner",
            scope_summary="Allow unverified model for local sync fix",
            expires_at="2026-12-05T12:00:00Z",
        )
        allowed = evaluate_model_policy(
            mismatch,
            task_id="task-3",
            stage="IMPLEMENT",
            evaluated_at="2026-12-05T10:00:00Z",
            exception=exc,
        )
        self.assertTrue(allowed.allowed)
        self.assertEqual(allowed.used_exception_id, "exc-1")

        # Adjustment 1: higher-priority security/host rule overrides owner exception.
        denied_by_security = evaluate_model_policy(
            mismatch,
            task_id="task-3",
            stage="IMPLEMENT",
            evaluated_at="2026-12-05T10:00:00Z",
            exception=exc,
            higher_priority_restriction="HOST_SECURITY_BOUNDARY_REQUIRES_VERIFIED_MODEL",
        )
        self.assertFalse(denied_by_security.allowed)
        self.assertEqual(denied_by_security.reason_code, "HIGHER_PRIORITY_POLICY_DENIED")

    def test_04_preferred_unobservable_proceeds_with_unverified_status(self) -> None:
        evidence = ModelEvidence(
            requested_model="gpt-6-luna",
            requirement_kind=ModelRequirementKind.PREFERRED,
            verification_status=ModelVerificationStatus.NOT_OBSERVABLE,
        )
        decision = select_capability_aware_route(
            accountable_role="ponytail",
            task_id="task-4",
            stage=ExecutionStage.IMPLEMENT,
            preferred_availability=CapabilityAvailabilityState.VERIFIED_AVAILABLE,
            model_evidence=evidence,
            evaluated_at="2026-12-05T10:00:00Z",
        )
        self.assertEqual(decision.status, ExecutionReceiptStatus.EXECUTION_STARTED)
        self.assertEqual(decision.model_decision.verification_status, ModelVerificationStatus.NOT_OBSERVABLE)

    def test_05_conflicting_same_level_model_instructions_fail_closed(self) -> None:
        conflict = resolve_model_instruction_precedence(
            [
                ModelInstructionCandidate(InstructionAuthorityLevel.REPO_LOCAL_POLICY, "terra", "light", "AGENTS.md"),
                ModelInstructionCandidate(InstructionAuthorityLevel.REPO_LOCAL_POLICY, "sol", "low", "CLAUDE.md"),
            ]
        )
        self.assertEqual(conflict.status, "POLICY_CONFLICT")
        self.assertEqual(conflict.verification_status, ModelVerificationStatus.POLICY_CONFLICT)
        self.assertIsNone(conflict.selected)

        resolved = resolve_model_instruction_precedence(
            [
                ModelInstructionCandidate(InstructionAuthorityLevel.REPO_LOCAL_POLICY, "terra", "light", "AGENTS.md"),
                ModelInstructionCandidate(InstructionAuthorityLevel.OWNER_TASK, "gpt-6-luna", "max", "owner_prompt"),
            ]
        )
        self.assertEqual(resolved.status, "RESOLVED")
        self.assertIsNotNone(resolved.selected)
        self.assertEqual(resolved.selected.model, "gpt-6-luna")

    def test_06_orchestration_mode_retains_established_and_prompts_once_when_missing(self) -> None:
        retained = resolve_orchestration_mode(
            OrchestrationModeState(selected_mode="DELEGATED", concurrency_cap=2, established=True),
            requested_mode="DIRECT",
            requested_cap=8,
        )
        self.assertEqual(retained.action, "RETAIN_ESTABLISHED_MODE")
        self.assertEqual(retained.mode, "DELEGATED")
        self.assertEqual(retained.concurrency_cap, 2)

        prompt_once = resolve_orchestration_mode(
            OrchestrationModeState(selected_mode=None, concurrency_cap=2, established=False, prompt_count=0)
        )
        self.assertEqual(prompt_once.action, "PROMPT_ONCE")
        self.assertEqual(prompt_once.concurrency_cap, 2)

        already_prompted = resolve_orchestration_mode(
            OrchestrationModeState(selected_mode=None, concurrency_cap=2, established=False, prompt_count=1)
        )
        self.assertEqual(already_prompted.action, "BLOCKED_MISSING_MODE")

    def test_07_route_only_not_required_never_records_completion(self) -> None:
        ack_status, completed = classify_route_only_response("NOT_REQUIRED")
        self.assertEqual(ack_status, ExecutionReceiptStatus.ROUTE_ACKNOWLEDGED)
        self.assertFalse(completed)

        na_status, completed2 = classify_route_only_response(
            "NOT_REQUIRED",
            applicable_rule="execution_modes.fast",
            rationale="Single-file typo fix with no governance triggers",
        )
        self.assertEqual(na_status, ExecutionReceiptStatus.NOT_APPLICABLE_WITH_RATIONALE)
        self.assertFalse(completed2)

    def test_08_unavailable_ponytail_and_scribe_fallback_preserves_accountability(self) -> None:
        pref_evidence = ModelEvidence(
            requested_model="gpt-6-luna",
            requirement_kind=ModelRequirementKind.PREFERRED,
            verification_status=ModelVerificationStatus.NOT_OBSERVABLE,
        )
        ponytail_fallback = select_capability_aware_route(
            accountable_role="ponytail",
            task_id="task-8a",
            stage=ExecutionStage.IMPLEMENT,
            preferred_availability=CapabilityAvailabilityState.UNAVAILABLE,
            model_evidence=pref_evidence,
            evaluated_at="2026-12-05T10:00:00Z",
            authorized_direct_root="root-implementer",
        )
        self.assertEqual(ponytail_fallback.accountable_role, "ponytail")
        self.assertEqual(ponytail_fallback.actual_executor, "root-implementer")
        self.assertEqual(ponytail_fallback.route_kind, RouteKind.AUTHORIZED_DIRECT_ROOT)

        scribe_fallback = select_capability_aware_route(
            accountable_role="scribe",
            task_id="task-8b",
            stage=ExecutionStage.DEVELOPMENT_CANDIDATE,
            preferred_availability=CapabilityAvailabilityState.UNAVAILABLE,
            model_evidence=pref_evidence,
            evaluated_at="2026-12-05T10:00:00Z",
            authorized_direct_root="root-doc-reconciler",
        )
        self.assertEqual(scribe_fallback.accountable_role, "scribe")
        self.assertEqual(scribe_fallback.actual_executor, "root-doc-reconciler")
        self.assertEqual(scribe_fallback.route_kind, RouteKind.AUTHORIZED_DIRECT_ROOT)

    def test_09_independent_reviewer_unavailable_or_self_approval_blocks(self) -> None:
        evidence = ModelEvidence(verification_status=ModelVerificationStatus.NOT_REQUESTED)
        self_review = select_capability_aware_route(
            accountable_role="cipher",
            task_id="task-9a",
            stage=ExecutionStage.QUALIFICATION,
            preferred_availability=CapabilityAvailabilityState.VERIFIED_AVAILABLE,
            model_evidence=evidence,
            evaluated_at="2026-12-05T10:00:00Z",
            implementation_author="cipher",
            requires_independent_review=True,
        )
        self.assertEqual(self_review.status, ExecutionReceiptStatus.REVIEW_REQUIRED)
        self.assertEqual(self_review.fallback_reason, "SELF_APPROVAL_PROHIBITED")

        missing_reviewer = select_capability_aware_route(
            accountable_role="cipher",
            task_id="task-9b",
            stage=ExecutionStage.QUALIFICATION,
            preferred_availability=CapabilityAvailabilityState.UNAVAILABLE,
            model_evidence=evidence,
            evaluated_at="2026-12-05T10:00:00Z",
            implementation_author="root-implementer",
            requires_independent_review=True,
        )
        self.assertEqual(missing_reviewer.status, ExecutionReceiptStatus.REVIEW_REQUIRED)
        self.assertEqual(missing_reviewer.route_kind, RouteKind.MANUAL_OWNER_HANDOFF)

    def test_10_scoped_owner_exception_rejects_expansion_revoked_and_expired(self) -> None:
        expired = ScopedOwnerException("e1", "t1", "IMPLEMENT", "owner", "scope", "2026-12-05T09:00:00Z")
        self.assertEqual(expired.is_valid_for(task_id="t1", stage="IMPLEMENT", evaluated_at="2026-12-05T10:00:00Z"), (False, "OWNER_EXCEPTION_EXPIRED"))

        revoked = ScopedOwnerException("e2", "t1", "IMPLEMENT", "owner", "scope", "2026-12-05T12:00:00Z", revoked=True)
        self.assertEqual(revoked.is_valid_for(task_id="t1", stage="IMPLEMENT", evaluated_at="2026-12-05T10:00:00Z"), (False, "OWNER_EXCEPTION_REVOKED"))

        prohibited = ScopedOwnerException("e3", "t1", "PROTECTED_ACTION", "owner", "merge", "2026-12-05T12:00:00Z", requested_action="merge")
        self.assertEqual(prohibited.is_valid_for(task_id="t1", stage="PROTECTED_ACTION", evaluated_at="2026-12-05T10:00:00Z"), (False, "OWNER_EXCEPTION_PROHIBITED_ACTION"))

        wrong_stage = ScopedOwnerException("e4", "t1", "IMPLEMENT", "owner", "scope", "2026-12-05T12:00:00Z")
        self.assertEqual(wrong_stage.is_valid_for(task_id="t1", stage="QUALIFICATION", evaluated_at="2026-12-05T10:00:00Z"), (False, "OWNER_EXCEPTION_SCOPE_MISMATCH"))

    def test_11_and_12_stage_gates_draft_delivery_vs_qualification_and_pre_push_security(self) -> None:
        # Scenario 12: pre-push security failure blocks even draft delivery.
        blocked_draft = evaluate_stage_gate(
            stage=ExecutionStage.DRAFT_DELIVERY,
            candidate_sha=SHA_A,
            worktree_clean=True,
            pre_push_security_passed=False,
            local_tests_passed=True,
            local_tests_sha=SHA_A,
            non_force_push_authorized=True,
        )
        self.assertFalse(blocked_draft.allowed)
        self.assertIn("PRE_PUSH_SECURITY_PRIVACY_CHECK", blocked_draft.blocking_gates)

        # Scenario 11: valid draft push before hosted CI is allowed, but marked unqualified.
        draft_ok = evaluate_stage_gate(
            stage=ExecutionStage.DRAFT_DELIVERY,
            candidate_sha=SHA_A,
            worktree_clean=True,
            pre_push_security_passed=True,
            local_tests_passed=True,
            local_tests_sha=SHA_A,
            non_force_push_authorized=True,
        )
        self.assertTrue(draft_ok.allowed)
        self.assertFalse(draft_ok.qualified)

        # Stale hosted CI SHA cannot qualify.
        stale_qual = evaluate_stage_gate(
            stage=ExecutionStage.QUALIFICATION,
            candidate_sha=SHA_A,
            worktree_clean=True,
            pre_push_security_passed=True,
            local_tests_passed=True,
            local_tests_sha=SHA_A,
            hosted_ci_passed=True,
            hosted_ci_sha=SHA_B,
            independent_review_passed=True,
            independent_review_sha=SHA_A,
        )
        self.assertFalse(stale_qual.allowed)
        self.assertIn("HOSTED_CI_EXACT_SHA", stale_qual.blocking_gates)

        # Protected merge remains blocked without G3 approval even when qualification passes.
        merge_blocked = evaluate_stage_gate(
            stage=ExecutionStage.PROTECTED_ACTION,
            candidate_sha=SHA_A,
            worktree_clean=True,
            pre_push_security_passed=True,
            local_tests_passed=True,
            local_tests_sha=SHA_A,
            hosted_ci_passed=True,
            hosted_ci_sha=SHA_A,
            independent_review_passed=True,
            independent_review_sha=SHA_A,
            owner_protected_approval=False,
        )
        self.assertFalse(merge_blocked.allowed)
        self.assertIn("OWNER_PROTECTED_APPROVAL_G3", merge_blocked.blocking_gates)

    def test_13_bounded_failure_classification_no_retry_loops(self) -> None:
        t1 = classify_and_bound_failure(
            FailureClassification.TRANSIENT_FAULT,
            validator_id="browser",
            reason_code="STARTUP_TIMEOUT",
            evidence_digest=DIGEST_1,
            attempt_count=1,
        )
        self.assertTrue(t1.retry_allowed)
        self.assertEqual(t1.max_retries, 1)

        t2 = classify_and_bound_failure(
            FailureClassification.TRANSIENT_FAULT,
            validator_id="browser",
            reason_code="STARTUP_TIMEOUT",
            evidence_digest=DIGEST_1,
            attempt_count=2,
        )
        self.assertFalse(t2.retry_allowed)

        for det in (
            FailureClassification.DETERMINISTIC_CAPABILITY,
            FailureClassification.DETERMINISTIC_ATTESTATION,
            FailureClassification.RESOURCE_CONFLICT,
            FailureClassification.INSTRUCTION_BUDGET,
            FailureClassification.POLICY_DENIED,
        ):
            res = classify_and_bound_failure(
                det,
                validator_id="host",
                reason_code="ERR",
                evidence_digest=DIGEST_1,
                attempt_count=1,
            )
            self.assertFalse(res.retry_allowed)
            self.assertEqual(res.max_retries, 0)
        self.assertIn("never kill unrelated", classify_and_bound_failure(FailureClassification.RESOURCE_CONFLICT, validator_id="browser", reason_code="PORT_4192_BUSY", evidence_digest=DIGEST_1).guidance.lower())
        self.assertIn("never trigger unauthorized upgrade", classify_and_bound_failure(FailureClassification.INSTRUCTION_BUDGET, validator_id="cli", reason_code="PROMPT_TOO_LARGE", evidence_digest=DIGEST_1).guidance.lower())

    def test_14_capability_inventory_preflight_and_unavailable_fail_closed(self) -> None:
        unavailable = UnavailableCapabilityInventoryProducer().read_cached_snapshot()
        self.assertEqual(unavailable.status, CapabilityInventoryReadStatus.UNKNOWN)

        desc = _sample_descriptor(observation=InventoryObservationStatus.PRESENT)
        self.assertEqual(availability_from_inventory(desc, verified_host_proof=False), CapabilityAvailabilityState.REPORTED_AVAILABLE)
        self.assertEqual(availability_from_inventory(desc, verified_host_proof=True), CapabilityAvailabilityState.VERIFIED_AVAILABLE)
        denied_desc = _sample_descriptor(observation=InventoryObservationStatus.PRESENT, denied_op=True)
        self.assertEqual(availability_from_inventory(denied_desc, operation_id="ponytail_edit"), CapabilityAvailabilityState.POLICY_DENIED)

        producer = PreflightCapabilityInventoryProducer(
            CapabilityInventoryReadResult(CapabilityInventoryReadStatus.READ, descriptors=(desc,))
        )
        # No trigger -> no refresh (Adjustment 3).
        refreshed, _ = producer.refresh_if_warranted(trigger=None, evaluated_at="2026-12-05T10:00:00Z")
        self.assertFalse(refreshed)
        self.assertFalse(should_refresh_capabilities(snapshot_available=True, trigger=None, evaluated_at="2026-12-05T10:00:00Z"))

        # Stale observation + trigger -> targeted refresh warranted.
        trigger = CapabilityDiscoveryTrigger(
            kind=CapabilityDiscoveryTriggerKind.STALE_OBSERVATION,
            resource_ids=("ponytail-exec",),
        )
        refreshed2, _ = producer.refresh_if_warranted(
            trigger=trigger,
            current_identities=(desc.identity,),
            evaluated_at="2026-12-05T12:00:00Z",
        )
        self.assertTrue(refreshed2)

    def test_15_machine_contract_preserves_route_only_and_sole_dispatch(self) -> None:
        policy_path = REPO_ROOT / "machine" / "governance" / "capability-aware-execution.v1.json"
        payload = json.loads(policy_path.read_text(encoding="utf-8"))
        self.assertTrue(payload["capability_discovery"]["default_route_only_preserved"])
        self.assertFalse(payload["capability_discovery"]["experimental_host_native_default"])
        self.assertTrue(payload["fallback_rules"]["conductor_sole_dispatcher"])
        self.assertFalse(payload["fallback_rules"]["independent_reviewer_self_approval_allowed"])

    def test_16_and_synthetic_sinag_replay_with_utm_and_receipt_integrity(self) -> None:
        # Synthetic SINAG replay:
        # 1) Root implements when Ponytail unavailable; 2) Root reconciles docs when Scribe unavailable;
        # 3) Draft delivery succeeds after pre-push checks; 4) UTM verdict binds same SHA; 5) Final gate blocks without independent review.
        required_utm = {"T0", "T1", "T2", "T3", "T8", "T9"}
        utm_packet = {
            "schema_version": UTM_SCHEMA_VERSION,
            "packet_id": "utm.sinag-replay.1",
            "subject": {"repository": "Baelfyre/Kaos", "revision_sha": SHA_A},
            "release_intent": "NON_RELEASE",
            "stages": [
                {
                    "stage_id": stage_id,
                    "name": UTM_STAGE_NAMES[stage_id],
                    "applicability": "REQUIRED" if stage_id in required_utm else "NOT_APPLICABLE",
                    "owners": list(UTM_STAGE_OWNERS[stage_id]),
                    "rationale": "Required for synthetic replay." if stage_id in required_utm else "Not applicable for synthetic replay.",
                    "evidence_requirements": [f"evidence:{stage_id.lower()}"] if stage_id in required_utm else [],
                }
                for stage_id in UTM_STAGE_IDS
            ],
            "evidence": [
                {
                    "stage_id": stage_id,
                    "revision_sha": SHA_A,
                    "result": "PASS",
                    "evidence_refs": [f"artifact:{stage_id.lower()}"],
                    "limitations": [],
                }
                for stage_id in UTM_STAGE_IDS
                if stage_id in required_utm
            ],
            "human_signoff": {"status": "NOT_REQUESTED", "decision_owner": None, "evidence_refs": []},
        }
        utm_verdict = aggregate_packet(utm_packet)
        self.assertEqual(utm_verdict.disposition, "READINESS_EVIDENCE_COMPLETE")

        evidence = ModelEvidence(
            requested_model="gpt-6-luna",
            requested_effort="max",
            requirement_kind=ModelRequirementKind.PREFERRED,
            verification_status=ModelVerificationStatus.REQUEST_ACCEPTED_RUNTIME_UNVERIFIED,
        )
        receipt = CapabilityExecutionReceipt(
            run_id="sinag-replay-1",
            task_id="nickname-sync",
            stage=ExecutionStage.DRAFT_DELIVERY,
            accountable_role="ponytail",
            actual_executor="root-implementer",
            route_kind=RouteKind.AUTHORIZED_DIRECT_ROOT,
            capability_snapshot_ref="preflight://snap-1",
            model_evidence=evidence,
            policy_rule_and_authority="capability-aware-execution.v1",
            fallback_reason="PONYTAIL_TOOL_UNAVAILABLE",
            owner_exception_ref=None,
            attempt_count=1,
            status=ExecutionReceiptStatus.EXECUTED_WITH_EVIDENCE,
            artifact_or_findings_refs=("test://native/750-pass", "test://browser/9-pass"),
            candidate_sha=SHA_A,
            candidate_tree=TREE_A,
            recorded_at="2026-12-05T10:30:00Z",
            next_eligible_action="PUSH_DRAFT_FOR_HOSTED_CI",
        )
        self.assertEqual(
            validate_receipt_integrity(
                receipt,
                expected_run_id="sinag-replay-1",
                expected_candidate_sha=SHA_A,
                utm_verdict=utm_verdict.to_dict(),
            ),
            (True, "RECEIPT_VALID"),
        )
        # Reject cross-run, stale SHA, and forged digest receipts.
        self.assertEqual(
            validate_receipt_integrity(receipt, expected_run_id="other-run", expected_candidate_sha=SHA_A),
            (False, "CROSS_RUN_RECEIPT"),
        )
        self.assertEqual(
            validate_receipt_integrity(receipt, expected_run_id="sinag-replay-1", expected_candidate_sha=SHA_B),
            (False, "STALE_CANDIDATE_SHA"),
        )
        forged = replace(receipt, receipt_digest_sha256="0" * 64)
        self.assertEqual(
            validate_receipt_integrity(forged, expected_run_id="sinag-replay-1", expected_candidate_sha=SHA_A),
            (False, "FORGED_RECEIPT_DIGEST"),
        )

        # Final qualification still blocks if independent review is missing.
        final_gate = evaluate_stage_gate(
            stage=ExecutionStage.QUALIFICATION,
            candidate_sha=SHA_A,
            worktree_clean=True,
            pre_push_security_passed=True,
            local_tests_passed=True,
            local_tests_sha=SHA_A,
            hosted_ci_passed=True,
            hosted_ci_sha=SHA_A,
            independent_review_passed=False,
        )
        self.assertFalse(final_gate.allowed)
        self.assertIn("INDEPENDENT_REVIEW_EXACT_SHA", final_gate.blocking_gates)


if __name__ == "__main__":
    unittest.main()
