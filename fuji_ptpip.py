"""Fujifilm X100VI PTP/IP (PTP_IP_USB) protocol client.

Implements Fujifilm's proprietary USB-framed PTP over TCP/IP (ports 55740,
55741, 55742) for session setup, Live View streaming, exposure & film
simulation controls, remote capture, movie recording, and SD card gallery
browsing/downloading/deletion.
"""

from __future__ import annotations

import socket
import struct
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

# Ports
FUJI_CMD_PORT = 55740
FUJI_EVENT_PORT = 55741
FUJI_LIVEVIEW_PORT = 55742

# PTP Packet Types (USB-style bulk containers over TCP)
PTP_PKT_COMMAND = 1
PTP_PKT_DATA = 2
PTP_PKT_RESPONSE = 3
PTP_PKT_EVENT = 4

# PTP Response Codes
PTP_RC_OK = 0x2001
PTP_RC_SESSION_ALREADY_OPEN = 0x201E
PTP_RC_DEVICE_BUSY = 0x2019

# Standard & Fuji Vendor Opcodes
OC_OPEN_SESSION = 0x1002
OC_CLOSE_SESSION = 0x1003
OC_GET_OBJECT_INFO = 0x1008
OC_GET_THUMB = 0x100A
OC_DELETE_OBJECT = 0x100B
OC_INITIATE_CAPTURE = 0x100E
OC_GET_DEVICE_PROP_VALUE = 0x1015
OC_SET_DEVICE_PROP_VALUE = 0x1016
OC_TERMINATE_OPEN_CAPTURE = 0x1018
OC_GET_PARTIAL_OBJECT = 0x101B
OC_INITIATE_OPEN_CAPTURE = 0x101C

OC_FUJI_INITIATE_MOVIE_CAPTURE = 0x9020
OC_FUJI_TERMINATE_MOVIE_CAPTURE = 0x9021
OC_FUJI_GET_CAPTURE_PREVIEW = 0x9022
OC_FUJI_STEP_ZOOM = 0x9023
# 0x9026 is "LockS1Lock" == "SetFocusPoint" (libgphoto2). Param (LE uint32) = [y, x, 0x02, 0x03]
# (see hkr/fuji-cam-wifi-tool). Param 0 = half-press at the camera's current AF point.
OC_FUJI_LOCK_S1 = 0x9026
OC_FUJI_UNLOCK_S1 = 0x9027
OC_FUJI_SET_FOCUS_POINT = OC_FUJI_LOCK_S1
OC_FUJI_RESET_FOCUS_POINT = OC_FUJI_UNLOCK_S1
OC_FUJI_CANCEL_INITIATE_CAPTURE = 0x9030
OC_FUJI_GET_PROP_DESCRIPTORS = 0x902B
OC_FUJI_STEP_SHUTTER_SPEED = 0x902C
OC_FUJI_STEP_FNUMBER = 0x902D
OC_FUJI_STEP_EXPOSURE_BIAS = 0x902E
OC_FUJI_GET_FILTER_PROPS = 0x9050
OC_FUJI_SET_SEARCH_MODE_ALL = 0x9051
OC_FUJI_GET_SEARCH_MODE_ALL = 0x9052
OC_FUJI_GET_IMAGE_IMPORT_DATES = 0x9053
OC_FUJI_GET_PREVIEW_OBJECT_INFO = 0x9054
OC_FUJI_GET_PREVIEW_THUMB = 0x9055
OC_FUJI_SET_RATING = 0x9058

# Device Property Codes
DPC_WHITE_BALANCE = 0x5005
DPC_FNUMBER = 0x5007
DPC_FLASH_MODE = 0x500C
DPC_EXPOSURE_PROGRAM_MODE = 0x500E
DPC_EXPOSURE_BIAS = 0x5010
DPC_CAPTURE_DELAY = 0x5012
DPC_FUJI_FILM_SIMULATION = 0xD001
DPC_FUJI_DRANGE_MODE = 0xD007
DPC_FUJI_COLOR_TEMPERATURE = 0xD017
DPC_FUJI_QUALITY = 0xD018
DPC_FUJI_REC_MODE = 0xD019
DPC_FUJI_MACRO_MODE = 0xD01D
DPC_FUJI_FACE_DETECTION = 0xD020
DPC_FUJI_GRAIN_EFFECT = 0xD023
DPC_FUJI_EYE_AF_MODE = 0xD024
DPC_FUJI_EXPOSURE_INDEX = 0xD02A
DPC_FUJI_MOVIE_ISO = 0xD02B
DPC_FOCUS_MODE = 0x500A
DPC_FUJI_FOCUS_POINTS = 0xD025  # AF grid size (1: 7x13, 2: 13x25, 3: 9x13, 4: 17x25)
DPC_FUJI_F_SS_CONTROL = 0xD028
DPC_FUJI_FOCUS_POSITION = 0xD171  # MF drive (USB tether; experimental over Wi-Fi)
DPC_FUJI_FOCUS_POINT = 0xD17C  # current AF point, (x << 8) | y
DPC_FUJI_AF_STATUS = 0xD209  # focus lock / AF result
DPC_FUJI_DEVICE_ERROR = 0xD21B
DPC_FUJI_OBJECT_COUNT = 0xD222
DPC_FUJI_CAPTURE_REMAINING = 0xD229
DPC_FUJI_MOVIE_REMAINING = 0xD22A
DPC_FUJI_EVENTS_LIST = 0xD212
DPC_FUJI_SHUTTER_SPEED = 0xD219
DPC_FUJI_COMPRESS_SMALL = 0xD226
DPC_FUJI_ENABLE_CORRECT_SIZE = 0xD227
DPC_FUJI_UNKNOWN_D22B = 0xD22B
DPC_FUJI_SHUTTER_SPEED2 = 0xD240
DPC_FUJI_ASPECT_RATIO = 0xD241
DPC_FUJI_BATTERY_LEVEL = 0xD242
DPC_FUJI_STORAGE_ID = 0xD244
DPC_FUJI_DRIVE_MODE = 0xD246  # XApp Still (0) / Movie (1) as 1-byte UINT8
DPC_FUJI_MOVIE_TRANSPARENT_FRAME = 0xD2B7  # XApp "lX,lY,lLength_H,lLength_V,lAlpha" (1024x1024 space)
DPC_FUJI_FILTERED_OBJ_COUNT = 0xD620
DPC_FUJI_FILTERED_OBJ_HANDLES = 0xD621
# Extra info / status DPCs documented in petabyt/libfuji (fujiptp.h)
DPC_FUJI_FIRMWARE_VERSION = 0xD153
DPC_FUJI_SHOT_COUNT = 0xD154
DPC_FUJI_MEDIA_CAPACITY = 0xD20D
DPC_FUJI_MEDIA_STATUS = 0xD211
DPC_FUJI_TOTAL_SHOT_COUNT = 0xD310
DPC_FUJI_BATTERY_INFO1 = 0xD36A
DPC_FUJI_BATTERY_INFO2 = 0xD36B
DPC_FUJI_LENS_NAME_SERIAL = 0xD36D
DPC_FUJI_GEOLOCATION = 0xD500
DPC_FUJI_CAMERA_STATE = 0xDF00
DPC_FUJI_CLIENT_STATE = 0xDF01
DPC_FUJI_IMAGE_GET_VERSION = 0xDF21
DPC_FUJI_GET_OBJECT_VERSION = 0xDF22
DPC_FUJI_REMOTE_VERSION = 0xDF24
DPC_FUJI_REMOTE_GET_OBJ_VERSION = 0xDF25
DPC_FUJI_REMOTE_PHOTO_VIEW_EX_VER = 0xDF28
DPC_FUJI_UNKNOWN_DF2A = 0xDF2A

# Fuji States
CAM_STATE_WAIT_FOR_ACCESS = 0
CAM_STATE_MULTIPLE_TRANSFER = 1
CAM_STATE_FULL_ACCESS = 2
CAM_STATE_REMOTE_ACCESS = 6

CLIENT_STATE_VIEW_ALL_IMGS = 2
CLIENT_STATE_REMOTE_MODE = 5
CLIENT_STATE_REMOTE_IMG_VIEW = 11
CLIENT_STATE_REMOTE_IMG_VIEW_XAPP = 20
CLIENT_STATE_REMOTE_LIVE_VIEW_XAPP = 22

FUJI_CAM_CONNECT_REMOTE_VER = 0x2000C
FUJI_MAX_PARTIAL_OBJECT = 0x100000

ISO_NAMES: dict[int, str] = {
    0x40000040: "64 (L)",
    0x40000050: "80 (L)",
    0x40000064: "100 (L)",
    0x80000190: "AUTO(400)",
    0x80000320: "AUTO(800)",
    0x80000640: "AUTO(1600)",
    0x80000C80: "AUTO(3200)",
    0x80001900: "AUTO(6400)",
    0x40: "64",
    0x50: "80",
    0x64: "100",
    0x7D: "125",
    0xA0: "160",
    0xC8: "200",
    0xFA: "250",
    0x140: "320",
    0x190: "400",
    0x1F4: "500",
    0x280: "640",
    0x320: "800",
    0x3E8: "1000",
    0x4E2: "1250",
    0x640: "1600",
    0x7D0: "2000",
    0x9C4: "2500",
    0xC80: "3200",
    0xFA0: "4000",
    0x1388: "5000",
    0x1900: "6400",
    0x1F40: "8000",
    0x2710: "10000",
    0x3200: "12800",
    0x40003200: "12800(H)",
    0x40006400: "25600(H)",
    0x4000C800: "51200(H)",
}

