# Capability-Aware Execution & Mode Retention Policy

## Purpose
Defines capability-aware routing, model-evidence verification, orchestration mode retention, and stage-specific delivery gates (`machine/governance/capability-aware-execution.v1.json`) without weakening security, independent review, or protected action approvals.

## Core Rules
1. **Owner Authorization & Precedence**: Owner authorization remains subject to higher-priority security, host, and protected governance constraints (`PROTECTED_GOVERNANCE` > `SECURITY_HOST_BOUNDARY` > `OWNER_TASK` > `REPO_LOCAL_POLICY` > `HOST_USER_DEFAULT`). Same-level model/effort conflicts emit `POLICY_CONFLICT` and fail closed.
2. **Orchestration Mode Retention**: Retain an established orchestration/team mode and concurrency cap throughout the authorized task. Prompt once (`PROMPT_ONCE`) only when required mode selection is genuinely missing; never guess or silently alter concurrency caps.
3. **Preflight Capability Discovery**: Discover host capabilities during preflight (`PreflightCapabilityInventoryProducer`) and refresh only when new evidence or changed circumstances warrant it (`should_refresh_capabilities`). Default route-only plugin behavior and disabled experimental host-native execution are preserved.
4. **Model Evidence Truthfulness**: `REQUEST_ACCEPTED_RUNTIME_UNVERIFIED` and `NOT_OBSERVABLE` are never runtime verification. Self-reported identity cannot produce `VERIFIED_MATCH`. `MANDATORY_VERIFIED` blocks on unverified/mismatch unless a valid non-expired, non-revoked `ScopedOwnerException` applies and no higher-priority security/host rule forbids it. `PREFERRED` may proceed under eligible routes with unverified status recorded truthfully.
5. **Accountability vs Fallback**: Conductor remains sole dispatcher and records `accountable_role` separately from `actual_executor`. When `ponytail` or `scribe` is unavailable on the host surface, route to an equivalent authorized executor or authorized direct root without fake specialist calls. Never substitute the implementation author for an independent reviewer.
6. **Route-Only Acknowledgments**: `NOT_REQUIRED` route-only responses map to `ROUTE_ACKNOWLEDGED` or `NOT_APPLICABLE_WITH_RATIONALE` (requiring rule and rationale), never execution completion or governance clearance.
7. **Bounded Failure Handling**: Allow at most one bounded retry for `TRANSIENT_FAULT`, zero retries for deterministic capability/attestation/policy failures, isolated/serial handling for `RESOURCE_CONFLICT` (never kill unrelated processes), and policy-preserving compaction for `INSTRUCTION_BUDGET` (never trigger unauthorized upgrades).
8. **Stage-Specific Delivery Gates**: See [Release Gates](../governance/RELEASE_GATES.md) for `DEVELOPMENT_CANDIDATE` -> `DRAFT_DELIVERY` -> `QUALIFICATION` -> `PROTECTED_ACTION`.

## Production Call Sites
| Surface | Integration | Truthfulness & Remaining Boundaries |
|---|---|---|
| MCP `tools/call` (`orchestra_runtime/mcp_transport.py`) | Emits `_meta["io.orchestra/executionReceipt"]` (`orchestra.mcp-execution-receipt.v1`) via `classify_route_only_response`, `RouteKind`, and `ExecutionReceiptStatus` | Separates `ROUTE_ONLY_ACKNOWLEDGMENT` / `ROUTE_ACKNOWLEDGED` (`substantive_execution: false`) from `SPECIALIST_EXECUTION` / `EXECUTED_WITH_EVIDENCE` (`substantive_execution: true`) and `BLOCKED`; `independent_review_completed` and `governance_clearance` remain `false`. |
| Conductor / AWF (`orchestra_runtime/application/use_cases/agentic_workflow.py`) | `plan_agentic_workflow` & `plan_agentic_workflow_from_intake` invoke `_build_capability_execution_plan` when `capability_context` is supplied | Enforces mode retention/prompt-once, preflight capability refresh check, model precedence/policy, role fallback (`accountable_role` vs `actual_executor`), independent-review protection, and stage gates; experimental host-native Scribe remains disabled and effective model attestation remains host-limited. |
