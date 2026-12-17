"""FUJIFILM X100VI Live View & Shoot — dedicated remote shooting, touch AF,
focus assist, video overlays, and exposure/image controls.
"""

from __future__ import annotations

import time
from typing import Any, Callable

from PySide6 import QtCore, QtGui, QtWidgets

from app_common import BaseCameraWindow, button, hbox, label, run_app
from automation import AutomationWidget
from focus_assist import FocusMeter
from fuji_ptpip import (
    DPC_CAPTURE_DELAY,
    DPC_FUJI_EXPOSURE_INDEX,
    DPC_FUJI_FILM_SIMULATION,
    DPC_FUJI_MOVIE_ISO,
    DPC_WHITE_BALANCE,
    DELAY_NAMES,
    FILM_SIM_NAMES,
    ISO_NAMES,
    PTP_EC_DEVICE_PROP_CHANGED,
    PTP_EC_FUJI_OBJECT_ADDED,
    PTP_EC_FUJI_PREVIEW_AVAILABLE,
    PTP_EC_OBJECT_ADDED,
    WB_NAMES,
    format_af_status,
    format_battery,
    format_delay,
    format_ev,
    format_exposure_program,
    format_film_sim,
    format_flash_mode,
    format_fnumber,
    format_focus_mode,
    format_image_aspect,
    format_image_quality,
    format_iso,
    format_shutter_speed,
    format_wb,
)
from ui_widgets import (
    ERR,
    FG_MUTED,
    OK,
    WARN,
    Card,
    ExposureTile,
    FocusMeterBar,
    HistogramWidget,
    LiveViewWidget,
    ToggleSwitch,
)
from workers import LiveViewThread

PEAK_COLORS = {"Red": (255, 40, 40), "Yellow": (255, 220, 0), "Cyan": (0, 230, 255), "White": (255, 255, 255)}


