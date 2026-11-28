"""Snapshot persistence: save/load/list/prune JSON files under ``~/.disktrack``.

The on-disk schema is byte-compatible with the original PowerShell tracker
(``~\\.disktrack\\snapshot.ps1``): compact JSON, the same key names, the same
``snap-YYYYMMDD-HHMMSS.json`` naming. Both tools therefore read and extend the
same history - whichever one takes the next snapshot, ``diff`` still works.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

SNAPSHOT_DIR = Path.home() / ".disktrack" / "snapshots"
SNAPSHOT_PREFIX = "snap-"
RETENTION = 13  # newest snapshots kept; roughly a quarter of weekly history


@dataclass(slots=True)
class DriveInfo:
    """Free/total space of one volume, in GB (as reported at snapshot time)."""

    free_gb: float
    total_gb: float


@dataclass(slots=True)
class FolderEntry:
    """Recursive size of one tracked folder."""

    path: str
    bytes: int
    files: int


@dataclass(slots=True)
class BigFile:
    """One notably large file (kept for the "which file did this?" question)."""

    gb: float
    date: str
    path: str


@dataclass(slots=True)
class Snapshot:
    """One point-in-time record of folder sizes across the scanned roots."""

    timestamp: str
    files_scanned: int
    drives: dict[str, DriveInfo]
    folders: list[FolderEntry]
    big_files: list[BigFile]

    def to_dict(self) -> dict:
        """Schema matching the PowerShell snapshots exactly."""
        return {
            "timestamp": self.timestamp,
            "filesScanned": self.files_scanned,
            "drives": {
                key: {"freeGB": drive.free_gb, "totalGB": drive.total_gb}
                for key, drive in self.drives.items()
            },
            "folders": [
                {"path": f.path, "bytes": f.bytes, "files": f.files}
                for f in self.folders
            ],
            "bigFiles": [
                {"GB": bf.gb, "Date": bf.date, "Path": bf.path}
                for bf in self.big_files
            ],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Snapshot":
        return cls(
            timestamp=data["timestamp"],
            files_scanned=data["filesScanned"],
            drives={
                key: DriveInfo(free_gb=raw["freeGB"], total_gb=raw["totalGB"])
                for key, raw in data["drives"].items()
            },
            folders=[
                FolderEntry(path=f["path"], bytes=f["bytes"], files=f["files"])
                for f in (data.get("folders") or [])
            ],
            big_files=[
                BigFile(gb=bf["GB"], date=bf["Date"], path=bf["Path"])
                for bf in (data.get("bigFiles") or [])
            ],
        )


def snapshot_dir() -> Path:
    """Default snapshot directory."""
    return SNAPSHOT_DIR


def list_snapshots(directory: Path = SNAPSHOT_DIR) -> list[Path]:
    """Snapshot files, newest first (timestamped names sort lexically)."""
    if not directory.is_dir():
        return []
    return sorted(directory.glob(f"{SNAPSHOT_PREFIX}*.json"), reverse=True)


def save(snapshot: Snapshot, directory: Path = SNAPSHOT_DIR) -> Path:
    """Write a compact snapshot file; returns the path it was written to."""
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = directory / f"{SNAPSHOT_PREFIX}{stamp}.json"
    counter = 1
    while path.exists():  # two snapshots within one second: bump a suffix
        path = directory / f"{SNAPSHOT_PREFIX}{stamp}-{counter}.json"
        counter += 1
    payload = json.dumps(snapshot.to_dict(), separators=(",", ":"))
    path.write_text(payload, encoding="utf-8")
    return path


def load(path: Path) -> Snapshot:
    """Read a snapshot file (PowerShell- or Python-written; BOM tolerated)."""
    data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    return Snapshot.from_dict(data)


def prune(directory: Path = SNAPSHOT_DIR, keep: int = RETENTION) -> list[Path]:
    """Delete snapshots beyond the newest *keep*; returns what was removed."""
    removed = list_snapshots(directory)[keep:]
    for path in removed:
        path.unlink(missing_ok=True)
    return removed
