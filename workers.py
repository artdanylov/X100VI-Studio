"""Background QThreads for the X100VI Studio Remote (BLE daemon, Wi-Fi, PTP tasks, Live View)."""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

from PySide6 import QtCore, QtGui

import focus_assist
import wifi_utils
from fuji_ptpip import FujiPtpIpClient

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class BleDaemonThread(QtCore.QThread):
    """Runs `FujiBlePair.exe --daemon` and turns its stdout into signals."""

    log_signal = QtCore.Signal(str)
    wifi_info_signal = QtCore.Signal(str, str)
    wifi_ready_signal = QtCore.Signal()
    wifi_rejected_signal = QtCore.Signal(str)  # "timeout" | "busy" | "not_ready"
    ble_ready_signal = QtCore.Signal()
    status_signal = QtCore.Signal(str)  # connected / disconnected / not_found
    geoloc_signal = QtCore.Signal(float, float, int)
    devinfo_signal = QtCore.Signal(str)
    vitals_signal = QtCore.Signal(str)
    ble_file_signal = QtCore.Signal(str, str, int, str)  # kind, name, nbytes, path
    ended_signal = QtCore.Signal(int, bool)  # exit code, was_ready

    def __init__(self, exe: Path, unpair: bool = False, client_name: str = "") -> None:
        super().__init__()
        self.exe = exe
        self.unpair = unpair
        self.client_name = client_name
        self.proc: subprocess.Popen[str] | None = None
        self.ready = False
        self._lock = threading.Lock()

    def run(self) -> None:
        args = ["--daemon"]
        if self.unpair:
            args.insert(0, "--unpair")
        if self.client_name:
            args += ["--name", self.client_name]
        self.log_signal.emit(f"> {self.exe.name} {' '.join(args)}")
        try:
            self.proc = subprocess.Popen(
                [str(self.exe), *args],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                errors="replace",
                creationflags=_NO_WINDOW,
            )
        except OSError as exc:
            self.log_signal.emit(f"Cannot start {self.exe}: {exc}")
            self.ended_signal.emit(-1, False)
            return
        ssid, pwd = "", ""
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            line = line.replace("\x00", "").rstrip()
            if not line:
                continue
            self.log_signal.emit(line)
            if line.startswith("READY"):
                self.ready = True
                self.ble_ready_signal.emit()
            elif line.startswith("WiFi SSID: "):
                ssid = line.split("WiFi SSID: ", 1)[1].strip()
                self.wifi_info_signal.emit(ssid, pwd)
            elif line.startswith("WiFi PASS: "):
                pwd = line.split("WiFi PASS: ", 1)[1].strip()
                self.wifi_info_signal.emit(ssid, pwd)
            elif "NOTIFY [a68e3f66]: 01-" in line:
                self.wifi_ready_signal.emit()
            elif line.startswith("WIFI_NOT_READY"):
                self.wifi_rejected_signal.emit("not_ready")
            elif line.startswith("WIFI_BUSY"):
                self.wifi_rejected_signal.emit("busy")
            elif line.startswith("WIFI_TIMEOUT"):
                self.wifi_rejected_signal.emit("timeout")
            elif line.startswith("DEVINFO "):
                self.devinfo_signal.emit(line.split(" ", 1)[1].strip())
            elif line.startswith("VITALS_JSON "):
                self.vitals_signal.emit(line.split(" ", 1)[1].strip())
            elif line.startswith("BLE_FILE "):
                parts = line.split(" ", 4)
                if len(parts) >= 4:
                    try:
                        self.ble_file_signal.emit(parts[1], parts[2], int(parts[3]), parts[4] if len(parts) > 4 else "")
                    except ValueError:
                        pass
            elif line.startswith("STATUS "):
                self.status_signal.emit(line.split(" ", 1)[1].strip())
            elif line.startswith("GEOLOC "):
                try:
                    lat, lon, alt = line.split()[1:4]
                    self.geoloc_signal.emit(float(lat), float(lon), int(float(alt)))
                except ValueError:
                    pass
            elif "X100VI not found" in line:
                self.status_signal.emit("not_found")
        rc = self.proc.wait()
        self.log_signal.emit(f"[BLE session ended: exit {rc}]")
        self.ended_signal.emit(rc, self.ready)

    def send_cmd(self, cmd: str) -> bool:
        with self._lock:
            if self.proc and self.proc.poll() is None and self.proc.stdin:
                try:
                    self.proc.stdin.write(cmd + "\n")
                    self.proc.stdin.flush()
                    return True
                except OSError as exc:
                    self.log_signal.emit(f"BLE send error: {exc}")
        return False

    def shutdown(self, wait_ms: int = 1500) -> None:
        self.send_cmd("quit")
        if not self.wait(wait_ms):
            if self.proc and self.proc.poll() is None:
                try:
                    self.proc.kill()
                except OSError:
                    pass
            self.wait(3000)


