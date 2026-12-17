"""Shared base window, connection pipeline, settings, and log tab for X100VI apps."""

from __future__ import annotations

import faulthandler
import json
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from PySide6 import QtCore, QtGui, QtWidgets

import fuji_fp1
import updater
import wifi_utils
from fuji_ptpip import FUJI_CMD_PORT, PROP_NAMES, FujiPtpIpClient, format_battery, format_prop
from ui_widgets import (
    ACCENT,
    ACCENT_LIGHT,
    BG_CARD_ALT,
    ERR,
    FG_MUTED,
    OK,
    STYLESHEET,
    Card,
    SegmentedBar,
    StatusChip,
    ToggleSwitch,
    apply_dark_titlebar,
)
from workers import BleDaemonThread, TaskWorker, WifiConnectWorker

APP_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
IS_DEV = not getattr(sys, "frozen", False)
DEV_LOG_DIR = APP_DIR / "logs"
BLE_EXE = (BUNDLE_DIR / "FujiBlePair.exe") if (BUNDLE_DIR / "FujiBlePair.exe").exists() else (APP_DIR / "FujiBlePair.exe")
USB_EXE = (BUNDLE_DIR / "FujiUsbMtp.exe") if (BUNDLE_DIR / "FujiUsbMtp.exe").exists() else (APP_DIR / "FujiUsbMtp.exe")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SETTINGS_FILE = APP_DIR / "x100vi_remote.ini"
DEFAULT_DOWNLOADS = APP_DIR / "downloads"
NO_AUTO = "--no-auto" in sys.argv
DEFAULT_CLIENT_NAME = (socket.gethostname() or "X100VI-PC")[:24]


def hbox(*widgets: QtWidgets.QWidget | int | None, spacing: int = 6) -> QtWidgets.QHBoxLayout:
    lay = QtWidgets.QHBoxLayout()
    lay.setSpacing(spacing)
    for w in widgets:
        if w is None:
            lay.addStretch(1)
        elif isinstance(w, int):
            lay.addSpacing(w)
        else:
            lay.addWidget(w)
    return lay


def label(text: str, obj: str = "") -> QtWidgets.QLabel:
    lb = QtWidgets.QLabel(text)
    if obj:
        lb.setObjectName(obj)
    return lb


def button(text: str, tip: str = "", obj: str = "", checkable: bool = False) -> QtWidgets.QPushButton:
    b = QtWidgets.QPushButton(text)
    if tip:
        b.setToolTip(tip)
    if obj:
        b.setObjectName(obj)
    b.setCheckable(checkable)
    b.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
    return b


