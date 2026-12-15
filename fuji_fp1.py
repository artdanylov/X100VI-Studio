"""Fujifilm X Raw Studio .FP1 XML & PTP 0xD185 binary RAW conversion profile codec.

Ported from petabyt/libfuji (`fp/src/d185.c`, `fp.h`, `data.c`, `xml.c`) with
X100VI / X-Processor 5 support (`IOPCode = 0xFF179503` from tiredboffin/fffw)
and bugfixes for WBShiftB / LensModulationOpt XML parsing.
"""

from __future__ import annotations

import struct
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

X100VI_IOP_CODE = 0xFF179503

# 0xD185 uint32 property indices
IDX_SHOOTING_CONDITION = 0
IDX_FILE_TYPE = 1
IDX_IMAGE_SIZE = 2
IDX_IMAGE_QUALITY = 3
IDX_EXPOSURE_BIAS = 4
IDX_DYNAMIC_RANGE = 5
IDX_WIDE_D_RANGE = 6
IDX_FILM_SIMULATION = 7
IDX_GRAIN_EFFECT_AND_SIZE = 8
IDX_CHROME_EFFECT = 9
IDX_WB_SHOOT_COND = 10
IDX_WB_MODE = 11
IDX_WB_SHIFT_R = 12
IDX_WB_SHIFT_B = 13
IDX_WB_COLOR_TEMP = 14
IDX_HIGHLIGHT_TONE = 15
IDX_SHADOW_TONE = 16
IDX_COLOR = 17
IDX_SHARPNESS = 18
IDX_NOISE_REDUCTION = 19
IDX_LENS_MODULATION = 20
IDX_COLOR_SPACE = 21
IDX_BLACK_IMAGE_TONE = 22
IDX_UNK_24 = 23
IDX_COLOR_CHROME_BLUE = 24
IDX_MONO_COLOR_RG = 25
IDX_CLARITY = 26

FILE_TYPES = {"JPG": 7, "TIF": 9, "TIF_16BIT": 11}
IMAGE_SIZES = {
    "S3x2": 1, "S16x9": 2, "S1x1": 3,
    "M3x2": 4, "M16x9": 5, "M1x1": 6,
    "L3x2": 7, "L16x9": 8, "L1x1": 9,
}
IMAGE_QUALITIES = {"Fine": 2, "Normal": 3}
SHOOTING_COND = {"ON": 1, "OFF": 2}
DRANGE = {"DR100": 100, "DR200": 200, "DR400": 400}
DRANGE_PRIO = {"OFF": 0, "0": 0, "P1": 1, "P2": 2, "P3": 3}

FILM_SIMS = {
    "Provia": 1,
    "Velvia": 2,
    "Astia": 3,
    "NEGAhi": 4,
    "NEGAStd": 5,
    "BW": 6,
    "BYe": 7,
    "BR": 8,
    "BG": 9,
    "Sepia": 10,
    "Classic": 11,
    "Acros": 12,
    "AcrosYe": 13,
    "AcrosR": 14,
    "AcrosG": 15,
    "Eterna": 16,
    "ClassicNEGA": 17,
    "BleachBypass": 18,
    "EternaBleachBypass": 18,
    "NostalgicNEGA": 19,
    "RealaACE": 20,
    "REALA": 20,
}

GRAIN_EFFECT = {"OFF": 1, "WEAK": 2, "STRONG": 3}
GRAIN_SIZE = {"SMALL": 0, "LARGE": 2}
CHROME_EFFECT = {"OFF": 1, "WEAK": 2, "STRONG": 3}
CHROME_BLUE = {"OFF": 0, "WEAK": 1, "STRONG": 2}
WB_MODES = {
    "AsShot": 0,
    "INVALID": 1,
    "Auto": 2,
    "Daylight": 4,
    "Incand": 6,
    "Uwater": 8,
    "FLight1": 0x8001,
    "FLight2": 0x8002,
    "FLight3": 0x8003,
    "Shade": 0x8006,
    "Temperature": 0x8007,
    "Custom1": 0x8008,
    "Custom2": 0x8009,
    "Custom3": 0x800A,
}
NOISE_REDUCTION = {
    "P4": 0x5000, "P3": 0x6000, "P2": 0x0000, "P1": 0x1000,
    "0": 0x2000,
    "M1": 0x3000, "M2": 0x4000, "M3": 0x7000, "M4": 0x8000,
}
COLOR_SPACE = {"sRGB": 1, "AdobeRGB": 2}
LENS_MOD = {"ON": 1, "OFF": 2}

