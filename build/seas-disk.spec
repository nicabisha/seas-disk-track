# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Seas Disk Track (windowed, one folder).

Build with:
    python -m PyInstaller build\seas-disk.spec --noconfirm

Output lands in build\dist\SeasDiskTrack\.

The Qt plugins and DLLs are picked up by PyInstaller's PySide6 hooks; there
are no native binaries to bundle (unlike the audio tools, which ship fpcalc).
"""

from pathlib import Path

PROJECT = Path(SPECPATH).resolve().parent
SOURCE = PROJECT / "src"
NAME = "SeasDiskTrack"

analysis = Analysis(
    [str(SOURCE / "seas_disk" / "ui" / "app.py")],
    pathex=[str(SOURCE)],
    binaries=[],
    datas=[],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Only QtCore/QtGui/QtWidgets are used; the Qt WebEngine/Pdf/3D/Charts
    # modules are unused, and the scientific stack has no business here either.
    excludes=[
        "pandas",
        "scipy",
        "matplotlib",
        "IPython",
        "geopandas",
        "pytest",
        "setuptools",
        "pip",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebChannel",
        "PySide6.QtPdf",
        "PySide6.QtPdfWidgets",
        "PySide6.Qt3DCore",
        "PySide6.Qt3DRender",
        "PySide6.QtCharts",
        "PySide6.QtDataVisualization",
    ],
    noarchive=False,
)

pyz = PYZ(analysis.pure)

exe = EXE(
    pyz,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name=NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)

collect = COLLECT(
    exe,
    analysis.binaries,
    analysis.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=NAME,
)