# Wi-Fi PTP/IP 0xD001 FilmSimulation enum (verified on X100VI + malc0mn/ptp-ip;
# note 4..10 differ from USB 0xD185 RAW conversion enum in fuji_fp1.py!).
FILM_SIM_NAMES: dict[int, str] = {
    1: "PROVIA / Standard",
    2: "Velvia / Vivid",
    3: "ASTIA / Soft",
    4: "Monochrome",
    5: "Sepia",
    6: "PRO Neg. Hi",
    7: "PRO Neg. Std",
    8: "Monochrome + Ye",
    9: "Monochrome + R",
    10: "Monochrome + G",
    11: "Classic Chrome",
    12: "ACROS",
    13: "ACROS + Ye",
    14: "ACROS + R",
    15: "ACROS + G",
    16: "ETERNA / Cinema",
    17: "Classic Neg.",
    18: "ETERNA Bleach Bypass",
    19: "Nostalgic Neg.",
    20: "REALA ACE",
}

# Wi-Fi PTP/IP 0x5005 WhiteBalance enum (cross-checked with malc0mn/ptp-ip + X100VI 0x902B).
WB_NAMES: dict[int, str] = {
    0x0002: "Auto",
    0x8020: "Auto (White Priority)",
    0x8021: "Auto (Ambience Priority)",
    0x0004: "Daylight / Fine",
    0x8006: "Shade",
    0x8001: "Fluorescent 1",
    0x8002: "Fluorescent 2",
    0x8003: "Fluorescent 3",
    0x0006: "Incandescent",
    0x800A: "Underwater",
    0x800B: "Color Temp (K)",
    0x800C: "Custom",
}

_WB_ALIASES: dict[int, str] = {
    0x0008: "Underwater",
    0x8007: "Color Temp (K)",
    0x8008: "Custom 1",
    0x8009: "Custom 2",
    0x800D: "Custom 2",
    0x800E: "Custom 3",
}

IMAGE_QUALITY_NAMES: dict[int, str] = {
    1: "RAW",
    2: "Fine",
    3: "Normal",
    4: "Fine + RAW",
    5: "Normal + RAW",
}

IMAGE_ASPECT_NAMES: dict[int, str] = {
    2: "S 3:2",
    3: "S 16:9",
    4: "S 1:1",
    6: "M 3:2",
    7: "M 16:9",
    8: "M 1:1",
    0x0A: "L 3:2",
    0x0B: "L 16:9",
    0x0C: "L 1:1",
}

FLASH_MODE_NAMES: dict[int, str] = {
    0x0002: "Off",
    0x8001: "On",
    0x8002: "Red-eye",
    0x8003: "Red-eye On",
    0x8004: "Red-eye Sync",
    0x8005: "Red-eye Rear",
    0x8006: "Slow Sync",
    0x8007: "Rear Sync",
    0x8008: "Commander",
    0x8009: "Suppressed / Off",
    0x800A: "Auto / Enabled",
}

DRANGE_NAMES: dict[int, str] = {
    0xFFFF: "AUTO",
    100: "DR100%",
    200: "DR200%",
    400: "DR400%",
}

# PTP 0x5012 CaptureDelay uses milliseconds on Fujifilm (0, 2000, 10000); keep small enum fallbacks too.
DELAY_NAMES: dict[int, str] = {
    0: "Off",
    2000: "2 sec",
    10000: "10 sec",
    1: "1 sec",
    2: "2 sec",
    3: "5 sec",
    4: "10 sec",
}

FOCUS_MODE_NAMES: dict[int, str] = {
    0x0001: "MF",
    0x8001: "AF-S",
    0x8002: "AF-C",
}

AF_STATUS_NAMES: dict[int, str] = {
    0: "Idle",
    1: "Focusing / Locked",
    2: "Focus OK",
    3: "Focus FAILED",
}

FOCUS_GRID_NAMES: dict[int, tuple[int, int, str]] = {
    # value: (cols, rows, label)
    1: (13, 7, "91 pts (13x7)"),
    2: (25, 13, "325 pts (25x13)"),
    3: (13, 9, "117 pts (13x9)"),
    4: (25, 17, "425 pts (25x17)"),
}

PROP_NAMES: dict[int, str] = {
    0x5005: "WhiteBalance",
    0x5007: "FNumber",
    0x500A: "FocusMode",
    0x500C: "FlashMode",
    0x500E: "ExposureProgram",
    0x5010: "ExposureBias",
    0x5012: "SelfTimer",
    0xD001: "FilmSimulation",
    0xD007: "DynamicRange",
    0xD018: "ImageQuality",
    0xD019: "RecMode",
    0xD025: "FocusGrid",
    0xD028: "F/SS Control",
    0xD02A: "ISO",
    0xD02B: "MovieISO",
    0xD171: "FocusPosition",
    0xD17C: "FocusPoint",
    0xD209: "AFStatus",
    0xD21B: "DeviceError",
    0xD222: "ObjectCount",
    0xD229: "ShotsRemaining",
    0xD22A: "MovieRemaining",
    0xD240: "ShutterSpeed",
    0xD241: "ImageAspect",
    0xD242: "Battery",
    0xD246: "DriveMode",
    0xD2B7: "MovieTransparentFrame",
    0xDF00: "CameraState",
    0xDF01: "ClientState",
}

EXPOSURE_PROGRAM_NAMES: dict[int, str] = {
    1: "M",
    2: "P",
    3: "A",
    4: "S",
    6: "Auto",
}

BATTERY_NAMES: dict[int, str] = {
    1: "Critical",
    2: "1/3",
    3: "2/3",
    4: "Full",
    6: "Critical",
    7: "20%",
    8: "40%",
    9: "60%",
    10: "80%",
    11: "100%",
}

# PTP/IP event container codes (port 55741)
PTP_EC_OBJECT_ADDED = 0x4002
PTP_EC_DEVICE_PROP_CHANGED = 0x4006
PTP_EC_CAPTURE_COMPLETE = 0x400D
PTP_EC_FUJI_PREVIEW_AVAILABLE = 0xC001
PTP_EC_FUJI_OBJECT_ADDED = 0xC004


def encode_focus_point(x: int, y: int) -> int:
    """Param for OC 0x9026: bytes [y, x, 0x02, 0x03] (little-endian uint32)."""
    return (y & 0xFF) | ((x & 0xFF) << 8) | (0x02 << 16) | (0x03 << 24)


def decode_focus_point(val: int) -> tuple[int, int]:
    """DPC 0xD17C value -> (x, y)."""
    return (val >> 8) & 0xFF, val & 0xFF


def format_iso(val: int) -> str:
    if val in ISO_NAMES:
        return ISO_NAMES[val]
    if val & 0x80000000:
        return f"AUTO({val & 0xFFFF})"
    if val & 0x40000000:
        return f"EXT({val & 0xFFFF})"
    return str(val)


def format_fnumber(val: int) -> str:
    if val <= 0 or val >= 0xFFFF:
        return "Auto / -"
    return f"f/{val / 100:.1f}"


def format_shutter_speed(val: int) -> str:
    if val == 0 or val == 0xFFFFFFFF:
        return "Auto"
    is_auto = bool(val & 0x80000000)
    raw = val & 0x7FFFFFFF
    if raw == 0:
        return "Auto"
    prefix = "A " if is_auto else ""
    if raw >= 1000:
        return f"{prefix}1/{raw // 1000}s" if raw % 1000 == 0 else f"{prefix}1/{raw / 1000:.1f}s"
    return f"{prefix}{raw / 10:.1f}s"


def format_film_sim(val: int) -> str:
    return FILM_SIM_NAMES.get(val, f"Mode {val}" if val else "-")


def format_wb(val: int) -> str:
    return WB_NAMES.get(val) or _WB_ALIASES.get(val) or (f"0x{val:04X}" if val else "-")


def format_drange(val: int) -> str:
    return DRANGE_NAMES.get(val, f"DR{val}" if val else "-")


def format_delay(val: int) -> str:
    if val in DELAY_NAMES:
        return DELAY_NAMES[val]
    if val >= 100:
        sec = val / 1000
        return f"{int(sec)} sec" if sec.is_integer() else f"{sec:.1f} sec"
    return f"{val} sec" if val else "Off"


def format_focus_mode(val: int) -> str:
    return FOCUS_MODE_NAMES.get(val, f"0x{val:04X}" if val else "-")


def format_af_status(val: int) -> str:
    return AF_STATUS_NAMES.get(val, f"0x{val:X}")


def format_battery(val: int) -> str:
    return BATTERY_NAMES.get(val, str(val) if val else "-")


def format_exposure_program(val: int) -> str:
    return EXPOSURE_PROGRAM_NAMES.get(val, f"0x{val:X}" if val else "-")


def format_image_quality(val: int) -> str:
    return IMAGE_QUALITY_NAMES.get(val, f"0x{val:X}" if val else "-")


def format_image_aspect(val: int) -> str:
    return IMAGE_ASPECT_NAMES.get(val, f"0x{val:X}" if val else "-")


def format_flash_mode(val: int) -> str:
    return FLASH_MODE_NAMES.get(val, f"0x{val:04X}" if val else "-")


