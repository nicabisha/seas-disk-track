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


@dataclass(slots=True)
class TreeNode:
    """One folder in the change tree - the readable view of a diff.

    ``delta_bytes`` is the total change of the whole subtree (children
    included); ``own_bytes`` subtracts the kept children, exposing the
    folder's *own* content change instead of repeating its descendants.
    """

    path: str
    delta_bytes: int
    own_bytes: int
    now_bytes: int
    children: list["TreeNode"]


def _parent_of(path: str) -> str | None:
    """Direct parent path, or None for a drive/custom root ('C:\\')."""
    trimmed = path.rstrip("\\/")
    if len(trimmed) <= 2 and trimmed[1:2] == ":":
        return None
    idx = max(trimmed.rfind("\\"), trimmed.rfind("/"))
    if idx <= 0:
        return None
    parent = trimmed[:idx]
    if len(parent) == 2 and parent[1] == ":":
        parent += "\\"  # 'C:' -> 'C:\'
    return parent


def build_tree(
    older: Snapshot,
    newer: Snapshot,
    min_delta_bytes: int = MIN_GROWTH_BYTES,
) -> list[TreeNode]:
    """Hierarchical diff: only changed branches, with own-content attribution.

    A node is kept when its subtree delta exceeds ``min_delta_bytes`` OR when
    it has kept children (it is the container that explains them). Folders
    that vanished between snapshots produce no node - their bytes are absorbed
    into the nearest surviving ancestor's ``own_bytes``.
    """
    old_bytes = {f.path: f.bytes for f in older.folders}
    new_by_path = {f.path: f.bytes for f in newer.folders}

    children_map: dict[str, list[str]] = {}
    roots: list[str] = []
    for path in new_by_path:
        parent = _parent_of(path)
        if parent is not None and parent in new_by_path:
            children_map.setdefault(parent, []).append(path)
        else:
            roots.append(path)

    def assemble(path: str) -> TreeNode | None:
        now_bytes = new_by_path[path]
        old_b = old_bytes.get(path)
        delta = now_bytes - old_b if old_b is not None else now_bytes
        node = TreeNode(
            path=path,
            delta_bytes=delta,
            own_bytes=delta,
            now_bytes=now_bytes,
            children=[],
        )
        for child_path in children_map.get(path, ()):
            child = assemble(child_path)
            if child is not None:
                node.children.append(child)
                node.own_bytes -= child.delta_bytes
        if node.children or abs(node.delta_bytes) >= min_delta_bytes:
            node.children.sort(key=lambda c: abs(c.delta_bytes), reverse=True)
            return node
        return None

    tree = [assemble(root) for root in roots]
    kept = [node for node in tree if node is not None]
    kept.sort(key=lambda n: abs(n.delta_bytes), reverse=True)
    return kept
