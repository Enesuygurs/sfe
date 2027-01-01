# Shared profiles

Each `.json` file here is a profile that Subtitles for Everyone offers on its **Profiles** page under **Shared profiles**. The file name is the name people see, so use the name of the game, for example `My Game.json`.

**To share yours:** save a profile while the game's subtitles are read well, link it to the game, and press the share button next to it. The program shows the content and opens the GitHub page with the file filled in; GitHub then guides you to a pull request.

| Field | Meaning |
| --- | --- |
| `oyun` | Program that loads the profile when it comes to the front, such as `game.exe`; may be empty |
| `hedef_dil` | Language of the glossary. People who translate into another language get the profile without it |
| `ekran` | Screen size the areas were measured on. They are adapted to the screen of the person who adds the profile |
| `alanlar` | Subtitle area and up to three extra areas: left, top, width, height |
| `ayarlar` | Reading settings, colour ranges, correction rules, glossary |

Unknown settings, keys and addresses are ignored. The tests check every file in this folder.
