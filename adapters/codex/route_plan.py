"""Read-only deterministic route-plan helper for opt-in Codex native workspaces."""
from __future__ import annotations

import argparse
from collections.abc import Mapping
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from adapters.codex.export_native_agents import role_name as native_role_name
from orchestra_runtime.domain.adaptive.task_profile import (
    AUTHORITY_DOMAINS,
    EXECUTION_MODES,
    RISK_LEVELS,
)
from orchestra_runtime.mcp_transport import _ExactCommandAdapter, build_mcp_stdio_transport

SCHEMA_VERSION = "orchestra.codex-route-plan.v1"
_IDENTIFIER_RE = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,127}$")
_REASON_RE = re.compile(r"^[A-Z0-9][A-Z0-9_.:-]{0,127}$")
_HEX_SHA_RE = re.compile(r"^[0-9a-f]{40}$")

_NON_DISPATCHABLE_POLICIES: dict[str, str] = {
    "dagger": "PLAN_ONLY_GATED",
    "scribe": "EXECUTION_DISABLED_BY_DEFAULT",
}

_ALLOWED_TOP_KEYS = frozenset(
    {
        "schema_version",
        "route_only",
        "advisory_only",
        "authorizes_execution",
        "governance_clearance",
        "source_commit",
        "source_tree",
        "profile_id",
        "source_task_id",
        "primary_owner",
        "required_specialists",
        "sequence",
        "authority_domains",
        "execution_mode",
        "risk_level",
        "human_gate_required",
        "escalation_reasons",
    }
)

_ALLOWED_STEP_KEYS = frozenset(
    {
        "slug",
        "native_agent_name",
        "native_dispatch_eligible",
        "eligibility_policy",
    }
)


def _load_canonical_roster(source_root: Path) -> frozenset[str]:
    registry_path = source_root / "machine" / "specialists" / "registry.v1.json"
    authority_path = source_root / "machine" / "specialists" / "authority-view.v1.json"
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    authority = json.loads(authority_path.read_text(encoding="utf-8"))
    reg_slugs = frozenset(str(item["slug"]) for item in registry.get("specialists", ()))
    auth_slugs = frozenset(str(item["slug"]) for item in authority.get("specialists", ()))
    if not reg_slugs or reg_slugs != auth_slugs:
        raise ValueError("Canonical specialist registry and authority view disagree")
    return reg_slugs


def _git_stdout(repo_root: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo_root), *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise ValueError(f"Git check failed ({' '.join(args)}): {proc.stderr.strip()}")
    return proc.stdout.strip()


def _verify_clean_worktree(repo_root: Path) -> None:
    if _git_stdout(repo_root, "status", "--porcelain=v1"):
        raise ValueError("Source worktree is dirty; refuse route plan on uncommitted source")


def _resolve_source_identity(
    repo_root: Path,
    explicit_commit: str | None = None,
    explicit_tree: str | None = None,
) -> tuple[str, str]:
    _verify_clean_worktree(repo_root)
    actual_commit = _git_stdout(repo_root, "rev-parse", "HEAD").lower()
    actual_tree = _git_stdout(repo_root, "rev-parse", "HEAD^{tree}").lower()
    if not _HEX_SHA_RE.fullmatch(actual_commit) or not _HEX_SHA_RE.fullmatch(actual_tree):
        raise ValueError("Unable to resolve valid git HEAD/tree SHA")
    if explicit_commit is not None:
        candidate = explicit_commit.strip().lower()
        if not _HEX_SHA_RE.fullmatch(candidate) or candidate != actual_commit:
            raise ValueError("Explicit source_commit does not match actual repository HEAD")
    if explicit_tree is not None:
        candidate_tree = explicit_tree.strip().lower()
        if not _HEX_SHA_RE.fullmatch(candidate_tree) or candidate_tree != actual_tree:
            raise ValueError("Explicit source_tree does not match actual repository HEAD tree")
    return actual_commit, actual_tree


