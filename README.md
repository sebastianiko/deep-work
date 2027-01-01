# Deep Work

Sperrt Programme und Webseiten für eine festgelegte Zeit (nur Windows, ohne Adminrechte).

- **Bauen:** `build.bat` erzeugt `dist\DeepWork-Setup.exe`. Nötig sind Python 3.14 und Inno Setup 6 (`winget install JRSoftware.InnoSetup`).
- **Direkt starten:** `.venv\Scripts\pythonw DeepWork.pyw`
- **Einstellungen:** `%APPDATA%\DeepWork\config.json`, Protokoll daneben in `deepwork.log`. Beim ersten Start werden alte Einstellungen kopiert (`daten.py`). Eine Deinstallation löscht sie nicht.
- **Zum Testen:** Mit der Umgebungsvariable `DEEPWORK_DIR` nutzt die App einen anderen Datenordner und lässt die echten Einstellungen in Ruhe.

Webseiten erkennt die App am Titel des Browserfensters: `kicker.de` sperrt Titel mit „kicker.de“ oder dem Wort „kicker“. Bei kurzen Namen wie `zdf.de` zählt nur die ganze Adresse, dort besser zusätzlich ein Stichwort wie „ZDFmediathek“ eintragen.

Braunes Rauschen lässt sich im Hauptfenster einschalten. Die App berechnet es selbst, es läuft also auch bei gesperrtem YouTube und ohne Internet.

| Datei | Aufgabe |
|---|---|
| `DeepWork.pyw` | Einstieg, Fenster, Sperrbildschirm (pywebview) |
| `ui/` | Oberfläche in HTML/CSS/JS |
| `steuerung.py` | Listen und Ablauf der Sperre |
| `sperre_core.py` | Windows-Funktionen, Prozesse, Wächter |
| `symbole.py` | Logos der Webseiten, direkt von der Seite geladen (Zwischenspeicher: `%LOCALAPPDATA%\DeepWork\logos`) |
| `icon.svg`, `icon-klein.svg` | Vorlagen für `icon.ico` (die kleine bis 32 px, ohne Uhrzeiger) |
| `daten.py` | Laden, Speichern, Umzug alter Einstellungen |
| `installer.iss`, `version_info.txt` | Installer und Versionsnummer |
