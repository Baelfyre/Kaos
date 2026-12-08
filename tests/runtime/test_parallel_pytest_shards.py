from __future__ import annotations

from pathlib import Path
import sys

import pytest

from scripts.validation import run_parallel_pytest_shards as sharder


def _make_tests(root: Path, names: list[tuple[str, int]]) -> list[Path]:
    root.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []
    for name, size in names:
        path = root / name
        path.write_text("# " + ("x" * size) + "\n", encoding="utf-8")
        created.append(path)
    return sorted(created)


def test_partition_assigns_all_files_disjointly_and_separates_heavy_files(tmp_path: Path) -> None:
    files = _make_tests(
        tmp_path,
        [
            ("test_uix9_live_proof_protocol.py", 100),
            ("test_uix9_static_evidence_v2.py", 100),
            ("test_alpha.py", 500),
            ("test_beta.py", 400),
            ("test_gamma.py", 300),
            ("test_delta.py", 200),
        ],
    )
    buckets = sharder.partition_test_files(files, shards=4)
    assert len(buckets) == 4

    flattened = [p for bucket in buckets for p in bucket]
    assert len(flattened) == len(files)
    assert set(flattened) == set(files)

    heavy_buckets = [
        idx
        for idx, bucket in enumerate(buckets)
        if any(p.name in sharder.HEAVY_TEST_FILES for p in bucket)
    ]
    assert len(heavy_buckets) == 2


def test_partition_validates_inputs(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no test_\\*\\.py files"):
        sharder.discover_test_files(tmp_path)
    files = _make_tests(tmp_path, [("test_one.py", 10)])
    with pytest.raises(ValueError, match="shards must be >= 1"):
        sharder.partition_test_files(files, shards=0)
    with pytest.raises(ValueError, match="files must not be empty"):
        sharder.partition_test_files([], shards=2)


def test_run_shards_propagates_failure_fail_closed(tmp_path: Path) -> None:
    pass_test = tmp_path / "test_pass.py"
    fail_test = tmp_path / "test_fail.py"
    pass_test.write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    fail_test.write_text("def test_bad():\n    assert False\n", encoding="utf-8")

    exit_code = sharder.run_shards(
        test_dir=tmp_path,
        shards=2,
        pytest_args=["-q"],
        python_executable=sys.executable,
        cwd=tmp_path,
    )
    assert exit_code == 1

    fail_test.write_text("def test_good():\n    assert True\n", encoding="utf-8")
    pass_code = sharder.run_shards(
        test_dir=tmp_path,
        shards=2,
        pytest_args=["-q"],
        python_executable=sys.executable,
        cwd=tmp_path,
    )
    assert pass_code == 0
