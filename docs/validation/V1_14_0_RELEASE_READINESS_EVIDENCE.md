# Kontrolled Kaos v1.14.0 Release Readiness Evidence

- **Status:** SOURCE_CANDIDATE; hosted release-candidate checks pending
- **Candidate version:** 1.14.0
- **Previous published version:** v1.13.0
- **Candidate source baseline:** b9ee7b33f2cfd8425f3e23cbbbbcdc5f02229404
- **Candidate branch:** JEO/kaos-release-v1.14.0-20261221
- **Release candidate record:** docs/releases/v1.14.0-3d-asset-engineering-workflow-release-candidate.md
- **Owner authorization:** The owner requested issuance of another Kaos release on December 21, 2026. This record does not assert a merge or publication before the final checks.

## Candidate identity

The candidate contains the release metadata for the 3D Asset Engineering workflow merged in PR #1028. Its source baseline is the exact Kaos main commit b9ee7b33f2cfd8425f3e23cbbbbcdc5f02229404. The required tag and GitHub Release will be created only after the merged release commit is read back and its required checks pass.

## Scope and applicability

The workflow provides conditional stack guidance, a P0-P7 execution flow, format-aware standards, and handoff records. It does not select a project stack, create compliance obligations, add execution authority, or add a runtime dependency.

This release candidate adds no new model artifact, bundled 3D asset, third-party runtime dependency, provider, telemetry, account flow, hosted service, or data collection. It does not change the established distribution channel or prior rights and licensing decisions. No app store or mobile deployment is in scope.

The candidate updates the Antigravity version manifest because the version-surface regression test requires parity across all 13 package surfaces. That path is absent from the registered exact release-packaging inventory. AQ5, AQ7, and PRAI are therefore APPLICABLE to this candidate under the current fail-closed classifier. No release-packaging exception is claimed or added.

## Cross-repository source state

- Compliance Registry PR #47 is merged at 4e6ee87f088b5b54bea9d881fff6081415b66094. The catalog remains DRAFT and REFERENCE_ONLY; trusted Registry v0.5.0 does not contain the newly added 3D matrix.
- Supplemental UI/UX Registry PR #1 is merged at ca4ddad16d9efb2fd06e7c4b6b15c68e07e9a3df. Kaos still pins the previous draft snapshot at 870ed16f48fda416a370db24dbe059b011cf291d, with 19 references. The new source is not asserted as active in Kaos.
- These states are retained for the later integration check. The Kaos release alone does not publish either companion repository or update their pins.

## Evidence status

| Gate | Candidate evidence | Status |
|---|---|---|
| Branch and source identity | Clean release worktree aligned to origin/main at b9ee7b33f2cfd8425f3e23cbbbbcdc5f02229404 before candidate edits | Recorded |
| Package-version parity | 13 package surfaces and machine/hosts/update-contract.v1.json equal 1.14.0 | PASS: version-surface regression passed |
| Version and host-update regressions | tests/runtime/test_release_version_surfaces.py and tests/runtime/test_host_updates.py | PASS: 17 tests |
| Release-packaging assurance scope contract | Existing exact-set and fail-closed classifier tests | PASS: 29 tests; this candidate itself is APPLICABLE due to the Antigravity manifest |
| Strict deterministic governance | python scripts/governance_check.py --strict | PASS: 0 errors, 0 warnings |
| JSON and whitespace integrity | README.json parsed; git diff --check | PASS |
| Feature PR checks | PR #1028 head 844a241921de805f0dfe7f35a7b14b9aa0c3e3f8 | PASS: Governance run 50656856405, validate run 50656856567, Cross-platform run 50656856426 |
| Feature post-merge checks | Main commit b9ee7b33f2cfd8425f3e23cbbbbcdc5f02229404 | PASS: Governance run 50740998762, validate run 50740998685, Cross-platform run 50740998705 |
| Release-candidate hosted checks | Version-bumped candidate exact head | Pending |
| Privacy and data handling | No data collection, provider, telemetry, hosted-service, or account behavior is added | No new obligation identified from this scope |
| Licensing and rights | No new runtime dependency or bundled art/model is added; established project release decisions remain applicable | No new question identified from this scope |
| Companion references | Exact merged commits and current Kaos pin/trusted-release boundaries are recorded above | Verified |
| Merge and publication | Release PR, exact-head qualification, merge commit, tag target, and GitHub Release are not yet available | Pending |

No independent Steward, Governor, or Arbiter review receipt is asserted by this readiness record. Any required release-gate disposition must be supported by attributable evidence for the exact candidate. A successful validator or CI run does not itself grant approval.

## Current decision

The candidate is not yet release-qualified. Proceed to exact-candidate validation and hosted checks. Stop publication if any required check fails, if the candidate identity moves, or if a required governance disposition is missing or unresolved.
