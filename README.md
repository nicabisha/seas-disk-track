# seas-disk-track

[![CI](https://github.com/seas-tools/seas-disk-track/actions/workflows/ci.yml/badge.svg)](https://github.com/seas-tools/seas-disk-track/actions/workflows/ci.yml)

Disk usage snapshot tracker with a minimal Qt GUI. Periodically records how
big every folder is, then answers **"what grew since last time?"** with exact
numbers instead of modified-date guesswork.

Part of the Seas tools family (audio / image / video / disk).

## Features

- Fast `os.scandir` walk (~1.5M files in about a minute on NVMe); junctions
  and symlinks are never followed, so no loops and no double counting
- Snapshots are compact JSON in `~\.disktrack\snapshots` - newest 13 kept
- **Schema-compatible with the PowerShell tracker** in `~\.disktrack`, so the
  existing history (and its weekly scheduled task) carries over untouched
- GUI (PySide6) and CLI sharing one core

## Install

### Download and run

No installer, no Python, no admin rights.

1. Download **`SeasDiskTrack-0.1.0-win64.zip`** from the
   [latest release](https://github.com/seas-tools/seas-disk-track/releases/latest).
2. Extract it anywhere, e.g. `D:\Tools\SeasDiskTrack`.
3. Run **`SeasDiskTrack.exe`**.

Keep the folder together - the `.exe` needs the `_internal` folder beside it.

### From source

Requires Python **3.11+**.

```powershell
git clone https://github.com/seas-tools/seas-disk-track.git
cd seas-disk-track
python -m pip install -e ".[dev]"
```

## Usage

```powershell
seas-disk-gui          # window: Snapshot now / pick From & To / Diff
seas-disk snap         # scan C:\ and D:\, write a snapshot (~1-6 min)
seas-disk diff         # newest two snapshots, as a change tree
seas-disk list         # show stored snapshots
seas-disk snap -d "D:\Projects"   # scan a custom root
```

### Comparing any two snapshots

```powershell
seas-disk diff --list                       # numbered menu of snapshots
seas-disk diff --from 1 --to 5              # by index (1 = newest)
seas-disk diff --from 2026-11-26 --to 1     # by date prefix
seas-disk diff --flat                       # legacy flat tables
```

### Reading the change tree

- Only **changed branches** appear; quiet folders are collapsed away.
- **Δ GB** is the whole subtree's change; **Own GB** subtracts children, so
  the folder's *own* content change is visible (this kills the nesting
  confusion: `AppData\Local` shows Δ +2 GB but Own +0.1 GB when npm-cache
  owns the growth).
- **Free space change** remains the ground truth for net movement.
- Drive-root "Own" includes pagefile/hiberfil wobble; folders tagged
  `(wobbles)` (Temp, recycle bins) drift by nature.
- A folder missing from the older snapshot shows its full size as Δ - that
  is brand-new data, not an increase of an old folder.
- **New large files** lists files that entered the top-50 (>100 MB) since the
  older snapshot.

## Snapshot schema

```json
{
  "timestamp": "2026-11-26 15:42:06",
  "filesScanned": 1457628,
  "drives": {"C": {"freeGB": 57.64, "totalGB": 242.29}},
  "folders": [{"path": "C:\\Users\\ABISHA\\AppData", "bytes": 59899396096, "files": 410254}],
  "bigFiles": [{"GB": 14.5, "Date": "2026-11-21", "Path": "C:\\pagefile.sys"}]
}
```

Folder entries cover every directory up to 6 path components deep (configurable
via `--depth`); deeper trees roll up into their nearest tracked ancestor.

## Notes

- Sizes are logical file sizes, not on-disk blocks; cloud placeholders count
  their full logical size even when not downloaded locally.
- `pagefile.sys` / `hiberfil.sys` fluctuate constantly - they are counted, but
  their wobble is not real growth.
