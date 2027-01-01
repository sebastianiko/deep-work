# Deep Work

Sperrt Programme und Webseiten für eine festgelegte Zeit (nur Windows, ohne Adminrechte).

- **Bauen:** `build.bat` erzeugt `dist\DeepWork-Setup-<Version>.exe`. Die Versionsnummer steht in `version_info.txt`. Nötig sind Python 3.14 und Inno Setup 6 (`winget install JRSoftware.InnoSetup`).
- **Direkt starten:** `.venv\Scripts\pythonw DeepWork.pyw`
- **Einstellungen:** `%APPDATA%\DeepWork\config.json`, Protokoll daneben in `deepwork.log`. Beim ersten Start werden alte Einstellungen kopiert (`daten.py`). Eine Deinstallation löscht sie nicht.
- **Zum Testen:** Mit der Umgebungsvariable `DEEPWORK_DIR` nutzt die App einen anderen Datenordner und lässt die echten Einstellungen in Ruhe.

Webseiten erkennt die App am Titel des Browserfensters: `kicker.de` sperrt Titel mit „kicker.de“ oder dem Wort „kicker“. Bei kurzen Namen wie `zdf.de` zählt nur die ganze Adresse, dort besser zusätzlich ein Stichwort wie „ZDFmediathek“ eintragen.

Braunes Rauschen lässt sich im Hauptfenster einschalten. Die App berechnet es selbst, es läuft also auch bei gesperrtem YouTube und ohne Internet.

**Pomodoro:** Ring und Schnellwahl rasten bei ganzen Runden ein, bei 25 + 5 Minuten also bei 60, 90, 120 … Minuten. Damit das aufgeht, ist der erste Fokusblock um eine Pausenlänge länger, hier 30 Minuten. Der Ring läuft im Uhrzeigersinn: Oben beginnt die erste Runde, der Punkt zeigt den jetzigen Stand, Geschafftes wird blass. Die Pausen zählen zur Gesamtzeit, nach dem letzten Fokusblock kommt keine mehr. In der Pause ist alles frei, auch bei einer strikten Sperre; beenden lässt sie sich trotzdem nicht. „Pause überspringen“ zieht den restlichen Plan vor: Bei 180 Minuten springt die Anzeige in der ersten Pause (150 bis 145) auf 145 und läuft sofort weiter, die Sperre endet entsprechend früher. Eine Minute vor Pausenende erscheint unten rechts ein Hinweis. Eine eingetippte Dauer oder Uhrzeit gilt genau; geht sie nicht auf, wird der letzte Block kürzer oder länger (nie unter 10 Minuten, außer der Fokus selbst ist kürzer).

**Töne** gibt es beim Treffen auf eine Sperrung, zu Beginn und Ende einer Pause und am Ende der Sperre. Abschalten lassen sie sich in den Einstellungen.

| Datei | Aufgabe |
|---|---|
| `DeepWork.pyw` | Einstieg, Fenster, Sperrbildschirm (pywebview) |
| `ui/` | Oberfläche in HTML/CSS/JS |
| `steuerung.py` | Listen und Ablauf der Sperre |
| `sperre_core.py` | Windows-Funktionen, Prozesse, Wächter |
| `toene.py` | Signaltöne (Zwischenspeicher: `%LOCALAPPDATA%\DeepWork\toene`) |
| `symbole.py` | Logos der Webseiten, direkt von der Seite geladen (Zwischenspeicher: `%LOCALAPPDATA%\DeepWork\logos`) |
| `icon.svg`, `icon-klein.svg` | Vorlagen für `icon.ico` (die kleine bis 32 px, ohne Uhrzeiger) |
| `daten.py` | Laden, Speichern, Umzug alter Einstellungen |
| `installer.iss`, `version_info.txt` | Installer und Versionsnummer |
