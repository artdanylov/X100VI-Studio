"""Custom widgets + dark theme for the X100VI Studio Remote."""

from __future__ import annotations

from PySide6 import QtCore, QtGui, QtWidgets

from focus_assist import FocusAnalysis

ACCENT = "#e0a526"  # Fuji-ish amber
OK = "#3ecf6e"
WARN = "#f0b429"
ERR = "#ef5350"
IDLE = "#5d6470"

STYLESHEET = f"""
* {{ font-family: 'Segoe UI', 'Inter', sans-serif; font-size: 10pt; }}
QMainWindow, QWidget#root {{ background: #121417; color: #d8dce2; }}
QWidget {{ color: #d8dce2; }}
QFrame#header {{ background: #181b20; border-bottom: 1px solid #262a31; }}
QLabel#brand {{ font-size: 13pt; font-weight: 700; letter-spacing: 1px; color: #f2f2f2; }}
QLabel#brandSub {{ color: {ACCENT}; font-weight: 600; }}
QLabel#muted {{ color: #8a919c; }}
QLabel#value {{ font-family: 'Consolas', monospace; font-size: 11pt; color: #ffffff; min-width: 74px; }}
QLabel#bigValue {{ font-family: 'Consolas', monospace; font-size: 13pt; font-weight: 700; color: #ffffff; }}
QFrame#card {{ background: #1a1d22; border: 1px solid #262a31; border-radius: 10px; }}
QLabel#cardTitle {{ color: {ACCENT}; font-weight: 700; font-size: 9pt; letter-spacing: 1px; }}
QPushButton {{ background: #252a31; border: 1px solid #323843; border-radius: 6px; padding: 5px 10px; }}
QPushButton:hover {{ background: #2e343d; border-color: #46505e; }}
QPushButton:pressed {{ background: #1f2329; }}
QPushButton:disabled {{ color: #5d6470; background: #1c1f24; }}
QPushButton:checked {{ background: #3a3220; border-color: {ACCENT}; color: #ffd98a; }}
QPushButton#primary {{ background: {ACCENT}; color: #111; border: none; font-weight: 700; padding: 6px 16px; }}
QPushButton#primary:hover {{ background: #f0b63a; }}
QPushButton#danger {{ background: #3a1f22; border-color: #6b2b31; color: #ffb4b4; }}
QPushButton#shutter {{ background: qradialgradient(cx:0.5, cy:0.45, radius:0.7, stop:0 #f4f4f4, stop:1 #b9bec6);
    border: 3px solid #3a3f47; border-radius: 34px; min-width: 68px; max-width: 68px; min-height: 68px; max-height: 68px; color: #222; font-weight: 800; }}
QPushButton#shutter:hover {{ border-color: {ACCENT}; }}
QPushButton#shutter:pressed {{ background: #9aa0a8; }}
QPushButton#rec {{ background: qradialgradient(cx:0.5, cy:0.45, radius:0.7, stop:0 #5c1e22, stop:1 #2a1517);
    border: 3px solid #7d2f36; border-radius: 34px; min-width: 68px; max-width: 68px; min-height: 68px; max-height: 68px;
    color: #ff6b6b; font-weight: 800; font-size: 13px; }}
QPushButton#rec:hover {{ border-color: #ff5a5a; }}
QPushButton#rec:checked {{ background: #d32f2f; color: white; border-color: #ff8a80; }}
QPushButton#seg {{ border-radius: 0px; padding: 5px 12px; }}
QPushButton#segL {{ border-top-right-radius: 0; border-bottom-right-radius: 0; padding: 5px 12px; }}
QPushButton#segR {{ border-top-left-radius: 0; border-bottom-left-radius: 0; padding: 5px 12px; }}
QPushButton#tool {{ padding: 3px 8px; min-width: 22px; }}
QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {{ background: #20242a; border: 1px solid #323843; border-radius: 5px; padding: 3px 6px; selection-background-color: {ACCENT}; selection-color: #111; }}
QComboBox:hover, QSpinBox:hover, QLineEdit:hover {{ border-color: #46505e; }}
QComboBox QAbstractItemView {{ background: #20242a; border: 1px solid #323843; selection-background-color: #3a3220; }}
QCheckBox {{ spacing: 6px; }}
QCheckBox::indicator {{ width: 15px; height: 15px; border-radius: 3px; border: 1px solid #46505e; background: #20242a; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QTabWidget::pane {{ border: none; background: #121417; }}
QTabBar::tab {{ background: transparent; color: #8a919c; padding: 9px 18px; border: none; border-bottom: 2px solid transparent; font-weight: 600; }}
QTabBar::tab:selected {{ color: #ffffff; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover {{ color: #d8dce2; }}
QProgressBar {{ background: #20242a; border: 1px solid #323843; border-radius: 5px; text-align: center; height: 14px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
QSlider::groove:horizontal {{ height: 4px; background: #323843; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {ACCENT}; width: 14px; margin: -6px 0; border-radius: 7px; }}
QPlainTextEdit, QListWidget {{ background: #0f1114; border: 1px solid #262a31; border-radius: 8px; }}
QPlainTextEdit {{ font-family: 'Consolas', monospace; font-size: 9pt; }}
QListWidget::item:selected {{ background: #3a3220; border: 1px solid {ACCENT}; border-radius: 6px; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: #323843; border-radius: 5px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QSplitter::handle {{ background: #1a1d22; }}
QStatusBar {{ background: #181b20; color: #8a919c; border-top: 1px solid #262a31; }}
QToolTip {{ background: #252a31; color: #e8e8e8; border: 1px solid #46505e; }}
QGroupBox {{ border: 1px solid #262a31; border-radius: 8px; margin-top: 10px; padding-top: 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; color: {ACCENT}; }}
"""


