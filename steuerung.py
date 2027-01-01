"""Ablauf von Deep Work: Listen, Sperre und Zustand - unabhaengig von der Oberflaeche."""
import logging
import os
import threading
import time

import sperre_core as core
from daten import load_config, save_config

QUICK_MINUTES = (15, 25, 45, 90)
QUICK_ROUNDS = (2, 3, 4, 6)  # Schnellwahl bei Pomodoro
FOCUS_MAX, PAUSE_MAX = 240, 60
ZOOM_MIN, ZOOM_MAX = 0.7, 2.0
GRACE_SECONDS = 8
WARN_SECONDS = 60  # so lange vor dem Ende einer Pause erscheint der Hinweis
QUIET_SECONDS = 5  # Ruhe nach einem Ton, bevor eine Sperrung wieder zu hoeren ist


def plan_breaks(minutes, focus, pause):
    """Pausen als (beginn, ende) in Minuten ab Start; gleiche Regel wie planBreaks in ui/index.html.

    Der erste Block ist um eine Pausenlaenge laenger, damit ganze Runden glatte Zeiten ergeben (2 x 30 = 60).
    Nach jeder Pause folgen noch mindestens 10 Minuten Fokus, sonst wird der letzte Block laenger.
    """
    breaks, begin = [], focus + pause
    while minutes - begin - pause >= min(10, focus):
        breaks.append((begin, begin + pause))
        begin += pause + focus
    return breaks


def program_label(item):
    return "" if item["exes"] == [item["name"].lower() + ".exe"] else ", ".join(item["exes"])


