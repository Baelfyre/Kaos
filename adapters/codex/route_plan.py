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

from orchestra_runtime.mcp_transport import _ExactCommandAdapter, build_mcp_stdio_transport

SCHEMA_VERSION = "orchestra.codex-route-plan.v1"
_IDENTIFIER_RE = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,127}$")
_HEX_SHA_RE = re.compile(r"^[0-9a-f]{40}$")

_NON_DISPATCHABLE_POLICIES: dict[str, str] = {
    "dagger": "PLAN_ONLY_GATED",
    "scribe": "EXECUTION_DISABLED_BY_DEFAULT",
}


def native_role_name(slug: str) -> str:
    """Map canonical specialist slug to exported Codex native role name."""
    if not re.fullmatch(r"[a-z][a-z0-9-]*", slug) or slug.endswith("-"):
        raise ValueError(f"Invalid specialist slug: {slug}")
    return "kaos_" + slug.removeprefix("the-").replace("-", "_")


def _resolve_source_commit(repo_root: Path, explicit_commit: str | None) -> str:
    if explicit_commit is not None:
        candidate = explicit_commit.strip().lower()
        if not _HEX_SHA_RE.fullmatch(candidate):
            raise ValueError("source_commit must be a 40-char lowercase git SHA")
        return candidate
    proc = subprocess.run(
        ["git", "-C", str(repo_root), "rev-parse", "HEAD"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0 or not _HEX_SHA_RE.fullmatch(proc.stdout.strip().lower()):
        raise ValueError("Unable to resolve exact source_commit from git HEAD")
    return proc.stdout.strip().lower()


def build_codex_route_plan(
    prompt: str,
    *,
    source_root: Path = ROOT,
    source_commit: str | None = None,
) -> dict[str, object]:
    """Build an advisory, source-bound Codex native route plan from Conductor intake."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt must be a non-empty string")
    commit = _resolve_source_commit(source_root, source_commit)
    transport = build_mcp_stdio_transport(source_root, backing_adapter="codex")
    executor, adapter = transport._runtime_factory()
    result = executor.execute(
        _ExactCommandAdapter(adapter, "conductor"),
        prompt,
        {"orchestra.transport": "codex_route_plan_cli", "current_source_identity": commit},
    )
    metadata = getattr(result.route, "metadata", None)
    if not isinstance(metadata, Mapping):
        raise RuntimeError("Conductor route decision did not include metadata")
    workflow = metadata.get("agentic_workflow_profile")
    task_profile = metadata.get("agentic_task_profile")
    if not isinstance(workflow, Mapping) or not isinstance(task_profile, Mapping):
        raise RuntimeError("Conductor route decision did not produce agentic workflow metadata")

    sequence_steps = []
    for slug in workflow.get("sequence", ()):
        slug_str = str(slug)
        policy = _NON_DISPATCHABLE_POLICIES.get(slug_str, "ELIGIBLE")
        sequence_steps.append(
            {
                "slug": slug_str,
                "native_agent_name": native_role_name(slug_str),
                "native_dispatch_eligible": policy == "ELIGIBLE",
                "eligibility_policy": policy,
            }
        )

    return {
        "schema_version": SCHEMA_VERSION,
        "route_only": True,
        "advisory_only": True,
        "authorizes_execution": False,
        "governance_clearance": False,
        "source_commit": commit,
        "profile_id": workflow.get("profile_id"),
        "source_task_id": workflow.get("source_task_id"),
        "primary_owner": str(workflow["primary_owner"]),
        "required_specialists": [str(item) for item in workflow.get("required_specialists", ())],
        "sequence": sequence_steps,
        "authority_domains": [str(item) for item in task_profile.get("authority_domains", ())],
        "execution_mode": str(task_profile["execution_mode"]),
        "risk_level": str(task_profile["risk_level"]),
        "human_gate_required": bool(workflow.get("human_gate_required", False)),
        "escalation_reasons": [str(item) for item in workflow.get("escalation_reasons", ())],
    }


def validate_route_plan(plan: object, *, expected_source_commit: str) -> dict[str, object]:
    """Validate advisory route-plan schema, bounded identifiers, and exact source_commit."""
    if not isinstance(plan, Mapping):
        raise ValueError("Route plan must be a mapping")
    if plan.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("Unsupported route-plan schema_version")
    if (
        plan.get("route_only") is not True
        or plan.get("advisory_only") is not True
        or plan.get("authorizes_execution") is not False
        or plan.get("governance_clearance") is not False
    ):
        raise ValueError("Route plan must preserve advisory/route-only invariants")
    commit = str(plan.get("source_commit", "")).strip().lower()
    if not _HEX_SHA_RE.fullmatch(expected_source_commit.strip().lower()):
        raise ValueError("expected_source_commit must be a 40-char git SHA")
    if commit != expected_source_commit.strip().lower():
        raise ValueError("Route plan source_commit mismatch or stale plan")
    primary = plan.get("primary_owner")
    if not isinstance(primary, str) or not _IDENTIFIER_RE.fullmatch(primary):
        raise ValueError("Invalid primary_owner in route plan")
    sequence = plan.get("sequence")
    if not isinstance(sequence, list) or not sequence or len(sequence) > 16:
        raise ValueError("Route plan sequence must be a bounded non-empty list")
    for step in sequence:
        if not isinstance(step, Mapping):
            raise ValueError("Route plan step must be a mapping")
        slug = step.get("slug")
        agent = step.get("native_agent_name")
        eligible = step.get("native_dispatch_eligible")
        policy = step.get("eligibility_policy")
        if not isinstance(slug, str) or agent != native_role_name(slug):
            raise ValueError("Mismatched slug/native_agent_name in route plan")
        if type(eligible) is not bool or not isinstance(policy, str):
            raise ValueError("Invalid eligibility fields in route plan")
        expected_policy = _NON_DISPATCHABLE_POLICIES.get(slug, "ELIGIBLE")
        if policy != expected_policy or eligible != (expected_policy == "ELIGIBLE"):
            raise ValueError("Route plan eligibility policy violation")
    return dict(plan)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="kaos-codex-route-plan",
        description="Emit deterministic advisory Codex native route plan without executing.",
    )
    parser.add_argument("--prompt", required=True, help="Task prompt to classify and plan.")
    parser.add_argument("--source", default=str(ROOT), help="Repository root path.")
    parser.add_argument("--source-commit", default=None, help="Explicit 40-char git commit SHA.")
    args = parser.parse_args(argv)
    plan = build_codex_route_plan(
        args.prompt,
        source_root=Path(args.source),
        source_commit=args.source_commit,
    )
    print(json.dumps(plan, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
