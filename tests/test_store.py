"""Store tests: round-trip, PowerShell-schema compatibility, retention."""

from __future__ import annotations

import json

from seas_disk.core.store import (
    BigFile,
    DriveInfo,
    FolderEntry,
    Snapshot,
    list_snapshots,
    load,
    prune,
    save,
)


def _sample(timestamp: str = "2026-11-26 15:42:06") -> Snapshot:
    return Snapshot(
        timestamp=timestamp,
        files_scanned=3,
        drives={"C": DriveInfo(free_gb=57.64, total_gb=242.29)},
        folders=[
            FolderEntry(path="C:\\", bytes=100, files=3),
            FolderEntry(path="C:\\x", bytes=60, files=1),
        ],
        big_files=[BigFile(gb=0.5, date="2026-11-01", path="C:\\x\\big")],
    )


def test_round_trip(tmp_path):
    snap = _sample()
    path = save(snap, directory=tmp_path)
    assert path.exists()
    assert load(path) == snap


def test_power_shell_schema_compat(tmp_path):
    # Exactly what ~\.disktrack\snapshot.ps1 writes (compact JSON, PS key names).
    payload = {
        "timestamp": "2026-11-26 15:42:06",
        "filesScanned": 1457628,
        "drives": {
            "C": {"freeGB": 57.64, "totalGB": 242.29},
            "D": {"freeGB": 136.49, "totalGB": 233.4},
        },
        "folders": [{"path": "C:\\", "bytes": 174069932093, "files": 523456}],
        "bigFiles": [{"GB": 14.5, "Date": "2026-11-21", "Path": "C:\\pagefile.sys"}],
    }
    path = tmp_path / "snap-20261126-154206.json"
    path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")

    snap = load(path)
    assert snap.files_scanned == 1457628
    assert snap.drives["D"].free_gb == 136.49
    assert snap.folders[0].path == "C:\\"
    assert snap.folders[0].bytes == 174069932093
    assert snap.big_files[0].gb == 14.5


def test_power_shell_null_arrays(tmp_path):
    # Older PowerShell snapshots can carry null arrays (the @() + Sort-Object
    # quirk that silently emptied bigFiles in the 2026-11-26 baseline).
    payload = {
        "timestamp": "2026-11-26 15:42:06",
        "filesScanned": 1457628,
        "drives": {"C": {"freeGB": 57.64, "totalGB": 242.29}},
        "folders": None,
        "bigFiles": None,
    }
    path = tmp_path / "snap-20261126-154206.json"
    path.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")

    snap = load(path)
    assert snap.folders == []
    assert snap.big_files == []
    assert snap.files_scanned == 1457628


def test_list_newest_first(tmp_path):
    names = [
        "snap-20261126-000000.json",
        "snap-20261127-000000.json",
        "snap-20261125-000000.json",
    ]
    for name in names:
        (tmp_path / name).write_text("{}", encoding="utf-8")
    listed = [p.name for p in list_snapshots(tmp_path)]
    assert listed[0] == "snap-20261127-000000.json"
    assert listed[-1] == "snap-20261125-000000.json"


def test_prune_keeps_retention(tmp_path):
    for i in range(15):
        (tmp_path / f"snap-20260101-{i:06d}.json").write_text("{}", encoding="utf-8")
    removed = prune(tmp_path, keep=13)
    assert len(removed) == 2
    assert len(list_snapshots(tmp_path)) == 13
