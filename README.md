# X100VI Studio

**Native Windows 11 alternative to FUJIFILM XApp (Android/iOS) — rebuilt for desktop with pro upgrades for the FUJIFILM X100VI.**

**Author:** Artem Danylov ([www.artdanylov.com](https://www.artdanylov.com))

---

## Why X100VI Studio?

Fujifilm only offers **FUJIFILM XApp** on Android and iOS, and the **X100VI** lacks `USB Tether Shooting` — leaving Windows users without a native wireless remote or monitor. **X100VI Studio** brings the full **XApp** workflow natively to **Windows 11** (no Android emulator, no Zadig driver swaps) and upgrades it with desktop tools XApp doesn't have:
- **Dual-adapter Wi-Fi support** (keep your PC's internet online while connected to the X100VI)
- **Live View Focus Peaking, Magnified Loupe, Sharpness Meter & Histogram** with highlight/shadow clipping warnings
- **Wireless Movie REC (`0x9020`/`0x9021`)** with live crop frame overlay (`0xD2B7`) & unified Still/Movie controls
- **Desktop SD Card Gallery** with format/date/star filters, direct `0–5★` SD card ratings, and one-click **Sync new**
- **Automatic Windows Geotag** (with a **Hide Windows geotag** `0,0,0` privacy toggle) & built-in **Auto-Updater**

---

## Key Features

### 1. Live View & Remote Shooting (`X100VI_Studio.exe`)
- **Seamless Still & Movie Mode (`0xD246`):** Unified shutter/REC button that adapts controls automatically (`ISO` ↔ `Movie ISO`, hides photo-only options in Movie mode, displays the camera's `0xD2B7` movie crop mask).
- **Wireless Video Recording (`0x9020` / `0x9021`):** Start and stop video recording wirelessly with live timer overlay.
- **Touch AF (`13×9`, 117 points):** Click to focus, hold LMB for S1 lock, `Ctrl+Click` for AF + shoot, right-click to unlock AF.
- **Focus & Exposure Assist:** Real-time software focus peaking (color + sensitivity), magnified loupe at AF point (mouse wheel zoom), live sharpness meter, luminance histogram with highlight/shadow clipping alerts, and composition/video aspect guides (`Thirds`, `Golden`, `Square`, `16:9`, `9:16`, `2.39:1`).
- **Full Remote Controls:** Aperture, Shutter Speed, Exposure Compensation, ISO / Movie ISO, AE/AF Lock, all **20 X100VI Film Simulations**, White Balance + **Kelvin (`2500–10000 K`, `0xD017`)**, and Self-timer.

### 2. Wireless Gallery & SD Card Manager (`X100VI_Studio.exe --gallery`)
- Browse photos and videos directly on the X100VI SD card over Wi-Fi (`0x9054` / `0x9055`).
- Filter by format (`JPEG`, `RAW .RAF`, `Video`), star rating (`1★–5★` / `Unrated`), date, `New only`, or filename.
- Rate images `0–5★` directly on the camera SD card (`0x9058`).
- Download full-res files, fast previews, or one-click **Sync new**.

### 3. Built-in Auto-Updater & Zero-Config BLE
- **Automatic Windows Geotag & Time Sync:** Automatically syncs clock and Windows Location over BLE on connect (with a one-click **`Hide Windows geotag`** option that sends `0, 0, 0` to keep the BLE handshake stable without sharing location).
- **GitHub Releases Auto-Updater:** Checks for new releases on startup and updates the portable Windows build in-place while preserving your settings.

### Coming Soon (In Development)
- **PTP/IP & BLE Automation Suite** (Holy Grail Timelapse, BLE Bulb/Astro, 20-Sim & HDR Bracketing, Motion/Focus Traps, Macro Sequencer)
- **Visual Fuji Recipe Studio & Hardware USB RAW Converter (`0xD185`)**

---

## Quick Start (Windows 11)

1. Download **`X100VI_Studio_win64.zip`** from [GitHub Releases](https://github.com/artdanylov/X100VI-Studio/releases) and extract it.
2. Turn on your **FUJIFILM X100VI** with **Bluetooth ON** (for first-time setup, open *Bluetooth/Smartphone Setting → Pairing Registration* on the camera).
3. Launch **`X100VI_Studio.exe`** and choose **Live View & Automation** or **Gallery & SD Import** *(or pass `--liveview` / `--gallery` for direct shortcuts)*, then click **Connect**.
   - *Tip:* For remote Aperture/Shutter/ISO/EV control, set the X100VI Shutter/ISO dial to **`A`** and EV dial to **`C`**.

---

## Building from Source

### Requirements
- Windows 11
- Python 3.13 + `PySide6` (and `PyInstaller` for packaging)
- .NET Framework 4.x (`csc.exe`, built into Windows) for C# BLE/USB helpers

### Run from Source
```bat
run_liveview.bat
run_gallery.bat
```

### Build Portable Release (`dist\X100VI_Studio_win64.zip`)
```bat
build_release.bat
```

### Recompile C# Helpers (if modified)
```bat
:: BLE Daemon
C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /nologo /target:exe /out:FujiBlePair.exe ^
  /r:"C:\Windows\System32\WinMetadata\Windows.Devices.winmd" ^
  /r:"C:\Windows\System32\WinMetadata\Windows.Foundation.winmd" ^
  /r:"C:\Windows\System32\WinMetadata\Windows.Storage.winmd" ^
  /r:"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\System.Runtime.WindowsRuntime.dll" ^
  /r:"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\System.Runtime.dll" ^
  /r:"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\System.Runtime.InteropServices.WindowsRuntime.dll" ^
  FujiBlePair.cs

:: USB WPD/MTP Helper
C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /nologo /target:exe /out:FujiUsbMtp.exe ^
  /r:Interop.PortableDeviceApiLib.dll /r:Interop.PortableDeviceTypesLib.dll FujiUsbMtp.cs
```

---

## Project Structure

| File | Purpose |
| --- | --- |
| `x100vi_studio.py` | Unified **X100VI Studio** single-`.exe` launcher (`--liveview` / `--gallery`) |
| `x100vi_liveview.py` | **X100VI Studio** Live View, Touch AF, Video REC & Automation app |
| `x100vi_gallery.py` | **X100VI Studio — Gallery** SD card browser, star ratings & importer |
| `automation.py` | Intervalometer/Holy Grail, BLE Bulb, 20-Sim/EV/Kelvin/Multi-AF Bracketing, Motion/Focus Traps, Macro Sequencer |
| `recipe_studio.py` | Visual Fuji Recipe Studio dialog + live hardware USB `.RAF` preview/batch converter |
| `fuji_ptpip.py` | Fujifilm XApp PTP/IP protocol client (`55740`/`55741`/`55742`) |
| `fuji_fp1.py` | Bidirectional `.FP1` XML ↔ `0xD185` binary RAW profile codec |
| `updater.py` | Zero-dependency GitHub Releases Auto-Updater |
| `focus_assist.py` | NumPy-free focus peaking, sharpness meter & luminance histogram |
| `ui_widgets.py` | Dark studio theme, `LiveViewWidget`, HUD, crop masks & loupe |
| `app_common.py` | Shared connection pipeline (BLE → Wi-Fi → PTP/IP), Settings & Log tabs |
| `FujiBlePair.cs` / `.exe` | WinRT BLE client (`FujifilmSecure` handshake, time/geotag sync, shutter/bulb, AP trigger) |
| `FujiUsbMtp.cs` / `.exe` | Windows WPD/MTP helper (settings backup/restore & hardware `.RAF` conversion) |

---

## Verified Hardware
- **Camera:** FUJIFILM X100VI (`FF230003`, Firmware `01.31`)
- **OS:** Windows 11 (x64)
