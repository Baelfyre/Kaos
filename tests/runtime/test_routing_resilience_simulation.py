from pathlib import Path
import pytest

from orchestra_runtime.status import collect_project_status
from orchestra_runtime.evidence import EvidenceMismatchError, SourceStateReceipt, ValidationExecutionReceipt
from orchestra_runtime.remediation_circuit import (
    CircuitConstraint, CircuitReason, RemediationCircuitState, failure_signature, request_remediation, record_success,
)
from orchestra_runtime.domain.execution import lifecycle as life
from orchestra_runtime.domain.governance.authority import AuthorityProvenance, ProvenanceSource
from orchestra_runtime.shared.errors import ConflictingTerminalSignalError, InvalidLifecycleSignalError


@pytest.mark.parametrize("release", ["v1.14.0", "`v1.14.0`"])
def test_status_reads_current_release_and_phase(tmp_path: Path, release: str):
    (tmp_path / "PROJECT_STATE.md").write_text(
        f"# Project State\n\n- **Current Public Release:** {release}\n"
        "- **Active Phase:** Routing refinement\n"
        "- **Next Active Software Task:** Historical task\n",
        encoding="utf-8",
    )
    status, unknown, _ = collect_project_status(tmp_path)
    assert status.current_release == "v1.14.0"
    assert status.active_phase == "Routing refinement"
    assert "project.current_release" not in unknown
    assert "project.active_phase" not in unknown


def test_status_preserves_legacy_phase_and_reports_missing_values(tmp_path: Path):
    state = tmp_path / "PROJECT_STATE.md"
    state.write_text("- **Current Public Release:** `v1.1.2`\n- **Next Active Software Task:** Legacy task\n", encoding="utf-8")
    status, _, _ = collect_project_status(tmp_path)
    assert (status.current_release, status.active_phase) == ("v1.1.2", "Legacy task")
    state.write_text("# No release information\n", encoding="utf-8")
    status, unknown, _ = collect_project_status(tmp_path)
    assert status.current_release is None and status.active_phase is None
    assert {"project.current_release", "project.active_phase"}.issubset(unknown)


def test_local_remediation_budget_exhaustion_preserves_audit():
    state = RemediationCircuitState(project_id="test", unit_id="unit", envelope_id="envelope")
    for index in range(3):
        digest = failure_signature(validator_id="fixture", reason_code=f"FAIL_{index}", evidence_digest="a" * 64)
        decision = request_remediation(state, failure_digest=digest)
        assert decision.constraint is CircuitConstraint.ALLOW_REMEDIATION
        state = decision.state
    denied = request_remediation(state, failure_digest=failure_signature(
        validator_id="fixture", reason_code="FAIL_4", evidence_digest="b" * 64,
    ))
    assert denied.constraint is CircuitConstraint.ESCALATE_HUMAN
    assert denied.reason is CircuitReason.TOTAL_BUDGET_EXHAUSTED
    assert denied.state.total_remediation_attempts == 3
    recovered = record_success(denied.state, progress_digest="c" * 64)
    assert recovered.state.total_remediation_attempts == 3


def test_stale_and_conflicting_lifecycle_signals_fail_closed():
    provenance = AuthorityProvenance(ProvenanceSource.TRUSTED_COMPOSITION, "runtime.policy", "1", "runtime")
    def signal(name, kind, expected, requested, output=""):
        terminal = life.StructuredTerminalResult("run-1", requested, requested.value, output) if requested.terminal else None
        return life.LifecycleSignal(name, "run-1", kind, expected, requested, requested.value, "runtime", provenance, terminal_result=terminal)
    initial = life.initialize_lifecycle_snapshot("run-1")
    active = life.apply_lifecycle_signal(initial, signal("activate", life.LifecycleSignalType.ACTIVATE, life.LifecycleState.INITIALIZING, life.LifecycleState.ACTIVE))
    with pytest.raises(InvalidLifecycleSignalError, match="expected state"):
        life.apply_lifecycle_signal(active, signal("stale", life.LifecycleSignalType.WAIT, life.LifecycleState.INITIALIZING, life.LifecycleState.WAITING))
    complete = signal("complete", life.LifecycleSignalType.COMPLETE, life.LifecycleState.ACTIVE, life.LifecycleState.COMPLETED, "done")
    closed = life.apply_lifecycle_signal(active, complete)
    assert life.apply_lifecycle_signal(closed, complete) is closed
    with pytest.raises(ConflictingTerminalSignalError):
        life.apply_lifecycle_signal(closed, signal("complete", life.LifecycleSignalType.COMPLETE, life.LifecycleState.ACTIVE, life.LifecycleState.COMPLETED, "changed"))


def test_stale_evidence_cannot_claim_current_head():
    receipt = SourceStateReceipt(
        repository="example/project", canonical_branch="main", live_canonical_sha="a" * 40,
        pull_request_number=1, exact_pr_head="b" * 40, merge_or_squash_sha="a" * 40,
        verification_timestamp="2026-12-27T00:00:00Z", verification_method="GITHUB_API",
    )
    with pytest.raises(EvidenceMismatchError):
        receipt.assert_pr_head("c" * 40)
    result = ValidationExecutionReceipt(
        command_id="fixture", command=("pytest",), exit_code=1,
        started_at="2026-12-27T00:00:00Z", finished_at="2026-12-27T00:00:01Z",
        stdout_sha256="a" * 64, stderr_sha256="b" * 64,
        head_before="a" * 40, head_after="b" * 40,
    )
    assert result.exact_state_preserved is False
    with pytest.raises(EvidenceMismatchError):
        result.assert_claimed_verdict("PASS")
