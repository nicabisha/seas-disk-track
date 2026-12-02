"""Command line entry point: ``seas-disk <command>``."""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from seas_disk import __version__
from seas_disk.core.diff import build_tree, diff_snapshots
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

#: Folder suffixes that drift by nature - tagged, never hidden.
WOBBLE_SUFFIXES = ("\\temp", "\\$recycle.bin", "\\recycle.bin")


def _is_wobble(path: str) -> bool:
    low = path.lower().rstrip("\\/")
    return any(low.endswith(suffix) for suffix in WOBBLE_SUFFIXES)


def _relative_name(path: str) -> str:
    trimmed = path.rstrip("\\/")
    idx = max(trimmed.rfind("\\"), trimmed.rfind("/"))
    return trimmed[idx + 1:] if idx > 0 else path


def _signed_gb(n_bytes: int) -> str:
    return f"{n_bytes / _GiB:+.2f} GB"


def _gb(value: float) -> str:
    return f"{value:9.2f} GB"


def _resolve_spec(spec: str, snaps: list[Path], label: str) -> int:
    """Translate an index ('1' = newest) or date prefix into a 1-based index.

    Date prefixes match the snapshot filename stamp, e.g. '2026-11-26' or
    '20261126'. The first (newest) match wins when a prefix is ambiguous.
    """
    s = spec.strip()
    if s.isdigit() and len(s) <= 2:
        idx = int(s)
        if not 1 <= idx <= len(snaps):
            raise ValueError(
                f"{label} index {idx} is out of range - {len(snaps)} snapshot(s) "
                "exist (run 'seas-disk diff --list')"
            )
        return idx
    digits = "".join(ch for ch in s if ch.isdigit())
    if not digits:
        raise ValueError(f"{label} '{spec}' is neither an index nor a date prefix")
    for i, path in enumerate(snaps, start=1):
        stamp = "".join(ch for ch in path.stem if ch.isdigit())
        if stamp.startswith(digits):
            return i
    raise ValueError(f"no snapshot matches {label} '{spec}' (run 'seas-disk diff --list')")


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

    if args.list:
        if not snaps:
            print(f"No snapshots in {directory}")
            return 1
        print(f"{len(snaps)} snapshot(s) in {directory} (newest first):")
        for i, path in enumerate(snaps, start=1):
            snap = load(path)
            print(f"  {i}.  {snap.timestamp}   {len(snap.folders):,} folders, {snap.files_scanned:,} files")
        return 0

    if (args.from_spec is None) != (args.to_spec is None):
        print("error: give both --from and --to (or neither for the newest pair)")
        return 1
    if len(snaps) < 2:
        print(f"Need at least 2 snapshots to diff (found {len(snaps)}).")
        print("Run: seas-disk snap   (or wait for the weekly scheduled task), then re-run.")
        return 1

    try:
        from_idx = _resolve_spec(args.from_spec, snaps, "--from") if args.from_spec else 2
        to_idx = _resolve_spec(args.to_spec, snaps, "--to") if args.to_spec else 1
    except ValueError as exc:
        print(f"error: {exc}")
        return 1
    if from_idx == to_idx:
        print("error: --from and --to point at the same snapshot (see --list)")
        return 1

    older = load(snaps[from_idx - 1])
    newer = load(snaps[to_idx - 1])
    result = diff_snapshots(older, newer)

    print("DiskTrack diff")
    print(f"  from [{from_idx}]: {older.timestamp}")
    print(f"  to   [{to_idx}]: {newer.timestamp}   ({result.span_days:.1f} days apart)")
    print()
    print("--- Free space change (ground truth) ---")
    for change in result.free_space:
        print(
            f"{change.drive}: free {_gb(change.old_free_gb)} -> {_gb(change.new_free_gb)}"
            f"   ({change.delta_gb:+.2f} GB)"
        )
    print()

    if args.flat:
        _print_flat(result)
    else:
        _print_tree(result)
    _print_big_files(result)
    return 0


def _print_tree(result) -> None:
    print("--- Change tree (changed branches only; 'own' excludes children) ---")
    roots = build_tree(result.older, result.newer)
    if not roots:
        print("(nothing changed beyond 10 MB)")
        return
    for root in roots:
        _print_node(root, root.path)
    print()
    print("Drive-root 'own' includes pagefile/hiberfil wobble; folders tagged (wobbles) drift by nature.")


def _print_node(node, relative: str, prefix: str = "", connector: str = "") -> None:
    """`prefix` carries ancestors' extensions; `connector` is this node's branch."""
    tag = "  (wobbles)" if _is_wobble(node.path) else ""
    print(
        f"{prefix}{connector}{relative}  {_signed_gb(node.delta_bytes)}  "
        f"(own {_signed_gb(node.own_bytes)}){tag}"
    )
    for i, child in enumerate(node.children):
        last = i == len(node.children) - 1
        child_connector = "\u2514\u2500 " if last else "\u251c\u2500 "
        extension = "   " if last else "\u2502  "
        _print_node(child, _relative_name(child.path), prefix + extension, child_connector)


def _print_flat(result) -> None:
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


def _print_big_files(result) -> None:
    print("--- New large files (appeared in top-50 since previous snapshot) ---")
    if not result.new_big_files:
        print("(none)")
    for bf in result.new_big_files:
        print(f"  {bf.gb:7.2f} GB  {bf.date}  {bf.path}")


def cmd_list(args: argparse.Namespace) -> int:
    directory = Path(args.dir) if args.dir else SNAPSHOT_DIR
    snaps = list_snapshots(directory)
    if not snaps:
        print(f"No snapshots in {directory}")
        return 1
    print(f"{len(snaps)} snapshot(s) in {directory} (newest first):")
    for i, path in enumerate(snaps, start=1):
        snap = load(path)
        print(f"  {i}.  {snap.timestamp}   {len(snap.folders):,} folders, {snap.files_scanned:,} files")
    return 0


def _is_interactive() -> bool:
    return sys.stdout.isatty()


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

    p_diff = sub.add_parser("diff", help="compare two snapshots")
    p_diff.add_argument(
        "--from", dest="from_spec",
        help="older snapshot: index (1 = newest) or date prefix, e.g. 2026-11-26",
    )
    p_diff.add_argument(
        "--to", dest="to_spec",
        help="newer snapshot: index or date prefix (default: newest)",
    )
    p_diff.add_argument("--list", action="store_true", help="list snapshots and exit")
    p_diff.add_argument(
        "--flat", action="store_true",
        help="legacy flat tables instead of the change tree",
    )
    p_diff.add_argument("--dir", help=f"snapshot directory (default: {SNAPSHOT_DIR})")

    p_list = sub.add_parser("list", help="list stored snapshots")
    p_list.add_argument("--dir", help=f"snapshot directory (default: {SNAPSHOT_DIR})")
    return parser


def _force_utf8_stdout() -> None:
    """Box-drawing characters need UTF-8; consoles often default to cp1252."""
    if sys.stdout is None:  # pythonw: no stdout at all
        return
    try:
        if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError, ValueError):
        pass


def main(argv: Sequence[str] | None = None) -> int:
    _force_utf8_stdout()
    args = build_parser().parse_args(argv)
    if args.command == "snap":
        return cmd_snap(args)
    if args.command == "diff":
        return cmd_diff(args)
    return cmd_list(args)


if __name__ == "__main__":
    raise SystemExit(main())
