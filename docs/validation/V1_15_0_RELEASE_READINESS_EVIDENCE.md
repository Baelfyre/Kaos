# Kontrolled Kaos v1.15.0 Release Readiness Evidence

- **Status:** Source candidate; exact-head qualification and registry provenance review pending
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
| Local release validation | Full runtime and behavior suites plus targeted version/reference checks passed in the candidate worktree. Final exact-head check remains pending. | Pass, exact-head rerun pending |
| Exact-candidate hosted CI | Required governance, validation, security, and platform checks on the release candidate | Pending |
| Registry source identity | Current registry main resolves to dd329238cd41175e5b3452d71459aa6ee5733caa; manifest declares v0.5.0, DRAFT, and REFERENCE_ONLY | Verified |
| Registry provenance | 18 user-provided excerpt or teaser records have no original URL, two video records have no original post URL, and one ReUI Pro record has no source URL. Registry README says some records came from user-provided excerpts. No top-level LICENSE exists at current commit. | Review pending |
| Privacy and data handling | Resolver requests the fixed public registry, matches task text locally, and caches the validated snapshot under the user home directory. No user task text is transmitted by the resolver. | Source facts recorded; governance disposition pending |
| Steward, Governor, and Arbiter decisions | No exact-candidate release decisions have been recorded | Pending |
| Tag, GitHub Release, and local plugin refresh | Not performed | Pending |

## Local validation results

- `python -m pytest tests/runtime -q` passed 3,965 tests and 77 subtests.
- `python tests/behavior/run_tests.py` passed with `ORCHESTRA_APPROVED_BASE_SHA=8d6f8ad4c6ba203125335a123987c710a73a0d4b`.
- Targeted release-version and host-update tests passed 17 tests. Adaptive reference integration passed 9 tests and 5 subtests.
- `python scripts/governance_check.py --strict` passed with 0 errors and 0 warnings after the final state-file cleanup.
- JSON parsing and `git diff --check` passed.
- The full runtime and behavior suites ran before a documentation-only duplicate-heading cleanup. Targeted checks and strict governance were rerun afterward. Rerun the full suites and hosted checks against the committed candidate SHA before qualification.

## Candidate and release boundaries

The v1.14.1 source version was not published. This candidate advances to v1.15.0 for the new adaptive reference capability and includes the existing v1.14.1 routing and continuity work. Existing distribution and host maturity boundaries remain unchanged.

The registry provenance review concerns the source records consumed dynamically by the new feature. The Kaos root MIT license does not establish rights to material in a separate repository. DRAFT and REFERENCE_ONLY describe authority and completeness, not copyright or redistribution permission. The owner's statement that Kaos builds its own recommendations from references is recorded, but it does not identify the rights or source history for every registry excerpt.

A successful validator or CI run is evidence only. It does not authorize publication.
