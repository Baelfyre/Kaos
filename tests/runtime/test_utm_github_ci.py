"""Safety and exact-head checks for read-only GitHub CI evidence."""
from __future__ import annotations

import pytest
from scripts import utm_github_ci as ci
from scripts import utm_enhancement as utm
from orchestra_runtime.unified_testing import aggregate_packet

SHA = "a" * 40
BRANCH = "JEO/kaos-utm-enhancement-20261201"

def valid_fetch(path: str):
    if path.startswith("/actions/runs?"):
        runs = []
        for i, name in enumerate(ci.REQUIRED_JOBS, start=100):
            if name == "CodeQL":
                runs.append({
                    "id": i, "name": "PR #1021", "path": "dynamic/github-code-scanning/codeql",
                    "event": "dynamic", "head_sha": SHA, "head_branch": "refs/pull/1021/head",
                    "status": "completed", "conclusion": "success", "run_attempt": 1,
                    "repository": {"full_name": "Baelfyre/Kaos"},
                    "head_repository": {"full_name": "Baelfyre/Kaos"},
                })
            else:
                runs.append({
                    "id": i, "name": name, "event": "pull_request",
                    "head_sha": SHA, "head_branch": BRANCH, "status": "completed",
                    "conclusion": "success", "run_attempt": 1,
                    "repository": {"full_name": "Baelfyre/Kaos"},
                    "head_repository": {"full_name": "Baelfyre/Kaos"},
                })
        return {"workflow_runs": runs}
    run_id = int(path.split("/")[3])
    name = list(ci.REQUIRED_JOBS)[run_id-100]
    jobs = [{"id": j, "name": n, "status": "completed", "conclusion": "success",
             "head_sha": SHA} for j, n in enumerate(ci.REQUIRED_JOBS[name], start=1)]
    return {"jobs": jobs, "total_count": len(jobs)}

def test_four_workflows_and_required_platform_jobs_verified():
    record = ci.verify_public_pr_ci(SHA, BRANCH, fetch=valid_fetch)
    assert record["status"] == "PASS"
    assert len(record["workflows"]) == 4
    assert not record["missing_or_failed"]
    assert len(record["workflow_jobs_sha256"]) == 64


def test_dynamic_codeql_missing_or_failed_job_fails_closed():
    def missing_actions(path: str):
        data = valid_fetch(path)
        codeql_idx = list(ci.REQUIRED_JOBS).index("CodeQL")
        if f"/actions/runs/{100 + codeql_idx}/jobs" in path:
            data["jobs"] = [j for j in data["jobs"] if j["name"] != "Analyze (actions)"]
            data["total_count"] = len(data["jobs"])
        return data

    record = ci.verify_public_pr_ci(SHA, BRANCH, fetch=missing_actions)
    assert record["status"] != "PASS"
    assert any("CodeQL/Analyze (actions):MISSING_OR_DUPLICATE" in x for x in record["missing_or_failed"])

def test_missing_platform_job_not_pass():
    def missing(path):
        data = valid_fetch(path)
        if "/actions/runs/101/jobs" in path:
            data["jobs"] = data["jobs"][:-1]
            data["total_count"] -= 1
        return data
    record = ci.verify_public_pr_ci(SHA, BRANCH, fetch=missing)
    assert record["status"] != "PASS"
    assert any("MISSING_OR_DUPLICATE" in x for x in record["missing_or_failed"])

def test_stale_head_and_wrong_branch_not_pass():
    def stale(path):
        data = valid_fetch(path)
        if path.startswith("/actions/runs?"):
            data["workflow_runs"][0]["head_sha"] = "b"*40
            data["workflow_runs"][1]["head_branch"] = "different"
        return data
    record = ci.verify_public_pr_ci(SHA, BRANCH, fetch=stale)
    assert record["status"] != "PASS"
    assert sum("NOT_RUN" in x for x in record["missing_or_failed"]) >= 2

def test_pending_or_failed_required_job_cannot_pass():
    def fail(path):
        data = valid_fetch(path)
        if "/actions/runs/100/jobs" in path:
            data["jobs"][0]["conclusion"] = "failure"
        return data
    record = ci.verify_public_pr_ci(SHA, BRANCH, fetch=fail)
    assert record["status"] != "PASS"
    assert any("failure" in x for x in record["missing_or_failed"])

