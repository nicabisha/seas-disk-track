"""Diff engine tests on hand-built snapshots."""

from __future__ import annotations

from seas_disk.core.diff import diff_snapshots
from seas_disk.core.store import BigFile, DriveInfo, FolderEntry, Snapshot

GB = 2**30
MB = 2**20


def _snap(timestamp, folders, free_gb, big_paths=()):
    return Snapshot(
        timestamp=timestamp,
        files_scanned=1,
        drives={"C": DriveInfo(free_gb=free_gb, total_gb=100.0)},
        folders=[FolderEntry(path=p, bytes=b, files=1) for p, b in folders],
        big_files=[BigFile(gb=0.5, date="2026-11-01", path=p) for p in big_paths],
    )


def test_growth_shrink_and_new_folders():
    older = _snap(
        "2026-11-01 09:00:00",
        [("C:\\cache", 1 * GB), ("C:\\logs", 500 * MB)],
        free_gb=10.0,
        big_paths=["C:\\old.iso"],
    )
    newer = _snap(
        "2026-11-29 09:00:00",
        [("C:\\cache", 3 * GB), ("C:\\logs", 100 * MB), ("C:\\brandnew", 300 * MB)],
        free_gb=8.5,
        big_paths=["C:\\old.iso", "C:\\new.iso"],
    )

    result = diff_snapshots(older, newer)

    assert result.span_days == 28.0
    growth = {d.path: d.delta_bytes for d in result.growth}
    assert growth["C:\\cache"] == 2 * GB
    # a folder new to this snapshot counts its full size as growth
    assert growth["C:\\brandnew"] == 300 * MB
    shrink = {d.path: d.delta_bytes for d in result.shrinkage}
    assert shrink["C:\\logs"] == -(400 * MB)
    free = {ch.drive: ch.delta_gb for ch in result.free_space}
    assert free["C"] == -1.5
    assert [bf.path for bf in result.new_big_files] == ["C:\\new.iso"]


def test_small_wobble_is_ignored():
    older = _snap("2026-11-01 09:00:00", [("C:\\things", 5 * MB)], 10.0)
    newer = _snap("2026-11-08 09:00:00", [("C:\\things", 12 * MB)], 10.0)
    result = diff_snapshots(older, newer)
    assert result.growth == []
    assert result.shrinkage == []


def test_growth_sorted_descending():
    older = _snap("2026-11-01 09:00:00", [("C:\\a", 1 * GB), ("C:\\b", 1 * GB)], 10.0)
    newer = _snap(
        "2026-11-08 09:00:00",
        [("C:\\a", 1 * GB + 5 * GB), ("C:\\b", 1 * GB + 2 * GB)],
        10.0,
    )
    result = diff_snapshots(older, newer)
    deltas = [d.delta_bytes for d in result.growth]
    assert deltas[0] > deltas[1]
