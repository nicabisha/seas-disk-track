"""Command line entry point: ``seas-disk <command>``."""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from seas_disk import __version__
from seas_disk.core.diff import diff_snapshots
from seas_disk.core.scanner import (
    DEFAULT_DEPTH_LIMIT,
    DEFAULT_ROOTS,
    scan_roots,
)
from seas_disk.core.store import (
    RETENTION,
    SNAPSHOT_DIR,
    list_snapshots,
    load,
    prune,
    save,
)

_GiB = 2**30


def _is_interactive() -> bool:
    return sys.stdout.isatty()


def cmd_snap(args: argparse.Namespace) -> int:
    roots = [r.strip() for r in args.roots.split(",")] if args.roots else list(DEFAULT_ROOTS)
    progress = None
    if not args.quiet and _is_interactive():
        def progress(done: int) -> None:  # noqa: F811 - closure for the walker
            print(f"  ... {done:,} files", flush=True)

    started = time.monotonic()
    snapshot = scan_roots(roots, depth_limit=args.depth, progress=progress)
    path = save(snapshot)
    removed = prune()
    elapsed = time.monotonic() - started

    print(f"Snapshot saved: {path}")
    print(
        f"  {len(snapshot.folders):,} folders tracked, "
        f"{snapshot.files_scanned:,} files scanned, {elapsed:.0f}s elapsed"
    )
    if removed:
        print(f"  pruned {len(removed)} old snapshot(s) (keeping {RETENTION})")
    print()
    for letter, drive in snapshot.drives.items():
        print(f"  {letter}: {_gb(drive.free_gb)} free / {_gb(drive.total_gb)} total")
    print()
    print("Top folders right now:")
    for folder in snapshot.folders[:5]:
        print(f"  {_gb(folder.bytes / _GiB)}  {folder.path}")
    return 0


def cmd_diff(args: argparse.Namespace) -> int:
    directory = Path(args.dir) if args.dir else SNAPSHOT_DIR
    snaps = list_snapshots(directory)
    if len(snaps) < 2:
        print(f"Need at least 2 snapshots to diff (found {len(snaps)}).")
        print("Run: seas-disk snap   (or wait for the weekly scheduled task), then re-run.")
        return 1

    newer = load(snaps[0])
    older = load(snaps[1])
    result = diff_snapshots(older, newer)

    print("DiskTrack diff")
    print(f"  from: {result.older.timestamp}")
    print(f"  to:   {result.newer.timestamp}   ({result.span_days:.1f} days apart)")
    print()
    print("--- Free space change (ground truth) ---")
    for change in result.free_space:
        print(
            f"{change.drive}: free {_gb(change.old_free_gb)} -> {_gb(change.new_free_gb)}"
            f"   ({change.delta_gb:+.2f} GB)"
        )
    print()
    print("--- Top GROWTH (nested folders each show their slice) ---")
    if not result.growth:
        print("(nothing grew beyond 10 MB)")
    for delta in result.growth:
        print(f"{_gb(delta.delta_bytes / _GiB)}  (now {_gb(delta.now_bytes / _GiB)})  {delta.path}")
    print()
    print("--- Top SHRINKAGE ---")
    if not result.shrinkage:
        print("(nothing shrank beyond 10 MB)")
    for delta in result.shrinkage:
        print(f"{_gb(delta.delta_bytes / _GiB)}  (now {_gb(delta.now_bytes / _GiB)})  {delta.path}")
    print()
    print("--- New large files (appeared in top-50 since previous snapshot) ---")
    if not result.new_big_files:
        print("(none)")
    for bf in result.new_big_files:
        print(f"  {bf.gb:7.2f} GB  {bf.date}  {bf.path}")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    directory = Path(args.dir) if args.dir else SNAPSHOT_DIR
    snaps = list_snapshots(directory)
    if not snaps:
        print(f"No snapshots in {directory}")
        return 1
    print(f"{len(snaps)} snapshot(s) in {directory} (newest first):")
    for path in snaps:
        snap = load(path)
        print(f"  {snap.timestamp}   {len(snap.folders):,} folders, {snap.files_scanned:,} files")
    return 0


def _gb(value: float) -> str:
    return f"{value:9.2f} GB"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="seas-disk",
        description="Disk usage snapshot tracker - see what grew, and when.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_snap = sub.add_parser("snap", help="take a snapshot of folder sizes")
    p_snap.add_argument(
        "-d", "--roots",
        help="comma-separated roots to scan (default: C:\\, D:\\)",
    )
    p_snap.add_argument(
        "--depth", type=int, default=DEFAULT_DEPTH_LIMIT,
        help="max path depth tracked (default: %(default)s)",
    )
    p_snap.add_argument("--quiet", action="store_true", help="no progress lines")

    p_diff = sub.add_parser("diff", help="compare the two newest snapshots")
    p_diff.add_argument("--dir", help=f"snapshot directory (default: {SNAPSHOT_DIR})")

    p_list = sub.add_parser("list", help="list stored snapshots")
    p_list.add_argument("--dir", help=f"snapshot directory (default: {SNAPSHOT_DIR})")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "snap":
        return cmd_snap(args)
    if args.command == "diff":
        return cmd_diff(args)
    return cmd_list(args)


if __name__ == "__main__":
    raise SystemExit(main())
