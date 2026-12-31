# Subtitles for Everyone (SFE)

A powerful real-time screen text translation application that instantly translates subtitles and text overlays in movies, TV shows, games, and any on-screen content using Tesseract OCR and DeepL, Google Translate or a self-hosted LibreTranslate server. Break language barriers and enjoy global content without missing a beat!

**Demo Video**: The videos below are for promotional purposes only and may contain commercial images. Copyright belongs to the game developers. They are used for educational/demo purposes.

## Youtube
![chrome_6uCRReoojV](https://github.com/user-attachments/assets/fb0f07c2-3898-424c-8d1e-028a6e25cf94)

## Game
![chrome_BVAOu8ptGb-ezgif com-optimize](https://github.com/user-attachments/assets/438aa543-542a-47af-968f-fbaf29bea1e4)

## Features

**Reading the screen**
- Tesseract runs inside the program (no `tesseract.exe` start per scan) and unchanged frames are skipped, so an idle subtitle costs almost no CPU
- Automatic image mode that also reads coloured subtitles, plus HSV colour filter, grayscale, adaptive, Otsu and brightness modes
- Live preview on the Reading page: see what the OCR sees, click the subtitle to pick its colour, adjust the ranges
- Small text is enlarged automatically; 16 source languages (missing language data can be downloaded from the settings)
- Typewriter-style text is translated once it is complete, and small changes such as "It is over" / "It is not over" are noticed

**Translating**
- DeepL (with previous lines as context and optional formality), Google Translate (unofficial, no key) or LibreTranslate (your own server)
- Optional fallback service when the first one is out of quota or offline
- Memory cache and optional on-disk cache, so repeated lines are free
- Correction lists for OCR mistakes and for names or terms

**Showing the result**
- Overlay that can be placed freely (drag it), above, below or on top of the subtitle; it is never captured by the program itself
- Font, colour, outline, box opacity and corners, width, number of lines, click-through, source text, with a live preview of every change
- The translation stays as long as its source is on screen
- History with search and export to SRT, TXT or CSV

**Using it**
- One window built with Qt: a home page with the live subtitle and its translation, and a page for each group of settings
- Every change is applied and saved at once; there is no Save button
- First-run setup, dark, light or system theme, interface in 10 languages
- Profiles, for example one per game; import, export and reset of the settings
- Global hotkeys, tray menu, several monitors, high-DPI screens
- The API key never enters exports, profiles or the log, and can be stored encrypted for your Windows account

## Requirements

- Windows 10 (version 2004 or later) or Windows 11
- Python 3.11 or later
- [Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki) 5
- A [DeepL API key](https://www.deepl.com/pro-api) if you use DeepL (Google and LibreTranslate need none)

## Installation

```powershell
git clone https://github.com/Enesuygurs/sfe.git
cd sfe
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
venv\Scripts\python sfe.py
```

On the first run the program checks for Tesseract (found automatically if it is in the usual place) and asks for the target language and the service. Then you mark the subtitle area with the mouse.

**Updating from 1.x:** your `config.ini` is read as it is and keeps its values; new settings get their defaults. Install the new requirements, preferably in a new virtual environment. `ttkthemes`, `pystray` and `googletrans` are no longer used.

## Usage

| Default key | Action |
| --- | --- |
| F8 | Select the subtitle area |
| F9 | Pause / resume |
| F10 | Exit |
| not set | Translate once, show/hide the translation, open the history |

All keys can be changed on the **Hotkeys** page. Closing the window leaves the program running in the tray; click the icon to open it again. The tray menu offers the same actions plus the target language and profiles.

### If the text is not read well

1. On the **Reading** page use the **Automatic** reading method (the default for new installations).
2. If that is not enough, click the subtitle in the picture there to pick its colour and check the text shown below it.
3. Select the area closely around the subtitle, without moving parts of the picture.
4. For very small text set **Enlarge the image** to 2× or 3×.

## Settings

| Page | Contents |
| --- | --- |
| Translation | Source and target language, service and fallback, API key and its protection, LibreTranslate address, tone, context lines, cache |
| Reading | Live preview, area, reading method, colour ranges, enlargement, scan interval, waiting time for typed text, similarity, minimum length and confidence, engine |
| Appearance | Preview, font, colours, outline, box, position, width, number of lines, display time, area marker |
| Hotkeys | Six actions, each with a key or key combination |
| Corrections | Find and replace rules before and after translation |
| Profiles | Save, load, update and delete |
| General | Interface language, theme, start-up, Tesseract path, history size, detailed log, data folder, export, import, reset |

`config.ini`, `sfe.log`, `profiller/`, `tessdata/` and the disk cache are kept next to the program (the packaged version uses `%APPDATA%` unless a `config.ini` lies beside the exe). Set `SFE_DATA_DIR` to use another folder.

## How It Works

```
capture (mss) -> unchanged? skip -> image mode -> Tesseract -> clean-up -> new sentence?
                                                                              |
overlay + history <- corrections <- service / fallback / cache <- translation thread
```

Scanning and translating run in separate threads, so a slow service does not delay reading.

## Measurements

Version 1.x and 2.0 compared on the same computer with the scripts in `olcum/`:

| | 1.x | 2.0 |
| --- | --- | --- |
| Time per scan, median of 30 | 89 ms | 13 ms (unchanged frame: 0.2 ms) |
| Exactly read sentences, 5 scenes x 30, colour filter | 134 / 150 | 150 / 150 |
| Exactly read sentences with numbers and punctuation | 1 / 10 | 10 / 10 |
| Coloured subtitles, 4 colours x 15 (1.x: colour filter, 2.0: automatic) | 0 / 60 | 60 / 60 |
| Real window, 15 subtitles: shown | 13 | 15 |
| Subtitle change to translation on screen, median (240 ms of it is a simulated service) | 636 ms | 425 ms |
| CPU during that test (percent of one core) | 28.5 | 2.5 |
| Memory during that test | 87 MB | 175 MB |

The sentences and scenes are generated by the scripts; results with real films and games depend on the font and background.

```powershell
python olcum/karsilastirma.py dogruluk --grup temel
python olcum/uctan_uca_olcum.py --kok <folder of the version to measure>
```

## Development

```powershell
venv\Scripts\python -m pip install -r requirements-dev.txt
venv\Scripts\python -m pytest tests
venv\Scripts\python tools\paketle.py
```

The last command builds `dist/SFE/SFE.exe`, which runs without Python (Tesseract is still needed).

```
sfe.py               entry point
gui.py               connects window, overlay, tray and pipeline; applies settings
config_manager.py    settings schema, config.ini, profiles, interface texts
core/                capture, OCR, text comparison, translation, history, hotkeys
ui/                  Qt interface: theme and components, window and pages, overlay, area selector
lang/                interface texts
tests/               automated tests (no network, no API key)
olcum/               measurement scripts
tools/paketle.py     packaging
```

## Troubleshooting

- **Nothing is read:** check the Tesseract path on the General page, then look at the live preview on the Reading page.
- **DeepL error:** use **Test connection** on the Translation page; it shows the used quota or the reason and costs no quota.
- **Google stops answering:** the endpoint is unofficial and may limit you; wait, or choose another service.
- **The overlay is not visible in a game:** use borderless or windowed mode; exclusive full screen hides other windows.
- **Hotkeys do not work in a program that runs as administrator:** start SFE as administrator too.
- **Anything else:** turn on the detailed log and look at `sfe.log`.

## License

MIT, see [LICENSE](LICENSE). Main dependencies: Qt for Python / PySide6 (LGPL-3.0), OpenCV and Tesseract (Apache-2.0).
