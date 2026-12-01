# Unified Testing Mechanism - T0-T9 Supported Optional Contract

**Status:** SUPPORTED_OPTIONAL / ADOPT_OPTIONAL
**Promotion:** DECIDED / ADOPT_OPTIONAL
**Default mode:** NON_MANDATORY / NON_RELEASE
**Runtime integration:** DISABLED
**Authority:** evidence only; this mechanism grants no merge, release, deployment, policy-activation, destructive, or other protected-action authority.

## Purpose

Orchestra already has strong validation capabilities, but they are distributed across specialists, CI workflows, runtime evidence, security review, UI validation, resilience testing, and merge-readiness contracts. The Unified Testing Mechanism (UTM) does not replace those capabilities. It provides a small revision-bound orchestration contract that answers two questions:

1. Which testing stages apply to this change?
2. Is the required evidence for the exact revision complete, pending, or failed?

```text
UTM != TEST_FRAMEWORK
UTM != SPECIALIST_REPLACEMENT
UTM != RELEASE_AUTHORITY
UTM != MERGE_AUTHORITY
UTM != DEPLOYMENT_AUTHORITY
READINESS_EVIDENCE_COMPLETE != RELEASE_AUTHORIZED
```

## Baseline audit

| Stage | Existing Orchestra capability | Primary ownership | Gap UTM addresses |
| --- | --- | --- | --- |
| T0 Applicability & Evidence Plan | Conductor routes multi-domain work; Overseer defines QA scope and evidence | Conductor + Overseer | No common T0-T9 applicability record |
| T1 Smoke / Sanity | Overseer smoke scope; behavior/runtime CI | Overseer | Evidence is not aggregated under one subject revision |
| T2 Functional | Overseer acceptance/pass-fail criteria; runtime tests | Overseer | No shared stage-level applicability/result contract |
| T3 Integration / Contract | Overseer cross-layer/contract evidence; behavior tests | Overseer | No common aggregation semantics |
| T4 UI / UX / Accessibility / User Validation | Cloak owns UI/UX/accessibility; Overseer owns UI readiness evidence | Cloak + Overseer | Rendered/static evidence can exist outside a unified readiness packet |
| T5 Load / Capacity / Performance | Overseer owns QA criteria; Dagger has safe load/stress scenario guidance | Overseer + Dagger | No common applicability/result record |
| T6 Stress / Resilience / Recovery | Dagger owns controlled resilience/failure scenarios; Overseer owns readiness | Dagger + Overseer | No common applicability/result record |
| T7 Security / Privacy / Abuse Resistance | Cipher owns defensive security/privacy review; Overseer owns readiness | Cipher + Overseer | Security evidence is not aggregated with other stage evidence |
| T8 Regression / Compatibility / Portability | Overseer regression scope; Windows/macOS/Ubuntu and Required Analysis CI | Overseer | Cross-platform evidence is separate from other risk stages |
| T9 Readiness Aggregation / Independent Verification | Overseer owns readiness; merge readiness has a separate exact-head protocol | Overseer | Existing merge protocol is intentionally merge-specific, not a general test lifecycle |

### Audit conclusion

Existing mechanisms **partially solve** every domain-specific stage. The confirmed missing capability is a common applicability/evidence envelope and deterministic aggregate verdict. UTM is therefore a thin coordination layer rather than a second QA engine.

## Canonical stages

```text
T0 Applicability & Evidence Plan
T1 Smoke / Sanity
T2 Functional
T3 Integration / Contract
T4 UI / UX / Accessibility / User Validation
T5 Load / Capacity / Performance
T6 Stress / Resilience / Recovery
T7 Security / Privacy / Abuse Resistance
T8 Regression / Compatibility / Portability
T9 Readiness Aggregation / Independent Verification
```

T0 and T9 are always required. T1-T8 are selectively applicable according to the risk surface. Every `NOT_APPLICABLE` stage requires an explicit rationale and may not masquerade as completed evidence.

## Machine contract

Schema:

`machine/schemas/unified-testing-packet.v1.schema.json`

Runtime aggregator:

`orchestra_runtime/unified_testing.py`

Feature decision:

`machine/features/unified-testing-mechanism.v1.json`

Each packet binds evidence to one exact repository revision. Terminal PASS/FAIL evidence must carry evidence references. Evidence for another revision is stale and fails closed.

Aggregate dispositions:

```text
BLOCKED
WAIT_FOR_EVIDENCE
READINESS_EVIDENCE_COMPLETE
```

`READINESS_EVIDENCE_COMPLETE` means only that every required T0-T9 stage has terminal PASS evidence for the packet revision. It does not authorize a transition.

## Optional change-impact and execution enhancement candidate

The source-only UTM enhancement adds an opt-in entry point, `scripts/utm_enhancement.py`. It does not change the existing T0-T9 v1 packet contract, activate runtime integration, or grant a specialist new authority.

