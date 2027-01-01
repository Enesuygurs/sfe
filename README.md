# Subtitles for Everyone (SFE)

A powerful real-time screen text translation application that instantly translates subtitles and text overlays in movies, TV shows, games, and any on-screen content using Tesseract OCR and DeepL or Google Translate. Break language barriers and enjoy global content without missing a beat!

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
- When Tesseract is unsure (busy backgrounds, decorative game fonts) RapidOCR takes over, and Tesseract returns when the scene gets easy again (English and Chinese)
- Finds the subtitle area by itself: it watches the window in front, waits for text that appears and changes in one place, follows the window when it moves, and remembers the area for each program. Up to three more areas can be read at the same time
- Switches to DXGI capture when a game gives a black picture, and says so when a game hides everything in exclusive full screen
- Small text is enlarged automatically; 16 source languages (missing language data can be downloaded from the settings)
- Typewriter-style text is translated once it is complete, and small changes such as "It is over" / "It is not over" are noticed

**Translating**
- DeepL (with previous lines as context and optional formality) and Google Translate (unofficial, no key)
- A glossary for names and terms; rule lists can be exported and shared
- Automatic switching to the other service when the first one is out of quota or offline (can be turned off)
- Detects when the subtitle language changes: English, Turkish, German, French, Spanish, Italian, Portuguese, Dutch and Polish; other languages are chosen by hand
- Memory cache and optional on-disk cache, so repeated lines are free
- Correction lists for OCR mistakes
- Used DeepL quota on the home page
- Translates SRT and VTT files: times and formatting stay, the result is saved next to the file, and a stopped translation continues where it was

**Showing the result**
- Overlay that can be placed freely (drag it), above or below the subtitle, or exactly over it so that only the translation is visible; it is never captured by the program itself
- Font, colour, outline, box opacity and corners, width, number of lines, click-through, source text, with a live preview of every change
- In lines such as "Mira: Hello" the speaker's name is not translated and has its own colour
- The translation stays as long as its source is on screen
- History with search and export to SRT, TXT or CSV
- One-off translation: press F7 and drag over a letter or an item description
- Reads translations aloud with the voices installed in Windows
- Translating speech for videos without subtitles: Whisper runs on your computer, the model is downloaded only when you ask for it
- Click a word in the subtitle to see its meaning, save it and export your words to Anki

**Using it**
- One window built with Qt: a home page with the live subtitle and its translation, and a page for each group of settings
- Every change is applied and saved at once; there is no Save button
- First-run setup, dark, light or system theme, interface in 10 languages
- Profiles, for example one per game, loaded when that game comes to the front; import, export and reset of the settings
- Profiles shared by others in [oyun_profilleri](oyun_profilleri/README.md): area, colours and glossary, adapted to your screen
- Can start with Windows and tells you about new versions
- Global hotkeys, tray menu, several monitors, high-DPI screens
- API keys never enter exports, profiles or the log, and they can be stored encrypted for your Windows account

## Requirements

