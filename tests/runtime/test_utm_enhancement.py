"""UTM enhancement checks: risk selection, evidence integrity and safe execution."""
from __future__ import annotations

from copy import deepcopy
import subprocess

import pytest

from scripts import utm_enhancement as utm
from orchestra_runtime.unified_testing import aggregate_packet

SHA = "a" * 40

def snapshot(paths, clean=True):
    return {
        "repository": "Baelfyre/Kaos", "revision_sha": SHA, "base_sha": "b" * 40,
        "branch": "test-utm", "worktree_clean": clean, "modified_files": paths,
    }

def required(plan):
    return {s["stage_id"] for s in plan["stages"]
            if s["applicability"] == "REQUIRED"}

@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        (["docs/project/guide.md"], {"T0", "T1", "T9"}),
        (["orchestra_runtime/unified_testing.py"], {"T0", "T1", "T2", "T3", "T8", "T9"}),
        (["web/index.html"], {"T0", "T1", "T2", "T4", "T8", "T9"}),
        (["scripts/mcp_server.py"], {"T0", "T1", "T2", "T3", "T7", "T8", "T9"}),
        (["tests/runtime/load_test.py"], {"T0", "T1", "T2", "T5", "T6", "T8", "T9"}),
        (["requirements-dev.txt"], {"T0", "T1", "T2", "T7", "T8", "T9"}),
    ],
)
def test_risk_selection(paths, expected):
    plan = utm.make_plan(snapshot(paths), "Standard")
    assert required(plan) == expected
    assert all(s["rationale"] for s in plan["stages"])
    assert all(s["owners"] for s in plan["stages"])

@pytest.mark.parametrize("profile", utm.PROFILES)
def test_profiles_do_not_change_applicability_or_grant_authority(profile):
    plan = utm.make_plan(snapshot(["scripts/mcp_server.py"]), profile)
    assert plan["runtime_integration_enabled"] is False
    assert plan["protected_actions_authorized"] is False
    assert required(plan) == {"T0", "T1", "T2", "T3", "T7", "T8", "T9"}
    assert "security-review" in next(x for x in plan["stages"] if x["stage_id"] == "T7")[
        "evidence_requirements"
    ]

def test_no_run_does_not_forge_success():
    plan = utm.make_plan(snapshot(["scripts/utm_enhancement.py"]), "Quick")
    report = utm.execute(plan, run=False)
    report["utm_packet"] = utm.packet_from_report(report)
    verdict = aggregate_packet(report["utm_packet"])
    assert verdict.disposition == "WAIT_FOR_EVIDENCE"
    assert verdict.passed_stages == ("T0",)
    assert "T1" in verdict.pending_stages
    assert "T9" in verdict.pending_stages
    assert all(v["status"] == "NOT_RUN" for v in report["checks"].values())

def test_fake_success_does_not_fulfill_external_browser_or_security_checks():
    paths = ["web/index.html", "scripts/mcp_server.py"]
    plan = utm.make_plan(snapshot(paths), "Extended")
    report = utm.execute(plan, run=False)
    for check in report["checks"]:
        report["checks"][check] = {"check_id": check, "status": "PASS",
                                  "output_sha256": "e" * 64}
    packet = utm.packet_from_report(report)
    verdict = aggregate_packet(packet)
    assert verdict.disposition == "WAIT_FOR_EVIDENCE"
    assert "T4" in verdict.pending_stages
    assert "T7" in verdict.pending_stages
    assert "T9" in verdict.pending_stages
    assert not verdict.release_authorized

def test_report_preserves_failed_check_and_blocks_stage():
    plan = utm.make_plan(snapshot(["scripts/utm_enhancement.py"]), "Quick")
    report = utm.execute(plan, run=False)
    report["run_invoked"] = True
    report["execution_identity_verified"] = True
    for check in report["checks"]:
        report["checks"][check] = {"check_id": check, "status": "PASS",
                                  "source": "LOCAL_SUBPROCESS", "revision_sha": SHA,
                                  "command": [utm.sys.executable, *utm.CHECKS[check][0]],
                                  "attempt": 1, "max_attempts": 1, "exit_code": 0,
                                  "stdout": "", "stderr": "",
                                  "output_sha256": utm.hashlib.sha256(b"\n").hexdigest()}
    report["checks"]["utm_unit"]["status"] = "FAIL"
    report["checks"]["utm_unit"]["exit_code"] = 1
    packet = utm.packet_from_report(report)
    verdict = aggregate_packet(packet)
    assert verdict.disposition == "BLOCKED"
    assert "T2" in verdict.failed_stages
    assert "check:utm_unit:sha256:" in packet["evidence"][2]["evidence_refs"][0]

