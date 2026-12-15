"""Advanced PTP/IP & BLE automation suite for FUJIFILM X100VI.

Implements five hardware-verified automation modes tailored to X100VI (FW 01.31):
1. Intervalometer + Holy Grail Timelapse (BLE low-power or PTP/IP with Live View exposure ramping)
2. Timed Bulb & Astro/ND Sequences (BLE bulb_start / bulb_end with guaranteed release)
3. Extended Bracketing (HDR/EV 3-9 shots, 20-Sim Film Bracket, Kelvin WB Bracket, 13x9 Multi-AF Array)
4. Smart Live View Triggers (Motion Trap -> Photo/Movie, Focus Trap via sharpness meter)
5. Macro Sequencer (custom saved chains of PTP/IP + BLE steps with JSON persistence)
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from PySide6 import QtCore, QtGui, QtWidgets

from app_common import APP_DIR, button, hbox, label
from focus_assist import FocusAnalysis
from fuji_ptpip import (
    DPC_FUJI_EXPOSURE_INDEX,
    DPC_FUJI_MOVIE_ISO,
    FILM_SIM_NAMES,
    ISO_NAMES,
    FujiPtpIpClient,
    format_af_status,
    format_film_sim,
    format_iso,
)
from ui_widgets import ACCENT, ERR, OK, WARN, Card

MACROS_FILE = APP_DIR / "x100vi_macros.json"

# Standard fixed ISO sequence (no Auto / Extended L) for Holy Grail ISO ramping
FIXED_ISO_STEPS: list[int] = [
    125, 160, 200, 250, 320, 400, 500, 640, 800, 1000, 1250, 1600, 2000, 2500, 3200, 4000, 5000, 6400, 8000, 10000, 12800
]

DEFAULT_MACROS: dict[str, list[dict[str, Any]]] = {
    "Street Trio (Classic Chrome + Acros + Reala Ace)": [
        {"type": "film_sim", "value": 0x0009},
        {"type": "shoot_ptp", "af": True},
        {"type": "wait", "sec": 0.6},
        {"type": "film_sim", "value": 0x0013},
        {"type": "shoot_ptp", "af": False},
        {"type": "wait", "sec": 0.6},
        {"type": "film_sim", "value": 0x0024},
        {"type": "shoot_ptp", "af": False},
    ],
    "Golden Hour HDR (5-shot ±2 EV)": [
        {"type": "ev_step", "steps": -6},
        {"type": "shoot_ptp", "af": True},
        {"type": "ev_step", "steps": 3},
        {"type": "shoot_ptp", "af": False},
        {"type": "ev_step", "steps": 3},
        {"type": "shoot_ptp", "af": False},
        {"type": "ev_step", "steps": 3},
        {"type": "shoot_ptp", "af": False},
        {"type": "ev_step", "steps": 3},
        {"type": "shoot_ptp", "af": False},
        {"type": "ev_step", "steps": -6},
    ],
    "Still + 10s Movie B-Roll": [
        {"type": "shoot_ptp", "af": True},
        {"type": "wait", "sec": 1.0},
        {"type": "movie_rec", "sec": 10.0, "return_still": True},
    ],
    "Astro / ND Dark-Sky (3 × 45s BLE Bulb)": [
        {"type": "bulb_ble", "sec": 45.0},
        {"type": "wait", "sec": 5.0},
        {"type": "bulb_ble", "sec": 45.0},
        {"type": "wait", "sec": 5.0},
        {"type": "bulb_ble", "sec": 45.0},
    ],
}

FILM_SIM_PRESETS: dict[str, list[int]] = {
    "Classic Pack (5)": [0x0001, 0x0009, 0x0017, 0x0018, 0x0024],
    "Mono Pack (5)": [0x0005, 0x0013, 0x0014, 0x0015, 0x0016],
    "Cinema Pack (4)": [0x0012, 0x0019, 0x001A, 0x0017],
    "All 20": list(FILM_SIM_NAMES.keys()),
}


# ------------------------------------------------------------------ image metrics (NumPy-free)
def mean_luma_from_hist(hist: list[int]) -> float:
    """Return 0..255 mean luminance from a 256-bin histogram."""
    total = sum(hist)
    if total <= 0:
        return 0.0
    return sum(i * c for i, c in enumerate(hist)) / total


def extract_roi_gray(img: QtGui.QImage, roi: QtCore.QRectF | None = None, width: int = 160) -> bytes:
    """Extract compact grayscale bytes (full frame or normalized ROI) for fast motion detection."""
    if img.isNull() or img.width() < 8:
        return b""
    small = img.scaledToWidth(width, QtCore.Qt.TransformationMode.FastTransformation)
    if roi is not None and roi.width() > 0 and roi.height() > 0:
        w, h = small.width(), small.height()
        r = QtCore.QRect(
            int(roi.x() * w),
            int(roi.y() * h),
            max(4, int(roi.width() * w)),
            max(4, int(roi.height() * h)),
        ).intersected(QtCore.QRect(0, 0, w, h))
        if r.width() >= 4 and r.height() >= 4:
            small = small.copy(r)
    g = small.convertToFormat(QtGui.QImage.Format.Format_Grayscale8)
    w, h, bpl = g.width(), g.height(), g.bytesPerLine()
    raw = bytes(g.constBits())[: bpl * h]
    if bpl == w:
        return raw
    return b"".join(raw[row * bpl : row * bpl + w] for row in range(h))


def motion_percent(prev_gray: bytes, curr_gray: bytes, pixel_delta: int = 18) -> float:
    """Percentage (0..100) of pixels whose luminance changed by at least `pixel_delta`."""
    n = len(curr_gray)
    if n == 0 or len(prev_gray) != n:
        return 0.0
    # Sample stride 2 on larger buffers to keep pure-Python loop < 1 ms
    stride = 2 if n > 4000 else 1
    changed = 0
    sampled = 0
    for i in range(0, n, stride):
        d = curr_gray[i] - prev_gray[i]
        if d >= pixel_delta or d <= -pixel_delta:
            changed += 1
        sampled += 1
    return (100.0 * changed / sampled) if sampled else 0.0


@dataclass
class FrameSnapshot:
    seq: int = 0
    timestamp: float = 0.0
    mean_luma: float = 0.0
    clipped_hi: float = 0.0
    clipped_lo: float = 0.0
    sharpness: float = 0.0
    roi_sharpness: float = 0.0
    motion_pct: float = 0.0


class LiveFrameTracker:
    """Thread-safe holder fed from LiveViewWindow._on_lv_frame()."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._snap = FrameSnapshot()
        self._prev_gray = b""
        self.track_motion = False
        self.motion_use_roi = False
        self.motion_pixel_delta = 18

    def reset_motion(self) -> None:
        with self._lock:
            self._prev_gray = b""
            self._snap.motion_pct = 0.0

    def update(self, img: QtGui.QImage, analysis: FocusAnalysis | None, roi: QtCore.QRectF | None) -> FrameSnapshot:
        luma = mean_luma_from_hist(analysis.histogram) if (analysis and analysis.histogram) else 0.0
        mpct = 0.0
        if self.track_motion and not img.isNull():
            gray = extract_roi_gray(img, roi if self.motion_use_roi else None)
            with self._lock:
                if self._prev_gray and len(self._prev_gray) == len(gray):
                    mpct = motion_percent(self._prev_gray, gray, self.motion_pixel_delta)
                self._prev_gray = gray
        with self._lock:
            s = self._snap
            s.seq += 1
            s.timestamp = time.monotonic()
            if analysis is not None:
                if analysis.histogram:
                    s.mean_luma = luma
                    s.clipped_hi = analysis.clipped_hi
                    s.clipped_lo = analysis.clipped_lo
                s.sharpness = analysis.score
                s.roi_sharpness = analysis.roi_score or analysis.score
            if self.track_motion:
                s.motion_pct = mpct
            return FrameSnapshot(
                seq=s.seq,
                timestamp=s.timestamp,
                mean_luma=s.mean_luma,
                clipped_hi=s.clipped_hi,
                clipped_lo=s.clipped_lo,
                sharpness=s.sharpness,
                roi_sharpness=s.roi_sharpness,
                motion_pct=s.motion_pct,
            )

    def snapshot(self) -> FrameSnapshot:
        with self._lock:
            s = self._snap
            return FrameSnapshot(
                seq=s.seq,
                timestamp=s.timestamp,
                mean_luma=s.mean_luma,
                clipped_hi=s.clipped_hi,
                clipped_lo=s.clipped_lo,
                sharpness=s.sharpness,
                roi_sharpness=s.roi_sharpness,
                motion_pct=s.motion_pct,
            )