def build_codex_route_plan(
    prompt: str,
    *,
    source_root: Path = ROOT,
    source_commit: str | None = None,
    source_tree: str | None = None,
) -> dict[str, object]:
    """Build an advisory, source-bound Codex native route plan from Conductor intake."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt must be a non-empty string")
    canonical_roster = _load_canonical_roster(source_root)
    commit, tree = _resolve_source_identity(source_root, source_commit, source_tree)
    transport = build_mcp_stdio_transport(source_root, backing_adapter="codex")
    executor, adapter = transport._runtime_factory()
    result = executor.execute(
        _ExactCommandAdapter(adapter, "conductor"),
        prompt,
        {"orchestra.transport": "codex_route_plan_cli", "current_source_identity": commit},
    )
    if not result.success or not result.validation.allowed:
        raise ValueError(f"Conductor route rejected ({result.validation.status})")
    metadata = getattr(result.route, "metadata", None)
    if not isinstance(metadata, Mapping):
        raise ValueError("Conductor route decision did not include metadata")
    workflow = metadata.get("agentic_workflow_profile")
    task_profile = metadata.get("agentic_task_profile")
    if not isinstance(workflow, Mapping) or not isinstance(task_profile, Mapping):
        raise ValueError("Conductor route decision did not produce agentic workflow metadata")

    sequence_steps = []
    for slug in workflow.get("sequence", ()):
        slug_str = str(slug)
        if slug_str not in canonical_roster:
            raise ValueError(f"Unknown specialist slug in workflow sequence: {slug_str}")
        policy = _NON_DISPATCHABLE_POLICIES.get(slug_str, "ELIGIBLE")
        sequence_steps.append(
            {
                "slug": slug_str,
                "native_agent_name": native_role_name(slug_str),
                "native_dispatch_eligible": policy == "ELIGIBLE",
                "eligibility_policy": policy,
            }
        )

    plan: dict[str, object] = {
        "schema_version": SCHEMA_VERSION,
        "route_only": True,
        "advisory_only": True,
        "authorizes_execution": False,
        "governance_clearance": False,
        "source_commit": commit,
        "source_tree": tree,
        "profile_id": str(workflow.get("profile_id", "")),
        "source_task_id": str(workflow.get("source_task_id", "")),
        "primary_owner": str(workflow["primary_owner"]),
        "required_specialists": [str(item) for item in workflow.get("required_specialists", ())],
        "sequence": sequence_steps,
        "authority_domains": [str(item) for item in task_profile.get("authority_domains", ())],
        "execution_mode": str(task_profile["execution_mode"]),
        "risk_level": str(task_profile["risk_level"]),
        "human_gate_required": bool(workflow.get("human_gate_required", False)),
        "escalation_reasons": [str(item) for item in workflow.get("escalation_reasons", ())],
    }
    return validate_route_plan(
        plan,
        expected_source_commit=commit,
        expected_source_tree=tree,
        source_root=source_root,
    )


def validate_route_plan(
    plan: object,
    *,
    expected_source_commit: str,
    expected_source_tree: str | None = None,
    source_root: Path = ROOT,
) -> dict[str, object]:
    """Validate advisory route-plan schema, roster membership, consistency, and source binding."""
    if not isinstance(plan, Mapping):
        raise ValueError("Route plan must be a mapping")
    if set(plan.keys()) != _ALLOWED_TOP_KEYS:
        raise ValueError("Route plan contains missing or unexpected top-level keys")
    if plan.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("Unsupported route-plan schema_version")
    if (
        plan.get("route_only") is not True
        or plan.get("advisory_only") is not True
        or plan.get("authorizes_execution") is not False
        or plan.get("governance_clearance") is not False
    ):
        raise ValueError("Route plan must preserve advisory/route-only invariants")

    exp_commit = expected_source_commit.strip().lower()
    if not _HEX_SHA_RE.fullmatch(exp_commit):
        raise ValueError("expected_source_commit must be a 40-char git SHA")
    if str(plan.get("source_commit", "")).strip().lower() != exp_commit:
        raise ValueError("Route plan source_commit mismatch or stale plan")

    exp_tree = expected_source_tree.strip().lower() if expected_source_tree is not None else None
    if exp_tree is not None and not _HEX_SHA_RE.fullmatch(exp_tree):
        raise ValueError("expected_source_tree must be a 40-char git tree SHA")
    plan_tree = str(plan.get("source_tree", "")).strip().lower()
    if not _HEX_SHA_RE.fullmatch(plan_tree):
        raise ValueError("Route plan source_tree must be a 40-char git tree SHA")
    if exp_tree is not None and plan_tree != exp_tree:
        raise ValueError("Route plan source_tree mismatch or stale plan")

    for id_field in ("profile_id", "source_task_id"):
        val = plan.get(id_field)
        if not isinstance(val, str) or not _IDENTIFIER_RE.fullmatch(val):
            raise ValueError(f"Invalid {id_field} in route plan")

    canonical_roster = _load_canonical_roster(source_root)
    primary = plan.get("primary_owner")
    if not isinstance(primary, str) or primary not in canonical_roster:
        raise ValueError("primary_owner is not in canonical specialist roster")

    required = plan.get("required_specialists")
    if not isinstance(required, list) or not required or len(required) > 16:
        raise ValueError("required_specialists must be a bounded non-empty list")
    if any(not isinstance(item, str) or item not in canonical_roster for item in required):
        raise ValueError("required_specialists contains unknown specialist")
    if len(required) != len(set(required)):
        raise ValueError("required_specialists contains duplicate roles")

    sequence = plan.get("sequence")
    if not isinstance(sequence, list) or not sequence or len(sequence) > 16:
        raise ValueError("Route plan sequence must be a bounded non-empty list")
    seq_slugs: list[str] = []
    for step in sequence:
        if not isinstance(step, Mapping) or set(step.keys()) != _ALLOWED_STEP_KEYS:
            raise ValueError("Route plan step must be a mapping with exact schema keys")
        slug = step.get("slug")
        agent = step.get("native_agent_name")
        eligible = step.get("native_dispatch_eligible")
        policy = step.get("eligibility_policy")
        if not isinstance(slug, str) or slug not in canonical_roster:
            raise ValueError("Route plan sequence contains unknown specialist slug")
        if agent != native_role_name(slug):
            raise ValueError("Mismatched slug/native_agent_name in route plan")
        if type(eligible) is not bool or not isinstance(policy, str):
            raise ValueError("Invalid eligibility fields in route plan")
        expected_policy = _NON_DISPATCHABLE_POLICIES.get(slug, "ELIGIBLE")
        if policy != expected_policy or eligible != (expected_policy == "ELIGIBLE"):
            raise ValueError("Route plan eligibility policy violation")
        seq_slugs.append(slug)

    if len(seq_slugs) != len(set(seq_slugs)):
        raise ValueError("Route plan sequence contains duplicate roles")
    if set(seq_slugs) != set(required):
        raise ValueError("Route plan required_specialists and sequence role sets disagree")
    if primary not in seq_slugs:
        raise ValueError("Route plan primary_owner must appear in sequence")

    domains = plan.get("authority_domains")
    if (
        not isinstance(domains, list)
        or not domains
        or len(domains) > len(AUTHORITY_DOMAINS)
        or len(domains) != len(set(domains))
        or any(not isinstance(d, str) or d not in AUTHORITY_DOMAINS for d in domains)
    ):
        raise ValueError("Invalid authority_domains in route plan")

    if plan.get("execution_mode") not in EXECUTION_MODES:
        raise ValueError("Invalid execution_mode in route plan")
    if plan.get("risk_level") not in RISK_LEVELS:
        raise ValueError("Invalid risk_level in route plan")

    human_gate = plan.get("human_gate_required")
    reasons = plan.get("escalation_reasons")
    if type(human_gate) is not bool:
        raise ValueError("human_gate_required must be an exact boolean")
    if not isinstance(reasons, list) or len(reasons) > 16:
        raise ValueError("escalation_reasons must be a bounded list")
    if any(not isinstance(r, str) or not _REASON_RE.fullmatch(r) for r in reasons):
        raise ValueError("escalation_reasons contains invalid reason identifier")
    if human_gate and not reasons:
        raise ValueError("human_gate_required=True requires non-empty escalation_reasons")
    if not human_gate and reasons:
        raise ValueError("escalation_reasons must be empty when human_gate_required=False")

    return dict(plan)


def verify_route_plan_for_prompt(
    plan: object,
    *,
    prompt: str,
    source_root: Path = ROOT,
    expected_source_commit: str,
    expected_source_tree: str | None = None,
) -> dict[str, object]:
    """Validate an advisory plan and verify it matches fresh derivation from clean source."""
    validated = validate_route_plan(
        plan,
        expected_source_commit=expected_source_commit,
        expected_source_tree=expected_source_tree,
        source_root=source_root,
    )
    derived = build_codex_route_plan(
        prompt,
        source_root=source_root,
        source_commit=expected_source_commit,
        source_tree=expected_source_tree,
    )
    if validated != derived:
        raise ValueError("Advisory route plan does not match fresh source derivation for prompt")
    return validated


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="kaos-codex-route-plan",
        description="Emit deterministic advisory Codex native route plan without executing.",
    )
    parser.add_argument("--prompt", required=True, help="Task prompt to classify and plan.")
    parser.add_argument("--source", default=str(ROOT), help="Repository root path.")
    parser.add_argument("--source-commit", default=None, help="Expected 40-char git commit SHA.")
    parser.add_argument("--source-tree", default=None, help="Expected 40-char git tree SHA.")
    args = parser.parse_args(argv)
    plan = build_codex_route_plan(
        args.prompt,
        source_root=Path(args.source),
        source_commit=args.source_commit,
        source_tree=args.source_tree,
    )
    print(json.dumps(plan, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
