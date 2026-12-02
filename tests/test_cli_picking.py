"""Tests for snapshot pair selection (--from/--to specs)."""

from __future__ import annotations

import pytest

from seas_disk.cli import _resolve_spec


@pytest.fixture()
def snaps(tmp_path):
    names = [
        "snap-20261129-163350.json",
        "snap-20261128-130238.json",
        "snap-20261126-154206.json",
    ]
    for name in names:
        (tmp_path / name).write_text("{}", encoding="utf-8")
    # newest first, exactly like store.list_snapshots
    return sorted(tmp_path.glob("snap-*.json"), reverse=True)


def test_index_one_is_newest(snaps):
    assert _resolve_spec("1", snaps, "--from") == 1


def test_index_maps_newest_first(snaps):
    assert _resolve_spec("2", snaps, "--to") == 2
    assert _resolve_spec("3", snaps, "--to") == 3


def test_date_prefix_with_dashes(snaps):
    assert _resolve_spec("2026-11-26", snaps, "--from") == 3
    assert _resolve_spec("2026-11-28", snaps, "--from") == 2


def test_date_prefix_compact(snaps):
    assert _resolve_spec("20261129", snaps, "--from") == 1


def test_ambiguous_prefix_takes_newest(snaps):
    # '2026' matches all three; newest wins
    assert _resolve_spec("2026", snaps, "--from") == 1


def test_out_of_range_index(snaps):
    with pytest.raises(ValueError, match="out of range"):
        _resolve_spec("9", snaps, "--from")
    with pytest.raises(ValueError, match="out of range"):
        _resolve_spec("0", snaps, "--to")


def test_garbage_spec(snaps):
    with pytest.raises(ValueError, match="neither an index nor a date prefix"):
        _resolve_spec("abc", snaps, "--from")


def test_no_match(snaps):
    with pytest.raises(ValueError, match="no snapshot matches"):
        _resolve_spec("2025-01-01", snaps, "--from")
