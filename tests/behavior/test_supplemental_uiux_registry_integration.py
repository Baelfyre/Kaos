"""Regression coverage for adaptive reference consumption, runnable without third-party dependencies."""
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import supplemental_reference as ref

COMMIT = "1" * 40
NEXT = "2" * 40


def fixture(categories):
    records = {}
    entries = []
    routes = []
    def add(path, id_, category, kind, data):
        raw = json.dumps(data).encode()
        records[path] = raw
        entries.append({"reference_id": id_, "category_id": category, "path": path, "entry_type": kind,
                        "title": id_, "sha256": ref.digest(raw)})
    for category, terms in categories:
        name = category + ".json"
        add("references/Topics/" + name, category, category, "REFERENCE_GUIDANCE",
            {"schema_version": "1.0", "reference_id": category, "category_id": category,
             "source": {"name": "Fixture"}, "purpose": "Guidance for " + category})
        routes.append({"id": category, "folder": "Topics", "use_when": terms, "references": [name]})
    add("references/routing.json", "routing", "registry.routing", "REFERENCE_ROUTING_MAP",
        {"schema_version": "1.0", "online_source_catalog_file": "sources.json", "categories": routes})
    add("references/sources.json", "sources", "registry.sources", "ONLINE_SOURCE_CATALOG",
        {"schema_version": "1.0", "sources": []})
    records[ref.MANIFEST] = json.dumps({"schema_version": ref.SCHEMA, "registry_id": ref.REGISTRY_ID,
        "registry_version": "6.0.0", "status": "DRAFT", "authority": "REFERENCE_ONLY",
        "entry_count": len(entries), "entries": entries, "created_on": "2026-12-20", "purpose": "Fixture"}).encode()
    return records


def change(files, path, update):
    files = dict(files)
    value = json.loads(files[path])
    update(value)
    files[path] = json.dumps(value).encode()
    if path != ref.MANIFEST:
        manifest = json.loads(files[ref.MANIFEST])
        next(e for e in manifest["entries"] if e["path"] == path)["sha256"] = ref.digest(files[path])
        files[ref.MANIFEST] = json.dumps(manifest).encode()
    return files


