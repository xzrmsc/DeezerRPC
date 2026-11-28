# Deezer Discord RPC

A lightweight Windows system tray application that detects songs playing in Deezer and displays them on Discord as a **Listening** Rich Presence—complete with album cover art, song title, artist, a live progress bar, and a "Listen on Deezer" button.

> **AI Disclosure:** This application, its build pipeline, and its Windows installer configuration were **100% created using AI** (Google Gemini), tested and packaged by the repository maintainer.

## Features
- **Zero configuration:** No Discord Client ID or Deezer login required.
- **Native Discord time bar:** Uses Discord's `Listening` activity type with real-time timeline sync and seek detection.
- **Album covers & links:** Fetches high-resolution artwork and track links via Deezer's public API.
- **System tray + Settings GUI:** Click the purple tray icon anytime to view Now Playing info and toggle settings.
- **Windows installer:** Adds a Start Menu shortcut and an optional **Start with Windows** setting.

## Download & Install (Windows 10/11)
1. Go to the [**Releases**](https://github.com/YOUR_USERNAME/DeezerRPC/releases/latest) page.
2. Download **`DeezerRPC_Setup.exe`** (or your installer filename) under **Assets**.
3. Run the installer and follow the setup wizard.

*(Note: Because this is a free, unsigned indie installer, Windows SmartScreen may show "Windows protected your PC". Click **More info → Run anyway** to proceed, or build it yourself from the source code below.)*

## Build from Source
Requirements: Windows 10/11, Python 3.11+, and [Inno Setup 6](https://jrsoftware.org/isinfo.php).

```powershell
pip install -r requirements.txt pyinstaller
powershell -ExecutionPolicy Bypass -File .\build.ps1