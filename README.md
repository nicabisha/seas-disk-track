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
seas-disk-gui          # window: Snapshot now / Diff latest
seas-disk snap         # scan C:\ and D:\, write a snapshot (~1-6 min)
seas-disk diff         # compare the two newest snapshots
seas-disk list         # show stored snapshots
seas-disk snap -d "D:\Projects"   # scan a custom root
```

### Reading the diff

- **Free space change** is the ground truth for net movement.
- **Growth entries nest**: if `AppData\Local\npm-cache` grew 2 GB, then
  `AppData\Local` and `AppData` each show that 2 GB too - read the table
  top-down, the most specific entry explains the totals above it.
- **New large files** lists files that entered the top-50 (>100 MB) since the
  previous snapshot.
- A folder that did not exist (or sat beyond the previous snapshot's depth
  limit) shows its full current size as growth - entries where the delta
  equals "Now GB" are usually brand-new data rather than an increase in an
  old folder. Compare against free-space change for ground truth.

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
