# UTM Enhancement Validation and Specialist Handoff Guide

**Status:** Optional source integration. Overseer owns QA strategy and T9 evidence review, not code implementation or protected approvals. The existing T0-T9 packet and governance remain authoritative.

## T0: change-impact review

Bind the plan to the actual repository, base SHA, candidate HEAD, clean worktree state and complete changed-file inventory. Identify behavioral effects in code, tests, CI, plugin manifests, tool adapters and specialist guidance, including mirrored host skills. Unknown extensions or unmapped paths require a conservative review, not silent NOT_APPLICABLE.

Select Quick, Standard or Extended according to risk and evidence cost. These profiles select *depth only*. A Quick run does not waive required UI, security, performance, regression, or independent checks. Preserve the same stage applicability across profiles; change the selected test coverage only with a reason. Record risk, required stage, owner, actual test and absence rationale.

## Stages and evidence ownership

| Stage | Validation and routing |
| --- | --- |
| T0 | Conductor coordinates ownership; Overseer validates applicability, excluded-stage reasons and exact source identity |
| T1 | Project-native build/structure/manifest smoke receipts |
| T2 | Observed functional expectations with actual test results; Ponytail implements tests |
| T3 | Real integration, contract and dependency boundary, not mocks as replacement for the failure boundary |
| T4 | Cloak's static UI/accessibility findings plus real browser evidence reviewed by Overseer |
| T5 | Bounded load/capacity only under explicit approved non-production target, workload and ceilings; Dagger owns scenario preparation |
| T6 | Stress, spike, recovery and optional soak only under separate explicit approval and abort/rollback envelope |
| T7 | Cipher's defensive security review and triage, not a scanner-green assumption; technical findings remain separate from Governor's release compliance decision |
| T8 | Revision-bound regression, compatibility and supported platform CI; first failures and skipped matrix cells remain visible |
| T9 | Independent review and readiness aggregation by Overseer, with release authority retained by the established governance chain |

Do not redefine UTM as a replacement test framework. Reuse existing CI, project-native tests, browser harnesses and specialist contracts. Avoid duplicate full-suite execution when the exact commit has already been qualified in CI and a narrower check is sufficient to inspect changed behavior.

## Evidentiary states

Use explicit **PASS, FAIL, PENDING/NOT_RUN, BLOCKED, INCONCLUSIVE and NOT_APPLICABLE** distinctions. A missing required check is PENDING, not N/A. Failed evidence remains failed even if an unrelated later check passes. A previous revision's passing receipt never qualifies the current revision.

For an executed result, retain source HEAD, base SHA, environment/OS/browser versions, exact command or scenario, test-data revision, timestamp, test status, exit code, first failure, later attempts, hashes and artifact reference. A code diff, test implementation, static UI inspection, declared provider capability, test plan or manual PASS claim does not prove actual execution.

The optional source runner is `scripts/utm_enhancement.py`. Default mode plans only. `--run` executes only fixed project-native local checks on a clean committed checkout; `--verify-ci` additionally performs read-only public GitHub Actions verification for exact PR head and named native-platform jobs. CI evidence is not legal, IP, privacy, or human sign-off. Importing observations with `--observations` never grants PASS by itself, even with hashes; negative observations can block pending triage. Evidence must be stored outside a clean candidate worktree.

## Browser validation (T4)

Require real, unforced pointer/mouse interactions with state assertions, not DOM-only inspection. Include keyboard/focus, representative touch where relevant, responsive viewports from supported devices, accessible names, label-content-name parity, contrast where measurable, overlays and hit testing, scroll/overflow, console and network behavior. Associate screenshots/traces/recordings with the tested *application* revision and exact browser/harness identities. Static Cloak checks and API tests cannot substitute for rendered T4.

The frozen chess benchmark is a useful failure-detection fixture. Its SOLO source-square selection failures and KAOS accessibility mismatches must be reported as independent historical defects unless reproduced against the reviewed candidate. An unrelated Kaos plugin code change does not automatically make T4 applicable.

## Security and resilience (T5-T7)

Cipher interprets dependency, code-scanning, secrets/configuration, and API trust-boundary findings for T7. Avoid disclosing raw secrets. A passing static scanner does not certify exploit absence; unreviewed findings remain PENDING. The Governor separately decides compliance sufficiency for release.

Dagger may design workload, stress, spike, recovery and optional soak scenarios. UTM must never initiate load/fault/chaos from a plan alone. Before any execution, require named target owner, verified isolated non-production target, exact workload and duration, concurrency/RPS and resource ceilings, stop conditions, rollback/recovery, monitoring, and explicit approval. No generic pressure target exists for this UTM source upgrade.

## T9 independent readiness

Overseer must review the exact integrated candidate and compare the T0 plan to actual T1-T8 evidence, material limitations, retained first failures and residual risks. Preserve strict independence between test evidence, specialist findings, and protected transition authority: T9 PASS is not approval to merge, release, deploy, globally install, or activate host-native execution.

The v1.12.1 release remains subject to the repository Release Gates policy and separate attributable decisions from Steward, Governor, Arbiter and Overseer. Do not manufacture signatures or infer release clearance from green CI.

Host-native Scribe execution remains disabled when repository-only read isolation is not enforceable. This UTM upgrade only uses ordinary bounded local tests and read-only GitHub evidence. It does not invoke Scribe through that host-native path.

## Review handoff

Report one compact matrix: stage, applicability, owning specialist, selected proof, result, missing checks, revision, and residual risk. Separately state whether each of the following is verified, pending or out of scope: CI, real browser, Cipher security review, Dagger pressure approval, independent T9, governance release gates. Stop on unsafe drift, unverified external evidence, or a failed required gate.
