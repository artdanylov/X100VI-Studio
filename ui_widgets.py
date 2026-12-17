"""Custom widgets + macOS × FUJIFILM XApp dark theme for X100VI Studio."""

from __future__ import annotations

import ctypes
import sys
from typing import Callable

from PySide6 import QtCore, QtGui, QtWidgets

from focus_assist import FocusAnalysis

# Color theme (macOS Sequoia Dark × FUJIFILM XApp + artdanylov.com burnt orange)
BG_ROOT = "#111214"        # macOS/XApp deep matte graphite canvas
BG_HEADER = "#16171A"      # Unified macOS toolbar & bottom status bar
BG_CARD = "#1B1C20"        # macOS inset-grouped rounded cards & dock bars
BG_CARD_ALT = "#212328"    # Nested tiles (ExposureTile, chips, mode cards)
BG_INPUT = "#23252A"       # Inputs, comboboxes
BG_WELL = "#0A0B0D"        # Viewfinder, gallery preview stage, histogram, log well
BG_BTN = "#26282E"         # Standard macOS dark button
BG_BTN_HOVER = "#30333B"
BG_BTN_PRESSED = "#1E2025"
BG_SEG_TRACK = "#121316"   # Recessed track for macOS segmented controls
BG_SEG_ACTIVE = "#2C2E35"  # Active segment pill inside segmented track
BORDER = "#24262C"         # Subtle dark internal ticks only (never white)
BORDER_INPUT = "#2C2E35"
BORDER_HOVER = "#3E414B"
FG_PRIMARY = "#F2F3F5"
FG_BRIGHT = "#FFFFFF"
FG_SECONDARY = "#AEAFB5"
FG_MUTED = "#7A7D85"

ACCENT = "#E85D1A"
ACCENT_HOVER = "#FF6E2E"
ACCENT_PRESSED = "#C94D12"
ACCENT_LIGHT = "#FF9149"
ACCENT_TINT = "#331A0D"
OK = "#30D158"             # Apple System Green / Fujifilm AF green
WARN = "#FF9F0A"           # Apple System Orange
ERR = "#FF453A"            # Apple System Red / Cinema REC red
IDLE = "#63666E"


def apply_dark_titlebar(window: QtWidgets.QWidget) -> None:
    """Enable dark mode title bar on Windows 10/11."""
    if sys.platform != "win32":
        return
    try:
        hwnd = int(window.winId())
        if not hwnd:
            return
        dark = ctypes.c_int(1)
        # DWMWA_USE_IMMERSIVE_DARK_MODE = 20 (Win10 2004+ / Win11), fallback 19
        res = ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark)
        )
        if res != 0:
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, 19, ctypes.byref(dark), ctypes.sizeof(dark)
            )
    except Exception:
        pass


