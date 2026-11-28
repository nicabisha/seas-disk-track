"""Compare two snapshots: what grew, what shrank, what appeared."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from seas_disk.core.store import BigFile, Snapshot

MIN_GROWTH_BYTES = 10 * 1024 * 1024  # ignore folder wobble below this
GROWTH_TOP = 25
SHRINK_TOP = 15
_TIMESTAMP_FMT = "%Y-%m-%d %H:%M:%S"


@dataclass(slots=True)
class DeltaEntry:
    """One folder's change between two snapshots."""

    delta_bytes: int
    now_bytes: int
    path: str


@dataclass(slots=True)
class FreeSpaceChange:
    """Ground-truth free-space movement of one drive."""

    drive: str
    old_free_gb: float
    new_free_gb: float

    @property
    def delta_gb(self) -> float:
        return round(self.new_free_gb - self.old_free_gb, 2)


@dataclass(slots=True)
class DiffResult:
    """Everything worth showing after comparing two snapshots."""

    older: Snapshot
    newer: Snapshot
    span_days: float
    free_space: list[FreeSpaceChange]
    growth: list[DeltaEntry]
    shrinkage: list[DeltaEntry]
    new_big_files: list[BigFile]


def diff_snapshots(older: Snapshot, newer: Snapshot) -> DiffResult:
    """Compare *older* to *newer* and return a :class:`DiffResult`.

    Notes carried over from the PowerShell diff:
    - a folder that only exists in *newer* counts its full size as growth,
    - entries nest: if ``AppData\\Local\\npm-cache`` grew, ``AppData`` shows
      the same delta as well - read the table top-down,
    - vanished folders produce no fake negative; free-space numbers are the
      ground truth for net change.
    """
    try:
        span = (
            datetime.strptime(newer.timestamp, _TIMESTAMP_FMT)
            - datetime.strptime(older.timestamp, _TIMESTAMP_FMT)
        ).total_seconds() / 86400
    except ValueError:
        span = 0.0

    free_space = [
        FreeSpaceChange(key, old.free_gb, drive.free_gb)
        for key, drive in newer.drives.items()
        if (old := older.drives.get(key)) is not None
    ]

    old_bytes = {f.path: f.bytes for f in older.folders}
    growth: list[DeltaEntry] = []
    shrinkage: list[DeltaEntry] = []
    for folder in newer.folders:
        base = old_bytes.get(folder.path)
        delta = folder.bytes - base if base is not None else folder.bytes
        if delta >= MIN_GROWTH_BYTES:
            growth.append(DeltaEntry(delta, folder.bytes, folder.path))
        elif delta <= -MIN_GROWTH_BYTES:
            shrinkage.append(DeltaEntry(delta, folder.bytes, folder.path))
    growth.sort(key=lambda d: d.delta_bytes, reverse=True)
    shrinkage.sort(key=lambda d: d.delta_bytes)

    old_big = {bf.path for bf in older.big_files}
    new_big_files = [bf for bf in newer.big_files if bf.path not in old_big]

    return DiffResult(
        older=older,
        newer=newer,
        span_days=span,
        free_space=free_space,
        growth=growth[:GROWTH_TOP],
        shrinkage=shrinkage[:SHRINK_TOP],
        new_big_files=new_big_files,
    )
