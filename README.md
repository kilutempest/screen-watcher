# Screen Watcher

A small Windows app that watches an area of your screen and alerts you when a word (like **"online"**) appears there.

- Pick the area by dragging a box over your screen
- Watch for one or more words (comma-separated), whole-word matching so "offline" doesn't trigger "online"
- Alert with a sound, a popup that stays on top, or both
- Works with dark-mode (light-on-dark) text
- Optional: start watching on launch, open when Windows starts, stop after the first alert
- Settings are saved to `%APPDATA%\ScreenWatcher\settings.json`

## Install

Download `ScreenWatcher-Setup-x.y.z.exe` from the [Releases](../../releases) page and run it.
It installs per user (no admin rights) and bundles everything it needs, including Tesseract OCR.

The installer isn't code-signed, so Windows SmartScreen may warn you: click **More info → Run anyway**.

## How it works

Every few seconds it screenshots the chosen area ([mss](https://github.com/BoboTiG/python-mss)),
reads the text with [Tesseract OCR](https://github.com/tesseract-ocr/tesseract) via
[pytesseract](https://github.com/madmaze/pytesseract), and checks for your word. It alerts once
when the word appears and re-arms after it disappears.

## Project layout

| Path | What it is |
| --- | --- |
| `app/screen_watcher.pyw` | The app (Tkinter settings panel, watcher, alerts) |
| `scripts/fetch_runtime.py` | Downloads a Windows Python + Tk + Tesseract runtime from conda-forge and trims it |
| `installer/installer.nsi` | NSIS installer script |
| `build.sh` | Builds `dist/ScreenWatcher-Setup-<version>.exe` |
| `.github/workflows/build.yml` | CI build; publishing a GitHub Release attaches the installer to it |

## Build

The installer is built on Linux (no Windows needed):

```bash
sudo apt-get install nsis
./build.sh 1.0.0
```

Or let GitHub Actions do it: create a Release on GitHub (e.g. tag `v1.0.0`) and the installer is built and attached to it automatically.

## Running from source on Windows

Install Tesseract and the Python packages, then run the app:

```bash
pip install mss pillow pytesseract
python app/screen_watcher.pyw
```

## License

MIT for this project's own code (see `LICENSE`).

## Third-party software

The installer bundles Python (PSF License), Tcl/Tk (BSD-style), Tesseract OCR and Leptonica (Apache 2.0 / BSD-2),
Pillow (MIT-CMU), mss (MIT), pytesseract (Apache 2.0) and their dependencies, all from conda-forge.
