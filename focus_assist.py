"""Software focus assist for the Live View stream (no numpy / OpenCV required).

Everything heavy runs in C++ inside Qt (QPainter composition modes) or in
CPython's C-level bytes routines (`bytes.translate`, `bytes.count`, `sum`):

* gradient image  = |I - I(x-1)| + |I - I(y-1)|  (Difference + Plus composition)
* focus score     = mean gradient + mean of the strongest 2 % of edges
* focus peaking   = edges above an adaptive threshold, tinted, as an ARGB overlay
* histogram       = 256-bin luminance histogram

All functions work on QImage only, so they are safe to call from a worker thread.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from PySide6 import QtCore, QtGui

ANALYSIS_WIDTH = 480  # multiple of 4 -> no Grayscale8 row padding


@dataclass
class FocusAnalysis:
    score: float = 0.0  # absolute sharpness (higher = sharper)
    peaking: QtGui.QImage | None = None  # ARGB32 overlay at analysis resolution
    histogram: list[int] = field(default_factory=list)  # 256 luminance bins
    clipped_hi: float = 0.0  # fraction of pixels at 250..255
    clipped_lo: float = 0.0  # fraction of pixels at 0..5
    roi_score: float = 0.0  # sharpness inside the AF-point ROI (if given)


def _gray_bytes(img: QtGui.QImage) -> bytes:
    g = img.convertToFormat(QtGui.QImage.Format.Format_Grayscale8)
    w, h, bpl = g.width(), g.height(), g.bytesPerLine()
    raw = bytes(g.constBits())[: bpl * h]
    if bpl == w:
        return raw
    return b"".join(raw[r * bpl : r * bpl + w] for r in range(h))


def gradient_image(img: QtGui.QImage) -> QtGui.QImage:
    """Return an RGB32 image whose luminance is the local gradient magnitude."""
    src = img.convertToFormat(QtGui.QImage.Format.Format_RGB32)
    gx = src.copy()
    p = QtGui.QPainter(gx)
    p.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_Difference)
    p.drawImage(1, 0, src)
    p.end()
    gy = src.copy()
    p = QtGui.QPainter(gy)
    p.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_Difference)
    p.drawImage(0, 1, src)
    p.end()
    p = QtGui.QPainter(gx)
    p.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_Plus)
    p.drawImage(0, 0, gy)
    # first row/column were not differenced -> blank them
    p.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_Source)
    p.fillRect(0, 0, gx.width(), 1, QtGui.QColor(0, 0, 0))
    p.fillRect(0, 0, 1, gx.height(), QtGui.QColor(0, 0, 0))
    p.end()
    return gx


def _histogram(data: bytes) -> list[int]:
    return [data.count(i) for i in range(256)]


def _top_fraction_threshold(hist: list[int], total: int, fraction: float) -> int:
    target = max(1, int(total * fraction))
    acc = 0
    for v in range(255, -1, -1):
        acc += hist[v]
        if acc >= target:
            return v
    return 0


def _score_from_hist(hist: list[int], total: int) -> float:
    if total <= 0:
        return 0.0
    mean = sum(i * c for i, c in enumerate(hist)) / total
    thr = _top_fraction_threshold(hist, total, 0.02)
    top_n = sum(hist[thr:])
    top_mean = sum(i * hist[i] for i in range(thr, 256)) / max(1, top_n)
    return mean + top_mean


def analyze(
    frame: QtGui.QImage,
    peaking: bool = True,
    sensitivity: float = 0.5,
    color: QtGui.QColor | None = None,
    roi: QtCore.QRectF | None = None,
    want_histogram: bool = True,
) -> FocusAnalysis:
    """Analyse one Live View frame.

    sensitivity: 0..1, higher highlights more edges.
    roi: normalised (0..1) rectangle, e.g. the active AF point.
    """
    res = FocusAnalysis()
    if frame.isNull() or frame.width() < 8:
        return res
    small = frame.scaledToWidth(ANALYSIS_WIDTH, QtCore.Qt.TransformationMode.FastTransformation)
    w, h = small.width(), small.height()
    total = w * h

    if want_histogram:
        lum = _gray_bytes(small)
        res.histogram = _histogram(lum)
        res.clipped_hi = sum(res.histogram[250:]) / total
        res.clipped_lo = sum(res.histogram[:6]) / total

    grad = gradient_image(small)
    gdata = _gray_bytes(grad)
    ghist = _histogram(gdata)
    res.score = _score_from_hist(ghist, total)

    if roi is not None and roi.width() > 0 and roi.height() > 0:
        r = QtCore.QRect(
            int(roi.x() * w), int(roi.y() * h), max(4, int(roi.width() * w)), max(4, int(roi.height() * h))
        ).intersected(QtCore.QRect(0, 0, w, h))
        if r.width() >= 4 and r.height() >= 4:
            sub = _gray_bytes(grad.copy(r))
            res.roi_score = _score_from_hist(_histogram(sub), r.width() * r.height())

    if peaking:
        # Highlight the strongest 1.5 %..12 % of edges, never below a noise floor.
        frac = 0.015 + 0.105 * max(0.0, min(1.0, sensitivity))
        thr = max(18, _top_fraction_threshold(ghist, total, frac))
        table = bytes(0 if i < thr else 255 for i in range(256))
        mask_bytes = gdata.translate(table)
        mask = QtGui.QImage(mask_bytes, w, h, w, QtGui.QImage.Format.Format_Alpha8).copy()
        ov = QtGui.QImage(w, h, QtGui.QImage.Format.Format_ARGB32_Premultiplied)
        ov.fill(color or QtGui.QColor(255, 40, 40))
        p = QtGui.QPainter(ov)
        p.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_DestinationIn)
        p.drawImage(0, 0, mask)
        p.end()
        res.peaking = ov
    return res


class FocusMeter:
    """Tracks the best score seen recently so the UI can show 'percent of best'."""

    def __init__(self, decay: float = 0.995) -> None:
        self.decay = decay
        self.best = 0.0
        self.last = 0.0

    def reset(self) -> None:
        self.best = 0.0
        self.last = 0.0

    def update(self, score: float) -> float:
        self.last = score
        self.best = max(score, self.best * self.decay)
        return 0.0 if self.best <= 0 else min(1.0, score / self.best)
