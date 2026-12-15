# Agent Context — `x100vi_Camera`

Read `README.md` for full architecture, protocol details, and verified hardware behavior.

## Key Constraints & Environment
- **OS / Runtime:** Windows 11. Python **3.13.17** + **PySide6 6.12.0** are installed at `%LOCALAPPDATA%\Programs\Python\Python313\python.exe` (used by `run_remote.bat`, with `C:\Program Files\Autodesk\Maya2027\bin\mayapy.exe` as fallback).
- **C# BLE Daemon Build:** Compile `FujiBlePair.cs` -> `FujiBlePair.exe` with:
  `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /nologo /target:exe /out:FujiBlePair.exe /r:"C:\Windows\System32\WinMetadata\Windows.Devices.winmd" /r:"C:\Windows\System32\WinMetadata\Windows.Foundation.winmd" /r:"C:\Windows\System32\WinMetadata\Windows.Storage.winmd" /r:"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\System.Runtime.WindowsRuntime.dll" /r:"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\System.Runtime.dll" /r:"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\System.Runtime.InteropServices.WindowsRuntime.dll" FujiBlePair.cs`
  Close `x100vi_remote.py` / `FujiBlePair.exe` before recompiling (otherwise `csc.exe` hits `CS0016` file lock).
- **BLE Architecture:** `FujiBlePair.exe --daemon` runs as a persistent child process managed by `x100vi_remote.py` over stdin/stdout (`shutter`, `focus`, `release`, `bulb_start`, `bulb_end`, `geotag`, `wifi`, `wifi3`, `ping`, `quit`), with a 10s GATT keepalive thread (`Monitor.TryEnter(GattLock)`) and automatic 7-byte time sync (`b9bfd37f`) + 23-byte geotag sync (`0f36ec14`).
- **WinRT & PowerShell Gotcha:** PowerShell 5.1 struggles with WinRT `IBuffer` marshaling and cross-thread event callbacks. Keep WinRT BLE logic inside `FujiBlePair.cs`.
- **Dual Wi-Fi Adapter Setup:**
  - `WiFi` (`Intel(R) Wi-Fi 7 BE200 320MHz`): stays connected to `ArtDanWifi5G` (internet).
  - `WiFi 6` (`TP-LINK Wireless USB Adapter`, Ralink `netr28ux.inf` 2007 driver): auto-selected in `x100vi_remote.py` for `FUJIFILM-X100VI` (`192.168.0.1`), though `WiFi` can be selected in the UI dropdown if `WiFi 6` has trouble associating.
  - Note: On X100VI FW `01.31`, BLE Wi-Fi trigger **must** use `0x04` (`wifi`); `0x03` stays at `00-80`. Do **not** re-send `0x04` while the AP is starting, or the camera toggles `a68e3f66` back to `00-80`.
- **Qt Thread Safety:** `X100VIRemoteWindow.append_log()` emits `_log_signal` so background `TaskWorker` / `LiveViewThread` / `WifiConnectWorker` calls never touch `QPlainTextEdit` off the GUI thread. `faulthandler` logs native crashes to `crash.log`.
- **Sandbox:** Accessing BLE, `netsh wlan`, `ipconfig`, or `192.168.0.1:55740` sockets requires running outside the sandbox (`BypassSandbox: true`).

## Current Status & Hardware Verification Matrix (X100VI FW 01.31)
- **Working & verified on real hardware:**
  - **BLE:** Encrypted pairing (`Custom Pairing` + `ConfirmPinMatch`), reconnect (`IsPaired=True`), `FujifilmSecure` handshake + time/geotag sync + 10 GATT subs + 10s keepalive, BLE `shutter` / `focus` / `release` / `wifi` (`0x04`). Optional `Keep BLE always on` toggle in Settings (when off, BLE daemon closes once PTP/IP is up).
  - **Wi-Fi & PTP/IP:** `WiFi 6` (`TP-LINK Wireless USB Adapter`) associates with hidden `FUJIFILM-X100VI` (`192.168.0.149 -> 192.168.0.1`), though it can occasionally miss the hidden-SSID probe and require a reconnect/retry. `PTPIP_INIT_COMMAND_REQ`/`ACK`, `OpenSession(1)`, `get_events()` (`0xD212`), `0x902B` descriptors (`0xD001` dtype=4, `0x5005` dtype=4, `0xD02A` dtype=6).
  - **Live View (`55742`, XApp mode `22`):** Streams ~17–19 KB JPEGs continuously, consumes `0xC001` post-shot previews via `0x9022` so Live View never stalls after shooting, and `LiveViewThread` auto-restarts if the stream stalls >4.5s.
  - **Wireless Movie REC (`0xD246` + `0x9020`/`0x9021` + `0xD2B7`):** Verified on X100VI! `set_prop8(0xD246, 1)` (`1-byte UINT8`) switches XApp drive mode to Movie (`0` = Still), `0x9020 [0, 0]` starts recording (save `tx_id`), `0x9021 [tx_id]` stops recording, and `0xD2B7` returns `"lX,lY,lLength_H,lLength_V,lAlpha"` (`1024x1024` movie crop frame mask).
  - **Touch AF (`0x9026` / `0x9027 []` / `0xD17C`):** Uses **`13x9` (117 pts, center `(7, 5)`)**. Note: `0x9027` (`OC_FUJI_UNLOCK_S1`) MUST be called with empty params `[]` (passing `[0]` leaves `0xD209 AFStatus == 1` locked and blocks Exposure writes).
  - **Writable camera controls in XApp mode `22`:** `FilmSimulation` (`0xD001`), `WhiteBalance` (`0x5005`) + `ColorTemperature` (`0xD017`, 2500–10000K), `ISO` (`0xD02A`) / `MovieISO` (`0xD02B`), `DriveMode` (`0xD246` `UINT8`), `step_exposure_bias`, `step_fnumber`, `step_shutter_speed`, `CaptureDelay` (`0x5012`).
  - **Gallery (`leave_liveview` -> `enter_gallery`):** XApp gallery (`CLIENT_STATE=20`) lists objects, reads extended `ObjectInfo` (`0x9054`), downloads thumbnails (`0x9055`), parses `Rating:N` from `Keywords`, and writes `0–5★` ratings via `0x9058 [rating, handle]`.
