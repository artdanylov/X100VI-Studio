# Agent Context — `X100VI_Studio`

Read `README.md` for user-facing overview and feature summary.

## Overview & Tech Stack
- **What it does:** Windows 11 wireless Live View "tethering", remote Photo & Movie control, and Wireless SD Card Gallery for **FUJIFILM X100VI** (verified on FW `01.31`) over Bluetooth LE + Wi-Fi PTP/IP, plus USB WPD/MTP tools.
- **Stack:** Python **3.13.17** + **PySide6 6.12.0** (Qt 6, `Fusion` style) + two C#/.NET Framework 4 helpers (`FujiBlePair.exe` for WinRT BLE, `FujiUsbMtp.exe` for WPD/MTP).
- **Repo & Release:** Public GitHub `https://github.com/artdanylov/X100VI-Studio` · Latest release: **`v1.0.3`** (`dist\X100VI_Studio_win64.zip`).
- **Author & Links:** Artem Danylov · `https://www.artdanylov.com` · Donate: `https://artdanylov.com/donate` (footer link `Buy me a coffee` in app + `README.md`; no `.github/FUNDING.yml` or Ko-fi badges).
- **Intentional Exclusions:** PySide6 only (never PySide2/PyQt5); keep WinRT BLE in `FujiBlePair.cs` (PowerShell 5.1 breaks WinRT `IBuffer`/callbacks); keep USB MTP in `FujiUsbMtp.cs` (no Zadig driver swap).

## Project Structure & Feature Flags
- **Entry points:**
  - `x100vi_studio.py` — Unified mode launcher (`ModeLauncherDialog` -> Live View or Gallery; packaged into single-exe `X100VI_Studio.exe` via `build_release.spec` / `build_release.bat`).
  - `x100vi_liveview.py` (`run_liveview.bat`), `x100vi_gallery.py` (`run_gallery.bat`), `x100vi_remote.py` (`run_remote.bat`).
- **Core modules:**
  - `app_common.py` — Shared `BaseCameraWindow`, BLE->Wi-Fi->PTP connection pipeline, Settings & Log tabs, dev auto-logging (`logs/`).
  - `ui_widgets.py` — Centralized dark theme (`STYLESHEET`), `apply_dark_titlebar()`, `Card`, `StatusChip`, `HistogramWidget`, `FocusMeterBar`, `LiveViewWidget`.
  - `fuji_ptpip.py` — Fujifilm PTP/IP protocol client (`FujiPtpIpClient`, `FujiLinkError`).
  - `workers.py` — `BleDaemonThread`, `WifiConnectWorker`, `TaskWorker`, `LiveViewThread`, `GalleryLoaderThread`, `DownloadThread`.
  - `wifi_utils.py` (`netsh wlan` helpers) · `focus_assist.py` (peaking/sharpness/histogram) · `updater.py` (GitHub Releases auto-updater, `APP_VERSION = "1.0.3"`).
  - `automation.py` (5-mode Automation suite) · `recipe_studio.py` + `fuji_fp1.py` (`.FP1` XML <-> `0xD185` RAW profile codec & USB RAW converter).
- **Native helpers:** `FujiBlePair.cs` -> `FujiBlePair.exe`; `FujiUsbMtp.cs` -> `FujiUsbMtp.exe` (uses `Interop.PortableDeviceApiLib.dll` + `Interop.PortableDeviceTypesLib.dll`).
- **Ignored / local dirs:** `dist/`, `build/`, `downloads/`, `logs/`, `*.log`, `HANDOFF.md`.
- **WIP Feature Flags (hidden in v1.0.x):**
  - `x100vi_liveview.py`: `_enable_automation = False` (`automation.py`).
  - `app_common.py`: `_enable_usb_tools = False` (`recipe_studio.py` / `fuji_fp1.py`).

