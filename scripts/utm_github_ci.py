"""Opt-in read-only public GitHub CI verification for Kaos UTM.

This is evidence retrieval, not release approval. No credentials, host MCP or
GitHub write API are used. HTTP failures and missing jobs fail closed.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

API_BASE = "https://api.github.com/repos/Baelfyre/Kaos"
REPOSITORY_FULL_NAME = "Baelfyre/Kaos"
MANAGED_CODEQL_PATH = "dynamic/github-code-scanning/codeql"
MANAGED_CODEQL_EVENT = "dynamic"
REQUIRED_JOBS: dict[str, frozenset[str]] = {
    "validate": frozenset({"validate", "runtime-tests"}),
    "Cross-platform Validation": frozenset({
        "native-windows-latest", "native-macos-latest", "native-ubuntu-latest",
    }),
    "CodeQL": frozenset({"Analyze (python)", "Analyze (actions)"}),
    "Governance Check": frozenset({"governance-check"}),
}


def _run_matches_repository(run: dict[str, Any]) -> bool:
    repo = run.get("repository")
    if not isinstance(repo, dict) or repo.get("full_name") != REPOSITORY_FULL_NAME:
        return False
    head_repo = run.get("head_repository")
    if head_repo is not None:
        if not isinstance(head_repo, dict) or head_repo.get("full_name") != REPOSITORY_FULL_NAME:
            return False
    return True

def _get(path: str) -> dict[str, Any]:
    if not path.startswith("/actions/") or ".." in path or "://" in path:
        raise ValueError("Unapproved GitHub API path")
    request = Request(
        API_BASE + path,
        headers={"Accept": "application/vnd.github+json",
                 "User-Agent": "kaos-utm-readonly-evidence-v1"},
        method="GET",
    )
    with urlopen(request, timeout=15) as response:
        if response.status != 200:
            raise ValueError(f"GitHub API returned HTTP {response.status}")
        payload = response.read(4_000_001)
    if len(payload) > 4_000_000:
        raise ValueError("GitHub API response exceeded size bound")
    data = json.loads(payload)
    if not isinstance(data, dict):
        raise ValueError("GitHub API returned invalid JSON object")
    return data

def verify_public_pr_ci(sha: str, branch: str, *, fetch=_get) -> dict[str, Any]:
    if (len(sha) != 40 or any(c not in "0123456789abcdef" for c in sha)
        or not branch or any(c not in
            "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_/."
            for c in branch) or ".." in branch or len(branch) > 180):
        raise ValueError("Untrusted revision or branch input")
    checked = datetime.now(timezone.utc).isoformat()
    result: dict[str, Any] = {
        "source": "PUBLIC_GITHUB_API", "status": "BLOCKED",
        "revision_sha": sha, "branch": branch,
        "checked_utc": checked, "workflows": [],
        "missing_or_failed": [],
    }
    try:
        data = fetch(f"/actions/runs?head_sha={sha}&per_page=100")
        runs = data.get("workflow_runs")
        if not isinstance(runs, list):
            raise ValueError("GitHub workflow inventory missing")
        if int(data.get("total_count", len(runs))) > len(runs):
            raise ValueError("GitHub workflow inventory pagination incomplete")
        for name, required_jobs in REQUIRED_JOBS.items():
            if name == "CodeQL":
                candidates = [
                    run for run in runs if isinstance(run, dict)
                    and run.get("path") == MANAGED_CODEQL_PATH
                    and run.get("event") == MANAGED_CODEQL_EVENT
                    and run.get("head_sha") == sha
                    and _run_matches_repository(run)
                ]
            else:
                candidates = [
                    run for run in runs if isinstance(run, dict)
                    and run.get("name") == name and run.get("event") == "pull_request"
                    and run.get("head_branch") == branch and run.get("head_sha") == sha
                    and _run_matches_repository(run)
                ]
            if not candidates:
                result["missing_or_failed"].append(f"{name}:NOT_RUN")
                continue
            # run_attempt orders retries within ONE run; it must never
            # elevate an old successful rerun over a newer failed run.
            run = max(candidates, key=lambda x: (
                int(x.get("run_number") or 0), int(x.get("id") or 0),
                int(x.get("run_attempt") or 1),
            ))
            run_id = run.get("id")
            if not isinstance(run_id, int) or run_id < 1:
                raise ValueError("Invalid GitHub run identity")
            workflow = {"name": name, "id": run_id,
                        "status": run.get("status"), "conclusion": run.get("conclusion"),
                        "jobs": []}
            result["workflows"].append(workflow)
            if run.get("status") != "completed" or run.get("conclusion") != "success":
                result["missing_or_failed"].append(
                    f"{name}:{run.get('conclusion') or run.get('status')}"
                )
            jobs_data = fetch(f"/actions/runs/{run_id}/jobs?per_page=100")
            jobs = jobs_data.get("jobs")
            if not isinstance(jobs, list) or int(jobs_data.get("total_count", len(jobs))) > len(jobs):
                raise ValueError("GitHub job inventory missing or incomplete")
            for job_name in sorted(required_jobs):
                matches = [
                    j for j in jobs if isinstance(j, dict)
                    and j.get("name") == job_name and j.get("head_sha") == sha
                ]
                if len(matches) != 1:
                    result["missing_or_failed"].append(f"{name}/{job_name}:MISSING_OR_DUPLICATE")
                    continue
                job = matches[0]
                workflow["jobs"].append({
                    "name": job_name, "id": job.get("id"),
                    "status": job.get("status"), "conclusion": job.get("conclusion"),
                })
                if job.get("status") != "completed" or job.get("conclusion") != "success":
                    result["missing_or_failed"].append(
                        f"{name}/{job_name}:{job.get('conclusion') or job.get('status')}"
                    )
        result["status"] = ("PASS" if not result["missing_or_failed"]
                            and len(result["workflows"]) == len(REQUIRED_JOBS)
                            else "PENDING")
    except (HTTPError, URLError, OSError, TimeoutError, ValueError, TypeError, KeyError,
            json.JSONDecodeError) as exc:
        result["missing_or_failed"].append(f"API_UNVERIFIED:{type(exc).__name__}:{str(exc)[:180]}")
    canonical = json.dumps(result["workflows"], sort_keys=True, separators=(",", ":"))
    result["workflow_jobs_sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
    return result
