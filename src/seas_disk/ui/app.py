"""Seas Disk Track main window (PySide6).

Same architecture as the other Seas tools: long work runs on a :class:`QThread`
and talks to the UI exclusively through Qt signals, so no widget is ever
touched off the main thread. Results are shown as an expandable change tree -
only changed branches, with per-folder own-content attribution.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from seas_disk import __version__
from seas_disk.core import diff as diff_engine
from seas_disk.core import store
from seas_disk.core.diff import DiffResult, TreeNode
from seas_disk.core.scanner import DEFAULT_DEPTH_LIMIT, DEFAULT_ROOTS, Snapshot, scan_roots

APP_TITLE = f"Seas Disk Track {__version__}"

# Semantic accent colours, tuned to match the other Seas tools.
_GROWTH = QColor("#b3261e")  # red: eating space
_SHRINK = QColor("#1b6b35")  # green: freeing space
_INFO = QColor("#5a6b7d")    # muted: informational rows

_GiB = 2**30
_WOBBLE_SUFFIXES = ("\\temp", "\\$recycle.bin", "\\recycle.bin")


class SnapshotWorker(QThread):
    """Scans the roots and persists a snapshot, off the UI thread."""

    progress = Signal(int)
    finished_ok = Signal(dict)  # {"snapshot": Snapshot, "path": Path}
    failed = Signal(str)

    def __init__(self, roots: list[str], depth_limit: int = DEFAULT_DEPTH_LIMIT,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._roots = roots
        self._depth_limit = depth_limit

    def run(self) -> None:
        try:
            snapshot = scan_roots(self._roots, self._depth_limit,
                                  progress=self.progress.emit)
            path = store.save(snapshot)
            store.prune()
            self.finished_ok.emit({"snapshot": snapshot, "path": path})
        except Exception as exc:  # surface anything on the UI thread
            self.failed.emit(str(exc))


class DiffWorker(QThread):
    """Compares two chosen snapshots (1-based indexes, newest first)."""

    finished_ok = Signal(object)  # DiffResult
    failed = Signal(str)

    def __init__(self, older_index: int, newer_index: int,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._older_index = older_index
        self._newer_index = newer_index

    def run(self) -> None:
        try:
            snaps = store.list_snapshots()
            if len(snaps) < 2:
                self.failed.emit(
                    f"Need at least 2 snapshots (found {len(snaps)}).\n"
                    "Take another snapshot first - the weekly scheduled task does this too."
                )
                return
            for idx in (self._older_index, self._newer_index):
                if not 1 <= idx <= len(snaps):
                    self.failed.emit("Snapshot selection is out of range - refresh and try again.")
                    return
            older = store.load(snaps[self._older_index - 1])
            newer = store.load(snaps[self._newer_index - 1])
            if older.timestamp == newer.timestamp:
                self.failed.emit("Those are the same snapshot - pick two different ones.")
                return
            self.finished_ok.emit(diff_engine.diff_snapshots(older, newer))
        except Exception as exc:
            self.failed.emit(str(exc))


def _stamp_label(path: Path) -> str:
    """'snap-20261129-163350.json' -> '2026-11-29 16:33'."""
    digits = "".join(ch for ch in path.stem if ch.isdigit())
    if len(digits) >= 12:
        return f"{digits[0:4]}-{digits[4:6]}-{digits[6:8]}  {digits[8:10]}:{digits[10:12]}"
    return path.stem


def _is_wobble(path: str) -> bool:
    low = path.lower().rstrip("\\/")
    return any(low.endswith(suffix) for suffix in _WOBBLE_SUFFIXES)


def _relative(path: str) -> str:
    trimmed = path.rstrip("\\/")
    idx = max(trimmed.rfind("\\"), trimmed.rfind("/"))
    return trimmed[idx + 1:] if idx > 0 else path


class MainWindow(QMainWindow):
    """One window: snapshot, pick two points in time, see the change tree."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        self._worker: QThread | None = None

        central = QWidget(self)
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)

        controls = QHBoxLayout()
        self.roots_edit = QLineEdit(", ".join(DEFAULT_ROOTS))
        self.roots_edit.setToolTip("Comma-separated roots scanned on every snapshot")
        self.snap_button = QPushButton("Snapshot now")
        controls.addWidget(QLabel("Roots:"))
        controls.addWidget(self.roots_edit, stretch=1)
        controls.addWidget(self.snap_button)
        layout.addLayout(controls)

        compare = QHBoxLayout()
        self.from_box = QComboBox()
        self.to_box = QComboBox()
        self.diff_button = QPushButton("Diff")
        compare.addWidget(QLabel("From:"))
        compare.addWidget(self.from_box, stretch=1)
        compare.addWidget(QLabel("To:"))
        compare.addWidget(self.to_box, stretch=1)
        compare.addWidget(self.diff_button)
        layout.addLayout(compare)

        self.status = QLabel("Ready.")
        layout.addWidget(self.status)

        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setVisible(False)
        layout.addWidget(self.progress)

        self.free_label = QLabel("")
        self.free_label.setWordWrap(True)
        layout.addWidget(self.free_label)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels(["Folder", "\u0394 GB", "Own GB", "Now GB"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        layout.addWidget(self.tree, stretch=1)

        self.snap_button.clicked.connect(self._take_snapshot)
        self.diff_button.clicked.connect(self._run_diff)
        self._refresh_picks()

    # ---- snapshot pickers --------------------------------------------------
    def _refresh_picks(self) -> None:
        snaps = store.list_snapshots()
        self.from_box.clear()
        self.to_box.clear()
        for i, path in enumerate(snaps, start=1):
            label = f"{i}.  {_stamp_label(path)}"
            self.from_box.addItem(label, i)
            self.to_box.addItem(label, i)
        if self.to_box.count() >= 1:
            self.to_box.setCurrentIndex(0)  # newest
        if self.from_box.count() >= 2:
            self.from_box.setCurrentIndex(1)  # second newest

    # ---- actions -----------------------------------------------------------
    def _take_snapshot(self) -> None:
        if self._worker is not None:
            return
        roots = [r.strip() for r in self.roots_edit.text().split(",") if r.strip()]
        if not roots:
            QMessageBox.warning(self, APP_TITLE, "No roots to scan.")
            return
        self._set_busy(True, f"Scanning {', '.join(roots)} ...")
        self._worker = SnapshotWorker(roots, parent=self)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_ok.connect(self._on_snapshot_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    def _run_diff(self) -> None:
        if self._worker is not None:
            return
        from_idx, to_idx = self.from_box.currentData(), self.to_box.currentData()
        if from_idx is None or to_idx is None:
            QMessageBox.information(
                self, APP_TITLE,
                "Need at least 2 snapshots.\nTake another snapshot first - "
                "the weekly scheduled task does this too."
            )
            return
        if from_idx == to_idx:
            QMessageBox.information(self, APP_TITLE, "Pick two different snapshots.")
            return
        self._set_busy(True, f"Comparing snapshot #{to_idx} against #{from_idx} ...")
        self._worker = DiffWorker(int(from_idx), int(to_idx), parent=self)
        self._worker.finished_ok.connect(self._on_diff_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.start()

    # ---- worker callbacks --------------------------------------------------
    def _on_progress(self, files: int) -> None:
        self.status.setText(f"Scanning ... {files:,} files")

    def _on_snapshot_done(self, payload: dict) -> None:
        snapshot: Snapshot = payload["snapshot"]
        path: Path = payload["path"]
        self._set_busy(False)
        self._refresh_picks()
        self.status.setText(
            f"Snapshot saved: {path.name}  "
            f"({len(snapshot.folders):,} folders, {snapshot.files_scanned:,} files)"
        )
        self._worker = None

    def _on_diff_done(self, result: DiffResult) -> None:
        self._set_busy(False)
        self._worker = None
        self.status.setText(
            f"Compared {result.older.timestamp} \u2192 {result.newer.timestamp}  "
            f"({result.span_days:.1f} days apart)"
        )
        self.free_label.setText("\n".join(
            f"{change.drive}: free {change.old_free_gb:,.2f} GB \u2192 "
            f"{change.new_free_gb:,.2f} GB  ({change.delta_gb:+.2f} GB)"
            for change in result.free_space
        ) or "No drive info in these snapshots.")

        self.tree.clear()
        for root_node in diff_engine.build_tree(result.older, result.newer):
            self._add_node(None, root_node, is_root=True)
        if result.new_big_files:
            header = QTreeWidgetItem(["\u2605 new large files (>100 MB)", "", "", ""])
            header.setForeground(0, QBrush(_INFO))
            self.tree.addTopLevelItem(header)
            for bf in result.new_big_files:
                item = QTreeWidgetItem([f"     {bf.date}   {bf.path}", f"{bf.gb:,.2f}", "", f"{bf.gb:,.2f}"])
                item.setForeground(0, QBrush(_INFO))
                header.addChild(item)
            header.setExpanded(True)
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            top.setExpanded(True)
            for j in range(top.childCount()):
                top.child(j).setExpanded(True)

    def _add_node(self, parent_item: QTreeWidgetItem | None,
                  node: TreeNode, is_root: bool = False) -> None:
        label = node.path if is_root else _relative(node.path)
        if _is_wobble(node.path):
            label += "   (wobbles)"
        color = _GROWTH if node.delta_bytes > 0 else (_SHRINK if node.delta_bytes < 0 else _INFO)
        item = QTreeWidgetItem([
            label,
            f"{node.delta_bytes / _GiB:+,.2f}",
            f"{node.own_bytes / _GiB:+,.2f}",
            f"{node.now_bytes / _GiB:,.2f}",
        ])
        item.setForeground(0, QBrush(color))
        item.setForeground(1, QBrush(color))
        if is_root:
            item.setToolTip(0, "'Own' = \u0394 minus children; the drive-root own "
                               "includes pagefile/hiberfil wobble")
        if parent_item is None:
            self.tree.addTopLevelItem(item)
        else:
            parent_item.addChild(item)
        for child in node.children:
            self._add_node(item, child)

    def _on_failed(self, message: str) -> None:
        self._set_busy(False)
        self._worker = None
        self.status.setText("Failed.")
        QMessageBox.warning(self, APP_TITLE, message)

    # ---- helpers -----------------------------------------------------------
    def _set_busy(self, busy: bool, message: str | None = None) -> None:
        self.snap_button.setEnabled(not busy)
        self.diff_button.setEnabled(not busy)
        self.roots_edit.setEnabled(not busy)
        self.from_box.setEnabled(not busy)
        self.to_box.setEnabled(not busy)
        self.progress.setVisible(busy)
        if busy:
            self.progress.setRange(0, 0)  # busy indicator: scan total unknown
        else:
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
        if message:
            self.status.setText(message)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt naming convention
        if self._worker is not None and self._worker.isRunning():
            self._worker.wait(1500)
        super().closeEvent(event)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("seas-disk-track")
    window = MainWindow()
    window.resize(1000, 600)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