## Environment & Commands
- **Python:** `%LOCALAPPDATA%\Programs\Python\Python313\python.exe` (fallback: `C:\Program Files\Autodesk\Maya2027\bin\mayapy.exe`).
- **Git (not in default PATH):** `C:\Users\artem\AppData\Local\GitHubDesktop\app-3.6.11\resources\app\git\cmd\git.exe`
- **GitHub CLI (`gh`, logged in as `artdanylov`):** `C:\Program Files\GitHub CLI\gh.exe` — pass `--repo artdanylov/X100VI-Studio --target main` because `git` is not in PATH.
- **Offscreen UI smoke test:**
  ```powershell
  $env:QT_QPA_PLATFORM='offscreen'; & "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe" -c "import sys; sys.argv.append('--no-auto'); from PySide6 import QtWidgets; app = QtWidgets.QApplication(sys.argv); app.setStyle('Fusion'); import x100vi_studio, x100vi_liveview, x100vi_gallery; x100vi_studio.ModeLauncherDialog(); x100vi_liveview.LiveViewWindow(); x100vi_gallery.GalleryWindow(); print('SMOKE_OK')"
  ```
- **Release build & publish:**
  1. Bump `APP_VERSION` in `updater.py`.
  2. Run `cmd /c build_release.bat` -> produces `dist\X100VI_Studio_win64.zip`.
  3. Commit & push `main`, then publish with `gh release create vX.Y.Z dist\X100VI_Studio_win64.zip --repo artdanylov/X100VI-Studio --target main --title "X100VI Studio vX.Y.Z" --notes "..."`.
- **Compile C# helpers** (close running `.exe` first to avoid `CS0016` file lock):
  - `FujiBlePair.cs`: `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /nologo /target:exe /out:FujiBlePair.exe /r:"C:\Windows\System32\WinMetadata\Windows.Devices.winmd" /r:"C:\Windows\System32\WinMetadata\Windows.Foundation.winmd" /r:"C:\Windows\System32\WinMetadata\Windows.Storage.winmd" /r:"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\System.Runtime.WindowsRuntime.dll" /r:"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\System.Runtime.dll" /r:"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\System.Runtime.InteropServices.WindowsRuntime.dll" FujiBlePair.cs`
  - `FujiUsbMtp.cs`: `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /nologo /target:exe /out:FujiUsbMtp.exe /r:Interop.PortableDeviceApiLib.dll /r:Interop.PortableDeviceTypesLib.dll FujiUsbMtp.cs`
- **Sandbox:** BLE, `netsh wlan`, `ipconfig`, `192.168.0.1:55740`, `git.exe`, and `gh.exe` require running outside the sandbox (`BypassSandbox: true`).

## UI Design Rules (macOS Sequoia Dark × FUJIFILM XApp Style)
- **Palette (`ui_widgets.py`):** Matte dark-graphite canvas `BG_ROOT = "#111214"`, unified macOS toolbar & status bar `BG_HEADER = "#16171A"`, inset-grouped rounded cards `BG_CARD = "#1B1C20"`, nested tiles/chips `BG_CARD_ALT = "#212328"`, inputs `BG_INPUT = "#23252A"`, viewfinder/preview/log wells `BG_WELL = "#0A0B0D"`. Keep `QScrollArea` (`QScrollArea, QScrollArea > QWidget, QScrollArea > QWidget > QWidget`) and `QStackedWidget` at `BG_ROOT`.
- **Accent:** Brand burnt orange `ACCENT = "#E85D1A"`, `ACCENT_HOVER = "#FF6E2E"`, `ACCENT_PRESSED = "#C94D12"`, `ACCENT_LIGHT = "#FF9149"`, `ACCENT_TINT = "#331A0D"`; Apple/Fuji system statuses `OK = "#30D158"`, `WARN = "#FF9F0A"`, `ERR = "#FF453A"`, `IDLE = "#63666E"`.
- **Custom Controls (`ui_widgets.py`):** `ToggleSwitch` (macOS pill switch subclassing `QCheckBox` for `QSettings` compatibility), `SegmentedBar` (recessed pill tab/mode switcher synced with hidden `QTabBar`), `ExposureTile` (XApp `Aperture` / `Shutter` / `EV` readout deck), floating translucent capsule HUD in `LiveViewWidget`.
- **No divider lines:** Keep `border: none` on headers, cards, dock bars, `QGroupBox`, `QStatusBar`, `QStatusBar::item`, `QSplitter::handle { background: transparent; }`, and `QTabBar { qproperty-drawBase: 0; }`. Always call `app.setStyle("Fusion")` and `apply_dark_titlebar(window)` (Windows 10/11 dark titlebar via `dwmapi`).
- **Gallery preview (`x100vi_gallery.py`):** Resizable right panel (`minimumWidth 440`, `5:4` splitter stretch, `gal_preview` stretch `1`, `_update_preview_pixmap()` on resize and splitter move).