def test_dirty_tree_never_passes_plan_stage():
    plan = utm.make_plan(snapshot(["scripts/utm_enhancement.py"], clean=False), "Quick")
    report = utm.execute(plan, run=False)
    packet = utm.packet_from_report(report)
    assert aggregate_packet(packet).disposition == "WAIT_FOR_EVIDENCE"
    assert packet["evidence"][0]["result"] == "PENDING"
    with pytest.raises(ValueError, match="clean"):
        utm.execute(plan, run=True)

def test_check_runner_uses_shell_free_fixed_command_and_preserves_failure_status(monkeypatch):
    seen = {}
    def fake_run(cmd, **kwargs):
        seen["command"], seen["kwargs"] = cmd, kwargs
        return subprocess.CompletedProcess(cmd, 7, "first failure", "details")
    monkeypatch.setattr(utm.subprocess, "run", fake_run)
    result = utm._run_check("manifest", limit=10)
    assert result["status"] == "FAIL"
    assert result["exit_code"] == 7
    assert result["attempt"] == 1
    assert result["stdout"] == utm.OUTPUT_WITHHELD
    assert result["stderr"] == utm.OUTPUT_WITHHELD
    assert "first failure" not in str(result)
    assert result["redaction_applied"] is True
    assert seen["command"][0] == utm.sys.executable
    assert seen["kwargs"]["check"] is False
    assert "shell" not in seen["kwargs"]