class BaseCameraWindow(QtWidgets.QMainWindow):
    """Shared BLE / Wi-Fi / PTP/IP connection pipeline, Settings, and Log tabs."""

    _log_signal = QtCore.Signal(str)
    _default_target = "liveview"
    _mode_chip_name = "LIVE"
    _window_title = "X100VI Studio"
    _brand_sub = "CAMERA STUDIO"
    _enable_usb_tools = False

    _BASE_PERSIST: tuple[tuple[str, str], ...] = (
        ("auto/start", "chk_auto_start"),
        ("auto/wifi", "chk_auto_wifi"),
        ("auto/reconnect", "chk_reconnect"),
        ("auto/lv", "chk_auto_lv"),
        ("auto/keep_ble", "chk_keep_ble"),
        ("auto/restore_exit", "chk_restore_exit"),
        ("auto/hide_geotag", "chk_hide_geotag"),
        ("log/notify", "chk_log_notify"),
    )
    _EXTRA_PERSIST: tuple[tuple[str, str], ...] = ()

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(self._window_title)
        self.resize(1440, 900)
        self.settings = QtCore.QSettings(str(SETTINGS_FILE), QtCore.QSettings.Format.IniFormat)

        self.ptp = FujiPtpIpClient()
        self._daemon: BleDaemonThread | None = None
        self._wifi_worker: WifiConnectWorker | None = None
        self._update_checker: updater.UpdateCheckThread | None = None
        self._latest_release: updater.ReleaseInfo | None = None
        self._tasks: list[TaskWorker] = []

        self._ssid = str(self.settings.value("camera/ssid", "FUJIFILM-X100VI"))
        self._pwd = str(self.settings.value("camera/password", ""))
        self._camera_ip = str(self.settings.value("net/ip", "192.168.0.1")) or "192.168.0.1"
        self._home_profile = str(self.settings.value("net/home_profile", ""))
        self._home_adapter = str(self.settings.value("net/home_adapter", "WiFi")) or "WiFi"
        self._client_name = str(self.settings.value("camera/client", DEFAULT_CLIENT_NAME)) or DEFAULT_CLIENT_NAME
        self._dl_dir_path = str(self.settings.value("paths/downloads", str(DEFAULT_DOWNLOADS))) or str(DEFAULT_DOWNLOADS)
        self._pending_target = self._default_target

        # connection state machine
        self._pipeline = False
        self._ble_ready = False
        self._ble_retry = 0
        self._ptp_retry = 0
        self._wifi_retry = 0
        self._wifi_trigger_t = 0.0
        self._ptp_was_connected = False
        self._connecting_ptp = False
        self._adapter_confirmed = False
        self._ble_devinfo_str = ""
        self._dev_log_fp = None
        self._dev_state_sig = ""
        if IS_DEV:
            try:
                DEV_LOG_DIR.mkdir(parents=True, exist_ok=True)
                self._dev_log_fp = (DEV_LOG_DIR / "latest_session.log").open("w", encoding="utf-8")
                self._dev_log_fp.write(f"=== {self._window_title} | {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n")
                self._dev_log_fp.flush()
            except OSError:
                self._dev_log_fp = None

        self._log_signal.connect(self._append_log_ui)
        self._keepalive = QtCore.QTimer(self)
        self._keepalive.setInterval(2000)
        self._keepalive.timeout.connect(self._on_keepalive)

        self.setStyleSheet(STYLESHEET)
        apply_dark_titlebar(self)
        self._build_ui()
        self._load_settings()
        self._refresh_chips()
        if not NO_AUTO:
            QtCore.QTimer.singleShot(400, self._auto_startup_connect)
            QtCore.QTimer.singleShot(2500, lambda: self.check_for_updates(manual=False))

    # ------------------------------------------------------------------ UI hooks
    def _build_ui(self) -> None:
        root = QtWidgets.QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        v = QtWidgets.QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self._build_header())

        self.tabs = QtWidgets.QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.tabBar().hide()
        self._add_mode_tabs(self.tabs)
        self.tabs.addTab(self._build_settings_tab(), "Settings")
        self.tabs.addTab(self._build_log_tab(), "Log")
        v.addWidget(self.tabs, 1)

        nav_labels = [self.tabs.tabText(i).strip().title() for i in range(self.tabs.count())]
        self.nav_seg.set_items(nav_labels)
        self.nav_seg.set_index(self.tabs.currentIndex())
        self.nav_seg.index_changed.connect(self.tabs.setCurrentIndex)
        self.tabs.currentChanged.connect(self.nav_seg.set_index)

        sb = self.statusBar()
        self.lbl_author = QtWidgets.QLabel(
            f"X100VI Studio v{updater.APP_VERSION} · by Artem Danylov · "
            f"<a href='https://www.artdanylov.com' style='color:{ACCENT_LIGHT}; text-decoration:none;'>www.artdanylov.com</a> · "
            f"<a href='https://artdanylov.com/donate' style='color:{ACCENT_LIGHT}; text-decoration:none;'>Buy me a coffee</a>"
        )
        self.lbl_author.setObjectName("muted")
        self.lbl_author.setOpenExternalLinks(True)
        self.lbl_status = label("Idle", "muted")
        self.lbl_fps = label("", "muted")
        self.lbl_busy = label("", "muted")
        sb.addWidget(self.lbl_author)
        sb.addPermanentWidget(self.lbl_status)
        sb.addPermanentWidget(self.lbl_busy)
        sb.addPermanentWidget(self.lbl_fps)

    def _add_mode_tabs(self, tabs: QtWidgets.QTabWidget) -> None:
        raise NotImplementedError

    def _build_header(self) -> QtWidgets.QWidget:
        hdr = QtWidgets.QFrame()
        hdr.setObjectName("header")
        lay = QtWidgets.QHBoxLayout(hdr)
        lay.setContentsMargins(16, 10, 16, 10)
        lay.setSpacing(12)

        brand = QtWidgets.QHBoxLayout()
        brand.setSpacing(8)
        brand.addWidget(label("X100VI Studio", "brand"))
        brand.addWidget(label(self._brand_sub, "brandSub"))
        lay.addLayout(brand)
        lay.addStretch(1)

        self.nav_seg = SegmentedBar()
        lay.addWidget(self.nav_seg)
        lay.addStretch(1)

        chips = QtWidgets.QHBoxLayout()
        chips.setSpacing(6)
        self.chip_ble = StatusChip("BLE")
        self.chip_wifi = StatusChip("Wi-Fi")
        self.chip_ptp = StatusChip("PTP/IP")
        self.chip_mode = StatusChip(self._mode_chip_name)
        for c in (self.chip_ble, self.chip_wifi, self.chip_ptp, self.chip_mode):
            chips.addWidget(c)
        lay.addLayout(chips)

        self.lbl_shots = label("", "muted")
        self.lbl_battery = label("BAT —", "pillValue")
        self.lbl_battery.setToolTip("Camera battery (PTP/IP)")
        lay.addWidget(self.lbl_shots)
        lay.addWidget(self.lbl_battery)

        self.btn_update = button("", "A newer version of X100VI Studio is available on GitHub", "pillPrimary")
        self.btn_update.setVisible(False)
        self.btn_update.clicked.connect(self._open_update_dialog)
        self.btn_connect = button("Connect", "BLE -> camera Wi-Fi AP -> PTP/IP", "pillPrimary")
        self.btn_disconnect = button("Disconnect", "Close PTP/IP and quit BLE", "pillDanger")
        self.btn_connect.clicked.connect(self.connect_pipeline)
        self.btn_disconnect.clicked.connect(self.disconnect_all)
        lay.addWidget(self.btn_update)
        lay.addWidget(self.btn_connect)
        lay.addWidget(self.btn_disconnect)
        return hdr

    # ------------------------------------------------------------ SETTINGS / LOG
    def _build_settings_tab(self) -> QtWidgets.QWidget:
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        tab = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(tab)
        grid.setContentsMargins(18, 16, 18, 16)
        grid.setSpacing(14)

        net = Card("Network")
        f = QtWidgets.QFormLayout()
        self.combo_adapter = QtWidgets.QComboBox()
        self.combo_adapter.setToolTip("Wi-Fi adapter that joins the camera AP (a second adapter keeps your internet)")
        b_ref = button("↻", "Re-scan Wi-Fi adapters", "tool")
        b_ref.clicked.connect(self._populate_adapters)
        f.addRow("Camera Wi-Fi adapter", hbox(self.combo_adapter, b_ref))
        net.body.addLayout(f)
        self.lbl_net_auto = label("", "muted")
        self.lbl_net_auto.setWordWrap(True)
        net.body.addWidget(self.lbl_net_auto)
        net.body.addStretch(1)
        grid.addWidget(net, 0, 0)

        auto = Card("Connection & Behavior")
        self.chk_auto_start = ToggleSwitch("Connect automatically on launch", row_style=True)
        self.chk_auto_wifi = ToggleSwitch("Start camera Wi-Fi as soon as BLE is ready", row_style=True)
        self.chk_reconnect = ToggleSwitch("Keepalive + auto-reconnect (BLE / Wi-Fi / PTP)", row_style=True)
        self.chk_auto_lv = ToggleSwitch("Start mode automatically after connecting", row_style=True)
        self.chk_keep_ble = ToggleSwitch("Keep BLE always on", row_style=True)
        self.chk_keep_ble.setToolTip("Keep BLE connected after Wi-Fi + PTP/IP is up (needed for BLE Shutter / Bulb / Geotag)")
        self.chk_restore_exit = ToggleSwitch("Restore home Wi-Fi on exit", row_style=True)
        for c in (self.chk_auto_start, self.chk_auto_wifi, self.chk_reconnect, self.chk_auto_lv, self.chk_restore_exit):
            c.setChecked(True)
            auto.body.addWidget(c)
        auto.body.addWidget(self.chk_keep_ble)
        self.edit_dl_dir: QtWidgets.QLineEdit | None = None
        if self._default_target == "gallery":
            f = QtWidgets.QFormLayout()
            self.edit_dl_dir = QtWidgets.QLineEdit(self._dl_dir_path)
            b_dir = button("…", "Choose folder", "tool")
            b_dir.clicked.connect(self._choose_dl_dir)
            f.addRow("Downloads", hbox(self.edit_dl_dir, b_dir))
            auto.body.addLayout(f)
        b_upd = button(f"Check for updates (v{updater.APP_VERSION})", "Check GitHub Releases for a newer version of X100VI Studio")
        b_upd.clicked.connect(lambda: self.check_for_updates(manual=True))
        auto.body.addLayout(hbox(b_upd, None))
        auto.body.addStretch(1)
        grid.addWidget(auto, 0, 1)

        ble = Card("Bluetooth")
        self.chk_hide_geotag = ToggleSwitch("Hide Windows geotag", row_style=True)
        self.chk_hide_geotag.setToolTip(
            "When unchecked, automatically reads Windows Location and sends it to the camera over BLE. "
            "When checked, sends 0,0,0 to keep the BLE handshake stable without sharing location."
        )
        self.chk_hide_geotag.setChecked(False)
        self.chk_hide_geotag.toggled.connect(self._on_hide_geotag_toggled)
        self.lbl_devinfo = label("BLE device info: —", "muted")
        self.lbl_devinfo.setWordWrap(True)
        self.lbl_geotag_auto = label("Geotag: auto from Windows Location when BLE connects", "muted")
        self.lbl_geotag_auto.setWordWrap(True)
        ble.body.addWidget(self.chk_hide_geotag)
        ble.body.addWidget(self.lbl_devinfo)
        ble.body.addWidget(self.lbl_geotag_auto)
        ble.body.addStretch(1)
        grid.addWidget(ble, 1, 0)

        if self._enable_usb_tools:
            usb = Card("USB RAW Conv & Backup/Restore (WPD/MTP)")
            usb.body.addWidget(label("Set camera USB mode to <b>USB RAW CONV./BACKUP RESTORE</b> (works with Windows inbox driver, no Zadig).", "muted"))
            b_usb_info = button("USB Info", "Detect X100VI over USB WPD/MTP and check 0xD16E mode")
            b_usb_info.clicked.connect(self._usb_info)
            b_usb_bak = button("USB Backup…", "Save camera settings .DAT over USB")
            b_usb_bak.clicked.connect(self._usb_backup)
            b_usb_res = button("USB Restore…", "Restore camera settings .DAT over USB")
            b_usb_res.clicked.connect(self._usb_restore)
            b_usb_raw = button("Convert .RAF (+ .FP1)…", "Quick hardware X-Processor 5 RAW conversion over USB")
            b_usb_raw.clicked.connect(self._usb_raw_convert)
            b_recipe_studio = button("Recipe Studio (.FP1 / USB RAW)…", "Visual Fuji Recipe Editor, .FP1 creator & batch USB RAW converter", "primary")
            b_recipe_studio.clicked.connect(lambda: self.open_recipe_studio())
            usb.body.addLayout(hbox(b_usb_info, b_usb_bak, b_usb_res))
            usb.body.addLayout(hbox(b_recipe_studio, b_usb_raw, None))
            usb.body.addStretch(1)
            grid.addWidget(usb, 1, 1)
        grid.setRowStretch(2, 1)
        self._populate_adapters()
        scroll.setWidget(tab)
        return scroll

    def _build_log_tab(self) -> QtWidgets.QWidget:
        tab = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(tab)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)

        dock = QtWidgets.QFrame()
        dock.setObjectName("dockBar")
        dl = hbox(spacing=8)
        dl.setContentsMargins(12, 8, 12, 8)
        self.chk_log_notify = ToggleSwitch("Show BLE NOTIFY/POLL lines")
        b_clear = button("Clear")
        b_save = button("Save…")
        b_props = button("Dump camera props", "Print every property seen in the events list")
        b_clear.clicked.connect(lambda: self.log_box.clear())
        b_save.clicked.connect(self._save_log)
        b_props.clicked.connect(self._dump_props)
        dl.addWidget(self.chk_log_notify)
        dl.addStretch(1)
        dl.addWidget(b_props)
        dl.addWidget(b_clear)
        dl.addWidget(b_save)
        dock.setLayout(dl)
        v.addWidget(dock)

        self.log_box = QtWidgets.QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setMaximumBlockCount(8000)
        v.addWidget(self.log_box, 1)
        return tab

    # ---------------------------------------------------------------- updates
    def check_for_updates(self, manual: bool = False) -> None:
        if self._update_checker and self._update_checker.isRunning():
            return
        if manual:
            self.status("Checking GitHub Releases for updates…", 3000)
        t = updater.UpdateCheckThread(manual=manual)
        t.update_available.connect(lambda info: self._on_update_available(info, manual))
        t.up_to_date.connect(lambda ver: self.status(f"X100VI Studio v{ver} is up to date", 4000))
        t.check_failed.connect(lambda msg: self.status(msg, 4500))
        self._update_checker = t
        t.start()

    def _on_update_available(self, info: object, manual: bool) -> None:
        if not isinstance(info, updater.ReleaseInfo):
            return
        self._latest_release = info
        self.btn_update.setText(f"⬆ Update {info.tag}")
        self.btn_update.setVisible(True)
        self.append_log(f"Update available: {info.tag} ({info.html_url})")
        self.status(f"New version available: {info.tag}", 6000)
        if manual:
            self._open_update_dialog()

    def _open_update_dialog(self) -> None:
        if self._latest_release is None:
            self.check_for_updates(manual=True)
            return
        dlg = updater.UpdateDialog(self._latest_release, APP_DIR, self)
        dlg.exec()

    # ---------------------------------------------------------------- settings
    def _all_persist(self) -> tuple[tuple[str, str], ...]:
        return self._BASE_PERSIST + self._EXTRA_PERSIST

    def _load_settings(self) -> None:
        s = self.settings
        for key, attr in self._all_persist():
            if not s.contains(key) or not hasattr(self, attr):
                continue
            w = getattr(self, attr)
            val = s.value(key)
            try:
                if isinstance(w, QtWidgets.QCheckBox):
                    w.setChecked(str(val).lower() in ("true", "1"))
                elif isinstance(w, QtWidgets.QComboBox):
                    w.setCurrentIndex(max(0, min(w.count() - 1, int(val))))
                elif isinstance(w, (QtWidgets.QSpinBox, QtWidgets.QSlider)):
                    w.setValue(int(float(val)))
                elif isinstance(w, QtWidgets.QDoubleSpinBox):
                    w.setValue(float(val))
                elif isinstance(w, QtWidgets.QLineEdit):
                    w.setText(str(val))
            except (TypeError, ValueError):
                pass
        adapter = s.value("net/adapter")
        if adapter:
            idx = self.combo_adapter.findData(str(adapter))
            if idx >= 0:
                self.combo_adapter.setCurrentIndex(idx)
        geo = s.value(f"window/{self._default_target}_geometry") or s.value("window/geometry")
        if isinstance(geo, QtCore.QByteArray):
            self.restoreGeometry(geo)

    def _save_settings(self) -> None:
        s = self.settings
        for key, attr in self._all_persist():
            if not hasattr(self, attr):
                continue
            w = getattr(self, attr)
            if isinstance(w, QtWidgets.QCheckBox):
                s.setValue(key, w.isChecked())
            elif isinstance(w, QtWidgets.QComboBox):
                s.setValue(key, w.currentIndex())
            elif isinstance(w, (QtWidgets.QSpinBox, QtWidgets.QSlider, QtWidgets.QDoubleSpinBox)):
                s.setValue(key, w.value())
            elif isinstance(w, QtWidgets.QLineEdit):
                s.setValue(key, w.text())
        s.setValue("net/adapter", self._selected_adapter())
        s.setValue("camera/ssid", self._ssid)
        s.setValue("camera/password", self._pwd)
        s.setValue("net/home_profile", self._home_profile)
        s.setValue("net/home_adapter", self._home_adapter)
        s.setValue("paths/downloads", str(self._downloads_dir()))
        s.setValue(f"window/{self._default_target}_geometry", self.saveGeometry())
        s.sync()

    def _downloads_dir(self) -> Path:
        raw = self.edit_dl_dir.text().strip() if self.edit_dl_dir is not None else self._dl_dir_path
        return Path(raw or DEFAULT_DOWNLOADS)

    def _choose_dl_dir(self) -> None:
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Downloads folder", str(self._downloads_dir()))
        if d:
            self._dl_dir_path = d
            if self.edit_dl_dir is not None:
                self.edit_dl_dir.setText(d)

    # ------------------------------------------------------------ logging / tasks
    def append_log(self, text: str) -> None:
        self._log_signal.emit(str(text))

    @QtCore.Slot(str)
    def _append_log_ui(self, text: str) -> None:
        text = text.replace("\x00", "")
        ts = time.strftime("%H:%M:%S")
        if self._dev_log_fp is not None and not text.startswith("POLL [a68e3f66]: 00-80"):
            try:
                self._dev_log_fp.write(f"[{ts}] {text}\n")
                self._dev_log_fp.flush()
            except OSError:
                pass
        if not self.chk_log_notify.isChecked() and (text.startswith("NOTIFY [") or text.startswith("POLL [")):
            return
        low = text.lower()
        color = None
        if "error" in low or "fail" in low or "lost" in low:
            color = ERR
        elif "ready" in low or " ok" in low or "connected" in low:
            color = OK
        elif text.startswith(">"):
            color = ACCENT
        safe = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        line = f"<span style='color:{FG_MUTED}'>[{ts}]</span> " + (f"<span style='color:{color}'>{safe}</span>" if color else safe)
        self.log_box.appendHtml(line)

    def status(self, text: str, ms: int = 0) -> None:
        self.lbl_status.setText(text)
        if ms:
            self.statusBar().showMessage(text, ms)

    def _run_task(self, fn: Callable[[], Any], on_done: Callable[[Any, str], None] | None = None, name: str = "") -> None:
        w = TaskWorker(fn, name)
        self._tasks.append(w)
        self._update_busy()

        def _on_result(res: object, err: str) -> None:
            if on_done:
                try:
                    on_done(res, err)
                except Exception as exc:
                    self.append_log(f"UI callback error: {exc}")
            self._check_ptp_alive()

        def _on_finished() -> None:
            if w in self._tasks:
                self._tasks.remove(w)
            w.deleteLater()
            self._update_busy()

        w.result_signal.connect(_on_result)
        w.finished.connect(_on_finished)
        w.start()

    def _update_busy(self) -> None:
        names = [t.name for t in self._tasks if t.name and t.name != "keepalive"]
        self.lbl_busy.setText(("⏳ " + ", ".join(names[:3])) if names else "")

    def _ptp_ready(self, quiet: bool = False) -> bool:
        if self.ptp.connected:
            return True
        if not quiet:
            self.status("Not connected to PTP/IP — press Connect", 4000)
        return False

    def _dump_props(self) -> None:
        if not self.ptp.props:
            self.append_log("No properties received yet.")
            return
        for code in sorted(self.ptp.props):
            val = self.ptp.props[code]
            self.append_log(f"  0x{code:04X} {PROP_NAMES.get(code, ''):<16} = 0x{val:08X}  ({format_prop(code, val)})")
        if self.ptp.prop_descriptors:
            self.append_log("Descriptors (0x902B):")
            for code in sorted(self.ptp.prop_descriptors):
                pd = self.ptp.prop_descriptors[code]
                preview_opts = ", ".join(f"0x{v:X}" for v in pd.options[:24])
                self.append_log(
                    f"  0x{code:04X} {PROP_NAMES.get(code, ''):<16} dtype={pd.dtype} opts={len(pd.options)} [{preview_opts}]"
                )

    def _save_log(self) -> None:
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save log", str(APP_DIR / f"log_{time.strftime('%Y%m%d_%H%M%S')}.txt"), "Text (*.txt)")
        if fn:
            Path(fn).write_text(self.log_box.toPlainText(), encoding="utf-8")

    # ------------------------------------------------------------------ chips
    def _is_mode_active(self) -> bool:
        return False

    def _refresh_chips(self) -> None:
        d = self._daemon
        if d and d.isRunning():
            self.chip_ble.set_state("ok" if self._ble_ready else "busy")
        else:
            self.chip_ble.set_state("off")
        if self._wifi_worker and self._wifi_worker.isRunning():
            self.chip_wifi.set_state("busy")
        elif self.ptp.local_ip:
            self.chip_wifi.set_state("ok", f"{self._selected_adapter()} {self.ptp.local_ip}")
        else:
            self.chip_wifi.set_state("off")
        if self.ptp.connected:
            self.chip_ptp.set_state("ok", f"{self.ptp.camera_name} @ {self.ptp.host}")
        else:
            self.chip_ptp.set_state("busy" if self._connecting_ptp else "off")
        self.chip_mode.set_state("ok" if self._is_mode_active() else "off")

    # ------------------------------------------------------- connection pipeline
    def _auto_startup_connect(self) -> None:
        if self.chk_auto_start.isChecked():
            self.connect_pipeline()

    def connect_pipeline(self) -> None:
        self._pipeline = True
        self._ble_retry = self._ptp_retry = self._wifi_retry = 0
        if self.ptp.connected:
            self._on_ptp_connected(self._default_target)
            return
        adapter = self._selected_adapter()
        host = self._camera_ip or "192.168.0.1"
        self.status("Checking for an existing camera Wi-Fi link…")

        def probe() -> str:
            ip = wifi_utils.get_adapter_camera_ip(adapter)
            if ip and wifi_utils.tcp_probe(host, FUJI_CMD_PORT, ip):
                return ip
            return ""

        def done(ip: object, _err: str) -> None:
            if ip:
                self.append_log(f"{adapter} already has camera IP {ip}; going straight to PTP/IP")
                self.ptp.local_ip = str(ip)
                self.connect_ptp_async(auto_enter=self._default_target)
            else:
                self.start_ble(unpair=False)

        self._run_task(probe, done, "probe")

    def disconnect_all(self) -> None:
        self._pipeline = False
        self._keepalive.stop()
        self._stop_mode_workers()
        self._run_task(self.ptp.disconnect, lambda _r, _e: self._refresh_chips(), "disconnect")
        self.stop_ble()
        self.status("Disconnected")
        self._refresh_chips()

    def _stop_mode_workers(self) -> None:
        pass

    def _is_busy_for_keepalive(self) -> bool:
        return bool(self._tasks)

    def _on_ptp_connected(self, target: str) -> None:
        pass

    def _on_ptp_lost(self) -> None:
        pass

    def _save_dev_camera_state(self, force: bool = False) -> None:
        if not IS_DEV:
            return
        p = self.ptp
        props_dump = {
            f"0x{code:04X}": {
                "name": PROP_NAMES.get(code, ""),
                "raw": val,
                "hex": f"0x{val:08X}",
                "formatted": format_prop(code, val),
            }
            for code, val in sorted(p.props.items())
        }
        desc_dump = {
            f"0x{code:04X}": {
                "name": PROP_NAMES.get(code, ""),
                "dtype": pd.dtype,
                "default": pd.default_val,
                "options": [
                    {"raw": v, "hex": f"0x{v:X}", "formatted": format_prop(code, v)}
                    for v in pd.options
                ],
            }
            for code, pd in sorted(p.prop_descriptors.items())
        }
        payload = {
            "app": self._default_target,
            "camera_name": p.camera_name,
            "host": p.host,
            "local_ip": p.local_ip,
            "connected": p.connected,
            "is_xapp_mode": p.is_xapp_mode,
            "liveview_active": p.liveview_active,
            "movie_mode": p.movie_mode,
            "movie_recording": p.movie_recording,
            "movie_transparent_frame": p.movie_transparent_frame.raw if p.movie_transparent_frame else "",
            "s1_locked": p.s1_locked,
            "ble_devinfo": self._ble_devinfo_str,
            "props": props_dump,
            "descriptors": desc_dump,
        }
        raw_json = json.dumps(payload, indent=2, ensure_ascii=False)
        if not force and raw_json == self._dev_state_sig:
            return
        self._dev_state_sig = raw_json
        try:
            DEV_LOG_DIR.mkdir(parents=True, exist_ok=True)
            out = {"updated_at": time.strftime("%Y-%m-%d %H:%M:%S"), **payload}
            (DEV_LOG_DIR / "camera_state.json").write_text(
                json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except OSError:
            pass

    def _update_prop_ui(self) -> None:
        p = self.ptp
        if p.battery:
            self.lbl_battery.setText(f"BAT {format_battery(p.battery)}")
        parts: list[str] = []
        if p.movie_remaining:
            mins = p.movie_remaining // 60
            parts.append(f"REC {mins}m")
        if p.shots_remaining:
            parts.append(f"{p.shots_remaining} shots")
        if parts:
            self.lbl_shots.setText(" · ".join(parts))
        self._save_dev_camera_state()

    # ---- BLE
    def start_ble(self, unpair: bool = False) -> None:
        if not BLE_EXE.exists():
            self.append_log(f"{BLE_EXE.name} not found — build it from FujiBlePair.cs (see README)")
            self.status("BLE helper missing")
            return
        self.stop_ble()
        self._pipeline = True
        self._ble_ready = False
        self.status("Connecting BLE (scanning for X100VI)…")
        d = BleDaemonThread(BLE_EXE, unpair=unpair, client_name=self._client_name)
        d.log_signal.connect(self.append_log)
        d.wifi_info_signal.connect(self._on_wifi_info)
        d.ble_ready_signal.connect(lambda dd=d: self._on_ble_ready(dd))
        d.wifi_ready_signal.connect(self._on_ap_ready)
        d.wifi_rejected_signal.connect(self._on_ap_rejected)
        d.status_signal.connect(lambda st, dd=d: self._on_ble_status(dd, st))
        d.geoloc_signal.connect(self._on_geoloc)
        d.devinfo_signal.connect(self._on_ble_devinfo)
        d.vitals_signal.connect(self._on_ble_vitals)
        d.ble_file_signal.connect(self._on_ble_file)
        d.ended_signal.connect(lambda rc, was_ready, dd=d: self._on_ble_ended(dd, rc, was_ready))
        self._daemon = d
        d.start()
        self._refresh_chips()

    def stop_ble(self) -> None:
        d, self._daemon = self._daemon, None
        self._ble_ready = False
        if d is not None and d.isRunning():
            d.shutdown()
        self._refresh_chips()

    def send_ble(self, cmd: str) -> bool:
        if self._daemon and self._ble_ready and self._daemon.send_cmd(cmd):
            return True
        self.status("BLE not connected — press Connect", 4000)
        return False

    def _on_ble_devinfo(self, info: str) -> None:
        self._ble_devinfo_str = info
        self.lbl_devinfo.setText(f"BLE: {info}")
        self._save_dev_camera_state()

    def _on_ble_vitals(self, raw_json: str) -> None:
        try:
            pretty = json.dumps(json.loads(raw_json), indent=2)
        except Exception:
            pretty = raw_json
        self.append_log("Camera vitals received over BLE.")
        QtWidgets.QMessageBox.information(self, "X100VI Camera Vitals (BLE)", pretty[:4000])

    def _on_ble_file(self, kind: str, name: str, nbytes: int, path: str) -> None:
        self.status(f"BLE {kind}: {name} ({nbytes} B) saved", 5000)
        if path:
            self.append_log(f"Saved BLE {kind} ({nbytes} B) -> {path}")

    def _ble_read_vitals(self) -> None:
        out = APP_DIR / f"x100vi_vitals_{time.strftime('%Y%m%d_%H%M%S')}.json"
        if self.send_ble(f"vitals {out}"):
            self.status("Reading camera vitals over BLE…")

    def _ble_backup_settings(self) -> None:
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save BLE Settings Backup", str(APP_DIR / f"x100vi_ble_{time.strftime('%Y%m%d')}.dat"), "Fuji Backup (*.dat);;All (*)"
        )
        if fn and self.send_ble(f"backup {fn}"):
            self.status("Downloading camera settings over BLE…")

    # ---- USB WPD/MTP (FujiUsbMtp.exe + fuji_fp1)
    def _run_usb_cli(self, args: list[str], title: str, on_ok: Callable[[str], None] | None = None) -> None:
        if not USB_EXE.exists():
            self.append_log(f"{USB_EXE.name} not found — compile FujiUsbMtp.cs first.")
            self.status("FujiUsbMtp.exe missing", 4000)
            return
        self.status(f"{title}…")
        self.append_log(f"> {USB_EXE.name} {' '.join(args)}")

        def work() -> tuple[int, str]:
            r = subprocess.run(
                [str(USB_EXE), *args],
                capture_output=True,
                text=True,
                errors="replace",
                creationflags=_NO_WINDOW,
                timeout=120,
            )
            return r.returncode, (r.stdout + "\n" + r.stderr).strip()

        def done(res: object, err: str) -> None:
            if err:
                self.append_log(f"{title} error: {err}")
                self.status(f"{title} failed", 5000)
                return
            rc, out = res  # type: ignore[misc]
            for line in out.splitlines():
                self.append_log(line)
            if rc == 0:
                self.status(f"{title} OK", 5000)
                if on_ok:
                    on_ok(out)
            else:
                self.status(f"{title} failed (exit {rc})", 5000)

        self._run_task(work, done, title)

    def open_recipe_studio(self, initial_raf: Path | None = None) -> None:
        from recipe_studio import RecipeStudioDialog

        dlg = RecipeStudioDialog(
            usb_exe=USB_EXE,
            default_dir=self._downloads_dir(),
            log_cb=self.append_log,
            initial_raf=initial_raf,
            parent=self,
        )
        dlg.exec()

    def _usb_info(self) -> None:
        self._run_usb_cli(["info"], "USB Info")

    def _usb_backup(self) -> None:
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save USB Settings Backup", str(APP_DIR / f"x100vi_usb_{time.strftime('%Y%m%d')}.dat"), "Fuji Backup (*.dat);;All (*)"
        )
        if fn:
            self._run_usb_cli(["backup", fn], "USB Backup")

    def _usb_restore(self) -> None:
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Restore USB Settings Backup", str(APP_DIR), "Fuji Backup (*.dat);;All (*)"
        )
        if fn:
            reply = QtWidgets.QMessageBox.question(
                self, "Restore Camera Settings", f"Restore settings from:\n{fn}\n\nThis will overwrite settings on the X100VI. Continue?"
            )
            if reply == QtWidgets.QMessageBox.StandardButton.Yes:
                self._run_usb_cli(["restore", fn], "USB Restore")

    def _usb_raw_convert(self) -> None:
        raf, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Select Fujifilm .RAF to Convert", str(self._downloads_dir()), "Fujifilm RAW (*.RAF *.raf)"
        )
        if not raf:
            return
        fp1, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Optional: Select .FP1 Recipe (Cancel for As-Shot)", str(APP_DIR), "Fuji Recipe (*.FP1 *.fp1 *.xml)"
        )
        out, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save Converted Image", str(Path(raf).with_suffix(".JPG")), "JPEG (*.JPG *.jpg);;TIFF (*.TIF *.tif)"
        )
        if not out:
            return
        if not fp1:
            self._run_usb_cli(["rawconv", raf, out], "USB RAW Convert")
            return

        # Two-step: dump camera's X100VI 0xD185 via preview, patch with .FP1, then run full conversion.
        def work() -> str:
            with tempfile.TemporaryDirectory() as td:
                d185_cur = Path(td) / "cur_d185.bin"
                d185_new = Path(td) / "new_d185.bin"
                prev_jpg = Path(td) / "preview.jpg"
                r1 = subprocess.run(
                    [str(USB_EXE), "rawconv", raf, str(prev_jpg), "--dump-d185", str(d185_cur), "--preview"],
                    capture_output=True, text=True, errors="replace", creationflags=_NO_WINDOW, timeout=120,
                )
                if r1.returncode != 0 or not d185_cur.exists():
                    raise RuntimeError((r1.stdout + "\n" + r1.stderr).strip() or "Failed to read 0xD185 from camera")
                prof = fuji_fp1.D185Profile.from_bytes(d185_cur.read_bytes())
                prof.apply_fp1_xml(fp1)
                d185_new.write_bytes(prof.to_bytes())
                self.append_log(f"Patched 0xD185 with {Path(fp1).name}: {prof.summary()}")
                r2 = subprocess.run(
                    [str(USB_EXE), "rawconv", raf, out, "--d185", str(d185_new)],
                    capture_output=True, text=True, errors="replace", creationflags=_NO_WINDOW, timeout=120,
                )
                if r2.returncode != 0:
                    raise RuntimeError((r2.stdout + "\n" + r2.stderr).strip() or "RAW conversion failed")
                return (r2.stdout + "\n" + r2.stderr).strip()

        def done(res: object, err: str) -> None:
            if err:
                self.append_log(f"USB RAW Convert error: {err}")
                self.status("USB RAW Convert failed", 5000)
            else:
                for line in str(res).splitlines():
                    self.append_log(line)
                self.status(f"Converted -> {Path(out).name}", 5000)

        self.status("Converting RAW with .FP1 recipe over USB…")
        self._run_task(work, done, "USB RAW Convert")

    def _on_ble_ready(self, d: BleDaemonThread) -> None:
        if d is not self._daemon:
            return
        self._ble_ready = True
        self._ble_retry = 0
        self.status("BLE connected")
        self._refresh_chips()
        QtCore.QTimer.singleShot(200, self._auto_sync_windows_geotag)
        if self.chk_auto_wifi.isChecked() and self._pipeline and not self.ptp.connected:
            self.append_log(f"BLE ready — starting camera Wi-Fi ({self._default_target}) for {self._selected_adapter()}…")
            QtCore.QTimer.singleShot(400, lambda: self.trigger_wifi_flow(self._default_target))

    def _on_ble_status(self, d: BleDaemonThread, st: str) -> None:
        if d is not self._daemon:
            return
        if st == "disconnected":
            self.chip_ble.set_state("busy", "BLE link dropped, Windows is reconnecting")
        elif st == "connected" and self._ble_ready:
            self.chip_ble.set_state("ok")
        elif st == "not_found":
            self.status("Camera not found over BLE — is it ON with Bluetooth enabled?")

    def _on_ble_ended(self, d: BleDaemonThread, rc: int, was_ready: bool) -> None:
        if d is not self._daemon:
            return
        self._daemon = None
        self._ble_ready = False
        self._refresh_chips()
        if not self._pipeline or not self.chk_reconnect.isChecked() or self.ptp.connected:
            return
        self._ble_retry += 1
        if self._ble_retry > 12:
            self.status("BLE: giving up after 12 attempts", 8000)
            return
        delay = min(30, 2 * self._ble_retry) if was_ready else min(30, 3 + 3 * self._ble_retry)
        self.status(f"BLE ended (exit {rc}); retry {self._ble_retry} in {delay}s…")
        QtCore.QTimer.singleShot(delay * 1000, lambda: self._pipeline and not self._daemon and self.start_ble(False))

    def _on_wifi_info(self, ssid: str, pwd: str) -> None:
        if ssid:
            self._ssid = ssid
        if pwd:
            self._pwd = pwd
        self._refresh_net_summary()

    def _auto_sync_windows_geotag(self) -> None:
        if not (self._daemon and self._ble_ready):
            return
        if self.chk_hide_geotag.isChecked():
            self._daemon.send_cmd("geotag 0 0 0")
            self.lbl_geotag_auto.setText("Geotag: hidden (0, 0, 0)")
        else:
            self._daemon.send_cmd("geoloc")

    def _on_hide_geotag_toggled(self, hidden: bool) -> None:
        if hasattr(self, "lbl_geotag_auto"):
            if hidden:
                self.lbl_geotag_auto.setText("Geotag: hidden (0, 0, 0)")
            else:
                self.lbl_geotag_auto.setText("Geotag: auto from Windows Location when BLE connects")
        if self._daemon and self._ble_ready:
            self._auto_sync_windows_geotag()

    def _on_geoloc(self, lat: float, lon: float, alt: int) -> None:
        if self.chk_hide_geotag.isChecked():
            return
        self.lbl_geotag_auto.setText(f"Geotag (Windows): {lat:.5f}, {lon:.5f} ({alt} m)")
        self.append_log(f"Windows geotag synced -> camera: {lat:.6f}, {lon:.6f}, {alt} m")

    # ---- Wi-Fi
    def trigger_wifi_flow(self, target: str = "") -> None:
        self._pending_target = target or self._default_target
        now = time.monotonic()
        if now - self._wifi_trigger_t < 25 and not (self._wifi_worker and self._wifi_worker.isRunning()):
            self.append_log("Wi-Fi trigger already in progress — waiting for the camera AP…")
            return
        if self.send_ble("wifi"):
            self._wifi_trigger_t = now
            self.status("Starting camera Wi-Fi AP…")
            self.chip_wifi.set_state("busy")

    def _on_ap_rejected(self, reason: str = "timeout") -> None:
        self._wifi_trigger_t = 0.0
        self._wifi_retry += 1
        if not self._pipeline or not self.chk_reconnect.isChecked() or self.ptp.connected:
            self.status("Camera did not start its Wi-Fi AP", 6000)
            return
        if reason == "not_ready":
            if self._wifi_retry <= 2:
                self.append_log("Camera returned 00-00 for Wi-Fi AP — restarting BLE handshake…")
                self.status(f"Camera Wi-Fi not ready (wake camera) — restarting BLE ({self._wifi_retry}/2)…", 5000)
                self.stop_ble()
                QtCore.QTimer.singleShot(1500, lambda: self._pipeline and not self.ptp.connected and self.start_ble(False))
            else:
                self.status("Camera refused Wi-Fi AP — half-press shutter on camera & press Connect", 8000)
            return
        if reason == "busy":
            self.status("Camera is busy (exit MENU / PLAYBACK on camera) — retrying…", 5000)
        if self._wifi_retry <= 3:
            if reason != "busy":
                self.status(f"Camera AP not ready — retrying ({self._wifi_retry}/3)…", 5000)
            QtCore.QTimer.singleShot(3500, lambda: self._pipeline and not self.ptp.connected and self.trigger_wifi_flow(self._pending_target))
        else:
            self.status("Camera did not start its Wi-Fi AP", 6000)

    def _populate_adapters(self) -> None:
        cur = self._selected_adapter() if self.combo_adapter.count() else str(self.settings.value("net/adapter", ""))
        self.combo_adapter.clear()
        details = wifi_utils.list_wifi_adapter_details()
        rec_name, _multi = wifi_utils.pick_camera_adapter(details)
        default_idx = 0
        for idx, d in enumerate(details):
            name = str(d["name"])
            desc = str(d["description"])
            tag = f"internet: {d['ssid']}" if d["has_internet"] else (f"connected: {d['ssid']}" if d["ssid"] else "no internet")
            self.combo_adapter.addItem(f"{name}  ({desc}) [{tag}]", name)
            if name == rec_name:
                default_idx = idx
            if d["has_internet"] and d["ssid"] and not self._home_profile:
                self._home_profile = str(d["ssid"])
                self._home_adapter = name
        self._refresh_net_summary()
        # If only 1 adapter exists, always use it (even if saved settings pointed to an unplugged USB adapter).
        if len(details) <= 1:
            self.combo_adapter.setCurrentIndex(0)
        else:
            found = self.combo_adapter.findData(cur) if cur else -1
            self.combo_adapter.setCurrentIndex(found if found >= 0 else default_idx)

    def _pick_active_adapter(self) -> str:
        """Auto-select camera adapter without popups: 1 adapter -> use it; 2+ -> prefer no-internet."""
        details = wifi_utils.list_wifi_adapter_details()
        cur = self._selected_adapter()
        if len(details) <= 1:
            name = str(details[0]["name"])
        elif any(str(d["name"]) == cur for d in details) and not next(bool(d["has_internet"]) for d in details if str(d["name"]) == cur):
            name = cur
        else:
            name, _ = wifi_utils.pick_camera_adapter(details)
        idx = self.combo_adapter.findData(name)
        if idx >= 0:
            self.combo_adapter.setCurrentIndex(idx)
        return name

    def _selected_adapter(self) -> str:
        val = self.combo_adapter.currentData()
        return str(val) if val else "WiFi"

    def _on_ap_ready(self) -> None:
        self._wifi_trigger_t = 0.0
        if self._wifi_worker and self._wifi_worker.isRunning():
            return
        adapter = self._pick_active_adapter()
        self.status(f"Camera AP ready — joining with {adapter}…")
        ssid = self._ssid
        pwd = self._pwd
        w = WifiConnectWorker(ssid, pwd, adapter)
        w.log_signal.connect(self.append_log)
        w.done_signal.connect(self._on_wifi_connected)
        w.finished.connect(lambda ww=w: (ww.deleteLater(), self._refresh_chips()))
        self._wifi_worker = w
        w.start()
        self._refresh_chips()

    def _on_wifi_connected(self, ok: bool, local_ip: str) -> None:
        self._wifi_worker = None
        if not ok:
            adapter = self._selected_adapter()
            self._wifi_retry += 1
            self.chip_wifi.set_state("err")
            self.append_log(f"Wi-Fi connection failed on '{adapter}'. If it never associates, pick the other adapter in Settings.")
            if self._pipeline and self.chk_reconnect.isChecked() and self._wifi_retry <= 2:
                self.status(f"Wi-Fi failed — retry {self._wifi_retry}/2…")
                QtCore.QTimer.singleShot(4000, lambda: self.trigger_wifi_flow(self._pending_target))
            else:
                self.status(f"Wi-Fi failed on {adapter}")
            return
        self._wifi_retry = 0
        self.ptp.local_ip = local_ip
        self._refresh_chips()
        self.connect_ptp_async(auto_enter=self._pending_target)

    def _refresh_net_summary(self) -> None:
        if not hasattr(self, "lbl_net_auto"):
            return
        home = f"{self._home_profile} ({self._home_adapter})" if self._home_profile else "auto"
        self.lbl_net_auto.setText(f"Auto-configured via BLE · AP: {self._ssid} ({self._camera_ip}) · Home: {home}")

    def restore_home_wifi(self) -> None:
        self._pipeline = False
        self._stop_mode_workers()
        adapter = self._selected_adapter()
        home_ad = self._home_adapter or "WiFi"
        profile = self._home_profile

        def work() -> str:
            self.ptp.disconnect()
            if adapter == home_ad and profile:
                return wifi_utils.connect_profile(profile, adapter)
            return wifi_utils.disconnect(adapter)

        def done(res: object, _e: str) -> None:
            self.ptp.local_ip = ""
            self.append_log(str(res or ""))
            self.status(f"Home Wi-Fi restored ({profile})" if adapter == home_ad else f"{adapter} disconnected ({home_ad} kept)")
            self._refresh_chips()

        self._run_task(work, done, "home Wi-Fi")

    # ---- PTP/IP
    def connect_ptp_async(self, _checked: bool = False, auto_enter: str = "") -> None:
        if self._connecting_ptp:
            return
        self.ptp.host = self._camera_ip or "192.168.0.1"
        self.ptp.client_name = self._client_name or DEFAULT_CLIENT_NAME
        adapter = self._selected_adapter()
        self._connecting_ptp = True
        self.status("Opening PTP/IP session… (confirm on the camera if asked)")
        self._refresh_chips()

        def work() -> str:
            if not self.ptp.local_ip:
                self.ptp.local_ip = wifi_utils.get_adapter_camera_ip(adapter)
            return self.ptp.connect(log_cb=self.append_log)

        def done(cam_name: object, err: str) -> None:
            self._connecting_ptp = False
            if err:
                self.append_log(f"PTP/IP connect error: {err}")
                self.status("PTP/IP error")
                self._refresh_chips()
                self._schedule_ptp_reconnect()
                return
            self._ptp_retry = 0
            self._ptp_was_connected = True
            self.status(f"Connected to {cam_name}")
            self._update_prop_ui()
            self._keepalive.start()
            self._refresh_chips()
            if auto_enter and self.chk_auto_lv.isChecked():
                self._on_ptp_connected(auto_enter)
            if not self.chk_keep_ble.isChecked() and self._daemon is not None:
                QtCore.QTimer.singleShot(600, self._close_ble_if_unneeded)

        self._run_task(work, done, "PTP connect")

    def _close_ble_if_unneeded(self) -> None:
        if self.ptp.connected and not self.chk_keep_ble.isChecked() and self._daemon is not None:
            self.append_log("PTP/IP connected — closing BLE (Keep BLE always on is off)")
            self.stop_ble()

    def _check_ptp_alive(self) -> None:
        if self._ptp_was_connected and not self.ptp.connected and not self._connecting_ptp:
            self._ptp_was_connected = False
            self._keepalive.stop()
            self._stop_mode_workers()
            self.append_log("PTP/IP link lost.")
            self._on_ptp_lost()
            self._refresh_chips()
            self._schedule_ptp_reconnect()

    def _schedule_ptp_reconnect(self) -> None:
        if not self._pipeline or not self.chk_reconnect.isChecked():
            return
        self._ptp_retry += 1
        if self._ptp_retry <= 2 and self.ptp.local_ip and wifi_utils.get_adapter_camera_ip(self._selected_adapter()):
            self.status(f"Reconnecting PTP/IP ({self._ptp_retry}/2)…")
            QtCore.QTimer.singleShot(1200, lambda: self.connect_ptp_async(auto_enter=self._default_target))
        elif self._ptp_retry <= 4:
            self._ptp_retry = max(self._ptp_retry, 3)
            self.ptp.local_ip = ""
            if self._ble_ready:
                self.status("Restarting camera Wi-Fi via BLE…")
                self._wifi_trigger_t = 0.0
                QtCore.QTimer.singleShot(800, lambda: self.trigger_wifi_flow(self._default_target))
            else:
                self.status("Restarting BLE…")
                QtCore.QTimer.singleShot(800, lambda: self.start_ble(False))
        else:
            self.status("Auto-reconnect gave up — press Connect", 10000)

    def _keepalive_poll(self) -> None:
        self.ptp.get_events(timeout=4.0)

    def _on_keepalive(self) -> None:
        if not self.ptp.connected or self._is_busy_for_keepalive():
            return
        self._run_task(self._keepalive_poll, lambda _r, err: None if err else self._update_prop_ui(), "keepalive")

    # ---------------------------------------------------------------- shutdown
    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        self._save_settings()
        self._pipeline = False
        self._keepalive.stop()
        self._stop_mode_workers()
        try:
            self.ptp.disconnect()
        except Exception:
            pass
        self.stop_ble()
        if self.chk_restore_exit.isChecked() and self.ptp.local_ip:
            adapter = self._selected_adapter()
            home_ad = self._home_adapter or "WiFi"
            profile = self._home_profile
            if adapter == home_ad and profile:
                wifi_utils.connect_profile(profile, adapter)
            else:
                wifi_utils.disconnect(adapter)
        if self._wifi_worker and self._wifi_worker.isRunning():
            self._wifi_worker.wait(3000)
        for t in list(self._tasks):
            t.wait(3000)
        self._save_dev_camera_state(force=True)
        if self._dev_log_fp is not None:
            try:
                self._dev_log_fp.close()
            except OSError:
                pass
            self._dev_log_fp = None
        super().closeEvent(event)


def run_app(window_cls: type[BaseCameraWindow], app_name: str, crash_name: str = "crash.log") -> int:
    crash_file = (APP_DIR / crash_name).open("w", encoding="utf-8")
    faulthandler.enable(file=crash_file, all_threads=True)
    QtWidgets.QApplication.setHighDpiScaleFactorRoundingPolicy(QtCore.Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName(app_name)
    app.setStyle("Fusion")
    win = window_cls()
    win.show()
    rc = app.exec()
    crash_file.close()
    return rc
