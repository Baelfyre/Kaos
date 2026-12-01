# Orchestra Architecture Overview

Orchestra is a governed orchestration runtime for AI-assisted software development. Its architecture separates **routing**, **domain ownership**, **authority**, **capabilities**, **governance**, **validation**, **evidence**, and **transition control** so success in one layer cannot silently grant permission in another.

## Current control flow

```text
Request / Project Context
        ↓
Governance and trusted authority boundary
        ↓
Deterministic route / eligible specialist set
        ↓
Specialist execution or Tuner coordination
        ↓
Runtime capability + governance enforcement
        ↓
Validation and machine-readable evidence
        ↓
Arbiter transition / human gate / next bounded action
```

For the composed assessment-to-revalidation sequence, see [Evidence-Gated Decision Hierarchy](EVIDENCE_GATED_DECISION_HIERARCHY.md).

## Architectural boundaries

### Routing is not authority

Conductor selects the appropriate specialist or ordered workflow. Route selection does not grant runtime authority, capabilities, governance approval, or permission to bypass a required owner.

Machine sources:

- `../../machine/routing/routes.v1.json`
- `../../machine/specialists/registry.v1.json`

### Governance is not runtime permission

Governance determines whether otherwise authorized work may proceed under project and repository policy. A governance result cannot manufacture an authority grant or runtime capability.

Machine source:

- `../../machine/governance/policy.v1.json`

Human explanation:

- [Governance Layer](../governance/GOVERNANCE_LAYER.md)

### Runtime authority and capabilities are explicit

Trusted runtime composition supplies bounded authority and capability state. Adapter metadata, prompt text, tool names, MCP metadata, validation success, and host support cannot expand that state.

Detailed design record:

- [Authority and Capability Runtime Architecture](../project/AUTHORITY_CAPABILITY_RUNTIME_ARCHITECTURE.md)

That document contains phase-history status language from the runtime-authority implementation campaign. Use it for detailed design semantics, not as the current release-status source.

### Specialists own domain decisions

Specialists retain responsibility for their domains. The Tuner coordinates cross-domain contracts but does not become the owner of architecture, implementation, security, persistence, UI/UX, QA, or governance decisions.

Human routing references:

- [Skill Index](../../SKILL_INDEX.md)
- [Routing Map](../../ROUTING_MAP.md)

### Validation proves outcomes, not permission

Repository and runtime validation produce evidence about structure, behavior, compatibility, safety boundaries, and release readiness. Evidence is bound to exact source identities where required and becomes stale when the tested source changes.

- [Validation Guide](../setup/VALIDATION.md)
- `../../machine/release-evidence/`
- `../../machine/schemas/`

### Integrations are bounded transport surfaces

Adapters, PRAP, host-update tooling, the Developer Portal, and MCP expose or describe Orchestra capabilities without creating a second authority model.

For UAI integrations, host transport selection is separate from specialist and workflow routing. Clear ownership may enable a Conductor-selected direct single-specialist fast route, but `CLEAR_OWNERSHIP != CONDUCTOR_BYPASS` and `FAST_ROUTE != ROUTER_BYPASS`; host capability never grants routing or execution authority.

- [Adapter SDK and PRAP v1](../setup/ADAPTER_SDK_PRAP.md)
- [Host Updates](../setup/HOST_UPDATES.md)
- [Developer Portal](../developer/README.md)
- [MCP stdio Transport](../developer/MCP_STDIO_TRANSPORT.md)

### Optional host-native Scribe bridge (recovery candidate)

The ordinary `scripts/mcp_server.py` entry point remains **route-only**. The separate
`scripts/mcp_server_host_native.py --config <config.json>` entry point requires an
explicit host opt-in, strict JSON configuration, and the sole permitted
`scribe/review-docs` specialist-command pair. It is not a replacement for the
default Conductor routing or authorization model.

The installed Codex CLI 0.172.0 App Server schema exposes only `networkAccess`
under a `readOnly` sandbox; it has no readable-root restriction. A repository
working directory and disabled network do not isolate reads from files outside
the repository. The host-native transport builder therefore fails closed before
constructing the MCP transport or starting an App Server. The default route-only
entry point remains available.

The bridge still applies the selected reasoning effort through the supported
`thread/start` `config.model_reasoning_effort` setting before attesting the
returned thread effort, and it retains explicit `turn/start` effort and strict
attestation. Repository effect evidence covers HEAD/tree/status, selected local
Git metadata, ignored-file content and metadata, and directory inventory. A
matching snapshot is reported only for those recorded scopes; external host
effects are explicitly outside that evidence.

**Status:** Host-native execution is blocked until the host can enforce a
repository-only read scope. No live Scribe analysis or host-bound execution
receipt has been established. Do not describe this optional route as production
ready or activate it globally on the strength of offline tests or this
documentation. Any future live qualification, merging, or activation requires
the applicable owner gates.

## Representation architecture

Orchestra uses different formats for different authority needs:

- Markdown: explanation, rationale, examples, and specialist guidance.
- JSON: structured machine state, contracts, indexes, receipts, provenance, and evidence.
- JSON Schema: deterministic machine-record validation.
- JSONL: append-only or incremental history where appropriate.
- TOON: derived model-context projection only when validated and measurably useful.

See [Hybrid Context Formats](../HYBRID_CONTEXT_FORMATS.md).

## Source-of-truth rule

For exact deterministic facts, prefer the relevant machine contract or exact Git/release evidence. Human documents explain the system and may preserve historical phase wording. If a maintained human document conflicts with a current machine contract, treat that as documentation drift and reconcile it rather than inferring a new machine state from prose.


## Runtime Architecture Refoundation

The pre-v1.8 runtime refoundation is defined in `docs/project/ORCHESTRA_RUNTIME_ARCHITECTURE_REFOUNDATION.md`. AR-2 establishes physical clean/hexagonal layer destinations and begins strangler migration with the shared runtime error contract. Existing public imports remain compatibility-preserved while new flat `orchestra_runtime/*.py` modules are rejected by deterministic architecture tests. Machine discovery is maintained in `README.json`.
