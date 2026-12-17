"""Visual Fuji Recipe Studio — .FP1 XML editor & USB X-Processor 5 RAW converter."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Callable

from PySide6 import QtCore, QtGui, QtWidgets

import fuji_fp1
from ui_widgets import ACCENT, ERR, OK, STYLESHEET, Card, apply_dark_titlebar
from workers import TaskWorker

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Curated X-Trans V / X100VI recipe presets for instant 1-click starting points.
RECIPE_PRESETS: dict[str, dict[str, object]] = {
    "— Select Preset —": {},
    "REALA ACE Everyday": {
        "film": 20, "dr": 200, "grain": ("OFF", "SMALL"), "chrome": 2, "chrome_blue": 1,
        "wb_mode": 2, "wb_r": 1, "wb_b": -1, "hl": -5, "sh": -5, "color": 10, "sharp": 0, "nr": 0x4000, "clarity": 0,
    },
    "Kodak Portra 400 (Classic Chrome)": {
        "film": 11, "dr": 400, "grain": ("STRONG", "SMALL"), "chrome": 3, "chrome_blue": 1,
        "wb_mode": 0x8007, "kelvin": 5200, "wb_r": 2, "wb_b": -5,
        "hl": -10, "sh": -20, "color": 20, "sharp": -20, "nr": 0x8000, "clarity": -20,
    },
    "Kodachrome 64 (Classic Chrome)": {
        "film": 11, "dr": 200, "grain": ("WEAK", "SMALL"), "chrome": 3, "chrome_blue": 1,
        "wb_mode": 4, "wb_r": 2, "wb_b": -5, "hl": 10, "sh": 5, "color": 20, "sharp": 10, "nr": 0x8000, "clarity": 10,
    },
    "Nostalgic Gold (Nostalgic Neg.)": {
        "film": 19, "dr": 400, "grain": ("WEAK", "LARGE"), "chrome": 2, "chrome_blue": 2,
        "wb_mode": 0x8007, "kelvin": 5600, "wb_r": 3, "wb_b": -4,
        "hl": -15, "sh": -5, "color": 20, "sharp": -10, "nr": 0x8000, "clarity": -20,
    },
    "Cinestill 800T (ETERNA)": {
        "film": 16, "dr": 400, "grain": ("WEAK", "LARGE"), "chrome": 3, "chrome_blue": 2,
        "wb_mode": 0x8007, "kelvin": 3200, "wb_r": -2, "wb_b": 3,
        "hl": -10, "sh": 10, "color": 20, "sharp": -10, "nr": 0x8000, "clarity": -30,
    },
    "Classic Negative Street": {
        "film": 17, "dr": 400, "grain": ("WEAK", "SMALL"), "chrome": 2, "chrome_blue": 2,
        "wb_mode": 2, "wb_r": 3, "wb_b": -3, "hl": -10, "sh": 10, "color": 10, "sharp": -10, "nr": 0x8000, "clarity": 0,
    },
    "Ilford HP5 Plus 400 (ACROS)": {
        "film": 12, "dr": 200, "grain": ("STRONG", "LARGE"), "chrome": 1, "chrome_blue": 0,
        "wb_mode": 4, "wb_r": 0, "wb_b": 0, "hl": 15, "sh": 20, "color": 0, "sharp": 10, "nr": 0x8000, "clarity": 10,
        "mono_wc": 20, "mono_mg": 0,
    },
}


class RecipeStudioDialog(QtWidgets.QDialog):
    """Interactive Fujifilm .FP1 Recipe Editor & USB X-Processor 5 RAW Converter."""

    def __init__(
        self,
        usb_exe: Path,
        default_dir: Path,
        log_cb: Callable[[str], None] | None = None,
        initial_raf: Path | None = None,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("FUJIFILM X100VI — Recipe Studio (.FP1 & USB Hardware RAW)")
        self.resize(1240, 820)
        self.setStyleSheet(STYLESHEET)
        apply_dark_titlebar(self)

        self.usb_exe = usb_exe
        self.default_dir = default_dir
        self._log_cb = log_cb
        self.profile = fuji_fp1.D185Profile.default_x100vi()
        self._base_d185_bytes: bytes | None = None
        self._raf_files: list[Path] = []
        self._preview_pix = QtGui.QPixmap()
        self._as_shot_pix = QtGui.QPixmap()
        self._showing_before = False
        self._worker: TaskWorker | None = None
        self._updating_ui = False

        self._build_ui()
        self._profile_to_ui()
        if initial_raf and initial_raf.exists():
            self._set_raf_files([initial_raf])

    def _log(self, msg: str) -> None:
        if self._log_cb:
            self._log_cb(f"[Recipe Studio] {msg}")

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        outer.setSpacing(10)

        # Top toolbar: recipe name, presets, load/save .FP1
        top = QtWidgets.QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(QtWidgets.QLabel("Recipe name:"))
        self.edit_name = QtWidgets.QLineEdit("X100VI Custom Recipe")
        self.edit_name.setMaximumWidth(220)
        top.addWidget(self.edit_name)

        top.addSpacing(8)
        top.addWidget(QtWidgets.QLabel("Preset:"))
        self.combo_preset = QtWidgets.QComboBox()
        for k in RECIPE_PRESETS:
            self.combo_preset.addItem(k)
        self.combo_preset.activated.connect(self._on_preset_chosen)
        top.addWidget(self.combo_preset)

        self.btn_load_fp1 = QtWidgets.QPushButton("📂 Load .FP1…")
        self.btn_load_fp1.clicked.connect(self._load_fp1)
        self.btn_save_fp1 = QtWidgets.QPushButton("💾 Save .FP1…")
        self.btn_save_fp1.clicked.connect(self._save_fp1)
        self.btn_reset = QtWidgets.QPushButton("↺ Reset")
        self.btn_reset.clicked.connect(self._reset_profile)
        top.addWidget(self.btn_load_fp1)
        top.addWidget(self.btn_save_fp1)
        top.addWidget(self.btn_reset)
        top.addStretch(1)
        self.lbl_summary = QtWidgets.QLabel("")
        self.lbl_summary.setObjectName("muted")
        top.addWidget(self.lbl_summary)
        outer.addLayout(top)

        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)

        # Left column: RAF source, camera preview canvas, USB conversion actions
        left = QtWidgets.QWidget()
        lv = QtWidgets.QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 6, 0)
        lv.setSpacing(8)

        src_card = Card("USB Hardware RAW Engine (X-Processor 5)")
        hint = QtWidgets.QLabel(
            "Connect X100VI via USB in <b>USB RAW CONV./BACKUP RESTORE</b> mode to render previews & full-res JPEGs/TIFFs on the camera's own processor."
        )
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        src_card.body.addWidget(hint)

        raf_row = QtWidgets.QHBoxLayout()
        self.edit_raf = QtWidgets.QLineEdit()
        self.edit_raf.setReadOnly(True)
        self.edit_raf.setPlaceholderText("Select one or more .RAF files…")
        self.btn_pick_raf = QtWidgets.QPushButton("Select .RAF(s)…")
        self.btn_pick_raf.clicked.connect(self._pick_rafs)
        self.btn_read_usb = QtWidgets.QPushButton("📥 Read As-Shot from Camera")
        self.btn_read_usb.setToolTip("Upload active .RAF over USB, read its exact 0xD185 recipe + camera preview")
        self.btn_read_usb.clicked.connect(self._read_from_camera_usb)
        raf_row.addWidget(self.edit_raf, 1)
        raf_row.addWidget(self.btn_pick_raf)
        raf_row.addWidget(self.btn_read_usb)
        src_card.body.addLayout(raf_row)
        lv.addWidget(src_card)

        self.preview_lbl = QtWidgets.QLabel(
            "No hardware preview yet.\n\n"
            "1. You can edit & save .FP1 recipes offline anytime.\n"
            "2. To render a .RAF on the X100VI's X-Processor 5, connect USB in\n"
            "   'USB RAW CONV./BACKUP RESTORE' mode and press  ⚡ Hardware Preview."
        )
        self.preview_lbl.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.preview_lbl.setMinimumSize(520, 380)
        self.preview_lbl.setStyleSheet("background:#0A0B0D; border:none; border-radius:12px; color:#7A7D85; padding:16px;")
        lv.addWidget(self.preview_lbl, 1)

        act_row = QtWidgets.QHBoxLayout()
        act_row.setSpacing(8)
        act_row.addWidget(QtWidgets.QLabel("Output:"))
        self.combo_out_fmt = QtWidgets.QComboBox()
        self.combo_out_fmt.addItem("JPEG Fine (.JPG)", ("JPG", "Fine"))
        self.combo_out_fmt.addItem("JPEG Normal (.JPG)", ("JPG", "Normal"))
        self.combo_out_fmt.addItem("TIFF 8-bit (.TIF)", ("TIF", "Fine"))
        self.combo_out_fmt.addItem("TIFF 16-bit (.TIF)", ("TIF_16BIT", "Fine"))
        self.combo_out_fmt.currentIndexChanged.connect(self._sync_ui_to_profile)
        act_row.addWidget(self.combo_out_fmt)

        self.btn_before_after = QtWidgets.QPushButton("👁 Compare As-Shot")
        self.btn_before_after.setCheckable(True)
        self.btn_before_after.setEnabled(False)
        self.btn_before_after.toggled.connect(self._toggle_before_after)
        act_row.addWidget(self.btn_before_after)

        act_row.addStretch(1)
        self.btn_preview_usb = QtWidgets.QPushButton("⚡ Hardware Preview (USB)")
        self.btn_preview_usb.clicked.connect(self._run_preview_usb)
        self.btn_convert_usb = QtWidgets.QPushButton("💾 Convert & Save…")
        self.btn_convert_usb.setObjectName("primary")
        self.btn_convert_usb.clicked.connect(self._run_convert_usb)
        act_row.addWidget(self.btn_preview_usb)
        act_row.addWidget(self.btn_convert_usb)
        lv.addLayout(act_row)

        self.lbl_status = QtWidgets.QLabel("Ready — edit recipe parameters on the right.")
        self.lbl_status.setObjectName("muted")
        lv.addWidget(self.lbl_status)
        split.addWidget(left)

        # Right column: scrollable recipe parameter cards
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(450)
        scroll.setMaximumWidth(520)
        right = QtWidgets.QWidget()
        rv = QtWidgets.QVBoxLayout(right)
        rv.setContentsMargins(4, 0, 4, 0)
        rv.setSpacing(10)

        # Card 1: Film Simulation, Grain, Chrome
        c_film = Card("Film & Grain")
        f1 = QtWidgets.QFormLayout()
        f1.setVerticalSpacing(6)
        self.combo_film = QtWidgets.QComboBox()
        for val, _xk, ui_name in fuji_fp1.FILM_SIM_UI:
            self.combo_film.addItem(ui_name, val)
        self.combo_film.currentIndexChanged.connect(self._sync_ui_to_profile)
        f1.addRow("Film Simulation", self.combo_film)

        self.combo_grain_eff = QtWidgets.QComboBox()
        for k in ("OFF", "WEAK", "STRONG"):
            self.combo_grain_eff.addItem(k.title(), k)
        self.combo_grain_size = QtWidgets.QComboBox()
        for k in ("SMALL", "LARGE"):
            self.combo_grain_size.addItem(k.title(), k)
        self.combo_grain_eff.currentIndexChanged.connect(self._sync_ui_to_profile)
        self.combo_grain_size.currentIndexChanged.connect(self._sync_ui_to_profile)
        g_row = QtWidgets.QHBoxLayout()
        g_row.addWidget(self.combo_grain_eff, 1)
        g_row.addWidget(self.combo_grain_size, 1)
        f1.addRow("Grain Effect / Size", g_row)

        self.combo_chrome = QtWidgets.QComboBox()
        for label_txt, val in (("Off", 1), ("Weak", 2), ("Strong", 3)):
            self.combo_chrome.addItem(label_txt, val)
        self.combo_chrome.currentIndexChanged.connect(self._sync_ui_to_profile)
        f1.addRow("Color Chrome Effect", self.combo_chrome)

        self.combo_chrome_blue = QtWidgets.QComboBox()
        for label_txt, val in (("Off", 0), ("Weak", 1), ("Strong", 2)):
            self.combo_chrome_blue.addItem(label_txt, val)
        self.combo_chrome_blue.currentIndexChanged.connect(self._sync_ui_to_profile)
        f1.addRow("Color Chrome FX Blue", self.combo_chrome_blue)
        c_film.body.addLayout(f1)
        rv.addWidget(c_film)

        # Card 2: White Balance
        c_wb = Card("White Balance")
        f2 = QtWidgets.QFormLayout()
        f2.setVerticalSpacing(6)
        self.combo_wb = QtWidgets.QComboBox()
        for val, _xk, ui_name in fuji_fp1.WB_MODE_UI:
            self.combo_wb.addItem(ui_name, val)
        self.combo_wb.currentIndexChanged.connect(self._sync_ui_to_profile)
        f2.addRow("White Balance", self.combo_wb)

        self.sl_kelvin, self.lb_kelvin, k_lay = self._make_slider(25, 100, 50, lambda v: f"{v * 100} K")
        f2.addRow("Color Temp", k_lay)
        self.sl_wb_r, self.lb_wb_r, r_lay = self._make_slider(-9, 9, 0, lambda v: f"R {v:+d}")
        f2.addRow("WB Shift Red", r_lay)
        self.sl_wb_b, self.lb_wb_b, b_lay = self._make_slider(-9, 9, 0, lambda v: f"B {v:+d}")
        f2.addRow("WB Shift Blue", b_lay)
        c_wb.body.addLayout(f2)
        rv.addWidget(c_wb)

        # Card 3: Tone, Color & Detail
        c_tone = Card("Tone, Color & Detail")
        f3 = QtWidgets.QFormLayout()
        f3.setVerticalSpacing(6)

        self.combo_ev = QtWidgets.QComboBox()
        for val, _xk, ui_name in fuji_fp1.EV_UI:
            self.combo_ev.addItem(ui_name, val)
        self.combo_ev.currentIndexChanged.connect(self._sync_ui_to_profile)
        f3.addRow("Push / Pull EV", self.combo_ev)

        self.combo_dr = QtWidgets.QComboBox()
        for val, txt in ((100, "DR100%"), (200, "DR200%"), (400, "DR400%")):
            self.combo_dr.addItem(txt, val)
        self.combo_dr.currentIndexChanged.connect(self._sync_ui_to_profile)
        self.combo_drp = QtWidgets.QComboBox()
        for val, txt in ((0, "D-Range Prio: Off"), (1, "D-Range Prio: Weak"), (2, "D-Range Prio: Strong")):
            self.combo_drp.addItem(txt, val)
        self.combo_drp.currentIndexChanged.connect(self._sync_ui_to_profile)
        dr_row = QtWidgets.QHBoxLayout()
        dr_row.addWidget(self.combo_dr, 1)
        dr_row.addWidget(self.combo_drp, 1)
        f3.addRow("Dynamic Range", dr_row)

        # Highlight & Shadow: -2.0 .. +4.0 in 0.5 steps -> slider -4 .. +8 (value * 5 = x10)
        self.sl_hl, self.lb_hl, hl_lay = self._make_slider(-4, 8, 0, lambda v: f"{v * 0.5:+.1f}")
        f3.addRow("Highlight Tone", hl_lay)
        self.sl_sh, self.lb_sh, sh_lay = self._make_slider(-4, 8, 0, lambda v: f"{v * 0.5:+.1f}")
        f3.addRow("Shadow Tone", sh_lay)
        self.sl_col, self.lb_col, col_lay = self._make_slider(-4, 4, 0, lambda v: f"{v:+d}")
        f3.addRow("Color", col_lay)
        self.sl_shp, self.lb_shp, shp_lay = self._make_slider(-4, 4, 0, lambda v: f"{v:+d}")
        f3.addRow("Sharpness", shp_lay)
        self.sl_nr, self.lb_nr, nr_lay = self._make_slider(-4, 4, 0, lambda v: f"{v:+d}")
        f3.addRow("High ISO NR", nr_lay)
        self.sl_clr, self.lb_clr, clr_lay = self._make_slider(-5, 5, 0, lambda v: f"{v:+d}")
        f3.addRow("Clarity", clr_lay)
        c_tone.body.addLayout(f3)
        rv.addWidget(c_tone)

        # Card 4: Monochrome Toning & Optics
        c_opt = Card("Monochrome Toning & Optics")
        f4 = QtWidgets.QFormLayout()
        f4.setVerticalSpacing(6)
        self.sl_mwc, self.lb_mwc, mwc_lay = self._make_slider(-18, 18, 0, lambda v: f"WC {v:+d}")
        f4.addRow("Mono Warm / Cool", mwc_lay)
        self.sl_mmg, self.lb_mmg, mmg_lay = self._make_slider(-18, 18, 0, lambda v: f"MG {v:+d}")
        f4.addRow("Mono Mag. / Green", mmg_lay)

        self.combo_lmo = QtWidgets.QComboBox()
        self.combo_lmo.addItem("ON", 1)
        self.combo_lmo.addItem("OFF", 2)
        self.combo_lmo.currentIndexChanged.connect(self._sync_ui_to_profile)
        self.combo_cs = QtWidgets.QComboBox()
        self.combo_cs.addItem("sRGB", 1)
        self.combo_cs.addItem("Adobe RGB", 2)
        self.combo_cs.currentIndexChanged.connect(self._sync_ui_to_profile)
        opt_row = QtWidgets.QHBoxLayout()
        opt_row.addWidget(QtWidgets.QLabel("LMO:"))
        opt_row.addWidget(self.combo_lmo, 1)
        opt_row.addWidget(QtWidgets.QLabel("Space:"))
        opt_row.addWidget(self.combo_cs, 1)
        f4.addRow("Optics / Color", opt_row)
        c_opt.body.addLayout(f4)
        rv.addWidget(c_opt)

        rv.addStretch(1)
        scroll.setWidget(right)
        split.addWidget(scroll)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        outer.addWidget(split, 1)

    def _make_slider(
        self, mn: int, mx: int, val: int, fmt: Callable[[int], str]
    ) -> tuple[QtWidgets.QSlider, QtWidgets.QLabel, QtWidgets.QHBoxLayout]:
        sl = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        sl.setRange(mn, mx)
        sl.setValue(val)
        lb = QtWidgets.QLabel(fmt(val))
        lb.setObjectName("value")
        lb.setMinimumWidth(64)
        lb.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        sl.valueChanged.connect(lambda v, l=lb, f=fmt: (l.setText(f(v)), self._sync_ui_to_profile()))
        lay = QtWidgets.QHBoxLayout()
        lay.setSpacing(6)
        lay.addWidget(sl, 1)
        lay.addWidget(lb)
        return sl, lb, lay

    # ------------------------------------------------------- Profile <-> UI
    @staticmethod
    def _set_combo_data(cb: QtWidgets.QComboBox, data: object) -> None:
        idx = cb.findData(data)
        if idx >= 0:
            cb.setCurrentIndex(idx)

    def _profile_to_ui(self) -> None:
        self._updating_ui = True
        try:
            p = self.profile
            self._set_combo_data(self.combo_film, p.get(fuji_fp1.IDX_FILM_SIMULATION) or 1)
            ge, gs = fuji_fp1.decode_grain(p.get(fuji_fp1.IDX_GRAIN_EFFECT_AND_SIZE) or 1)
            self._set_combo_data(self.combo_grain_eff, ge)
            self._set_combo_data(self.combo_grain_size, gs)
            self._set_combo_data(self.combo_chrome, p.get(fuji_fp1.IDX_CHROME_EFFECT) or 1)
            self._set_combo_data(self.combo_chrome_blue, p.get(fuji_fp1.IDX_COLOR_CHROME_BLUE))

            wb_sc = p.get(fuji_fp1.IDX_WB_SHOOT_COND) or 1
            wb_val = 0 if wb_sc == 1 else p.get(fuji_fp1.IDX_WB_MODE)
            self._set_combo_data(self.combo_wb, wb_val)
            kelvin = max(2500, min(10000, p.get(fuji_fp1.IDX_WB_COLOR_TEMP) or 5000))
            self.sl_kelvin.setValue(int(round(kelvin / 100)))
            self.sl_wb_r.setValue(max(-9, min(9, p.get_signed(fuji_fp1.IDX_WB_SHIFT_R))))
            self.sl_wb_b.setValue(max(-9, min(9, p.get_signed(fuji_fp1.IDX_WB_SHIFT_B))))

            ev_s = p.get_signed(fuji_fp1.IDX_EXPOSURE_BIAS)
            nearest_ev = min(fuji_fp1.EV_UI, key=lambda it: abs(it[0] - ev_s))[0]
            self._set_combo_data(self.combo_ev, nearest_ev)
            self._set_combo_data(self.combo_dr, p.get(fuji_fp1.IDX_DYNAMIC_RANGE) or 100)
            self._set_combo_data(self.combo_drp, min(2, p.get(fuji_fp1.IDX_WIDE_D_RANGE)))

            self.sl_hl.setValue(max(-4, min(8, int(round(p.get_signed(fuji_fp1.IDX_HIGHLIGHT_TONE) / 5)))))
            self.sl_sh.setValue(max(-4, min(8, int(round(p.get_signed(fuji_fp1.IDX_SHADOW_TONE) / 5)))))
            self.sl_col.setValue(max(-4, min(4, int(round(p.get_signed(fuji_fp1.IDX_COLOR) / 10)))))
            self.sl_shp.setValue(max(-4, min(4, int(round(p.get_signed(fuji_fp1.IDX_SHARPNESS) / 10)))))
            nr_val = p.get(fuji_fp1.IDX_NOISE_REDUCTION)
            nr_step = next((i - 4 for i, (v, _x, _u) in enumerate(fuji_fp1.NR_UI) if v == nr_val), 0)
            self.sl_nr.setValue(nr_step)
            self.sl_clr.setValue(max(-5, min(5, int(round(p.get_signed(fuji_fp1.IDX_CLARITY) / 10)))))

            self.sl_mwc.setValue(max(-18, min(18, int(round(p.get_signed(fuji_fp1.IDX_BLACK_IMAGE_TONE) / 10)))))
            self.sl_mmg.setValue(max(-18, min(18, int(round(p.get_signed(fuji_fp1.IDX_MONO_COLOR_RG) / 10)))))
            self._set_combo_data(self.combo_lmo, p.get(fuji_fp1.IDX_LENS_MODULATION) or 1)
            self._set_combo_data(self.combo_cs, p.get(fuji_fp1.IDX_COLOR_SPACE) or 1)
        finally:
            self._updating_ui = False
        self._update_control_states()

    def _sync_ui_to_profile(self, *_a: object) -> None:
        if self._updating_ui:
            return
        p = self.profile
        p.set(fuji_fp1.IDX_SHOOTING_CONDITION, fuji_fp1.SHOOTING_COND["OFF"])
        ft, iq = self.combo_out_fmt.currentData() or ("JPG", "Fine")
        p.set(fuji_fp1.IDX_FILE_TYPE, fuji_fp1.FILE_TYPES[ft])
        p.set(fuji_fp1.IDX_IMAGE_QUALITY, fuji_fp1.IMAGE_QUALITIES[iq])

        p.set(fuji_fp1.IDX_FILM_SIMULATION, int(self.combo_film.currentData() or 1))
        ge = str(self.combo_grain_eff.currentData() or "OFF")
        gs = str(self.combo_grain_size.currentData() or "SMALL")
        p.set(fuji_fp1.IDX_GRAIN_EFFECT_AND_SIZE, fuji_fp1.encode_grain(ge, gs))
        p.set(fuji_fp1.IDX_CHROME_EFFECT, int(self.combo_chrome.currentData() or 1))
        p.set(fuji_fp1.IDX_COLOR_CHROME_BLUE, int(self.combo_chrome_blue.currentData() or 0))

        wb_val = int(self.combo_wb.currentData() or 0)
        if wb_val == 0:
            p.set(fuji_fp1.IDX_WB_SHOOT_COND, fuji_fp1.SHOOTING_COND["ON"])
        else:
            p.set(fuji_fp1.IDX_WB_SHOOT_COND, fuji_fp1.SHOOTING_COND["OFF"])
            p.set(fuji_fp1.IDX_WB_MODE, wb_val)
        p.set(fuji_fp1.IDX_WB_COLOR_TEMP, self.sl_kelvin.value() * 100)
        p.set(fuji_fp1.IDX_WB_SHIFT_R, self.sl_wb_r.value())
        p.set(fuji_fp1.IDX_WB_SHIFT_B, self.sl_wb_b.value())

        p.set(fuji_fp1.IDX_EXPOSURE_BIAS, int(self.combo_ev.currentData() or 0))
        p.set(fuji_fp1.IDX_DYNAMIC_RANGE, int(self.combo_dr.currentData() or 100))
        p.set(fuji_fp1.IDX_WIDE_D_RANGE, int(self.combo_drp.currentData() or 0))

        p.set(fuji_fp1.IDX_HIGHLIGHT_TONE, self.sl_hl.value() * 5)
        p.set(fuji_fp1.IDX_SHADOW_TONE, self.sl_sh.value() * 5)
        p.set(fuji_fp1.IDX_COLOR, self.sl_col.value() * 10)
        p.set(fuji_fp1.IDX_SHARPNESS, self.sl_shp.value() * 10)
        nr_idx = max(0, min(8, self.sl_nr.value() + 4))
        p.set(fuji_fp1.IDX_NOISE_REDUCTION, fuji_fp1.NR_UI[nr_idx][0])
        p.set(fuji_fp1.IDX_CLARITY, self.sl_clr.value() * 10)

        p.set(fuji_fp1.IDX_BLACK_IMAGE_TONE, self.sl_mwc.value() * 10)
        p.set(fuji_fp1.IDX_MONO_COLOR_RG, self.sl_mmg.value() * 10)
        p.set(fuji_fp1.IDX_LENS_MODULATION, int(self.combo_lmo.currentData() or 1))
        p.set(fuji_fp1.IDX_COLOR_SPACE, int(self.combo_cs.currentData() or 1))
        self._update_control_states()

    def _update_control_states(self) -> None:
        ge = str(self.combo_grain_eff.currentData() or "OFF")
        self.combo_grain_size.setEnabled(ge != "OFF")
        wb_val = int(self.combo_wb.currentData() or 0)
        self.sl_kelvin.setEnabled(wb_val == 0x8007)
        film = int(self.combo_film.currentData() or 1)
        is_mono = film in (6, 7, 8, 9, 12, 13, 14, 15)
        self.sl_mwc.setEnabled(is_mono)
        self.sl_mmg.setEnabled(is_mono)
        self.sl_col.setEnabled(not is_mono and film != 10)
        self.lbl_summary.setText(self.profile.summary())

    # ------------------------------------------------------- Presets & .FP1
    def _on_preset_chosen(self, idx: int) -> None:
        name = self.combo_preset.itemText(idx)
        cfg = RECIPE_PRESETS.get(name)
        if not cfg:
            return
        p = self.profile
        p.set(fuji_fp1.IDX_SHOOTING_CONDITION, fuji_fp1.SHOOTING_COND["OFF"])
        p.set(fuji_fp1.IDX_FILM_SIMULATION, int(cfg.get("film", 1)))  # type: ignore[arg-type]
        p.set(fuji_fp1.IDX_DYNAMIC_RANGE, int(cfg.get("dr", 100)))  # type: ignore[arg-type]
        p.set(fuji_fp1.IDX_WIDE_D_RANGE, 0)
        ge, gs = cfg.get("grain", ("OFF", "SMALL"))  # type: ignore[misc]
        p.set(fuji_fp1.IDX_GRAIN_EFFECT_AND_SIZE, fuji_fp1.encode_grain(str(ge), str(gs)))
        p.set(fuji_fp1.IDX_CHROME_EFFECT, int(cfg.get("chrome", 1)))  # type: ignore[arg-type]
        p.set(fuji_fp1.IDX_COLOR_CHROME_BLUE, int(cfg.get("chrome_blue", 0)))  # type: ignore[arg-type]
        wbm = int(cfg.get("wb_mode", 2))  # type: ignore[arg-type]
        p.set(fuji_fp1.IDX_WB_SHOOT_COND, fuji_fp1.SHOOTING_COND["ON" if wbm == 0 else "OFF"])
        if wbm:
            p.set(fuji_fp1.IDX_WB_MODE, wbm)
        if "kelvin" in cfg:
            p.set(fuji_fp1.IDX_WB_COLOR_TEMP, int(cfg["kelvin"]))  # type: ignore[arg-type]
        p.set(fuji_fp1.IDX_WB_SHIFT_R, int(cfg.get("wb_r", 0)))  # type: ignore[arg-type]
        p.set(fuji_fp1.IDX_WB_SHIFT_B, int(cfg.get("wb_b", 0)))  # type: ignore[arg-type]
        p.set(fuji_fp1.IDX_HIGHLIGHT_TONE, int(cfg.get("hl", 0)))  # type: ignore[arg-type]
        p.set(fuji_fp1.IDX_SHADOW_TONE, int(cfg.get("sh", 0)))  # type: ignore[arg-type]
        p.set(fuji_fp1.IDX_COLOR, int(cfg.get("color", 0)))  # type: ignore[arg-type]
        p.set(fuji_fp1.IDX_SHARPNESS, int(cfg.get("sharp", 0)))  # type: ignore[arg-type]
        p.set(fuji_fp1.IDX_NOISE_REDUCTION, int(cfg.get("nr", 0x2000)))  # type: ignore[arg-type]
        p.set(fuji_fp1.IDX_CLARITY, int(cfg.get("clarity", 0)))  # type: ignore[arg-type]
        p.set(fuji_fp1.IDX_BLACK_IMAGE_TONE, int(cfg.get("mono_wc", 0)))  # type: ignore[arg-type]
        p.set(fuji_fp1.IDX_MONO_COLOR_RG, int(cfg.get("mono_mg", 0)))  # type: ignore[arg-type]
        self.edit_name.setText(name)
        self._profile_to_ui()
        self.lbl_status.setText(f"Loaded preset: {name}")

    def _reset_profile(self) -> None:
        if self._base_d185_bytes:
            self.profile = fuji_fp1.D185Profile.from_bytes(self._base_d185_bytes)
            self.lbl_status.setText("Reset to camera As-Shot 0xD185 profile.")
        else:
            self.profile = fuji_fp1.D185Profile.default_x100vi()
            self.lbl_status.setText("Reset to X100VI neutral defaults.")
        self.combo_preset.setCurrentIndex(0)
        self._profile_to_ui()

    def _load_fp1(self) -> None:
        fn, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Load Fujifilm .FP1 Recipe", str(self.default_dir), "Fuji Recipe (*.FP1 *.fp1 *.xml)"
        )
        if not fn:
            return
        try:
            self.profile.apply_fp1_xml(fn)
            self.edit_name.setText(Path(fn).stem)
            self._profile_to_ui()
            self.lbl_status.setText(f"Loaded .FP1: {Path(fn).name}")
            self._log(f"Loaded {fn}: {self.profile.summary()}")
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Invalid .FP1 File", f"Could not parse {fn}:\n{exc}")

    def _save_fp1(self) -> None:
        name = self.edit_name.text().strip() or "X100VI_Recipe"
        safe = "".join(c if (c.isalnum() or c in "-_ ") else "_" for c in name).strip() or "X100VI_Recipe"
        fn, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save Fujifilm .FP1 Recipe", str(self.default_dir / f"{safe}.FP1"), "Fuji Recipe (*.FP1)"
        )
        if not fn:
            return
        self._sync_ui_to_profile()
        self.profile.save_fp1_xml(fn, label=name)
        self.lbl_status.setText(f"Saved recipe -> {Path(fn).name}")
        self._log(f"Saved .FP1 -> {fn}")

    # ------------------------------------------------------- USB RAW Engine
    def _set_raf_files(self, files: list[Path]) -> None:
        self._raf_files = files
        if not files:
            self.edit_raf.clear()
        elif len(files) == 1:
            self.edit_raf.setText(str(files[0]))
        else:
            self.edit_raf.setText(f"{files[0].name}  (+{len(files) - 1} more .RAF files)")

    def _pick_rafs(self) -> None:
        fns, _ = QtWidgets.QFileDialog.getOpenFileNames(
            self, "Select Fujifilm .RAF File(s)", str(self.default_dir), "Fujifilm RAW (*.RAF *.raf)"
        )
        if fns:
            self._set_raf_files([Path(f) for f in fns])
            self._base_d185_bytes = None

    def _ensure_ready_for_usb(self) -> bool:
        if self._worker and self._worker.isRunning():
            self.lbl_status.setText("USB task already running — please wait…")
            return False
        if not self.usb_exe.exists():
            QtWidgets.QMessageBox.warning(self, "USB Helper Missing", f"{self.usb_exe.name} not found.")
            return False
        if not self._raf_files:
            self._pick_rafs()
        return bool(self._raf_files)

    def _set_busy(self, busy: bool, msg: str = "") -> None:
        for b in (self.btn_read_usb, self.btn_preview_usb, self.btn_convert_usb, self.btn_pick_raf):
            b.setEnabled(not busy)
        if msg:
            self.lbl_status.setText(msg)

    def _show_pixmap(self, pix: QtGui.QPixmap) -> None:
        if pix.isNull():
            return
        self.preview_lbl.setPixmap(
            pix.scaled(
                self.preview_lbl.size() - QtCore.QSize(12, 12),
                QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                QtCore.Qt.TransformationMode.SmoothTransformation,
            )
        )

    def resizeEvent(self, e: QtGui.QResizeEvent) -> None:
        super().resizeEvent(e)
        active = self._as_shot_pix if (self._showing_before and not self._as_shot_pix.isNull()) else self._preview_pix
        if not active.isNull():
            self._show_pixmap(active)

    def _toggle_before_after(self, show_before: bool) -> None:
        self._showing_before = show_before
        self.btn_before_after.setText("👁 Showing: As-Shot" if show_before else "👁 Compare As-Shot")
        self._show_pixmap(self._as_shot_pix if show_before else self._preview_pix)

    def _build_merged_d185(self, base_bytes: bytes) -> bytes:
        """Overlay current UI recipe settings onto the camera's own 0xD185 blob so unknown fields stay intact."""
        merged = fuji_fp1.D185Profile.from_bytes(base_bytes)
        with tempfile.NamedTemporaryFile("w", suffix=".fp1", delete=False, encoding="utf-8") as f:
            f.write(self.profile.to_fp1_xml(label=self.edit_name.text().strip() or "Recipe"))
            tmp_xml = Path(f.name)
        try:
            merged.apply_fp1_xml(tmp_xml)
        finally:
            tmp_xml.unlink(missing_ok=True)
        ft, iq = self.combo_out_fmt.currentData() or ("JPG", "Fine")
        merged.set(fuji_fp1.IDX_FILE_TYPE, fuji_fp1.FILE_TYPES[ft])
        merged.set(fuji_fp1.IDX_IMAGE_QUALITY, fuji_fp1.IMAGE_QUALITIES[iq])
        merged.set(fuji_fp1.IDX_SHOOTING_CONDITION, fuji_fp1.SHOOTING_COND["OFF"])
        return merged.to_bytes()

    def _read_from_camera_usb(self) -> None:
        if not self._ensure_ready_for_usb():
            return
        raf = self._raf_files[0]
        self._set_busy(True, f"Uploading {raf.name} over USB & reading As-Shot 0xD185…")

        def work() -> tuple[bytes, bytes]:
            with tempfile.TemporaryDirectory() as td:
                d185_p = Path(td) / "as_shot.bin"
                jpg_p = Path(td) / "as_shot.jpg"
                r = subprocess.run(
                    [str(self.usb_exe), "rawconv", str(raf), str(jpg_p), "--dump-d185", str(d185_p), "--preview"],
                    capture_output=True, text=True, errors="replace", creationflags=_NO_WINDOW, timeout=120,
                )
                if r.returncode != 0 or not d185_p.exists():
                    raise RuntimeError((r.stdout + "\n" + r.stderr).strip() or "USB read failed")
                return d185_p.read_bytes(), (jpg_p.read_bytes() if jpg_p.exists() else b"")

        def done(res: object, err: str) -> None:
            self._set_busy(False)
            if err:
                self.lbl_status.setText(f"USB error: {err}")
                self._log(f"USB read error: {err}")
                return
            d185_b, jpg_b = res  # type: ignore[misc]
            self._base_d185_bytes = d185_b
            self.profile = fuji_fp1.D185Profile.from_bytes(d185_b)
            self._profile_to_ui()
            if jpg_b:
                pix = QtGui.QPixmap()
                pix.loadFromData(jpg_b, "JPG")
                self._as_shot_pix = pix
                self._preview_pix = pix
                self._show_pixmap(pix)
            self.lbl_status.setText(f"Loaded As-Shot recipe & preview from {raf.name} via X100VI USB.")
            self._log(f"Read As-Shot 0xD185 from {raf.name}: {self.profile.summary()}")

        self._start_worker(work, done)

    def _run_preview_usb(self) -> None:
        if not self._ensure_ready_for_usb():
            return
        self._sync_ui_to_profile()
        raf = self._raf_files[0]
        self._set_busy(True, f"Rendering X-Processor 5 preview for {raf.name} over USB…")

        def work() -> tuple[bytes, bytes, bytes]:
            with tempfile.TemporaryDirectory() as td:
                as_shot_jpg = b""
                base_b = self._base_d185_bytes
                if not base_b:
                    d185_cur = Path(td) / "cur.bin"
                    prev0 = Path(td) / "prev0.jpg"
                    r0 = subprocess.run(
                        [str(self.usb_exe), "rawconv", str(raf), str(prev0), "--dump-d185", str(d185_cur), "--preview"],
                        capture_output=True, text=True, errors="replace", creationflags=_NO_WINDOW, timeout=120,
                    )
                    if r0.returncode != 0 or not d185_cur.exists():
                        raise RuntimeError((r0.stdout + "\n" + r0.stderr).strip() or "Failed to read camera 0xD185")
                    base_b = d185_cur.read_bytes()
                    if prev0.exists():
                        as_shot_jpg = prev0.read_bytes()

                d185_new = Path(td) / "new.bin"
                prev_new = Path(td) / "prev_new.jpg"
                # Force JPG for preview so QPixmap always decodes it
                merged = fuji_fp1.D185Profile.from_bytes(self._build_merged_d185(base_b))
                merged.set(fuji_fp1.IDX_FILE_TYPE, fuji_fp1.FILE_TYPES["JPG"])
                d185_new.write_bytes(merged.to_bytes())
                r1 = subprocess.run(
                    [str(self.usb_exe), "rawconv", str(raf), str(prev_new), "--d185", str(d185_new), "--preview"],
                    capture_output=True, text=True, errors="replace", creationflags=_NO_WINDOW, timeout=120,
                )
                if r1.returncode != 0 or not prev_new.exists():
                    raise RuntimeError((r1.stdout + "\n" + r1.stderr).strip() or "USB preview failed")
                return base_b, as_shot_jpg, prev_new.read_bytes()

        def done(res: object, err: str) -> None:
            self._set_busy(False)
            if err:
                self.lbl_status.setText(f"Preview failed: {err}")
                self._log(f"USB preview error: {err}")
                return
            base_b, as_shot_jpg, new_jpg = res  # type: ignore[misc]
            self._base_d185_bytes = base_b
            if as_shot_jpg:
                p0 = QtGui.QPixmap()
                p0.loadFromData(as_shot_jpg, "JPG")
                self._as_shot_pix = p0
            p1 = QtGui.QPixmap()
            p1.loadFromData(new_jpg, "JPG")
            self._preview_pix = p1
            self.btn_before_after.setEnabled(not self._as_shot_pix.isNull())
            self.btn_before_after.setChecked(False)
            self._show_pixmap(p1)
            self.lbl_status.setText(f"Hardware preview rendered ({len(new_jpg) // 1024} KB).")

        self._start_worker(work, done)

    def _run_convert_usb(self) -> None:
        if not self._ensure_ready_for_usb():
            return
        self._sync_ui_to_profile()
        ft, _iq = self.combo_out_fmt.currentData() or ("JPG", "Fine")
        ext = ".TIF" if ft.startswith("TIF") else ".JPG"

        if len(self._raf_files) == 1:
            raf = self._raf_files[0]
            out_fn, _ = QtWidgets.QFileDialog.getSaveFileName(
                self,
                "Save Converted Image",
                str(raf.with_name(f"{raf.stem}_recipe{ext}")),
                "TIFF (*.TIF *.tif)" if ext == ".TIF" else "JPEG (*.JPG *.jpg)",
            )
            if not out_fn:
                return
            jobs = [(raf, Path(out_fn))]
        else:
            out_dir = QtWidgets.QFileDialog.getExistingDirectory(
                self, f"Choose Output Folder for {len(self._raf_files)} Converted Files", str(self._raf_files[0].parent)
            )
            if not out_dir:
                return
            jobs = [(r, Path(out_dir) / f"{r.stem}_recipe{ext}") for r in self._raf_files]

        self._set_busy(True, f"Converting {len(jobs)} .RAF file(s) on X100VI X-Processor 5 over USB…")

        def work() -> list[Path]:
            saved: list[Path] = []
            with tempfile.TemporaryDirectory() as td:
                for idx, (src_raf, dst_path) in enumerate(jobs, 1):
                    d185_cur = Path(td) / f"cur_{idx}.bin"
                    prev_tmp = Path(td) / f"prev_{idx}.jpg"
                    r0 = subprocess.run(
                        [str(self.usb_exe), "rawconv", str(src_raf), str(prev_tmp), "--dump-d185", str(d185_cur), "--preview"],
                        capture_output=True, text=True, errors="replace", creationflags=_NO_WINDOW, timeout=120,
                    )
                    if r0.returncode != 0 or not d185_cur.exists():
                        raise RuntimeError(f"{src_raf.name}: " + ((r0.stdout + "\n" + r0.stderr).strip() or "Failed to read 0xD185"))
                    d185_new = Path(td) / f"new_{idx}.bin"
                    d185_new.write_bytes(self._build_merged_d185(d185_cur.read_bytes()))
                    r1 = subprocess.run(
                        [str(self.usb_exe), "rawconv", str(src_raf), str(dst_path), "--d185", str(d185_new)],
                        capture_output=True, text=True, errors="replace", creationflags=_NO_WINDOW, timeout=180,
                    )
                    if r1.returncode != 0 or not dst_path.exists():
                        raise RuntimeError(f"{src_raf.name}: " + ((r1.stdout + "\n" + r1.stderr).strip() or "RAW conversion failed"))
                    saved.append(dst_path)
            return saved

        def done(res: object, err: str) -> None:
            self._set_busy(False)
            if err:
                self.lbl_status.setText(f"Conversion error: {err}")
                self._log(f"USB conversion error: {err}")
                return
            saved: list[Path] = res  # type: ignore[assignment]
            if saved and saved[0].suffix.upper() in (".JPG", ".JPEG"):
                pix = QtGui.QPixmap(str(saved[0]))
                if not pix.isNull():
                    self._preview_pix = pix
                    self._show_pixmap(pix)
            msg = f"Saved {saved[0].name}" if len(saved) == 1 else f"Batch converted {len(saved)} files -> {saved[0].parent}"
            self.lbl_status.setText(f"✔ {msg}")
            self._log(msg)

        self._start_worker(work, done)

    def _start_worker(self, fn: Callable[[], object], on_done: Callable[[object, str], None]) -> None:
        w = TaskWorker(fn, "recipe_usb")
        self._worker = w
        w.result_signal.connect(on_done)
        w.finished.connect(w.deleteLater)
        w.start()
