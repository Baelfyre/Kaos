# Kontrolled Kaos v1.15.0 Release Readiness Evidence

- **Status:** Source candidate; exact-candidate qualification and required release governance pending; owner attribution recorded
- **Candidate version:** 1.15.0
- **Baseline:** 8d6f8ad4c6ba203125335a123987c710a73a0d4b
- **Candidate branch:** JEO/kaos-release-v1.15.0-20270102
- **Candidate record:** [v1.15.0 release candidate](../releases/v1.15.0-adaptive-supplemental-reference-consumption-release-candidate.md)
- **Owner authorization:** On January 2, 2027, the owner authorized preparation of the version update, release, and local plugin refresh. Publication still requires exact-candidate evidence and required governance clearance.

## Evidence and gates

| Gate | Evidence | Status |
|---|---|---|
| Source identity | PR #1032 merged at 8d6f8ad4c6ba203125335a123987c710a73a0d4b | Verified |
| Feature CI | Nine hosted checks passed on the feature PR candidate; merged-main governance, validation, and cross-platform checks passed | Pass; historical feature evidence |
| Package-version parity | Thirteen package surfaces and the host-update contract updated to 1.15.0 | Pass |
| Local release validation | Full runtime and behavior suites passed on content commit `9220386909bd837e27cd5be8950f3f04c15c960a`; targeted release-version and host-update tests passed 17 tests; adaptive reference integration passed 9 tests and 5 subtests. Strict governance passed with 0 errors and 0 warnings, and `git diff --check` passed during the final evidence update. | Pass; see commit-bound local results below |
| Exact-candidate hosted CI | PR #1033 at head `14d5b1429e0bf8bf7b49e993ed752ba7b8eca9c2` passed all nine reported hosted checks: `governance-check`, `validate`, `runtime-tests`, `native-ubuntu-latest`, `native-windows-latest`, `native-macos-latest`, `Analyze (python)`, `Analyze (actions)`, and `CodeQL`. | Pass on `14d5b14` |
| Registry source identity | Current registry main resolves to dd329238cd41175e5b3452d71459aa6ee5733caa; manifest declares v0.5.0, DRAFT, and REFERENCE_ONLY | Verified |
| Registry attribution and source links | Owner attests the Registry guidance is their own paraphrased guidance, with source materials used for ideas, and that most entries were rephrased/recalibrated with ChatGPT. No exact per-record count was supplied. Some original source URLs are missing for 18 user-provided excerpt/teaser records, two video records, and one ReUI Pro record. The Registry has no top-level LICENSE file. | Owner attribution recorded; source-link gaps documented |
| Privacy and data handling | Resolver requests the fixed public registry, matches task text locally, and caches the validated snapshot under the user home directory. No user task text is transmitted by the resolver. | Source facts recorded; governance disposition pending |
| Required release governance decisions | No exact-candidate Steward/Governor/Arbiter decisions or Overseer QA disposition have been recorded | Pending |
| Tag, GitHub Release, and local plugin refresh | Not performed | Pending |

## Local validation results

- On content commit `9220386909bd837e27cd5be8950f3f04c15c960a`, `python -m pytest tests/runtime -q` passed 3,965 tests and 77 subtests in 895.01 seconds.
- At the same commit, `python tests/behavior/run_tests.py` passed with exit code 0 and `ORCHESTRA_APPROVED_BASE_SHA=8d6f8ad4c6ba203125335a123987c710a73a0d4b`. Its optional guardrails mode reported `SKIPPED: Guardrails disabled`; the dedicated Dagger guardrail test and guardrail regression checks passed.
- Targeted release-version and host-update tests passed 17 tests. Adaptive reference integration passed 9 tests and 5 subtests.
- `python scripts/governance_check.py --strict` passed with 0 errors and 0 warnings after the attribution update.
- JSON parsing and `git diff --check` passed after the attribution update.
- The release-evidence correction is documentation-only. Hosted check results above are bound to the stated PR head. A later PR head must be qualified from its own GitHub check results.

## Candidate and release boundaries

The v1.14.1 source version was not published. This candidate advances to v1.15.0 for the new adaptive reference capability and includes the existing v1.14.1 routing and continuity work. Existing distribution and host maturity boundaries remain unchanged.

The dynamic resolver consumes the Registry's guidance snapshot without bundling those records in the Kaos package. The owner attests that the guidance entries are their own paraphrases and synthesis, with sources used for ideas, and that most were rephrased and recalibrated by ChatGPT. Missing original URLs are retained as traceability metadata gaps. No exact record-level count of ChatGPT-rephrased entries is available.

A successful validator or CI run is evidence only. It does not authorize publication.
