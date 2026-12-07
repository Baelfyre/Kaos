# Kontrolled Kaos on Codex

This adapter provides a Codex-compatible export of the established specialist skills. Kontrolled Kaos is the public product identity; Conductor remains the internal routing specialist. Release and publication status remains governed separately in the [release records](../../docs/reference/releases/README.md).

## Purpose

Codex may reject extended frontmatter fields (like `role`, `activation_level`, etc.) in `SKILL.md`. It expects skill discovery to rely purely on simple `name` and `description` metadata. The product alias `$kaos` is packaged separately from the 14 canonical specialist skills.

This adapter exports Codex-compatible skills with only `name` and `description` in the frontmatter while preserving the original Markdown body, instructions, and progressive disclosure boundaries of the canonical skills.

## Host update planning

Codex is a supported Host Update maturity target. Generate the deterministic read-only plan with:

```text
python scripts/host_update.py --host codex --json
```

The plan may describe the existing fast-forward repository update and Codex validation path, but it never refreshes or reinstalls the active Codex integration. Installed-host mutation requires separate explicit authorization. See `docs/setup/HOST_UPDATES.md`.

## Note

- The canonical skills remain the source of truth. They are metadata-rich and Markdown-first.
- This adapter is exclusively for Codex compatibility.
- It does not replace the Markdown-first framework.

## Optional native agent package

This opt-in path exports named Codex agents from the committed skill roster and portable Codex role sources. It neither invokes nor installs the Kaos plugin, alters the default route-only MCP server, or changes global Codex configuration. It is not a production-readiness or authority grant. The exporter omits Dagger by default.

Use a clean source checkout and an explicitly selected commit SHA; the destination must be a new, separate directory. Python 3.11+ and Git are required.

```text
python adapters/codex/export_native_agents.py --source . --expected-head <commit-sha> --destination <new-directory>
python adapters/codex/export_native_agents.py --source . --expected-head <commit-sha> --destination <new-directory> --verify-only
```

The package contains `.codex/agents/`, `role-sources/` (including portable machine references), and `native-agent-manifest.json`. Source-bound verification compares the complete manifest with the committed source; verification without a source checks internal consistency only, not authenticity. Do not trust or execute a package from an unreviewed source.

Use the standalone package in an isolated, explicitly trusted test workspace. Keep the generated role sources at their package-relative paths. Disable plugins and unrelated MCP servers for a controlled native-agent qualification. Use a persistent parent session: the tested CLI 0.172.0 ephemeral mode failed to load the parent rollout. Use the existing approved sandbox, model policy, and concurrency limits; never disable sandbox protection to make delegation work. Keep root instructions concise; load only the selected role and relevant references. Do not alter global instructions or trust unrelated projects as part of export.

For governed work, the root must follow Conductor's routing contract before native dispatch. A named role registration does not authenticate authorization, prove governance clearance, or permit a child to exceed parent permissions. Specialists other than Conductor report re-entry needs instead of spawning other specialists. Apply the existing frozen contract and Arbiter gates before implementation; independent review remains required. The native package is a separately qualified execution path, not a replacement authority or an automatic production installation.

### Advisory native route-plan helper (`route_plan.py`)

In an opt-in native workspace, generate a deterministic advisory route plan mapping Conductor's workflow sequence to exported `kaos_*` roles without invoking or modifying default route-only MCP:

```text
python adapters/codex/route_plan.py --source . --prompt "<task>"
```

Route-plan output (`orchestra.codex-route-plan.v1`) is strictly informational (`route_only: true`, `advisory_only: true`, `authorizes_execution: false`). Consumers must call `validate_route_plan(plan, expected_source_commit=...)` before acting on it, reject stale or malformed plans fail-closed, and independently re-verify current host permissions, required approvals, and governance constraints before each native role invocation. `dagger` (`PLAN_ONLY_GATED`) and `scribe` (`EXECUTION_DISABLED_BY_DEFAULT`) remain non-dispatchable by default. Keeping only session-scoped native roles in an isolated workspace avoids global skills-catalog budget exhaustion.

## Optional deterministic coordination drafts

For a bounded native-agent workflow, the host may serialize an explicitly decomposed initial Conductor plan with `adapters.codex.compile_coordination_draft.compile_graph` before requesting Tuner's semantic coordination review. This is an opt-in helper for the documented `tuner-protocol-v1` phase graph, not the runtime participant-based collaboration model, a new routing mechanism, or an installed agent. It is not invoked by the exporter or the default MCP path.

```python
from adapters.codex.compile_coordination_draft import compile_graph, digest

# Host-provided plan and independently verified, task-scoped inventories.
graph = compile_graph(
    conductor_plan,
    permitted_roles=verified_permitted_roles,
    required_roles=required_task_roles,
    known_sources=verified_source_paths,
)
graph_sha256 = digest(graph)
```

The plan has a session identifier, explicit steps (id, specialist, domain, ownership_scope, output_contract_type, source_references), sequence_edges and invalidation_edges using protocol section 7.2 field names. All steps are initially required and NOT_REQUESTED; input_contracts remain empty. Only a bounded initial graph is supported, not optional-node routing or later graph revision/reconciliation. The caller verifies the exact committed source, exported role roster, task scope, and source-reference inventory before calling. The helper rejects malformed fields, missing required roles, duplicate identifiers/output owners, unknown references, sequence cycles, isolated sequence nodes and overlapping invalidation triggers. Backward invalidation edges may form cycles. These checks do not establish semantic dependency completeness.

Conductor retains decomposition and routing ownership. Tuner reviews the exact graph's ownership, semantics, and contradictions; domain specialists own their decisions. A digest is a content identity, not reviewer authentication. This helper deliberately has no review-acceptance API, does not resolve or consume governance receipts, and never produces READY/FROZEN, continuation, or implementation authority. Until a trusted host supplies independently authenticated, authorized, exact-state review evidence, no progression may rely on a model's review assertion. Existing specialist acceptance, owner freeze, Arbiter, independent validation, and authorization gates remain unchanged.
