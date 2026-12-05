"""Native-agent packaging tests; no model, plugin or network execution."""
import json
from pathlib import Path
import subprocess
import sys
import tomllib

import pytest

from adapters.codex import export_native_agents as exporter


def run_git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args]).decode().strip()


@pytest.fixture
def committed_source(tmp_path):
    root = tmp_path / "source"
    root.mkdir()
    run_git(root, "init", "--quiet")
    run_git(root, "config", "user.name", "Fixture")
    run_git(root, "config", "user.email", "fixture@example.invalid")
    run_git(root, "config", "commit.gpgsign", "false")
    excludes = root / ".git" / "fixture-excludes"
    excludes.write_text("", encoding="utf-8")
    run_git(root, "config", "core.excludesFile", str(excludes))
    roles = ["conductor", "clockwork", "the-tuner", "dagger"]
    (root / "plugin.json").write_text(json.dumps({"skills": [
        {"slug": slug, "description": f"Role {slug}"} for slug in roles
    ]}), encoding="utf-8")
    for slug in roles:
        path = root / "adapters/codex/skills" / slug / "SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_text(f"# {slug}\n", encoding="utf-8")
    machine = root / "adapters/codex/machine/knowledge/ref.json"
    machine.parent.mkdir(parents=True)
    machine.write_text("{}", encoding="utf-8")
    run_git(root, "add", ".")
    run_git(root, "commit", "--quiet", "-m", "fixture")
    return root, run_git(root, "rev-parse", "HEAD")


def invoke(source, head, dest, *args):
    return subprocess.run(
        [sys.executable, str(Path(exporter.__file__)), "--source", str(source),
         "--expected-head", head, "--destination", str(dest), *args],
        capture_output=True, text=True, check=False,
    )


def test_export_is_deterministic_and_excludes_dagger(committed_source, tmp_path):
    root, head = committed_source
    files, manifest = exporter.plan(root, head)
    assert exporter.plan(root, head) == (files, manifest)
    assert {e["name"] for e in manifest["roles"]} == {
        "kaos_conductor", "kaos_clockwork", "kaos_tuner"}
    assert not any("dagger" in p for p in files)
    assert files["role-sources/machine/knowledge/ref.json"] == b"{}"
    for e in manifest["roles"]:
        cfg = tomllib.loads(files[e["agent"]].decode())
        assert set(cfg) == {"name", "description", "developer_instructions"}
        assert e["skill"] in cfg["developer_instructions"]
        assert "Registration does not grant permissions" in cfg["developer_instructions"]


def test_cli_export_source_verify_and_no_overwrite(committed_source, tmp_path):
    root, head = committed_source
    dest = tmp_path / "package"
    result = invoke(root, head, dest)
    assert result.returncode == 0, result.stderr
    assert invoke(root, head, dest, "--verify-only").returncode == 0
    assert invoke(root, head, dest).returncode != 0
    assert exporter.verify(dest)["source_head"] == head
    assert not run_git(root, "status", "--porcelain=v1")


def test_reject_dirty_or_wrong_source(committed_source):
    root, head = committed_source
    with pytest.raises(ValueError, match="HEAD changed"):
        exporter.plan(root, "0" * 40)
    (root / "untracked").write_text("dirty", encoding="utf-8")
    with pytest.raises(ValueError, match="not clean"):
        exporter.plan(root, head)


def test_missing_role_source_fails(committed_source):
    root, _ = committed_source
    (root / "adapters/codex/skills/clockwork/SKILL.md").unlink()
    run_git(root, "add", "-A")
    run_git(root, "commit", "--quiet", "-m", "remove role")
    with pytest.raises(ValueError, match="Missing exported role source"):
        exporter.plan(root, run_git(root, "rev-parse", "HEAD"))


@pytest.mark.parametrize("slug", ["../dagger", "the-", "UPPER", "a/b"])
def test_invalid_or_empty_role_name(slug):
    if slug == "the-":
        # A valid slug must map to a nonempty native name.
        with pytest.raises(ValueError):
            exporter.role_name(slug)
    else:
        with pytest.raises(ValueError):
            exporter.role_name(slug)


def test_tampered_content_and_extra_agent_rejected(committed_source, tmp_path):
    root, head = committed_source
    dest = tmp_path / "package"
    assert invoke(root, head, dest).returncode == 0
    path = dest / ".codex/agents/kaos_tuner.toml"
    original = path.read_bytes()
    path.write_bytes(original + b"\n# tamper\n")
    with pytest.raises(ValueError, match="File verification"):
        exporter.verify(dest)
    path.write_bytes(original)
    (dest / ".codex/agents/kaos_dagger.toml").write_bytes(original)
    with pytest.raises(ValueError, match="Unexpected package content"):
        exporter.verify(dest)


@pytest.mark.parametrize("unsafe", ["../outside", "C:/outside", "role-sources/../outside",
                                   "role-sources\\..\\outside"])
def test_manifest_traversal_rejected(committed_source, tmp_path, unsafe):
    root, head = committed_source
    dest = tmp_path / "package"
    assert invoke(root, head, dest).returncode == 0
    path = dest / "native-agent-manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["files"][unsafe] = "0" * 64
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="Unsafe manifest path"):
        exporter.verify(dest)


def test_role_binding_and_source_authenticity(committed_source, tmp_path):
    root, head = committed_source
    dest = tmp_path / "package"
    assert invoke(root, head, dest).returncode == 0
    path = dest / "native-agent-manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["roles"][0]["skill"] = "../outside"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="Role manifest binding"):
        exporter.verify(dest)
    manifest["roles"][0]["skill"] = "role-sources/skills/clockwork/SKILL.md"
    manifest["source_head"] = "0" * 40
    path.write_text(json.dumps(manifest), encoding="utf-8")
    assert exporter.verify(dest)["source_head"] == "0" * 40
    assert invoke(root, head, dest, "--verify-only").returncode != 0


def test_source_and_destination_cannot_overlap(committed_source):
    root, head = committed_source
    assert invoke(root, head, root / "package").returncode != 0
    assert not (root / "package").exists()


def test_unlisted_managed_files_rejected(committed_source, tmp_path):
    root, head = committed_source
    dest = tmp_path / "package"
    assert invoke(root, head, dest).returncode == 0
    (dest / ".codex/config.toml").write_text("model = \"other\"", encoding="utf-8")
    with pytest.raises(ValueError, match="Unexpected package content"):
        exporter.verify(dest)
    (dest / ".codex/config.toml").unlink()
    (dest / "role-sources/skills/clockwork/extra.md").write_text("unlisted", encoding="utf-8")
    with pytest.raises(ValueError, match="Unexpected package content"):
        exporter.verify(dest)
