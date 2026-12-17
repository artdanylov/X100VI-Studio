"""Zero-dependency GitHub Releases Auto-Updater for X100VI Studio.

Checks `https://api.github.com/repos/artdanylov/X100VI-Studio/releases/latest`
asynchronously in the background, notifies the user when a newer release tag is
available, downloads `X100VI_Studio_win64.zip`, and applies an in-place update
while preserving user settings (`x100vi_remote.ini`, `x100vi_macros.json`).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

APP_VERSION = "1.0.2"
GITHUB_REPO = "artdanylov/X100VI-Studio"
RELEASES_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RELEASES_PAGE_URL = f"https://github.com/{GITHUB_REPO}/releases"
RELEASE_ASSET_NAME = "X100VI_Studio_win64.zip"

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_USER_AGENT = f"X100VI-Studio/{APP_VERSION} (+https://github.com/{GITHUB_REPO})"


@dataclass
class ReleaseInfo:
    version: str
    tag: str
    name: str
    notes: str
    html_url: str
    asset_url: str
    asset_name: str
    asset_size: int = 0


def parse_version(tag: str) -> tuple[int, ...]:
    """Convert 'v1.2.3' or '1.2.3-beta' into a comparable integer tuple (1, 2, 3)."""
    nums = re.findall(r"\d+", tag.strip())
    return tuple(int(n) for n in nums[:4]) if nums else (0,)


def is_newer_version(remote_tag: str, current_version: str = APP_VERSION) -> bool:
    r = parse_version(remote_tag)
    c = parse_version(current_version)
    n = max(len(r), len(c))
    r_pad = r + (0,) * (n - len(r))
    c_pad = c + (0,) * (n - len(c))
    return r_pad > c_pad


def fetch_latest_release(timeout: float = 6.0) -> ReleaseInfo | None:
    """Query GitHub Releases API for the latest published release. Returns None if unavailable."""
    req = urllib.request.Request(
        RELEASES_API_URL,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": _USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, json.JSONDecodeError):
        return None

    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        return None
    version = tag.lstrip("vV")
    html_url = str(data.get("html_url") or RELEASES_PAGE_URL)
    notes = str(data.get("body") or "").strip()
    name = str(data.get("name") or tag).strip()

    asset_url = ""
    asset_name = ""
    asset_size = 0
    assets = data.get("assets") or []
    for a in assets:
        aname = str(a.get("name") or "")
        if aname.lower() == RELEASE_ASSET_NAME.lower() or aname.lower().endswith(".zip"):
            asset_url = str(a.get("browser_download_url") or "")
            asset_name = aname
            asset_size = int(a.get("size") or 0)
            if aname.lower() == RELEASE_ASSET_NAME.lower():
                break

    return ReleaseInfo(
        version=version,
        tag=tag,
        name=name,
        notes=notes,
        html_url=html_url,
        asset_url=asset_url,
        asset_name=asset_name,
        asset_size=asset_size,
    )


class UpdateCheckThread(QtCore.QThread):
    """Background check against GitHub Releases API (never blocks UI)."""

    update_available = QtCore.Signal(object)  # ReleaseInfo
    up_to_date = QtCore.Signal(str)  # current version
    check_failed = QtCore.Signal(str)

    def __init__(self, manual: bool = False) -> None:
        super().__init__()
        self.manual = manual

    def run(self) -> None:
        info = fetch_latest_release(timeout=8.0 if self.manual else 5.0)
        if info is None:
            if self.manual:
                self.check_failed.emit("Could not reach GitHub Releases (check internet connection).")
            return
        if is_newer_version(info.tag, APP_VERSION):
            self.update_available.emit(info)
        elif self.manual:
            self.up_to_date.emit(APP_VERSION)


class UpdateDownloadThread(QtCore.QThread):
    """Streams the release zip into %TEMP% with progress updates."""

    progress_signal = QtCore.Signal(int, int)  # done_bytes, total_bytes
    done_signal = QtCore.Signal(str, str)  # zip_path, error

    def __init__(self, info: ReleaseInfo) -> None:
        super().__init__()
        self.info = info
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:
        if not self.info.asset_url:
            self.done_signal.emit("", "Release has no downloadable .zip asset.")
            return
        out_dir = Path(tempfile.gettempdir()) / "x100vi_studio_update"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_zip = out_dir / (self.info.asset_name or RELEASE_ASSET_NAME)
        req = urllib.request.Request(self.info.asset_url, headers={"User-Agent": _USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=30.0) as resp, out_zip.open("wb") as fp:
                total = int(resp.headers.get("Content-Length") or self.info.asset_size or 0)
                done = 0
                while not self._cancel:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    fp.write(chunk)
                    done += len(chunk)
                    self.progress_signal.emit(done, total)
            if self._cancel:
                try:
                    out_zip.unlink(missing_ok=True)
                except OSError:
                    pass
                self.done_signal.emit("", "Cancelled.")
                return
            self.done_signal.emit(str(out_zip), "")
        except Exception as exc:
            self.done_signal.emit("", str(exc) or exc.__class__.__name__)


def launch_windows_zip_updater(zip_path: Path, app_dir: Path, relaunch_exe: Path) -> None:
    """Spawn a detached Windows helper batch script to extract `zip_path` into `app_dir` and relaunch.

    Preserves user settings (`x100vi_remote.ini`, `x100vi_macros.json`) and `downloads/` folder.
    """
    tmp = Path(tempfile.gettempdir()) / "x100vi_studio_update"
    stage = tmp / "stage"
    bat = tmp / "apply_update.bat"
    pid = os.getpid()
    script = f"""@echo off