EV_XML_TO_VAL = {
    "P3P00": 3000, "P2P67": 2667, "P2P33": 2333, "P2P0": 2000, "P2P00": 2000,
    "P1P67": 1667, "P1P33": 1333, "P1P00": 1000, "P0P67": 667, "P0P33": 333,
    "0": 0, "P0P00": 0,
    "M0P33": -333, "M0P67": -667, "M1P00": -1000, "M1P33": -1333, "M1P67": -1667,
    "M2P00": -2000, "M2P33": -2333, "M2P67": -2667, "M3P00": -3000,
}


def _parse_signed_tenth(txt: str) -> int | None:
    """Parse FP1 range strings like 'P2', 'P1P5', 'M0P5', '0' into signed int * 10."""
    s = txt.strip()
    if not s:
        return None
    if s == "0":
        return 0
    sign = 1
    if s[0] == "P":
        s = s[1:]
    elif s[0] == "M":
        sign = -1
        s = s[1:]
    if "P" in s:
        whole, frac = s.split("P", 1)
        val = int(whole or "0") * 10 + (5 if frac.startswith("5") else int(frac or "0"))
    else:
        val = int(s) * 10
    return sign * val


def _format_signed_tenth(val_x10: int) -> str:
    """Format signed int * 10 into FP1 string ('0', 'P2', 'P1P5', 'M0P5')."""
    if val_x10 == 0:
        return "0"
    prefix = "P" if val_x10 > 0 else "M"
    av = abs(int(val_x10))
    whole, frac = av // 10, av % 10
    if frac == 0:
        return f"{prefix}{whole}"
    return f"{prefix}{whole}P{frac}"


def _format_signed_int_fp1(val: int) -> str:
    if val == 0:
        return "0"
    return f"P{val}" if val > 0 else f"M{abs(val)}"


FILM_SIM_UI: list[tuple[int, str, str]] = [
    # (0xD185 value, FP1 XML tag, Human-readable UI name)
    (1, "Provia", "PROVIA / Standard"),
    (2, "Velvia", "Velvia / Vivid"),
    (3, "Astia", "ASTIA / Soft"),
    (11, "Classic", "Classic Chrome"),
    (20, "RealaACE", "REALA ACE"),
    (4, "NEGAhi", "PRO Neg. Hi"),
    (5, "NEGAStd", "PRO Neg. Std"),
    (17, "ClassicNEGA", "Classic Neg."),
    (19, "NostalgicNEGA", "Nostalgic Neg."),
    (16, "Eterna", "ETERNA / Cinema"),
    (18, "BleachBypass", "ETERNA Bleach Bypass"),
    (12, "Acros", "ACROS"),
    (13, "AcrosYe", "ACROS + Ye Filter"),
    (14, "AcrosR", "ACROS + R Filter"),
    (15, "AcrosG", "ACROS + G Filter"),
    (6, "BW", "Monochrome"),
    (7, "BYe", "Monochrome + Ye Filter"),
    (8, "BR", "Monochrome + R Filter"),
    (9, "BG", "Monochrome + G Filter"),
    (10, "Sepia", "Sepia"),
]

WB_MODE_UI: list[tuple[int, str, str]] = [
    (0, "AsShot", "As Shot (Original)"),
    (2, "Auto", "Auto"),
    (4, "Daylight", "Daylight / Fine"),
    (0x8006, "Shade", "Shade"),
    (0x8007, "Temperature", "Color Temp (K)"),
    (6, "Incand", "Incandescent"),
    (0x8001, "FLight1", "Fluorescent 1"),
    (0x8002, "FLight2", "Fluorescent 2"),
    (0x8003, "FLight3", "Fluorescent 3"),
    (8, "Uwater", "Underwater"),
]

NR_UI: list[tuple[int, str, str]] = [
    (0x8000, "M4", "-4"),
    (0x7000, "M3", "-3"),
    (0x4000, "M2", "-2"),
    (0x3000, "M1", "-1"),
    (0x2000, "0", "0"),
    (0x1000, "P1", "+1"),
    (0x0000, "P2", "+2"),
    (0x6000, "P3", "+3"),
    (0x5000, "P4", "+4"),
]

