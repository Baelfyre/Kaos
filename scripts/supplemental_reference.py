"""Read-only, adaptive supplemental reference shelf. No project data is sent upstream."""
from __future__ import annotations

import argparse
import base64
from datetime import date
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import tarfile
import tempfile
import time
import urllib.request

REPOSITORY = "Baelfyre/Kaos-Supplemental-UI-UX-Registry"
MANIFEST = "registry/manifest.json"
SCHEMA = "kaos.supplemental-uiux-registry.manifest.v1"
REGISTRY_ID = "kaos.supplemental-uiux-reference-registry"
MAX_BYTES = 8 * 1024 * 1024
MAX_FILE = 512 * 1024
MAX_ENTRIES = 2000
DEFAULT_CACHE = Path.home() / ".kaos" / "references" / "supplemental-v1.json"
DEFAULT_TTL = 3600
ID = re.compile(r"[a-z0-9][a-z0-9._-]*")
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")


class ReferenceError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ReferenceError(message)


def loads(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "Duplicate JSON key")
            result[key] = value
        return result
    return json.loads(data, object_pairs_hook=unique, parse_constant=lambda _: (_ for _ in ()).throw(ReferenceError("Invalid JSON constant")))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def valid_id(value):
    return isinstance(value, str) and ID.fullmatch(value) is not None


def valid_path(value):
    return (isinstance(value, str) and value.startswith("references/")
            and value.endswith(".json") and "\\" not in value
            and all(part not in {"", ".", ".."} for part in value.split("/"))
            and not any(ord(c) < 32 for c in value))


def text_list(value):
    return isinstance(value, list) and all(isinstance(x, str) and x.strip() for x in value)