class WifiConnectWorker(QtCore.QThread):
    log_signal = QtCore.Signal(str)
    done_signal = QtCore.Signal(bool, str)  # ok, local_ip

    def __init__(self, ssid: str, pwd: str, adapter: str) -> None:
        super().__init__()
        self.ssid, self.pwd, self.adapter = ssid, pwd, adapter

    def run(self) -> None:
        try:
            state, cur_ssid, _sig = wifi_utils.adapter_state(self.adapter)
            if state.lower() == "connected" and cur_ssid == self.ssid:
                ip = wifi_utils.get_adapter_camera_ip(self.adapter)
                if ip:
                    self.log_signal.emit(f"{self.adapter} already on {self.ssid} ({ip})")
                    self.done_signal.emit(True, ip)
                    return
            self.log_signal.emit(wifi_utils.add_profile(self.ssid, self.pwd, self.adapter))
            if state and state.lower() == "connected" and cur_ssid != self.ssid:
                wifi_utils.disconnect(self.adapter)
                time.sleep(0.3)
            self.log_signal.emit(wifi_utils.connect(self.ssid, self.adapter))
            ip = wifi_utils.wait_connected(self.ssid, self.adapter, timeout=14.0, log=self.log_signal.emit)
            if ip:
                self.log_signal.emit(f"[IP {self.adapter}] {ip} -> 192.168.0.1")
            self.done_signal.emit(bool(ip), ip)
        except Exception as exc:  # never let the thread die silently
            self.log_signal.emit(f"Wi-Fi worker error: {exc}")
            self.done_signal.emit(False, "")


class TaskWorker(QtCore.QThread):
    result_signal = QtCore.Signal(object, str)

    def __init__(self, fn: Callable[[], Any], name: str = "") -> None:
        super().__init__()
        self.fn = fn
        self.name = name

    def run(self) -> None:
        try:
            self.result_signal.emit(self.fn(), "")
        except Exception as exc:
            self.result_signal.emit(None, str(exc) or exc.__class__.__name__)