class Card(QtWidgets.QFrame):
    """Rounded panel with a small uppercase title."""

    def __init__(self, title: str, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 12)
        lay.setSpacing(8)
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
        self.setText(f"<span style='color:{c}; font-size:12pt'>&#9679;</span>&nbsp;<b>{self._name}</b>")
        self.setStyleSheet(
            "QLabel { background: #20242a; border: 1px solid #2d323a; border-radius: 11px; padding: 2px 10px; }"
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
        r = self.rect().adjusted(1, 1, -1, -1)
        p.fillRect(r, QtGui.QColor("#0f1114"))
        p.setPen(QtGui.QColor("#262a31"))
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
                y = r.bottom() - min(1.0, v / mx) * (r.height() - 4)
                path.lineTo(x, y)
            path.lineTo(r.right(), r.bottom())
            path.closeSubpath()
            p.fillPath(path, QtGui.QColor(224, 165, 38, 150))
            p.setPen(QtGui.QPen(QtGui.QColor(ACCENT), 1))
            p.drawPath(path)
        p.end()


class FocusMeterBar(QtWidgets.QWidget):
    """Horizontal sharpness bar: fill = % of best seen, tick = peak."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.level = 0.0
        self.score = 0.0
        self.setFixedHeight(18)

    def set_level(self, level: float, score: float) -> None:
        self.level = max(0.0, min(1.0, level))
        self.score = score
        self.update()

    def paintEvent(self, _e: QtGui.QPaintEvent) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        r = QtCore.QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QtGui.QColor("#323843"))
        p.setBrush(QtGui.QColor("#0f1114"))
        p.drawRoundedRect(r, 5, 5)
        fill = QtCore.QRectF(r.left(), r.top(), r.width() * self.level, r.height())
        c = QtGui.QColor(OK if self.level > 0.9 else (WARN if self.level > 0.6 else ERR))
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        p.setBrush(c)
        p.drawRoundedRect(fill, 5, 5)
        p.setPen(QtGui.QColor("#ffffff"))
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
        p.fillRect(self.rect(), QtGui.QColor("#08090b"))
        if self.frame is None or self.frame.isNull():
            p.setPen(QtGui.QColor("#6c737e"))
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
            p.setPen(QtGui.QPen(QtGui.QColor(212, 166, 86, 210), 1.5))
            p.drawRect(gr)
        elif self.grid_mode == self.GRID_SAFE_90:
            p.setPen(QtGui.QPen(QtGui.QColor(212, 166, 86, 180), 1, QtCore.Qt.PenStyle.DashLine))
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
        bar = QtCore.QRectF(r.left(), r.bottom() - 26, r.width(), 26)
        p.fillRect(bar, QtGui.QColor(0, 0, 0, 140))
        p.setPen(QtGui.QColor("#ffffff"))
        f = QtGui.QFont("Consolas", 10)
        f.setBold(True)
        p.setFont(f)
        p.drawText(bar.adjusted(10, 0, -10, 0), QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignLeft, self.hud_left)
        p.drawText(bar.adjusted(10, 0, -10, 0), QtCore.Qt.AlignmentFlag.AlignVCenter | QtCore.Qt.AlignmentFlag.AlignRight, self.hud_right)
        if self.rec:
            p.setBrush(QtGui.QColor(ERR))
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.drawEllipse(QtCore.QPointF(r.left() + 20, r.top() + 20), 7, 7)
            p.setPen(QtGui.QColor(ERR))
            p.drawText(QtCore.QPointF(r.left() + 32, r.top() + 25), self.rec_text)