- Default invocation (`--profile Quick`) produces only a change-impact plan and a `WAIT_FOR_EVIDENCE` packet.
- `--profile Standard --run --output <outside-repo-path>` runs a fixed, bounded set of existing project-native test commands only on clean committed revisions. A strict subprocess environment allowlist excludes arbitrary host credential variables. Child stdout/stderr are redirected to the OS null device rather than captured or retained (including failure output); reports retain command IDs, exit codes, timestamps, attempt identity, hashes of the withheld-output markers, and post-run repository identity. Follow-up diagnostics require a separately approved safe evidence collection path.
- Quick/Standard/Extended profiles change execution depth, never authorization or evidence applicability. Unknown file categories escalate conservatively.
- Optional `--observations <path>` reads provisional browser, CI and security observations without executing them. A claimed imported PASS is not independently verified and never substitutes for a local command result. Verified-hash negative observations block the relevant stage pending investigation.
- Opt-in `--verify-ci` performs live, read-only public GitHub Actions verification for the exact source head and required native-platform, governance, compatibility and runtime jobs. Missing, stale, failed, or incomplete required jobs remain PENDING. This evidence can close the T8 cross-platform CI requirement only, not T7 security review, T9 independent acceptance, or release governance. It does not use local credentials or Scribe host execution.
- Overseer follows `skills/overseer/UTM_ENHANCEMENT_VALIDATION_GUIDE.md` for T0-T9 review and routes T4 to Cloak, T7 to Cipher, and T5/T6 to Dagger under separate test-target authorization. Tracked Codex adapter guidance retains host-specific frontmatter and mirrors the substantive instructions.
- T9 requires independent review; browser interactions, external security confirmation, cross-platform evidence and approved pressure tests cannot silently become PASS. Scribe host-native remains disabled.
- Report schema: `machine/schemas/utm-execution-report.v1.schema.json`. Pilot risks and unapproved qualification thresholds: `machine/benchmarking/utm-enhancement-qualification-plan.v1.json`. Baseline audit: `docs/testing/UTM_ENHANCEMENT_BASELINE_20261201.md`.

This capability is a development candidate until the exact integrated source, real-browser pilot, comparative evidence and governance are reviewed. It is **not** part of the held v1.12.1 publication clearance.

## Release intent and human sign-off

The default `release_intent` is conceptually `NON_RELEASE`. A packet may explicitly describe a `RELEASE_CANDIDATE`, but this only changes the declared purpose of evidence collection.

Human sign-off is recorded separately as:

```text
NOT_REQUESTED
PENDING
APPROVED
REJECTED
```

Even `RELEASE_CANDIDATE + APPROVED + READINESS_EVIDENCE_COMPLETE` does not grant release authority. The ordinary Orchestra protected-action authority chain still applies.

## Specialist boundaries

- **Conductor**: orchestrates T0 routing and minimum specialist sequence; does not execute domain tests.
- **Overseer**: owns QA strategy, evidence requirements, pass/fail criteria, and T9 readiness review.
- **Cloak**: owns T4 UI/UX/accessibility design evidence; rendered readiness remains Overseer evidence.
- **Dagger**: contributes authorized bounded load/stress/resilience scenarios for T5/T6; never receives execution authority from UTM.
- **Cipher**: contributes defensive security/privacy/abuse-resistance evidence for T7.
- **Ponytail/other implementation owners**: implement tests or fixes when separately routed; UTM does not transfer implementation ownership.

## Fail-closed rules

- Missing required stage evidence -> `WAIT_FOR_EVIDENCE`.
- Pending required evidence -> `WAIT_FOR_EVIDENCE`.
- Any required FAIL -> `BLOCKED`.
- Evidence revision mismatch -> reject packet as stale.
- Duplicate/missing T0-T9 stage declaration -> reject packet.
- T0 or T9 marked not applicable -> reject packet.
- Evidence supplied for a stage declared not applicable -> reject packet.
- Invalid/noncanonical specialist ownership mapping -> reject packet.

## Efficacy and promotion decision

The controlled 15-case baseline-versus-UTM efficacy campaign and independent read-only audit are canonical evidence for the promotion decision.

Measured results include:

- readiness-decision accuracy: 8/15 for the distributed-evidence proxy versus 15/15 for UTM;
- unsafe-case detection: 4/11 for the distributed-evidence proxy versus 11/11 for UTM;
- UTM false positives: 0/4;
- UTM false negatives: 0/11;
- structural-integrity detection: 2/7 for the distributed-evidence proxy versus 7/7 for UTM;
- missing-required-evidence detection: 0/2 for the distributed-evidence proxy versus 2/2 for UTM;
- all preregistered efficacy thresholds passed;
- zero model/provider calls were performed.

The resulting Feature Admission disposition is `ADOPT_OPTIONAL`. The mechanism is supported but non-mandatory and remains non-authorizing. Runtime integration is not enabled by the promotion decision.

The decision intentionally does not claim measured human operator-time savings, live-host token or cost reduction, live-host latency improvement, cross-host generalization, or exact equivalence between the controlled baseline proxy and every historical Orchestra workflow.

Decision evidence:

- `docs/validation/UNIFIED_TESTING_MECHANISM_EFFICACY_2026_08_30.md`
- `docs/validation/UNIFIED_TESTING_MECHANISM_EFFICACY_INDEPENDENT_AUDIT_2026_08_30.md`
- `docs/validation/UNIFIED_TESTING_MECHANISM_PROMOTION_DECISION_2026_08_30.md`
- `machine/benchmarking/utm-efficacy-result.v1.json`
- canonical efficacy commit `c5601f68ba3c84272c17a16bd94e0ddeb67f83b2`

## Rollback / simplification

UTM remains optional and separately reversible. If future evidence shows that its coordination value no longer justifies its maintenance cost or complexity, it may be simplified, deferred, or removed through a new governed Feature Admission decision without changing the authority of existing specialist or CI mechanisms.

Existing validation contracts remain authoritative for their own domains. Optional UTM adoption does not make UTM a second QA engine or a protected-action authority.