- **Known quirks / not supported on X100VI FW 01.31 over Wi-Fi:**
  - `DPC_FUJI_FOCUS_POINTS` (`0xD025`) is not exposed in `0x902B` descriptors, reads back `0`, and `SetProp(0xD025, 1..4)` has no effect — Touch AF is fixed to `13x9` (117 pts).
  - Re-entering Live View immediately after `enter_gallery()` into Classic mode `5` hit `WinError 10061` on port `55741` (now guarded with 3-try dial retry in `enter_liveview()`).
  - Camera `AUTO POWER OFF` turns off Wi-Fi/PTP while keeping BLE alive; BLE `0x04` cannot wake Wi-Fi AP from camera sleep (`WIFI_TIMEOUT`).
- **Still unverified on hardware:**
  - Geotag coordinate scaling (`×1e7`) in `0f36ec14`, full-res RAW/JPG `DownloadThread` + `Delete`, Movie REC (`0x9020`/`0x9021`), Intervalometer / EV-Bracketing / Timed Bulb end-to-end.

## Module layout
- `fuji_ptpip.py` protocol · `fuji_fp1.py` bidirectional `.FP1` XML <-> `0xD185` RAW profile codec · `recipe_studio.py` visual Fuji Recipe Studio dialog · `focus_assist.py` peaking/sharpness/histogram · `ui_widgets.py` theme + LiveViewWidget · `workers.py` QThreads · `wifi_utils.py` netsh · `app_common.py` shared base window + dev auto-logging (`logs/`) · `x100vi_liveview.py` / `x100vi_gallery.py` apps · `build_release.spec` / `build_release.bat` PyInstaller release packager.
- `FujiUsbMtp.cs` -> `FujiUsbMtp.exe` (WPD/MTP pass-through using `Interop.PortableDeviceApiLib.dll` + `Interop.PortableDeviceTypesLib.dll` — no Zadig driver swap): `info`, `backup <out.dat>`, `restore <in.dat>`, `rawconv <in.raf> <out.jpg> [--d185 <bin>] [--dump-d185 <out.bin>] [--preview]`.
- Compile `FujiUsbMtp.cs`: `C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /nologo /target:exe /out:FujiUsbMtp.exe /r:Interop.PortableDeviceApiLib.dll /r:Interop.PortableDeviceTypesLib.dll FujiUsbMtp.cs`
- Reference repos downloaded in `_refs/libfuji/` (`petabyt/libfuji`) and `_refs/fffw/` (`tiredboffin/fffw`).
- Transport failures raise `FujiLinkError` and drop all sockets; GUI `_check_ptp_alive()` triggers the reconnect ladder. `leave_liveview()` keeps ports `55741`/`55742` open per session (matching `libfuji`'s `opened_liveview_sockets`) to prevent `WinError 10061` on Live View re-entry.
- Daemon extra commands: `geotag <lat> <lon> <alt>`, `geoloc` (Windows location), `time`, `vitals [path]`, `backup [path]`, `devinfo`; emits `STATUS connected|disconnected`, `DEVINFO`, `VITALS_JSON`, `BLE_FILE`, `WIFI_BUSY`, `WIFI_TIMEOUT`, `GEOLOC`, exit code 3 after 60 s BLE loss.
- Offscreen smoke test: `QT_QPA_PLATFORM=offscreen` + `x100vi_remote.py --no-auto`.
