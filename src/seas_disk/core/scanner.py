"""Filesystem scanner: build a folder-size snapshot of one or more roots.

Ports the proven PowerShell walker (``~\\.disktrack\\snapshot.ps1``) to Python
with identical semantics:

- recursive walk driven by :func:`os.scandir` - on Windows the directory data
  comes straight from the NTFS listing, so per-file ``stat`` calls are free,
- junctions and symlinks are *never* followed, which avoids loops and keeps
  the hidden ``Application Data`` compat junctions from double-counting,
- logical file sizes are recorded (cloud placeholders count in full),
- only folders up to ``depth_limit`` path components become entries; anything
  deeper is rolled up into its nearest tracked ancestor.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path

from seas_disk.core.store import BigFile, DriveInfo, FolderEntry, Snapshot

DEFAULT_ROOTS: tuple[str, ...] = ("C:\\", "D:\\")
DEFAULT_DEPTH_LIMIT = 6
DEFAULT_BIG_FILE_BYTES = 100 * 1024 * 1024
BIG_FILE_LIMIT = 50
PROGRESS_EVERY = 50_000

ProgressFn = Callable[[int], None]


def _depth(path: str) -> int:
    """Separator count, matching the PowerShell depth rule."""
    return path.count("\\") + path.count("/")


def _is_reparse_dir(entry: os.DirEntry) -> bool:
    """Symlinks and NTFS junctions; never followed, like the PowerShell walker.

    ``DirEntry.is_junction()`` exists from Python 3.12; on 3.11 the reparse
    tag is read from the non-following stat instead (0 means "not a reparse
    point"). When classification is impossible, do not follow - safer to
    under-count a junction target than to loop or double-count.
    """
    if entry.is_symlink():
        return True
    if hasattr(entry, "is_junction"):
        try:
            return bool(entry.is_junction())
        except OSError:
            return True
    try:
        return entry.stat(follow_symlinks=False).st_reparse_tag != 0
    except (AttributeError, OSError):
        return False


def _drive_key(root: str) -> str:
    """``C:\\`` and ``C:\\Users`` both report under drive key ``C``."""
    anchor = Path(root).anchor
    if len(anchor) >= 2 and anchor[1] == ":":
        return anchor[0]
    return root  # UNC paths and custom roots report under their own key


def scan_roots(
    roots: Sequence[str] = DEFAULT_ROOTS,
    depth_limit: int = DEFAULT_DEPTH_LIMIT,
    big_file_bytes: int = DEFAULT_BIG_FILE_BYTES,
    big_file_limit: int = BIG_FILE_LIMIT,
    progress: ProgressFn | None = None,
) -> Snapshot:
    """Walk *roots* and return a :class:`Snapshot` (not yet persisted).

    ``progress`` (if given) is called with the running file count roughly every
    :data:`PROGRESS_EVERY` files, so a GUI can keep its window alive.
    """
    resolved = [str(Path(root)) for root in roots if Path(root).exists()]
    if not resolved:
        msg = "No existing roots among: " + ", ".join(roots)
        raise ValueError(msg)

    dir_sizes: dict[str, list[int]] = {}  # path -> [direct bytes, direct files]
    parent_of: dict[str, str] = {}
    big: list[BigFile] = []
    total_files = 0
    milestone = PROGRESS_EVERY

    for root in resolved:
        stack = [root]
        while stack:
            directory = stack.pop()
            bytes_here = 0
            count_here = 0
            try:
                with os.scandir(directory) as entries:
                    for entry in entries:
                        try:
                            if entry.is_file(follow_symlinks=False):
                                st = entry.stat(follow_symlinks=False)
                                bytes_here += st.st_size
                                count_here += 1
                                if st.st_size > big_file_bytes:
                                    big.append(BigFile(
                                        gb=round(st.st_size / 2**30, 2),
                                        date=datetime.fromtimestamp(
                                            st.st_mtime
                                        ).strftime("%Y-%m-%d"),
                                        path=entry.path,
                                    ))
                            elif (
                                entry.is_dir(follow_symlinks=False)
                                and not _is_reparse_dir(entry)
                            ):
                                parent_of[entry.path] = directory
                                stack.append(entry.path)
                        except OSError:
                            continue  # unreadable entry: skip, keep walking
            except OSError:
                pass  # unreadable directory: contributes nothing, like the PS walker
            total_files += count_here
            dir_sizes[directory] = [bytes_here, count_here]
            if progress is not None and total_files >= milestone:
                progress(total_files)
                milestone += PROGRESS_EVERY

    # Roll up deepest-first so every child total lands in its parent chain.
    totals = {path: (sc[0], sc[1]) for path, sc in dir_sizes.items()}
    for path in sorted(totals, key=_depth, reverse=True):
        parent = parent_of.get(path)
        if parent is not None:
            parent_bytes, parent_files = totals[parent]
            child_bytes, child_files = totals[path]
            totals[parent] = (parent_bytes + child_bytes, parent_files + child_files)

    folders = sorted(
        (
            FolderEntry(path=path, bytes=whole[0], files=whole[1])
            for path, whole in totals.items()
            if _depth(path) <= depth_limit
        ),
        key=lambda f: f.bytes,
        reverse=True,
    )
    big.sort(key=lambda bf: bf.gb, reverse=True)

    drives: dict[str, DriveInfo] = {}
    for root in resolved:
        key = _drive_key(root)
        if key in drives:
            continue
        usage = shutil.disk_usage(root)
        drives[key] = DriveInfo(
            free_gb=round(usage.free / 2**30, 2),
            total_gb=round(usage.total / 2**30, 2),
        )

    return Snapshot(
        timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        files_scanned=total_files,
        drives=drives,
        folders=folders,
        big_files=big[:big_file_limit],
    )