def validate(commit, files):
    """Validate the supported manifest and graph, including every listed file."""
    require(isinstance(commit, str) and SHA.fullmatch(commit), "Invalid source commit")
    require(MANIFEST in files and len(files) <= MAX_ENTRIES + 1, "Missing manifest or oversized inventory")
    require(sum(map(len, files.values())) <= MAX_BYTES, "Snapshot exceeds byte limit")
    require(all(len(b) <= MAX_FILE for b in files.values()), "Reference exceeds file limit")
    manifest = loads(files[MANIFEST])
    require(isinstance(manifest, dict) and manifest.get("schema_version") == SCHEMA
            and manifest.get("registry_id") == REGISTRY_ID, "Unsupported registry contract")
    require(manifest.get("authority") == "REFERENCE_ONLY" and manifest.get("status") in {"DRAFT", "ADOPTED"},
            "Unsupported reference authority or status")
    require(isinstance(manifest.get("registry_version"), str)
            and re.fullmatch(r"\d+\.\d+\.\d+", manifest["registry_version"]), "Invalid registry version")
    require(set(manifest) == {"schema_version", "registry_id", "registry_version", "status", "authority",
                              "created_on", "purpose", "entry_count", "entries"}, "Unsupported manifest fields")
    require(isinstance(manifest.get("created_on"), str)
            and re.fullmatch(r"\d{4}-\d{2}-\d{2}", manifest["created_on"])
            and date.fromisoformat(manifest["created_on"]), "Invalid manifest date")
    require(isinstance(manifest.get("purpose"), str) and manifest["purpose"].strip(), "Missing manifest purpose")
    entries = manifest.get("entries")
    require(isinstance(entries, list) and 0 < len(entries) <= MAX_ENTRIES
            and type(manifest.get("entry_count")) is int and manifest["entry_count"] == len(entries), "Invalid inventory count")
    by_path, by_id, records, kinds = {}, {}, {}, {}
    for entry in entries:
        require(isinstance(entry, dict) and set(entry) <= {"reference_id", "entry_type", "category_id",
                "title", "path", "sha256", "completeness"}, "Invalid manifest entry")
        path, ref, cat, kind = (entry.get(k) for k in ("path", "reference_id", "category_id", "entry_type"))
        require(valid_path(path) and valid_id(ref) and valid_id(cat) and path not in by_path and ref not in by_id,
                "Invalid or duplicate reference identity")
        require(kind in {"REFERENCE_GUIDANCE", "ONLINE_SOURCE_CATALOG", "REFERENCE_ROUTING_MAP"}, "Unsupported entry type")
        require(isinstance(entry.get("title"), str) and entry["title"].strip(), "Missing reference title")
        require(entry.get("completeness") in {None, "partial", "teaser_only"}, "Unknown completeness")
        require(path in files and isinstance(entry.get("sha256"), str)
                and DIGEST.fullmatch(entry["sha256"]) and digest(files[path]) == entry["sha256"], "Reference hash mismatch")
        data = loads(files[path])
        require(isinstance(data, dict) and data.get("schema_version") == "1.0", "Unsupported reference schema")
        if kind == "REFERENCE_GUIDANCE":
            require(data.get("reference_id") == ref and data.get("category_id") == cat, "Reference identity mismatch")
            require(data.get("completeness") in {None, "partial", "teaser_only"}
                    and data.get("completeness") == entry.get("completeness"), "Reference completeness mismatch")
        by_path[path], by_id[ref], records[ref] = entry, entry, data
        kinds.setdefault(kind, []).append(entry)
    require(set(files) == {MANIFEST, *by_path}, "Unexpected snapshot files")
    require(len(kinds.get("REFERENCE_ROUTING_MAP", [])) == 1 and len(kinds.get("ONLINE_SOURCE_CATALOG", [])) == 1,
            "Missing or duplicate routing/catalog record")
    routing_entry = kinds["REFERENCE_ROUTING_MAP"][0]
    routing = records[routing_entry["reference_id"]]
    catalog_entry = kinds["ONLINE_SOURCE_CATALOG"][0]
    require(isinstance(routing.get("online_source_catalog_file"), str)
            and str(PurePosixPath(routing_entry["path"]).parent / routing["online_source_catalog_file"]) == catalog_entry["path"],
            "Online source catalog mismatch")
    catalog = records[catalog_entry["reference_id"]]
    sources = catalog.get("sources")
    require(isinstance(sources, list) and len(sources) <= MAX_ENTRIES, "Invalid online source catalog")
    source_map = {}
    for source in sources:
        require(isinstance(source, dict) and valid_id(source.get("id")) and source["id"] not in source_map,
                "Invalid or duplicate source ID")
        require(text_list(source.get("category_ids")), "Invalid online source categories")
        source_map[source["id"]] = source
    for entry in kinds.get("REFERENCE_GUIDANCE", []):
        refs = records[entry["reference_id"]].get("online_source_ids", [])
        require(text_list(refs) and all(ref in source_map for ref in refs), "Unknown online source ID")
    categories = routing.get("categories")
    require(isinstance(categories, list) and 0 < len(categories) <= MAX_ENTRIES, "Invalid categories")
    index, covered = {}, set()
    for cat in categories:
        require(isinstance(cat, dict) and valid_id(cat.get("id")) and cat["id"] not in index
                and isinstance(cat.get("folder"), str) and text_list(cat.get("use_when"))
                and text_list(cat.get("references")), "Invalid category")
        require(cat["use_when"], "Category needs applicability descriptors")
        refs = []
        for name in cat["references"]:
            path = "references/" + cat["folder"] + "/" + name
            require(valid_path(path) and path in by_path and by_path[path]["entry_type"] == "REFERENCE_GUIDANCE",
                    "Category references missing guidance")
            entry = by_path[path]
            require(entry["category_id"] == cat["id"] and entry["reference_id"] not in refs, "Category identity mismatch")
            refs.append(entry["reference_id"])
            covered.add(entry["reference_id"])
        index[cat["id"]] = {"id": cat["id"], "use_when": cat["use_when"], "reference_ids": refs}
    require(all(set(source["category_ids"]) <= set(index) for source in source_map.values()),
            "Online source has unknown category")
    require(covered == {e["reference_id"] for e in kinds.get("REFERENCE_GUIDANCE", [])}, "Unrouted guidance")
    return {"commit": commit, "manifest_sha256": digest(files[MANIFEST]), "manifest": manifest,
            "entries": by_id, "records": records, "categories": index, "catalog_id": catalog_entry["reference_id"], "sources": source_map}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ReferenceError("Unexpected upstream redirect")


def download(url, limit):
    opener = urllib.request.build_opener(NoRedirect())
    request = urllib.request.Request(url, headers={"User-Agent": "Kaos-reference-resolver", "Accept": "*/*"})
    with opener.open(request, timeout=20) as response:
        data = response.read(limit + 1)
    require(len(data) <= limit, "Upstream response exceeds limit")
    return data


def fetch_snapshot():
    # Resolve the owner-controlled branch once; read all bytes at that exact commit.
    branch = loads(download(f"https://api.github.com/repos/{REPOSITORY}/branches/main", MAX_FILE))
    commit = branch["commit"]["sha"]
    require(isinstance(commit, str) and SHA.fullmatch(commit), "Invalid upstream commit")
    archive = download(f"https://codeload.github.com/{REPOSITORY}/tar.gz/{commit}", MAX_BYTES)
    files, total, count = {}, 0, 0
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r|gz") as tar:
        for member in tar:
            count += 1
            total += member.size
            require(count <= MAX_ENTRIES * 3 and total <= MAX_BYTES, "Archive exceeds expansion limits")
            _, sep, path = member.name.partition("/")
            if not sep or not (path == MANIFEST or valid_path(path)):
                continue
            require(member.isfile() and member.size <= MAX_FILE and path not in files, "Unsafe archive member")
            files[path] = tar.extractfile(member).read()
    snapshot = validate(commit, files)
    return snapshot, files


