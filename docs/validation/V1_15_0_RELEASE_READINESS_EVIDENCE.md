# Kontrolled Kaos v1.15.0 Release Readiness Evidence

- **Status:** Compliance-aligned source candidate; fresh exact-head hosted CI, fresh role audits, and final owner release decision pending
- **Candidate version:** 1.15.0
- **Baseline:** 8d6f8ad4c6ba203125335a123987c710a73a0d4b
- **Candidate branch:** JEO/kaos-release-v1.15.0-20270102
- **Candidate record:** [v1.15.0 release candidate](../releases/v1.15.0-adaptive-supplemental-reference-consumption-release-candidate.md)
- **Compliance and rights records:** [v1.15.0 privacy and data handling](../legal/V1_15_0_PLUGIN_PRIVACY_AND_DATA_HANDLING.md), [v1.15.0 plugin terms](../legal/V1_15_0_PLUGIN_TERMS.md), and [v1.15.0 rights note](../releases/v1.15.0-rights-and-compliance-note.md)
- **Owner authorization:** On January 2, 2027, the owner authorized preparation of the version update, release, and local plugin refresh. Publication still requires exact-candidate evidence, cleared governance gates, and any required exact-candidate owner release approval.

## Evidence and gates

| Gate | Evidence | Status |
|---|---|---|
| Source identity | PR #1032 merged at 8d6f8ad4c6ba203125335a123987c710a73a0d4b | Verified |
| Feature CI | Nine hosted checks passed on the feature PR candidate; merged-main governance, validation, and cross-platform checks passed | Pass; historical feature evidence |
| Package-version parity | Thirteen package surfaces and the host-update contract updated to 1.15.0 | Pass (content unchanged since 60735d6) |
| Local content validation | Full runtime suite (3,965 tests, 77 subtests) and full behavior suite passed on content commit `9220386909bd837e27cd5be8950f3f04c15c960a` | Pass on prior content commit `9220386` (no runtime code changed in later doc commits) |
| Prior-head hosted CI (`f4e4cc6` and `99ec73f`) | PR #1033 passed 9/9 hosted checks on `f4e4cc632bb6db1f531b599bf30d8d388ed3dac1` and completed 9/9 hosted checks (`SUCCESS`) on `99ec73fa7779466df37da6a3b0e4295ecdbf9fed` | Historical prior-head evidence only; superseded by compliance-doc update |
| Current-head local and hosted validation | Strict governance, stale-reference check, targeted release-version/host-update/adaptive-reference/release-evidence tests, 9/9 hosted checks, and `scripts/validate_release_evidence_review.py` | Required on the newly pushed compliance-aligned candidate head |
| Registry source identity | Current registry main resolves to dd329238cd41175e5b3452d71459aa6ee5733caa; manifest declares v0.5.0, DRAFT, and REFERENCE_ONLY | Verified |
| Registry attribution and source links | Owner attests the Registry guidance is their own paraphrased and recalibrated guidance, with source materials used for ideas and ChatGPT assistance on most entries. Missing original URLs (18 user-provided excerpt/teaser records, 2 video records, 1 ReUI Pro record) and no top-level LICENSE file are recorded as traceability metadata gaps, not copying. Governor accepted this attestation on prior head `f4e4cc6`. | Settled; carried forward without reopening |
| Privacy, data inventory, retention, and third-party disclosure | [V1_15_0_PLUGIN_PRIVACY_AND_DATA_HANDLING.md](../legal/V1_15_0_PLUGIN_PRIVACY_AND_DATA_HANDLING.md) documents `scripts/supplemental_reference.py` GitHub metadata, local cache (`~/.kaos/references/supplemental-v1.json`, 1-hour TTL refresh eligibility only), existing adaptive/UTM/registry/continuity flows, retention/deletion limits, third-party endpoints, and proportional applicability screen (GDPR/CCPA preserved as `MAY_APPLY_PENDING_OPERATOR_JURISDICTION_FACT`). | Candidate record prepared; fresh exact-head Governor review pending |
| Terms and public disclosure | [V1_15_0_PLUGIN_TERMS.md](../legal/V1_15_0_PLUGIN_TERMS.md) aligns MIT license (`LICENSE`), product name Kontrolled Kaos, host maturity boundaries, runtime-fetched unbundled Registry boundary, and GitHub Discussions public support. | Candidate record prepared; fresh exact-head Governor and owner adoption pending |
| Rights carry-forward | [v1.15.0-rights-and-compliance-note.md](../releases/v1.15.0-rights-and-compliance-note.md) confirms zero new runtime dependencies, zero new bundled media/brand assets, and unbundled Registry content since `v1.14.0`, carrying forward v1.12.0 rights records and open historical items without claiming blanket clearance. | Candidate record prepared; fresh exact-head Governor disposition pending |
| Historical prior-head role dispositions (`f4e4cc6`) | On 2027-01-03 against prior head `f4e4cc632bb6db1f531b599bf30d8d388ed3dac1`: Steward `APPROVED`; Overseer QA `PASS`; Governor `BLOCKED` (`human_review_required: true`, accepting Registry attestation while flagging v1.12.0 draft privacy/terms); Arbiter `BLOCKED`. | Historical prior-head record only; NOT current-head approval |
| Current-head role reviews (Steward, Governor, Overseer, Arbiter) | Fresh role reviews and read-only `release-evidence-review` packet bound to the current pushed candidate head | Pending exact final head |
| Tag, GitHub Release, and local plugin refresh | Not performed (blocked until all exact-head gates and required owner release decision clear) | Pending |