setlocal
echo Updating X100VI Studio...
:waitloop
tasklist /FI "PID eq {pid}" 2>NUL | find /I "{pid}" >NUL
if "%ERRORLEVEL%"=="0" (
    timeout /t 1 /nobreak >NUL
    goto waitloop
)
timeout /t 1 /nobreak >NUL
if exist "{stage}" rmdir /s /q "{stage}"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath '{zip_path}' -DestinationPath '{stage}' -Force"
set "SRC={stage}"
if exist "{stage}\\X100VI_Studio" set "SRC={stage}\\X100VI_Studio"
robocopy "%SRC%" "{app_dir}" /E /IS /IT /XF "x100vi_remote.ini" "x100vi_macros.json" /XD "downloads" "logs" >NUL
start "" "{relaunch_exe}"
rmdir /s /q "{stage}" >NUL 2>&1
del /q "{zip_path}" >NUL 2>&1
del /q "%~f0" >NUL 2>&1
"""
    bat.write_text(script, encoding="utf-8")
    subprocess.Popen(
        ["cmd.exe", "/c", str(bat)],
        creationflags=_NO_WINDOW | getattr(subprocess, "DETACHED_PROCESS", 0),
        close_fds=True,
    )


class UpdateDialog(QtWidgets.QDialog):
    """Clean dialog displaying release notes and handling one-click download & install."""

    def __init__(self, info: ReleaseInfo, app_dir: Path, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.info = info
        self.app_dir = app_dir
        self._dl: UpdateDownloadThread | None = None
        self.setWindowTitle(f"X100VI Studio — Update {info.tag}")
        self.resize(520, 380)
        try:
            from ui_widgets import apply_dark_titlebar

            apply_dark_titlebar(self)
        except Exception:
            pass

        lay = QtWidgets.QVBoxLayout(self)
        lay.setSpacing(10)
        hdr = QtWidgets.QLabel(f"<b>New version available: {info.tag}</b>  (current: v{APP_VERSION})")
        lay.addWidget(hdr)

        notes = QtWidgets.QPlainTextEdit()
        notes.setReadOnly(True)
        notes.setPlainText(info.notes or f"Release {info.name}\n\n{info.html_url}")
        lay.addWidget(notes, 1)

        self.prog = QtWidgets.QProgressBar()
        self.prog.setVisible(False)
        lay.addWidget(self.prog)

        self.lbl_status = QtWidgets.QLabel("")
        self.lbl_status.setObjectName("muted")
        lay.addWidget(self.lbl_status)

        is_frozen = bool(getattr(sys, "frozen", False))
        btns = QtWidgets.QHBoxLayout()
        self.btn_web = QtWidgets.QPushButton("Open on GitHub")
        self.btn_web.clicked.connect(lambda: QtGui.QDesktopServices.openUrl(QtCore.QUrl(info.html_url)))
        self.btn_install = QtWidgets.QPushButton("Download && Update" if is_frozen else "Download Release")
        self.btn_install.setObjectName("primary")
        self.btn_install.setEnabled(bool(info.asset_url))
        self.btn_install.clicked.connect(self._start_download)
        self.btn_close = QtWidgets.QPushButton("Later")
        self.btn_close.clicked.connect(self.reject)
        btns.addWidget(self.btn_web)
        btns.addStretch(1)
        btns.addWidget(self.btn_close)
        btns.addWidget(self.btn_install)
        lay.addLayout(btns)

    def _start_download(self) -> None:
        if self._dl and self._dl.isRunning():
            return
        self.btn_install.setEnabled(False)
        self.prog.setVisible(True)
        self.prog.setRange(0, 0)
        self.lbl_status.setText(f"Downloading {self.info.asset_name or RELEASE_ASSET_NAME}…")
        self._dl = UpdateDownloadThread(self.info)
        self._dl.progress_signal.connect(self._on_progress)
        self._dl.done_signal.connect(self._on_done)
        self._dl.start()

    def _on_progress(self, done: int, total: int) -> None:
        if total > 0:
            self.prog.setRange(0, total)
            self.prog.setValue(done)
            self.lbl_status.setText(f"Downloading… {done / (1024 * 1024):.1f} / {total / (1024 * 1024):.1f} MB")
        else:
            self.lbl_status.setText(f"Downloading… {done / (1024 * 1024):.1f} MB")

    def _on_done(self, zip_path: str, err: str) -> None:
        if err:
            self.lbl_status.setText(f"Download failed: {err}")
            self.btn_install.setEnabled(True)
            self.prog.setVisible(False)
            return
        zp = Path(zip_path)
        if getattr(sys, "frozen", False):
            self.lbl_status.setText("Applying update and restarting…")
            launch_windows_zip_updater(zp, self.app_dir, Path(sys.executable).resolve())
            QtWidgets.QApplication.quit()
        else:
            self.lbl_status.setText(f"Saved to: {zp} (running from source — extract manually or git pull)")
            self.btn_install.setEnabled(True)
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(zp.parent)))