def test_network_error_fail_closed():
    def offline(_):
        raise OSError("offline")
    record = ci.verify_public_pr_ci(SHA, BRANCH, fetch=offline)
    assert record["status"] == "BLOCKED"
    assert "API_UNVERIFIED" in record["missing_or_failed"][0]

def test_malformed_revision_rejected_before_network():
    with pytest.raises(ValueError):
        ci.verify_public_pr_ci("-"*40, BRANCH, fetch=valid_fetch)
    with pytest.raises(ValueError):
        ci.verify_public_pr_ci(SHA, "../unsafe", fetch=valid_fetch)

def test_readonly_path_allowlist():
    with pytest.raises(ValueError):
        ci._get("/repos/Baelfyre/Kaos/issues")
    with pytest.raises(ValueError):
        ci._get("/actions/../repos/")

def test_verified_ci_can_close_only_cross_platform_requirement():
    snapshot = {"repository": "Baelfyre/Kaos", "revision_sha": SHA,
                "base_sha": "b"*40, "branch": BRANCH,
                "worktree_clean": True, "modified_files": ["scripts/utm_enhancement.py"]}
    plan = utm.make_plan(snapshot, "Standard")
    report = utm.execute(plan, run=False)
    report["ci_verification"] = ci.verify_public_pr_ci(SHA, BRANCH, fetch=valid_fetch)
    packet = utm.packet_from_report(report)
    result = next(x for x in packet["evidence"] if x["stage_id"] == "T8")
    assert result["result"] == "PENDING"  # local checks are deliberately not executed
    assert any("github-ci:" in ref for ref in result["evidence_refs"])
    assert aggregate_packet(packet).disposition == "WAIT_FOR_EVIDENCE"

def test_stale_ci_never_closes_cross_platform_requirement():
    snapshot = {"repository": "Baelfyre/Kaos", "revision_sha": SHA,
                "base_sha": "b"*40, "branch": BRANCH,
                "worktree_clean": True, "modified_files": ["scripts/utm_enhancement.py"]}
    plan = utm.make_plan(snapshot, "Standard")
    report = utm.execute(plan, run=False)
    record = ci.verify_public_pr_ci(SHA, BRANCH, fetch=valid_fetch)
    record["revision_sha"] = "b"*40
    report["ci_verification"] = record
    packet = utm.packet_from_report(report)
    assert not any(ref.startswith("github-ci:") for ev in packet["evidence"]
                   for ref in ev["evidence_refs"])


def test_latest_run_supersedes_older_successful_rerun():
    def new_failure(path):
        if path.startswith("/actions/runs?"):
            data = valid_fetch(path)
            # Older rerun has the higher attempt number, but is NOT latest run.
            data["workflow_runs"][0]["run_attempt"] = 12
            data["workflow_runs"][0]["run_number"] = 10
            data["workflow_runs"].append({
                "id": 900, "name": list(ci.REQUIRED_JOBS)[0],
                "event": "pull_request", "head_sha": SHA, "head_branch": BRANCH,
                "status": "completed", "conclusion": "failure",
                "run_attempt": 1, "run_number": 11,
                "repository": {"full_name": "Baelfyre/Kaos"},
                "head_repository": {"full_name": "Baelfyre/Kaos"},
            })
            return data
        if path.startswith("/actions/runs/900/"):
            name = list(ci.REQUIRED_JOBS)[0]
            jobs = [{"id": j, "name": n, "status": "completed",
                     "conclusion": "failure", "head_sha": SHA}
                    for j, n in enumerate(ci.REQUIRED_JOBS[name], start=100)]
            return {"jobs": jobs, "total_count": len(jobs)}
        return valid_fetch(path)
    record = ci.verify_public_pr_ci(SHA, BRANCH, fetch=new_failure)
    assert record["status"] != "PASS"
    assert record["workflows"][0]["id"] == 900
    assert any("failure" in x for x in record["missing_or_failed"])


def test_incomplete_workflow_inventory_fails_closed():
    def paginated(path):
        data = valid_fetch(path)
        if path.startswith("/actions/runs?"):
            data["total_count"] = len(data["workflow_runs"]) + 1
        return data
    record = ci.verify_public_pr_ci(SHA, BRANCH, fetch=paginated)
    assert record["status"] == "BLOCKED"
    assert any("API_UNVERIFIED" in x for x in record["missing_or_failed"])


