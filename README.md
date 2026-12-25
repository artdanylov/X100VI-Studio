# X100VI Studio

Use your FUJIFILM X100VI from your Windows PC, no cable needed. See the live picture on your monitor, take photos, record video and copy files from the SD card, all over Bluetooth and Wi-Fi.

Fujifilm makes XApp for phones and tablets, but not for computers, and the X100VI doesn't support wired tethering either. So I'm building my own app, and I'm trying to add every feature the camera lets me use.

Made by Artem Danylov ([www.artdanylov.com](https://www.artdanylov.com)). If you like the app, you can [buy me a coffee](https://artdanylov.com/donate) :)

**[Download the latest version](https://github.com/artdanylov/X100VI-Studio/releases/latest)**

## What you can do with it

### Shoot from your computer

Your monitor becomes the viewfinder. Click on the picture and the camera focuses there and holds it. Click again to let go. It works just like tapping in XApp. Then take the photo, or switch to Movie and start recording.

You can also change most settings without touching the camera:

- film simulation and white balance
- aperture, shutter speed, ISO and exposure compensation
- self-timer and AE/AF lock

For long exposures, turn the shutter dial to B, type in how many seconds you want and press Start.

To help you get the shot right, there is a histogram that warns you about lost highlights and shadows, a loupe for checking details (zoom with the mouse wheel), a sharpness meter, and framing guides from the rule of thirds to 2.39:1.

### Get your photos off the camera

Browse the SD card without taking it out of the camera. Filter by file type, date or stars, rate your photos, and download the ones you want in full resolution: JPG, RAW and video.

The app sorts them into folders by the day you took them and skips the files you already have.

## Getting started

1. Download `X100VI_Studio_win64.zip` from the [Releases page](https://github.com/artdanylov/X100VI-Studio/releases/latest) and extract it anywhere you like.
2. Turn on the camera and make sure its Bluetooth is on. If this is your first time connecting, open **Bluetooth/Smartphone Setting → Pairing Registration** on the camera.
3. Run `X100VI_Studio.exe`, choose **Live View & Shoot** or **Gallery & SD Import**, and click **Connect**.

If you want to change shutter speed, ISO and exposure compensation from your PC, set the shutter and ISO dials to **A** and the exposure compensation dial to **C**. The dials on the camera always win.

## Good to know

- **Your internet:** with one Wi-Fi adapter, your PC leaves your home Wi-Fi while it's connected to the camera. The app reconnects it when you close it. If you add a second USB Wi-Fi adapter, the app uses that one for the camera and you stay online.
- **Power switch:** Live View needs the camera switched on. The gallery also works with the switch at OFF, if "Connect while power off" is enabled on the camera.
- **Focus in Movie:** the camera focuses by itself, same as with XApp. Set the focus switch to C if you want it to keep focusing while you record.
- **What the camera doesn't allow over Wi-Fi:** deleting files and setting the white balance in Kelvin.
- **Updating from 1.1.1:** the Update button in that version is broken, so please download the new one by hand. Sorry about that!

I test the app on Windows 11 with an X100VI on firmware 01.31.

## What I'm working on

- Timelapses, including day to night, and series of long exposures for stars and ND filters
- Bracketing for HDR, or one shot in all 20 film simulations
- Photos triggered by motion or focus
- A visual editor for Fuji recipes, and RAW conversion over USB

---

<details>
<summary><b>For developers: how it works and how to build it</b></summary>

### Technical Stack
- **UI & Protocol:** Python 3.13 + pywebview (Edge WebView2) + HTML/CSS/JS, custom Fujifilm XApp PTP/IP client (`55740`/`55741`/`55742`), Pillow + NumPy histogram & sharpness.
- **Bluetooth Helper (`FujiBlePair.cs`):** C# WinRT BLE daemon handling `FujifilmSecure` encrypted pairing, time/geotag sync, shutter/bulb commands, and Wi-Fi AP trigger (`0x04`).
- **USB Helper (`FujiUsbMtp.cs`):** C# Windows WPD/MTP pass-through helper (inbox Windows driver, no Zadig required).
- **Verified Hardware:** FUJIFILM X100VI (`FF230003`, Firmware `01.31`) on Windows 11 x64.

### Run & Build
```bat
:: Run from source
run_studio.bat

:: Build single-exe portable release (dist\X100VI_Studio_win64.zip)
build_release.bat
```

</details>