class LiveViewWindow(BaseCameraWindow):
    _default_target = "liveview"
    _mode_chip_name = "LIVE"
    _window_title = "X100VI Studio"
    _brand_sub = "LIVE VIEW & SHOOT"
    _enable_automation = False

    _EXTRA_PERSIST = (
        ("ui/grid", "combo_grid"),
        ("ui/crosshair", "chk_cross"),
        ("ui/afgrid", "chk_afgrid"),
        ("ui/peaking", "chk_peak"),
        ("ui/peak_color", "combo_peak_color"),
        ("ui/peak_sens", "slider_peak"),
        ("ui/loupe", "chk_loupe"),
        ("ui/hud", "chk_hud"),
        ("shoot/trigger", "combo_trigger"),
        ("shoot/af_before", "chk_af_before"),
    )

    def __init__(self) -> None:
        self._lv_thread: LiveViewThread | None = None
        self._last_jpg = b""
        self._last_cam_fp = 0
        self._keepalive_tick = 0
        self._rec_started_t = 0.0
        self._touch_af_holding = False
        self._touch_af_done = False
        self._focus_meter = FocusMeter()

        super().__init__()
        self._rec_timer = QtCore.QTimer(self)
        self._rec_timer.setInterval(500)
        self._rec_timer.timeout.connect(self._tick_rec_timer)
        self.lbl_fps.setText("LV: -")

    def _add_mode_tabs(self, tabs: QtWidgets.QTabWidget) -> None:
        tabs.addTab(self._build_shoot_tab(), "Shoot")
        self.automation: AutomationWidget | None = None
        if self._enable_automation:
            self.automation = AutomationWidget(
                ptp=self.ptp,
                ble_send=self._send_ble_threadsafe,
                ble_ready_fn=lambda: bool(self._daemon is not None and self._ble_ready),
                set_capturing=self._set_lv_capturing,
                log_cb=self.append_log,
                status_cb=self.status,
                props_refresh_cb=self._update_prop_ui,
                get_current_af_point=self._current_af_point,
            )
            tabs.addTab(self.automation, "Automation")

    def _send_ble_threadsafe(self, cmd: str) -> bool:
        d = self._daemon
        return bool(d is not None and self._ble_ready and d.send_cmd(cmd))

    def _set_lv_capturing(self, active: bool) -> None:
        t = self._lv_thread
        if t is not None:
            t.capturing = active
            t.reset_stall_timer()

    def _current_af_point(self) -> tuple[int, int]:
        if self.lv.af_point != (0, 0):
            return self.lv.af_point
        cols, rows = self.ptp.focus_grid
        return ((cols + 1) // 2, (rows + 1) // 2)

    def _load_settings(self) -> None:
        super()._load_settings()
        self._on_af_grid_changed()
        self._apply_assist_settings()

    def _on_af_margin_changed(self, v: int) -> None:
        self._set_lv("af_margin", v)

    # ------------------------------------------------------------ SHOOT tab
    def _build_shoot_tab(self) -> QtWidgets.QWidget:
        tab = QtWidgets.QWidget()
        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        outer = QtWidgets.QHBoxLayout(tab)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(12)
        outer.addWidget(split)

        left = QtWidgets.QWidget()
        lv = QtWidgets.QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(10)
        self.lv = LiveViewWidget()
        self.lv.placeholder = (
            "Turn the camera ON (Bluetooth enabled) and press  Connect.\n\n"
            "Click = touch AF   ·   Ctrl+Click = AF + shoot   ·   Right-click = release AF   ·   Wheel = loupe zoom"
        )
        self.lv.focus_clicked.connect(self._on_lv_click)
        self.lv.focus_mouse_released.connect(self._on_lv_mouse_release)
        self.lv.focus_release.connect(self.release_focus_async)
        self.lv.wheel_zoom.connect(self._on_wheel_zoom)
        lv.addWidget(self.lv, 1)

        self.combo_grid = QtWidgets.QComboBox()
        self.combo_grid.addItems(["No grid", "Thirds", "Golden", "Square", "Video 16:9", "Vertical 9:16", "Cinema 2.39:1", "Safe 90%"])
        self.combo_grid.setCurrentIndex(1)
        self.combo_grid.currentIndexChanged.connect(lambda i: self._set_lv("grid_mode", i))
        self.chk_cross = ToggleSwitch("Crosshair")
        self.chk_cross.toggled.connect(lambda b: self._set_lv("show_crosshair", b))
        self.chk_afgrid = ToggleSwitch("AF grid")
        self.chk_afgrid.toggled.connect(lambda b: self._set_lv("show_af_grid", b))
        self.chk_peak = ToggleSwitch("Peaking")
        self.chk_peak.setToolTip("Software focus peaking")
        self.chk_peak.toggled.connect(self._apply_assist_settings)
        self.combo_peak_color = QtWidgets.QComboBox()
        self.combo_peak_color.addItems(list(PEAK_COLORS))
        self.combo_peak_color.currentIndexChanged.connect(self._apply_assist_settings)
        self.slider_peak = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.slider_peak.setRange(0, 100)
        self.slider_peak.setValue(45)
        self.slider_peak.setFixedWidth(84)
        self.slider_peak.setToolTip("Peaking sensitivity")
        self.slider_peak.valueChanged.connect(self._apply_assist_settings)
        self.chk_loupe = ToggleSwitch("Loupe")
        self.chk_loupe.setToolTip("Magnified view around the AF point (mouse wheel = zoom)")
        self.chk_loupe.toggled.connect(lambda b: self._set_lv("show_loupe", b))
        self.chk_hud = ToggleSwitch("HUD")
        self.chk_hud.setChecked(True)
        self.chk_hud.toggled.connect(lambda b: self._set_lv("show_hud", b))
        self.btn_snap = button("Snapshot", "Save current Live View frame")
        self.btn_snap.clicked.connect(self.save_lv_snapshot)
        self.btn_lv_toggle = button("▶ Live View", "Start / stop Live View", "primary")
        self.btn_lv_toggle.clicked.connect(self.toggle_liveview)

        dock = QtWidgets.QFrame()
        dock.setObjectName("dockBar")
        dock_lay = hbox(
            self.btn_lv_toggle,
            6,
            self.combo_grid,
            self.chk_cross,
            self.chk_afgrid,
            6,
            self.chk_peak,
            self.combo_peak_color,
            self.slider_peak,
            self.chk_loupe,
            self.chk_hud,
            None,
            self.btn_snap,
            spacing=8,
        )
        dock_lay.setContentsMargins(10, 7, 10, 7)
        dock.setLayout(dock_lay)
        lv.addWidget(dock)
        split.addWidget(left)

        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(410)
        scroll.setMaximumWidth(470)
        col = QtWidgets.QWidget()
        cl = QtWidgets.QVBoxLayout(col)
        cl.setContentsMargins(6, 0, 4, 0)
        cl.setSpacing(12)
        cl.addWidget(self._build_capture_card())
        cl.addWidget(self._build_exposure_card())
        cl.addWidget(self._build_image_card())
        cl.addWidget(self._build_focus_card())
        cl.addWidget(self._build_camera_info_card())
        cl.addStretch(1)
        scroll.setWidget(col)
        split.addWidget(scroll)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        return tab

    def _build_capture_card(self) -> Card:
        card = Card("Capture")
        self.btn_mode_still = button("Still", "Switch camera to Still Photo mode (0xD246 = 0)", "segAccent", checkable=True)
        self.btn_mode_movie = button("Movie", "Switch camera to Movie mode (0xD246 = 1)", "segAccent", checkable=True)
        self.btn_mode_still.setChecked(True)
        self.btn_mode_still.clicked.connect(lambda: self.set_movie_mode_async(False))
        self.btn_mode_movie.clicked.connect(lambda: self.set_movie_mode_async(True))

        mode_track = QtWidgets.QFrame()
        mode_track.setObjectName("segTrack")
        mode_bar = QtWidgets.QHBoxLayout(mode_track)
        mode_bar.setContentsMargins(3, 3, 3, 3)
        mode_bar.setSpacing(3)
        mode_bar.addWidget(self.btn_mode_still, 1)
        mode_bar.addWidget(self.btn_mode_movie, 1)
        card.body.addWidget(mode_track)

        self.btn_shutter = button("", "Shoot photo (PTP capture if connected, otherwise BLE shutter)", "shutter")
        self.btn_shutter.clicked.connect(self.shoot)
        self.btn_rec = button("REC", "Start / stop movie recording (0x9020 / 0x9021)", "rec", checkable=True)
        self.btn_rec.clicked.connect(self.toggle_movie_async)
        self.btn_rec.setVisible(False)
        self.chk_af_before = ToggleSwitch("AF before shot", row_style=True)
        self.chk_af_before.setChecked(True)
        self.combo_trigger = QtWidgets.QComboBox()
        self.combo_trigger.addItems(["Auto (PTP → BLE)", "PTP/IP capture", "BLE shutter"])
        self.btn_ble_shutter = button("BLE Shutter", "Fire via Bluetooth remote")
        self.btn_ble_shutter.clicked.connect(lambda: self.send_ble("shutter"))

        self._still_opts = QtWidgets.QWidget()
        still_l = QtWidgets.QVBoxLayout(self._still_opts)
        still_l.setContentsMargins(0, 0, 0, 0)
        still_l.setSpacing(6)
        still_l.addWidget(self.combo_trigger)
        still_l.addWidget(self.chk_af_before)
        still_l.addWidget(self.btn_ble_shutter)

        self._movie_opts = QtWidgets.QWidget()
        movie_l = QtWidgets.QVBoxLayout(self._movie_opts)
        movie_l.setContentsMargins(0, 0, 0, 0)
        movie_l.setSpacing(4)
        self.lbl_movie_state = label("Movie mode ready", "value")
        self.lbl_movie_hint = label("Press REC to start wireless video recording.", "muted")
        self.lbl_movie_hint.setWordWrap(True)
        movie_l.addWidget(self.lbl_movie_state)
        movie_l.addWidget(self.lbl_movie_hint)
        movie_l.addStretch(1)
        self._movie_opts.setVisible(False)

        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.btn_shutter)
        row.addWidget(self.btn_rec)
        row.addSpacing(10)
        row.addWidget(self._still_opts, 1)
        row.addWidget(self._movie_opts, 1)
        card.body.addLayout(row)
        return card

    def _build_focus_card(self) -> Card:
        card = Card("Focus")
        self.lbl_af_status = label("AF: -", "bigValue")
        self.lbl_af_grid = label("117 pts (13×9)", "muted")
        self.lbl_af_grid.setToolTip("X100VI Wi-Fi Touch AF uses a fixed 13×9 grid (center 7,5)")
        card.body.addLayout(hbox(self.lbl_af_status, None, self.lbl_af_grid))

        pad = QtWidgets.QGridLayout()
        pad.setSpacing(3)
        for (r, c), (txt, dx, dy) in {
            (0, 1): ("▲", 0, -1),
            (1, 0): ("◀", -1, 0),
            (1, 1): ("●", 0, 0),
            (1, 2): ("▶", 1, 0),
            (2, 1): ("▼", 0, 1),
        }.items():
            b = button(txt, "Move AF point; ● = center", "tool")
            b.setFixedSize(34, 30)
            b.clicked.connect(lambda _c=False, a=dx, d=dy: self.move_af_point(a, d))
            pad.addWidget(b, r, c)
        self.lbl_af_point = label("Point: -", "value")
        acts = QtWidgets.QGridLayout()
        acts.setSpacing(5)
        self.btn_af = button("AF", "Half-press: focus at the current AF point and lock")
        self.btn_af.clicked.connect(self.autofocus_async)
        self.btn_af_release = button("Release", "Release the S1 / AF lock")
        self.btn_af_release.clicked.connect(self.release_focus_async)
        acts.addWidget(self.btn_af, 0, 0)
        acts.addWidget(self.btn_af_release, 0, 1)
        acts.addWidget(self.lbl_af_point, 1, 0, 1, 2)
        row = QtWidgets.QHBoxLayout()
        row.addLayout(pad)
        row.addSpacing(8)
        row.addLayout(acts, 1)
        card.body.addLayout(row)

        self.focus_bar = FocusMeterBar()
        self.focus_bar.setToolTip("Sharpness at the AF point, relative to the best value seen (focus assist)")
        self.btn_meter_reset = button("↺", "Reset peak", "tool")
        self.btn_meter_reset.clicked.connect(self._focus_meter.reset)
        card.body.addLayout(hbox(label("Sharpness", "muted"), self.focus_bar, self.btn_meter_reset))
        return card

    def _build_exposure_card(self) -> Card:
        card = Card("Exposure")
        t_f = ExposureTile(
            "Aperture",
            lambda: self.prop_async(lambda: self.ptp.step_fnumber(False), "Aperture −"),
            lambda: self.prop_async(lambda: self.ptp.step_fnumber(True), "Aperture +"),
        )
        t_ss = ExposureTile(
            "Shutter",
            lambda: self.prop_async(lambda: self.ptp.step_shutter_speed(False), "Shutter −"),
            lambda: self.prop_async(lambda: self.ptp.step_shutter_speed(True), "Shutter +"),
        )
        t_ev = ExposureTile(
            "EV",
            lambda: self.prop_async(lambda: self.ptp.step_exposure_bias(False), "EV −"),
            lambda: self.prop_async(lambda: self.ptp.step_exposure_bias(True), "EV +"),
        )
        self.lbl_f_val = t_f.value_label
        self.lbl_ss_val = t_ss.value_label
        self.lbl_ev_val = t_ev.value_label

        dials = QtWidgets.QHBoxLayout()
        dials.setSpacing(8)
        dials.addWidget(t_f, 1)
        dials.addWidget(t_ss, 1)
        dials.addWidget(t_ev, 1)
        card.body.addLayout(dials)

        self.combo_iso = QtWidgets.QComboBox()
        for k, name in ISO_NAMES.items():
            self.combo_iso.addItem(name, k)
        self.combo_iso.activated.connect(lambda _i: self._apply_combo(self.combo_iso, self.ptp.set_iso, "ISO"))
        self.lbl_iso_title = label("ISO", "muted")
        self.btn_ae_lock = button(
            "AE/AF Lock",
            "Hold S1 half-press to lock Auto Exposure & Focus (requires SHUTTER AE = ON on camera; auto-releases when changing exposure)",
            checkable=True,
        )
        self.btn_ae_lock.clicked.connect(self.toggle_ae_lock_async)

        iso_row = QtWidgets.QHBoxLayout()
        iso_row.setSpacing(8)
        iso_row.addWidget(self.lbl_iso_title)
        iso_row.addWidget(self.combo_iso, 1)
        iso_row.addWidget(self.btn_ae_lock)
        card.body.addLayout(iso_row)

        self.histogram = HistogramWidget()
        self.lbl_clip = label("", "muted")
        card.body.addWidget(self.histogram)
        card.body.addWidget(self.lbl_clip)
        hint = label("X100VI dials win: set shutter/ISO dial to A and EV dial to C for remote control.", "muted")
        hint.setWordWrap(True)
        card.body.addWidget(hint)
        return card

    def _build_image_card(self) -> Card:
        card = Card("Image")
        form = QtWidgets.QFormLayout()
        form.setVerticalSpacing(6)
        self.combo_filmsim = QtWidgets.QComboBox()
        for k, name in FILM_SIM_NAMES.items():
            self.combo_filmsim.addItem(name, k)
        self.combo_filmsim.activated.connect(lambda _i: self._apply_combo(self.combo_filmsim, self.ptp.set_film_simulation))
        self.combo_wb = QtWidgets.QComboBox()
        for k, name in WB_NAMES.items():
            if k not in (0x800C, 0x800D, 0x800E):
                self.combo_wb.addItem(name, k)
        self.combo_wb.activated.connect(self._on_wb_activated)
        self.slider_kelvin = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.slider_kelvin.setRange(25, 100)  # 2500K .. 10000K in 100K steps
        self.slider_kelvin.setValue(50)
        self.slider_kelvin.setToolTip("White Balance Color Temperature (2500K – 10000K)")
        self.lbl_kelvin = label("5000 K", "value")
        self.lbl_kelvin.setMinimumWidth(62)
        self._kelvin_timer = QtCore.QTimer(self)
        self._kelvin_timer.setSingleShot(True)
        self._kelvin_timer.setInterval(180)
        self._kelvin_timer.timeout.connect(self._commit_kelvin)
        self.slider_kelvin.valueChanged.connect(self._on_kelvin_changed)
        self.kelvin_row = QtWidgets.QWidget()
        self.kelvin_row.setLayout(hbox(self.slider_kelvin, self.lbl_kelvin, spacing=6))
        self.kelvin_row.layout().setContentsMargins(0, 0, 0, 0)
        self.lbl_kelvin_title = label("Color temp", "muted")
        self.combo_delay = QtWidgets.QComboBox()
        for k in (0, 2000, 10000):
            self.combo_delay.addItem(DELAY_NAMES[k], k)
        self.combo_delay.activated.connect(lambda _i: self._apply_combo(self.combo_delay, self.ptp.set_capture_delay, "Self-timer"))
        self.lbl_delay_title = label("Self-timer", "muted")
        form.addRow(label("Film sim", "muted"), self.combo_filmsim)
        form.addRow(label("White bal.", "muted"), self.combo_wb)
        form.addRow(self.lbl_kelvin_title, self.kelvin_row)
        form.addRow(self.lbl_delay_title, self.combo_delay)
        self._set_kelvin_visible(False)
        card.body.addLayout(form)
        brf = button("↻ Refresh", "Re-read camera properties")
        brf.clicked.connect(self.refresh_props_async)
        card.body.addLayout(hbox(None, brf))
        return card

    def _build_camera_info_card(self) -> Card:
        card = Card("Camera Info (read-only)")
        form = QtWidgets.QFormLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(4)
        self.lbl_mode = label("-", "value")
        self.lbl_ro_quality = label("-", "value")
        self.lbl_ro_movie = label("-", "value")
        self.lbl_ro_focus = label("-", "value")
        self.lbl_ro_flash = label("-", "value")
        self.lbl_ro_media = label("-", "value")
        self.lbl_ro_eye_title = label("Face / Eye AF*", "muted")
        self.lbl_ro_eye = label("-", "value")
        self.lbl_ro_eye_title.setVisible(False)
        self.lbl_ro_eye.setVisible(False)
        self.lbl_ro_mframe_title = label("Movie frame*", "muted")
        self.lbl_ro_mframe = label("-", "value")
        self.lbl_ro_mframe_title.setVisible(False)
        self.lbl_ro_mframe.setVisible(False)
        self.lbl_ro_quality_title = label("Photo format*", "muted")
        self.lbl_ro_movie_title = label("Movie ISO*", "muted")
        self.lbl_ro_flash_title = label("Flash*", "muted")
        form.addRow(label("Exposure mode*", "muted"), self.lbl_mode)
        form.addRow(self.lbl_ro_quality_title, self.lbl_ro_quality)
        form.addRow(self.lbl_ro_movie_title, self.lbl_ro_movie)
        form.addRow(self.lbl_ro_mframe_title, self.lbl_ro_mframe)
        form.addRow(label("Focus switch*", "muted"), self.lbl_ro_focus)
        form.addRow(self.lbl_ro_flash_title, self.lbl_ro_flash)
        form.addRow(self.lbl_ro_eye_title, self.lbl_ro_eye)
        form.addRow(label("SD card*", "muted"), self.lbl_ro_media)
        card.body.addLayout(form)
        note = label(
            "* Changed on the camera body only (locked over Wi-Fi). Video resolution/fps, F-Log, and Eye-AF state are not reported over X100VI Wi-Fi PTP; AF-C reports as AF-S.",
            "muted",
        )
        note.setWordWrap(True)
        card.body.addWidget(note)
        return card

    # ------------------------------------------------------------ hooks
    def _is_mode_active(self) -> bool:
        return bool(self._lv_thread and self._lv_thread.isRunning())

    def _refresh_chips(self) -> None:
        super()._refresh_chips()
        self.btn_lv_toggle.setText("■ Stop Live View" if self.chip_mode.state == "ok" else "▶ Live View")

    def _on_ptp_connected(self, _target: str) -> None:
        self.tabs.setCurrentIndex(0)
        self.start_liveview_async()

    def _on_ptp_lost(self) -> None:
        self.lv.clear_frame("Connection to the camera was lost — reconnecting…" if self._pipeline else "Disconnected")

    def _stop_mode_workers(self) -> None:
        if getattr(self, "automation", None) is not None:
            self.automation.stop_active()  # type: ignore[union-attr]
        self._stop_lv_thread()

    # ------------------------------------------------------------ Live View
    def _stop_lv_thread(self) -> None:
        t, self._lv_thread = self._lv_thread, None
        if t is not None:
            t.stop()
            self.ptp.liveview_active = False
            t.wait(2000)
            t.deleteLater()
        self._refresh_chips()

    def toggle_liveview(self) -> None:
        if self._lv_thread and self._lv_thread.isRunning():
            self.stop_liveview_async()
        else:
            self.start_liveview_async()

    def start_liveview_async(self, on_started: Callable[[], None] | None = None, force_reopen: bool = False) -> None:
        if not self._ptp_ready():
            return
        if any(t.name == "LiveView" for t in self._tasks):
            return
        self._stop_lv_thread()
        self.lv.clear_frame("Starting Live View…")

        def work() -> None:
            self.ptp.leave_liveview()
            self.ptp.enter_liveview(log_cb=self.append_log, force_reopen=force_reopen)

        def done(_res: object, err: str) -> None:
            if err:
                self.append_log(f"LiveView start error: {err}")
                self.lv.clear_frame(f"Live View failed:\n{err}")
                return
            self._populate_prop_combos()
            self._update_prop_ui()
            t = LiveViewThread(self.ptp)
            t.frame_signal.connect(self._on_lv_frame)
            t.error_signal.connect(self._on_lv_error)
            t.camera_event_signal.connect(self._on_camera_event)
            self._lv_thread = t
            self._apply_assist_settings()
            t.start()
            self._focus_meter.reset()
            self.status(f"Live View — {self.ptp.camera_name}")
            self._refresh_chips()
            if on_started:
                on_started()

        self._run_task(work, done, "LiveView")

    def stop_liveview_async(self) -> None:
        self._stop_lv_thread()
        self.lv.clear_frame("Live View stopped. Press ▶ Live View to resume.")
        self._run_task(self.ptp.leave_liveview, lambda _r, e: self.append_log(e or "LiveView stopped."), "LV stop")

    def _on_lv_error(self, msg: str) -> None:
        self.append_log(msg)
        self._stop_lv_thread()
        self.lv.clear_frame("Live View stream interrupted — restarting…")
        if not self.ptp.connected:
            self._check_ptp_alive()
        elif (self._pipeline and self.chk_reconnect.isChecked()) or "stalled" in msg.lower():
            delay = 800 if "stalled" in msg.lower() else 1500
            QtCore.QTimer.singleShot(delay, self._restart_liveview_if_idle)

    def _restart_liveview_if_idle(self) -> None:
        if not self.ptp.connected:
            return
        if self._lv_thread and self._lv_thread.isRunning():
            return
        if any(t.name == "LiveView" for t in self._tasks):
            return
        self.start_liveview_async(force_reopen=True)

    def _on_lv_frame(self, img: QtGui.QImage, analysis: object, fps: float, jpg: bytes) -> None:
        t = self._lv_thread
        if t is not None:
            t.pending = max(0, t.pending - 1)
        self._last_jpg = jpg
        self.lv.set_frame(img, analysis)  # type: ignore[arg-type]
        if self.automation is not None:
            self.automation.on_liveview_frame(img, analysis, self.lv.af_roi_norm())  # type: ignore[arg-type]
        if analysis is not None:
            a = analysis
            lvl = self._focus_meter.update(a.roi_score or a.score)  # type: ignore[attr-defined]
            self.focus_bar.set_level(lvl, a.roi_score or a.score)  # type: ignore[attr-defined]
            if a.histogram:  # type: ignore[attr-defined]
                self.histogram.set_hist(a.histogram)  # type: ignore[attr-defined]
                hi, lo = a.clipped_hi * 100, a.clipped_lo * 100  # type: ignore[attr-defined]
                warn = []
                if hi > 1:
                    warn.append(f"<span style='color:{ERR}'>highlights clipped {hi:.1f}%</span>")
                if lo > 3:
                    warn.append(f"<span style='color:{WARN}'>shadows crushed {lo:.1f}%</span>")
                self.lbl_clip.setText(" · ".join(warn))
        self.lbl_fps.setText(f"LV {fps:4.1f} fps · {img.width()}x{img.height()} · {len(jpg) // 1024} KB")

    def _apply_assist_settings(self, *_a: object) -> None:
        self.lv.show_peaking = self.chk_peak.isChecked()
        t = self._lv_thread
        if t is not None:
            t.peaking = self.chk_peak.isChecked()
            t.sensitivity = self.slider_peak.value() / 100
            t.peaking_color = QtGui.QColor(*PEAK_COLORS.get(self.combo_peak_color.currentText(), (255, 40, 40)))
            t.roi = self.lv.af_roi_norm()
        self.lv.update()

    def _set_lv(self, attr: str, value: object) -> None:
        setattr(self.lv, attr, value)
        if attr == "af_margin" and self._lv_thread:
            self._lv_thread.roi = self.lv.af_roi_norm()
        self.lv.update()

    def _on_wheel_zoom(self, d: int) -> None:
        if not self.chk_loupe.isChecked():
            self.chk_loupe.setChecked(True)
            return
        self.lv.loupe_zoom = max(2, min(8, self.lv.loupe_zoom + d))
        self.lv.update()

    def save_lv_snapshot(self) -> None:
        if not self._last_jpg:
            self.status("No Live View frame yet", 3000)
            return
        d = self._downloads_dir()
        d.mkdir(parents=True, exist_ok=True)
        out = d / f"LV_{time.strftime('%Y%m%d_%H%M%S')}.jpg"
        out.write_bytes(self._last_jpg)
        self.append_log(f"Saved Live View snapshot: {out}")
        self.status(f"Snapshot saved: {out.name}", 4000)

    def _keepalive_poll(self) -> None:
        if self.ptp.movie_recording:
            self.ptp.get_events(timeout=4.0)
            return
        self._keepalive_tick += 1
        self.ptp.sync_live_props(full=(self._keepalive_tick % 3 == 0), timeout=4.0)

    def _on_camera_event(self, code: int, params: object) -> None:
        if code == PTP_EC_FUJI_PREVIEW_AVAILABLE:
            p_list = params if isinstance(params, list) else []
            handle = int(p_list[0]) if p_list else 0
            self.append_log(f"Camera event 0xC001 (PreviewAvailable {p_list}) — fetching 0x9022 to resume Live View…")
            if self._lv_thread is not None:
                self._lv_thread.reset_stall_timer()

            def _on_prev(data: object, err: str) -> None:
                if self._lv_thread is not None:
                    self._lv_thread.reset_stall_timer()
                if err:
                    self.append_log(f"Capture preview (0x9022) note: {err}")
                else:
                    n = len(data) if isinstance(data, (bytes, bytearray)) else 0
                    self.append_log(f"Capture preview consumed ({n} B) — Live View resumed")

            self._run_task(lambda: self.ptp.get_capture_preview(handle), _on_prev, "preview")
        elif code in (PTP_EC_DEVICE_PROP_CHANGED, 0xC005):
            if not any(t.name in ("keepalive", "sync") for t in self._tasks):
                self._run_task(
                    lambda: self.ptp.sync_live_props(full=False, timeout=4.0),
                    lambda _r, e: None if e else self._update_prop_ui(),
                    "sync",
                )
        elif code in (PTP_EC_OBJECT_ADDED, PTP_EC_FUJI_OBJECT_ADDED):
            self.append_log(f"Camera event: new object {params}")
        else:
            self.append_log(f"Camera event 0x{code:04X} {params}")

    # ------------------------------------------------------------ focus
    def _on_af_grid_changed(self, *_a: object) -> None:
        self.ptp.focus_grid = (13, 9)
        self.lv.af_cols, self.lv.af_rows = 13, 9
        self.lv.af_margin = 1
        self._apply_assist_settings()

    def _on_lv_click(self, nx: float, ny: float, shoot: bool) -> None:
        self._touch_af_holding = True
        self._touch_af_done = False
        x, y = self.lv.norm_to_af(nx, ny)
        self.set_focus_point_async(x, y, shoot=shoot, release_on_done=True)

    def _on_lv_mouse_release(self) -> None:
        self._touch_af_holding = False
        if self._touch_af_done and self.ptp.s1_locked:
            self.release_focus_async()

    def move_af_point(self, dx: int, dy: int) -> None:
        cols, rows = self.ptp.focus_grid
        if dx == 0 and dy == 0:
            x, y = (cols + 1) // 2, (rows + 1) // 2
        else:
            cx, cy = (
                self.lv.af_point
                if self.lv.af_point != (0, 0)
                else (self.lv.af_pending if self.lv.af_pending != (0, 0) else ((cols + 1) // 2, (rows + 1) // 2))
            )
            x, y = max(1, min(cols, cx + dx)), max(1, min(rows, cy + dy))
        self._touch_af_holding = False
        self._touch_af_done = False
        self.set_focus_point_async(x, y, shoot=False, release_on_done=True)

    def set_focus_point_async(
        self, x: int, y: int, shoot: bool = False, move_only: bool = False, release_on_done: bool = False
    ) -> None:
        if not self._ptp_ready():
            return
        if any(t.name == "AF" for t in self._tasks):
            return
        self.lv.af_pending = (x, y)
        self.lv.af_status = 1
        self._apply_assist_settings()
        self.lv.update()

        def work() -> int:
            st = self.ptp.set_focus_point(x, y)
            if move_only:
                self.ptp.release_focus()
                return st
            st = self.ptp.wait_af_result(2.5)
            if shoot:
                self.ptp.capture_photo(autofocus=False)
                self.ptp.release_focus()
            return st

        if shoot and self._lv_thread is not None:
            self._lv_thread.capturing = True
            self._lv_thread.reset_stall_timer()

        def done(st: object, err: str) -> None:
            if shoot and self._lv_thread is not None:
                self._lv_thread.capturing = False
                self._lv_thread.reset_stall_timer()
            self._touch_af_done = True
            if err:
                self.append_log(f"Touch AF error: {err}")
                self.lv.af_status = 3
            else:
                self.lv.af_point = (x, y)
                self.lv.af_pending = (0, 0)
                self._last_cam_fp = self.ptp.focus_point
                raw_fp = self.ptp.focus_point
                extra = f" [0xD17C=0x{raw_fp:04X}]" if raw_fp != (((x & 0xFF) << 8) | (y & 0xFF)) else ""
                self.append_log(f"AF point -> ({x},{y}): {format_af_status(int(st or 0))}" + (" + shot" if shoot else "") + extra)
            self._update_prop_ui()
            if release_on_done and not shoot and not move_only and not self._touch_af_holding and self.ptp.s1_locked:
                self.release_focus_async()

        self._run_task(work, done, "AF")

    def autofocus_async(self) -> None:
        if not self.ptp.connected:
            self.send_ble("focus")
            return
        self.lv.af_status = 1
        self.lv.update()
        self._run_task(
            lambda: self.ptp.autofocus(2.5),
            lambda st, err: (self.append_log(f"AF error: {err}") if err else self.status(f"AF: {format_af_status(int(st or 0))}", 3000), self._update_prop_ui()),
            "AF",
        )

    def release_focus_async(self) -> None:
        if not self.ptp.connected:
            self.send_ble("release")
            return
        self._run_task(
            self.ptp.release_focus,
            lambda _r, err: (
                self.append_log(f"Release error: {err}" if err else f"AF release -> {format_af_status(self.ptp.af_status)}"),
                self._update_prop_ui(),
            ),
            "release",
        )

    def toggle_ae_lock_async(self, checked: bool) -> None:
        if not self._ptp_ready():
            self.btn_ae_lock.setChecked(False)
            return

        def done(_r: object, err: str) -> None:
            if err:
                self.append_log(f"AE/AF Lock error: {err}")
            else:
                self.status("🔒 AE/AF Locked" if self.ptp.s1_locked else "🔓 AE/AF Unlocked", 2500)
            self._update_prop_ui()

        self._run_task(lambda: self.ptp.set_ae_af_lock(checked), done, "AE lock")

    def set_focus_mode_async(self, mode: int) -> None:
        if not self._ptp_ready():
            self._update_prop_ui()
            return

        def done(_r: object, err: str) -> None:
            if err:
                self.append_log(f"Focus mode change rejected ({err}). On the X100VI the M/C/S switch on the body decides.")
            self._update_prop_ui()

        self._run_task(lambda: self.ptp.set_focus_mode(mode), done, "focus mode")

    def mf_step_async(self, step: int) -> None:
        if not self._ptp_ready():
            return
        self._run_task(
            lambda: self.ptp.mf_step(step),
            lambda pos, err: self.append_log(f"MF drive error: {err}" if err else f"MF position -> {pos}"),
            "MF",
        )

    # ------------------------------------------------------------ props
    def _apply_combo(self, combo: QtWidgets.QComboBox, setter: Callable[[int], None], label_name: str = "") -> None:
        val = combo.currentData()
        if val is not None:
            self.prop_async(lambda: setter(int(val)), label_name)

    def _set_kelvin_visible(self, show: bool) -> None:
        self.lbl_kelvin_title.setVisible(show)
        self.kelvin_row.setVisible(show)

    def _on_wb_activated(self, _idx: int) -> None:
        val = self.combo_wb.currentData()
        self._set_kelvin_visible(val == 0x800B)
        self._apply_combo(self.combo_wb, self.ptp.set_white_balance, "WhiteBalance")

    def _on_kelvin_changed(self, step: int) -> None:
        k = step * 100
        self.lbl_kelvin.setText(f"{k} K")
        if self.ptp.connected:
            self._kelvin_timer.start()

    def _commit_kelvin(self) -> None:
        k = self.slider_kelvin.value() * 100
        self.prop_async(lambda: self.ptp.set_color_temp(k), f"ColorTemp {k}K")

    def prop_async(self, fn: Callable[[], Any], label_name: str = "") -> None:
        if not self._ptp_ready():
            return

        def done(_r: object, err: str) -> None:
            if err:
                self.append_log(f"Camera rejected {label_name or 'change'}: {err}")
            elif label_name:
                self.append_log(
                    f"Set {label_name} OK (ISO={format_iso(self.ptp.iso)}, {format_fnumber(self.ptp.fnumber)}, {format_shutter_speed(self.ptp.shutter_speed)}, {format_ev(self.ptp.exposure_bias)}, AF={self.ptp.af_status})"
                )
            self._update_prop_ui()

        self._run_task(fn, done, "prop")

    def refresh_props_async(self) -> None:
        if self._ptp_ready():
            self._run_task(
                lambda: (self.ptp.sync_live_props(full=True), self.ptp.fetch_property_descriptors()),
                lambda _r, _e: (self._populate_prop_combos(), self._update_prop_ui()),
                "refresh",
            )

    def _fill_combo(self, combo: QtWidgets.QComboBox, values: list[int], fmt: Callable[[int], str]) -> None:
        if not values:
            return
        combo.blockSignals(True)
        combo.clear()
        for v in values:
            combo.addItem(fmt(v), v)
        combo.blockSignals(False)

    def _populate_prop_combos(self) -> None:
        d = self.ptp.prop_descriptors

        def opts(code: int, fallback: list[int]) -> list[int]:
            pd = d.get(code)
            return pd.options if (pd and pd.options) else fallback

        iso_dpc = DPC_FUJI_MOVIE_ISO if (self.ptp.movie_mode or DPC_FUJI_MOVIE_ISO in d) else DPC_FUJI_EXPOSURE_INDEX
        self._fill_combo(self.combo_iso, opts(iso_dpc, list(ISO_NAMES)), format_iso)
        self._fill_combo(self.combo_filmsim, opts(DPC_FUJI_FILM_SIMULATION, list(FILM_SIM_NAMES)), format_film_sim)
        wb_opts = [v for v in opts(DPC_WHITE_BALANCE, list(WB_NAMES)) if v not in (0x800C, 0x800D, 0x800E)]
        self._fill_combo(self.combo_wb, wb_opts, format_wb)
        self._fill_combo(self.combo_delay, sorted(opts(DPC_CAPTURE_DELAY, [0, 2000, 10000])), format_delay)

    @staticmethod
    def _select_value(combo: QtWidgets.QComboBox, val: int, fmt: Callable[[int], str] | None = None) -> None:
        if combo.view().isVisible():
            return
        idx = combo.findData(val)
        if idx < 0 and val and fmt is not None:
            combo.blockSignals(True)
            combo.addItem(fmt(val), val)
            idx = combo.count() - 1
            combo.blockSignals(False)
        if idx >= 0 and idx != combo.currentIndex():
            combo.blockSignals(True)
            combo.setCurrentIndex(idx)
            combo.blockSignals(False)

    def _update_prop_ui(self) -> None:
        super()._update_prop_ui()
        p = self.ptp
        active_iso = p.movie_iso if (p.movie_mode and p.movie_iso) else p.iso
        iso = format_iso(active_iso) if active_iso else "-"
        fnum, ss, ev = format_fnumber(p.fnumber), format_shutter_speed(p.shutter_speed), format_ev(p.exposure_bias)
        self.lbl_f_val.setText(fnum)
        self.lbl_ss_val.setText(ss)
        self.lbl_ev_val.setText(ev)
        self.lbl_mode.setText(format_exposure_program(p.exposure_program))
        self.btn_mode_still.setChecked(not p.movie_mode)
        self.btn_mode_movie.setChecked(p.movie_mode)
        self.btn_mode_still.setEnabled(not p.movie_recording)
        self.btn_mode_movie.setEnabled(not p.movie_recording)
        self.btn_shutter.setVisible(not p.movie_mode)
        self.btn_rec.setVisible(p.movie_mode)
        self._still_opts.setVisible(not p.movie_mode)
        self._movie_opts.setVisible(p.movie_mode)
        self.btn_rec.setChecked(p.movie_recording)
        self.btn_rec.setText("■" if p.movie_recording else "REC")
        if not p.movie_recording:
            self.lbl_movie_state.setText("Movie mode ready")
        self.lbl_iso_title.setText("Movie ISO" if p.movie_mode else "ISO")
        self.lbl_delay_title.setVisible(not p.movie_mode)
        self.combo_delay.setVisible(not p.movie_mode)
        self.lbl_ro_quality_title.setVisible(not p.movie_mode)
        self.lbl_ro_quality.setVisible(not p.movie_mode)
        self.lbl_ro_flash_title.setVisible(not p.movie_mode)
        self.lbl_ro_flash.setVisible(not p.movie_mode)
        self.lbl_ro_movie_title.setVisible(p.movie_mode)
        self.lbl_ro_movie.setVisible(p.movie_mode)
        locked = p.s1_locked
        self.btn_ae_lock.setChecked(locked)
        self.btn_ae_lock.setText("● AE/AF Locked" if locked else "AE/AF Lock")
        for combo, val, fmt in (
            (self.combo_iso, active_iso, format_iso),
            (self.combo_filmsim, p.film_sim, format_film_sim),
            (self.combo_wb, p.white_balance, format_wb),
            (self.combo_delay, p.capture_delay, format_delay),
        ):
            self._select_value(combo, val, fmt)
        is_kelvin = p.white_balance == 0x800B
        self._set_kelvin_visible(is_kelvin)
        if is_kelvin and p.color_temp and not self.slider_kelvin.isSliderDown() and not self._kelvin_timer.isActive():
            step = max(25, min(100, int(round(p.color_temp / 100))))
            self.slider_kelvin.blockSignals(True)
            self.slider_kelvin.setValue(step)
            self.slider_kelvin.blockSignals(False)
            self.lbl_kelvin.setText(f"{step * 100} K")
        q_str = format_image_quality(p.image_quality) if p.image_quality else ""
        a_str = format_image_aspect(p.image_aspect) if p.image_aspect else ""
        self.lbl_ro_quality.setText(" · ".join(x for x in (q_str, a_str) if x) or "-")
        self.lbl_ro_movie.setText(format_iso(p.movie_iso) if p.movie_iso else "-")
        self.lbl_ro_focus.setText(format_focus_mode(p.focus_mode) if p.focus_mode else "-")
        self.lbl_ro_flash.setText(format_flash_mode(p.flash_mode) if p.flash_mode else "-")
        media_parts: list[str] = []
        if p.movie_remaining > 0:
            media_parts.append(f"REC {p.movie_remaining // 60}m")
        if p.shots_remaining > 0:
            media_parts.append(f"{p.shots_remaining} shots")
        if p.num_objects > 0:
            media_parts.append(f"{p.num_objects} files")
        self.lbl_ro_media.setText(" · ".join(media_parts) or "-")
        has_eye = p.face_detection >= 0 or p.eye_af_mode >= 0
        self.lbl_ro_eye_title.setVisible(has_eye)
        self.lbl_ro_eye.setVisible(has_eye)
        if has_eye:
            eye_parts = []
            if p.face_detection >= 0:
                eye_parts.append("Face ON" if p.face_detection else "Face OFF")
            if p.eye_af_mode >= 0:
                eye_parts.append(f"Eye 0x{p.eye_af_mode:X}" if p.eye_af_mode else "Eye OFF")
            self.lbl_ro_eye.setText(" · ".join(eye_parts))
        mf = p.movie_transparent_frame
        show_mf = bool(p.movie_mode and mf is not None and mf.width > 0 and mf.height > 0)
        self.lbl_ro_mframe_title.setVisible(show_mf)
        self.lbl_ro_mframe.setVisible(show_mf)
        if show_mf and mf is not None:
            ar = mf.width / max(1, mf.height) * (3.0 / 2.0)
            ar_txt = "16:9" if abs(ar - 16 / 9) < 0.08 else ("17:9" if abs(ar - 17 / 9) < 0.08 else f"{mf.width}×{mf.height}")
            self.lbl_ro_mframe.setText(f"{ar_txt} ({100 - mf.alpha}% mask)")
        self.lv.movie_crop_frame = mf.as_tuple() if (p.movie_mode and mf is not None and mf.is_active) else None
        st = p.af_status
        col = {2: OK, 3: ERR, 1: WARN}.get(st, FG_MUTED)
        self.lbl_af_status.setText(f"<span style='color:{col}'>AF {format_af_status(st) if st else 'idle'}</span>")
        self.lv.af_cols, self.lv.af_rows = p.focus_grid
        if p.focus_point != self._last_cam_fp:
            self._last_cam_fp = p.focus_point
            fx, fy = p.focus_xy
            if fx and fy:
                self.lv.af_point = (fx, fy)
                self.lv.af_pending = (0, 0)
        fx, fy = self.lv.af_point if self.lv.af_point != (0, 0) else ((p.focus_grid[0] + 1) // 2, (p.focus_grid[1] + 1) // 2)
        self.lv.af_status = st
        self.lbl_af_point.setText(f"Point: {fx},{fy}  ({p.focus_grid[0]}x{p.focus_grid[1]})" if fx else f"Point: -  ({p.focus_grid[0]}x{p.focus_grid[1]})")
        ae_prefix = "AE-L   " if locked else ""
        self.lv.hud_left = f"{ae_prefix}ISO {iso}   {fnum}   {ss}   {ev}"
        self.lv.hud_right = f"{format_film_sim(p.film_sim) if p.film_sim else ''}   BAT {format_battery(p.battery)}"
        self.lv.rec = p.movie_recording
        if self._lv_thread:
            self._lv_thread.roi = self.lv.af_roi_norm()
        self.lv.update()

    # ------------------------------------------------------------ capture
    def shoot(self) -> None:
        mode = self.combo_trigger.currentIndex()
        if mode == 2 or (mode == 0 and not self.ptp.connected):
            if self.send_ble("shutter"):
                self.status("BLE shutter fired", 2500)
            return
        self.capture_ptp_async(autofocus=self.chk_af_before.isChecked())

    def capture_ptp_async(self, autofocus: bool = True, on_done: Callable[[bool], None] | None = None) -> None:
        if not self._ptp_ready():
            if on_done:
                on_done(False)
            return
        self.btn_shutter.setEnabled(False)
        if self._lv_thread is not None:
            self._lv_thread.capturing = True
            self._lv_thread.reset_stall_timer()

        def done(_r: object, err: str) -> None:
            self.btn_shutter.setEnabled(True)
            if self._lv_thread is not None:
                self._lv_thread.capturing = False
                self._lv_thread.reset_stall_timer()
            if err:
                self.append_log(f"Capture error: {err}")
                self.status("Capture failed", 4000)
            else:
                self.status("📸 Captured", 2500)
                self._update_prop_ui()
            if on_done:
                on_done(not err)

        self._run_task(lambda: self.ptp.capture_photo(autofocus=autofocus), done, "capture")

    def _tick_rec_timer(self) -> None:
        if not self.ptp.movie_recording:
            self._rec_timer.stop()
            self.lv.rec_text = "REC"
            self.lv.update()
            return
        sec = max(0, int(time.monotonic() - self._rec_started_t))
        self.lv.rec_text = f"REC {sec // 60:02d}:{sec % 60:02d}"
        self.lbl_movie_state.setText(f"<span style='color:{ERR}'>● {self.lv.rec_text}</span>")
        self.lv.update()

    def set_movie_mode_async(self, movie: bool) -> None:
        if not self._ptp_ready():
            self.btn_mode_still.setChecked(not self.ptp.movie_mode)
            self.btn_mode_movie.setChecked(self.ptp.movie_mode)
            return
        if self.ptp.movie_recording:
            self.status("Stop recording before switching mode", 3000)
            self._update_prop_ui()
            return
        self.status("Switching to Movie mode…" if movie else "Switching to Still mode…")

        def done(_r: object, err: str) -> None:
            if err:
                self.append_log(f"Mode switch error: {err}")
                self.status("Mode switch failed", 3000)
            else:
                self._populate_prop_combos()
                self.status("🎬 Movie mode" if self.ptp.movie_mode else "📷 Still mode", 2500)
            self._update_prop_ui()

        self._run_task(lambda: self.ptp.set_movie_mode(movie, log_cb=self.append_log), done, "mode")

    def toggle_movie_async(self) -> None:
        if not self._ptp_ready():
            self.btn_rec.setChecked(False)
            return
        start = not self.ptp.movie_recording
        self.append_log(f"Movie REC: {'starting' if start else 'stopping'}…")

        def done(_r: object, err: str) -> None:
            if err:
                self.append_log(f"Movie error: {err}")
            else:
                self.append_log(
                    f"Movie REC {'started' if self.ptp.movie_recording else 'stopped'} (MovieMode={self.ptp.movie_mode}, Objects={self.ptp.num_objects})."
                )
            if self.ptp.movie_recording:
                self._rec_started_t = time.monotonic()
                self.lv.rec_text = "REC 00:00"
                self._rec_timer.start()
            else:
                self._rec_timer.stop()
                self.lv.rec_text = "REC"
            self.btn_rec.setChecked(self.ptp.movie_recording)
            self._populate_prop_combos()
            self._update_prop_ui()

        self._run_task(
            (lambda: self.ptp.start_movie(log_cb=self.append_log))
            if start
            else (lambda: self.ptp.stop_movie(log_cb=self.append_log)),
            done,
            "movie",
        )


def main() -> int:
    return run_app(LiveViewWindow, "X100VI Studio", "crash_liveview.log")


if __name__ == "__main__":
    raise SystemExit(main())