def format_prop(code: int, val: int) -> str:
    """Human-readable value for a property code (best effort)."""
    fmt: dict[int, Callable[[int], str]] = {
        DPC_FUJI_EXPOSURE_INDEX: format_iso,
        DPC_FNUMBER: format_fnumber,
        DPC_FUJI_SHUTTER_SPEED2: format_shutter_speed,
        DPC_EXPOSURE_BIAS: format_ev,
        DPC_FUJI_FILM_SIMULATION: format_film_sim,
        DPC_WHITE_BALANCE: format_wb,
        DPC_FUJI_DRANGE_MODE: format_drange,
        DPC_CAPTURE_DELAY: format_delay,
        DPC_FOCUS_MODE: format_focus_mode,
        DPC_FUJI_AF_STATUS: format_af_status,
        DPC_FUJI_BATTERY_LEVEL: format_battery,
        DPC_EXPOSURE_PROGRAM_MODE: format_exposure_program,
        DPC_FUJI_QUALITY: format_image_quality,
        DPC_FUJI_ASPECT_RATIO: format_image_aspect,
        DPC_FLASH_MODE: format_flash_mode,
        0xD02B: format_iso,
        DPC_FUJI_FOCUS_POINT: lambda v: "x=%d y=%d" % decode_focus_point(v),
    }
    f = fmt.get(code)
    try:
        return f(val) if f else f"0x{val:X}"
    except Exception:
        return f"0x{val:X}"


def format_ev(val: int) -> str:
    if val == 0:
        return "0.0 EV"
    # Signed 16-bit in 1/1000 EV or Fuji offset
    s16 = struct.unpack("<h", struct.pack("<H", val & 0xFFFF))[0]
    if abs(s16) <= 5000:
        return f"{s16 / 1000:+.1f} EV"
    return f"0x{val:04X}"


def _read_ptp_string(buf: bytes, offset: int) -> tuple[str, int]:
    if offset >= len(buf):
        return "", offset
    n_chars = buf[offset]
    offset += 1
    if n_chars == 0:
        return "", offset
    end = offset + n_chars * 2
    s = buf[offset:end].decode("utf-16-le", errors="ignore").rstrip("\x00")
    return s, end


@dataclass
class PtpObjectInfo:
    handle: int
    storage_id: int
    obj_format: int
    compressed_size: int
    thumb_size: int
    img_width: int
    img_height: int
    filename: str
    date_created: str
    keywords: str
    rating_override: int | None = None

    @property
    def is_raw(self) -> bool:
        return self.filename.upper().endswith(".RAF")

    @property
    def is_video(self) -> bool:
        return self.filename.upper().endswith((".MOV", ".MP4"))

    @property
    def orientation(self) -> int:
        """EXIF orientation tag parsed from Fujifilm keywords ('Orientation: 8', etc.)."""
        kw = self.keywords or ""
        idx = kw.find("Orientation:")
        if idx >= 0:
            rest = kw[idx + 12 :].strip().split()
            if rest and rest[0].isdigit():
                return int(rest[0])
        return 1

    @property
    def rating(self) -> int:
        """0..5 star rating parsed from XApp ObjectInfo keywords ('Rating:3' / 'Rating: 3')."""
        if self.rating_override is not None:
            return max(0, min(5, int(self.rating_override)))
        kw = self.keywords or ""
        low = kw.lower()
        idx = low.find("rating:")
        if idx >= 0:
            rest = kw[idx + 7 :].lstrip()
            digits = ""
            for ch in rest:
                if ch.isdigit():
                    digits += ch
                else:
                    break
            if digits:
                return max(0, min(5, int(digits)))
        return 0

    @property
    def capture_date_iso(self) -> str:
        """YYYY-MM-DD extracted from PTP date_created ('YYYYMMDDThhmmss')."""
        raw = "".join(ch for ch in (self.date_created or "") if ch.isdigit())
        if len(raw) >= 8:
            return f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}"
        return ""

    @property
    def rotation_deg(self) -> int:
        """Clockwise rotation in degrees for display (EXIF 3->180, 6->90, 8->270)."""
        return {3: 180, 6: 90, 8: 270}.get(self.orientation, 0)


@dataclass
class FujiPropDescriptor:
    code: int
    dtype: int
    default_val: int
    options: list[int]


@dataclass
class MovieTransparentFrame:
    """XApp 0xD2B7 movie crop / transparent frame rectangle in 1024x1024 normalized Live View space."""

    x: int
    y: int
    width: int
    height: int
    alpha: int  # 0..100 transparency % (100 = fully transparent, 0 = opaque black bars)
    raw: str = ""

    @property
    def is_active(self) -> bool:
        if self.width <= 0 or self.height <= 0 or self.width > 1024 or self.height > 1024:
            return False
        if self.x == 0 and self.y == 0 and self.width >= 1024 and self.height >= 1024:
            return False
        return self.alpha < 100

    def as_tuple(self) -> tuple[int, int, int, int, int]:
        return (self.x, self.y, self.width, self.height, self.alpha)


class FujiPtpError(RuntimeError):
    """Raised when a PTP/IP operation fails or returns a non-OK response code."""


class FujiLinkError(FujiPtpError):
    """Transport-level failure (socket closed, goodbye, desync). Session must be re-opened."""


