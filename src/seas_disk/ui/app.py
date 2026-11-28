"""Seas Disk Track main window (PySide6).

Same architecture as the other Seas tools: long work runs on a :class:`QThread`
and talks to the UI exclusively through Qt signals, so no widget is ever
touched off the main thread. The window is deliberately minimal - two actions
(snapshot, diff), a busy indicator while scanning, and one results table.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from seas_disk import __version__
from seas_disk.core import diff as diff_engine
from seas_disk.core import store
from seas_disk.core.diff import DiffResult
from seas_disk.core.scanner import DEFAULT_DEPTH_LIMIT, DEFAULT_ROOTS, Snapshot, scan_roots

APP_TITLE = f"Seas Disk Track {__version__}"

# Semantic accent colours, tuned to match the other Seas tools.
_GROWTH = QColor("#b3261e")  # red: eating space
_SHRINK = QColor("#1b6b35")  # green: freeing space
_INFO = QColor("#5a6b7d")    # muted: informational rows

_GiB = 2**30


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
    """Compares the two newest snapshots, off the UI thread."""

    finished_ok = Signal(object)  # DiffResult
    failed = Signal(str)

    def run(self) -> None:
        try:
            snaps = store.list_snapshots()
            if len(snaps) < 2:
                self.failed.emit(
                    f"Need at least 2 snapshots (found {len(snaps)}).\n"
                    "Take another snapshot first - the weekly scheduled task does this too."
                )
                return
            older = store.load(snaps[1])
            newer = store.load(snaps[0])
            self.finished_ok.emit(diff_engine.diff_snapshots(older, newer))
        except Exception as exc:
            self.failed.emit(str(exc))


class MainWindow(QMainWindow):
    """One window: snapshot, diff, results table."""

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
        self.diff_button = QPushButton("Diff latest")
        controls.addWidget(QLabel("Roots:"))
        controls.addWidget(self.roots_edit, stretch=1)
        controls.addWidget(self.snap_button)
        controls.addWidget(self.diff_button)
        layout.addLayout(controls)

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

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Change", "\u0394 GB", "Now GB", "Path"])
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, stretch=1)

        self.snap_button.clicked.connect(self._take_snapshot)
        self.diff_button.clicked.connect(self._run_diff)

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
        if len(store.list_snapshots()) < 2:
            QMessageBox.information(
                self, APP_TITLE,
                "Need at least 2 snapshots.\nTake another snapshot first - "
                "the weekly scheduled task does this too."
            )
            return
        self._set_busy(True, "Comparing the two newest snapshots ...")
        self._worker = DiffWorker(parent=self)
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
        ready = "  -  ready to diff" if len(store.list_snapshots()) >= 2 else ""
        self.status.setText(
            f"Snapshot saved: {path.name}  "
            f"({len(snapshot.folders):,} folders, {snapshot.files_scanned:,} files){ready}"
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

        rows: list[tuple[str, float | None, float | None, str, QColor]] = []
        for delta in result.growth:
            rows.append(("\u25b2 growth", delta.delta_bytes / _GiB,
                         delta.now_bytes / _GiB, delta.path, _GROWTH))
        for delta in result.shrinkage:
            rows.append(("\u25bc shrink", delta.delta_bytes / _GiB,
                         delta.now_bytes / _GiB, delta.path, _SHRINK))
        for bf in result.new_big_files:
            rows.append(("\u2605 new big file", None, bf.gb,
                         f"{bf.date}  {bf.path}", _INFO))

        self.table.setRowCount(len(rows))
        for row, (kind, delta, now, path, color) in enumerate(rows):
            kind_item = QTableWidgetItem(kind)
            kind_item.setForeground(QBrush(color))
            self.table.setItem(row, 0, kind_item)
            self.table.setItem(row, 1, QTableWidgetItem("" if delta is None else f"{delta:,.2f}"))
            self.table.setItem(row, 2, QTableWidgetItem("" if now is None else f"{now:,.2f}"))
            self.table.setItem(row, 3, QTableWidgetItem(path))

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