# ------------------------------------------------------------------ background runner
class AutomationRunner(QtCore.QThread):
    """Executes one X100VI automation job off the GUI thread with cooperative cancel."""

    log_signal = QtCore.Signal(str)
    status_signal = QtCore.Signal(str)
    progress_signal = QtCore.Signal(int, int, str)  # done, total (0=indeterminate), detail
    props_dirty_signal = QtCore.Signal()
    finished_signal = QtCore.Signal(bool, str)  # ok, summary

    def __init__(
        self,
        mode: str,
        config: dict[str, Any],
        ptp: FujiPtpIpClient,
        ble_send: Callable[[str], bool],
        ble_ready_fn: Callable[[], bool],
        set_capturing: Callable[[bool], None],
        tracker: LiveFrameTracker,
    ) -> None:
        super().__init__()
        self.mode = mode
        self.cfg = config
        self.ptp = ptp
        self.ble_send = ble_send
        self.ble_ready_fn = ble_ready_fn
        self.set_capturing = set_capturing
        self.tracker = tracker
        self._stop_ev = threading.Event()
        self._bulb_held = False

    def stop(self) -> None:
        self._stop_ev.set()

    def _sleep(self, sec: float, tick_label: str = "") -> bool:
        """Interruptible sleep. Returns False if cancelled."""
        end = time.monotonic() + max(0.0, sec)
        last_ui = 0.0
        while not self._stop_ev.is_set():
            rem = end - time.monotonic()
            if rem <= 0:
                return True
            if tick_label and time.monotonic() - last_ui >= 0.25:
                last_ui = time.monotonic()
                self.status_signal.emit(f"{tick_label} ({rem:.1f}s)")
            self._stop_ev.wait(min(0.05, rem))
        return False

    def _require_ptp(self) -> None:
        if not self.ptp.connected:
            raise RuntimeError("PTP/IP is not connected — connect to X100VI Wi-Fi first.")

    def _require_ble(self) -> None:
        if not self.ble_ready_fn():
            raise RuntimeError("BLE is not connected — enable Bluetooth / Keep BLE on in Settings.")

    def _shoot_ptp(self, autofocus: bool) -> None:
        self._require_ptp()
        self.set_capturing(True)
        try:
            self.ptp.capture_photo(autofocus=autofocus)
        finally:
            self.set_capturing(False)
        self.props_dirty_signal.emit()

    def _shoot_ble(self) -> None:
        self._require_ble()
        if not self.ble_send("shutter"):
            raise RuntimeError("Failed to send BLE shutter command.")

    def _bulb_ble(self, duration_s: float, label_prefix: str = "Bulb") -> bool:
        self._require_ble()
        if not self.ble_send("bulb_start"):
            raise RuntimeError("Failed to send BLE bulb_start.")
        self._bulb_held = True
        self.log_signal.emit(f"[Auto] {label_prefix}: BLE bulb_start ({duration_s:.1f}s)")
        ok = False
        try:
            ok = self._sleep(duration_s, f"🌙 {label_prefix}")
        finally:
            self.ble_send("bulb_end")
            self._bulb_held = False
            self.log_signal.emit(f"[Auto] {label_prefix}: BLE bulb_end")
        return ok

    def run(self) -> None:
        try:
            if self.mode == "interval":
                summary = self._run_interval()
            elif self.mode == "bulb":
                summary = self._run_bulb()
            elif self.mode == "bracket":
                summary = self._run_bracket()
            elif self.mode == "trigger":
                summary = self._run_trigger()
            elif self.mode == "macro":
                summary = self._run_macro()
            else:
                raise ValueError(f"Unknown automation mode: {self.mode}")
            if self._stop_ev.is_set():
                self.finished_signal.emit(False, f"Stopped: {summary}")
            else:
                self.finished_signal.emit(True, summary)
        except Exception as exc:
            if self._bulb_held:
                try:
                    self.ble_send("bulb_end")
                except Exception:
                    pass
                self._bulb_held = False
            msg = str(exc) or exc.__class__.__name__
            self.log_signal.emit(f"[Auto] Error: {msg}")
            self.finished_signal.emit(False, f"Error: {msg}")

    # ------------------------------------------------------------ 1. Interval / Holy Grail
    def _holy_grail_adjust(self, target_luma: float, deadband: float, axis: str, max_steps: int) -> None:
        snap = self.tracker.snapshot()
        if snap.seq == 0 or (time.monotonic() - snap.timestamp) > 5.0:
            return
        hi_clip = snap.clipped_hi * 100.0
        err = target_luma - snap.mean_luma  # >0 means too dark -> brighten; <0 means too bright -> darken
        direction = 0
        if hi_clip > 2.5:
            direction = -1
            reason = f"highlights {hi_clip:.1f}% clipped"
        elif abs(err) > deadband:
            direction = 1 if err > 0 else -1
            reason = f"luma {snap.mean_luma:.0f} vs target {target_luma:.0f}"
        else:
            return

        steps = min(max_steps, max(1, int(abs(err) // max(12.0, deadband))))
        if axis == "ev":
            for _ in range(steps):
                self.ptp.step_exposure_bias(direction > 0)
            self.log_signal.emit(f"[HolyGrail] EV {'+' if direction > 0 else '-'}{steps}/3 ({reason})")
        elif axis == "shutter":
            # step_shutter_speed(True) = faster (darker), False = slower (brighter)
            for _ in range(steps):
                self.ptp.step_shutter_speed(direction < 0)
            self.log_signal.emit(f"[HolyGrail] Shutter {'slower' if direction > 0 else 'faster'} ×{steps} ({reason})")
        elif axis == "iso":
            cur = self.ptp.iso & 0x00FFFFFF
            # Pick nearest index in FIXED_ISO_STEPS
            idx = min(range(len(FIXED_ISO_STEPS)), key=lambda i: abs(FIXED_ISO_STEPS[i] - cur))
            nxt = max(0, min(len(FIXED_ISO_STEPS) - 1, idx + (steps if direction > 0 else -steps)))
            if nxt != idx:
                self.ptp.set_iso(FIXED_ISO_STEPS[nxt])
                self.log_signal.emit(f"[HolyGrail] ISO {FIXED_ISO_STEPS[idx]} -> {FIXED_ISO_STEPS[nxt]} ({reason})")
        self.props_dirty_signal.emit()

    def _run_interval(self) -> str:
        c = self.cfg
        delay = float(c.get("start_delay", 0.0))
        count = int(c.get("count", 30))  # 0 = infinite
        interval = max(0.5, float(c.get("interval", 5.0)))
        transport = str(c.get("transport", "auto"))  # auto | ptp | ble
        af = bool(c.get("af_before", False))
        hg = bool(c.get("holy_grail", False))
        hg_target = float(c.get("hg_target", 118.0))
        hg_deadband = float(c.get("hg_deadband", 12.0))
        hg_axis = str(c.get("hg_axis", "ev"))
        hg_max_steps = int(c.get("hg_max_steps", 1))
        sync_every = int(c.get("ble_sync_every", 0))

        if transport == "ptp":
            self._require_ptp()
        elif transport == "ble":
            self._require_ble()
        elif not self.ptp.connected and not self.ble_ready_fn():
            raise RuntimeError("Neither PTP/IP nor BLE is connected.")

        if delay > 0:
            self.log_signal.emit(f"[Interval] Waiting {delay:.1f}s before start…")
            if not self._sleep(delay, "Starting in"):
                return "0 shots (cancelled before start)"

        taken = 0
        self.log_signal.emit(
            f"[Interval] Started: {'∞' if count == 0 else count} shots, every {interval:.1f}s, mode={transport}"
            + (f", HolyGrail({hg_axis}, target={hg_target:.0f})" if hg else "")
        )
        while not self._stop_ev.is_set() and (count == 0 or taken < count):
            t_shot = time.monotonic()
            use_ptp = (transport == "ptp") or (transport == "auto" and self.ptp.connected)
            if hg and use_ptp and taken > 0:
                try:
                    self._holy_grail_adjust(hg_target, hg_deadband, hg_axis, hg_max_steps)
                except Exception as exc:
                    self.log_signal.emit(f"[HolyGrail] Adjust skipped: {exc}")

            self.status_signal.emit(f"📸 Shooting {taken + 1}/{'∞' if count == 0 else count}…")
            if use_ptp:
                self._shoot_ptp(autofocus=af)
            else:
                self._shoot_ble()
            taken += 1
            self.progress_signal.emit(taken, count, f"Shot {taken}/{'∞' if count == 0 else count}")

            if sync_every > 0 and taken % sync_every == 0 and self.ble_ready_fn():
                self.ble_send("time")

            if count > 0 and taken >= count:
                break
            rem = interval - (time.monotonic() - t_shot)
            if rem > 0 and not self._sleep(rem, f"Next shot ({taken + 1}/{'∞' if count == 0 else count})"):
                break
        return f"Intervalometer done: {taken} shots"

    # ------------------------------------------------------------ 2. Timed Bulb / Astro
    def _run_bulb(self) -> str:
        c = self.cfg
        self._require_ble()
        delay = float(c.get("start_delay", 2.0))
        duration = max(0.5, float(c.get("duration", 30.0)))
        count = max(1, int(c.get("count", 1)))
        pause = max(0.5, float(c.get("pause", 3.0)))
        ramp_mult = float(c.get("ramp_mult", 1.0))  # 1.0 = constant

        if delay > 0:
            self.log_signal.emit(f"[Bulb] Waiting {delay:.1f}s before start (ensure camera shutter dial is on B)…")
            if not self._sleep(delay, "Bulb starts in"):
                return "0 bulb frames (cancelled)"

        taken = 0
        cur_dur = duration
        for i in range(1, count + 1):
            if self._stop_ev.is_set():
                break
            self.progress_signal.emit(i - 1, count, f"Bulb {i}/{count} ({cur_dur:.1f}s)")
            ok = self._bulb_ble(cur_dur, f"Bulb {i}/{count}")
            taken += 1
            self.progress_signal.emit(taken, count, f"Done {taken}/{count}")
            if not ok or self._stop_ev.is_set():
                break
            if i < count:
                if not self._sleep(pause, f"Sensor cooldown ({i + 1}/{count})"):
                    break
                cur_dur = max(0.5, min(3600.0, cur_dur * ramp_mult))
        return f"Bulb sequence done: {taken}/{count} frames"

    # ------------------------------------------------------------ 3. Extended Bracketing
    def _run_bracket(self) -> str:
        self._require_ptp()
        c = self.cfg
        sub = str(c.get("submode", "ev"))
        if sub == "ev":
            return self._run_bracket_ev(c)
        if sub == "filmsim":
            return self._run_bracket_filmsim(c)
        if sub == "kelvin":
            return self._run_bracket_kelvin(c)
        if sub == "af_array":
            return self._run_bracket_af(c)
        raise ValueError(f"Unknown bracket submode: {sub}")

    def _step_axis(self, axis: str, delta_steps: int) -> None:
        if delta_steps == 0:
            return
        up = delta_steps > 0
        for _ in range(abs(delta_steps)):
            if axis == "shutter":
                # shutter up=True is faster/darker, so invert to match EV sign (+ = brighter)
                self.ptp.step_shutter_speed(not up)
            else:
                self.ptp.step_exposure_bias(up)
            time.sleep(0.08)

    def _run_bracket_ev(self, c: dict[str, Any]) -> str:
        frames = int(c.get("frames", 5))  # 3, 5, 7, 9
        step_thirds = int(c.get("step_thirds", 3))  # 1=1/3 EV, 3=1 EV, 6=2 EV, 9=3 EV
        axis = str(c.get("axis", "ev"))  # ev | shutter
        af_first = bool(c.get("af_first", True))
        pause = float(c.get("pause", 0.35))
        order = str(c.get("order", "neg_to_pos"))  # neg_to_pos | zero_first

        half = frames // 2
        offsets = [k * step_thirds for k in range(-half, half + 1)]
        if order == "zero_first":
            offsets = sorted(offsets, key=lambda v: (abs(v), v))

        self.log_signal.emit(f"[Bracket EV] {frames} frames, step={step_thirds / 3:.2f} EV, axis={axis}, offsets={offsets}")
        cur_offset = 0
        taken = 0
        try:
            for idx, target in enumerate(offsets, start=1):
                if self._stop_ev.is_set():
                    break
                delta = target - cur_offset
                if delta:
                    self._step_axis(axis, delta)
                    cur_offset = target
                    self.props_dirty_signal.emit()
                ev_str = f"{target / 3:+.2f} EV"
                self.status_signal.emit(f"📸 HDR {idx}/{frames} ({ev_str})")
                self.progress_signal.emit(idx - 1, frames, ev_str)
                self._shoot_ptp(autofocus=(af_first and idx == 1))
                taken += 1
                self.progress_signal.emit(taken, frames, f"{taken}/{frames} ({ev_str})")
                if idx < frames and not self._sleep(pause):
                    break
        finally:
            if cur_offset != 0 and self.ptp.connected:
                try:
                    self._step_axis(axis, -cur_offset)
                    self.props_dirty_signal.emit()
                    self.log_signal.emit("[Bracket EV] Restored original exposure offset.")
                except Exception as exc:
                    self.log_signal.emit(f"[Bracket EV] Restore note: {exc}")
        return f"HDR/EV bracket done: {taken}/{frames} frames"

    def _run_bracket_filmsim(self, c: dict[str, Any]) -> str:
        sims: list[int] = [int(x) for x in c.get("sims", [])]
        if not sims:
            raise RuntimeError("Select at least one Film Simulation.")
        af_first = bool(c.get("af_first", True))
        pause = float(c.get("pause", 0.45))
        orig_sim = self.ptp.film_sim
        taken = 0
        self.log_signal.emit(f"[Bracket FilmSim] Shooting {len(sims)} simulations…")
        try:
            for idx, sim in enumerate(sims, start=1):
                if self._stop_ev.is_set():
                    break
                name = format_film_sim(sim)
                self.status_signal.emit(f"🎞 {idx}/{len(sims)}: {name}")
                self.progress_signal.emit(idx - 1, len(sims), name)
                self.ptp.set_film_simulation(sim)
                self.props_dirty_signal.emit()
                if not self._sleep(0.2):
                    break
                self._shoot_ptp(autofocus=(af_first and idx == 1))
                taken += 1
                self.progress_signal.emit(taken, len(sims), f"{taken}/{len(sims)} ({name})")
                if idx < len(sims) and not self._sleep(pause):
                    break
        finally:
            if orig_sim and self.ptp.connected:
                try:
                    self.ptp.set_film_simulation(orig_sim)
                    self.props_dirty_signal.emit()
                except Exception:
                    pass
        return f"Film Sim bracket done: {taken}/{len(sims)} shots"

    def _run_bracket_kelvin(self, c: dict[str, Any]) -> str:
        k_start = int(c.get("k_start", 3200))
        k_end = int(c.get("k_end", 6800))
        k_step = max(100, int(c.get("k_step", 600)))
        af_first = bool(c.get("af_first", True))
        pause = float(c.get("pause", 0.4))
        if k_start <= k_end:
            vals = list(range(k_start, k_end + 1, k_step))
        else:
            vals = list(range(k_start, k_end - 1, -k_step))
        if not vals:
            raise RuntimeError("Invalid Kelvin range.")
        orig_wb = self.ptp.white_balance
        orig_k = self.ptp.color_temp
        taken = 0
        self.log_signal.emit(f"[Bracket Kelvin] {len(vals)} shots: {vals[0]}K .. {vals[-1]}K")
        try:
            for idx, k in enumerate(vals, start=1):
                if self._stop_ev.is_set():
                    break
                self.status_signal.emit(f"🌡 {idx}/{len(vals)}: {k} K")
                self.progress_signal.emit(idx - 1, len(vals), f"{k} K")
                self.ptp.set_color_temp(k)
                self.props_dirty_signal.emit()
                if not self._sleep(0.2):
                    break
                self._shoot_ptp(autofocus=(af_first and idx == 1))
                taken += 1
                self.progress_signal.emit(taken, len(vals), f"{taken}/{len(vals)} ({k} K)")
                if idx < len(vals) and not self._sleep(pause):
                    break
        finally:
            if self.ptp.connected and orig_wb:
                try:
                    self.ptp.set_white_balance(orig_wb)
                    if orig_wb == 0x800B and orig_k:
                        self.ptp.set_color_temp(orig_k)
                    self.props_dirty_signal.emit()
                except Exception:
                    pass
        return f"Kelvin WB bracket done: {taken}/{len(vals)} shots"

    def _run_bracket_af(self, c: dict[str, Any]) -> str:
        pts: list[tuple[int, int]] = [(int(x), int(y)) for x, y in c.get("points", [])]
        if not pts:
            raise RuntimeError("Add at least one (x, y) AF point on the 13×9 grid.")
        pause = float(c.get("pause", 0.45))
        taken = 0
        self.log_signal.emit(f"[Multi-AF] Shooting {len(pts)} focus points: {pts}")
        for idx, (x, y) in enumerate(pts, start=1):
            if self._stop_ev.is_set():
                break
            self.status_signal.emit(f"🎯 AF ({x},{y}) — {idx}/{len(pts)}")
            self.progress_signal.emit(idx - 1, len(pts), f"AF ({x},{y})")
            self.set_capturing(True)
            try:
                self.ptp.set_focus_point(x, y)
                st = self.ptp.wait_af_result(2.5)
                self.log_signal.emit(f"[Multi-AF] Point ({x},{y}) -> {format_af_status(st)}")
                self.ptp.capture_photo(autofocus=False)
                self.ptp.release_focus()
            finally:
                self.set_capturing(False)
            self.props_dirty_signal.emit()
            taken += 1
            self.progress_signal.emit(taken, len(pts), f"{taken}/{len(pts)} at ({x},{y})")
            if idx < len(pts) and not self._sleep(pause):
                break
        return f"Multi-AF array done: {taken}/{len(pts)} shots"

    # ------------------------------------------------------------ 4. Smart Live View Triggers
    def _run_trigger(self) -> str:
        self._require_ptp()
        c = self.cfg
        kind = str(c.get("kind", "motion"))  # motion | focus_trap
        threshold = float(c.get("threshold", 4.0))
        action = str(c.get("action", "photo_ptp"))  # photo_ptp | photo_ble | movie
        af = bool(c.get("af_before", False))
        movie_sec = max(2.0, float(c.get("movie_sec", 8.0)))
        cooldown = max(0.5, float(c.get("cooldown", 3.0)))
        max_triggers = int(c.get("max_triggers", 10))  # 0 = infinite
        use_roi = bool(c.get("use_roi", False))

        self.tracker.motion_use_roi = use_roi
        if kind == "motion":
            self.tracker.reset_motion()
            self.tracker.track_motion = True
            self.log_signal.emit(
                f"[MotionTrap] Armed: threshold={threshold:.1f}% ({'AF ROI' if use_roi else 'Full frame'}), action={action}"
            )
            if not self._sleep(1.0, "Calibrating baseline"):
                return "Cancelled"
        else:
            self.log_signal.emit(f"[FocusTrap] Armed: sharpness >= {threshold:.1f}, action={action}")

        fired = 0
        last_seq = self.tracker.snapshot().seq
        try:
            while not self._stop_ev.is_set() and (max_triggers == 0 or fired < max_triggers):
                snap = self.tracker.snapshot()
                if snap.seq == last_seq:
                    self._stop_ev.wait(0.05)
                    continue
                last_seq = snap.seq
                val = snap.motion_pct if kind == "motion" else snap.roi_sharpness
                unit = "%" if kind == "motion" else ""
                self.status_signal.emit(
                    f"👁 Armed ({fired}/{'∞' if max_triggers == 0 else max_triggers}) · "
                    f"{'Motion' if kind == 'motion' else 'Sharpness'} {val:.1f}{unit} / {threshold:.1f}{unit}"
                )
                if val < threshold:
                    continue

                self.log_signal.emit(
                    f"[Trigger] FIRED ({kind}: {val:.1f}{unit} >= {threshold:.1f}{unit}) -> {action}"
                )
                if action == "photo_ptp":
                    self._shoot_ptp(autofocus=af)
                elif action == "photo_ble":
                    self._shoot_ble()
                elif action == "movie":
                    self.ptp.start_movie(log_cb=self.log_signal.emit)
                    self.props_dirty_signal.emit()
                    try:
                        self._sleep(movie_sec, "🎬 Recording triggered clip")
                    finally:
                        if self.ptp.movie_recording:
                            self.ptp.stop_movie(log_cb=self.log_signal.emit)
                            self.props_dirty_signal.emit()
                fired += 1
                self.progress_signal.emit(fired, max_triggers, f"Triggered {fired}×")
                if max_triggers > 0 and fired >= max_triggers:
                    break
                if kind == "motion":
                    self.tracker.reset_motion()
                if not self._sleep(cooldown, "Cooldown"):
                    break
                if kind == "motion":
                    self.tracker.reset_motion()
                    last_seq = self.tracker.snapshot().seq
        finally:
            self.tracker.track_motion = False
        return f"Smart trigger finished: {fired} activations"

    # ------------------------------------------------------------ 5. Macro Sequencer
    def _run_macro(self) -> str:
        c = self.cfg
        steps: list[dict[str, Any]] = list(c.get("steps", []))
        loops = max(1, int(c.get("loops", 1)))
        if not steps:
            raise RuntimeError("Macro has no steps.")

        total = len(steps) * loops
        done = 0
        self.log_signal.emit(f"[Macro] Running {len(steps)} steps × {loops} loop(s)…")
        for lp in range(1, loops + 1):
            for idx, st in enumerate(steps, start=1):
                if self._stop_ev.is_set():
                    break
                t = str(st.get("type", ""))
                desc = format_macro_step(st)
                self.status_signal.emit(f"⚡ [{lp}/{loops}] {idx}/{len(steps)}: {desc}")
                self.progress_signal.emit(done, total, desc)

                if t == "film_sim":
                    self._require_ptp()
                    self.ptp.set_film_simulation(int(st["value"]))
                    self.props_dirty_signal.emit()
                elif t == "wb_kelvin":
                    self._require_ptp()
                    self.ptp.set_color_temp(int(st["kelvin"]))
                    self.props_dirty_signal.emit()
                elif t == "iso":
                    self._require_ptp()
                    self.ptp.set_iso(int(st["value"]))
                    self.props_dirty_signal.emit()
                elif t == "ev_step":
                    self._require_ptp()
                    self._step_axis("ev", int(st["steps"]))
                    self.props_dirty_signal.emit()
                elif t == "focus_point":
                    self._require_ptp()
                    x, y = int(st["x"]), int(st["y"])
                    self.ptp.set_focus_point(x, y)
                    self.ptp.wait_af_result(2.5)
                    self.ptp.release_focus()
                    self.props_dirty_signal.emit()
                elif t == "shoot_ptp":
                    self._shoot_ptp(autofocus=bool(st.get("af", True)))
                elif t == "shoot_ble":
                    self._shoot_ble()
                elif t == "bulb_ble":
                    if not self._bulb_ble(float(st.get("sec", 10.0)), "Macro Bulb"):
                        break
                elif t == "movie_rec":
                    self._require_ptp()
                    sec = max(1.0, float(st.get("sec", 10.0)))
                    ret_still = bool(st.get("return_still", True))
                    self.ptp.start_movie(log_cb=self.log_signal.emit)
                    self.props_dirty_signal.emit()
                    try:
                        self._sleep(sec, "🎬 Macro REC")
                    finally:
                        if self.ptp.movie_recording:
                            self.ptp.stop_movie(log_cb=self.log_signal.emit)
                        if ret_still and self.ptp.connected:
                            try:
                                self.ptp.set_movie_mode(False)
                            except Exception:
                                pass
                        self.props_dirty_signal.emit()
                elif t == "wait":
                    if not self._sleep(float(st.get("sec", 1.0)), "⏳ Wait"):
                        break
                done += 1
                self.progress_signal.emit(done, total, desc)
            if self._stop_ev.is_set():
                break
        return f"Macro done: {done}/{total} steps"


def format_macro_step(st: dict[str, Any]) -> str:
    t = str(st.get("type", ""))
    if t == "film_sim":
        return f"Film Sim → {format_film_sim(int(st.get('value', 1)))}"
    if t == "wb_kelvin":
        return f"WB Kelvin → {int(st.get('kelvin', 5000))} K"
    if t == "iso":
        return f"ISO → {format_iso(int(st.get('value', 125)))}"
    if t == "ev_step":
        n = int(st.get("steps", 0))
        return f"EV Step {n:+d}/3 ({n / 3:+.2f} EV)"
    if t == "focus_point":
        return f"Touch AF → ({int(st.get('x', 7))}, {int(st.get('y', 5))})"
    if t == "shoot_ptp":
        return f"PTP Shoot ({'AF' if st.get('af', True) else 'no AF'})"
    if t == "shoot_ble":
        return "BLE Shutter"
    if t == "bulb_ble":
        return f"BLE Bulb ({float(st.get('sec', 10.0)):.1f}s)"
    if t == "movie_rec":
        return f"Movie REC ({float(st.get('sec', 10.0)):.1f}s)"
    if t == "wait":
        return f"Wait {float(st.get('sec', 1.0)):.1f}s"
    return str(st)


# ------------------------------------------------------------------ Automation Tab UI
class AutomationWidget(QtWidgets.QWidget):
    """Complete Automation tab embedded in LiveViewWindow."""

    def __init__(
        self,
        ptp: FujiPtpIpClient,
        ble_send: Callable[[str], bool],
        ble_ready_fn: Callable[[], bool],
        set_capturing: Callable[[bool], None],
        log_cb: Callable[[str], None],
        status_cb: Callable[[str, int], None],
        props_refresh_cb: Callable[[], None],
        get_current_af_point: Callable[[], tuple[int, int]],
    ) -> None:
        super().__init__()
        self.ptp = ptp
        self.ble_send = ble_send
        self.ble_ready_fn = ble_ready_fn
        self.set_capturing = set_capturing
        self.log_cb = log_cb
        self.status_cb = status_cb
        self.props_refresh_cb = props_refresh_cb
        self.get_current_af_point = get_current_af_point

        self.tracker = LiveFrameTracker()
        self._runner: AutomationRunner | None = None
        self._macros: dict[str, list[dict[str, Any]]] = self._load_macros()
        self._current_steps: list[dict[str, Any]] = []
        self._af_points: list[tuple[int, int]] = [(4, 5), (7, 5), (10, 5)]

        self._build_ui()
        self._load_macro_into_editor(next(iter(self._macros)))

    def is_running(self) -> bool:
        return bool(self._runner and self._runner.isRunning())

    def stop_active(self) -> None:
        r = self._runner
        if r is not None and r.isRunning():
            r.stop()
            r.wait(2500)

    def on_liveview_frame(
        self, img: QtGui.QImage, analysis: FocusAnalysis | None, roi: QtCore.QRectF | None
    ) -> None:
        snap = self.tracker.update(img, analysis, roi)
        self.lbl_sensor_live.setText(
            f"Live View telemetry:  Luma {snap.mean_luma:5.1f}/255   ·   "
            f"Sharpness {snap.roi_sharpness:5.1f}   ·   "
            f"Hi-Clip {snap.clipped_hi * 100:4.1f}%   ·   "
            f"Motion {snap.motion_pct:4.1f}%"
        )

    # ------------------------------------------------------------ UI construction
    def _build_ui(self) -> None:
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(10)

        # Top control / progress bar
        top = Card("Automation Engine — FUJIFILM X100VI (PTP/IP + BLE)")
        self.lbl_state = label("Idle — choose a module below and press Start.", "bigValue")
        self.lbl_sensor_live = label("Live View telemetry: waiting for frames…", "muted")
        self.prog = QtWidgets.QProgressBar()
        self.prog.setRange(0, 100)
        self.prog.setValue(0)
        self.prog.setTextVisible(True)
        self.prog.setFormat("Idle")

        self.btn_start = button("▶  Start Active Mode", "Start the currently open automation module", "primary")
        self.btn_start.setMinimumHeight(36)
        self.btn_start.clicked.connect(self.start_current_mode)
        self.btn_stop = button("■  Stop", "Cancel the running automation safely (releases BLE bulb if held)", "danger")
        self.btn_stop.setMinimumHeight(36)
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_current_mode)
        self.btn_ble_rel = button("BLE Release", "Emergency release BLE shutter / bulb hold")
        self.btn_ble_rel.clicked.connect(lambda: self.ble_send("release"))

        top.body.addLayout(hbox(self.lbl_state, None, self.btn_ble_rel, self.btn_start, self.btn_stop, spacing=8))
        top.body.addWidget(self.prog)
        top.body.addWidget(self.lbl_sensor_live)
        root.addWidget(top)

        # Sub-tabs for the 5 modes
        self.subtabs = QtWidgets.QTabWidget()
        self.subtabs.addTab(self._build_interval_tab(), "  ⏱ Interval & Holy Grail  ")
        self.subtabs.addTab(self._build_bulb_tab(), "  🌙 Bulb & Astro (BLE)  ")
        self.subtabs.addTab(self._build_bracket_tab(), "  🎛 Extended Bracketing  ")
        self.subtabs.addTab(self._build_trigger_tab(), "  👁 Smart Triggers  ")
        self.subtabs.addTab(self._build_macro_tab(), "  ⚡ Macro Sequencer  ")
        root.addWidget(self.subtabs, 1)

    # ---------- 1. Interval / Holy Grail ----------
    def _build_interval_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(w)
        lay.setContentsMargins(6, 8, 6, 6)
        lay.setSpacing(10)

        c1 = Card("Intervalometer")
        f = QtWidgets.QFormLayout()
        f.setVerticalSpacing(8)
        self.int_transport = QtWidgets.QComboBox()
        self.int_transport.addItem("Auto (PTP/IP → BLE fallback)", "auto")
        self.int_transport.addItem("PTP/IP (Wi-Fi — full telemetry & Holy Grail)", "ptp")
        self.int_transport.addItem("BLE only (ultra-low battery, no Wi-Fi)", "ble")
        self.int_delay = QtWidgets.QDoubleSpinBox()
        self.int_delay.setRange(0.0, 3600.0)
        self.int_delay.setSuffix(" s")
        self.int_delay.setValue(2.0)
        self.int_interval = QtWidgets.QDoubleSpinBox()
        self.int_interval.setRange(0.5, 3600.0)
        self.int_interval.setSuffix(" s")
        self.int_interval.setValue(5.0)
        self.int_count = QtWidgets.QSpinBox()
        self.int_count.setRange(0, 9999)
        self.int_count.setSpecialValueText("∞ (until Stop)")
        self.int_count.setValue(60)
        self.int_af = QtWidgets.QCheckBox("AF before every shot (PTP)")
        self.int_ble_sync = QtWidgets.QSpinBox()
        self.int_ble_sync.setRange(0, 500)
        self.int_ble_sync.setSpecialValueText("Off")
        self.int_ble_sync.setSuffix(" shots")
        self.int_ble_sync.setValue(0)
        f.addRow(label("Transport", "muted"), self.int_transport)
        f.addRow(label("Start delay", "muted"), self.int_delay)
        f.addRow(label("Interval", "muted"), self.int_interval)
        f.addRow(label("Shot count", "muted"), self.int_count)
        f.addRow(label("BLE time sync", "muted"), self.int_ble_sync)
        f.addRow("", self.int_af)
        c1.body.addLayout(f)
        c1.body.addStretch(1)
        lay.addWidget(c1, 1)

        c2 = Card("Holy Grail Auto-Ramping (Sunrise / Sunset)")
        self.hg_enable = QtWidgets.QCheckBox("Enable Live View exposure ramping (PTP/IP)")
        self.hg_axis = QtWidgets.QComboBox()
        self.hg_axis.addItem("EV Compensation (1/3 EV steps)", "ev")
        self.hg_axis.addItem("Shutter Speed (1/3 EV steps)", "shutter")
        self.hg_axis.addItem("ISO (fixed 1/3 EV steps)", "iso")
        self.hg_target = QtWidgets.QDoubleSpinBox()
        self.hg_target.setRange(30.0, 225.0)
        self.hg_target.setValue(118.0)
        self.hg_target.setSuffix(" / 255")
        btn_lock_luma = button("Lock current luma", "Use current Live View brightness as target")
        btn_lock_luma.clicked.connect(self._lock_hg_luma)
        self.hg_deadband = QtWidgets.QDoubleSpinBox()
        self.hg_deadband.setRange(4.0, 50.0)
        self.hg_deadband.setValue(12.0)
        self.hg_max_steps = QtWidgets.QSpinBox()
        self.hg_max_steps.setRange(1, 3)
        self.hg_max_steps.setValue(1)
        self.hg_max_steps.setSuffix(" × 1/3 EV")
        f2 = QtWidgets.QFormLayout()
        f2.setVerticalSpacing(8)
        f2.addRow("", self.hg_enable)
        f2.addRow(label("Ramp axis", "muted"), self.hg_axis)
        f2.addRow(label("Target luma", "muted"), hbox(self.hg_target, btn_lock_luma))
        f2.addRow(label("Deadband (±)", "muted"), self.hg_deadband)
        f2.addRow(label("Max step / shot", "muted"), self.hg_max_steps)
        c2.body.addLayout(f2)
        note = label(
            "Reads live luminance & highlight clipping from the Live View stream between shots and nudges EV / Shutter / ISO smoothly. "
            "Set X100VI Shutter/ISO dial to A and EV dial to C.",
            "muted",
        )
        note.setWordWrap(True)
        c2.body.addWidget(note)
        c2.body.addStretch(1)
        lay.addWidget(c2, 1)
        return w

    def _lock_hg_luma(self) -> None:
        s = self.tracker.snapshot()
        if s.mean_luma > 0:
            self.hg_target.setValue(round(s.mean_luma, 1))
            self.status_cb(f"Holy Grail target luma locked at {s.mean_luma:.1f}", 2500)
        else:
            self.status_cb("Start Live View first to read brightness", 3000)

    # ---------- 2. Bulb / Astro (BLE) ----------
    def _build_bulb_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(6, 8, 6, 6)
        card = Card("Programmable BLE Bulb & Astro / ND Filter Sequences")
        f = QtWidgets.QFormLayout()
        f.setVerticalSpacing(8)
        self.bulb_delay = QtWidgets.QDoubleSpinBox()
        self.bulb_delay.setRange(0.0, 600.0)
        self.bulb_delay.setValue(2.0)
        self.bulb_delay.setSuffix(" s")
        self.bulb_dur = QtWidgets.QDoubleSpinBox()
        self.bulb_dur.setRange(0.5, 3600.0)
        self.bulb_dur.setValue(30.0)
        self.bulb_dur.setSuffix(" s")
        presets = QtWidgets.QHBoxLayout()
        for sec in (15, 30, 60, 120, 240):
            b = button(f"{sec}s", f"Set Bulb duration to {sec} seconds", "tool")
            b.clicked.connect(lambda _c=False, s=sec: self.bulb_dur.setValue(float(s)))
            presets.addWidget(b)
        presets.addStretch(1)
        self.bulb_count = QtWidgets.QSpinBox()
        self.bulb_count.setRange(1, 999)
        self.bulb_count.setValue(5)
        self.bulb_pause = QtWidgets.QDoubleSpinBox()
        self.bulb_pause.setRange(0.5, 600.0)
        self.bulb_pause.setValue(4.0)
        self.bulb_pause.setSuffix(" s")
        self.bulb_ramp = QtWidgets.QDoubleSpinBox()
        self.bulb_ramp.setRange(0.5, 4.0)
        self.bulb_ramp.setSingleStep(0.1)
        self.bulb_ramp.setValue(1.0)
        self.bulb_ramp.setToolTip("1.0 = constant exposure; 2.0 = double duration each frame (Bulb HDR)")
        f.addRow(label("Start delay", "muted"), self.bulb_delay)
        f.addRow(label("Exposure time", "muted"), self.bulb_dur)
        f.addRow(label("Quick presets", "muted"), presets)
        f.addRow(label("Frame count", "muted"), self.bulb_count)
        f.addRow(label("Cooldown pause", "muted"), self.bulb_pause)
        f.addRow(label("Duration × ramp", "muted"), self.bulb_ramp)
        card.body.addLayout(f)
        hint = label(
            "Uses Bluetooth Low Energy (bulb_start / bulb_end) — works with Wi-Fi OFF to save battery. "
            "Set X100VI Shutter Speed dial to B (Bulb) and enable 'Keep BLE always on' in Settings. "
            "Pressing Stop or closing the app always sends bulb_end automatically.",
            "muted",
        )
        hint.setWordWrap(True)
        card.body.addWidget(hint)
        card.body.addStretch(1)
        lay.addWidget(card)
        return w

    # ---------- 3. Extended Bracketing ----------
    def _build_bracket_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(6, 8, 6, 6)
        self.brk_tabs = QtWidgets.QTabWidget()

        # 3a. HDR / EV Bracket
        ev_w = QtWidgets.QWidget()
        ev_l = QtWidgets.QVBoxLayout(ev_w)
        ev_c = Card("Extended HDR / EV Bracketing (3 – 9 frames, up to ±3 EV steps)")
        f = QtWidgets.QFormLayout()
        self.brk_ev_frames = QtWidgets.QComboBox()
        for n in (3, 5, 7, 9):
            self.brk_ev_frames.addItem(f"{n} frames", n)
        self.brk_ev_frames.setCurrentIndex(1)
        self.brk_ev_step = QtWidgets.QComboBox()
        for thirds, txt in ((1, "1/3 EV"), (2, "2/3 EV"), (3, "1.0 EV"), (4, "1.33 EV"), (6, "2.0 EV"), (9, "3.0 EV")):
            self.brk_ev_step.addItem(txt, thirds)
        self.brk_ev_step.setCurrentIndex(2)
        self.brk_ev_axis = QtWidgets.QComboBox()
        self.brk_ev_axis.addItem("EV Compensation dial (C)", "ev")
        self.brk_ev_axis.addItem("Shutter Speed (Manual / S)", "shutter")
        self.brk_ev_order = QtWidgets.QComboBox()
        self.brk_ev_order.addItem("Dark → Bright (− to +)", "neg_to_pos")
        self.brk_ev_order.addItem("Center first (0 → − → +)", "zero_first")
        self.brk_ev_pause = QtWidgets.QDoubleSpinBox()
        self.brk_ev_pause.setRange(0.1, 10.0)
        self.brk_ev_pause.setValue(0.35)
        self.brk_ev_pause.setSuffix(" s")
        self.brk_ev_af = QtWidgets.QCheckBox("AF on first frame only")
        self.brk_ev_af.setChecked(True)
        f.addRow(label("Frames", "muted"), self.brk_ev_frames)
        f.addRow(label("Step size", "muted"), self.brk_ev_step)
        f.addRow(label("Control axis", "muted"), self.brk_ev_axis)
        f.addRow(label("Shot order", "muted"), self.brk_ev_order)
        f.addRow(label("Inter-shot pause", "muted"), self.brk_ev_pause)
        f.addRow("", self.brk_ev_af)
        ev_c.body.addLayout(f)
        ev_c.body.addWidget(label("Automatically restores your original exposure offset when finished or stopped.", "muted"))
        ev_c.body.addStretch(1)
        ev_l.addWidget(ev_c)
        self.brk_tabs.addTab(ev_w, "HDR / EV Bracket")

        # 3b. Film Simulation Bracket (up to all 20!)
        fs_w = QtWidgets.QWidget()
        fs_l = QtWidgets.QVBoxLayout(fs_w)
        fs_c = Card("Film Simulation Bracket (bypass X100VI's 3-sim limit — shoot up to all 20)")
        prow = QtWidgets.QHBoxLayout()
        for pname, pvals in FILM_SIM_PRESETS.items():
            b = button(pname, f"Select {pname}", "tool")
            b.clicked.connect(lambda _c=False, vals=pvals: self._select_filmsims(vals))
            prow.addWidget(b)
        b_none = button("Clear", "", "tool")
        b_none.clicked.connect(lambda: self._select_filmsims([]))
        prow.addWidget(b_none)
        prow.addStretch(1)
        fs_c.body.addLayout(prow)

        grid = QtWidgets.QGridLayout()
        self._filmsim_checks: dict[int, QtWidgets.QCheckBox] = {}
        for idx, (code, name) in enumerate(FILM_SIM_NAMES.items()):
            cb = QtWidgets.QCheckBox(name)
            if code in FILM_SIM_PRESETS["Classic Pack (5)"]:
                cb.setChecked(True)
            self._filmsim_checks[code] = cb
            grid.addWidget(cb, idx // 4, idx % 4)
        fs_c.body.addLayout(grid)
        self.brk_fs_af = QtWidgets.QCheckBox("AF on first frame only")
        self.brk_fs_af.setChecked(True)
        self.brk_fs_pause = QtWidgets.QDoubleSpinBox()
        self.brk_fs_pause.setRange(0.2, 5.0)
        self.brk_fs_pause.setValue(0.45)
        self.brk_fs_pause.setSuffix(" s")
        fs_c.body.addLayout(hbox(self.brk_fs_af, 16, label("Pause", "muted"), self.brk_fs_pause, None))
        fs_c.body.addStretch(1)
        fs_l.addWidget(fs_c)
        self.brk_tabs.addTab(fs_w, "Film Sim Bracket (20)")

        # 3c. Kelvin WB Bracket
        kw_w = QtWidgets.QWidget()
        kw_l = QtWidgets.QVBoxLayout(kw_w)
        kw_c = Card("Kelvin White Balance Sweep (0xD017: 2500 K – 10000 K)")
        kf = QtWidgets.QFormLayout()
        self.brk_k_start = QtWidgets.QSpinBox()
        self.brk_k_start.setRange(2500, 10000)
        self.brk_k_start.setSingleStep(100)
        self.brk_k_start.setValue(3200)
        self.brk_k_start.setSuffix(" K")
        self.brk_k_end = QtWidgets.QSpinBox()
        self.brk_k_end.setRange(2500, 10000)
        self.brk_k_end.setSingleStep(100)
        self.brk_k_end.setValue(6800)
        self.brk_k_end.setSuffix(" K")
        self.brk_k_step = QtWidgets.QSpinBox()
        self.brk_k_step.setRange(100, 2000)
        self.brk_k_step.setSingleStep(100)
        self.brk_k_step.setValue(600)
        self.brk_k_step.setSuffix(" K")
        self.brk_k_af = QtWidgets.QCheckBox("AF on first frame only")
        self.brk_k_af.setChecked(True)
        kf.addRow(label("Start Kelvin", "muted"), self.brk_k_start)
        kf.addRow(label("End Kelvin", "muted"), self.brk_k_end)
        kf.addRow(label("Step", "muted"), self.brk_k_step)
        kf.addRow("", self.brk_k_af)
        kw_c.body.addLayout(kf)
        kw_c.body.addStretch(1)
        kw_l.addWidget(kw_c)
        self.brk_tabs.addTab(kw_w, "Kelvin WB Bracket")

        # 3d. Multi-Point Touch AF Array (13x9)
        af_w = QtWidgets.QWidget()
        af_l = QtWidgets.QVBoxLayout(af_w)
        af_c = Card("Multi-Point Touch AF Array (X100VI 13×9 Grid)")
        self.af_list = QtWidgets.QListWidget()
        self.af_list.setMaximumHeight(160)
        self.af_spin_x = QtWidgets.QSpinBox()
        self.af_spin_x.setRange(1, 13)
        self.af_spin_x.setValue(7)
        self.af_spin_y = QtWidgets.QSpinBox()
        self.af_spin_y.setRange(1, 9)
        self.af_spin_y.setValue(5)
        b_add_xy = button("+ Add (X,Y)")
        b_add_xy.clicked.connect(lambda: self._add_af_point(self.af_spin_x.value(), self.af_spin_y.value()))
        b_add_cur = button("+ Add Current Live View AF")
        b_add_cur.clicked.connect(self._add_current_af_point)
        b_rm_af = button("Remove")
        b_rm_af.clicked.connect(self._remove_af_point)
        b_clr_af = button("Clear")
        b_clr_af.clicked.connect(self._clear_af_points)
        af_c.body.addLayout(
            hbox(label("X", "muted"), self.af_spin_x, label("Y", "muted"), self.af_spin_y, b_add_xy, b_add_cur, None, b_rm_af, b_clr_af)
        )
        af_c.body.addWidget(self.af_list)
        af_c.body.addWidget(
            label("Focuses each point in sequence via 0x9026, waits for Focus OK, shoots, and unlocks S1 (0x9027 []).", "muted")
        )
        af_l.addWidget(af_c)
        self._refresh_af_list()
        self.brk_tabs.addTab(af_w, "Multi-AF Array (13×9)")

        lay.addWidget(self.brk_tabs)
        return w

    def _select_filmsims(self, codes: list[int]) -> None:
        s = set(codes)
        for code, cb in self._filmsim_checks.items():
            cb.setChecked(code in s)

    def _refresh_af_list(self) -> None:
        self.af_list.clear()
        for i, (x, y) in enumerate(self._af_points, start=1):
            self.af_list.addItem(f"#{i}   AF Point ({x}, {y})   [13×9]")

    def _add_af_point(self, x: int, y: int) -> None:
        self._af_points.append((max(1, min(13, x)), max(1, min(9, y))))
        self._refresh_af_list()

    def _add_current_af_point(self) -> None:
        x, y = self.get_current_af_point()
        self._add_af_point(x, y)

    def _remove_af_point(self) -> None:
        r = self.af_list.currentRow()
        if 0 <= r < len(self._af_points):
            self._af_points.pop(r)
            self._refresh_af_list()

    def _clear_af_points(self) -> None:
        self._af_points.clear()
        self._refresh_af_list()

    # ---------- 4. Smart Live View Triggers ----------
    def _build_trigger_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QVBoxLayout(w)
        lay.setContentsMargins(6, 8, 6, 6)
        card = Card("Smart Live View Triggers (Motion Trap & Focus Trap)")
        f = QtWidgets.QFormLayout()
        f.setVerticalSpacing(8)
        self.trg_kind = QtWidgets.QComboBox()
        self.trg_kind.addItem("Motion Trap — fire when scene changes (%)", "motion")
        self.trg_kind.addItem("Focus Trap — fire when sharpness exceeds threshold", "focus_trap")
        self.trg_kind.currentIndexChanged.connect(self._on_trigger_kind_changed)
        self.trg_thresh = QtWidgets.QDoubleSpinBox()
        self.trg_thresh.setRange(0.5, 500.0)
        self.trg_thresh.setValue(4.5)
        self.trg_thresh.setSuffix(" %")
        self.btn_trg_cal = button("Calibrate from current", "Set Focus Trap threshold to 110% of current sharpness")
        self.btn_trg_cal.clicked.connect(self._calibrate_trigger)
        self.trg_roi = QtWidgets.QCheckBox("Watch AF-point ROI only (uncheck = full frame)")
        self.trg_action = QtWidgets.QComboBox()
        self.trg_action.addItem("Shoot Photo (PTP/IP)", "photo_ptp")
        self.trg_action.addItem("Shoot Photo (BLE — faster latency)", "photo_ble")
        self.trg_action.addItem("Record Movie Clip (PTP/IP 0x9020)", "movie")
        self.trg_movie_sec = QtWidgets.QDoubleSpinBox()
        self.trg_movie_sec.setRange(2.0, 600.0)
        self.trg_movie_sec.setValue(10.0)
        self.trg_movie_sec.setSuffix(" s")
        self.trg_cooldown = QtWidgets.QDoubleSpinBox()
        self.trg_cooldown.setRange(0.5, 300.0)
        self.trg_cooldown.setValue(3.0)
        self.trg_cooldown.setSuffix(" s")
        self.trg_max = QtWidgets.QSpinBox()
        self.trg_max.setRange(0, 999)
        self.trg_max.setSpecialValueText("∞ (continuous)")
        self.trg_max.setValue(10)
        self.trg_af = QtWidgets.QCheckBox("AF before PTP shot (off recommended for instant traps)")
        f.addRow(label("Trigger type", "muted"), self.trg_kind)
        f.addRow(label("Threshold", "muted"), hbox(self.trg_thresh, self.btn_trg_cal))
        f.addRow("", self.trg_roi)
        f.addRow(label("Action on fire", "muted"), self.trg_action)
        f.addRow(label("Movie clip length", "muted"), self.trg_movie_sec)
        f.addRow(label("Re-arm cooldown", "muted"), self.trg_cooldown)
        f.addRow(label("Max triggers", "muted"), self.trg_max)
        f.addRow("", self.trg_af)
        card.body.addLayout(f)
        hint = label(
            "Requires Live View running. For wildlife/street Focus Trap, pre-focus on your target plane (MF or locked AF), "
            "watch Sharpness in the top bar, and set threshold slightly below peak focus.",
            "muted",
        )
        hint.setWordWrap(True)
        card.body.addWidget(hint)
        card.body.addStretch(1)
        lay.addWidget(card)
        return w

    def _on_trigger_kind_changed(self) -> None:
        is_motion = self.trg_kind.currentData() == "motion"
        self.trg_thresh.setSuffix(" %" if is_motion else " pts")
        self.trg_thresh.setValue(4.5 if is_motion else 35.0)
        self.trg_roi.setEnabled(is_motion)

    def _calibrate_trigger(self) -> None:
        s = self.tracker.snapshot()
        if self.trg_kind.currentData() == "motion":
            self.trg_thresh.setValue(max(1.5, round(s.motion_pct * 2.0 + 2.0, 1)))
        else:
            if s.roi_sharpness > 0:
                self.trg_thresh.setValue(round(s.roi_sharpness * 1.1, 1))
                self.status_cb(f"Focus Trap threshold set to {self.trg_thresh.value():.1f}", 2500)
            else:
                self.status_cb("Start Live View first to measure sharpness", 3000)

    # ---------- 5. Macro Sequencer ----------
    def _build_macro_tab(self) -> QtWidgets.QWidget:
        w = QtWidgets.QWidget()
        lay = QtWidgets.QHBoxLayout(w)
        lay.setContentsMargins(6, 8, 6, 6)
        lay.setSpacing(10)

        left = Card("Saved Macros & Steps")
        self.macro_combo = QtWidgets.QComboBox()
        self.macro_combo.addItems(list(self._macros.keys()))
        self.macro_combo.currentTextChanged.connect(self._load_macro_into_editor)
        b_save = button("Save As…")
        b_save.clicked.connect(self._save_macro_as)
        b_del = button("Delete")
        b_del.clicked.connect(self._delete_macro)
        self.macro_loops = QtWidgets.QSpinBox()
        self.macro_loops.setRange(1, 999)
        self.macro_loops.setValue(1)
        self.macro_loops.setPrefix("× ")
        left.body.addLayout(hbox(self.macro_combo, self.macro_loops, b_save, b_del))

        self.macro_list = QtWidgets.QListWidget()
        left.body.addWidget(self.macro_list, 1)
        b_up = button("▲ Up", "", "tool")
        b_up.clicked.connect(lambda: self._move_macro_step(-1))
        b_dn = button("▼ Down", "", "tool")
        b_dn.clicked.connect(lambda: self._move_macro_step(1))
        b_rm = button("Remove Step")
        b_rm.clicked.connect(self._remove_macro_step)
        b_clr = button("Clear")
        b_clr.clicked.connect(self._clear_macro_steps)
        left.body.addLayout(hbox(b_up, b_dn, None, b_rm, b_clr))
        lay.addWidget(left, 3)

        right = Card("Add Step to Sequence")
        rf = QtWidgets.QFormLayout()
        rf.setVerticalSpacing(8)
        self.step_type = QtWidgets.QComboBox()
        for k, txt in (
            ("shoot_ptp", "PTP/IP Shoot Photo"),
            ("shoot_ble", "BLE Shutter"),
            ("bulb_ble", "BLE Timed Bulb"),
            ("movie_rec", "PTP/IP Movie REC"),
            ("film_sim", "Set Film Simulation"),
            ("wb_kelvin", "Set WB Kelvin"),
            ("iso", "Set ISO"),
            ("ev_step", "Step EV Comp (±1/3 EV)"),
            ("focus_point", "Touch AF Point (13×9)"),
            ("wait", "Wait / Pause"),
        ):
            self.step_type.addItem(txt, k)
        self.step_type.currentIndexChanged.connect(self._update_step_editor_vis)

        self.step_filmsim = QtWidgets.QComboBox()
        for code, name in FILM_SIM_NAMES.items():
            self.step_filmsim.addItem(name, code)
        self.step_iso = QtWidgets.QComboBox()
        for code, name in ISO_NAMES.items():
            self.step_iso.addItem(name, code)
        self.step_kelvin = QtWidgets.QSpinBox()
        self.step_kelvin.setRange(2500, 10000)
        self.step_kelvin.setSingleStep(100)
        self.step_kelvin.setValue(5200)
        self.step_kelvin.setSuffix(" K")
        self.step_ev = QtWidgets.QSpinBox()
        self.step_ev.setRange(-15, 15)
        self.step_ev.setValue(3)
        self.step_ev.setSuffix(" × 1/3 EV")
        self.step_sec = QtWidgets.QDoubleSpinBox()
        self.step_sec.setRange(0.2, 3600.0)
        self.step_sec.setValue(5.0)
        self.step_sec.setSuffix(" s")
        self.step_af = QtWidgets.QCheckBox("Autofocus before shot")
        self.step_af.setChecked(True)
        self.step_x = QtWidgets.QSpinBox()
        self.step_x.setRange(1, 13)
        self.step_x.setValue(7)
        self.step_y = QtWidgets.QSpinBox()
        self.step_y.setRange(1, 9)
        self.step_y.setValue(5)

        rf.addRow(label("Step type", "muted"), self.step_type)
        rf.addRow(label("Film sim", "muted"), self.step_filmsim)
        rf.addRow(label("ISO", "muted"), self.step_iso)
        rf.addRow(label("Kelvin", "muted"), self.step_kelvin)
        rf.addRow(label("EV steps", "muted"), self.step_ev)
        rf.addRow(label("Duration", "muted"), self.step_sec)
        rf.addRow(label("AF (X, Y)", "muted"), hbox(self.step_x, self.step_y))
        rf.addRow("", self.step_af)
        right.body.addLayout(rf)
        b_add = button("+ Append Step", "", "primary")
        b_add.clicked.connect(self._append_macro_step)
        right.body.addWidget(b_add)
        right.body.addStretch(1)
        lay.addWidget(right, 2)
        self._update_step_editor_vis()
        return w

    def _update_step_editor_vis(self) -> None:
        t = str(self.step_type.currentData() or "")
        self.step_filmsim.setEnabled(t == "film_sim")
        self.step_iso.setEnabled(t == "iso")
        self.step_kelvin.setEnabled(t == "wb_kelvin")
        self.step_ev.setEnabled(t == "ev_step")
        self.step_sec.setEnabled(t in ("bulb_ble", "movie_rec", "wait"))
        self.step_af.setEnabled(t == "shoot_ptp")
        self.step_x.setEnabled(t == "focus_point")
        self.step_y.setEnabled(t == "focus_point")

    def _append_macro_step(self) -> None:
        t = str(self.step_type.currentData() or "")
        st: dict[str, Any] = {"type": t}
        if t == "film_sim":
            st["value"] = int(self.step_filmsim.currentData())
        elif t == "iso":
            st["value"] = int(self.step_iso.currentData())
        elif t == "wb_kelvin":
            st["kelvin"] = self.step_kelvin.value()
        elif t == "ev_step":
            st["steps"] = self.step_ev.value()
        elif t in ("bulb_ble", "wait"):
            st["sec"] = self.step_sec.value()
        elif t == "movie_rec":
            st["sec"] = self.step_sec.value()
            st["return_still"] = True
        elif t == "shoot_ptp":
            st["af"] = self.step_af.isChecked()
        elif t == "focus_point":
            st["x"] = self.step_x.value()
            st["y"] = self.step_y.value()
        self._current_steps.append(st)
        self._refresh_macro_list()

    def _refresh_macro_list(self) -> None:
        self.macro_list.clear()
        for i, st in enumerate(self._current_steps, start=1):
            self.macro_list.addItem(f"{i:02d}.  {format_macro_step(st)}")

    def _load_macro_into_editor(self, name: str) -> None:
        if name in self._macros:
            self._current_steps = [dict(s) for s in self._macros[name]]
            self._refresh_macro_list()

    def _move_macro_step(self, delta: int) -> None:
        r = self.macro_list.currentRow()
        nr = r + delta
        if 0 <= r < len(self._current_steps) and 0 <= nr < len(self._current_steps):
            self._current_steps[r], self._current_steps[nr] = self._current_steps[nr], self._current_steps[r]
            self._refresh_macro_list()
            self.macro_list.setCurrentRow(nr)

    def _remove_macro_step(self) -> None:
        r = self.macro_list.currentRow()
        if 0 <= r < len(self._current_steps):
            self._current_steps.pop(r)
            self._refresh_macro_list()

    def _clear_macro_steps(self) -> None:
        self._current_steps.clear()
        self._refresh_macro_list()

    def _load_macros(self) -> dict[str, list[dict[str, Any]]]:
        data: dict[str, list[dict[str, Any]]] = {k: [dict(s) for s in v] for k, v in DEFAULT_MACROS.items()}
        if MACROS_FILE.exists():
            try:
                user = json.loads(MACROS_FILE.read_text(encoding="utf-8"))
                if isinstance(user, dict):
                    for k, v in user.items():
                        if isinstance(v, list):
                            data[str(k)] = v
            except Exception:
                pass
        return data

    def _persist_macros(self) -> None:
        try:
            MACROS_FILE.write_text(json.dumps(self._macros, indent=2, ensure_ascii=False), encoding="utf-8")
        except OSError as exc:
            self.log_cb(f"[Macro] Save failed: {exc}")

    def _save_macro_as(self) -> None:
        name, ok = QtWidgets.QInputDialog.getText(self, "Save Macro", "Macro name:", text=self.macro_combo.currentText())
        name = name.strip()
        if not ok or not name:
            return
        self._macros[name] = [dict(s) for s in self._current_steps]
        self._persist_macros()
        if self.macro_combo.findText(name) < 0:
            self.macro_combo.addItem(name)
        self.macro_combo.setCurrentText(name)
        self.status_cb(f"Saved macro '{name}'", 2500)

    def _delete_macro(self) -> None:
        name = self.macro_combo.currentText()
        if name in self._macros and len(self._macros) > 1:
            self._macros.pop(name, None)
            self._persist_macros()
            idx = self.macro_combo.findText(name)
            if idx >= 0:
                self.macro_combo.removeItem(idx)

    # ------------------------------------------------------------ Run / Stop
    def _collect_mode_and_config(self) -> tuple[str, dict[str, Any]]:
        idx = self.subtabs.currentIndex()
        if idx == 0:
            return "interval", {
                "transport": self.int_transport.currentData(),
                "start_delay": self.int_delay.value(),
                "interval": self.int_interval.value(),
                "count": self.int_count.value(),
                "af_before": self.int_af.isChecked(),
                "ble_sync_every": self.int_ble_sync.value(),
                "holy_grail": self.hg_enable.isChecked(),
                "hg_axis": self.hg_axis.currentData(),
                "hg_target": self.hg_target.value(),
                "hg_deadband": self.hg_deadband.value(),
                "hg_max_steps": self.hg_max_steps.value(),
            }
        if idx == 1:
            return "bulb", {
                "start_delay": self.bulb_delay.value(),
                "duration": self.bulb_dur.value(),
                "count": self.bulb_count.value(),
                "pause": self.bulb_pause.value(),
                "ramp_mult": self.bulb_ramp.value(),
            }
        if idx == 2:
            bidx = self.brk_tabs.currentIndex()
            if bidx == 0:
                return "bracket", {
                    "submode": "ev",
                    "frames": self.brk_ev_frames.currentData(),
                    "step_thirds": self.brk_ev_step.currentData(),
                    "axis": self.brk_ev_axis.currentData(),
                    "order": self.brk_ev_order.currentData(),
                    "pause": self.brk_ev_pause.value(),
                    "af_first": self.brk_ev_af.isChecked(),
                }
            if bidx == 1:
                return "bracket", {
                    "submode": "filmsim",
                    "sims": [code for code, cb in self._filmsim_checks.items() if cb.isChecked()],
                    "pause": self.brk_fs_pause.value(),
                    "af_first": self.brk_fs_af.isChecked(),
                }
            if bidx == 2:
                return "bracket", {
                    "submode": "kelvin",
                    "k_start": self.brk_k_start.value(),
                    "k_end": self.brk_k_end.value(),
                    "k_step": self.brk_k_step.value(),
                    "af_first": self.brk_k_af.isChecked(),
                }
            return "bracket", {
                "submode": "af_array",
                "points": list(self._af_points),
                "pause": 0.45,
            }
        if idx == 3:
            return "trigger", {
                "kind": self.trg_kind.currentData(),
                "threshold": self.trg_thresh.value(),
                "use_roi": self.trg_roi.isChecked(),
                "action": self.trg_action.currentData(),
                "movie_sec": self.trg_movie_sec.value(),
                "cooldown": self.trg_cooldown.value(),
                "max_triggers": self.trg_max.value(),
                "af_before": self.trg_af.isChecked(),
            }
        return "macro", {
            "steps": [dict(s) for s in self._current_steps],
            "loops": self.macro_loops.value(),
        }

    def start_current_mode(self) -> None:
        if self.is_running():
            return
        mode, cfg = self._collect_mode_and_config()
        r = AutomationRunner(
            mode=mode,
            config=cfg,
            ptp=self.ptp,
            ble_send=self.ble_send,
            ble_ready_fn=self.ble_ready_fn,
            set_capturing=self.set_capturing,
            tracker=self.tracker,
        )
        r.log_signal.connect(self.log_cb)
        r.status_signal.connect(self._on_status)
        r.progress_signal.connect(self._on_progress)
        r.props_dirty_signal.connect(self.props_refresh_cb)
        r.finished_signal.connect(self._on_finished)
        self._runner = r
        self.btn_start.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.subtabs.setEnabled(False)
        self.prog.setRange(0, 0)
        self.prog.setFormat("Running…")
        self.lbl_state.setText(f"<span style='color:{ACCENT}'>Running {mode}…</span>")
        r.start()

    def stop_current_mode(self) -> None:
        if self._runner and self._runner.isRunning():
            self.lbl_state.setText(f"<span style='color:{WARN}'>Stopping…</span>")
            self._runner.stop()

    def _on_status(self, txt: str) -> None:
        self.lbl_state.setText(txt)

    def _on_progress(self, done: int, total: int, detail: str) -> None:
        if total <= 0:
            self.prog.setRange(0, 0)
            self.prog.setFormat(detail or f"{done}")
        else:
            self.prog.setRange(0, total)
            self.prog.setValue(min(done, total))
            self.prog.setFormat(f"{done}/{total}  ·  {detail}")

    def _on_finished(self, ok: bool, summary: str) -> None:
        col = OK if ok else WARN
        if summary.startswith("Error:"):
            col = ERR
        self.lbl_state.setText(f"<span style='color:{col}'>{summary}</span>")
        self.prog.setRange(0, 100)
        self.prog.setValue(100 if ok else 0)
        self.prog.setFormat(summary)
        self.btn_start.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self.subtabs.setEnabled(True)
        self.status_cb(summary, 5000)
        r, self._runner = self._runner, None
        if r is not None:
            r.deleteLater()
