FUJIFILM X100VI Studio (Windows 11)
===================================
Author: Artem Danylov — https://www.artdanylov.com

Included apps:
- X100VI_LiveView.exe  — Wireless Live View, Still / Movie mode switch (0xD246),
                         Wireless Movie REC (0x9020/0x9021) + Camera Movie Crop
                         Frame overlay (0xD2B7), Touch AF (13x9, press-and-release,
                         Ctrl+Click = AF + shoot), AE/AF Lock, Focus Peaking,
                         Loupe, Histogram, Video aspect guides (16:9, 9:16, 2.39:1,
                         Safe 90%), Film Simulation / WB + Color Temp (2500-10000K)
                         / ISO / Movie ISO / EV / Shutter / Aperture controls,
                         Remote Shutter, and read-only Camera Info telemetry.
- X100VI_Gallery.exe   — Wireless SD Card Browser, Thumbnail Grid (auto-rotated),
                         0-5★ Camera Star Ratings (read & write via 0x9058),
                         Filters by Format / Star Rating / Capture Date / New Only
                         / Filename, Full-res JPG / RAF / MOV Downloader, Sync New,
                         Delete, and 1-click handoff of .RAF files to Recipe Studio.
- Settings tab (both apps) also includes:
  * Visual Fuji Recipe Studio (.FP1 XML creator/loader, X-Trans V presets,
    As-Shot 0xD185 reader, hardware preview & single/batch .RAF conversion on
    the camera's X-Processor 5 over USB)
  * BLE Geotagging (Windows Location or manual lat/lon/alt) & Time Sync
  * USB Settings Backup / Restore (.DAT) via Windows WPD/MTP (no Zadig required).

First-time setup (pairing):
1. Turn ON your FUJIFILM X100VI with Bluetooth enabled.
2. On the camera, open:
   Menu -> Connection Setting -> Bluetooth/Smartphone Setting -> Pairing Registration
3. Launch X100VI_LiveView.exe (or X100VI_Gallery.exe).
   - If you have never paired this PC before, open the SETTINGS tab and click
     "Re-pair camera", then confirm pairing on the camera.
   - Once paired, the app automatically connects BLE -> starts the camera Wi-Fi
     AP -> joins Wi-Fi -> opens PTP/IP -> starts Live View or Gallery.

Wi-Fi adapter behavior:
- 1 Wi-Fi adapter: used automatically; "Restore home Wi-Fi on exit" is enabled
  by default so your internet reconnects when you close the app.
- 2+ Wi-Fi adapters: automatically selects the adapter without internet
  (can be changed anytime in the SETTINGS tab).

USB RAW Conversion & Backup/Restore:
1. On camera: Menu -> Connection Setting -> Connection Mode ->
   "USB RAW CONV./BACKUP RESTORE".
2. Connect via USB-C and use the USB buttons in the SETTINGS tab.

Requirements:
- Windows 10/11 (64-bit) with Bluetooth LE and 5 GHz Wi-Fi.
- Tested on FUJIFILM X100VI (Firmware 01.31).