STYLESHEET = f"""
* {{ font-family: 'SF Pro Text', 'SF Pro Display', 'Segoe UI Variable Text', 'Segoe UI', 'Inter', sans-serif; font-size: 9.5pt; }}
QMainWindow, QDialog, QWidget#root {{ background: {BG_ROOT}; color: {FG_PRIMARY}; }}
QWidget {{ color: {FG_PRIMARY}; }}
QFrame#header {{ background: {BG_HEADER}; border: none; }}
QLabel#brand {{ font-size: 12.5pt; font-weight: 700; letter-spacing: 0.4px; color: {FG_BRIGHT}; }}
QLabel#brandSub {{ background: {ACCENT_TINT}; color: {ACCENT_LIGHT}; font-size: 8pt; font-weight: 700; letter-spacing: 0.8px; border-radius: 6px; padding: 2px 7px; }}
QLabel#muted {{ color: {FG_MUTED}; }}
QLabel#value {{ font-family: 'SF Mono', 'Cascadia Mono', 'Consolas', monospace; font-size: 10.5pt; color: {FG_BRIGHT}; min-width: 74px; }}
QLabel#bigValue {{ font-family: 'SF Mono', 'Cascadia Mono', 'Consolas', monospace; font-size: 12.5pt; font-weight: 700; color: {FG_BRIGHT}; }}
QFrame#card {{ background: {BG_CARD}; border: none; border-radius: 14px; }}
QLabel#cardTitle {{ color: {FG_SECONDARY}; font-weight: 700; font-size: 8.5pt; letter-spacing: 1.1px; }}
QFrame#dockBar {{ background: {BG_CARD}; border: none; border-radius: 12px; }}
QFrame#expTile {{ background: {BG_CARD_ALT}; border: none; border-radius: 10px; }}
QLabel#dialCaption {{ color: {FG_MUTED}; font-size: 7.5pt; font-weight: 700; letter-spacing: 1px; }}
QLabel#dialValue {{ font-family: 'SF Mono', 'Cascadia Mono', 'Consolas', monospace; font-size: 12.5pt; font-weight: 700; color: {FG_BRIGHT}; }}
QLabel#pillValue {{ background: {BG_CARD_ALT}; color: {FG_PRIMARY}; font-family: 'SF Mono', 'Cascadia Mono', 'Consolas', monospace; font-size: 9pt; font-weight: 600; border-radius: 12px; padding: 4px 10px; }}
QFrame#segTrack {{ background: {BG_SEG_TRACK}; border: none; border-radius: 10px; }}
QPushButton#segPill {{ background: transparent; border: none; border-radius: 7px; padding: 5px 14px; color: {FG_SECONDARY}; font-weight: 600; }}
QPushButton#segPill:hover {{ color: {FG_BRIGHT}; }}
QPushButton#segPill:checked {{ background: {BG_SEG_ACTIVE}; color: {FG_BRIGHT}; }}
QPushButton#segAccent {{ background: transparent; border: none; border-radius: 7px; padding: 5px 12px; color: {FG_SECONDARY}; font-weight: 600; }}
QPushButton#segAccent:hover {{ color: {FG_BRIGHT}; }}
QPushButton#segAccent:checked {{ background: {ACCENT}; color: {FG_BRIGHT}; }}
QPushButton {{ background: {BG_BTN}; border: none; border-radius: 8px; padding: 6px 12px; color: {FG_PRIMARY}; font-weight: 500; }}
QPushButton:hover {{ background: {BG_BTN_HOVER}; color: {FG_BRIGHT}; }}
QPushButton:pressed {{ background: {BG_BTN_PRESSED}; }}
QPushButton:disabled {{ color: {FG_MUTED}; background: {BG_BTN_PRESSED}; }}
QPushButton:checked {{ background: {ACCENT_TINT}; color: {ACCENT_LIGHT}; }}
QPushButton#primary {{ background: {ACCENT}; color: {FG_BRIGHT}; border: none; border-radius: 8px; font-weight: 700; padding: 6px 16px; }}
QPushButton#primary:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#primary:pressed {{ background: {ACCENT_PRESSED}; }}
QPushButton#pillPrimary {{ background: {ACCENT}; color: {FG_BRIGHT}; border: none; border-radius: 14px; font-weight: 700; padding: 5px 15px; }}
QPushButton#pillPrimary:hover {{ background: {ACCENT_HOVER}; }}
QPushButton#pillPrimary:pressed {{ background: {ACCENT_PRESSED}; }}
QPushButton#danger {{ background: #2E1718; border: none; border-radius: 8px; color: #FF8A85; font-weight: 600; }}
QPushButton#danger:hover {{ background: #3D1D1E; color: {FG_BRIGHT}; }}
QPushButton#pillDanger {{ background: #2E1718; border: none; border-radius: 14px; color: #FF8A85; font-weight: 600; padding: 5px 14px; }}
QPushButton#pillDanger:hover {{ background: #3D1D1E; color: {FG_BRIGHT}; }}
QPushButton#shutter {{ background: qradialgradient(cx:0.5, cy:0.42, radius:0.68, stop:0 #FFFFFF, stop:0.75 #D8DBE0, stop:1 #AEB3BC);
    border: 4px solid #2C2E35; border-radius: 33px; min-width: 66px; max-width: 66px; min-height: 66px; max-height: 66px; color: #141414; font-weight: 800; }}
QPushButton#shutter:hover {{ border-color: {ACCENT}; }}
QPushButton#shutter:pressed {{ background: #A8ADB6; }}
QPushButton#rec {{ background: qradialgradient(cx:0.5, cy:0.45, radius:0.7, stop:0 #5C1F22, stop:1 #2A1214);
    border: 4px solid #4A1E20; border-radius: 33px; min-width: 66px; max-width: 66px; min-height: 66px; max-height: 66px;
    color: #FF6B65; font-weight: 800; font-size: 12px; }}
QPushButton#rec:hover {{ border-color: {ERR}; }}
QPushButton#rec:checked {{ background: {ERR}; color: #FFFFFF; border-color: #FF8A80; }}
QPushButton#seg {{ border-radius: 0px; padding: 5px 12px; }}
QPushButton#segL {{ border-top-right-radius: 0; border-bottom-right-radius: 0; padding: 5px 12px; }}
QPushButton#segR {{ border-top-left-radius: 0; border-bottom-left-radius: 0; padding: 5px 12px; }}
QPushButton#tool {{ padding: 4px 8px; min-width: 24px; border-radius: 7px; }}
QPushButton#dialStep {{ background: {BG_BTN}; border: none; border-radius: 6px; padding: 2px 0px; min-width: 28px; min-height: 24px; color: {FG_PRIMARY}; font-weight: 700; }}
QPushButton#dialStep:hover {{ background: {BG_BTN_HOVER}; color: {FG_BRIGHT}; }}
QPushButton#dialStep:pressed {{ background: {BG_BTN_PRESSED}; }}
QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {{ background: {BG_INPUT}; border: 1px solid transparent; border-radius: 8px; padding: 5px 10px; color: {FG_BRIGHT}; selection-background-color: {ACCENT}; selection-color: {FG_BRIGHT}; }}
QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover, QLineEdit:hover {{ background: {BG_BTN_HOVER}; }}
QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QLineEdit:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {BG_CARD_ALT}; border: none; border-radius: 8px; padding: 4px; color: {FG_PRIMARY}; selection-background-color: {ACCENT_TINT}; selection-color: {ACCENT_LIGHT}; outline: none; }}
QCheckBox {{ spacing: 6px; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border-radius: 4px; border: 1px solid {BORDER_HOVER}; background: {BG_INPUT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QTabWidget::pane {{ border: none; background: {BG_ROOT}; }}
QTabBar {{ qproperty-drawBase: 0; background: {BG_HEADER}; border: none; }}
QTabBar::tab {{ background: transparent; color: {FG_MUTED}; padding: 8px 16px; border: none; border-bottom: 2px solid transparent; font-weight: 600; }}
QTabBar::tab:selected {{ color: {FG_BRIGHT}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover {{ color: {FG_PRIMARY}; }}
QProgressBar {{ background: {BG_INPUT}; border: none; border-radius: 6px; text-align: center; height: 12px; font-size: 8pt; color: {FG_BRIGHT}; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 6px; }}
QSlider::groove:horizontal {{ height: 4px; background: {BG_BTN_HOVER}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {FG_BRIGHT}; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
QSlider::handle:horizontal:hover {{ background: {ACCENT_LIGHT}; }}
QPlainTextEdit, QListWidget {{ background: {BG_WELL}; border: none; border-radius: 12px; padding: 6px; color: {FG_PRIMARY}; outline: none; }}
QPlainTextEdit {{ font-family: 'SF Mono', 'Cascadia Mono', 'Consolas', monospace; font-size: 9pt; }}
QListWidget::item {{ border-radius: 10px; padding: 4px; }}
QListWidget::item:selected {{ background: {ACCENT_TINT}; border: 1px solid {ACCENT}; border-radius: 10px; color: {ACCENT_LIGHT}; }}
QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget {{ border: none; background: {BG_ROOT}; }}
QStackedWidget {{ background: {BG_ROOT}; }}
QScrollBar:vertical {{ background: transparent; width: 6px; margin: 2px 0; }}
QScrollBar::handle:vertical {{ background: #3A3D46; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #505460; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 6px; margin: 0 2px; }}
QScrollBar::handle:horizontal {{ background: #3A3D46; border-radius: 3px; min-width: 30px; }}
QScrollBar::handle:horizontal:hover {{ background: #505460; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QSplitter::handle {{ background: transparent; }}
QStatusBar {{ background: {BG_HEADER}; color: {FG_MUTED}; border: none; }}
QStatusBar::item {{ border: none; }}
QToolTip {{ background: {BG_CARD_ALT}; color: {FG_PRIMARY}; border: none; border-radius: 6px; padding: 5px 9px; }}
QGroupBox {{ background: {BG_CARD}; border: none; border-radius: 12px; margin-top: 12px; padding-top: 10px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; color: {FG_SECONDARY}; font-weight: 700; }}
"""


