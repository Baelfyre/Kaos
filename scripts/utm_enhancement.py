"""Optional, non-authorizing Kaos UTM change-impact planner and local test runner.

No default runtime integration, shell commands, external scans or pressure tests.
Run evidence is provisional until the candidate is committed and independently reviewed.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import time
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from orchestra_runtime.unified_testing import (  # noqa: E402
    SCHEMA_VERSION, STAGE_IDS, STAGE_NAMES, STAGE_OWNERS, aggregate_packet,
)
from scripts.utm_github_ci import verify_public_pr_ci  # noqa: E402

PROFILES = ("Quick", "Standard", "Extended")
# These are fixed, project-native commands. No manifest-supplied arbitrary execution.
CHECKS: dict[str, tuple[tuple[str, ...], int]] = {
    "structure": (("scripts/validate_structure.py",), 120),
    "manifest": (("scripts/validate_manifest.py",), 120),
    "utm_unit": (("-m", "pytest", "-q", "tests/runtime/test_unified_testing.py",
                  "tests/runtime/test_utm_enhancement.py",
                  "tests/runtime/test_utm_github_ci.py"), 180),
    "overseer_contract": (("tests/behavior/test_overseer_specialist_knowledge.py",), 120),
    "runtime_core": (("-m", "pytest", "-q", "tests/runtime/test_runtime_core.py",
                      "tests/runtime/test_adapter_contracts.py"), 180),
    "runtime_suite": (("-m", "pytest", "-q", "tests/runtime"), 900),
    "behavior_suite": (("tests/behavior/run_tests.py",), 900),
    "architecture": (("scripts/validation/validate_architecture_boundaries.py",), 120),
    "runtime_guardrail": (("scripts/runtime_guardrail.py", "--enabled", "--enforce"), 120),
}

# Fixed, minimal host environment needed by project-native test processes.
# Unknown environment variables, including unrecognized credential names, are denied.
TEST_ENV_ALLOWLIST = frozenset({
    "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC",
    "HOME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH",
    "APPDATA", "LOCALAPPDATA", "PROGRAMDATA",
    "TEMP", "TMP", "TMPDIR", "VIRTUAL_ENV",
    "LANG", "LANGUAGE", "LC_ALL", "LC_CTYPE", "TZ", "TERM", "CI",
})

# Subprocess output is untrusted. A regex cannot reliably distinguish an
# unlabelled credential from ordinary text, so no raw output enters reports.
OUTPUT_WITHHELD = "[UNTRUSTED_SUBPROCESS_OUTPUT_WITHHELD]"

OUTSIDE_CHECKS = {
    "browser-interaction", "browser-accessibility", "browser-responsive",
    "security-review", "cross-platform-ci", "approved-load", "approved-stress",
    "independent-review", "change-impact-review", "unmapped-functional-review",
}

def _git(*args: str) -> str:
    p = subprocess.run(("git", *args), cwd=ROOT, capture_output=True,
                       text=True, check=False, timeout=30)
    if p.returncode:
        raise ValueError(f"git {' '.join(args)} failed: {p.stderr.strip()[:300]}")
    return p.stdout.strip()

def repository_snapshot(base: str = "origin/main") -> dict[str, Any]:
    sha = _git("rev-parse", "HEAD")
    base_sha = _git("rev-parse", base)
    branch = _git("branch", "--show-current")
    if not branch:
        raise ValueError("Detached HEAD is not a supported UTM execution subject")
    status = _git("status", "--porcelain=v1", "--untracked-files=normal")
    files = set(_git("diff", "--name-only", "--no-renames", base).splitlines())
    files.update(_git("ls-files", "--others", "--exclude-standard").splitlines())
    files.discard("")
    return {
        "repository": "Baelfyre/Kaos", "revision_sha": sha, "base_sha": base_sha,
        "branch": branch, "worktree_clean": not bool(status),
        "modified_files": sorted(files),
    }

def _is_code(path: str) -> bool:
    p = path.lower()
    return (p.startswith(("orchestra_runtime/", "scripts/", "tests/", ".github/",
                          "machine/", "adapters/", "commands/"))
            or p.endswith((".py", ".js", ".ts", ".html", ".css", ".sh", ".ps1"))
            or p in {"plugin.json", "requirements-dev.txt"})

def classify_changes(paths: list[str]) -> dict[str, bool]:
    lower = [p.lower().replace("\\", "/") for p in paths]
    specialist_guidance = any(p.startswith("skills/") and p.endswith(".md") for p in lower)
    # Unknown non-document paths are not safe to dismiss as irrelevant.
    doc = lambda p: p.endswith(".md") and (p.startswith(("docs/", "skills/"))
                                      or p in {"readme.md", "changelog.md"})
    unmapped = any(not _is_code(p) and not doc(p) for p in lower)
    code = any(_is_code(p) for p in lower) or unmapped or specialist_guidance
    integration = unmapped or any(p.startswith(("orchestra_runtime/", "adapters/", ".github/",
                                    "machine/", "commands/", "scripts/"))
                      or "mcp" in p or "host" in p for p in lower)
    ui = any(p.endswith((".html", ".css", ".jsx", ".tsx"))
             or p.startswith(("assets/ui/", "frontend/", "web/", "ui/"))
             for p in lower)
    security = unmapped or any(p.startswith((".github/", "adapters/", "machine/governance/"))
                   or (p.startswith("scripts/") and p.endswith(".py"))
                   or any(k in p for k in ("auth", "security", "secret", "cipher",
                                            "mcp", "transport", "permissions",
                                            "requirements", "runtime_guardrail"))
                   for p in lower)
    pressure = any(p.endswith((".py", ".js", ".ts", ".sh", ".ps1")) and
                   any(k in p.split("/")[-1] for k in
                       ("load_test", "stress_test", "resilience", "performance", "benchmark"))
                   for p in lower)
    return {"code": code, "integration": integration, "ui": ui,
            "security": security, "pressure": pressure, "unmapped": unmapped,
            "specialist_guidance": specialist_guidance}

def stage_checks(stage: str, profile: str, paths: list[str]) -> list[str]:
    utm_only = all(
        p.startswith(("scripts/utm_enhancement.py", "tests/runtime/test_utm_enhancement.py",
                      "tests/runtime/test_unified_testing.py", "orchestra_runtime/unified_testing.py",
                      "docs/project/UNIFIED_TESTING_MECHANISM.md", "docs/testing/UTM_",
                      "machine/schemas/utm-",
                      "machine/benchmarking/utm-enhancement-", "CHANGELOG.md",
                      "README.json", "scripts/utm_github_ci.py",
                      "tests/runtime/test_utm_github_ci.py",
                      "tests/behavior/test_overseer_specialist_knowledge.py",
                      "skills/overseer/UTM_ENHANCEMENT_VALIDATION_GUIDE.md",
                      "skills/overseer/TESTING_CHECKLIST.md",
                      "skills/overseer/RELEASE_READINESS_TEMPLATES.md",
                      "skills/overseer/SKILL.md", "skills/cloak/SKILL.md",
                      "skills/cipher/SKILL.md", "skills/dagger/SKILL.md",
                      "adapters/codex/skills/overseer/",
                      "adapters/codex/skills/cloak/SKILL.md",
                      "adapters/codex/skills/cipher/SKILL.md",
                      "adapters/codex/skills/dagger/SKILL.md"))
        for p in paths
    ) and bool(paths)
    guidance_touched = any(p.startswith(("skills/", "adapters/codex/skills/")) for p in paths)
    mapping = {
        "T0": ["plan"],
        "T1": ["structure", "manifest"],
        "T2": (["utm_unit", "overseer_contract"] if guidance_touched else ["utm_unit"])
              if utm_only and profile == "Quick" else
              (["runtime_suite"] if profile != "Quick" else
               ["runtime_core", "unmapped-functional-review"]),
        "T3": ["architecture", "runtime_core"],
        "T4": ["browser-interaction", "browser-accessibility", "browser-responsive"],
        "T5": ["approved-load"],
        "T6": ["approved-stress"],
        "T7": ["runtime_guardrail", "security-review"],
        "T8": (["runtime_suite", "behavior_suite", "cross-platform-ci"]
               if profile != "Quick" else ["runtime_core", "change-impact-review"]),
        "T9": ["independent-review"],
    }
    return mapping[stage]

def make_plan(snapshot: dict[str, Any], profile: str) -> dict[str, Any]:
    if profile not in PROFILES:
        raise ValueError(f"Unknown profile: {profile}")
    paths = snapshot["modified_files"]
    risks = classify_changes(paths)
    required = {"T0", "T1", "T9"}
    if risks["code"]:
        required |= {"T2", "T8"}
    if risks["integration"]:
        required.add("T3")
    if risks["ui"]:
        required.add("T4")
    if risks["security"]:
        required.add("T7")
    if risks["pressure"]:
        required |= {"T5", "T6"}
    stages = []
    for stage in STAGE_IDS:
        applies = stage in required
        reason = (
            "Always required: applicability, basic smoke or independent readiness."
            if stage in ("T0", "T1", "T9")
            else "Change-impact risk requires this stage: " +
                 ", ".join(k for k, v in risks.items() if v)
            if applies else
            "No mapped change-impact signal for this stage; review file inventory."
        )
        stages.append({
            "stage_id": stage, "name": STAGE_NAMES[stage],
            "applicability": "REQUIRED" if applies else "NOT_APPLICABLE",
            "owners": list(STAGE_OWNERS[stage]), "rationale": reason,
            "evidence_requirements": stage_checks(stage, profile, paths) if applies else [],
        })
    return {"profile": profile, "risk_signals": risks, "stages": stages,
            "subject": snapshot, "runtime_integration_enabled": False,
            "protected_actions_authorized": False}

def _run_check(check_id: str, *, limit: int, subject_sha: str = "") -> dict[str, Any]:
    args, timeout = CHECKS[check_id]
    cmd = [sys.executable, *args]
    stamp = datetime.now(timezone.utc).isoformat()
    begin = time.monotonic()
    # Allow only required process plumbing, never arbitrary host credentials.
    # This is environment minimization, not an OS filesystem isolation boundary.
    env = {key: val for key, val in os.environ.items()
           if key.upper() in TEST_ENV_ALLOWLIST}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        # No child output is required for a PASS/FAIL verdict. Discard at the
        # OS pipe boundary rather than buffering and redacting after capture.
        p = subprocess.run(cmd, cwd=ROOT, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=min(timeout, limit),
                           env=env, check=False)
        status = "PASS" if p.returncode == 0 else "FAIL"
        code: int | None = p.returncode
    except subprocess.TimeoutExpired:
        status, code = "BLOCKED", None
    # Child output never enters Python memory or persisted evidence.
    stdout = stderr = OUTPUT_WITHHELD
    truncated = False
    redacted = True
    digest = hashlib.sha256((stdout + "\n" + stderr).encode("utf-8")).hexdigest()
    return {"check_id": check_id, "status": status, "command": cmd,
            "source": "LOCAL_SUBPROCESS", "revision_sha": subject_sha,
            "start_utc": stamp, "duration_seconds": round(time.monotonic() - begin, 3),
            "exit_code": code, "stdout": stdout, "stderr": stderr,
            "output_sha256": digest, "output_truncated": truncated,
            "redaction_applied": redacted,
            "attempt": 1, "max_attempts": 1}

def execute(plan: dict[str, Any], *, run: bool, timeout: int = 900) -> dict[str, Any]:
    snapshot = plan["subject"]
    if run and not snapshot["worktree_clean"]:
        raise ValueError("Execution requires a clean, committed candidate; preserve dirty work")
    if run and _git("rev-parse", "HEAD") != snapshot["revision_sha"]:
        raise ValueError("Candidate HEAD changed since planning; rerun planning")
    checks = sorted({
        req for stage in plan["stages"] if stage["applicability"] == "REQUIRED"
        for req in stage["evidence_requirements"] if req in CHECKS
    })
    results = {
        check: (_run_check(check, limit=timeout, subject_sha=snapshot["revision_sha"]) if run else
                {"check_id": check, "status": "NOT_RUN", "attempt": 0})
        for check in checks
    }
    post = repository_snapshot() if run else None
    post_verified = bool(post and post["revision_sha"] == snapshot["revision_sha"]
                         and post["branch"] == snapshot["branch"]
                         and post["base_sha"] == snapshot["base_sha"]
                         and post["worktree_clean"])
    return {
        "schema_version": "kaos.utm-execution-report.v1",
        "run_invoked": run, "execution_identity_verified": post_verified,
        "ci_verification": {"status": "NOT_RUN", "source": "PUBLIC_GITHUB_API"},
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "python_version": platform.python_version(), "platform": platform.platform(),
        "plan": plan, "checks": results, "external_checks": sorted(OUTSIDE_CHECKS),
        "live_browser_tested": False, "pressure_tests_executed": False,
    }

def _proven_check(report: dict[str, Any], name: str, sha: str) -> bool:
    value = report["checks"].get(name)
    if not (value and report.get("run_invoked") and
            report.get("execution_identity_verified") and name in CHECKS):
        return False
    cmd = [sys.executable, *CHECKS[name][0]]
    if (value.get("source") != "LOCAL_SUBPROCESS" or
        value.get("revision_sha") != sha or value.get("command") != cmd or
        value.get("attempt") != 1 or value.get("max_attempts") != 1 or
        not isinstance(value.get("stdout"), str) or
        not isinstance(value.get("stderr"), str)):
        return False
    expected_hash = hashlib.sha256((value["stdout"] + "\n" + value["stderr"]).encode("utf-8")).hexdigest()
    if value.get("output_sha256") != expected_hash:
        return False
    if value.get("status") == "PASS":
        return value.get("exit_code") == 0
    if value.get("status") == "FAIL":
        return isinstance(value.get("exit_code"), int) and value["exit_code"] != 0
    return False


def packet_from_report(report: dict[str, Any]) -> dict[str, Any]:
    plan = report["plan"]
    snap = plan["subject"]
    sha = snap["revision_sha"]
    evidence = []
    for stage in plan["stages"]:
        if stage["applicability"] != "REQUIRED":
            continue
        stage_id = stage["stage_id"]
        names = stage["evidence_requirements"]
        proven = [n for n in names if _proven_check(report, n, sha)]
        ci = report.get("ci_verification") or {}
        ci_verified = ("cross-platform-ci" in names
                       and ci.get("source") == "PUBLIC_GITHUB_API"
                       and ci.get("status") == "PASS"
                       and ci.get("revision_sha") == sha
                       and ci.get("branch") == snap["branch"]
                       and len(ci.get("workflows", [])) == 4
                       and not ci.get("missing_or_failed"))
        if ci_verified:
            proven.append("cross-platform-ci")
        missing = [n for n in names if n not in proven]
        failed = [n for n in proven if n in CHECKS and report["checks"][n]["status"] == "FAIL"]
        external_failed = [o for o in report.get("observations", [])
                           if o["check_id"] in names and o["claimed_result"] == "FAIL"]
        # No stage can claim PASS from fabricated, stale, or incomplete receipts.
        if stage_id == "T0":
            # T0 requires an actual, revision-bound plan, not just a clean tree.
            plan_valid = (
                "plan" in names
                and plan.get("subject") == snap
                and isinstance(plan.get("stages"), list)
                and {s.get("stage_id") for s in plan["stages"]} == set(STAGE_IDS)
                and len(plan["stages"]) == len(STAGE_IDS)
                and all(isinstance(s.get("evidence_requirements"), list)
                        for s in plan["stages"])
            )
            if plan_valid:
                proven.append("plan")
                missing = [n for n in names if n not in proven]
            result = ("PASS" if plan_valid and not missing and
                      snap["worktree_clean"] and
                      (not report.get("run_invoked") or report.get("execution_identity_verified"))
                      else "PENDING")
            plan_digest = hashlib.sha256(json.dumps(plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            refs = ([f"git:{sha}", f"plan:sha256:{plan_digest}"]
                    if result == "PASS" else [])
        elif stage_id == "T9":
            result, refs = "PENDING", []
        else:
            result = "FAIL" if failed or external_failed else "PENDING" if missing else "PASS"
            refs = [f"check:{n}:sha256:{report['checks'][n]['output_sha256']}"
                    for n in proven if n in CHECKS]
            if ci_verified:
                refs.append(f"github-ci:{sha}:sha256:{ci['workflow_jobs_sha256']}")
            refs += [f"external-negative:{o['check_id']}:{o['artifact_sha256'][0]}"
                     for o in external_failed]
        evidence.append({
            "stage_id": stage_id, "revision_sha": sha, "result": result,
            "evidence_refs": refs,
            "limitations": ([f"Missing/unverified checks: {', '.join(missing)}"] if missing else [])
            + (["Worktree not clean at planning time."] if not snap["worktree_clean"] else []),
        })
    return {
        "schema_version": SCHEMA_VERSION, "packet_id": f"utm.{sha[:16]}",
        "subject": {"repository": snap["repository"], "revision_sha": sha},
        "release_intent": "NON_RELEASE", "stages": plan["stages"],
        "evidence": evidence,
        "human_signoff": {"status": "NOT_REQUESTED", "decision_owner": None,
                          "evidence_refs": []},
    }

def inspect_observations(path: Path | None, subject_sha: str,
                         required_ids: set[str]) -> list[dict[str, Any]]:
    """Read external browser/security/CI evidence as untrusted, provisional input.

    A claimed PASS never becomes a verified stage PASS from an imported JSON file.
    A negative result with a verified local artifact can still block readiness.
    """
    if path is None:
        return []
    # Read only a bounded input. Untrusted observation files are not receipts
    # and may contain secrets in free-text metadata.
    if path.stat().st_size > 1_000_000:
        raise ValueError("External observation input exceeds size bound")
    with path.open("rb") as observation_file:
        payload = observation_file.read(1_000_001)
    if len(payload) > 1_000_000:
        raise ValueError("External observation input exceeds size bound")
    data = json.loads(payload)
    if (not isinstance(data, dict) or
        data.get("schema_version") != "kaos.utm-observations.v1" or
        data.get("revision_sha") != subject_sha):
        raise ValueError("External observations are malformed or stale for this revision")
    entries = data.get("observations")
    if not isinstance(entries, list) or len(entries) > 32:
        raise ValueError("External observations must be a bounded array")
    parent = path.resolve().parent
    normalized: list[dict[str, Any]] = []
    total_artifact_bytes = 0
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Invalid external observation")
        check_id = entry.get("check_id")
        result = entry.get("result")
        if (check_id not in required_ids or check_id not in OUTSIDE_CHECKS or
            result not in {"PASS", "FAIL", "INCONCLUSIVE"}):
            raise ValueError("External observation check or result invalid/not applicable")
        runner = entry.get("runner")
        command = entry.get("command")
        if (not isinstance(runner, str) or not runner.strip() or len(runner) > 128 or
            not isinstance(command, list) or not 1 <= len(command) <= 32 or
            any(not isinstance(x, str) or not x or len(x) > 4096 for x in command)):
            raise ValueError("External observation lacks bounded executable provenance")
        assertions = entry.get("interaction_assertions")
        browser_engine = entry.get("browser_engine")
        viewport = entry.get("viewport")
        if check_id.startswith("browser-"):
            if (browser_engine not in {"chromium", "firefox", "webkit"} or
                not isinstance(viewport, str) or not re.fullmatch(r"\d{2,4}x\d{2,4}", viewport) or
                not isinstance(assertions, list) or not 1 <= len(assertions) <= 32 or
                any(not isinstance(s, str) or not s or len(s) > 4096 for s in assertions)):
                raise ValueError("Browser observation lacks bounded engine/viewport/assertions")
        artifacts = entry.get("artifacts", [])
        if not isinstance(artifacts, list) or len(artifacts) > 8:
            raise ValueError("External artifacts must be bounded")
        hashes = []
        for art in artifacts:
            if not isinstance(art, dict) or not isinstance(art.get("path"), str):
                raise ValueError("Invalid artifact")
            rel = Path(art["path"])
            target = (parent / rel).resolve()
            if rel.is_absolute() or not target.is_relative_to(parent) or not target.is_file():
                raise ValueError("Missing or unsafe external artifact")
            total_artifact_bytes += target.stat().st_size
            if total_artifact_bytes > 64_000_000:
                raise ValueError("External evidence exceeds resource budget")
            hash_value = hashlib.sha256(target.read_bytes()).hexdigest()
            if hash_value != art.get("sha256"):
                raise ValueError("External artifact hash mismatch")
            hashes.append(hash_value)
        if result in {"PASS", "FAIL"} and not hashes:
            raise ValueError("Terminal external observations require a real artifact")
        normalized.append({
            "check_id": check_id, "claimed_result": result,
            # Keep a digest and non-sensitive platform data, not arbitrary
            # user-provided commands, runner identifiers or assertion strings.
            "runner": "[UNTRUSTED_RUNNER_WITHHELD]",
            "command": ["[UNTRUSTED_COMMAND_WITHHELD]"],
            "command_sha256": hashlib.sha256(json.dumps(command).encode()).hexdigest(),
            "browser_engine": browser_engine if check_id.startswith("browser-") else None,
            "viewport": viewport if check_id.startswith("browser-") else None,
            "interaction_assertions": (["[UNTRUSTED_ASSERTIONS_WITHHELD]"]
                                        if check_id.startswith("browser-") else None),
            "assertion_count": len(assertions) if check_id.startswith("browser-") else 0,
            "artifact_sha256": hashes,
            "verification": "PROVISIONAL_UNTRUSTED_INPUT",
        })
    return normalized


def build_report(profile: str, *, base: str = "origin/main",
                 run: bool = False, timeout: int = 900,
                 observations: Path | None = None,
                 verify_ci: bool = False) -> dict[str, Any]:
    snapshot = repository_snapshot(base)
    plan = make_plan(snapshot, profile)
    report = execute(plan, run=run, timeout=timeout)
    report["ci_verification"] = {"status": "NOT_RUN", "source": "PUBLIC_GITHUB_API"}
    if verify_ci:
        if not snapshot["worktree_clean"] or not repository_snapshot()["worktree_clean"]:
            raise ValueError("CI verification requires clean candidate worktree")
        if repository_snapshot()["revision_sha"] != snapshot["revision_sha"]:
            raise ValueError("Candidate revision changed before CI verification")
        report["ci_verification"] = verify_public_pr_ci(snapshot["revision_sha"],
                                                       snapshot["branch"])
    outside = {req for stage in plan["stages"] for req in stage["evidence_requirements"]
               if req in OUTSIDE_CHECKS}
    report["observations"] = inspect_observations(observations, snapshot["revision_sha"],
                                                   outside)
    packet = packet_from_report(report)
    report["utm_packet"] = packet
    report["verdict"] = aggregate_packet(packet).to_dict()
    return report

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=PROFILES, default="Quick")
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--run", action="store_true",
                        help="Execute only the fixed project-native local checks")
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--observations", type=Path,
                        help="Read-only import of provisional project-native evidence")
    parser.add_argument("--verify-ci", action="store_true",
                        help="Opt-in read-only public GitHub Actions head and job verification")
    args = parser.parse_args()
    if args.output and args.output.resolve().is_relative_to(ROOT.resolve()):
        parser.error("--output must be outside the candidate worktree")
    if not 1 <= args.timeout <= 900:
        parser.error("--timeout must be between 1 and 900 seconds")
    try:
        report = build_report(args.profile, base=args.base, run=args.run,
                              timeout=args.timeout, observations=args.observations,
                              verify_ci=args.verify_ci)
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"UTM_BLOCKED: {exc}", file=sys.stderr)
        return 2
    data = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(data, encoding="utf-8")
        print(f"UTM_REPORT={args.output}")
    else:
        print(data)
    print(f"UTM_DISPOSITION={report['verdict']['disposition']}")
    if report["verdict"]["disposition"] == "BLOCKED":
        return 1
    # A local command failure or timeout is not an ordinary successful run.
    if args.run and any(x["status"] != "PASS" for x in report["checks"].values()):
        return 2
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