class References(unittest.TestCase):
    def setUp(self):
        self.files = fixture([("ui.layout", ["responsive grid"]), ("audio.feedback", ["button sound"])])
        self.snap = ref.validate(COMMIT, self.files)

    def test_dynamic_discovery_and_exact_ids(self):
        self.assertEqual([x["id"] for x in ref.discover(self.snap, "responsive grid")], ["ui.layout"])
        self.assertEqual(ref.discover(self.snap, "unrelated typo"), [])
        self.assertEqual(ref.discover(self.snap, limit=1, offset=1)[0]["id"], "ui.layout")
        self.assertEqual([x["id"] for x in ref.discover(self.snap, selected=["audio.feedback"])], ["audio.feedback"])
        with self.assertRaises(ref.ReferenceError):
            ref.discover(self.snap, selected=["unknown"])
        with self.assertRaises(ref.ReferenceError):
            ref.packet(self.snap, "CACHE", ids=["routing"])

    def test_new_category_and_removal_no_consumer_edit(self):
        newer = fixture([("future.haptics", ["tactile feedback"]), ("audio.feedback", ["button sound"])])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "cache.json"
            ref.resolve(path, fetch=lambda: (self.snap, self.files))
            snapshot, state = ref.resolve(path, refresh=True, fetch=lambda: (ref.validate(NEXT, newer), newer))
            self.assertEqual(state, "REFRESHED")
            self.assertEqual(snapshot["commit"], NEXT)
            self.assertNotIn("ui.layout", snapshot["categories"])
            self.assertEqual(ref.discover(snapshot, "tactile feedback")[0]["id"], "future.haptics")

    def test_new_reference_in_existing_category_and_source_only_category(self):
        path = "references/Topics/extra.json"
        record = {"schema_version": "1.0", "category_id": "ui.layout", "reference_id": "ui.layout.extra",
                  "purpose": "Additional guidance"}
        files = dict(self.files)
        files[path] = json.dumps(record).encode()
        def add_entry(m):
            m["entries"].append({"reference_id": "ui.layout.extra", "category_id": "ui.layout",
                "title": "Extra", "entry_type": "REFERENCE_GUIDANCE", "path": path, "sha256": ref.digest(files[path])})
            m["entry_count"] += 1
        files = change(files, ref.MANIFEST, add_entry)
        def add_routes(r):
            r["categories"][0]["references"].append("extra.json")
            r["categories"].append({"id": "future.video", "folder": "Video", "use_when": ["video animation"], "references": []})
        files = change(files, "references/routing.json", add_routes)
        files = change(files, "references/sources.json", lambda x: x["sources"].append(
            {"id": "future.source", "category_ids": ["future.video"], "title": "Example"}))
        snapshot = ref.validate(NEXT, files)
        self.assertEqual(len(ref.discover(snapshot, selected=["ui.layout"])[0]["reference_ids"]), 2)
        self.assertEqual(ref.discover(snapshot, "video animation")[0]["reference_ids"], [])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"cache.json"
            ref.resolve(path, fetch=lambda: (snapshot, files))
            import contextlib
            stream = io.StringIO()
            with contextlib.redirect_stdout(stream):
                self.assertEqual(ref.main(["sources", "--category", "future.video", "--offline", "--cache", str(path)]), 0)
            self.assertEqual(json.loads(stream.getvalue())["sources"][0]["id"], "future.source")

    def test_bad_refresh_preserves_cache_and_offline_has_no_network(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "cache.json"
            ref.resolve(path, fetch=lambda: (self.snap, self.files))
            before = path.read_bytes()
            bad = dict(self.files)
            bad["references/Topics/ui.layout.json"] = b"bad"
            snap, state = ref.resolve(path, refresh=True, fetch=lambda: ({"commit": NEXT}, bad))
            self.assertEqual(state, "STALE_VERIFIED_CACHE_REFRESH_FAILED")
            self.assertEqual(snap["commit"], COMMIT)
            self.assertEqual(path.read_bytes(), before)
            def forbidden():
                self.fail("offline requested upstream")
            self.assertEqual(ref.resolve(path, offline=True, fetch=forbidden)[0]["commit"], COMMIT)
            path.write_bytes(b"bad")
            with self.assertRaises(ref.ReferenceError):
                ref.resolve(path, offline=True, fetch=forbidden)

    def test_verify_all_hashes_and_reject_incompatible(self):
        for update in (
            lambda x: x.update(schema_version="future"),
            lambda x: x.update(authority="EXECUTE"),
            lambda x: x.update(entry_count=999),
            lambda x: x["entries"].append(x["entries"][0]),
            lambda x: x["entries"][0].update(path="references/../escape.json"),
        ):
            with self.subTest(update=update), self.assertRaises(ref.ReferenceError):
                ref.validate(COMMIT, change(self.files, ref.MANIFEST, update))
        with self.assertRaises(ref.ReferenceError):
            ref.validate(COMMIT, change(self.files, "references/routing.json",
                lambda x: x["categories"][0]["references"].append("missing.json")))
        with self.assertRaises(ref.ReferenceError):
            ref.validate(COMMIT, {**self.files, "references/unlisted.json": b"{}"})

    def test_full_and_toon_projection_identity_and_budget(self):
        summary = json.loads(ref.packet(self.snap, "CACHE", task="responsive grid"))
        full = json.loads(ref.packet(self.snap, "CACHE", ids=["ui.layout"], full=True))
        toon = ref.packet(self.snap, "CACHE", task="responsive grid", format="TOON")
        self.assertEqual(summary["references"][0]["reference_id"], "ui.layout")
        self.assertEqual(full["references"][0]["record"]["source"]["name"], "Fixture")
        self.assertIn("references[1]{reference_id,category_id,title,path,sha256,completeness,purpose}:", toon)
        for value in (summary["manifest_sha256"], summary["commit"], summary["references"][0]["sha256"]):
            self.assertIn(value, toon)
        bounded = ref.packet(self.snap, "CACHE", task="responsive grid", budget=650, full=True)
        self.assertLessEqual(len(bounded.encode()), 650)
        self.assertEqual(json.loads(bounded)["omitted_count"], 1)

    def test_partial_preserved(self):
        path = "references/Topics/ui.layout.json"
        files = change(self.files, path, lambda x: x.update(completeness="partial"))
        files = change(files, ref.MANIFEST, lambda x: x["entries"][0].update(completeness="partial"))
        snap = ref.validate(COMMIT, files)
        self.assertEqual(json.loads(ref.packet(snap, "CACHE", ids=["ui.layout"], full=True))["references"][0]["completeness"], "partial")
        self.assertIn('"partial"', ref.packet(snap, "CACHE", ids=["ui.layout"], format="TOON"))

    def test_exact_commit_archive_and_reject_symlink(self):
        def archive(symlink=False):
            output = io.BytesIO()
            with tarfile.open(fileobj=output, mode="w:gz") as tar:
                for path, data in self.files.items():
                    member = tarfile.TarInfo("repo-" + COMMIT + "/" + path)
                    if symlink and path == ref.MANIFEST:
                        member.type = tarfile.SYMTYPE
                        member.linkname = "/etc/passwd"
                        tar.addfile(member)
                    else:
                        member.size = len(data)
                        tar.addfile(member, io.BytesIO(data))
            return output.getvalue()
        branch = json.dumps({"commit": {"sha": COMMIT}}).encode()
        with patch.object(ref, "download", side_effect=[branch, archive()]) as download:
            snapshot, _ = ref.fetch_snapshot()
            self.assertEqual(snapshot["commit"], COMMIT)
            self.assertEqual(download.call_args_list[1].args[0], f"https://codeload.github.com/{ref.REPOSITORY}/tar.gz/{COMMIT}")
        with patch.object(ref, "download", side_effect=[branch, archive(True)]):
            with self.assertRaises(ref.ReferenceError):
                ref.fetch_snapshot()

    def test_command_routes_and_machine_index(self):
        plugin = json.loads((ROOT / "plugin.json").read_text())
        routes = json.loads((ROOT / "machine/routing/routes.v1.json").read_text())
        index = json.loads((ROOT / "README.json").read_text())
        self.assertIn("uiux-reference", plugin["commands"])
        self.assertEqual(routes["command_routes"]["uiux-reference"], {"specialist":"cloak", "route_id":"ui-ux-reference"})
        capability = index["capabilities"]["supplemental_uiux_reference_registry"]
        self.assertEqual(capability["repository"], ref.REPOSITORY)
        self.assertNotIn("source_commit", capability)
        self.assertNotIn("reference_count", capability)
        for path in ("commands/uiux-reference.md", "skills/cloak/UI_UX_FOUNDATIONS_GUIDE.md", "docs/routing/MINIMAL_PROMPT_FORMAT.md"):
            self.assertIn("scripts/supplemental_reference.py", (ROOT / path).read_text())


if __name__ == "__main__":
    unittest.main(verbosity=2)