class ToggleSwitch(QtWidgets.QCheckBox):
    """macOS-style pill toggle switch compatible with QCheckBox APIs & QSettings."""

    _TRACK_W = 34
    _TRACK_H = 19
    _KNOB_D = 15
    _GAP = 8

    def __init__(
        self,
        text: str = "",
        parent: QtWidgets.QWidget | None = None,
        *,
        row_style: bool = False,
    ) -> None:
        super().__init__(text, parent)
        self._row_style = row_style
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        if row_style:
            self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)

    def hitButton(self, pos: QtCore.QPoint) -> bool:
        return self.rect().contains(pos)

    def sizeHint(self) -> QtCore.QSize:
        fm = self.fontMetrics()
        txt = self.text()
        txt_w = fm.horizontalAdvance(txt) + (self._GAP if txt else 0)
        h = max(26 if self._row_style else 22, fm.height() + (8 if self._row_style else 4))
        w = self._TRACK_W + txt_w + (6 if self._row_style else 4)
        return QtCore.QSize(w, h)

    def minimumSizeHint(self) -> QtCore.QSize:
        return self.sizeHint()

    def paintEvent(self, _e: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        r = self.rect()
        cy = r.center().y()
        enabled = self.isEnabled()
        checked = self.isChecked()
        hovered = self.underMouse() and enabled

        if self._row_style:
            tx = float(r.right() - self._TRACK_W - 2)
        else:
            tx = 1.0
        ty = float(cy) - self._TRACK_H / 2.0
        track_rect = QtCore.QRectF(tx, ty, float(self._TRACK_W), float(self._TRACK_H))

        if checked:
            track_color = QtGui.QColor(ACCENT_HOVER if hovered else ACCENT)
        else:
            track_color = QtGui.QColor("#3A3E48" if hovered else "#2F323A")
        if not enabled:
            track_color.setAlpha(110)

        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(track_color)
        p.drawRoundedRect(track_rect, self._TRACK_H / 2.0, self._TRACK_H / 2.0)

        margin = (self._TRACK_H - self._KNOB_D) / 2.0
        kx = tx + (self._TRACK_W - self._KNOB_D - margin if checked else margin)
        ky = ty + margin
        knob_color = QtGui.QColor(FG_BRIGHT if enabled else "#B8BAC0")
        p.setBrush(knob_color)
        p.drawEllipse(QtCore.QRectF(kx, ky, float(self._KNOB_D), float(self._KNOB_D)))

        txt = self.text()
        if txt:
            p.setPen(QtGui.QColor(FG_PRIMARY if enabled else FG_MUTED))
            if self._row_style:
                text_rect = QtCore.QRectF(0.0, 0.0, max(0.0, tx - self._GAP), float(r.height()))
            else:
                text_rect = QtCore.QRectF(
                    tx + self._TRACK_W + self._GAP,
                    0.0,
                    max(0.0, float(r.width()) - (tx + self._TRACK_W + self._GAP)),
                    float(r.height()),
                )
            p.drawText(
                text_rect,
                QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter,
                txt,
            )
        p.end()


class SegmentedBar(QtWidgets.QFrame):
    """macOS segmented pill control built inside a recessed dark track."""

    index_changed = QtCore.Signal(int)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("segTrack")
        self._lay = QtWidgets.QHBoxLayout(self)
        self._lay.setContentsMargins(3, 3, 3, 3)
        self._lay.setSpacing(3)
        self._group = QtWidgets.QButtonGroup(self)
        self._group.setExclusive(True)
        self._group.idClicked.connect(self.index_changed.emit)
        self._buttons: list[QtWidgets.QPushButton] = []

    def set_items(self, labels: list[str], *, accent: bool = False) -> None:
        for b in self._buttons:
            self._group.removeButton(b)
            self._lay.removeWidget(b)
            b.deleteLater()
        self._buttons.clear()
        obj = "segAccent" if accent else "segPill"
        for i, text in enumerate(labels):
            b = QtWidgets.QPushButton(text)
            b.setObjectName(obj)
            b.setCheckable(True)
            b.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            self._group.addButton(b, i)
            self._lay.addWidget(b)
            self._buttons.append(b)
        if self._buttons:
            self._buttons[0].setChecked(True)

    def set_index(self, idx: int) -> None:
        if 0 <= idx < len(self._buttons):
            self._group.blockSignals(True)
            self._buttons[idx].setChecked(True)
            self._group.blockSignals(False)

    def current_index(self) -> int:
        return self._group.checkedId()

    def button_at(self, idx: int) -> QtWidgets.QPushButton:
        return self._buttons[idx]


class ExposureTile(QtWidgets.QFrame):
    """XApp-style compact exposure tile with caption, bold readout, and − / + steppers."""

    def __init__(
        self,
        caption: str,
        on_down: Callable[[], None],
        on_up: Callable[[], None],
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("expTile")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(4)

        cap = QtWidgets.QLabel(caption.upper())
        cap.setObjectName("dialCaption")
        cap.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)

        self.value_label = QtWidgets.QLabel("-")
        self.value_label.setObjectName("dialValue")
        self.value_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)

        btn_row = QtWidgets.QHBoxLayout()
        btn_row.setContentsMargins(0, 2, 0, 0)
        btn_row.setSpacing(4)
        b_dn = QtWidgets.QPushButton("−")
        b_dn.setObjectName("dialStep")
        b_dn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        b_dn.clicked.connect(on_down)
        b_up = QtWidgets.QPushButton("+")
        b_up.setObjectName("dialStep")
        b_up.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        b_up.clicked.connect(on_up)
        btn_row.addWidget(b_dn, 1)
        btn_row.addWidget(b_up, 1)

        lay.addWidget(cap)
        lay.addWidget(self.value_label)
        lay.addLayout(btn_row)


