# UTM enhancement: baseline, change-impact pilot and qualification boundaries

Plan: KAOS-UTM-ENHANCEMENT-01
Baseline: Baelfyre/Kaos main at 7ae557a0b692ce4ce32edc08e9532de229ad1a56 (2026-12-01)
Source-release identity: unpublished v1.12.1. This development does not tag, publish, activate, or globally install it.
Approval scope: source implementation and non-destructive local validation only. Merge and activation are separate.

## P0 evidence-based inventory

- Existing UTM is `SUPPORTED_OPTIONAL` and `ADOPT_OPTIONAL`, with runtime integration `DISABLED`: `docs/project/UNIFIED_TESTING_MECHANISM.md`, `machine/features/unified-testing-mechanism.v1.json`.
- The existing T0-T9 schema, names, ownership and packet aggregator are in `machine/schemas/unified-testing-packet.v1.schema.json` and `orchestra_runtime/unified_testing.py`. The latter validates revision equality, not command execution provenance.
- `tests/runtime/test_unified_testing.py` covers packet success, missing/pending/failed evidence, stale revisions, canonical owners and non-authorizing readiness.
- Native project testing already exists: `.github/workflows/validate.yml` executes behavior and runtime tests with JUnit and coverage; `cross-platform-validation.yml` runs on native Windows, Ubuntu and macOS.
- Specialist sources `skills/overseer/SKILL.md`, `skills/cloak/SKILL.md`, `skills/cipher/SKILL.md` and `skills/dagger/SKILL.md` retain their authority boundaries.
- No general, project-specific real-browser executor or approved pressure-test target was identified in this Kaos source audit. Any claimed chess/Playwright pilot must be examined independently before treating its logs as current UTM evidence.
- Default `scripts/mcp_server.py` remains route-only. Experimental host-native Scribe execution remains disabled and fail-closed; UTM does not invoke it.

## Gaps and staged implementation

| Phase | Candidate deliverable | Qualification boundary |
| --- | --- | --- |
| P0 | Source-based gap inventory with exact main SHA | Recheck base drift before promotion |
| P1 | Optional change-impact selector, Quick/Standard/Extended depth, explicit T0-T9 reasoning | Unknown paths conservatively require functional, integration, security and regression |
| P2 | Fixed project-native checks, bounded timeouts, machine-readable result, first failure preserved, revision verification | No arbitrary shell, no independent T9 from local commands |
| P3 | Browser evidence requirements in qualification plan | No browser PASS without reproducible real interaction artifacts |
| P4 | Runtime guardrail plus Cipher security evidence requirements | Scanner findings require triage; no external scanning without approval |
| P5 | Disabled pressure profiles with required target/ceiling/stop/recovery fields | No load/stress/spike/soak execution without separately approved target |
| P6 | Proposed metrics and controlled pilot design | Thresholds not frozen; browser pilot and independent evaluation not yet conducted |

## Execution contract

Entry point: `python scripts/utm_enhancement.py --profile Quick`

Default behavior plans only. On a clean committed candidate, optional bounded local execution is:

`python scripts/utm_enhancement.py --profile Standard --run --output <local-evidence-file>`

Only fixed project-native commands are used. Tests will not execute on a dirty tree. Child processes receive only an explicit minimal environment allowlist. Reports retain exact candidate SHA, base, file inventory, selected stages, commands, exit codes, attempts, withheld-output markers and hashes of those markers. Subprocess stdout/stderr are redirected to the OS null device before Python can capture them, including failure and timeout paths. The report stores no raw child output, because reliably redacting unknown secret formats is impossible. Provisional imported observation files are size-limited, and free-text command/runner/assertion metadata is withheld; GitHub CI selection favors the latest workflow run rather than an old rerun attempt. T0 requires a source-bound plan digest, not a clean tree alone. Reports should stay outside the repository.

T9 remains PENDING pending independent review. Missing browser, security, CI and pressure evidence remains PENDING, not NOT_APPLICABLE or PASS. Test evidence grants no protected authority.

The later opt-in `--verify-ci` path checks public GitHub Actions at exact PR head and confirms all required jobs, including native Windows/macOS/Ubuntu, governance, compatibility and runtime tests. It never treats imported PASS claims as verified or gives T9 or release clearance. The new Overseer T0-T9 guide and mirrored Codex skill materials define stage ownership, browser proof, Cipher security triage and disabled pressure tests.

## QA and residual risk

Unit tests cover risk selection, exclusions, failure and timeout classification, fake/stale receipts, clean-tree gating and non-authorization. These synthetic cases do not prove the detection of a real browser interaction defect.

The chess pilot must compare pointer, focus, accessibility and responsive behavior for the exact revision and distinguish application, harness, tooling and browser causes. Performance comparison must measure the same candidate and scope under the existing workflow and enhanced workflow.

Proposed numerical thresholds are in `machine/benchmarking/utm-enhancement-qualification-plan.v1.json`. File creation does not freeze or qualify them. The exact integrated candidate still requires independent review and cross-platform CI.

Keep this work on a review branch until authorized for integration. Do not fold it into the held v1.12.1 source release without separate release-scope reconciliation.
