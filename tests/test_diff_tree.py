"""Tests for the hierarchical change tree (build_tree)."""

from __future__ import annotations

from seas_disk.core.diff import build_tree
from seas_disk.core.store import BigFile, DriveInfo, FolderEntry, Snapshot

GB = 2**30
MB = 2**20


def _snap(timestamp, folders):
    return Snapshot(
        timestamp=timestamp,
        files_scanned=1,
        drives={"C": DriveInfo(free_gb=50.0, total_gb=242.0)},
        folders=[FolderEntry(path=p, bytes=b, files=1) for p, b in folders],
        big_files=[BigFile(gb=0.5, date="2026-11-01", path=p) for p in ()],
    )


def _by_path(nodes):
    out = {}
    for node in nodes:
        out[node.path] = node
        out.update(_by_path(node.children))
    return out


def test_own_attribution_and_nesting():
    older = _snap("2026-11-01 09:00:00", [
        ("C:\\", 2_000_000_000),
        ("C:\\Users", 1_500_000_000),
        ("C:\\Users\\ABISHA", 1_500_000_000),
        ("C:\\Users\\ABISHA\\AppData", 400_000_000),
        ("C:\\Users\\ABISHA\\AppData\\Local", 400_000_000),
        ("C:\\Users\\ABISHA\\AppData\\Local\\npm-cache", 100_000_000),
        ("C:\\Users\\ABISHA\\AppData\\Local\\pip", 50_000_000),
    ])
    newer = _snap("2026-11-08 09:00:00", [
        ("C:\\", 3_100_000_000),
        ("C:\\Users", 2_600_000_000),
        ("C:\\Users\\ABISHA", 2_600_000_000),
        ("C:\\Users\\ABISHA\\AppData", 1_500_000_000),
        ("C:\\Users\\ABISHA\\AppData\\Local", 1_500_000_000),
        ("C:\\Users\\ABISHA\\AppData\\Local\\npm-cache", 1_100_000_000),
        ("C:\\Users\\ABISHA\\AppData\\Local\\pip", 350_000_000),
    ])

    roots = build_tree(older, newer)
    nodes = _by_path(roots)

    npm = nodes["C:\\Users\\ABISHA\\AppData\\Local\\npm-cache"]
    assert npm.delta_bytes == 1_000_000_000
    assert npm.own_bytes == npm.delta_bytes  # leaf: own == delta

    local = nodes["C:\\Users\\ABISHA\\AppData\\Local"]
    assert local.delta_bytes == 1_100_000_000
    # own = delta minus kept children (npm +1G, pip +250M) -> absorbs the rest
    assert local.own_bytes == local.delta_bytes - npm.delta_bytes - nodes["C:\\Users\\ABISHA\\AppData\\Local\\pip"].delta_bytes

    # conservation: delta == own + sum(children deltas)
    assert local.delta_bytes == local.own_bytes + sum(c.delta_bytes for c in local.children)

    # root present as container, sorted biggest-first
    assert roots[0].path == "C:\\"
    assert roots[0].children[0].path == "C:\\Users"


def test_vanished_folder_absorbed_into_ancestor_own():
    older = _snap("2026-11-01 09:00:00", [
        ("C:\\Users\\ABISHA", 1_000_000_000),
        ("C:\\Users\\ABISHA\\oldstuff", 500_000_000),
        ("C:\\Users\\ABISHA\\AppData\\Local\\gone", 300_000_000),
        ("C:\\Users\\ABISHA\\AppData\\Local", 300_000_000),
        ("C:\\Users\\ABISHA\\AppData", 300_000_000),
    ])
    newer = _snap("2026-11-08 09:00:00", [
        ("C:\\Users\\ABISHA", 700_000_000),
        ("C:\\Users\\ABISHA\\AppData\\Local", 200_000_000),
        ("C:\\Users\\ABISHA\\AppData", 200_000_000),
    ])

    roots = build_tree(older, newer)
    nodes = _by_path(roots)

    # vanished folders produce no node
    assert all(not path.endswith(("\\oldstuff", "\\gone")) for path in nodes)
    # ...but their bytes surface as own at the nearest surviving ancestors
    # ABISHA: delta -300M total, child AppData delta -100M -> own -200M
    # (oldstuff's vanished 500M minus AppData's unexplained +300M drift)
    assert nodes["C:\\Users\\ABISHA"].own_bytes == -200_000_000
    # Local: delta -100M, no kept children (gone vanished) -> own == delta
    local = nodes["C:\\Users\\ABISHA\\AppData\\Local"]
    assert local.delta_bytes == -100_000_000
    assert local.own_bytes == -100_000_000
    assert local.children == []


def test_quiet_branches_are_collapsed():
    older = _snap("2026-11-01 09:00:00", [
        ("C:\\quiet", 1_000_000),
        ("C:\\noisy", 100_000_000),
    ])
    newer = _snap("2026-11-08 09:00:00", [
        ("C:\\quiet", 1_004_000),  # +4 KB: below threshold, no children
        ("C:\\noisy", 150_000_000),
    ])

    roots = build_tree(older, newer)
    paths = {node.path for node in roots}
    assert "C:\\noisy" in paths
    assert "C:\\quiet" not in paths  # below threshold and childless -> collapsed


def test_container_kept_when_child_is_big():
    # parent total barely moves (offset noise) but a child grows huge:
    # the parent must survive as the container explaining the child.
    older = _snap("2026-11-01 09:00:00", [
        ("C:\\P", 2_000_000_000),
        ("C:\\P\\C", 1_000_000_000),
    ])
    newer = _snap("2026-11-08 09:00:00", [
        ("C:\\P", 2_002_000_000),
        ("C:\\P\\C", 2_000_000_000),
    ])

    roots = build_tree(older, newer)
    nodes = _by_path(roots)
    assert "C:\\P" in nodes
    assert nodes["C:\\P"].own_bytes == 2_000_000 - 1_000_000_000
    assert nodes["C:\\P\\C"].delta_bytes == 1_000_000_000


def test_new_folder_counts_full_size():
    older = _snap("2026-11-01 09:00:00", [("C:\\", 1_000_000)])
    newer = _snap("2026-11-08 09:00:00", [("C:\\", 1_000_000 + 400 * MB)])
    roots = build_tree(older, newer)
    assert len(roots) == 1
    assert roots[0].delta_bytes == 400 * MB  # full size counts as growth
    assert roots[0].own_bytes == 400 * MB
