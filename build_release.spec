# -*- mode: python ; coding: utf-8 -*-
# PyInstaller onefile spec: builds a single standalone X100VI_Studio.exe in dist/
# with a mode launcher for Live View & Automation or Gallery & SD Import.
# Helper binaries (FujiBlePair.exe, FujiUsbMtp.exe, Interop DLLs) are embedded
# inside the .exe and unpacked automatically to sys._MEIPASS at runtime.

from PyInstaller.building.build_main import Analysis, PYZ, EXE

excludes = [
    "tkinter", "unittest", "test", "pydoc", "doctest", "pdb",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.Qt3DCore",
    "PySide6.Qt3DRender", "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
    "PySide6.QtCharts", "PySide6.QtDataVisualization", "PySide6.QtNetwork",
    "PySide6.QtSql", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtPdf",
    "PySide6.QtPositioning", "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtBluetooth",
    "PySide6.QtNfc", "PySide6.QtWebSockets", "PySide6.QtXml", "PySide6.QtSvg",
    "PySide6.QtDesigner", "PySide6.QtHelp", "PySide6.QtTest",
]

helper_binaries = [
    ("FujiBlePair.exe", "."),
    ("FujiUsbMtp.exe", "."),
    ("Interop.PortableDeviceApiLib.dll", "."),
    ("Interop.PortableDeviceTypesLib.dll", "."),
]

a = Analysis(
    ["x100vi_studio.py"],
    pathex=["."],
    binaries=helper_binaries,
    datas=[],
    hiddenimports=["x100vi_liveview", "x100vi_gallery", "recipe_studio", "automation", "updater"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
)

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="X100VI_Studio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
)
