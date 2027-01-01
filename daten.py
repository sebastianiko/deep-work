"""Einstellungen von Deep Work: Speicherort, Laden, Speichern und Umzug alter Daten."""
import json
import logging
import os
import re
import shutil
import time

from sperre_core import normalize_exe, parse_list, parse_sites

CONFIG_NAME = "config.json"
BACKUP_NAME = "config.vor-umzug.json"

DEFAULT_PROGRAMS = [
    {"name": "Teams", "exes": ["ms-teams.exe", "teams.exe"], "on": True},
    {"name": "Outlook", "exes": ["outlook.exe", "olk.exe"], "on": True},
    {"name": "Firefox", "exes": ["firefox.exe"], "on": False},
]
DEFAULTS = {
    "programs": [], "sites": [], "minutes": 25, "strict": False, "session_start": 0, "session_end": 0,
    "session_breaks": [], "pomodoro": False, "focus": 25, "pause": 5, "sounds": True,
    "window": None, "maximized": False, "zoom": 1.0, "theme": "system", "volume": 0.5,
}


def data_dir():
    """Ordner der Nutzerdaten; DEEPWORK_DIR lenkt ihn fuer Tests um."""
    return os.environ.get("DEEPWORK_DIR") or os.path.join(os.environ["APPDATA"], "DeepWork")


def legacy_dirs():
    """Orte, an denen fruehere Versionen ihre config.json neben der App abgelegt haben."""
    programs = os.path.join(os.environ["LOCALAPPDATA"], "Programs")
    return [
        os.path.join(os.path.expanduser("~"), "claude_projekte", "Deep Work"),
        os.path.join(programs, "DeepWork"),
        os.path.join(programs, "Bildschirmsperre"),
    ]


def read_json(path):
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)
    if not isinstance(raw, dict):
        raise ValueError("Einstellungen haben ein unbekanntes Format")
    return raw


def import_legacy(target_dir, sources):
    """Kopiert beim ersten Start die zuletzt benutzten alten Einstellungen; Originale bleiben unveraendert."""
    target = os.path.join(target_dir, CONFIG_NAME)
    if os.path.exists(target):
        return None
    found = []
    for folder in sources:
        path = os.path.join(folder, CONFIG_NAME)
        try:
            read_json(path)
            found.append((os.path.getmtime(path), path))
        except (OSError, ValueError):
            continue
    if not found:
        return None
    source = max(found)[1]
    os.makedirs(target_dir, exist_ok=True)
    shutil.copy2(source, os.path.join(target_dir, BACKUP_NAME))
    shutil.copy2(source, target + ".tmp")
    os.replace(target + ".tmp", target)
    logging.info("Einstellungen uebernommen aus %s", source)
    return source


def unique(items):
    return list(dict.fromkeys(items))


def migrate(raw):
    """Wandelt das alte Format (Voreinstellungen, Textfelder, Verlauf) in Listen mit Schaltern um."""
    presets = raw.get("presets", [p["name"] for p in DEFAULT_PROGRAMS if p["on"]])
    programs = [dict(p, on=p["name"] in presets) for p in DEFAULT_PROGRAMS]
    known = {exe for p in programs for exe in p["exes"]} | {"chrome.exe", "msedge.exe"}
    extras = [normalize_exe(exe) for exe in parse_list(raw.get("extra_exes", ""))]
    for exe in unique(extras + list(raw.get("history_exes", []))):
        if exe and exe not in known:
            known.add(exe)
            programs.append({"name": exe[:-4], "exes": [exe], "on": exe in extras})
    active = unique(parse_sites(raw.get("keywords", "")) + list(raw.get("sites", [])))
    sites = [{"name": site, "on": True} for site in active]
    sites += [{"name": site, "on": False} for site in unique(raw.get("history_sites", [])) if site not in active]
    return {"programs": programs, "sites": sites}


def convert_geometry(text):
    """Tk-Angabe "BxH+X+Y" (Innenmass) -> [x, y, breite, hoehe] mit Fensterrahmen."""
    match = re.fullmatch(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", text or "")
    if not match:
        return None
    width, height, x, y = map(int, match.groups())
    return [x, y, width + 16, height + 39]


def build_config(raw):
    lists = raw if "programs" in raw else migrate(raw)
    config = {key: lists.get(key, raw.get(key, default)) for key, default in DEFAULTS.items()}
    config["programs"] = [{"name": str(p["name"]), "exes": [str(e) for e in p["exes"]], "on": bool(p["on"])}
                          for p in config["programs"] if p["exes"]]
    config["sites"] = [{"name": str(s["name"]), "on": bool(s["on"])} for s in config["sites"]]
    config["session_end"] = float(config["session_end"] or 0)
    config["session_start"] = float(config["session_start"] or 0)
    config["session_breaks"] = [[float(begin), float(end)] for begin, end in config["session_breaks"]]
    config["focus"], config["pause"] = max(1, int(config["focus"])), max(1, int(config["pause"]))
    config["zoom"] = float(config["zoom"])
    config["volume"] = float(config["volume"])
    if not config["window"]:
        config["window"] = convert_geometry(raw.get("geometry"))
    return config


def load_config(folder):
    path = os.path.join(folder, CONFIG_NAME)
    try:
        return build_config(read_json(path))
    except FileNotFoundError:
        return build_config({})
    except (ValueError, TypeError, KeyError, AttributeError):
        # unlesbar: beiseitelegen statt beim naechsten Speichern zu ueberschreiben
        backup = os.path.join(folder, time.strftime("config.defekt-%Y%m%d-%H%M%S.json"))
        shutil.copy2(path, backup)
        logging.exception("Einstellungen unlesbar, Kopie liegt unter %s", backup)
        return build_config({})


def save_config(folder, config):
    """Schreibt erst in eine Zwischendatei, damit ein Abbruch die Einstellungen nicht zerstoert."""
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, CONFIG_NAME)
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as fh:
        json.dump(config, fh, indent=2, ensure_ascii=False)
    for _ in range(50):
        try:
            os.replace(temp, path)
            return
        except PermissionError:  # der Waechter liest die Datei gerade
            time.sleep(0.02)
    logging.error("Einstellungen konnten nicht gespeichert werden: %s", path)