class Steuerung:
    """Alle oeffentlichen Methoden sind threadsicher; version steigt bei jeder sichtbaren Aenderung."""

    def __init__(self, folder, on_strict=lambda: None, sound=lambda kind: None):
        self.folder = folder
        self.on_strict = on_strict  # wird bei jedem Durchlauf einer strikten Sperre aufgerufen
        self.sound = sound  # bekommt "blocked", "break", "resume" oder "done"
        self.quiet_until = 0
        self.resting = False  # gerade Pause: alles frei, die Sperre laeuft aber weiter
        self.dismissed = 0  # Ende der Pause, deren Hinweis weggeklickt wurde
        self.lock = threading.RLock()
        self.config = load_config(folder)
        self.blocker = None
        self.info = ""
        self.info_until = 0  # danach verschwindet der Hinweis auf das Schliessen der Programme
        self.headline = "Bereit"
        self.version = 0
        self.installed = None  # None = wird noch geladen
        self.paths = {}  # exe-Name -> Pfad, fuer die Symbole
        if self.config["session_end"] > time.time():
            self._begin(self.config["session_end"], grace=0)

    # --- Zustand ---

    @property
    def running(self):
        return self.blocker is not None

    @property
    def strict_running(self):
        return self.running and self.config["strict"]

    def state(self):
        with self.lock:
            config = self.config
            return {
                "version": self.version,
                "programs": [{"key": p["exes"][0], "name": p["name"], "detail": program_label(p), "on": p["on"]}
                             for p in config["programs"]],
                "sites": [{"key": s["name"], "name": s["name"], "on": s["on"]}
                          for s in config["sites"]],
                "minutes": config["minutes"], "quick": QUICK_MINUTES, "strict": config["strict"],
                "theme": config["theme"], "zoom": config["zoom"], "volume": config["volume"],
                "sounds": config["sounds"], "pomodoro": config["pomodoro"],
                "focus": config["focus"], "pause": config["pause"], "quickRounds": QUICK_ROUNDS,
                "breaks": [[begin * 1000, end * 1000] for begin, end in config["session_breaks"]],
                "icons": self.installed is not None,
                "running": self.running, "start": config["session_start"] * 1000, "end": config["session_end"] * 1000,
                "headline": self.headline, "info": self.info,
            }

    def _changed(self, save=True):
        self.version += 1
        if save:
            save_config(self.folder, self.config)

    def update_layout(self, **values):
        """Fensterlage merken, ohne die Oberflaeche neu zu zeichnen."""
        with self.lock:
            if any(self.config[key] != value for key, value in values.items()):
                self.config.update(values)
                save_config(self.folder, self.config)

    def set_option(self, key, value):
        with self.lock:
            if key == "theme" and value in ("system", "light", "dark"):
                self.config["theme"] = value
            elif key == "zoom":
                self.config["zoom"] = round(min(ZOOM_MAX, max(ZOOM_MIN, float(value))), 1)
            elif key == "volume":
                self.config["volume"] = min(1.0, max(0.0, float(value)))
            elif key == "sounds":
                self.config["sounds"] = bool(value)
            elif key in ("strict", "pomodoro") and not self.running:
                self.config[key] = bool(value)
            elif key in ("focus", "pause") and not self.running:
                self.config[key] = round(min(FOCUS_MAX if key == "focus" else PAUSE_MAX, max(1, float(value))))
            else:
                return
            self._changed()

    # --- Listen ---

    def _items(self, kind):
        return self.config[kind]

    @staticmethod
    def _matches(kind, item, key):
        return key in item["exes"] if kind == "programs" else item["name"] == key

    def _lists_changed(self):
        if self.running:  # waehrend der Sperre neu Eingeschaltetes mitsperren
            self.blocker.extend(self._active_exes(), self._active_sites(), GRACE_SECONDS)
        else:  # Ergebnis der letzten Sperre ausblenden
            self.headline, self.info = "Bereit", ""
        self._changed()

    def toggle(self, kind, key, on):
        """Bei laufender Sperre lassen sich Eintraege nur noch ein-, nicht mehr ausschalten."""
        with self.lock:
            if self.running and not on:
                return
            for item in self._items(kind):
                if self._matches(kind, item, key):
                    item["on"] = bool(on)
            self._lists_changed()

    def set_all(self, kind, on):
        with self.lock:
            if self.running and not on:
                return
            for item in self._items(kind):
                item["on"] = bool(on)
            self._lists_changed()

    def remove(self, kind, key):
        with self.lock:
            if self.running:
                return
            items = self._items(kind)
            items[:] = [item for item in items if not self._matches(kind, item, key)]
            self._lists_changed()

    def add_program(self, name, exe):
        exe = core.normalize_exe(exe)
        if exe in core.PROTECTED:
            return "Dieses Programm lässt sich nicht sperren."
        with self.lock:
            existing = next((item for item in self.config["programs"] if exe in item["exes"]), None)
            if existing:
                existing["on"] = True
            else:
                self.config["programs"].append({"name": name, "exes": [exe], "on": True})
            self._lists_changed()
        return ""

    def add_sites(self, text):
        names = core.parse_sites(text)
        with self.lock:
            by_name = {item["name"]: item for item in self.config["sites"]}
            for name in names:
                if name in by_name:
                    by_name[name]["on"] = True
                else:
                    self.config["sites"].append({"name": name, "on": True})
            if names:
                self._lists_changed()

    # --- Programmsuche ---

    def load_installed(self):
        lines = core.start_menu_lines()
        self.paths = core.program_paths(lines)
        self.installed = core.parse_program_lines(lines)
        with self.lock:
            self._changed(save=False)

    def exe_path(self, key):
        """Pfad des ersten gefundenen Programms eines Listeneintrags (oder einer einzelnen exe), sonst ""."""
        with self.lock:
            exes = next((list(item["exes"]) for item in self.config["programs"] if key in item["exes"]), [key])
        return next((self.paths[exe] for exe in exes if exe in self.paths), "")

    def search(self, query):
        """Startmenue-Programme, laufende Programme mit Fenster und Eintraege der Liste."""
        query = query.strip()
        if not query:
            return {"results": [], "loading": False}
        index = list(self.installed or [])
        known = {exe for _, exe in index}
        index += [(exe[:-4], exe) for exe in sorted(core.windowed_processes() - known - core.SKIP_EXES)]
        found = core.search_programs(index, query)
        stem = os.path.basename(query.strip('"')).lower().removesuffix(".exe")
        with self.lock:
            programs = [(item["name"], list(item["exes"])) for item in self.config["programs"]]
        for name, exes in programs:  # bereits in der Liste: ebenfalls auffindbar, Auswahl schaltet sie ein
            hit = stem and (stem in name.lower() or any(exe.startswith(stem) for exe in exes))
            if hit and not set(exes) & {exe for _, exe in found}:
                found.insert(0, (name, exes[0]))
        results = [{"name": name, "exe": exe, "direct": False} for name, exe in found]
        exe = core.normalize_exe(query)
        taken = {exe for _, exes in programs for exe in exes} | {exe for _, exe in found} | core.PROTECTED
        if (query.lower().endswith(".exe") or not found) and exe not in taken | {".exe"}:
            results.append({"name": exe[:-4], "exe": exe, "direct": True})
        return {"results": results, "loading": self.installed is None}

    # --- Sperre ---

    def _active_exes(self):
        return [exe for item in self.config["programs"] if item["on"] for exe in item["exes"]
                if exe not in core.PROTECTED]

    def _active_sites(self):
        return [item["name"] for item in self.config["sites"] if item["on"]]

    def start(self, minutes, until=""):
        """Startet die Sperre; liefert eine Fehlermeldung oder ""."""
        with self.lock:
            if self.running:
                return ""
            if str(until).strip():
                duration = core.parse_until(str(until))
                if duration is None:
                    return "Bitte eine Uhrzeit wie 12:00 eingeben."
            else:
                try:
                    duration = float(str(minutes).replace(",", "."))
                except ValueError:
                    duration = 0
                if not 0 < duration <= 1440:
                    return "Bitte eine Dauer zwischen 1 und 1440 Minuten eingeben."
                self.config["minutes"] = int(duration) if duration == int(duration) else duration
            if not self._active_exes() and not self._active_sites():
                return "Bitte mindestens ein Programm oder eine Webseite einschalten."
            now = time.time()
            breaks = plan_breaks(duration, self.config["focus"], self.config["pause"]) if self.config["pomodoro"] else []
            self.config["session_start"] = now
            self.config["session_breaks"] = [[now + begin * 60, now + end * 60] for begin, end in breaks]
            self._begin(now + duration * 60, grace=GRACE_SECONDS)
            return ""

    def _begin(self, end_time, grace):
        self.config["session_end"] = end_time
        self.headline = "Sperre läuft"
        self.resting = self._current_break() is not None
        self._block(grace)

    def _block(self, grace):
        self.blocker = core.Blocker(self._active_exes(), self._active_sites(), grace=grace)
        if self.resting:
            self.info = "Programme und Webseiten sind in der Pause frei."
        else:
            self.info = "Laufende Programme werden in wenigen Sekunden geschlossen." if grace else ""
        self.info_until = time.monotonic() + grace
        self._changed()

    # --- Pausen und Toene ---

    def _current_break(self):
        now = time.time()
        return next((item for item in self.config["session_breaks"] if item[0] <= now < item[1]), None)

    def _switch_rest(self):
        self.resting = not self.resting
        self._block(GRACE_SECONDS)
        self._play("break" if self.resting else "resume")

    def skip_break(self):
        """Beendet die laufende Pause sofort. Der Rest der Pause entfaellt, die Sperre endet also um ihn frueher."""
        with self.lock:
            current = self._current_break() if self.running else None
            if not current:
                return
            # Den ganzen Plan vorziehen: Anzeige und Ring springen damit genau an das Ende der Pause
            rest = current[1] - time.time()
            self.config["session_start"] -= rest
            self.config["session_end"] -= rest
            self.config["session_breaks"] = [[begin - rest, end - rest] for begin, end in self.config["session_breaks"]]
            self.resting = True  # auch wenn der Pruefdurchlauf den Beginn der Pause noch nicht bemerkt hat
            self._switch_rest()

    def break_warning(self):
        """Ende der laufenden Pause, sobald es kurz bevorsteht und der Hinweis nicht weggeklickt ist, sonst None."""
        with self.lock:
            current = self._current_break() if self.running else None
            if not current or current[1] - time.time() > WARN_SECONDS or current[1] == self.dismissed:
                return None
            return current[1]

    def dismiss_warning(self):
        with self.lock:
            self.dismissed = self.break_warning() or self.dismissed

    def _play(self, kind):
        self.quiet_until = time.monotonic() + QUIET_SECONDS
        if self.config["sounds"]:
            self.sound(kind)

    def _play_blocked(self):
        """Startet sich ein Programm staendig neu, ist nur der erste Versuch zu hoeren."""
        if time.monotonic() >= self.quiet_until:
            self._play("blocked")
        else:
            self.quiet_until = time.monotonic() + QUIET_SECONDS

    def stop(self):
        """Vorzeitiges Beenden; bei einer strikten Sperre wirkungslos."""
        with self.lock:
            if self.running and not self.config["strict"]:
                self._finish("Sperre beendet")

    def _finish(self, text):
        self.blocker = None
        self.resting = False
        self.config["session_end"] = 0
        self.config["session_breaks"] = []
        self.headline = text
        self.info = ""
        self._changed()

    def tick(self):
        """Ein Pruefdurchlauf; liefert (fenster, titel) der gesperrten Seite oder None."""
        with self.lock:
            if not self.running:
                return None
            if time.time() >= self.config["session_end"]:
                self._finish("Sperre abgelaufen")
                self._play("done")
                return None
            if self.config["strict"]:
                self.on_strict()
            if self.resting != (self._current_break() is not None):
                self._switch_rest()
            if self.resting:
                return None
            had_page = self.blocker.blocked_page
            events = self.blocker.tick()
            # Ein neuer Titel derselben Seite zaehlt als Ereignis, soll aber nicht erneut toenen
            if any(event.endswith(" beendet") for event in events) or (self.blocker.blocked_page and not had_page):
                self._play_blocked()
            if self.info and time.monotonic() >= self.info_until:
                self.info = ""
                self._changed(save=False)
            return self.blocker.blocked_page

    def run(self, on_page, interval=0.4):
        """Endlosschleife fuer den Hintergrundthread; ein Fehler darf die Sperre nicht aufheben."""
        while True:
            try:
                on_page(self.tick())
            except Exception:
                logging.exception("Fehler im Pruefdurchlauf")
            time.sleep(interval)