## Hardware & Protocol Invariants (X100VI FW 01.31)
- **Dual Wi-Fi setup:** `WiFi` (`Intel(R) Wi-Fi 7 BE200 320MHz`) stays on internet (`ArtDanWifi5G`); `WiFi 6` (`TP-LINK Wireless USB Adapter`) is auto-selected for hidden `FUJIFILM-X100VI` (`192.168.0.1`).
- **BLE daemon (`FujiBlePair.exe --daemon`):** Persistent stdin/stdout child (`shutter`, `focus`, `release`, `bulb_start`, `bulb_end`, `geotag <lat> <lon> <alt>`, `geoloc`, `time`, `vitals`, `backup`, `devinfo`, `wifi`, `wifi3`, `ping`, `quit`), 10s GATT keepalive (`Monitor.TryEnter(GattLock)`), 7-byte time sync (`b9bfd37f`), 23-byte geotag sync (`0f36ec14`). Exit code `3` after 60s BLE loss.
  - Wi-Fi trigger **must** use `0x04` (`wifi`); `0x03` stays at `00-80`. Never re-send `0x04` while AP is starting (toggles `a68e3f66` back to `00-80`).
- **Live View & Movie REC (XApp mode `22`, port `55742`):** Consumes `0xC001` post-shot previews via `0x9022` so Live View never stalls; `LiveViewThread` auto-restarts on >4.5s stall. `leave_liveview()` keeps ports `55741`/`55742` open per session to avoid `WinError 10061` on re-entry. Transport errors raise `FujiLinkError` -> GUI `_check_ptp_alive()` triggers reconnect ladder.
  - Movie REC: `set_prop8(0xD246, 1)` (`UINT8`, `0`=Still, `1`=Movie), `0x9020 [0, 0]` start (save `tx_id`), `0x9021 [tx_id]` stop, `0xD2B7` movie crop mask (`1024x1024`).
- **Touch AF (`0x9026` / `0x9027` / `0xD17C`):** Fixed `13x9` (117 pts, center `(7, 5)`; `0xD025` is unsupported on FW `01.31`). `0x9027` (`OC_FUJI_UNLOCK_S1`) **must** be called with empty params `[]` (passing `[0]` leaves `0xD209 AFStatus == 1` locked and blocks Exposure writes).
- **Writable props in mode `22`:** `FilmSimulation` (`0xD001`), `WhiteBalance` (`0x5005`), `ColorTemperature` (`0xD017`, 2500–10000K), `ISO` (`0xD02A`), `MovieISO` (`0xD02B`), `DriveMode` (`0xD246`), `step_exposure_bias`, `step_fnumber`, `step_shutter_speed`, `CaptureDelay` (`0x5012`).
- **Gallery (`CLIENT_STATE=20`):** `0x9054` ObjectInfo, `0x9055` thumbnails, `Rating:N` in `Keywords`, `0x9058 [rating, handle]` writes `0–5★`.
- **Qt Thread Safety:** `BaseCameraWindow.append_log()` emits `_log_signal` so worker threads never touch `QPlainTextEdit` off the GUI thread. `faulthandler` writes native crashes to `crash_*.log`.
- **Quirks / Unverified:** Camera `AUTO POWER OFF` kills Wi-Fi/PTP while BLE stays alive (BLE `0x04` cannot wake Wi-Fi AP from sleep -> `WIFI_TIMEOUT`). Still unverified on hardware: geotag `×1e7` scaling (`0f36ec14`), full-res RAW/JPG `DownloadThread` + `Delete`, Automation modes end-to-end.