class LiveViewThread(QtCore.QThread):
    """Reads JPEG frames, decodes them and runs focus analysis off the GUI thread."""

    frame_signal = QtCore.Signal(object, object, float, bytes)  # QImage, FocusAnalysis|None, fps, jpg
    camera_event_signal = QtCore.Signal(int, object)  # event code, params
    error_signal = QtCore.Signal(str)

    def __init__(self, ptp: FujiPtpIpClient) -> None:
        super().__init__()
        self.ptp = ptp
        self._stop = False
        # tunables written from the GUI thread
        self.analyze = True
        self.peaking = False
        self.histogram = True
        self.sensitivity = 0.5
        self.peaking_color = QtGui.QColor(255, 40, 40)
        self.roi: QtCore.QRectF | None = None
        self.analysis_interval = 0.12
        self.pending = 0  # frames emitted but not yet painted (back-pressure)
        self.capturing = False  # suppress short stall timeout while shutter/AF is busy
        self._last_frame_t = 0.0

    def reset_stall_timer(self) -> None:
        self._last_frame_t = time.monotonic()

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        frames, t0, fps = 0, time.monotonic(), 0.0
        last_an, last_ev = 0.0, 0.0
        self._last_frame_t = t0
        while not self._stop and self.ptp.liveview_active:
            try:
                jpg = self.ptp.read_liveview_frame()
                now = time.monotonic()
                if now - last_ev > 0.3:
                    last_ev = now
                    for code, params in self.ptp.read_events():
                        self.camera_event_signal.emit(code, params)
                if not jpg:
                    stall_limit = 15.0 if self.capturing else 4.5
                    if now - self._last_frame_t > stall_limit:
                        self.ptp.liveview_active = False
                        self.error_signal.emit("LiveView stream stalled (restarting...)")
                        break
                    continue
                self._last_frame_t = now
                frames += 1
                if now - t0 >= 1.0:
                    fps, frames, t0 = frames / (now - t0), 0, now
                if self.pending > 2:
                    continue  # GUI is behind; drop this frame
                img = QtGui.QImage.fromData(jpg, "JPG")
                if img.isNull():
                    continue
                analysis = None
                if self.analyze and now - last_an >= self.analysis_interval:
                    last_an = now
                    analysis = focus_assist.analyze(
                        img,
                        peaking=self.peaking,
                        sensitivity=self.sensitivity,
                        color=self.peaking_color,
                        roi=self.roi,
                        want_histogram=self.histogram,
                    )
                self.pending += 1
                self.frame_signal.emit(img, analysis, fps, jpg)
            except Exception as exc:
                if not self._stop:
                    self.ptp.liveview_active = False
                    self.error_signal.emit(f"LiveView stream error: {exc}")
                break


class GalleryLoaderThread(QtCore.QThread):
    item_signal = QtCore.Signal(object, bytes)
    log_signal = QtCore.Signal(str)
    finished_signal = QtCore.Signal(int, int)  # loaded, total

    def __init__(self, ptp: FujiPtpIpClient, max_items: int = 300, newest_first: bool = True) -> None:
        super().__init__()
        self.ptp = ptp
        self.max_items = max_items
        self.newest_first = newest_first
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        try:
            handles = self.ptp.enter_gallery(log_cb=self.log_signal.emit)
        except Exception as exc:
            self.log_signal.emit(f"Gallery setup error: {exc}")
            self.finished_signal.emit(0, 0)
            return
        if self.newest_first:
            handles = sorted(handles, reverse=True)
        loaded = 0
        for h in handles[: self.max_items]:
            if self._stop or not self.ptp.connected:
                break
            try:
                oi = self.ptp.get_object_info(h, prefer_ext=True)
                thumb = self.ptp.get_thumbnail(h, prefer_ext=True)
                self.item_signal.emit(oi, thumb)
                loaded += 1
            except Exception as exc:
                self.log_signal.emit(f"Object 0x{h:X} error: {exc}")
        self.finished_signal.emit(loaded, len(handles))


class DownloadThread(QtCore.QThread):
    progress_signal = QtCore.Signal(int, int, int, int)  # cur_b, tot_b, file_idx, n_files
    file_done_signal = QtCore.Signal(str)
    done_signal = QtCore.Signal(int, str)

    def __init__(self, ptp: FujiPtpIpClient, handles: list[int], dest_dir: Path, full_res: bool) -> None:
        super().__init__()
        self.ptp = ptp
        self.handles = handles
        self.dest_dir = dest_dir
        self.full_res = full_res
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        count = 0
        n = len(self.handles)
        try:
            for idx, h in enumerate(self.handles, 1):
                if self._stop:
                    break
                out = self.ptp.download_object(
                    h,
                    self.dest_dir,
                    full_res=self.full_res,
                    progress_cb=lambda cur, tot, i=idx: self.progress_signal.emit(cur, tot, i, n),
                )
                count += 1
                self.file_done_signal.emit(str(out))
            self.done_signal.emit(count, "")
        except Exception as exc:
            self.done_signal.emit(count, str(exc))