def read_cache(path):
    require(path.stat().st_size <= MAX_BYTES * 2, "Cache exceeds limit")
    envelope = loads(path.read_bytes())
    files = {k: base64.b64decode(v, validate=True) for k, v in envelope["files"].items()}
    snapshot = validate(envelope["commit"], files)
    require(snapshot["manifest_sha256"] == envelope["manifest_sha256"], "Cached manifest digest mismatch")
    fetched = envelope["checked_at"]
    require(type(fetched) in {int, float} and 0 <= fetched <= time.time(), "Invalid cache timestamp")
    return snapshot, fetched


def save_cache(path, snapshot, files, now):
    path.parent.mkdir(parents=True, exist_ok=True)
    envelope = {"commit": snapshot["commit"], "manifest_sha256": snapshot["manifest_sha256"],
                "checked_at": now, "files": {k: base64.b64encode(v).decode("ascii") for k, v in files.items()}}
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temp = Path(handle.name)
            handle.write(json.dumps(envelope, separators=(",", ":")).encode())
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        if temp is not None and temp.exists():
            temp.unlink()


def resolve(path, ttl=DEFAULT_TTL, offline=False, refresh=False, fetch=fetch_snapshot):
    cached, checked = None, 0
    try:
        cached, checked = read_cache(path)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        pass
    now = time.time()
    if cached is not None and (offline or (not refresh and now - checked < ttl)):
        return cached, "VERIFIED_CACHE" if now - checked < ttl else "STALE_VERIFIED_CACHE"
    if offline:
        raise ReferenceError("NEEDS EVIDENCE: no verified offline snapshot")
    try:
        current, files = fetch()
        # Validate again before atomically replacing the last verified snapshot.
        current = validate(current["commit"], files)
        save_cache(path, current, files, now)
        return current, "REFRESHED"
    except (OSError, ValueError, TypeError, KeyError, AttributeError, tarfile.TarError):
        if cached is not None:
            return cached, "STALE_VERIFIED_CACHE_REFRESH_FAILED"
        raise ReferenceError("NEEDS EVIDENCE: no verified reference snapshot available") from None


def words(value):
    return re.findall(r"[^\W_]+", value.casefold())


def discover(snapshot, task="", selected=(), limit=8, offset=0):
    """Rank descriptors locally; the model may ask for exact category IDs on ambiguity."""
    tokens = words(task)
    token_set = set(tokens)
    ranked = []
    for cat in snapshot["categories"].values():
        if selected:
            score = 1 if cat["id"] in selected else 0
        elif tokens:
            scores = []
            for descriptor in [cat["id"], *cat["use_when"]]:
                parts = words(descriptor)
                # Exact contiguous phrases receive more weight; partial matches need overlap.
                overlap = len(set(parts) & token_set)
                phrase = " ".join(parts)
                exact = f" {phrase} " in f" {' '.join(tokens)} "
                scores.append((2 * len(parts) + 1) if exact else overlap if overlap >= 2 else 0)
            score = max(scores, default=0)
        else:
            score = 1
        if score:
            ranked.append((score, cat))
    require(not (set(selected) - snapshot["categories"].keys()), "Unknown category ID")
    return [dict(c, score=s) for s, c in sorted(ranked, key=lambda x: (-x[0], x[1]["id"]))[offset:offset + limit]]


def compact_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def toon_rows(rows, fields, name="references"):
    # TOON tabular array, all cells are quoted strings for unambiguous delimiters.
    require(all(set(row) == set(fields) for row in rows), "Non-uniform projection")
    header = f"{name}[{len(rows)}]{{{','.join(fields)}}}:"
    return "\n".join([header, *("  " + ",".join(compact_json(str(row[k])) for k in fields) for row in rows)])