## Prior-head governance review record (historical: `f4e4cc632bb6db1f531b599bf30d8d388ed3dac1`)

Role reviews recorded on 2027-01-03 were bound to PR #1033 head `f4e4cc632bb6db1f531b599bf30d8d388ed3dac1` (later committed on `99ec73fa7779466df37da6a3b0e4295ecdbf9fed`) with base `8d6f8ad4c6ba203125335a123987c710a73a0d4b`. They are retained here as prior-head history and do not approve the current compliance-aligned candidate head:

- **Steward (prior head `f4e4cc6`): `APPROVED`** - Release objective, scope, requirements, acceptance criteria, and SDLC documentation sufficient.
- **Governor (prior head `f4e4cc6`): `BLOCKED`; `human_review_required: true`** - Accepted the owner's Registry attestation with no new Registry-content IP or copyright issue and requested no further owner attestation. Blocked public release because v1.12.0 privacy notice and terms remained drafts and public-release compliance clearance was incomplete.
- **Overseer (prior head `f4e4cc6`): QA `PASS`** - Stale-evidence correction confirmed and 9/9 hosted checks passed on `f4e4cc6`.
- **Arbiter (prior head `f4e4cc6`): `BLOCKED`** - Blocked merge, public release, and plugin update while the Governor compliance block remained unresolved.

These are historical Kaos role-review outputs, not GitHub PR approvals, and do not authorize merge, publication, tag, or local plugin update. Fresh role dispositions and exact-head hosted CI results for the compliance-aligned candidate head are recorded in PR #1033 and the exact-head release-evidence review packet without modifying the reviewed commit.

## Local validation results

- On content commit `9220386909bd837e27cd5be8950f3f04c15c960a`, `python -m pytest tests/runtime -q` passed 3,965 tests and 77 subtests in 895.01 seconds.
- At the same content commit, `python tests/behavior/run_tests.py` passed with exit code 0 and `ORCHESTRA_APPROVED_BASE_SHA=8d6f8ad4c6ba203125335a123987c710a73a0d4b`. Its optional guardrails mode reported `SKIPPED: Guardrails disabled`; the dedicated Dagger guardrail test and guardrail regression checks passed.
- No runtime code or test behavior has changed since `9220386909bd837e27cd5be8950f3f04c15c960a`; commits after `9220386` are documentation-only.
- Current compliance-aligned candidate validation (`git diff --check`, `python scripts/governance_check.py --strict`, `python scripts/check_stale_references.py`, targeted runtime and adaptive-reference tests, 9/9 exact-head hosted checks, and `scripts/validate_release_evidence_review.py`) runs against the pushed candidate head.

## Candidate and release boundaries

The v1.14.1 source version was not published. This candidate advances to v1.15.0 for the new adaptive reference capability and includes the existing v1.14.1 routing and continuity work. Existing distribution and host maturity boundaries remain unchanged.

The dynamic resolver consumes the Registry's guidance snapshot without bundling those records in the Kaos package. The settled Registry authorship attestation and traceability metadata gaps remain preserved as documented above without reopening authorship inquiries.

A successful validator or CI run is evidence only. It does not authorize merge or publication.