class FujiPtpIpClient:
    """Thread-safe Fujifilm PTP/IP client (command + event + liveview sockets)."""

    def __init__(self, host: str = "192.168.0.1", client_name: str = "X100VI-PC", local_ip: str = "") -> None:
        self.host = host
        self.client_name = client_name
        self.local_ip = local_ip
        self._lock = threading.RLock()
        self._cmd_sock: socket.socket | None = None
        self._ev_sock: socket.socket | None = None
        self._vid_sock: socket.socket | None = None
        self._tx_id = 0
        self._session_id = 1
        self._open_capture_tx = 0
        self._movie_capture_tx = 0
        self.movie_recording = False
        self._s1_locked = False

        self.camera_name: str = ""
        self.camera_state: int = -1
        self.remote_version: int = -1
        self.remote_img_view_version: int = -1
        self.num_objects: int = 0
        self.card_id: int = 0
        self.is_xapp_mode: bool = True
        self.liveview_active: bool = False
        self.movie_mode: bool = False
        self.movie_recording: bool = False
        self._movie_capture_tx: int = 0
        self._s1_locked: bool = False

        # Live camera state values updated by get_events()
        self.iso: int = 0
        self.fnumber: int = 0
        self.shutter_speed: int = 0
        self.exposure_bias: int = 0
        self.battery: int = 0
        self.film_sim: int = 0
        self.white_balance: int = 0
        self.color_temp: int = 5000
        self.drange: int = 0
        self.capture_delay: int = 0
        self.focus_mode: int = 0
        self.focus_point: int = (7 << 8) | 5  # raw 0xD17C value, (x << 8) | y (center of 13x9)
        self.af_status: int = 0
        self.focus_grid: tuple[int, int] = (13, 9)  # X100VI Touch AF grid: 117 points (center 7,5)
        self.exposure_program: int = 0
        self.shots_remaining: int = 0
        self.movie_remaining: int = 0
        self.image_quality: int = 0
        self.image_aspect: int = 0
        self.rec_mode: int = 0  # 0xD019: 0 = Photo/Still, 1 = Movie
        self.movie_iso: int = 0
        self.flash_mode: int = 0
        self.face_detection: int = -1
        self.eye_af_mode: int = -1
        self.movie_transparent_frame: MovieTransparentFrame | None = None
        self.props: dict[int, int] = {}  # every value seen in the 0xD212 events list
        self.prop_descriptors: dict[int, FujiPropDescriptor] = {}
        self._lv_buf = bytearray()
        self._ev_buf = bytearray()

    @property
    def connected(self) -> bool:
        return self._cmd_sock is not None

    @property
    def s1_locked(self) -> bool:
        return self._s1_locked

    @property
    def focus_xy(self) -> tuple[int, int]:
        return decode_focus_point(self.focus_point)

    def _recv_exact(self, sock: socket.socket, n: int) -> bytes:
        chunks: list[bytes] = []
        remaining = n
        while remaining > 0:
            chunk = sock.recv(remaining)
            if not chunk:
                raise FujiLinkError("Socket closed by camera")
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

    def _send_init_handshake(self) -> str:
        assert self._cmd_sock is not None
        header = struct.pack(
            "<IIIIIII",
            0x52,
            1,
            0x8F53E4F2,
            0x5D48A5AD,
            0x0B7FB287,
            0xD0DED5D3,
            0x00000000,
        )
        name_bytes = self.client_name[:25].encode("utf-16-le")
        pkt = bytearray(0x52)
        pkt[: len(header)] = header
        pkt[len(header) : len(header) + len(name_bytes)] = name_bytes
        self._cmd_sock.sendall(bytes(pkt))

        len_bytes = self._recv_exact(self._cmd_sock, 4)
        pkt_len = struct.unpack("<I", len_bytes)[0]
        if pkt_len < 8 or pkt_len > 4096:
            raise FujiPtpError(f"Invalid init ack length: {pkt_len}")
        body = self._recv_exact(self._cmd_sock, pkt_len - 4)
        full = len_bytes + body
        pkt_type = struct.unpack("<I", full[4:8])[0]
        if pkt_type != 2:
            raise FujiPtpError(f"Init failed, packet type=0x{pkt_type:X}")
        self.camera_name = full[28:].decode("utf-16-le", errors="ignore").rstrip("\x00")
        return self.camera_name

    def _ptp_transact(
        self,
        code: int,
        params: list[int] | None = None,
        out_data: bytes | None = None,
        timeout: float = 10.0,
    ) -> tuple[int, bytes]:
        with self._lock:
            if self._cmd_sock is None:
                raise FujiPtpError("Not connected")
            try:
                return self._ptp_transact_locked(code, params or [], out_data, timeout)
            except FujiLinkError:
                self._drop_sockets()
                raise
            except (socket.timeout, OSError) as exc:
                # A timed-out/broken transaction leaves the TCP stream desynchronised:
                # drop the socket so callers can reconnect cleanly.
                self._drop_sockets()
                raise FujiLinkError(f"PTP 0x{code:04X} link error: {exc}") from exc

    def _drop_sockets(self) -> None:
        self.liveview_active = False
        self._s1_locked = False
        for attr in ("_vid_sock", "_ev_sock", "_cmd_sock"):
            s = getattr(self, attr)
            if s is not None:
                try:
                    s.close()
                except OSError:
                    pass
                setattr(self, attr, None)
        self._open_capture_tx = 0
        self._movie_capture_tx = 0
        self.movie_recording = False
        self._s1_locked = False

    def _ptp_transact_locked(
        self,
        code: int,
        params: list[int],
        out_data: bytes | None,
        timeout: float,
    ) -> tuple[int, bytes]:
        assert self._cmd_sock is not None
        self._cmd_sock.settimeout(timeout)
        self._tx_id += 1
        tx = self._tx_id

        cmd_len = 12 + 4 * len(params)
        cmd_pkt = struct.pack(
            f"<IHHI{len(params)}I",
            cmd_len,
            PTP_PKT_COMMAND,
            code,
            tx,
            *params,
        )
        self._cmd_sock.sendall(cmd_pkt)

        if out_data is not None:
            data_len = 12 + len(out_data)
            data_pkt = struct.pack("<IHHI", data_len, PTP_PKT_DATA, code, tx) + out_data
            self._cmd_sock.sendall(data_pkt)

        payload = b""
        while True:
            hdr = self._recv_exact(self._cmd_sock, 4)
            pkt_len = struct.unpack("<I", hdr)[0]
            if pkt_len == 8:
                tail = self._recv_exact(self._cmd_sock, 4)
                if struct.unpack("<I", tail)[0] == 0xFFFFFFFF:
                    raise FujiLinkError("Camera sent goodbye packet")
                raise FujiLinkError("Unexpected 8-byte packet")
            if pkt_len < 12:
                raise FujiLinkError(f"Invalid PTP packet length: {pkt_len}")
            rest = self._recv_exact(self._cmd_sock, pkt_len - 4)
            pkt_type, resp_code, _ = struct.unpack("<HHI", rest[:8])
            pkt_body = rest[8:]
            if pkt_type == PTP_PKT_DATA:
                payload = pkt_body
            elif pkt_type == PTP_PKT_RESPONSE:
                return resp_code, payload
            else:
                raise FujiLinkError(f"Unexpected PTP packet type: {pkt_type}")

    def _ptp_cmd(self, code: int, params: list[int] | None = None, timeout: float = 10.0) -> bytes:
        rc, payload = self._ptp_transact(code, params=params, timeout=timeout)
        if rc != PTP_RC_OK:
            raise FujiPtpError(f"PTP 0x{code:04X} returned 0x{rc:04X}")
        return payload

    def get_prop(self, prop_code: int) -> bytes:
        return self._ptp_cmd(OC_GET_DEVICE_PROP_VALUE, [prop_code])

    def get_prop_int(self, prop_code: int) -> int:
        data = self.get_prop(prop_code)
        if len(data) == 1:
            return data[0]
        if len(data) == 2:
            return struct.unpack("<H", data)[0]
        if len(data) >= 4:
            return struct.unpack("<I", data[:4])[0]
        return 0

    def get_prop_str(self, prop_code: int) -> str:
        raw = self.get_prop(prop_code)
        if not raw:
            return ""
        txt, _ = _read_ptp_string(raw, 0)
        if not txt:
            txt = raw.decode("ascii", errors="ignore").strip("\x00 ")
        return txt.strip()

    def fetch_movie_transparent_frame(self) -> MovieTransparentFrame | None:
        """Query XApp 0xD2B7 ('lX,lY,lLength_H,lLength_V,lAlpha') for movie crop frame overlay."""
        if not self.movie_mode:
            self.movie_transparent_frame = None
            return None
        try:
            s = self.get_prop_str(DPC_FUJI_MOVIE_TRANSPARENT_FRAME)
        except FujiLinkError:
            raise
        except FujiPtpError:
            self.movie_transparent_frame = None
            return None
        parts = [p.strip() for p in s.split(",")]
        if len(parts) < 5:
            self.movie_transparent_frame = None
            return None
        try:
            lx, ly, lw, lh, la = (int(parts[i]) for i in range(5))
        except ValueError:
            self.movie_transparent_frame = None
            return None
        info = MovieTransparentFrame(x=lx, y=ly, width=lw, height=lh, alpha=la, raw=s)
        self.movie_transparent_frame = info
        return info

    def set_prop8(self, prop_code: int, value: int, timeout: float = 10.0) -> None:
        rc, _ = self._ptp_transact(
            OC_SET_DEVICE_PROP_VALUE,
            [prop_code],
            out_data=struct.pack("<B", value & 0xFF),
            timeout=timeout,
        )
        if rc != PTP_RC_OK:
            raise FujiPtpError(f"SetDevicePropValue8(0x{prop_code:04X}, 0x{value:02X}) -> 0x{rc:04X}")

    def set_prop16(self, prop_code: int, value: int, timeout: float = 10.0) -> None:
        rc, _ = self._ptp_transact(
            OC_SET_DEVICE_PROP_VALUE,
            [prop_code],
            out_data=struct.pack("<H", value & 0xFFFF),
            timeout=timeout,
        )
        if rc != PTP_RC_OK:
            raise FujiPtpError(f"SetProp16 0x{prop_code:04X}={value} returned 0x{rc:04X}")

    def set_prop32(self, prop_code: int, value: int, timeout: float = 10.0) -> None:
        rc, _ = self._ptp_transact(
            OC_SET_DEVICE_PROP_VALUE,
            [prop_code],
            out_data=struct.pack("<I", value & 0xFFFFFFFF),
            timeout=timeout,
        )
        if rc != PTP_RC_OK:
            raise FujiPtpError(f"SetProp32 0x{prop_code:04X}=0x{value:X} returned 0x{rc:04X}")

    def set_prop_auto(self, prop_code: int, value: int, timeout: float = 10.0) -> None:
        pd = self.prop_descriptors.get(prop_code)
        if pd is not None and pd.dtype == 6:
            self.set_prop32(prop_code, value, timeout=timeout)
        else:
            self.set_prop16(prop_code, value, timeout=timeout)

    def _dial(self, port: int, timeout: float) -> socket.socket:
        src = (self.local_ip, 0) if self.local_ip else None
        try:
            sock = socket.create_connection((self.host, port), timeout=timeout, source_address=src)
        except OSError as exc:
            # WinError 10049 (WSAEADDRNOTAVAIL) happens if the adapter briefly renews its 192.168.0.x lease.
            if getattr(exc, "winerror", 0) == 10049 and self.local_ip:
                import wifi_utils

                fresh_ip = wifi_utils.any_camera_ip()
                self.local_ip = fresh_ip
                src2 = (fresh_ip, 0) if fresh_ip else None
                sock = socket.create_connection((self.host, port), timeout=timeout, source_address=src2)
            else:
                raise
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return sock

    def connect(self, log_cb: Callable[[str], None] | None = None) -> str:
        def log(msg: str) -> None:
            if log_cb:
                log_cb(msg)

        last_err: Exception | None = None
        for attempt in range(1, 5):
            self.disconnect()
            try:
                with self._lock:
                    log(f"Connecting TCP {self.host}:{FUJI_CMD_PORT} (src={self.local_ip or 'auto'}, try {attempt}/4)...")
                    self._cmd_sock = self._dial(FUJI_CMD_PORT, timeout=2.5)
                    self._tx_id = 0

                    cam_name = self._send_init_handshake()
                    log(f"PTP/IP Init Ack: '{cam_name}'")
                    time.sleep(0.55)

                    self._tx_id = 0
                    log("Sending OpenSession(1)...")
                    rc, _ = self._ptp_transact(OC_OPEN_SESSION, [self._session_id])
                    if rc not in (PTP_RC_OK, PTP_RC_SESSION_ALREADY_OPEN):
                        raise FujiPtpError(f"OpenSession failed: 0x{rc:04X}")
                    log("OpenSession OK")

                    self.camera_state = -1
                    self.get_events()
                    waited = 0
                    while self.camera_state in (CAM_STATE_WAIT_FOR_ACCESS, -1) and waited < 60:
                        if waited == 0:
                            log("Camera waiting for access confirmation (press OK on camera if prompted)...")
                        time.sleep(0.25)
                        waited += 1
                        self.get_events()
                    log(f"CameraState={self.camera_state}, Objects={self.num_objects}")

                    for attr, code in (
                        ("remote_img_view_version", DPC_FUJI_REMOTE_GET_OBJ_VERSION),
                        ("remote_version", DPC_FUJI_REMOTE_VERSION),
                    ):
                        try:
                            setattr(self, attr, self.get_prop_int(code))
                        except FujiPtpError:
                            setattr(self, attr, -1)

                    self.is_xapp_mode = self.remote_version == -1 or self.remote_version >= 0x20007
                    log(
                        f"RemoteVersion=0x{self.remote_version & 0xFFFFFFFF:X}, "
                        f"RemoteImgViewVer=0x{self.remote_img_view_version & 0xFFFFFFFF:X}, "
                        f"XApp={self.is_xapp_mode}"
                    )
                    return cam_name
            except Exception as exc:
                last_err = exc
                log(f"Connect attempt {attempt} failed: {exc}")
                self.disconnect()
                if attempt < 4:
                    time.sleep(0.75 * attempt)
        assert last_err is not None
        raise last_err

    def get_events(self, timeout: float = 10.0) -> list[tuple[int, int]]:
        rc, payload = self._ptp_transact(OC_GET_DEVICE_PROP_VALUE, [DPC_FUJI_EVENTS_LIST], timeout=timeout)
        if rc != PTP_RC_OK or len(payload) < 2:
            return []
        count = struct.unpack("<H", payload[:2])[0]
        events: list[tuple[int, int]] = []
        offset = 2
        for _ in range(count):
            if offset + 6 > len(payload):
                break
            code, val = struct.unpack("<HI", payload[offset : offset + 6])
            offset += 6
            events.append((code, val))
            self.props[code] = val
            if code == DPC_FUJI_OBJECT_COUNT:
                self.num_objects = val
            elif code == DPC_FUJI_CAMERA_STATE:
                self.camera_state = val
            elif code == DPC_FNUMBER:
                self.fnumber = val
            elif code == DPC_FUJI_EXPOSURE_INDEX:
                self.iso = val
            elif code in (DPC_FUJI_SHUTTER_SPEED2, DPC_FUJI_SHUTTER_SPEED):
                self.shutter_speed = val
            elif code == DPC_EXPOSURE_BIAS:
                self.exposure_bias = val
            elif code == DPC_FUJI_FILM_SIMULATION:
                self.film_sim = val
            elif code == DPC_WHITE_BALANCE:
                self.white_balance = val
            elif code == DPC_FUJI_COLOR_TEMPERATURE:
                self.color_temp = val
            elif code == DPC_FUJI_DRANGE_MODE:
                self.drange = val
            elif code == DPC_CAPTURE_DELAY:
                self.capture_delay = val
            elif code == DPC_FUJI_BATTERY_LEVEL:
                self.battery = val
            elif code == DPC_FOCUS_MODE:
                self.focus_mode = val
            elif code == DPC_FUJI_FOCUS_POINT:
                self.focus_point = val
            elif code == DPC_FUJI_AF_STATUS:
                self.af_status = val
            elif code == DPC_FUJI_FOCUS_POINTS:
                grid = FOCUS_GRID_NAMES.get(val)
                if grid:
                    self.focus_grid = (grid[0], grid[1])
            elif code == DPC_EXPOSURE_PROGRAM_MODE:
                self.exposure_program = val
            elif code == DPC_FUJI_CAPTURE_REMAINING:
                self.shots_remaining = val
            elif code == DPC_FUJI_MOVIE_REMAINING:
                self.movie_remaining = val
            elif code == DPC_FUJI_QUALITY:
                self.image_quality = val
            elif code == DPC_FUJI_REC_MODE:
                self.rec_mode = val
            elif code == DPC_FUJI_ASPECT_RATIO:
                self.image_aspect = val
            elif code == 0xD02B:
                self.movie_iso = val
            elif code == DPC_FLASH_MODE:
                self.flash_mode = val
            elif code == DPC_FUJI_FACE_DETECTION:
                self.face_detection = val
            elif code == DPC_FUJI_EYE_AF_MODE:
                self.eye_af_mode = val
        return events

    def sync_live_props(self, full: bool = False, timeout: float = 4.0) -> None:
        """Poll 0xD212 events plus direct GetDevicePropValue for live Exposure & Image controls."""
        with self._lock:
            self.get_events(timeout=timeout)
            targets: list[tuple[str, int, bool]] = [
                # (attr, dpc, allow_zero)
                ("fnumber", DPC_FNUMBER, False),
                ("shutter_speed", DPC_FUJI_SHUTTER_SPEED2, False),
                ("iso", DPC_FUJI_EXPOSURE_INDEX, False),
                ("exposure_bias", DPC_EXPOSURE_BIAS, True),
                ("film_sim", DPC_FUJI_FILM_SIMULATION, False),
                ("white_balance", DPC_WHITE_BALANCE, False),
                ("capture_delay", DPC_CAPTURE_DELAY, True),
            ]
            if full:
                targets += [
                    ("exposure_program", DPC_EXPOSURE_PROGRAM_MODE, False),
                    ("focus_mode", DPC_FOCUS_MODE, False),
                    ("focus_point", DPC_FUJI_FOCUS_POINT, False),
                    ("image_quality", DPC_FUJI_QUALITY, False),
                    ("rec_mode", DPC_FUJI_REC_MODE, True),
                    ("color_temp", DPC_FUJI_COLOR_TEMPERATURE, False),
                    ("image_aspect", DPC_FUJI_ASPECT_RATIO, False),
                    ("movie_iso", 0xD02B, False),
                    ("flash_mode", DPC_FLASH_MODE, False),
                    ("face_detection", DPC_FUJI_FACE_DETECTION, False),
                    ("eye_af_mode", DPC_FUJI_EYE_AF_MODE, False),
                ]
            for attr, dpc, allow_zero in targets:
                try:
                    val = self.get_prop_int(dpc)
                    if val != 0 or allow_zero:
                        setattr(self, attr, val)
                        self.props[dpc] = val
                except FujiLinkError:
                    raise
                except FujiPtpError:
                    pass
            if full:
                if self.movie_mode:
                    self.fetch_movie_transparent_frame()
                else:
                    self.movie_transparent_frame = None

    def fetch_property_descriptors(self) -> dict[int, FujiPropDescriptor]:
        rc, payload = self._ptp_transact(OC_FUJI_GET_PROP_DESCRIPTORS)
        if rc != PTP_RC_OK or len(payload) < 4:
            return self.prop_descriptors
        n_entries = struct.unpack("<I", payload[:4])[0]
        of = 4
        parsed: dict[int, FujiPropDescriptor] = {}
        for _ in range(n_entries):
            if of + 9 > len(payload):
                break
            start_of = of
            this_len, code, dtype = struct.unpack("<IHH", payload[of : of + 8])
            of += 9
            if dtype in (3, 4):
                if of + 7 > len(payload):
                    break
                default_val = struct.unpack("<I", payload[of : of + 4])[0]
                of += 5
                n_items = struct.unpack("<H", payload[of : of + 2])[0]
                of += 2
                vals = []
                for _ in range(n_items):
                    if of + 2 > len(payload):
                        break
                    vals.append(struct.unpack("<H", payload[of : of + 2])[0])
                    of += 2
                parsed[code] = FujiPropDescriptor(code=code, dtype=dtype, default_val=default_val, options=vals)
            elif dtype == 6:
                if of + 11 > len(payload):
                    break
                default_val = struct.unpack("<I", payload[of : of + 4])[0]
                of += 9
                n_items = struct.unpack("<H", payload[of : of + 2])[0]
                of += 2
                vals = []
                for _ in range(n_items):
                    if of + 4 > len(payload):
                        break
                    vals.append(struct.unpack("<I", payload[of : of + 4])[0])
                    of += 4
                parsed[code] = FujiPropDescriptor(code=code, dtype=dtype, default_val=default_val, options=vals)
            of = start_of + this_len
        self.prop_descriptors = parsed
        return parsed

    def enter_liveview(self, log_cb: Callable[[str], None] | None = None, force_reopen: bool = False) -> None:
        def log(msg: str) -> None:
            if log_cb:
                log_cb(msg)

        with self._lock:
            if self._open_capture_tx:
                self.leave_liveview()
            if force_reopen:
                for attr in ("_vid_sock", "_ev_sock"):
                    s = getattr(self, attr)
                    if s is not None:
                        try:
                            s.close()
                        except OSError:
                            pass
                        setattr(self, attr, None)
            try:
                self.set_prop16(DPC_FUJI_CAMERA_STATE, CAM_STATE_REMOTE_ACCESS)
            except FujiPtpError:
                pass
            self.get_events()

            # Try XApp liveview mode (22) first, fall back to standard remote mode (5)
            entered_mode = False
            if self.is_xapp_mode:
                try:
                    self.set_prop16(DPC_FUJI_CLIENT_STATE, CLIENT_STATE_REMOTE_LIVE_VIEW_XAPP, timeout=30.0)
                    entered_mode = True
                    try:
                        df2a = self.get_prop_int(DPC_FUJI_UNKNOWN_DF2A)
                        self.set_prop32(DPC_FUJI_UNKNOWN_DF2A, df2a)
                    except FujiPtpError:
                        pass
                except FujiPtpError as exc:
                    log(f"XApp LiveView mode 22 note ({exc}), trying mode 5...")

            if not entered_mode:
                self.set_prop16(DPC_FUJI_CLIENT_STATE, CLIENT_STATE_REMOTE_MODE, timeout=30.0)
                if self.remote_version != -1:
                    try:
                        self.set_prop32(DPC_FUJI_REMOTE_VERSION, FUJI_CAM_CONNECT_REMOTE_VER)
                    except FujiPtpError:
                        pass

            self.fetch_property_descriptors()
            self.movie_mode = DPC_FUJI_MOVIE_ISO in self.prop_descriptors
            self.sync_live_props(full=True)
            try:
                grid = FOCUS_GRID_NAMES.get(self.get_prop_int(DPC_FUJI_FOCUS_POINTS))
                if grid:
                    self.focus_grid = (grid[0], grid[1])
                    log(f"AF grid: {grid[2]}")
            except FujiLinkError:
                raise
            except FujiPtpError:
                pass

            self._open_capture_tx = self._tx_id + 1
            self._ptp_cmd(OC_INITIATE_OPEN_CAPTURE, [0, 0])
            log(f"InitiateOpenCapture OK (tx={self._open_capture_tx})")
            self.get_events()
            time.sleep(0.15)

            self._lv_buf.clear()
            self._ev_buf.clear()
            self._drain_sock(self._vid_sock)
            self._drain_sock(self._ev_sock)
            if self._ev_sock is None:
                for dial_try in range(3):
                    try:
                        self._ev_sock = self._dial(FUJI_EVENT_PORT, timeout=4.0)
                        break
                    except OSError:
                        if dial_try == 2:
                            raise
                        time.sleep(0.25)
                self._ev_sock.settimeout(0.05)
            if self._vid_sock is None:
                for dial_try in range(3):
                    try:
                        self._vid_sock = self._dial(FUJI_LIVEVIEW_PORT, timeout=4.0)
                        break
                    except OSError:
                        if dial_try == 2:
                            raise
                        time.sleep(0.25)
                self._vid_sock.settimeout(1.0)
            self.liveview_active = True
            log("Live View stream socket (55742) connected!")

    def read_liveview_frame(self) -> bytes | None:
        """Return the next JPEG frame (or None on timeout).

        Frames are `uint32 len` + 14 header bytes + JPEG. The reader keeps a buffer
        across timeouts and re-synchronises on the JPEG SOI marker if the stream
        ever gets out of step, so a slow frame no longer corrupts the stream.
        """
        sock = self._vid_sock
        if sock is None or not self.liveview_active:
            return None
        buf = self._lv_buf
        while True:
            if len(buf) >= 20:
                frame_len = struct.unpack_from("<I", buf, 0)[0]
                if 20 < frame_len <= 8 * 1024 * 1024 and buf[18:20] == b"\xff\xd8":
                    if len(buf) >= frame_len:
                        jpg = bytes(buf[18:frame_len])
                        del buf[:frame_len]
                        return jpg
                else:
                    # Out of sync: find next SOI and assume its 18-byte header precedes it.
                    soi = buf.find(b"\xff\xd8", 19)
                    if soi >= 18:
                        del buf[: soi - 18]
                    else:
                        del buf[: max(0, len(buf) - 19)]
                    continue
            try:
                chunk = sock.recv(256 * 1024)
            except socket.timeout:
                return None
            if not chunk:
                raise FujiLinkError("Live View socket closed by camera")
            buf += chunk
            if len(buf) > 16 * 1024 * 1024:
                buf.clear()

    def read_events(self) -> list[tuple[int, list[int]]]:
        """Drain the async event channel (55741). Returns [(event_code, params)]."""
        sock = self._ev_sock
        if sock is None:
            return []
        try:
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    return []
                self._ev_buf += chunk
                if len(chunk) < 65536:
                    break
        except (socket.timeout, BlockingIOError):
            pass
        except OSError:
            return []
        out: list[tuple[int, list[int]]] = []
        buf = self._ev_buf
        while len(buf) >= 12:
            pkt_len = struct.unpack_from("<I", buf, 0)[0]
            if pkt_len < 12 or pkt_len > 4096:
                buf.clear()
                break
            if len(buf) < pkt_len:
                break
            _ptype, ev_code, _tx = struct.unpack_from("<HHI", buf, 4)
            n_params = (pkt_len - 12) // 4
            params = list(struct.unpack_from(f"<{n_params}I", buf, 12)) if n_params else []
            out.append((ev_code, params))
            del buf[:pkt_len]
        return out

    def _drain_sock(self, sock: socket.socket | None) -> None:
        if sock is None:
            return
        prev = sock.gettimeout()
        try:
            sock.settimeout(0.01)
            for _ in range(32):
                data = sock.recv(65536)
                if not data:
                    break
        except (socket.timeout, BlockingIOError, OSError):
            pass
        finally:
            try:
                sock.settimeout(prev)
            except OSError:
                pass

    def leave_liveview(self, keep_sockets: bool = False) -> None:
        """End Live View capture.

        By default closes 55741/55742 so Live View stop/restart always gets fresh sockets.
        `enter_gallery()` passes `keep_sockets=True` (matching `libfuji`'s
        `opened_liveview_sockets`) to avoid `WinError 10061` if switching back.
        """
        with self._lock:
            self.liveview_active = False
            if self._cmd_sock is not None and self._open_capture_tx:
                try:
                    self.get_events()
                    self._ptp_cmd(OC_TERMINATE_OPEN_CAPTURE, [self._open_capture_tx])
                except FujiPtpError:
                    pass
            self._open_capture_tx = 0
            self._movie_capture_tx = 0
            self.movie_recording = False
            self._s1_locked = False
            self._lv_buf.clear()
            self._ev_buf.clear()
            if keep_sockets:
                self._drain_sock(self._vid_sock)
                self._drain_sock(self._ev_sock)
            else:
                for attr in ("_vid_sock", "_ev_sock"):
                    s = getattr(self, attr)
                    if s is not None:
                        try:
                            s.close()
                        except OSError:
                            pass
                        setattr(self, attr, None)

    def probe_camera_info(self) -> dict[str, str]:
        """Best-effort read of optional status/info DPCs documented in libfuji."""
        out: dict[str, str] = {}
        with self._lock:
            for name, code, is_str in (
                ("FirmwareVersion", DPC_FUJI_FIRMWARE_VERSION, True),
                ("LensNameAndSerial", DPC_FUJI_LENS_NAME_SERIAL, True),
                ("Geolocation", DPC_FUJI_GEOLOCATION, True),
                ("ShotCount", DPC_FUJI_SHOT_COUNT, False),
                ("TotalShotCount", DPC_FUJI_TOTAL_SHOT_COUNT, False),
                ("MediaCapacity", DPC_FUJI_MEDIA_CAPACITY, False),
                ("MediaStatus", DPC_FUJI_MEDIA_STATUS, False),
                ("BatteryInfo1", DPC_FUJI_BATTERY_INFO1, False),
                ("BatteryInfo2", DPC_FUJI_BATTERY_INFO2, False),
            ):
                try:
                    raw = self.get_prop(code)
                    if not raw:
                        continue
                    if is_str:
                        txt, _ = _read_ptp_string(raw, 0)
                        if not txt:
                            txt = raw.decode("ascii", errors="ignore").strip("\x00 ")
                        if txt:
                            out[name] = txt
                    else:
                        val = (
                            struct.unpack("<I", raw[:4])[0]
                            if len(raw) >= 4
                            else (struct.unpack("<H", raw[:2])[0] if len(raw) >= 2 else raw[0])
                        )
                        out[name] = str(val)
                except FujiLinkError:
                    raise
                except FujiPtpError:
                    pass
        return out

    # ------------------------------------------------------------------ focus
    def _af_param(self) -> int:
        """0x9026 param for the current AF point (0 = camera's own point)."""
        x, y = self.focus_xy
        return encode_focus_point(x, y) if (x and y) else 0

    def set_focus_point(self, x: int, y: int) -> int:
        """Move the AF point to grid cell (x, y) (1-based) and focus there (touch AF).

        Returns the AF status (0xD209) observed afterwards.
        """
        cols, rows = self.focus_grid
        x = max(1, min(cols, int(x)))
        y = max(1, min(rows, int(y)))
        with self._lock:
            if self._s1_locked:
                self._unlock_s1_if_needed()
                time.sleep(0.05)
            self.af_status = 0
            self._ptp_cmd(OC_FUJI_SET_FOCUS_POINT, [encode_focus_point(x, y)], timeout=8.0)
            self._s1_locked = True
            self.focus_point = ((x & 0xFF) << 8) | (y & 0xFF)
            self.get_events()
            return self.af_status

    def half_press(self) -> int:
        """S1 half-press (AF + AE lock) at the current AF point."""
        with self._lock:
            self.af_status = 0
            self._ptp_cmd(OC_FUJI_LOCK_S1, [self._af_param()], timeout=8.0)
            self._s1_locked = True
            self.get_events()
            return self.af_status

    def release_focus(self) -> None:
        with self._lock:
            rc, _ = self._ptp_transact(OC_FUJI_UNLOCK_S1, [], timeout=6.0)
            if rc != PTP_RC_OK:
                rc, _ = self._ptp_transact(OC_FUJI_UNLOCK_S1, [0], timeout=6.0)
            self._s1_locked = False
            self.get_events()

    def set_ae_af_lock(self, locked: bool) -> int:
        """Toggle hardware S1 AE/AF lock (0x9026 lock / 0x9027 release)."""
        if locked:
            return self.half_press()
        self.release_focus()
        return self.af_status

    def _unlock_s1_if_needed(self) -> None:
        """Release S1 half-press (AF/AE lock) before changing exposure/image settings."""
        if (self._s1_locked or self.af_status == 1) and self.connected:
            try:
                rc, _ = self._ptp_transact(OC_FUJI_UNLOCK_S1, [], timeout=6.0)
                if rc != PTP_RC_OK:
                    self._ptp_transact(OC_FUJI_UNLOCK_S1, [0], timeout=6.0)
            except FujiLinkError:
                raise
            except FujiPtpError:
                pass
            self._s1_locked = False
            time.sleep(0.05)

    def wait_af_result(self, timeout: float = 1.6) -> int:
        """Poll the events list until AF status settles (2 = OK, 3 = failed).

        On X100VI in XApp mode / AF-C, 0xD209 often settles on 1 (Focusing/Locked)
        without transitioning to 2; cap waiting after status 1 is seen so repeated
        touch-AF clicks stay responsive.
        """
        deadline = time.monotonic() + timeout
        locked_since = 0.0
        while time.monotonic() < deadline:
            self.get_events()
            if self.af_status in (2, 3):
                break
            if self.af_status == 1:
                if not locked_since:
                    locked_since = time.monotonic()
                elif time.monotonic() - locked_since >= 0.45:
                    break
            time.sleep(0.10)
        return self.af_status

    def autofocus(self, timeout: float = 2.5) -> int:
        """Half-press, wait for the AF result, return status (keeps the lock)."""
        with self._lock:
            self.half_press()
            return self.wait_af_result(timeout)

    def set_focus_mode(self, mode: int) -> None:
        with self._lock:
            self._unlock_s1_if_needed()
            self.set_prop16(DPC_FOCUS_MODE, mode)
            self.focus_mode = mode
            self.get_events()

    def mf_step(self, delta: int) -> int:
        """Experimental manual-focus drive via 0xD171 (works on USB tether bodies)."""
        with self._lock:
            cur = self.get_prop_int(DPC_FUJI_FOCUS_POSITION)
            cur_s = struct.unpack("<h", struct.pack("<H", cur & 0xFFFF))[0]
            new = cur_s + int(delta)
            rc, _ = self._ptp_transact(
                OC_SET_DEVICE_PROP_VALUE, [DPC_FUJI_FOCUS_POSITION], out_data=struct.pack("<h", new)
            )
            if rc != PTP_RC_OK:
                raise FujiPtpError(f"MF drive (0xD171) rejected: 0x{rc:04X}")
            self.get_events()
            return new

    # ---------------------------------------------------------------- capture
    def set_movie_mode(self, movie: bool, log_cb: Callable[[str], None] | None = None) -> bool:
        """Switch XApp shooting mode via 1-byte UINT8 DPC 0xD246 (0 = Still, 1 = Movie)."""
        target = 1 if movie else 0
        with self._lock:
            self._unlock_s1_if_needed()
            self.set_prop8(DPC_FUJI_DRIVE_MODE, target, timeout=8.0)
            time.sleep(0.45)
            self.get_events()
            self.fetch_property_descriptors()
            self.movie_mode = (DPC_FUJI_MOVIE_ISO in self.prop_descriptors) or movie
            self.sync_live_props(full=True)
            if log_cb:
                mode_s = "Movie" if self.movie_mode else "Still"
                log_cb(f"DriveMode (0xD246) -> {mode_s} (descriptors={len(self.prop_descriptors)})")
            return self.movie_mode

    def capture_photo(self, autofocus: bool = True) -> None:
        with self._lock:
            if self.movie_mode:
                self.set_movie_mode(False)
            if autofocus:
                self.af_status = 0
                try:
                    self._ptp_cmd(OC_FUJI_LOCK_S1, [self._af_param()])
                    self.wait_af_result(2.0)
                except FujiLinkError:
                    raise
                except FujiPtpError:
                    pass
            try:
                self._ptp_cmd(OC_INITIATE_CAPTURE, [0, 0], timeout=15.0)
            finally:
                if autofocus and self.connected:
                    try:
                        self._ptp_transact(OC_FUJI_UNLOCK_S1, [])
                    except FujiPtpError:
                        pass
                self._s1_locked = False
            if self.connected:
                self.get_events()

    def get_capture_preview(self, handle: int = 0) -> bytes:
        """Consume the post-shot capture preview (OC 0x9022) after event 0xC001.

        On X100VI in XApp Live View mode, the camera pauses the 55742 stream
        after emitting 0xC001 (PTP_EC_FUJI_PREVIEW_AVAILABLE) until the client
        fetches/acknowledges the preview via 0x9022.
        """
        with self._lock:
            candidates: list[list[int]] = [[]]
            if handle:
                candidates.append([handle])
            candidates.append([0])
            last_rc = 0
            for params in candidates:
                rc, data = self._ptp_transact(OC_FUJI_GET_CAPTURE_PREVIEW, params, timeout=6.0)
                last_rc = rc
                if rc == PTP_RC_OK:
                    try:
                        self.get_events()
                    except FujiPtpError:
                        pass
                    return data
            raise FujiPtpError(f"GetCapturePreview (0x9022) returned 0x{last_rc:04X}")

    def lock_af(self) -> None:
        self.half_press()

    def unlock_af(self) -> None:
        self.release_focus()

    def start_movie(self, log_cb: Callable[[str], None] | None = None) -> None:
        """Start XApp movie recording: ensure 0xD246=1 (Movie), send 0x9020 [0, 0], save tx_id."""
        with self._lock:
            self._unlock_s1_if_needed()
            if not self.movie_mode:
                self.set_movie_mode(True, log_cb=log_cb)
            movie_tx = self._tx_id + 1
            rc, _ = self._ptp_transact(OC_FUJI_INITIATE_MOVIE_CAPTURE, [0, 0], timeout=10.0)
            if log_cb:
                log_cb(f"0x9020 [0, 0] (tx={movie_tx}) -> rc=0x{rc:04X}")
            if rc != PTP_RC_OK:
                raise FujiPtpError(f"InitiateMovieCapture (0x9020) returned 0x{rc:04X}")
            self._movie_capture_tx = movie_tx
            self.movie_recording = True
            self.get_events()

    def stop_movie(self, log_cb: Callable[[str], None] | None = None) -> None:
        """Stop XApp movie recording: send 0x9021 [saved_tx_id]."""
        with self._lock:
            tx = self._movie_capture_tx
            rc, _ = self._ptp_transact(OC_FUJI_TERMINATE_MOVIE_CAPTURE, [tx], timeout=10.0)
            if log_cb:
                log_cb(f"0x9021 [{tx}] -> rc=0x{rc:04X}")
            self._movie_capture_tx = 0
            self.movie_recording = False
            if rc != PTP_RC_OK:
                raise FujiPtpError(f"TerminateMovieCapture (0x9021) returned 0x{rc:04X}")
            time.sleep(0.5)
            self.get_events()

    def step_zoom(self, up: bool) -> None:
        with self._lock:
            self._unlock_s1_if_needed()
            self._ptp_cmd(OC_FUJI_STEP_ZOOM, [1 if up else 0])
            self.get_events()

    def step_shutter_speed(self, up: bool) -> None:
        with self._lock:
            self._unlock_s1_if_needed()
            self._ptp_cmd(OC_FUJI_STEP_SHUTTER_SPEED, [1 if up else 0])
            self.get_events()

    def step_fnumber(self, up: bool) -> None:
        with self._lock:
            self._unlock_s1_if_needed()
            self._ptp_cmd(OC_FUJI_STEP_FNUMBER, [1 if up else 0])
            self.get_events()

    def step_exposure_bias(self, up: bool) -> None:
        with self._lock:
            self._unlock_s1_if_needed()
            self._ptp_cmd(OC_FUJI_STEP_EXPOSURE_BIAS, [1 if up else 0])
            self.get_events()

    def set_iso(self, iso_val: int) -> None:
        with self._lock:
            self._unlock_s1_if_needed()
            dpc = DPC_FUJI_MOVIE_ISO if (self.movie_mode or DPC_FUJI_MOVIE_ISO in self.prop_descriptors) else DPC_FUJI_EXPOSURE_INDEX
            self.set_prop32(dpc, iso_val)
            self.get_events()

    def set_fnumber(self, fnumber_val: int) -> None:
        with self._lock:
            self._unlock_s1_if_needed()
            self.set_prop_auto(DPC_FNUMBER, fnumber_val)
            self.get_events()

    def set_film_simulation(self, sim_val: int) -> None:
        with self._lock:
            self._unlock_s1_if_needed()
            self.set_prop_auto(DPC_FUJI_FILM_SIMULATION, sim_val)
            self.get_events()

    def set_white_balance(self, wb_val: int) -> None:
        with self._lock:
            self._unlock_s1_if_needed()
            self.set_prop_auto(DPC_WHITE_BALANCE, wb_val)
            self.get_events()

    def set_color_temp(self, kelvin: int) -> None:
        """Set shooting color temperature in Kelvin (DPC 0xD017, 2500–10000 K)."""
        k = max(2500, min(10000, int(round(kelvin / 100) * 100)))
        with self._lock:
            self._unlock_s1_if_needed()
            if self.white_balance != 0x800B:
                try:
                    self.set_prop_auto(DPC_WHITE_BALANCE, 0x800B)
                except FujiPtpError:
                    pass
            try:
                self.set_prop16(DPC_FUJI_COLOR_TEMPERATURE, k)
            except FujiPtpError:
                self.set_prop32(DPC_FUJI_COLOR_TEMPERATURE, k)
            self.color_temp = k
            self.props[DPC_FUJI_COLOR_TEMPERATURE] = k
            self.get_events()

    def set_dynamic_range(self, dr_val: int) -> None:
        with self._lock:
            self._unlock_s1_if_needed()
            self.set_prop_auto(DPC_FUJI_DRANGE_MODE, dr_val)
            self.get_events()

    def set_capture_delay(self, delay_val: int) -> None:
        with self._lock:
            self._unlock_s1_if_needed()
            self.set_prop_auto(DPC_CAPTURE_DELAY, delay_val)
            self.get_events()

    def delete_object(self, handle: int) -> None:
        self._ptp_cmd(OC_DELETE_OBJECT, [handle])
        self.get_events()

    def set_object_rating(self, handle: int, rating: int) -> None:
        """Set 0..5 star rating on an SD card object via XApp OC 0x9058 ([rating, handle])."""
        r = max(0, min(5, int(rating)))
        with self._lock:
            self._ptp_cmd(OC_FUJI_SET_RATING, [r, int(handle)])
            self.get_events()

    def enter_gallery(self, log_cb: Callable[[str], None] | None = None) -> list[int]:
        def log(msg: str) -> None:
            if log_cb:
                log_cb(msg)

        with self._lock:
            if self.liveview_active:
                self.leave_liveview(keep_sockets=True)

            if self.is_xapp_mode:
                try:
                    self.get_events()
                    self.set_prop16(DPC_FUJI_CAMERA_STATE, CAM_STATE_REMOTE_ACCESS)
                    self.get_events()
                    self.get_events()
                except FujiPtpError:
                    pass
                try:
                    self.set_prop16(DPC_FUJI_CLIENT_STATE, CLIENT_STATE_REMOTE_IMG_VIEW_XAPP, timeout=30.0)
                    ver = self.get_prop_int(DPC_FUJI_REMOTE_PHOTO_VIEW_EX_VER)
                    self.set_prop32(DPC_FUJI_REMOTE_PHOTO_VIEW_EX_VER, ver)

                    self.set_prop16(DPC_FUJI_COMPRESS_SMALL, 0)
                    self.set_prop16(DPC_FUJI_ENABLE_CORRECT_SIZE, 0)
                    self.card_id = self.get_prop_int(DPC_FUJI_STORAGE_ID)

                    rc, _ = self._ptp_transact(OC_FUJI_GET_PREVIEW_OBJECT_INFO, [0x10000001])
                    if rc == 0x2013:
                        log("No SD card inserted")
                        return []
                    self._ptp_cmd(OC_FUJI_GET_PREVIEW_THUMB, [0x10000001])
                    self._ptp_cmd(OC_FUJI_GET_FILTER_PROPS)
                    self.get_prop_int(DPC_FUJI_UNKNOWN_D22B)
                    self._ptp_cmd(OC_FUJI_GET_IMAGE_IMPORT_DATES, [0, 30000])
                    filtered_count = self.get_prop_int(DPC_FUJI_FILTERED_OBJ_COUNT)
                    handles_raw = self.get_prop(DPC_FUJI_FILTERED_OBJ_HANDLES)
                    self.get_events()
                    if len(handles_raw) >= 4:
                        n = struct.unpack("<I", handles_raw[:4])[0]
                        handles = [
                            struct.unpack("<I", handles_raw[4 + i * 4 : 8 + i * 4])[0]
                            for i in range(min(n, (len(handles_raw) - 4) // 4))
                        ]
                        log(f"Gallery ready (XApp): {len(handles)} objects (count={filtered_count})")
                        if handles:
                            return handles
                except FujiPtpError as exc:
                    log(f"XApp gallery flow note ({exc}), falling back to standard remote gallery...")

            try:
                self.set_prop16(DPC_FUJI_CAMERA_STATE, CAM_STATE_REMOTE_ACCESS)
                self.get_events()
                self.set_prop16(DPC_FUJI_CLIENT_STATE, CLIENT_STATE_REMOTE_IMG_VIEW, timeout=30.0)
                self.set_prop32(DPC_FUJI_REMOTE_GET_OBJ_VERSION, 5)
            except FujiPtpError:
                pass
            self.get_events()

            if self.num_objects > 0:
                return list(range(1, self.num_objects + 1))
            return []

    def get_object_info(self, handle: int, prefer_ext: bool = False) -> PtpObjectInfo:
        d = b""
        if prefer_ext and self.is_xapp_mode:
            rc, ext_d = self._ptp_transact(OC_FUJI_GET_PREVIEW_OBJECT_INFO, [handle])
            if rc == PTP_RC_OK and len(ext_d) >= 52:
                d = ext_d
        if not d:
            d = self._ptp_cmd(OC_GET_OBJECT_INFO, [handle])
        if len(d) < 52:
            raise FujiPtpError(f"Short ObjectInfo ({len(d)} bytes)")
        (
            storage_id,
            obj_format,
            _protection,
            compressed_size,
            _thumb_fmt,
            thumb_size,
            _tw,
            _th,
            img_width,
            img_height,
            _bit_depth,
            _parent,
            _assoc_type,
            _assoc_desc,
            _seq,
        ) = struct.unpack("<IHHIIHIIIIIIHII", d[:52])
        of = 52
        filename, of = _read_ptp_string(d, of)
        date_created, of = _read_ptp_string(d, of)
        _date_mod, of = _read_ptp_string(d, of)
        keywords, of = _read_ptp_string(d, of)
        return PtpObjectInfo(
            handle=handle,
            storage_id=storage_id,
            obj_format=obj_format,
            compressed_size=compressed_size,
            thumb_size=thumb_size,
            img_width=img_width,
            img_height=img_height,
            filename=filename or f"OBJ_{handle:08X}.JPG",
            date_created=date_created,
            keywords=keywords,
        )

    def get_thumbnail(self, handle: int, prefer_ext: bool = False) -> bytes:
        with self._lock:
            if prefer_ext and self.is_xapp_mode:
                rc, data = self._ptp_transact(OC_FUJI_GET_PREVIEW_THUMB, [handle])
                if rc == PTP_RC_OK and len(data) >= 100:
                    return data
            try:
                self.get_object_info(handle)
            except FujiPtpError:
                pass
            rc, data = self._ptp_transact(OC_GET_THUMB, [handle])
            if rc != PTP_RC_OK or len(data) < 100:
                return b""
            return data

    def download_object(
        self,
        handle: int,
        dest_dir: Path,
        full_res: bool = True,
        progress_cb: Callable[[int, int], None] | None = None,
        skip_existing: bool = True,
    ) -> Path:
        dest_dir.mkdir(parents=True, exist_ok=True)
        with self._lock:
            oi = self.get_object_info(handle)
            # Per petabyt/libfuji (lib/fuji.c): compression only applies to JPEGs (0x3801).
            # RAF/MOV must force full-res (0xD226=2 / 0xD227=0) and reset after download
            # so gallery GetThumb performance does not degrade.
            effective_full = full_res or (oi.obj_format != 0x3801)
            try:
                if self.is_xapp_mode:
                    self.set_prop16(DPC_FUJI_COMPRESS_SMALL, 2 if effective_full else 1)
                else:
                    self.get_events()
                    self.set_prop16(DPC_FUJI_ENABLE_CORRECT_SIZE, 1 if effective_full else 0)
            except FujiPtpError:
                pass

            # Re-read ObjectInfo after size/compression prop update so compressed_size matches.
            oi = self.get_object_info(handle)
            total = max(1, oi.compressed_size)
            out_path = dest_dir / oi.filename
            if skip_existing and out_path.exists() and effective_full and out_path.stat().st_size == oi.compressed_size:
                if progress_cb:
                    progress_cb(total, total)
                return out_path
            tmp_path = out_path.with_name(out_path.name + ".part")

            read = 0
            try:
                with tmp_path.open("wb") as f:
                    while read < total:
                        cur = min(FUJI_MAX_PARTIAL_OBJECT, total - read)
                        chunk = self._ptp_cmd(OC_GET_PARTIAL_OBJECT, [handle, read, cur], timeout=20.0)
                        if not chunk:
                            break
                        f.write(chunk)
                        read += len(chunk)
                        if progress_cb:
                            progress_cb(read, total)
                tmp_path.replace(out_path)
            except BaseException:
                tmp_path.unlink(missing_ok=True)
                raise
            finally:
                if self.connected:
                    try:
                        if self.is_xapp_mode:
                            self.set_prop16(DPC_FUJI_COMPRESS_SMALL, 2)
                        else:
                            self.set_prop16(DPC_FUJI_ENABLE_CORRECT_SIZE, 0)
                    except FujiPtpError:
                        pass

            for _ in range(4):
                try:
                    self.get_events()
                except FujiPtpError:
                    break
            return out_path

    def disconnect(self) -> None:
        with self._lock:
            try:
                self.leave_liveview()
            except Exception:
                pass
            if self._cmd_sock is not None:
                try:
                    self._ptp_transact(OC_CLOSE_SESSION, timeout=2.0)
                except Exception:
                    pass
            sock = self._cmd_sock
            if sock is not None:
                try:
                    sock.sendall(struct.pack("<II", 8, 0xFFFFFFFF))
                except Exception:
                    pass
            self._drop_sockets()