def test_spoofed_pr_codeql_workflow_name_rejected():
    def spoofed(path):
        data = valid_fetch(path)
        if path.startswith("/actions/runs?"):
            data["workflow_runs"] = [
                {
                    "id": 200, "name": "CodeQL", "path": ".github/workflows/codeql.yml",
                    "event": "pull_request", "head_sha": SHA, "head_branch": BRANCH,
                    "status": "completed", "conclusion": "success", "run_attempt": 1,
                    "repository": {"full_name": "Baelfyre/Kaos"},
                    "head_repository": {"full_name": "Baelfyre/Kaos"},
                } if r.get("path") == ci.MANAGED_CODEQL_PATH else r
                for r in data["workflow_runs"]
            ]
        return data
    record = ci.verify_public_pr_ci(SHA, BRANCH, fetch=spoofed)
    assert record["status"] == "PENDING"
    assert "CodeQL:NOT_RUN" in record["missing_or_failed"]


def test_dynamic_codeql_wrong_path_or_wrong_event_rejected():
    def wrong_path(path):
        data = valid_fetch(path)
        if path.startswith("/actions/runs?"):
            for r in data["workflow_runs"]:
                if r.get("path") == ci.MANAGED_CODEQL_PATH:
                    r["name"] = "CodeQL"
                    r["path"] = "dynamic/custom/codeql"
        return data
    record = ci.verify_public_pr_ci(SHA, BRANCH, fetch=wrong_path)
    assert record["status"] == "PENDING"
    assert "CodeQL:NOT_RUN" in record["missing_or_failed"]

    def wrong_event(path):
        data = valid_fetch(path)
        if path.startswith("/actions/runs?"):
            for r in data["workflow_runs"]:
                if r.get("path") == ci.MANAGED_CODEQL_PATH:
                    r["event"] = "pull_request"
        return data
    record2 = ci.verify_public_pr_ci(SHA, BRANCH, fetch=wrong_event)
    assert record2["status"] == "PENDING"
    assert "CodeQL:NOT_RUN" in record2["missing_or_failed"]


def test_wrong_or_missing_repository_rejected():
    def wrong_repo(path):
        data = valid_fetch(path)
        if path.startswith("/actions/runs?"):
            data["workflow_runs"][0]["repository"] = {"full_name": "Attacker/Kaos"}
            data["workflow_runs"][1]["head_repository"] = {"full_name": "Fork/Kaos"}
            data["workflow_runs"][2]["repository"] = None
        return data
    record = ci.verify_public_pr_ci(SHA, BRANCH, fetch=wrong_repo)
    assert record["status"] == "PENDING"
    assert sum("NOT_RUN" in x for x in record["missing_or_failed"]) >= 3


def test_newer_failed_dynamic_codeql_supersedes_older_success():
    codeql_idx = list(ci.REQUIRED_JOBS).index("CodeQL")
    old_id = 100 + codeql_idx
    def newer_fail(path):
        if path.startswith("/actions/runs?"):
            data = valid_fetch(path)
            for r in data["workflow_runs"]:
                if r["id"] == old_id:
                    r["run_number"] = 5
            data["workflow_runs"].append({
                "id": 999, "name": "PR #1021", "path": ci.MANAGED_CODEQL_PATH,
                "event": "dynamic", "head_sha": SHA, "head_branch": "refs/pull/1021/head",
                "status": "completed", "conclusion": "failure", "run_attempt": 1, "run_number": 6,
                "repository": {"full_name": "Baelfyre/Kaos"},
                "head_repository": {"full_name": "Baelfyre/Kaos"},
            })
            return data
        if path.startswith("/actions/runs/999/jobs"):
            jobs = [{"id": j, "name": n, "status": "completed", "conclusion": "failure", "head_sha": SHA}
                    for j, n in enumerate(ci.REQUIRED_JOBS["CodeQL"], start=1)]
            return {"jobs": jobs, "total_count": len(jobs)}
        return valid_fetch(path)
    record = ci.verify_public_pr_ci(SHA, BRANCH, fetch=newer_fail)
    assert record["status"] != "PASS"
    assert any("CodeQL:failure" in x for x in record["missing_or_failed"])
