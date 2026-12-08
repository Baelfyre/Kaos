"""Run pytest test files across deterministic parallel shards with fail-closed exit."""
from __future__ import annotations

import argparse
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time


HEAVY_TEST_FILES = (
    "test_uix9_live_proof_protocol.py",
    "test_uix9_static_evidence_v2.py",
)


def discover_test_files(test_dir: Path) -> list[Path]:
    resolved = test_dir.resolve(strict=True)
    files = sorted(path for path in resolved.rglob("test_*.py") if path.is_file())
    if not files:
        raise ValueError(f"no test_*.py files found under {test_dir}")
    return files


def partition_test_files(files: list[Path], shards: int) -> list[list[Path]]:
    if shards < 1:
        raise ValueError("shards must be >= 1")
    if not files:
        raise ValueError("files must not be empty")
    bucket_count = min(shards, len(files))
    buckets: list[list[Path]] = [[] for _ in range(bucket_count)]
    weights = [0 for _ in range(bucket_count)]

    heavy_lookup = set(HEAVY_TEST_FILES)
    heavy = sorted((path for path in files if path.name in heavy_lookup), key=lambda p: p.name)
    regular = sorted(
        (path for path in files if path.name not in heavy_lookup),
        key=lambda p: (-p.stat().st_size, p.as_posix()),
    )

    for idx, path in enumerate(heavy):
        bucket = idx % bucket_count
        buckets[bucket].append(path)
        weights[bucket] += max(path.stat().st_size, 1) * 10

    for path in regular:
        target = min(range(bucket_count), key=lambda idx: (weights[idx], len(buckets[idx]), idx))
        buckets[target].append(path)
        weights[target] += max(path.stat().st_size, 1)

    for bucket in buckets:
        bucket.sort(key=lambda p: p.as_posix())
    return buckets


def run_shards(
    *,
    test_dir: Path,
    shards: int,
    pytest_args: list[str],
    python_executable: str = sys.executable,
    cwd: Path | None = None,
) -> int:
    files = discover_test_files(test_dir)
    buckets = partition_test_files(files, shards)
    started = time.monotonic()

    with tempfile.TemporaryDirectory(prefix="kaos-pytest-shards-") as temp_root:
        processes: list[tuple[int, list[Path], Path, object, subprocess.Popen[bytes], float]] = []
        for idx, bucket in enumerate(buckets, start=1):
            log_path = Path(temp_root) / f"shard-{idx}.log"
            cache_dir = Path(temp_root) / f"pytest-cache-{idx}"
            handle = log_path.open("wb")
            cmd = [
                python_executable,
                "-m",
                "pytest",
                "-o",
                f"cache_dir={cache_dir}",
                *pytest_args,
                *(str(p) for p in bucket),
            ]
            proc = subprocess.Popen(cmd, stdout=handle, stderr=subprocess.STDOUT, cwd=cwd)
            processes.append((idx, bucket, log_path, handle, proc, time.monotonic()))

        exit_code = 0
        for idx, bucket, log_path, handle, proc, proc_start in processes:
            code = proc.wait()
            elapsed = time.monotonic() - proc_start
            handle.close()
            output = log_path.read_text(encoding="utf-8", errors="replace").rstrip()
            print(f"=== SHARD {idx}/{len(buckets)} files={len(bucket)} exit={code} elapsed={elapsed:.2f}s ===")
            if output:
                print(output)
            if code != 0:
                exit_code = 1

    total_elapsed = time.monotonic() - started
    print(f"=== PARALLEL_PYTEST_SHARDS_DONE shards={len(buckets)} total_files={len(files)} exit={exit_code} wall={total_elapsed:.2f}s ===")
    return exit_code


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test-dir", type=Path, required=True)
    parser.add_argument("--shards", type=int, required=True)
    parser.add_argument("--pytest-args", type=str, default="-q")
    args = parser.parse_args(argv)
    return run_shards(
        test_dir=args.test_dir,
        shards=args.shards,
        pytest_args=shlex.split(args.pytest_args),
    )


if __name__ == "__main__":
    raise SystemExit(main())
