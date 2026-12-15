# X100VI Studio

**Like FUJIFILM XApp for Android/iOS — but built natively for Windows 11, with extra tools for photographers.**

Control your **FUJIFILM X100VI** wirelessly from your Windows PC or laptop. No phone required, no Android emulator, no complicated setup — just download one file and connect.

**Created by:** Artem Danylov ([www.artdanylov.com](https://www.artdanylov.com))

---

## What It Does

Fujifilm only makes **XApp** for phones, and the X100VI doesn't support wired desktop tethering. **X100VI Studio** brings the wireless XApp experience to your Windows screen — and adds helpful tools you don't get on a phone:

### 📷 Live View & Remote Shooting
- **Big-Screen Live View:** See your camera's live image right on your Windows monitor over Wi-Fi.
- **Photo & Video Modes:** Switch between Photo and Movie with one click and start/stop video recording wirelessly (with the camera's video crop frame shown on screen).
- **Click-to-Focus & Shoot:** Click anywhere on the image to focus, `Ctrl+Click` to focus and shoot, or right-click to release focus.
- **Full Camera Controls:** Change all **20 Film Simulations**, White Balance & **Kelvin temperature**, ISO, Aperture, Shutter Speed, Exposure Compensation, AE/AF Lock, and Self-timer directly from your PC.
- **Focus & Framing Tools:** Built-in **Focus Peaking**, zoom **Loupe** (scroll mouse wheel to zoom), live **Sharpness Meter**, **Histogram** with highlight/shadow clipping warnings, and framing grids (`Rule of Thirds`, `Golden Ratio`, `Square`, `16:9`, `9:16`, `2.39:1`).
- **Keep Your Internet Online:** If your PC has a second USB Wi-Fi adapter, X100VI Studio uses it for the camera so your main Wi-Fi stays connected to the internet.

### 🖼 Wireless Gallery & SD Card Import
- **Browse Your SD Card Wirelessly:** View photos and videos straight from your camera without pulling the SD card.
- **Smart Filters:** Filter by JPEG, RAW, Video, star rating, capture date, or "New only".
- **Rate Photos on Camera:** Assign `1–5★` star ratings directly onto your X100VI SD card.
- **Easy Import:** Download full-resolution files, fast previews, or sync only new shots in one click.

### ✨ Made to Be Simple
- **One Single File:** No installer — just unzip and run `X100VI_Studio.exe`. Choose **Live View & Shoot** or **Gallery & Import** when it opens.
- **Automatic Time & Location:** Syncs your camera's clock and Windows GPS location automatically over Bluetooth — with a simple **`Hide Windows geotag`** checkbox if you prefer privacy.
- **Automatic Updates:** Checks for new versions on startup and updates in one click without losing your settings.

### Coming Soon
- **Automation Suite** (Timelapse / Holy Grail, Timed Bulb for Astro & ND filters, Extended HDR & 20-Film-Sim Bracketing, Motion & Focus Traps)
- **Visual Fuji Recipe Studio & USB RAW Converter**

---

## How to Start (Windows 11)

1. Download **`X100VI_Studio_win64.zip`** from the [Releases page](https://github.com/artdanylov/X100VI-Studio/releases/latest) and extract it anywhere.
2. Turn on your **FUJIFILM X100VI** with **Bluetooth ON**.
   - *First time connecting?* Open **Bluetooth/Smartphone Setting → Pairing Registration** on your camera.
3. Run **`X100VI_Studio.exe`**, pick **Live View & Shoot** or **Gallery & SD Import**, and click **Connect**.
   - *Tip:* To adjust Shutter, ISO, and Exposure Compensation from your PC, set the camera's Shutter & ISO dials to **`A`** and the Exposure Compensation dial to **`C`**.

---

<details>
<summary><b>For Developers — Architecture & Building from Source</b></summary>

### Technical Stack
- **UI & Protocol:** Python 3.13 + PySide6 (Qt 6), custom Fujifilm XApp PTP/IP client (`55740`/`55741`/`55742`), NumPy-free `QImage` focus peaking & histogram.
- **Bluetooth Helper (`FujiBlePair.cs`):** C# WinRT BLE daemon handling `FujifilmSecure` encrypted pairing, time/geotag sync, shutter/bulb commands, and Wi-Fi AP trigger (`0x04`).
- **USB Helper (`FujiUsbMtp.cs`):** C# Windows WPD/MTP pass-through helper (inbox Windows driver, no Zadig required).
- **Verified Hardware:** FUJIFILM X100VI (`FF230003`, Firmware `01.31`) on Windows 11 x64.

### Run & Build
```bat
:: Run from source
run_liveview.bat
run_gallery.bat

:: Build single-exe portable release (dist\X100VI_Studio_win64.zip)
build_release.bat
```

</details>
