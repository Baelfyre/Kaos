"""Opt-in native Codex agent package exporter. No plugin invocation or installation."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile
import tomllib

EXCLUDED = {"dagger": "Requires separate explicit authorization; not registered by default."}
PREFIX = PurePosixPath("adapters/codex/skills")
MACHINE = PurePosixPath("adapters/codex/machine")
SOURCE_DIR = "role-sources/skills"
AGENT_DIR = ".codex/agents"


def git(root: Path, *args: str) -> bytes:
    return subprocess.run(
        ["git", "-C", str(root), *args], check=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    ).stdout


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def role_name(slug: str) -> str:
    if not re.fullmatch(r"[a-z][a-z0-9-]*", slug) or slug.endswith("-"):
        raise ValueError("Invalid specialist slug")
    return "kaos_" + slug.removeprefix("the-").replace("-", "_")


def render(slug: str, description: str) -> bytes:
    name = role_name(slug)
    scope = (
        "You are the registered Kaos role " + slug + ". "
        "Load and follow " + SOURCE_DIR + "/" + slug + "/SKILL.md "
        "and only the linked guidance required for the assigned task. "
        "If source instructions or required contracts are missing, stop and report the blocker. "
        "Preserve the assigned scope, decision ownership, and existing governance boundaries. "
        "Registration does not grant permissions, implementation authority, or governance clearance. "
        "Do not invent evidence, approvals, agent identity, or model routing. "
        "Return substantive output, source references, limitations, and actual validation evidence. "
        + ("Route specialists only within the granted task and established progression rules. "
           "In opt-in native workspaces, consult the deterministic route plan (`adapters/codex/route_plan.py`) "
           "and dispatch eligible native `kaos_*` roles in sequence only after independently verifying host permissions, approvals, and governance gates."
           if slug == "conductor" else
           "Do not dispatch other specialists; report required re-entry to Conductor.")
    )
    out = (
        "name = " + json.dumps(name, ensure_ascii=False) + "\n"
        "description = " + json.dumps(description, ensure_ascii=False) + "\n"
        "developer_instructions = " + json.dumps(scope, ensure_ascii=False) + "\n"
    ).encode("utf-8")
    assert tomllib.loads(out.decode("utf-8"))["name"] == name
    return out


def plan(source: Path, expected_head: str) -> tuple[dict[str, bytes], dict]:
    head = git(source, "rev-parse", "HEAD").decode().strip()
    if head != expected_head:
        raise ValueError("Source HEAD changed")
    if git(source, "status", "--porcelain=v1"):
        raise ValueError("Source worktree is not clean")
    tree = git(source, "rev-parse", "HEAD^{tree}").decode().strip()
    manifest = json.loads(git(source, "show", head + ":plugin.json"))
    roles = {}
    names = set()
    seen = set()
    for role in manifest["skills"]:
        slug = role["slug"]
        name = role_name(slug)
        if slug in seen or name in names:
            raise ValueError("Duplicate specialist slug or native name")
        seen.add(slug)
        names.add(name)
        if slug not in EXCLUDED:
            roles[slug] = role["description"]
    files = {}
    archive = git(source, "archive", "--format=tar", head, str(PREFIX), str(MACHINE))
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as tar:
        for member in tar:
            path = PurePosixPath(member.name)
            if (path.is_absolute() or ".." in path.parts
                    or "\\" in member.name or ":" in member.name):
                raise ValueError("Unsafe source path")
            if not member.isfile():
                if not member.isdir():
                    raise ValueError("Nonregular source archive entry")
                continue
            if path.is_relative_to(PREFIX):
                rel = path.relative_to(PREFIX)
                if not rel.parts or rel.parts[0] not in roles:
                    continue
                name = str(PurePosixPath(SOURCE_DIR) / rel)
            elif path.is_relative_to(MACHINE):
                name = str(PurePosixPath("role-sources/machine") / path.relative_to(MACHINE))
            else:
                raise ValueError("Unexpected source archive entry")
            if name in files:
                raise ValueError("Duplicate exported source path")
            stream = tar.extractfile(member)
            if stream is None:
                raise ValueError("Missing source archive entry")
            files[name] = stream.read()
    entries = []
    for slug, description in sorted(roles.items()):
        skill = f"{SOURCE_DIR}/{slug}/SKILL.md"
        if skill not in files:
            raise ValueError("Missing exported role source: " + slug)
        name = role_name(slug)
        agent = f"{AGENT_DIR}/{name}.toml"
        files[agent] = render(slug, description)
        entries.append({"slug": slug, "name": name, "agent": agent,
                        "skill": skill, "agent_sha256": digest(files[agent]),
                        "skill_sha256": digest(files[skill])})
    result = {
        "schema_version": "kaos.native-codex-agent-package.v1",
        "source_head": head,
        "source_tree": tree,
        "model_and_effort": "inherit parent/default; not role-bound",
        "permissions": "inherit parent sandbox and approval settings",
        "registration_is_authority": False,
        "excluded": EXCLUDED,
        "roles": entries,
        "files": {p: digest(b) for p, b in sorted(files.items())},
    }
    return files, result


def verify(destination: Path) -> dict:
    manifest = json.loads((destination / "native-agent-manifest.json").read_text(encoding="utf-8"))
    if manifest.get("schema_version") != "kaos.native-codex-agent-package.v1":
        raise ValueError("Unsupported manifest version")
    expected = manifest["files"]
    for relative, sha in expected.items():
        path = PurePosixPath(relative)
        if (path.is_absolute() or ".." in path.parts or "\\" in relative or ":" in relative
                or not (path.is_relative_to(PurePosixPath(AGENT_DIR))
                        or path.is_relative_to(PurePosixPath("role-sources")))):
            raise ValueError("Unsafe manifest path")
        actual = destination.joinpath(*path.parts)
        if (not actual.is_file() or actual.is_symlink()
                or actual.resolve() != actual.absolute()
                or digest(actual.read_bytes()) != sha):
            raise ValueError("File verification failed: " + relative)
    managed_files = set()
    for directory in (destination / ".codex", destination / "role-sources"):
        if not directory.is_dir() or directory.resolve() != directory.absolute():
            raise ValueError("Unexpected package content: managed directory")
        for path in directory.rglob("*"):
            if path.is_symlink() or path.resolve() != path.absolute():
                raise ValueError("Unexpected package content: linked path")
            if path.is_file():
                managed_files.add(path.relative_to(destination).as_posix())
    if managed_files != set(expected):
        raise ValueError("Unexpected package content: managed file roster differs")
    entries = manifest["roles"]
    if not entries or len({e["slug"] for e in entries}) != len(entries):
        raise ValueError("Empty or duplicate role roster")
    for e in entries:
        if (e["slug"] in EXCLUDED or e["name"] != role_name(e["slug"])
                or e["agent"] != f"{AGENT_DIR}/{e['name']}.toml"
                or e["skill"] != f"{SOURCE_DIR}/{e['slug']}/SKILL.md"
                or expected.get(e["agent"]) != e["agent_sha256"]
                or expected.get(e["skill"]) != e["skill_sha256"]
                or e["agent"] not in expected or e["skill"] not in expected):
            raise ValueError("Role manifest binding mismatch")
    agents = sorted(p.name for p in (destination / AGENT_DIR).glob("*.toml"))
    intended = sorted(Path(e["agent"]).name for e in manifest["roles"])
    if agents != intended or any("dagger" in name for name in agents):
        raise ValueError("Unexpected native registration")
    for e in entries:
        cfg = tomllib.loads((destination / e["agent"]).read_text(encoding="utf-8"))
        if set(cfg) != {"name", "description", "developer_instructions"}:
            raise ValueError("Unexpected authority or model override")
        if cfg["name"] != e["name"] or e["skill"] not in cfg["developer_instructions"]:
            raise ValueError("Role binding mismatch")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path)
    parser.add_argument("--expected-head")
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    if not args.verify_only:
        if args.source is None or args.expected_head is None:
            parser.error("--source and --expected-head are required")
        source = args.source.resolve()
        dest = args.destination.resolve()
        if dest == source or source in dest.parents or dest in source.parents:
            raise ValueError("Destination must be separate from repository")
        files, manifest = plan(source, args.expected_head)
        # Fail if already present; no overwrite or deletion.
        dest.mkdir(parents=False, exist_ok=False)
        for relative, content in sorted(files.items()):
            target = dest.joinpath(*PurePosixPath(relative).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(content)
        with (dest / "native-agent-manifest.json").open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(manifest, stream, indent=2, ensure_ascii=False, sort_keys=True)
            stream.write("\n")
    checked = verify(args.destination.resolve())
    if args.verify_only and (args.source is not None or args.expected_head is not None):
        if args.source is None or args.expected_head is None:
            parser.error("--source and --expected-head must be supplied together")
        _, authoritative = plan(args.source.resolve(), args.expected_head)
        if checked != authoritative:
            raise ValueError("Package does not match committed source")
    print(json.dumps({"verified_roles": len(checked["roles"]),
                      "verified_files": len(checked["files"]),
                      "source_head": checked["source_head"],
                      "excluded": checked["excluded"]}, indent=2))


if __name__ == "__main__":
    main()