EV_UI: list[tuple[int, str, str]] = [
    (-3000, "M3P00", "-3.0 EV"),
    (-2667, "M2P67", "-2.67 EV"),
    (-2333, "M2P33", "-2.33 EV"),
    (-2000, "M2P00", "-2.0 EV"),
    (-1667, "M1P67", "-1.67 EV"),
    (-1333, "M1P33", "-1.33 EV"),
    (-1000, "M1P00", "-1.0 EV"),
    (-667, "M0P67", "-0.67 EV"),
    (-333, "M0P33", "-0.33 EV"),
    (0, "0", "0.0 EV"),
    (333, "P0P33", "+0.33 EV"),
    (667, "P0P67", "+0.67 EV"),
    (1000, "P1P00", "+1.0 EV"),
    (1333, "P1P33", "+1.33 EV"),
    (1667, "P1P67", "+1.67 EV"),
    (2000, "P2P00", "+2.0 EV"),
    (2333, "P2P33", "+2.33 EV"),
    (2667, "P2P67", "+2.67 EV"),
    (3000, "P3P00", "+3.0 EV"),
]


def decode_grain(raw_val: int) -> tuple[str, str]:
    """Decode IDX_GRAIN_EFFECT_AND_SIZE (1..5) -> (effect, size)."""
    if raw_val <= 1:
        return "OFF", "SMALL"
    if raw_val == 2:
        return "WEAK", "SMALL"
    if raw_val == 3:
        return "STRONG", "SMALL"
    if raw_val == 4:
        return "WEAK", "LARGE"
    return "STRONG", "LARGE"


def encode_grain(effect: str, size: str) -> int:
    """Encode (effect, size) -> IDX_GRAIN_EFFECT_AND_SIZE (1..5)."""
    eff = GRAIN_EFFECT.get(effect, 1)
    if eff <= 1:
        return 1
    return eff + GRAIN_SIZE.get(size, 0)


def _to_u32(v: int) -> int:
    return v & 0xFFFFFFFF


def _from_i32(v: int) -> int:
    return struct.unpack("<i", struct.pack("<I", v & 0xFFFFFFFF))[0]


def _rev_lookup(d: dict[str, int], val: int) -> str:
    for k, v in d.items():
        if v == val:
            return k
    return f"0x{val:X}"


