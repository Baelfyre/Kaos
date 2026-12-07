from __future__ import annotations

import hashlib
import json
from pathlib import Path
import subprocess

import jsonschema
import pytest

from scripts import uix9_static_evidence_v2 as evidence

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = ROOT / evidence.SCHEMA


def _manifest(path: str, content: bytes) -> dict:
    canonical = content.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    sha = hashlib.sha256(canonical).hexdigest()
    material = {"path": path, "role": "TEST_GUIDANCE", "revision_identity": "candidate-fixture-v1", "sha256": sha}
    return {
        "canonical_sha": evidence.FROZEN_SOURCE_SHA,
        "materials": [{**material, "canonical_blob_digest": sha}],
        "guidance_digest": evidence._records_digest([material]),
    }


def test_frozen_v1_uses_immutable_manifest_and_material_objects() -> None:
    context = evidence.guidance_context(ROOT, evidence.FROZEN_HISTORICAL_V1)
    assert context["guidance_digest"] == evidence.FROZEN_GUIDANCE_DIGEST
    assert context["manifest_snapshot_sha"] == evidence.FROZEN_MANIFEST_SHA
    assert evidence.frozen_source_digest(ROOT, "evaluator") == "d585010eb83ec23b1df2c3512868e9ff5285e7dced1393dcafb0233b835f7ae1"
    assert evidence.frozen_source_digest(ROOT, "validator") == "285494688ef105c813ef5f449f1e13b75529c8cddbf8a42ea76d283a9d5eecf3"


def test_candidate_guidance_has_distinct_v2_identity() -> None:
    frozen = evidence.guidance_context(ROOT, evidence.FROZEN_HISTORICAL_V1)
    snapshot = evidence.guidance_context(ROOT, evidence.HISTORICAL_SNAPSHOT_V1_12_3)
    candidate = evidence.guidance_context(ROOT, evidence.CANDIDATE_STATIC_V2)
    assert snapshot["guidance_digest"] == evidence.HISTORICAL_SNAPSHOT_GUIDANCE_DIGEST
    assert snapshot["manifest_snapshot_sha"] == evidence.HISTORICAL_SNAPSHOT_SHA
    assert snapshot["historical_approval_inherited"] is False
    assert candidate["guidance_digest"] == "bd3177dca9989e8830f34a56b6b0818d398175375af521a8a503c867747585e1"
    assert candidate["manifest_path"] == evidence.LIVE_MANIFEST
    assert candidate["guidance_digest"] != frozen["guidance_digest"]
    assert candidate["guidance_digest"] != snapshot["guidance_digest"]
    assert candidate["context"] == evidence.CANDIDATE_STATIC_V2