class Card(QtWidgets.QFrame):
    """Rounded inset-grouped panel with a subtle uppercase macOS section title."""

    def __init__(self, title: str, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 14)
        lay.setSpacing(10)
        t = QtWidgets.QLabel(title.upper())
        t.setObjectName("cardTitle")
        lay.addWidget(t)
        self.body = lay


class StatusChip(QtWidgets.QLabel):
    COLORS = {"off": IDLE, "busy": WARN, "ok": OK, "err": ERR}

    def __init__(self, name: str) -> None:
        super().__init__()
        self._name = name
        self.state = "off"
        self.set_state("off")

    def set_state(self, state: str, tip: str = "") -> None:
        self.state = state
        c = self.COLORS.get(state, IDLE)
        self.setText(f"<span style='color:{c}; font-size:10pt'>&#9679;</span>&nbsp;<b>{self._name}</b>")
        self.setStyleSheet(
            f"QLabel {{ background: {BG_CARD_ALT}; border: none; border-radius: 12px; padding: 4px 10px; font-size: 8.5pt; color: {FG_PRIMARY}; }}"
        )
        if tip:
            self.setToolTip(tip)


class HistogramWidget(QtWidgets.QWidget):
    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.hist: list[int] = []
        self.setMinimumHeight(70)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Expanding, QtWidgets.QSizePolicy.Policy.Fixed)
        self.setFixedHeight(80)

    def set_hist(self, hist: list[int]) -> None:
        self.hist = hist
        self.update()

    def paintEvent(self, _e: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        r = QtCore.QRectF(self.rect()).adjusted(1, 1, -1, -1)
        clip = QtGui.QPainterPath()
        clip.addRoundedRect(r, 10.0, 10.0)
        p.setClipPath(clip)
        p.fillRect(r, QtGui.QColor(BG_WELL))
        p.setPen(QtGui.QColor(BORDER))
        for i in (1, 2, 3):
            x = r.left() + r.width() * i / 4
            p.drawLine(QtCore.QPointF(x, r.top()), QtCore.QPointF(x, r.bottom()))
        if len(self.hist) == 256:
            bins = [sum(self.hist[i : i + 4]) for i in range(0, 256, 4)]
            mx = max(max(bins[1:-1] or [1]), 1)
            path = QtGui.QPainterPath()
            path.moveTo(r.left(), r.bottom())
            for i, v in enumerate(bins):
                x = r.left() + r.width() * i / (len(bins) - 1)
                y = r.bottom() - min(1.0, v / mx) * (r.height() - 6)
                path.lineTo(x, y)
            path.lineTo(r.right(), r.bottom())
            path.closeSubpath()
            grad = QtGui.QLinearGradient(r.topLeft(), r.bottomLeft())
            grad.setColorAt(0.0, QtGui.QColor(232, 93, 26, 145))
            grad.setColorAt(1.0, QtGui.QColor(232, 93, 26, 20))
            p.fillPath(path, grad)
            p.setPen(QtGui.QPen(QtGui.QColor(ACCENT_LIGHT), 1.5))
            p.drawPath(path)
        p.end()


class FocusMeterBar(QtWidgets.QWidget):
    """Horizontal sharpness bar: fill = % of best seen, tick = peak."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.level = 0.0
        self.score = 0.0
        self.setFixedHeight(20)

    def set_level(self, level: float, score: float) -> None:
        self.level = max(0.0, min(1.0, level))
        self.score = score
        self.update()

    def paintEvent(self, _e: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        r = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(BG_WELL))
        p.drawRoundedRect(r, 10, 10)
        if self.level > 0.0:
            fill_w = max(14.0, r.width() * self.level)
            fill = QtCore.QRectF(r.left(), r.top(), min(r.width(), fill_w), r.height())
            c = QtGui.QColor(OK if self.level > 0.9 else (WARN if self.level > 0.6 else ACCENT))
            p.setBrush(c)
            p.drawRoundedRect(fill, 10, 10)
        p.setPen(QtGui.QColor(FG_BRIGHT))
        f = p.font()
        f.setBold(True)
        p.setFont(f)
        p.drawText(r, QtCore.Qt.AlignmentFlag.AlignCenter, f"{self.level * 100:.0f}%   ({self.score:.0f})")
        p.end()


class LiveViewWidget(QtWidgets.QWidget):
    """Paints the Live View frame with overlays and handles touch-AF clicks."""

    focus_clicked = QtCore.Signal(float, float, bool)  # nx, ny, shoot_after
    focus_mouse_released = QtCore.Signal()
    focus_release = QtCore.Signal()
    wheel_zoom = QtCore.Signal(int)

    GRID_NONE, GRID_THIRDS, GRID_GOLDEN, GRID_SQUARE, GRID_16_9, GRID_9_16, GRID_239_1, GRID_SAFE_90 = range(8)

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(560, 380)
        self.setMouseTracking(True)
        self.setCursor(QtCore.Qt.CursorShape.CrossCursor)
        self.frame: QtGui.QImage | None = None
        self.analysis: FocusAnalysis | None = None
        self.placeholder = "Waiting for camera..."
        self.grid_mode = self.GRID_THIRDS
        self.show_crosshair = False
        self.show_af_grid = False
        self.show_peaking = False
        self.show_loupe = False
        self.show_hud = True
        self.loupe_zoom = 3
        self.af_cols, self.af_rows, self.af_margin = 13, 9, 1
        self.af_point: tuple[int, int] = (7, 5)  # center of 13x9 grid
        self.af_pending: tuple[int, int] = (0, 0)  # requested by click
        self.af_status = 0
        self.hud_left = ""
        self.hud_right = ""
        self.rec = False
        self.rec_text = "REC"
        self.movie_crop_frame: tuple[int, int, int, int, int] | None = None
        self._img_rect = QtCore.QRectF()
        self._hover: QtCore.QPointF | None = None
        self._left_pressed = False

    # ---- data
    def set_frame(self, img: QtGui.QImage, analysis: FocusAnalysis | None) -> None:
        self.frame = img
        if analysis is not None:
            self.analysis = analysis
        self.update()

    def clear_frame(self, text: str) -> None:
        self.frame = None
        self.analysis = None
        self.placeholder = text
        self.update()

    # ---- geometry helpers
    def _cell_rect(self, x: int, y: int) -> QtCore.QRectF:
        r = self._img_rect
        n_c = self.af_cols + 2 * self.af_margin
        n_r = self.af_rows + 2 * self.af_margin
        cw, ch = r.width() / n_c, r.height() / n_r
        return QtCore.QRectF(r.left() + (x - 1 + self.af_margin) * cw, r.top() + (y - 1 + self.af_margin) * ch, cw, ch)

    def norm_to_af(self, nx: float, ny: float) -> tuple[int, int]:
        n_c = self.af_cols + 2 * self.af_margin
        n_r = self.af_rows + 2 * self.af_margin
        x = int(nx * n_c) - self.af_margin + 1
        y = int(ny * n_r) - self.af_margin + 1
        return max(1, min(self.af_cols, x)), max(1, min(self.af_rows, y))

    def af_roi_norm(self) -> QtCore.QRectF | None:
        x, y = self.af_point if self.af_point != (0, 0) else self.af_pending
        if not x or not y:
            return QtCore.QRectF(0.4, 0.4, 0.2, 0.2)
        n_c = self.af_cols + 2 * self.af_margin
        n_r = self.af_rows + 2 * self.af_margin
        # ROI = AF cell grown 1 cell each side
        return QtCore.QRectF((x - 2 + self.af_margin) / n_c, (y - 2 + self.af_margin) / n_r, 3 / n_c, 3 / n_r)

    # ---- events
    def mousePressEvent(self, e: QtGui.QMouseEvent) -> None:
        if self.frame is None or not self._img_rect.contains(e.position()):
            return
        if e.button() == QtCore.Qt.MouseButton.RightButton:
            self.focus_release.emit()
            return
        if e.button() == QtCore.Qt.MouseButton.LeftButton:
            self._left_pressed = True
            r = self._img_rect
            nx = (e.position().x() - r.left()) / r.width()
            ny = (e.position().y() - r.top()) / r.height()
            shoot = bool(e.modifiers() & QtCore.Qt.KeyboardModifier.ControlModifier)
            self.focus_clicked.emit(nx, ny, shoot)

    def mouseReleaseEvent(self, e: QtGui.QMouseEvent) -> None:
        if e.button() == QtCore.Qt.MouseButton.LeftButton and self._left_pressed:
            self._left_pressed = False
            self.focus_mouse_released.emit()

    def mouseMoveEvent(self, e: QtGui.QMouseEvent) -> None:
        self._hover = e.position() if self._img_rect.contains(e.position()) else None
        if self.show_af_grid:
            self.update()

    def leaveEvent(self, _e: QtCore.QEvent) -> None:
        self._hover = None
        self.update()

    def wheelEvent(self, e: QtGui.QWheelEvent) -> None:
        self.wheel_zoom.emit(1 if e.angleDelta().y() > 0 else -1)

    # ---- painting
    def paintEvent(self, _e: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), QtGui.QColor(BG_WELL))
        if self.frame is None or self.frame.isNull():
            p.setPen(QtGui.QColor(FG_MUTED))
            f = p.font()
            f.setPointSize(12)
            p.setFont(f)
            p.drawText(self.rect(), QtCore.Qt.AlignmentFlag.AlignCenter, self.placeholder)
            p.end()
            return

        iw, ih = self.frame.width(), self.frame.height()
        scale = min(self.width() / iw, self.height() / ih)
        w, h = iw * scale, ih * scale
        r = QtCore.QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)
        self._img_rect = r
        p.drawImage(r, self.frame)

        a = self.analysis
        if self.show_peaking and a is not None and a.peaking is not None:
            p.drawImage(r, a.peaking)

        if self.movie_crop_frame is not None:
            self._paint_movie_crop(p, r, self.movie_crop_frame)
        self._paint_grid(p, r)
        if self.show_af_grid:
            self._paint_af_grid(p)
        self._paint_af_point(p)
        if self.show_loupe:
            self._paint_loupe(p, r)
        if self.show_hud:
            self._paint_hud(p, r)
        p.end()

    def _paint_movie_crop(self, p: QtGui.QPainter, r: QtCore.QRectF, frame_info: tuple[int, int, int, int, int]) -> None:
        """Draw XApp 0xD2B7 movie transparent frame mask (1024x1024 space, alpha = 0..100% transparency)."""
        lx, ly, lw, lh, lalpha = frame_info
        if lw <= 0 or lh <= 0:
            return
        if lx <= 0 and ly <= 0 and lw >= 1024 and lh >= 1024:
            return
        gx = r.left() + r.width() * (max(0, min(1024, lx)) / 1024.0)
        gy = r.top() + r.height() * (max(0, min(1024, ly)) / 1024.0)
        gw = r.width() * (max(1, min(1024 - lx, lw)) / 1024.0)
        gh = r.height() * (max(1, min(1024 - ly, lh)) / 1024.0)
        gr = QtCore.QRectF(gx, gy, gw, gh).intersected(r)
        mask_alpha = max(0, min(255, int(round(255.0 * (100 - max(0, min(100, lalpha))) / 100.0))))
        if mask_alpha > 0:
            mask = QtGui.QColor(0, 0, 0, mask_alpha)
            if gr.top() > r.top():
                p.fillRect(QtCore.QRectF(r.left(), r.top(), r.width(), gr.top() - r.top()), mask)
            if gr.bottom() < r.bottom():
                p.fillRect(QtCore.QRectF(r.left(), gr.bottom(), r.width(), r.bottom() - gr.bottom()), mask)
            if gr.left() > r.left():
                p.fillRect(QtCore.QRectF(r.left(), gr.top(), gr.left() - r.left(), gr.height()), mask)
            if gr.right() < r.right():
                p.fillRect(QtCore.QRectF(gr.right(), gr.top(), r.right() - gr.right(), gr.height()), mask)
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.setPen(QtGui.QPen(QtGui.QColor(0, 0, 0, max(120, mask_alpha)), 2.0))
        p.drawRect(gr.adjusted(-1.0, -1.0, 1.0, 1.0))
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 135), 1.5))
        p.drawRect(gr)

    def _paint_grid(self, p: QtGui.QPainter, r: QtCore.QRectF) -> None:
        pen = QtGui.QPen(QtGui.QColor(255, 255, 255, 90), 1)
        p.setPen(pen)
        fr: list[float] = []
        if self.grid_mode == self.GRID_THIRDS:
            fr = [1 / 3, 2 / 3]
        elif self.grid_mode == self.GRID_GOLDEN:
            fr = [0.382, 0.618]
        if fr:
            for f in fr:
                p.drawLine(QtCore.QPointF(r.left() + r.width() * f, r.top()), QtCore.QPointF(r.left() + r.width() * f, r.bottom()))
                p.drawLine(QtCore.QPointF(r.left(), r.top() + r.height() * f), QtCore.QPointF(r.right(), r.top() + r.height() * f))
        elif self.grid_mode == self.GRID_SQUARE:
            step = r.height() / 6
            x = r.left() + step
            while x < r.right():
                p.drawLine(QtCore.QPointF(x, r.top()), QtCore.QPointF(x, r.bottom()))
                x += step
            for i in range(1, 6):
                y = r.top() + step * i
                p.drawLine(QtCore.QPointF(r.left(), y), QtCore.QPointF(r.right(), y))
        elif self.grid_mode in (self.GRID_16_9, self.GRID_9_16, self.GRID_239_1):
            aspect = {self.GRID_16_9: 16 / 9, self.GRID_9_16: 9 / 16, self.GRID_239_1: 2.39}[self.grid_mode]
            cur_ar = r.width() / max(1.0, r.height())
            if cur_ar > aspect:
                gw = r.height() * aspect
                gh = r.height()
            else:
                gw = r.width()
                gh = r.width() / aspect
            gr = QtCore.QRectF(r.center().x() - gw / 2, r.center().y() - gh / 2, gw, gh)
            mask = QtGui.QColor(0, 0, 0, 115)
            if gr.top() > r.top():
                p.fillRect(QtCore.QRectF(r.left(), r.top(), r.width(), gr.top() - r.top()), mask)
                p.fillRect(QtCore.QRectF(r.left(), gr.bottom(), r.width(), r.bottom() - gr.bottom()), mask)
            if gr.left() > r.left():
                p.fillRect(QtCore.QRectF(r.left(), gr.top(), gr.left() - r.left(), gr.height()), mask)
                p.fillRect(QtCore.QRectF(gr.right(), gr.top(), r.right() - gr.right(), gr.height()), mask)
            p.setPen(QtGui.QPen(QtGui.QColor(232, 93, 26, 210), 1.5))
            p.drawRect(gr)
        elif self.grid_mode == self.GRID_SAFE_90:
            p.setPen(QtGui.QPen(QtGui.QColor(232, 93, 26, 180), 1, QtCore.Qt.PenStyle.DashLine))
            p.drawRect(r.adjusted(r.width() * 0.05, r.height() * 0.05, -r.width() * 0.05, -r.height() * 0.05))
            p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 90), 1, QtCore.Qt.PenStyle.DotLine))
            p.drawRect(r.adjusted(r.width() * 0.10, r.height() * 0.10, -r.width() * 0.10, -r.height() * 0.10))
        if self.show_crosshair:
            p.setPen(QtGui.QPen(QtGui.QColor(62, 207, 110, 200), 1.5))
            c = r.center()
            p.drawLine(QtCore.QPointF(c.x() - 18, c.y()), QtCore.QPointF(c.x() + 18, c.y()))
            p.drawLine(QtCore.QPointF(c.x(), c.y() - 18), QtCore.QPointF(c.x(), c.y() + 18))

    def _paint_af_grid(self, p: QtGui.QPainter) -> None:
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 35), 1))
        for x in range(1, self.af_cols + 1):
            for y in range(1, self.af_rows + 1):
                c = self._cell_rect(x, y).center()
                p.drawPoint(c)
        if self._hover is not None:
            r = self._img_rect
            hx, hy = self.norm_to_af((self._hover.x() - r.left()) / r.width(), (self._hover.y() - r.top()) / r.height())
            p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 120), 1, QtCore.Qt.PenStyle.DashLine))
            p.drawRect(self._cell_rect(hx, hy).adjusted(2, 2, -2, -2))

    def _paint_af_point(self, p: QtGui.QPainter) -> None:
        if self.af_pending != (0, 0) and self.af_pending != self.af_point:
            p.setPen(QtGui.QPen(QtGui.QColor(200, 200, 200, 160), 1.5, QtCore.Qt.PenStyle.DashLine))
            p.drawRect(self._cell_rect(*self.af_pending).adjusted(1, 1, -1, -1))
        x, y = self.af_point
        if not x or not y:
            return
        color = {2: QtGui.QColor(OK), 3: QtGui.QColor(ERR), 1: QtGui.QColor(WARN)}.get(self.af_status, QtGui.QColor(255, 255, 255))
        rc = self._cell_rect(x, y)
        p.setPen(QtGui.QPen(color, 2.2))
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        # bracket-style corners like the camera's AF frame
        L = min(rc.width(), rc.height()) * 0.35
        for cx, cy, dx, dy in (
            (rc.left(), rc.top(), 1, 1),
            (rc.right(), rc.top(), -1, 1),
            (rc.left(), rc.bottom(), 1, -1),
            (rc.right(), rc.bottom(), -1, -1),
        ):
            p.drawLine(QtCore.QPointF(cx, cy), QtCore.QPointF(cx + dx * L, cy))
            p.drawLine(QtCore.QPointF(cx, cy), QtCore.QPointF(cx, cy + dy * L))

    def _paint_loupe(self, p: QtGui.QPainter, r: QtCore.QRectF) -> None:
        assert self.frame is not None
        roi = self.af_roi_norm() or QtCore.QRectF(0.4, 0.4, 0.2, 0.2)
        iw, ih = self.frame.width(), self.frame.height()
        size = min(r.width(), r.height()) * 0.36
        src_w = max(16.0, size / self.loupe_zoom * iw / r.width())
        cx, cy = roi.center().x() * iw, roi.center().y() * ih
        src = QtCore.QRectF(cx - src_w / 2, cy - src_w / 2, src_w, src_w)
        src = src.intersected(QtCore.QRectF(0, 0, iw, ih))
        dst = QtCore.QRectF(r.right() - size - 12, r.top() + 12, size, size * src.height() / max(1.0, src.width()))
        p.save()
        p.setPen(QtGui.QPen(QtGui.QColor(ACCENT), 2))
        p.setBrush(QtGui.QColor(0, 0, 0))
        p.drawRect(dst.adjusted(-1, -1, 1, 1))
        p.drawImage(dst, self.frame, src)
        a = self.analysis
        if self.show_peaking and a is not None and a.peaking is not None:
            sx, sy = a.peaking.width() / iw, a.peaking.height() / ih
            p.drawImage(dst, a.peaking, QtCore.QRectF(src.x() * sx, src.y() * sy, src.width() * sx, src.height() * sy))
        p.setPen(QtGui.QColor("#ffffff"))
        p.drawText(dst.adjusted(6, 4, -6, -4), QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignTop, f"x{self.loupe_zoom}")
        p.restore()

    def _paint_hud(self, p: QtGui.QPainter, r: QtCore.QRectF) -> None:
        inset_x = min(14.0, r.width() * 0.04)
        bar_w = max(40.0, r.width() - 2.0 * inset_x)
        bar = QtCore.QRectF(r.left() + inset_x, r.bottom() - 38.0, bar_w, 30.0)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor(15, 16, 19, 195))
        p.drawRoundedRect(bar, 10.0, 10.0)
        p.setPen(QtGui.QColor(FG_BRIGHT))
        f = QtGui.QFont("Consolas", 9)
        f.setBold(True)
        p.setFont(f)
        p.drawText(
            bar.adjusted(12, 0, -12, 0),
            QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft,
            self.hud_left,
        )
        p.drawText(
            bar.adjusted(12, 0, -12, 0),
            QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignRight,
            self.hud_right,
        )
        if self.rec:
            fm = QtGui.QFontMetricsF(f)
            pill_w = max(72.0, fm.horizontalAdvance(self.rec_text) + 38.0)
            rec_pill = QtCore.QRectF(r.left() + 12.0, r.top() + 12.0, pill_w, 26.0)
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(15, 16, 19, 205))
            p.drawRoundedRect(rec_pill, 13.0, 13.0)
            p.setBrush(QtGui.QColor(ERR))
            p.drawEllipse(QtCore.QPointF(rec_pill.left() + 14.0, rec_pill.center().y()), 5.5, 5.5)
            p.setPen(QtGui.QColor(FG_BRIGHT))
            p.drawText(
                rec_pill.adjusted(26.0, 0.0, -10.0, 0.0),
                QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft,
                self.rec_text,
            )