- Windows 10 (version 2004 or later) or Windows 11
- Python 3.11 or later
- [Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki) 5 (only when running from source; the packaged version contains it)
- A [DeepL API key](https://www.deepl.com/pro-api) if you use DeepL (Google needs none)

## Installation

```powershell
git clone https://github.com/Enesuygurs/sfe.git
cd sfe
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
venv\Scripts\python sfe.py
```

On the first run the program checks for Tesseract (found automatically if it is in the usual place) and asks for the target language and the service. Then bring the film or game to the front: the subtitle area is found when the first subtitles appear. Press F8 to mark the area with the mouse instead; an area marked by hand is never changed by the program.

**Updating from 1.x:** your `config.ini` is read as it is and keeps its values; new settings get their defaults. Install the new requirements, preferably in a new virtual environment. `ttkthemes`, `pystray` and `googletrans` are no longer used.

## Usage

| Default key | Action |
| --- | --- |
| F7 | Translate a spot on the screen once |
| F8 | Select the subtitle area by hand |
| F9 | Pause / resume |
| F10 | Exit |
| not set | Translate once, show/hide the translation, reading aloud on/off, open the history |

All keys can be changed on the **Hotkeys** page. Closing the window leaves the program running in the tray; click the icon to open it again. The tray menu offers the same actions plus the target language and profiles.

### If the text is not read well

1. On the **Reading** page use the **Automatic** reading method (the default for new installations).
2. If that is not enough, click the subtitle in the picture there to pick its colour and check the text shown below it.
3. Select the area by hand (F8), closely around the subtitle, without moving parts of the picture.
4. For very small text set **Enlarge the image** to 2× or 3×.

## Settings

| Page | Contents |
| --- | --- |
| Translation | Source and target language, language detection, service and automatic switching, API key and its protection, tone, context lines, cache |
| Reading | Live preview, automatic or manual area, extra areas, reading method, colour ranges, enlargement, scan interval, waiting time for typed text, similarity, minimum length and confidence, engine, capture method |
| Subtitle file | Languages of the file, keeping the original lines (these do not change the settings) |
| Sound | Reading aloud: voice, speed, volume. Translating speech: model |
| Appearance | Preview, font, colours, outline, speaker's name, box, position, width, number of lines, display time |
| Hotkeys | Eight actions, each with a key or key combination |
| Corrections | Find and replace rules before and after translation, glossary |
| Profiles | Save, load, update, delete, link to a game, add shared profiles, share your own |
| General | Interface language, theme, start-up, Tesseract path, history size, data folder, export, import, reset |

`config.ini`, `sfe.log`, `profiller/`, `tessdata/`, `ses_modelleri/`, `kelimeler.json`, `altyazi_alanlari.json` (areas found for each program) and the disk cache are kept next to the program (the packaged version uses `%APPDATA%` unless a `config.ini` lies beside the exe). Set `SFE_DATA_DIR` to use another folder.

## How It Works

```
capture (GDI/DXGI) -> unchanged? skip -> Tesseract / RapidOCR -> clean-up -> new sentence?
                                                                              |
overlay + history <- corrections <- service / other service / cache <- translation thread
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

Version 2.1 against 2.0 in the same session: subtitle change to translation 455 ms (2.0: 491 ms), CPU 2.9 % (2.0 %), memory 235 MB (175 MB, the second OCR engine is loaded when needed).

Hard scenes, automatic mode, 15 sentences each (coloured noise behind the text, exactly read):

| | Tesseract only | 2.1 |
| --- | --- | --- |
| Arial with outline | 0 | 15 |
| Yellow Arial with outline | 0 | 15 |
| Arial without outline | 0 | 11 |
| Impact / Comic Sans / Georgia italic / Consolas | 0 / 0 / 0 / 0 | 12 / 14 / 15 / 14 |
| Segoe Script (handwriting) | 0 | 1 |
| Time per read | 380-530 ms | 135-180 ms |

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

The last command builds `dist/SFE/SFE.exe`, which runs without Python and contains a reduced copy of the Tesseract installed on your computer. `--zip` also makes the archive and `--kurulum` the installer (needs [Inno Setup 6](https://jrsoftware.org/isinfo.php)). On GitHub the tests run for every pull request, and pushing a tag such as `v2.1.0` prepares a draft release with both files.

```
sfe.py               entry point
gui.py               connects window, overlay, tray and pipeline; applies settings
config_manager.py    settings schema, config.ini, profiles, interface texts
core/                capture, OCR, text comparison, translation, speech, history, hotkeys
ui/                  Qt interface: theme and components, window and pages, overlay, area selector
lang/                interface texts
tests/               automated tests (no network, no API key)
olcum/               measurement scripts
tools/paketle.py     packaging
oyun_profilleri/     shared profiles
```

## Troubleshooting

- **Nothing is read:** check the Tesseract path on the General page, then look at the live preview on the Reading page.
- **DeepL error:** use **Test connection** on the Translation page; it shows the used quota or the reason and costs no quota.
- **Google stops answering:** the endpoint is unofficial and may limit you; wait, or choose another service.
- **The overlay is not visible in a game:** use borderless or windowed mode; exclusive full screen hides other windows. The program shows a warning when it notices this.
- **No voice for your language:** add one in Windows Settings under Time & language > Speech.
- **Hotkeys do not work in a program that runs as administrator:** start Subtitles for Everyone as administrator too.
- **Anything else:** look at `sfe.log` in the data folder.

## License

MIT, see [LICENSE](LICENSE). Main dependencies: Qt for Python / PySide6 (LGPL-3.0), OpenCV, Tesseract and RapidOCR (Apache-2.0). The full list is in [LISANSLAR.md](LISANSLAR.md).