@dataclass
class D185Profile:
    """Parsed 0xD185 binary RAW conversion profile preserving unknown/trailing fields."""

    iop_code: int = X100VI_IOP_CODE
    raw_props: list[int] = field(default_factory=lambda: [0] * 29)

    def get(self, idx: int) -> int:
        return self.raw_props[idx] if 0 <= idx < len(self.raw_props) else 0

    def set(self, idx: int, val: int) -> None:
        if idx >= len(self.raw_props):
            self.raw_props.extend([0] * (idx + 1 - len(self.raw_props)))
        self.raw_props[idx] = _to_u32(val)

    @classmethod
    def default_x100vi(cls) -> D185Profile:
        """Clean baseline X100VI 0xD185 profile for offline recipe authoring."""
        p = cls(iop_code=X100VI_IOP_CODE, raw_props=[0] * 29)
        p.set(IDX_SHOOTING_CONDITION, SHOOTING_COND["OFF"])
        p.set(IDX_FILE_TYPE, FILE_TYPES["JPG"])
        p.set(IDX_IMAGE_SIZE, IMAGE_SIZES["L3x2"])
        p.set(IDX_IMAGE_QUALITY, IMAGE_QUALITIES["Fine"])
        p.set(IDX_EXPOSURE_BIAS, 0)
        p.set(IDX_DYNAMIC_RANGE, 100)
        p.set(IDX_WIDE_D_RANGE, 0)
        p.set(IDX_FILM_SIMULATION, 1)
        p.set(IDX_GRAIN_EFFECT_AND_SIZE, 1)
        p.set(IDX_CHROME_EFFECT, 1)
        p.set(IDX_COLOR_CHROME_BLUE, 0)
        p.set(IDX_WB_SHOOT_COND, SHOOTING_COND["ON"])
        p.set(IDX_WB_MODE, WB_MODES["Auto"])
        p.set(IDX_WB_COLOR_TEMP, 5000)
        p.set(IDX_NOISE_REDUCTION, NOISE_REDUCTION["0"])
        p.set(IDX_LENS_MODULATION, LENS_MOD["ON"])
        p.set(IDX_COLOR_SPACE, COLOR_SPACE["sRGB"])
        return p

    def get_signed(self, idx: int) -> int:
        return _from_i32(self.get(idx))

    @classmethod
    def from_bytes(cls, data: bytes) -> D185Profile:
        if len(data) < 0x201:
            raise ValueError(f"0xD185 blob too short ({len(data)} bytes)")
        n_props = struct.unpack_from("<H", data, 0)[0]
        str_len = data[2]
        chars = []
        for i in range(min(str_len, 16)):
            if 3 + i * 2 + 2 > 0x201:
                break
            w = struct.unpack_from("<H", data, 3 + i * 2)[0]
            if w == 0:
                break
            chars.append(chr(w))
        iop_str = "".join(chars).strip()
        iop_code = int(iop_str, 16) if iop_str else X100VI_IOP_CODE
        props: list[int] = []
        of = 0x201
        for _ in range(n_props):
            if of + 4 <= len(data):
                props.append(struct.unpack_from("<I", data, of)[0])
            else:
                props.append(0)
            of += 4
        if len(props) < 29:
            props.extend([0] * (29 - len(props)))
        return cls(iop_code=iop_code, raw_props=props)

    def to_bytes(self) -> bytes:
        n_props = max(29, len(self.raw_props))
        buf = bytearray(0x201 + n_props * 4)
        struct.pack_into("<H", buf, 0, n_props)
        iop_hex = f"{self.iop_code:08X}"
        buf[2] = len(iop_hex) + 1
        for i, ch in enumerate(iop_hex):
            struct.pack_into("<H", buf, 3 + i * 2, ord(ch))
        of = 0x201
        for i in range(n_props):
            v = self.raw_props[i] if i < len(self.raw_props) else 0
            struct.pack_into("<I", buf, of, v & 0xFFFFFFFF)
            of += 4
        return bytes(buf)

    def apply_fp1_xml(self, xml_path: Path | str) -> None:
        """Overlay a Fujifilm X Raw Studio .FP1 XML recipe onto this profile."""
        tree = ET.parse(str(xml_path))
        root = tree.getroot()
        pg = root.find("PropertyGroup")
        if pg is None:
            pg = root

        def tag(name: str) -> str:
            el = pg.find(name)
            return (el.text or "").strip() if el is not None else ""

        if (v := tag("ShootingCondition")) in SHOOTING_COND:
            self.set(IDX_SHOOTING_CONDITION, SHOOTING_COND[v])
        if (v := tag("FileType")) in FILE_TYPES:
            self.set(IDX_FILE_TYPE, FILE_TYPES[v])
        if (v := tag("ImageSize")) in IMAGE_SIZES:
            self.set(IDX_IMAGE_SIZE, IMAGE_SIZES[v])
        if (v := tag("ImageQuality")) in IMAGE_QUALITIES:
            self.set(IDX_IMAGE_QUALITY, IMAGE_QUALITIES[v])
        if (v := tag("ExposureBias")) in EV_XML_TO_VAL:
            self.set(IDX_EXPOSURE_BIAS, EV_XML_TO_VAL[v])
        if (v := tag("DynamicRange")) in DRANGE:
            self.set(IDX_DYNAMIC_RANGE, DRANGE[v])
        if (v := tag("WideDRange")) in DRANGE_PRIO:
            self.set(IDX_WIDE_D_RANGE, DRANGE_PRIO[v])
        if (v := tag("FilmSimulation")) in FILM_SIMS:
            self.set(IDX_FILM_SIMULATION, FILM_SIMS[v])

        ge = tag("GrainEffect")
        gs = tag("GrainEffectSize")
        if ge in GRAIN_EFFECT:
            val = GRAIN_EFFECT[ge]
            if val > 1 and gs in GRAIN_SIZE:
                val += GRAIN_SIZE[gs]
            self.set(IDX_GRAIN_EFFECT_AND_SIZE, val)

        if (v := tag("ChromeEffect")) in CHROME_EFFECT:
            self.set(IDX_CHROME_EFFECT, CHROME_EFFECT[v])
        if (v := tag("ColorChromeBlue")) in CHROME_BLUE:
            self.set(IDX_COLOR_CHROME_BLUE, CHROME_BLUE[v])

        wb_sc = tag("WBShootCond")
        wb = tag("WhiteBalance")
        if wb_sc in SHOOTING_COND:
            self.set(IDX_WB_SHOOT_COND, SHOOTING_COND[wb_sc])
        if wb in WB_MODES:
            if wb == "AsShot":
                self.set(IDX_WB_SHOOT_COND, SHOOTING_COND["ON"])
            else:
                self.set(IDX_WB_SHOOT_COND, SHOOTING_COND["OFF"])
                self.set(IDX_WB_MODE, WB_MODES[wb])
        if (v := tag("WBShiftR")):
            iv = _parse_signed_tenth(v)
            if iv is not None:
                self.set(IDX_WB_SHIFT_R, iv // 10 if abs(iv) >= 10 else iv)
        if (v := tag("WBShiftB")):
            iv = _parse_signed_tenth(v)
            if iv is not None:
                self.set(IDX_WB_SHIFT_B, iv // 10 if abs(iv) >= 10 else iv)
        if (v := tag("WBColorTemp")):
            digits = "".join(c for c in v if c.isdigit())
            if digits:
                self.set(IDX_WB_COLOR_TEMP, int(digits))

        for name, idx in (
            ("HighlightTone", IDX_HIGHLIGHT_TONE),
            ("ShadowTone", IDX_SHADOW_TONE),
            ("Color", IDX_COLOR),
            ("Sharpness", IDX_SHARPNESS),
            ("Clarity", IDX_CLARITY),
        ):
            if (v := tag(name)):
                iv = _parse_signed_tenth(v)
                if iv is not None:
                    self.set(idx, iv)

        if (v := tag("NoisReduction")) in NOISE_REDUCTION:
            self.set(IDX_NOISE_REDUCTION, NOISE_REDUCTION[v])
        if (v := tag("LensModulationOpt")) in LENS_MOD:
            self.set(IDX_LENS_MODULATION, LENS_MOD[v])
        if (v := tag("ColorSpace")) in COLOR_SPACE:
            self.set(IDX_COLOR_SPACE, COLOR_SPACE[v])
        if (v := tag("BlackImageTone")):
            iv = _parse_signed_tenth(v)
            if iv is not None:
                self.set(IDX_BLACK_IMAGE_TONE, iv)
        if (v := tag("MonochromaticColor_RG")):
            iv = _parse_signed_tenth(v)
            if iv is not None:
                self.set(IDX_MONO_COLOR_RG, iv)

    def to_fp1_xml(self, label: str = "X100VI Studio Recipe") -> str:
        """Serialize this profile to Fujifilm X Raw Studio compatible .FP1 XML."""
        root = ET.Element("ConversionProfile", {"application": "FCR", "version": "1.12.0.0"})
        pg = ET.SubElement(
            root,
            "PropertyGroup",
            {"device": "X100VI", "version": "X100VI_0100", "label": label},
        )

        def add(name: str, text: str) -> None:
            el = ET.SubElement(pg, name)
            el.text = text

        add("SerialNumber", "0")
        add("TetherRAWConditonCode", f"{self.iop_code:08X}")
        add("Editable", "TRUE")
        add("SourceFileName", "")
        add("Fileerror", "NONE")
        add("RotationAngle", "0")
        add("StructVer", "65536")
        add("IOPCode", f"{self.iop_code:08X}")
        add("ShootingCondition", _rev_lookup(SHOOTING_COND, self.get(IDX_SHOOTING_CONDITION) or 2))
        add("FileType", _rev_lookup(FILE_TYPES, self.get(IDX_FILE_TYPE) or 7))
        add("ImageSize", _rev_lookup(IMAGE_SIZES, self.get(IDX_IMAGE_SIZE) or 7))
        add("ImageQuality", _rev_lookup(IMAGE_QUALITIES, self.get(IDX_IMAGE_QUALITY) or 2))

        ev_s = self.get_signed(IDX_EXPOSURE_BIAS)
        ev_tag = min(EV_UI, key=lambda item: abs(item[0] - ev_s))[1]
        add("ExposureBias", ev_tag)
        add("DynamicRange", _rev_lookup(DRANGE, self.get(IDX_DYNAMIC_RANGE) or 100))
        wdr = self.get(IDX_WIDE_D_RANGE)
        add("WideDRange", {0: "0", 1: "P1", 2: "P2", 3: "P3"}.get(wdr, "0"))

        fs_val = self.get(IDX_FILM_SIMULATION) or 1
        fs_tag = next((xml_k for v, xml_k, _ui in FILM_SIM_UI if v == fs_val), _rev_lookup(FILM_SIMS, fs_val))
        add("FilmSimulation", fs_tag)
        add("BlackImageTone", _format_signed_tenth(self.get_signed(IDX_BLACK_IMAGE_TONE)))
        add("MonochromaticColor_RG", _format_signed_tenth(self.get_signed(IDX_MONO_COLOR_RG)))

        ge, gs = decode_grain(self.get(IDX_GRAIN_EFFECT_AND_SIZE) or 1)
        add("GrainEffect", ge)
        add("GrainEffectSize", gs)
        add("ChromeEffect", _rev_lookup(CHROME_EFFECT, self.get(IDX_CHROME_EFFECT) or 1))
        add("ColorChromeBlue", _rev_lookup(CHROME_BLUE, self.get(IDX_COLOR_CHROME_BLUE)))
        add("SmoothSkinEffect", "OFF")

        wb_sc = self.get(IDX_WB_SHOOT_COND) or 1
        add("WBShootCond", "ON" if wb_sc == 1 else "OFF")
        wb_val = self.get(IDX_WB_MODE)
        wb_tag = "AsShot" if wb_sc == 1 else next((xk for v, xk, _u in WB_MODE_UI if v == wb_val), "Auto")
        add("WhiteBalance", wb_tag)
        add("WBShiftR", _format_signed_int_fp1(self.get_signed(IDX_WB_SHIFT_R)))
        add("WBShiftB", _format_signed_int_fp1(self.get_signed(IDX_WB_SHIFT_B)))
        kelvin = max(2500, min(10000, self.get(IDX_WB_COLOR_TEMP) or 5000))
        add("WBColorTemp", f"{kelvin}K")

        add("HighlightTone", _format_signed_tenth(self.get_signed(IDX_HIGHLIGHT_TONE)))
        add("ShadowTone", _format_signed_tenth(self.get_signed(IDX_SHADOW_TONE)))
        add("Color", _format_signed_tenth(self.get_signed(IDX_COLOR)))
        add("Sharpness", _format_signed_tenth(self.get_signed(IDX_SHARPNESS)))
        nr_val = self.get(IDX_NOISE_REDUCTION)
        nr_tag = next((xk for v, xk, _u in NR_UI if v == nr_val), "0")
        add("NoisReduction", nr_tag)
        add("Clarity", _format_signed_tenth(self.get_signed(IDX_CLARITY)))
        add("LensModulationOpt", _rev_lookup(LENS_MOD, self.get(IDX_LENS_MODULATION) or 1))
        add("ColorSpace", _rev_lookup(COLOR_SPACE, self.get(IDX_COLOR_SPACE) or 1))

        ET.indent(root, space="  ")
        body = ET.tostring(root, encoding="unicode")
        return '<?xml version="1.0" encoding="utf-8"?>\n' + body + "\n"

    def save_fp1_xml(self, xml_path: Path | str, label: str = "X100VI Studio Recipe") -> None:
        Path(xml_path).write_text(self.to_fp1_xml(label=label), encoding="utf-8")

    def summary(self) -> str:
        ev = _from_i32(self.get(IDX_EXPOSURE_BIAS)) / 1000.0
        hl = _from_i32(self.get(IDX_HIGHLIGHT_TONE)) / 10.0
        sh = _from_i32(self.get(IDX_SHADOW_TONE)) / 10.0
        col = _from_i32(self.get(IDX_COLOR)) / 10.0
        shp = _from_i32(self.get(IDX_SHARPNESS)) / 10.0
        return (
            f"IOP=0x{self.iop_code:08X} | Props={len(self.raw_props)} | "
            f"Film={_rev_lookup(FILM_SIMS, self.get(IDX_FILM_SIMULATION))} | "
            f"Type={_rev_lookup(FILE_TYPES, self.get(IDX_FILE_TYPE))} | "
            f"EV={ev:+.2f} | DR={self.get(IDX_DYNAMIC_RANGE)} | "
            f"WB={_rev_lookup(WB_MODES, self.get(IDX_WB_MODE))} | "
            f"HL={hl:+.1f} SH={sh:+.1f} Col={col:+.1f} Shp={shp:+.1f}"
        )


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print("Usage: python fuji_fp1.py inspect <file.bin|file.fp1>")
        print("       python fuji_fp1.py patch <in_d185.bin> <recipe.fp1> <out_d185.bin>")
        return 1
    cmd = argv[1].lower()
    if cmd == "inspect":
        p = Path(argv[2])
        if p.suffix.lower() == ".fp1" or p.suffix.lower() == ".xml":
            prof = D185Profile()
            prof.apply_fp1_xml(p)
        else:
            prof = D185Profile.from_bytes(p.read_bytes())
        print(prof.summary())
        return 0
    if cmd == "patch" and len(argv) >= 5:
        prof = D185Profile.from_bytes(Path(argv[2]).read_bytes())
        prof.apply_fp1_xml(Path(argv[3]))
        out = Path(argv[4])
        out.write_bytes(prof.to_bytes())
        print("Wrote", out, "->", prof.summary())
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
