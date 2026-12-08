# UIX-9 candidate static evidence V2

This additive contract separates historical UIX-9 V1 verification from static evidence for a modified guidance candidate.

- `FROZEN_HISTORICAL_V1` reads the manifest and identity from manifest-snapshot commit `9f49a29827513199ae16ea29b8e75bfbb90ca38d`, then reads its guidance materials from source commit `bf6f14316fa8814eeac91440c4a7d70be0d04b9e`. The frozen digest remains `f989ac579875fbcd349f812fa6e241ba5c8505f9f940abcb5e0e30006f1606ab`.
- `HISTORICAL_SNAPSHOT_V1_12_3` verifies `machine/ui/uix9-live-guidance-manifest.v1.json` byte-for-byte (LF-normalized) and all 28 material blobs against pinned preservation snapshot commit `90345318fa93a6f2874ded1cd03ecfa9fe760bc2` (aggregate digest `2d0c03e755b830e749ed9842d84cb6263d1aa81bea38c1cec43ac7c321bd060c`).
- `CANDIDATE_STATIC_V2` reads the current live guidance manifest `machine/ui/uix9-live-guidance-manifest.v2.json` and current working-tree material bytes. Before trusting manifest fields, `validate_live_v2_manifest_semantics` validates against `machine/schemas/uix-live-guidance-manifest.v2.schema.json`, enforces `historical_approval_inherited: false`, reconciles all 28 paths/roles/exclusions against `HISTORICAL_SNAPSHOT_V1_12_3`, and verifies `authorized_revision_delta` against the independently anchored owner-authorized delta. Its guidance digest (`bd3177dca9989e8830f34a56b6b0818d398175375af521a8a503c867747585e1`), per-file hashes, base SHA/tree, and unstaged content fingerprint are independently bound.
  - Owner-authorized live delta in PR #1021: `skills/arbiter/SKILL.md` revised from `0028a89122d237e05460a2c7f0ded79144b07b0b4cd337a5a5c9268c6860c339` to `11c4e28e552ff60ff9910d790534a0192238c1b96494e9856a968003c040e80e` (`ARBITER_ROUTINE_CHANGELOG_POLICY_2026-12-08`); all other 27 materials unchanged. The V1 manifest and frozen records are unchanged.
  - CI alignment: `.github/workflows/validate.yml` (`validate` behavior job) installs `jsonschema[format]>=4.21,<5` alongside `pytest` and `pytest-cov` to match `requirements-dev.txt` and `runtime-tests`.
- Guidance text is normalized to UTF-8/LF. The digest hashes sorted `path<TAB>sha256<TAB>role<TAB>revision_identity` rows joined with LF.
- Evidence status is limited to `DRAFT_DIAGNOSTIC` or `STATIC_EVIDENCE_PENDING_REVIEW`. Pending review requires all 58 UIX9 cases to pass with zero skips. Neither status is approval, live-host authorization, merge approval, or publication approval.
- Test logs and JUnit XML are SHA-256 checked as regular non-symlink files outside the repository. Their test case names and outcomes are included in the record.
- Frozen evaluator and validator digests are recomputed from frozen Git objects. Candidate source digests are recorded separately.

After local validation, create the evidence JSON outside the repository. The `--runs` input is an external JSON array containing observed `suite_id`, exact `command`, process `exit_code`, `log_path`, and `junit_path` for each run:

```powershell
python -B scripts/uix9_static_evidence_v2.py --root . --schema machine/schemas/uix9-candidate-static-evidence.v2.schema.json --runs <external-runs.json> --output <external-evidence.json>
```

Static V2 evidence cannot authorize UIX9B/UIX9C execution and does not change the existing live gates.