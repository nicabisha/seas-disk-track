"""Scanner tests on synthetic directory trees."""

from __future__ import annotations

import subprocess
import sys

import pytest

from seas_disk.core.scanner import scan_roots

MB = 1024 * 1024
# pytest's tmp_path lives deep under %TEMP%; use a generous depth so tracked
# folders include the tree root itself.
TEST_DEPTH = 12


@pytest.fixture()
def tree(tmp_path):
    """A small tree with known sizes:
    app/data.bin 3 MB, app/src/main.py 8 bytes, logs/old.log 1 MB, big.iso 120 MB.
    """
    (tmp_path / "app" / "src").mkdir(parents=True)
    (tmp_path / "logs").mkdir()
    (tmp_path / "app" / "data.bin").write_bytes(b"x" * (3 * MB))
    (tmp_path / "app" / "src" / "main.py").write_text("print(1)")
    (tmp_path / "logs" / "old.log").write_bytes(b"x" * MB)
    (tmp_path / "big.iso").write_bytes(b"x" * (120 * MB))
    return tmp_path


def test_rollup_sizes(tree):
    snap = scan_roots([str(tree)], depth_limit=TEST_DEPTH)
    by_path = {f.path: f for f in snap.folders}
    assert by_path[str(tree)].bytes == 3 * MB + MB + 120 * MB + 8
    assert by_path[str(tree)].files == 4
    assert by_path[str(tree / "app")].bytes == 3 * MB + 8
    assert by_path[str(tree / "app")].files == 2
    assert by_path[str(tree / "app" / "src")].bytes == 8
    assert by_path[str(tree / "logs")].bytes == MB


def test_big_file_detection(tree):
    snap = scan_roots([str(tree)], depth_limit=TEST_DEPTH, big_file_bytes=100 * MB)
    assert [bf.path for bf in snap.big_files] == [str(tree / "big.iso")]
    assert snap.big_files[0].gb == 0.12  # 120 MB / 1 GiB, rounded


def test_drive_info_present(tree):
    snap = scan_roots([str(tree)], depth_limit=TEST_DEPTH)
    assert len(snap.drives) == 1
    info = next(iter(snap.drives.values()))
    assert info.total_gb > info.free_gb > 0


def test_depth_limit(tmp_path):
    # Depth relative to the actual root, so the test is runner-agnostic:
    # %TEMP% on Windows is ~8 levels deep, /tmp on Ubuntu ~4.
    base_depth = str(tmp_path).count("/") + str(tmp_path).count("\\")
    depth_limit = 10
    tracked = tmp_path / "a" / "b"              # base_depth + 2 <= limit
    untracked = tmp_path / "a" / "b" / "c" / "d" / "e" / "f" / "g"  # + 7 > limit
    assert base_depth + 2 <= depth_limit < base_depth + 7

    tracked.mkdir(parents=True)
    untracked.mkdir(parents=True)
    (untracked / "leaf.txt").write_text("hello")

    snap = scan_roots([str(tmp_path)], depth_limit=depth_limit)
    paths = {f.path for f in snap.folders}
    assert str(tracked) in paths
    assert str(untracked) not in paths
    # bytes from the untracked tree still roll up into the root entry
    root = next(f for f in snap.folders if f.path == str(tmp_path))
    assert root.bytes == len("hello")


def test_junction_not_followed(tmp_path):
    if sys.platform != "win32":
        pytest.skip("NTFS junctions only exist on Windows")
    target = tmp_path / "real"
    target.mkdir()
    (target / "f.txt").write_bytes(b"x" * 1000)
    link = tmp_path / "link"
    result = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
    )
    if result.returncode != 0:
        pytest.skip("cannot create NTFS junctions in this environment")

    snap = scan_roots([str(tmp_path)], depth_limit=TEST_DEPTH)
    root = next(f for f in snap.folders if f.path == str(tmp_path))
    assert root.bytes == 1000  # counted once; the junction is not traversed
    assert str(link) not in {f.path for f in snap.folders}


def test_symlink_not_followed(tmp_path):
    target = tmp_path / "real"
    target.mkdir()
    (target / "f.txt").write_bytes(b"x" * 1000)
    link = tmp_path / "link"
    try:
        link.symlink_to(target, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("cannot create symlinks in this environment")

    snap = scan_roots([str(tmp_path)], depth_limit=TEST_DEPTH)
    root = next(f for f in snap.folders if f.path == str(tmp_path))
    assert root.bytes == 1000  # symlinked dir never traversed
    assert str(link) not in {f.path for f in snap.folders}


def test_missing_roots_raise(tmp_path):
    with pytest.raises(ValueError):
        scan_roots([str(tmp_path / "does-not-exist")])