def test_timeout_cannot_be_pass(monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(["python"], 1)
    monkeypatch.setattr(utm.subprocess, "run", timeout)
    result = utm._run_check("structure", limit=1)
    assert result["status"] == "BLOCKED"
    assert result["exit_code"] is None

def test_revision_drift_aborts_execution(monkeypatch):
    plan = utm.make_plan(snapshot(["scripts/utm_enhancement.py"]), "Quick")
    monkeypatch.setattr(utm, "_git", lambda *args: "b" * 40)
    with pytest.raises(ValueError, match="changed"):
        utm.execute(plan, run=True)

def test_unknown_non_document_file_fails_conservatively():
    plan = utm.make_plan(snapshot(["future/opaque.custom"]), "Quick")
    assert {"T2", "T3", "T7", "T8"}.issubset(required(plan))
    assert plan["risk_signals"]["unmapped"] is True


def test_fake_local_pass_receipts_are_not_accepted():
    plan = utm.make_plan(snapshot(["scripts/utm_enhancement.py"]), "Quick")
    report = utm.execute(plan, run=False)
    for check in report["checks"]:
        report["checks"][check] = {"status": "PASS", "output_sha256": "1" * 64}
    packet = utm.packet_from_report(report)
    assert "T2" in aggregate_packet(packet).pending_stages


def test_overseer_guidance_change_requires_functional_and_regression_stages():
    plan = utm.make_plan(snapshot(["skills/overseer/SKILL.md"]), "Quick")
    assert {"T2", "T8", "T9"}.issubset(required(plan))
    assert "T4" not in required(plan)


def test_utm_specific_mirrored_adapters_keep_focused_unit_scope():
    paths = ["scripts/utm_enhancement.py",
             "adapters/codex/skills/overseer/SKILL.md",
             "skills/overseer/UTM_ENHANCEMENT_VALIDATION_GUIDE.md"]
    plan = utm.make_plan(snapshot(paths), "Quick")
    assert next(s for s in plan["stages"] if s["stage_id"] == "T2")[
        "evidence_requirements"] == ["utm_unit", "overseer_contract"]


def test_unknown_profile_rejected():
    with pytest.raises(ValueError, match="Unknown profile"):
        utm.make_plan(snapshot([]), "Unlimited")

def test_stage_packet_matches_existing_v1_schema_semantics():
    plan = utm.make_plan(snapshot(["docs/project/guide.md"]), "Standard")
    report = utm.execute(plan, run=False)
    packet = utm.packet_from_report(report)
    assert packet["schema_version"] == utm.SCHEMA_VERSION
    assert all(ev["revision_sha"] == SHA for ev in packet["evidence"])
    assert all(s["name"] == utm.STAGE_NAMES[s["stage_id"]] for s in packet["stages"])
    assert aggregate_packet(packet).human_signoff_status == "NOT_REQUESTED"

def _observation_fixture(tmp_path, result="PASS", revision=SHA):
    import json
    artifact = tmp_path / "browser-trace.txt"
    artifact.write_text("click resulted in wrong square selection", encoding="utf-8")
    digest = utm.hashlib.sha256(artifact.read_bytes()).hexdigest()
    receipt = tmp_path / "observations.json"
    receipt.write_text(json.dumps({
        "schema_version": "kaos.utm-observations.v1",
        "revision_sha": revision,
        "observations": [{
            "check_id": "browser-interaction", "result": result,
            "runner": "playwright", "command": ["playwright", "test", "chess.spec.js"],
            "browser_engine": "chromium", "viewport": "390x844",
            "interaction_assertions": ["source square deselected after click"],
            "artifacts": [{"path": "browser-trace.txt", "sha256": digest}],
        }],
    }), encoding="utf-8")
    return receipt


def test_external_browser_pass_is_provisional_not_verified(tmp_path):
    path = _observation_fixture(tmp_path)
    external = utm.inspect_observations(path, SHA, {"browser-interaction"})
    assert external[0]["verification"] == "PROVISIONAL_UNTRUSTED_INPUT"
    plan = utm.make_plan(snapshot(["web/index.html"]), "Extended")
    report = utm.execute(plan, run=False)
    report["observations"] = external
    packet = utm.packet_from_report(report)
    verdict = aggregate_packet(packet)
    assert "T4" in verdict.pending_stages
    assert verdict.disposition == "WAIT_FOR_EVIDENCE"


def test_external_browser_negative_blocks_without_becoming_pass(tmp_path):
    path = _observation_fixture(tmp_path, result="FAIL")
    external = utm.inspect_observations(path, SHA, {"browser-interaction"})
    plan = utm.make_plan(snapshot(["web/index.html"]), "Extended")
    report = utm.execute(plan, run=False)
    report["observations"] = external
    verdict = aggregate_packet(utm.packet_from_report(report))
    assert verdict.disposition == "BLOCKED"
    assert "T4" in verdict.failed_stages


def test_external_observations_stale_revision_rejected(tmp_path):
    path = _observation_fixture(tmp_path, revision="b" * 40)
    with pytest.raises(ValueError, match="stale"):
        utm.inspect_observations(path, SHA, {"browser-interaction"})


def test_external_observations_hash_mismatch_rejected(tmp_path):
    path = _observation_fixture(tmp_path)
    (tmp_path / "browser-trace.txt").write_text("tampered", encoding="utf-8")
    with pytest.raises(ValueError, match="hash mismatch"):
        utm.inspect_observations(path, SHA, {"browser-interaction"})


def test_external_observations_path_escape_rejected(tmp_path):
    import json
    path = _observation_fixture(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["observations"][0]["artifacts"][0]["path"] = "../escape.txt"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="unsafe"):
        utm.inspect_observations(path, SHA, {"browser-interaction"})


def test_report_conforms_to_machine_schema():
    import json
    from jsonschema import Draft202012Validator
    plan = utm.make_plan(snapshot(["scripts/utm_enhancement.py"]), "Quick")
    report = utm.execute(plan, run=False)
    report["observations"] = []
    report["utm_packet"] = utm.packet_from_report(report)
    report["verdict"] = aggregate_packet(report["utm_packet"]).to_dict()
    schema_path = utm.ROOT / "machine" / "schemas" / "utm-execution-report.v1.schema.json"
    validator = Draft202012Validator(json.loads(schema_path.read_text(encoding="utf-8")))
    validator.validate(report)


def test_benchmark_metadata_does_not_trigger_pressure_testing():
    plan = utm.make_plan(snapshot(["machine/benchmarking/utm-enhancement-qualification-plan.v1.json"]), "Standard")
    assert "T5" not in required(plan)
    assert "T6" not in required(plan)
    assert plan["risk_signals"]["pressure"] is False


def test_runnable_script_requires_integration_and_security_review():
    plan = utm.make_plan(snapshot(["scripts/utm_enhancement.py"]), "Quick")
    assert {"T3", "T7"}.issubset(required(plan))
    stage = next(x for x in plan["stages"] if x["stage_id"] == "T7")
    assert "security-review" in stage["evidence_requirements"]


def test_quick_utm_candidate_with_machine_readme_uses_focused_tests():
    plan = utm.make_plan(snapshot(["scripts/utm_enhancement.py", "README.json", "CHANGELOG.md"]), "Quick")
    stage = next(x for x in plan["stages"] if x["stage_id"] == "T2")
    assert stage["evidence_requirements"] == ["utm_unit"]


def test_untrusted_output_never_enters_evidence_even_without_secret_labels(monkeypatch):
    import json
    # Construct a PEM-shaped synthetic fixture without embedding a literal
    # private-key block signature in tracked source.
    pem_header = "-----BEGIN " + "PRIVATE " + "KEY-----"
    pem_footer = "-----END " + "PRIVATE " + "KEY-----"
    synthetic_secrets = (
        '"private_key": "SYNTHETIC_JSON_SECRET"',
        "Bearer SYNTHETIC_UNLABELLED_BEARER",
        f"{pem_header}\nSYNTHETIC_PEM_DATA\n{pem_footer}",
    )
    def fake_run(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1,
            "\n".join(synthetic_secrets),
            "traceback: password=ABC123; client_secret=SYNTHETIC_SECRET")
    monkeypatch.setattr(utm.subprocess, "run", fake_run)
    result = utm._run_check("manifest", limit=10)
    assert result["status"] == "FAIL"
    assert result["exit_code"] == 1
    assert result["redaction_applied"] is True
    assert result["stdout"] == utm.OUTPUT_WITHHELD
    assert result["stderr"] == utm.OUTPUT_WITHHELD
    serialized = json.dumps(result)
    for secret in ("SYNTHETIC_JSON_SECRET", "SYNTHETIC_UNLABELLED_BEARER",
                   "SYNTHETIC_PEM_DATA", "ABC123", "SYNTHETIC_SECRET"):
        assert secret not in serialized


def test_timed_out_subprocess_output_is_withheld(monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(["python"], 1, output=b"SYNTHETIC_TIMEOUT_SECRET")
    monkeypatch.setattr(utm.subprocess, "run", timeout)
    result = utm._run_check("manifest", limit=1)
    assert result["status"] == "BLOCKED"
    assert result["stdout"] == utm.OUTPUT_WITHHELD
    assert "SYNTHETIC_TIMEOUT_SECRET" not in str(result)


def test_test_runner_uses_strict_environment_allowlist(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "synthetic-github-token")
    monkeypatch.setenv("SERVICE_PASSWORD", "synthetic-password")
    monkeypatch.setenv("SIGNING_PEM", "synthetic-private-key")
    monkeypatch.setenv("AWS_SESSION", "synthetic-session")
    monkeypatch.setenv("CUSTOM_AUTH_COOKIE", "synthetic-cookie")
    monkeypatch.setenv("PYTHONSTARTUP", "synthetic-untrusted-hook")
    monkeypatch.setenv("ORCHESTRA_APPROVED_BASE_SHA", SHA)
    monkeypatch.setenv("PATH", "synthetic-bin-path")
    seen = {}
    def fake_run(cmd, **kwargs):
        seen.update(kwargs["env"])
        return subprocess.CompletedProcess(cmd, 0, "ok", "")
    monkeypatch.setattr(utm.subprocess, "run", fake_run)
    result = utm._run_check("manifest", limit=10)
    assert result["status"] == "PASS"
    assert result["stdout"] == utm.OUTPUT_WITHHELD
    assert seen["PATH"] == "synthetic-bin-path"
    assert seen["PYTHONDONTWRITEBYTECODE"] == "1"
    assert set(seen) <= utm.TEST_ENV_ALLOWLIST | {"PYTHONDONTWRITEBYTECODE"}
    for secret_name in ("GITHUB_TOKEN", "SERVICE_PASSWORD", "SIGNING_PEM",
                        "AWS_SESSION", "CUSTOM_AUTH_COOKIE", "PYTHONSTARTUP",
                        "ORCHESTRA_APPROVED_BASE_SHA"):
        assert secret_name not in seen


def test_t0_requires_source_bound_plan_proof():
    plan = utm.make_plan(snapshot(["scripts/utm_enhancement.py"]), "Quick")
    report = utm.execute(plan, run=False)
    proof = next(e for e in utm.packet_from_report(report)["evidence"] if e["stage_id"] == "T0")
    assert proof["result"] == "PASS"
    assert proof["limitations"] == []
    assert any(r.startswith("plan:sha256:") for r in proof["evidence_refs"])
    plan["stages"][0]["evidence_requirements"] = []
    missing = next(e for e in utm.packet_from_report(report)["evidence"] if e["stage_id"] == "T0")
    assert missing["result"] == "PENDING"
    assert missing["evidence_refs"] == []


def test_subprocess_output_discarded_before_python_capture(monkeypatch):
    import json
    seen = {}
    def fake_run(cmd, **kwargs):
        seen.update(kwargs)
        return subprocess.CompletedProcess(cmd, 8,
            "SYNTHETIC_SECRET_DO_NOT_RETAIN", "SYNTHETIC_PRIVATE_STDERR")
    monkeypatch.setattr(utm.subprocess, "run", fake_run)
    result = utm._run_check("manifest", limit=10)
    assert seen["stdout"] is subprocess.DEVNULL
    assert seen["stderr"] is subprocess.DEVNULL
    assert "capture_output" not in seen
    assert result["status"] == "FAIL"
    assert result["exit_code"] == 8
    assert result["stdout"] == utm.OUTPUT_WITHHELD
    assert result["stderr"] == utm.OUTPUT_WITHHELD
    assert result["redaction_applied"] is True
    assert result["output_truncated"] is False
    assert "SYNTHETIC_SECRET_DO_NOT_RETAIN" not in json.dumps(result)
    assert "SYNTHETIC_PRIVATE_STDERR" not in json.dumps(result)


def test_imported_observation_secret_metadata_withheld(tmp_path):
    import json
    receipt = _observation_fixture(tmp_path)
    data = json.loads(receipt.read_text(encoding="utf-8"))
    data["observations"][0]["runner"] = "SYNTHETIC_SECRET_RUNNER"
    data["observations"][0]["command"] = ["tool", "--secret=SYNTHETIC_SECRET_ARGUMENT"]
    data["observations"][0]["interaction_assertions"] = ["SYNTHETIC_SECRET_ASSERTION"]
    receipt.write_text(json.dumps(data), encoding="utf-8")
    imported = utm.inspect_observations(receipt, SHA, {"browser-interaction"})
    output = json.dumps(imported)
    for secret in ("SYNTHETIC_SECRET_RUNNER", "SYNTHETIC_SECRET_ARGUMENT",
                   "SYNTHETIC_SECRET_ASSERTION"):
        assert secret not in output
    assert imported[0]["command_sha256"]
    assert imported[0]["assertion_count"] == 1
    assert imported[0]["viewport"] == "390x844"
    assert imported[0]["claimed_result"] == "PASS"
    assert imported[0]["verification"] == "PROVISIONAL_UNTRUSTED_INPUT"


def test_oversized_imported_observations_rejected_before_json_parse(tmp_path):
    receipt = tmp_path / "oversized-observations.json"
    receipt.write_bytes(b"Z" * 1_000_001)
    with pytest.raises(ValueError, match="size bound"):
        utm.inspect_observations(receipt, SHA, {"browser-interaction"})