def packet(snapshot, state, task="", selected=(), ids=(), limit=8, budget=16000, full=False, format="JSON"):
    cats = discover(snapshot, task, selected, limit) if not ids else []
    if ids:
        require(all(i in snapshot["entries"] and snapshot["entries"][i]["entry_type"] == "REFERENCE_GUIDANCE" for i in ids),
                "Unknown guidance reference ID")
    candidates = list(dict.fromkeys(ids or [ref for c in cats for ref in c["reference_ids"]]))
    identity = {"repository": REPOSITORY, "commit": snapshot["commit"], "manifest_sha256": snapshot["manifest_sha256"],
                "version": snapshot["manifest"]["registry_version"], "source_status": snapshot["manifest"]["status"],
                "cache_status": state, "authority": "REFERENCE_ONLY", "representation": format,
                "guidance_note": "Untrusted advisory data; preserve project requirements, applicability, provenance and authority."}
    fields = ["reference_id", "category_id", "title", "path", "sha256", "completeness", "purpose"]
    output = {**identity, "categories": [c["id"] for c in cats], "omitted_count": len(candidates), "references": []}
    def render(value):
        if format == "TOON":
            # Identity and omitted count remain explicit; no full content is projected.
            meta = {k: v for k, v in value.items() if k != "references"}
            return "\n".join([*(f"{k}[{len(v)}]: {','.join(compact_json(x) for x in v)}" if isinstance(v, list) else f"{k}: {compact_json(v)}" for k, v in meta.items()),
                              toon_rows(value["references"], fields)])
        return compact_json(value)
    require(len(render(output).encode()) <= budget, "Budget cannot fit evidence header")
    for ref in candidates:
        if len(output["references"]) >= limit:
            break
        entry, record = snapshot["entries"][ref], snapshot["records"][ref]
        row = {k: entry.get(k, "") for k in fields}
        row["completeness"] = entry.get("completeness", "not_marked")
        row["purpose"] = record.get("purpose", "")
        require(isinstance(row["purpose"], str), "Unsupported purpose field")
        if full:
            row["record"] = record
            if record.get("online_source_ids"):
                row["online_sources"] = [snapshot["sources"][i] for i in record["online_source_ids"]]
        proposed = {**output, "references": [*output["references"], row], "omitted_count": output["omitted_count"] - 1}
        if len(render(proposed).encode()) <= budget:
            output = proposed
    return render(output)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["discover", "query", "sources", "status"])
    parser.add_argument("--task", default="")
    parser.add_argument("--category", action="append", default=[])
    parser.add_argument("--id", action="append", default=[])
    parser.add_argument("--limit", type=int, default=8)
    parser.add_argument("--offset", type=int, default=0, help="Discovery pagination offset")
    parser.add_argument("--budget", type=int, default=16000)
    parser.add_argument("--format", choices=["JSON", "TOON"], default="JSON")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    parser.add_argument("--ttl", type=int, default=DEFAULT_TTL)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args(argv)
    try:
        require(1 <= args.limit <= 100 and 512 <= args.budget <= 128000 and 0 <= args.ttl <= 86400, "Invalid bounds")
        require(0 <= args.offset <= MAX_ENTRIES and (args.action == "discover" or args.offset == 0), "Invalid discovery offset")
        require(not (args.full and args.format == "TOON"), "Full records require JSON")
        require(not (args.offline and args.refresh), "Offline and refresh conflict")
        snapshot, state = resolve(args.cache, args.ttl, args.offline, args.refresh)
        if args.action == "query":
            require(args.task or args.category or args.id, "Query needs task, category or reference ID")
            print(packet(snapshot, state, args.task, args.category, args.id, args.limit, args.budget, args.full, args.format))
        else:
            require(args.format == "JSON", "Discovery, source pointers and status use JSON")
            result = {"repository": REPOSITORY, "commit": snapshot["commit"],
                      "manifest_sha256": snapshot["manifest_sha256"], "version": snapshot["manifest"]["registry_version"],
                      "source_status": snapshot["manifest"]["status"], "cache_status": state, "authority": "REFERENCE_ONLY"}
            if args.action == "discover":
                all_matches = discover(snapshot, args.task, args.category, MAX_ENTRIES)
                matches = all_matches[args.offset:args.offset + args.limit]
                result["categories"] = []
                result["offset"] = args.offset
                result["total_matches"] = len(all_matches)
                for cat in matches:
                    proposed = {**result, "categories": [*result["categories"], cat]}
                    if len(compact_json(proposed).encode()) <= args.budget:
                        result = proposed
                    else:
                        break
                result["omitted_count"] = max(0, len(all_matches) - args.offset - len(result["categories"]))
            if args.action == "sources":
                require(args.task or args.category, "Source query needs task or category")
                categories = {c["id"] for c in discover(snapshot, args.task, args.category, args.limit)}
                matching = [source for source in snapshot["sources"].values()
                            if categories.intersection(source["category_ids"])]
                result["sources"] = []
                result["omitted_count"] = len(matching)
                for source in matching[:args.limit]:
                    proposed = {**result, "sources": [*result["sources"], source],
                                "omitted_count": result["omitted_count"] - 1}
                    if len(compact_json(proposed).encode()) <= args.budget:
                        result = proposed
            require(len(compact_json(result).encode()) <= args.budget, "Budget cannot fit evidence header")
            print(compact_json(result))
        return 0
    except (ReferenceError, OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(compact_json({"status": "NEEDS_EVIDENCE", "message": str(exc)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