def test_historical_snapshot_tampering_and_missing_history_fail_closed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    repo = _clone_clean_repo(tmp_path / "hist-repo")
    # 1. Tampered historical v1 manifest fails closed
    v1_path = repo / evidence.HISTORICAL_MANIFEST
    v1_path.write_text(v1_path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(evidence.EvidenceError, match="historical V1 manifest modified"):
        evidence.guidance_context(repo, evidence.HISTORICAL_SNAPSHOT_V1_12_3)
    subprocess.run(["git", "checkout", "--", evidence.HISTORICAL_MANIFEST], cwd=repo, check=True)

    # 2. Tampered historical material blob fails closed
    real_blob = evidence._blob
    def tampered_blob(root: Path, revision: str, relative: str) -> bytes:
        if revision == evidence.HISTORICAL_SNAPSHOT_SHA and relative == "skills/arbiter/SKILL.md":
            return b"tampered historical arbiter\n"
        return real_blob(root, revision, relative)

    monkeypatch.setattr(evidence, "_blob", tampered_blob)
    with pytest.raises(evidence.EvidenceError, match="historical snapshot material digest mismatch"):
        evidence.guidance_context(repo, evidence.HISTORICAL_SNAPSHOT_V1_12_3)

    # 3. Tampered historical aggregate digest fails closed
    real_git_json = evidence._git_json
    def tampered_aggregate(root: Path, revision: str, relative: str) -> tuple[dict, bytes]:
        val, raw = real_git_json(root, revision, relative)
        if revision == evidence.HISTORICAL_SNAPSHOT_SHA and relative == evidence.HISTORICAL_MANIFEST:
            mutated = dict(val)
            mutated["guidance_digest"] = "0" * 64
            return mutated, raw
        return val, raw

    monkeypatch.setattr(evidence, "_blob", real_blob)
    monkeypatch.setattr(evidence, "_git_json", tampered_aggregate)
    with pytest.raises(evidence.EvidenceError, match="historical snapshot manifest identity changed"):
        evidence.guidance_context(repo, evidence.HISTORICAL_SNAPSHOT_V1_12_3)
    monkeypatch.undo()

    # 4. Missing pinned snapshot history fails closed
    def missing_history(_root: Path, *args: str) -> bytes:
        raise evidence.EvidenceError("missing object")

    monkeypatch.setattr(evidence, "_git", missing_history)
    evidence._blob.cache_clear()
    with pytest.raises(evidence.EvidenceError, match="missing object"):
        evidence.guidance_context(repo, evidence.HISTORICAL_SNAPSHOT_V1_12_3)
    evidence._blob.cache_clear()


def test_candidate_manifest_rejects_duplicates_aggregate_drift_and_inherited_approval(tmp_path: Path) -> None:
    material = tmp_path / "material.md"
    material.write_bytes(b"approved guidance\n")
    manifest = _manifest("material.md", material.read_bytes())

    # Duplicate material path
    dup = dict(manifest)
    dup["materials"] = [manifest["materials"][0], manifest["materials"][0]]
    (tmp_path / "dup.json").write_text(json.dumps(dup), encoding="utf-8")
    with pytest.raises(evidence.EvidenceError, match="duplicate candidate material"):
        evidence._candidate_context(tmp_path, "dup.json")

    # Changed aggregate digest
    bad_agg = dict(manifest)
    bad_agg["guidance_digest"] = "0" * 64
    (tmp_path / "bad_agg.json").write_text(json.dumps(bad_agg), encoding="utf-8")
    with pytest.raises(evidence.EvidenceError, match="candidate guidance manifest digest mismatch"):
        evidence._candidate_context(tmp_path, "bad_agg.json")

    # Inherited historical approval rejected
    inherited = dict(manifest)
    inherited["historical_approval_inherited"] = True
    (tmp_path / "inherited.json").write_text(json.dumps(inherited), encoding="utf-8")
    with pytest.raises(evidence.EvidenceError, match="must not inherit historical approval"):
        evidence._candidate_context(tmp_path, "inherited.json")


def _recompute_v2_digest(manifest: dict) -> str:
    return evidence._records_digest([
        {
            "path": item["path"],
            "sha256": item["canonical_blob_digest"],
            "role": item["role"],
            "revision_identity": item["revision_identity"],
        }
        for item in manifest["materials"]
    ])


def test_live_v2_semantic_contract_rejects_tampering_and_forged_deltas(candidate_repo: Path) -> None:
    base_v2 = json.loads((ROOT / evidence.LIVE_MANIFEST).read_text(encoding="utf-8"))

    # 1. Missing required field (including missing historical_approval_inherited)
    missing_inherited = json.loads(json.dumps(base_v2))
    del missing_inherited["historical_approval_inherited"]
    with pytest.raises(evidence.EvidenceError, match="live V2 manifest schema failure"):
        evidence.validate_live_v2_manifest_semantics(ROOT, missing_inherited)

    # 2. historical_approval_inherited: true
    inherited_true = json.loads(json.dumps(base_v2))
    inherited_true["historical_approval_inherited"] = True
    with pytest.raises(evidence.EvidenceError, match="live V2 manifest schema failure"):
        evidence.validate_live_v2_manifest_semantics(ROOT, inherited_true)

    # 3. Schema/version mismatch
    bad_ver = json.loads(json.dumps(base_v2))
    bad_ver["schema_version"] = "orchestra.uix9b-live-guidance-manifest.v1"
    with pytest.raises(evidence.EvidenceError, match="live V2 manifest schema failure"):
        evidence.validate_live_v2_manifest_semantics(ROOT, bad_ver)

    # 4. Tampered predecessor snapshot/digest
    bad_pred = json.loads(json.dumps(base_v2))
    bad_pred["predecessor_guidance_digest"] = "0" * 64
    with pytest.raises(evidence.EvidenceError, match="live V2 manifest schema failure"):
        evidence.validate_live_v2_manifest_semantics(ROOT, bad_pred)

    # 5. Incorrect previous_digest / current_digest in delta
    bad_prev = json.loads(json.dumps(base_v2))
    bad_prev["authorized_revision_delta"][0]["previous_digest"] = "f" * 64
    with pytest.raises(evidence.EvidenceError, match="delta previous_digest mismatch"):
        evidence.validate_live_v2_manifest_semantics(ROOT, bad_prev)

    bad_curr = json.loads(json.dumps(base_v2))
    bad_curr["authorized_revision_delta"][0]["current_digest"] = "f" * 64
    with pytest.raises(evidence.EvidenceError, match="delta current_digest mismatch"):
        evidence.validate_live_v2_manifest_semantics(ROOT, bad_curr)

    # 6. Duplicate delta path (different authorization_note so schema uniqueItems passes)
    dup_delta = json.loads(json.dumps(base_v2))
    second_delta = dict(dup_delta["authorized_revision_delta"][0])
    second_delta["authorization_note"] = "duplicate path entry"
    dup_delta["authorized_revision_delta"].append(second_delta)
    with pytest.raises(evidence.EvidenceError, match="duplicate authorized revision delta"):
        evidence.validate_live_v2_manifest_semantics(ROOT, dup_delta)

    # 7. Missing delta (undeclared material change)
    undeclared = json.loads(json.dumps(base_v2))
    for item in undeclared["materials"]:
        if item["path"] == "skills/cloak/SKILL.md":
            item["canonical_blob_digest"] = "e" * 64
    undeclared["guidance_digest"] = _recompute_v2_digest(undeclared)
    with pytest.raises(evidence.EvidenceError, match="undeclared material digest change: skills/cloak/SKILL.md"):
        evidence.validate_live_v2_manifest_semantics(ROOT, undeclared)

    # 8. Extra / no-op delta (unchanged digest)
    noop = json.loads(json.dumps(base_v2))
    cloak_item = next(item for item in noop["materials"] if item["path"] == "skills/cloak/SKILL.md")
    noop["authorized_revision_delta"].append({
        "path": "skills/cloak/SKILL.md",
        "previous_digest": cloak_item["canonical_blob_digest"],
        "current_digest": cloak_item["canonical_blob_digest"],
        "revision_identity": cloak_item["revision_identity"],
        "authorization_note": "no-op",
    })
    with pytest.raises(evidence.EvidenceError, match="no-op authorized revision delta: skills/cloak/SKILL.md"):
        evidence.validate_live_v2_manifest_semantics(ROOT, noop)

    # 9. Role drift and exclusion drift
    role_drift = json.loads(json.dumps(base_v2))
    role_drift["materials"][0]["role"] = "CHANGED_ROLE"
    with pytest.raises(evidence.EvidenceError, match="live V2 manifest role drift"):
        evidence.validate_live_v2_manifest_semantics(ROOT, role_drift)

    excl_drift = json.loads(json.dumps(base_v2))
    excl_drift["excluded_from_treatment"].append("extra/excluded.md")
    with pytest.raises(evidence.EvidenceError, match="excluded_from_treatment drift"):
        evidence.validate_live_v2_manifest_semantics(ROOT, excl_drift)

    # 10. Same-digest revised identity mismatch on unchanged material
    same_digest_rev = json.loads(json.dumps(base_v2))
    for item in same_digest_rev["materials"]:
        if item["path"] == "skills/cloak/SKILL.md":
            item["revision_identity"] = "FORGED_REVISION_IDENTITY"
    with pytest.raises(evidence.EvidenceError, match="undeclared revision_identity change: skills/cloak/SKILL.md"):
        evidence.validate_live_v2_manifest_semantics(ROOT, same_digest_rev)

    # 11. Coordinated material + manifest + aggregate rewrite with forged delta
    forged_digest = "a" * 64
    cloak_file = candidate_repo / "skills" / "cloak" / "SKILL.md"
    orig_cloak = cloak_file.read_bytes()
    v2_file = candidate_repo / evidence.LIVE_MANIFEST
    orig_v2 = v2_file.read_bytes()
    try:
        cloak_file.write_bytes(orig_cloak + b"\n<!-- unauthorized rewrite -->\n")
        import hashlib
        new_cloak_sha = hashlib.sha256(cloak_file.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        forged = json.loads(json.dumps(base_v2))
        for item in forged["materials"]:
            if item["path"] == "skills/cloak/SKILL.md":
                old_cloak_sha = item["canonical_blob_digest"]
                item["canonical_blob_digest"] = new_cloak_sha
                item["revision_identity"] = "FORGED_CLOAK_2026-12-08"
        forged["authorized_revision_delta"].append({
            "path": "skills/cloak/SKILL.md",
            "previous_digest": old_cloak_sha,
            "current_digest": new_cloak_sha,
            "revision_identity": "FORGED_CLOAK_2026-12-08",
            "authorization_note": "forged self-consistent authorization note",
        })
        forged["guidance_digest"] = _recompute_v2_digest(forged)
        v2_file.write_text(json.dumps(forged, indent=2) + "\n", encoding="utf-8")
        with pytest.raises(evidence.EvidenceError, match="unauthorized live V2 delta path set"):
            evidence.guidance_context(candidate_repo, evidence.CANDIDATE_STATIC_V2)

        # 12. Missing LIVE_MANIFEST fails closed (no fallback to v1.json)
        v2_file.unlink()
        with pytest.raises(evidence.EvidenceError, match="missing evidence file: machine/ui/uix9-live-guidance-manifest.v2.json"):
            evidence.guidance_context(candidate_repo, evidence.CANDIDATE_STATIC_V2)
    finally:
        cloak_file.write_bytes(orig_cloak)
        v2_file.write_bytes(orig_v2)


def test_working_file_change_after_validation_invalidates_candidate_evidence(candidate_repo: Path) -> None:
    record = evidence.build_candidate_evidence(candidate_repo)
    evidence.validate_candidate_evidence(candidate_repo, record, SCHEMA)
    arbiter_file = candidate_repo / "skills" / "arbiter" / "SKILL.md"
    original = arbiter_file.read_bytes()
    try:
        arbiter_file.write_bytes(original + b"\n<!-- unauthorized post-validation edit -->\n")
        with pytest.raises(evidence.EvidenceError, match="candidate"):
            evidence.validate_candidate_evidence(candidate_repo, record, SCHEMA)
    finally:
        arbiter_file.write_bytes(original)


def test_unknown_context_fails_closed() -> None:
    with pytest.raises(evidence.EvidenceError, match="unsupported guidance context"):
        evidence.guidance_context(ROOT, "CANDIDATE_V1_APPROVED")


def test_candidate_guidance_material_tampering_fails_closed(tmp_path: Path) -> None:
    material = tmp_path / "material.md"
    material.write_bytes(b"approved guidance\n")
    manifest = _manifest("material.md", material.read_bytes())
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert evidence._candidate_context(tmp_path, "manifest.json")["guidance_digest"] == manifest["guidance_digest"]
    material.write_bytes(b"tampered guidance\n")
    with pytest.raises(evidence.EvidenceError, match="material digest mismatch"):
        evidence._candidate_context(tmp_path, "manifest.json")


def test_candidate_manifest_path_traversal_is_rejected(tmp_path: Path) -> None:
    manifest = _manifest("../outside.md", b"outside\n")
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(evidence.EvidenceError, match="path traversal"):
        evidence._candidate_context(tmp_path, "manifest.json")


def test_symlink_material_is_rejected(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    material = tmp_path / "linked.md"
    material.write_bytes(b"linked content\n")
    manifest = _manifest("linked.md", material.read_bytes())
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    original = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda path: path.name == "linked.md" or original(path))
    with pytest.raises(evidence.EvidenceError, match="symlink input rejected"):
        evidence._candidate_context(tmp_path, "manifest.json")


def _clone_clean_repo(dest: Path) -> Path:
    subprocess.run(
        ["git", "clone", "--shared", "--quiet", str(ROOT), str(dest)],
        check=True,
        capture_output=True,
        text=True,
    )
    return dest


@pytest.fixture(scope="module")
def candidate_repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    repo = _clone_clean_repo(tmp_path_factory.mktemp("uix9-candidate") / "repo")
    for rel in (evidence.LIVE_MANIFEST, evidence.SCHEMA, evidence.EVALUATOR, evidence.MODULE):
        src = ROOT / rel
        dst = repo / rel
        if not dst.exists() or dst.read_bytes() != src.read_bytes():
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src.read_bytes())
    changelog = repo / "CHANGELOG.md"
    changelog.write_text(
        changelog.read_text(encoding="utf-8") + "\n<!-- deterministic candidate fixture change -->\n",
        encoding="utf-8",
    )
    return repo


def test_clean_checkout_is_rejected_as_candidate_evidence(tmp_path: Path) -> None:
    clean_repo = _clone_clean_repo(tmp_path / "clean-repo")
    with pytest.raises(evidence.EvidenceError, match="candidate has no changed files"):
        evidence.build_candidate_evidence(clean_repo)


def test_candidate_evidence_binds_worktree_and_preserves_human_hold(candidate_repo: Path) -> None:
    record = evidence.build_candidate_evidence(candidate_repo)
    evidence.validate_candidate_evidence(candidate_repo, record, SCHEMA)
    assert record["status"] == "DRAFT_DIAGNOSTIC"
    assert record["authority"]["human_review"] == "PENDING"
    assert record["frozen_predecessor"]["historical_approval_inherited"] is False
    assert record["authority"]["live_uix9b_authorized"] is False


def test_candidate_evidence_rejects_changed_fingerprint(candidate_repo: Path) -> None:
    record = evidence.build_candidate_evidence(candidate_repo)
    record["candidate"]["content_fingerprint"] = "0" * 64
    with pytest.raises(evidence.EvidenceError, match="candidate binding changed"):
        evidence.validate_candidate_evidence(candidate_repo, record, SCHEMA)


def test_candidate_evidence_rejects_changed_frozen_manifest_hash(candidate_repo: Path) -> None:
    record = evidence.build_candidate_evidence(candidate_repo)
    record["frozen_predecessor"]["manifest_sha256"] = "0" * 64
    with pytest.raises(evidence.EvidenceError, match="predecessor binding"):
        evidence.validate_candidate_evidence(candidate_repo, record, SCHEMA)


def test_candidate_evidence_rejects_validator_version_substitution(candidate_repo: Path) -> None:
    record = evidence.build_candidate_evidence(candidate_repo)
    record["implementation"]["validator"]["version"] = "unverified"
    with pytest.raises(evidence.EvidenceError, match="implementation identity"):
        evidence.validate_candidate_evidence(candidate_repo, record, SCHEMA)


def test_candidate_evidence_rejects_forged_merge_approval(candidate_repo: Path) -> None:
    record = evidence.build_candidate_evidence(candidate_repo)
    record["authority"]["merge_authorized"] = True
    with pytest.raises(evidence.EvidenceError, match="schema failure"):
        evidence.validate_candidate_evidence(candidate_repo, record, SCHEMA)


def test_candidate_evidence_rejects_approved_status(candidate_repo: Path) -> None:
    record = evidence.build_candidate_evidence(candidate_repo)
    record["status"] = "G8_APPROVED"
    with pytest.raises(evidence.EvidenceError, match="schema failure"):
        evidence.validate_candidate_evidence(candidate_repo, record, SCHEMA)


def test_external_test_log_tampering_is_detected(tmp_path: Path) -> None:
    log = tmp_path / "pytest.log"
    log.write_bytes(b"observed output\n")
    digest = hashlib.sha256(log.read_bytes()).hexdigest()
    evidence._external_file(ROOT, str(log), digest)
    log.write_bytes(b"changed output\n")
    with pytest.raises(evidence.EvidenceError, match="external test evidence mismatch"):
        evidence._external_file(ROOT, str(log), digest)


def test_external_test_artifact_with_symlinked_parent_is_rejected(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    parent = tmp_path / "linked-parent"
    parent.mkdir()
    artifact = parent / "pytest.log"
    artifact.write_bytes(b"evidence\n")
    digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
    original = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda path: path.name == "linked-parent" or original(path))
    with pytest.raises(evidence.EvidenceError, match="not symlinked"):
        evidence._external_file(ROOT, str(artifact), digest)


def test_schema_rejects_unknown_properties_and_versions(candidate_repo: Path) -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    validator = jsonschema.Draft202012Validator(schema)
    record = evidence.build_candidate_evidence(candidate_repo)
    record["unexpected"] = True
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(record)
    record.pop("unexpected")
    record["schema_version"] = "uix9.candidate-static-evidence.v1"
    with pytest.raises(jsonschema.ValidationError):
        validator.validate(record)