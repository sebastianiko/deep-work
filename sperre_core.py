"""Kernlogik von Deep Work: Prozesse beenden und gesperrte Seiten erkennen (nur Windows, ohne Adminrechte)."""
import ctypes
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from ctypes import wintypes

# Darf nie auf der Sperrliste landen: die eigene Oberflaeche, Desktop/Taskleiste und der Helfer des Waechters
PROTECTED = {"", "deepwork.exe", "msedgewebview2.exe", "explorer.exe", "cmd.exe"}
BROWSERS = {"firefox.exe", "chrome.exe", "msedge.exe", "brave.exe", "opera.exe", "vivaldi.exe"}

CREATE_NO_WINDOW = 0x08000000
TH32CS_SNAPPROCESS = 0x2
PROCESS_TERMINATE = 0x1
WM_CLOSE = 0x10
VK_CONTROL = 0x11
VK_W = 0x57
KEYEVENTF_KEYUP = 0x2
INVALID_HANDLE = ctypes.c_void_p(-1).value

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
u32 = ctypes.WinDLL("user32", use_last_error=True)


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
k32.OpenProcess.restype = wintypes.HANDLE
k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
k32.CloseHandle.argtypes = [wintypes.HANDLE]
u32.GetForegroundWindow.restype = wintypes.HWND
u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
u32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
u32.IsWindowVisible.argtypes = [wintypes.HWND]
u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
u32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
u32.IsWindow.argtypes = [wintypes.HWND]
u32.IsIconic.argtypes = [wintypes.HWND]
u32.SetForegroundWindow.argtypes = [wintypes.HWND]
u32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]


def list_processes():
    """Liefert [(pid, exe_name)] aller laufenden Prozesse."""
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == INVALID_HANDLE:
        return []
    result = []
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            result.append((entry.th32ProcessID, entry.szExeFile))
            ok = k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snap)
    return result


def terminate(pid):
    handle = k32.OpenProcess(PROCESS_TERMINATE, False, pid)
    if not handle:
        return False
    try:
        return bool(k32.TerminateProcess(handle, 1))
    finally:
        k32.CloseHandle(handle)


def _window_pid(hwnd):
    pid = wintypes.DWORD()
    u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def close_windows(pids):
    """Bittet die sichtbaren Fenster der Prozesse hoeflich, sich zu schliessen."""
    pids = set(pids)

    def callback(hwnd, _):
        if u32.IsWindowVisible(hwnd) and _window_pid(hwnd) in pids:
            u32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        return True

    u32.EnumWindows(WNDENUMPROC(callback), 0)


def window_title(hwnd):
    buf = ctypes.create_unicode_buffer(512)
    u32.GetWindowTextW(hwnd, buf, 512)
    return buf.value


def window_rect(hwnd):
    """Liefert (x, y, breite, hoehe) des Fensters."""
    rect = wintypes.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def window_usable(hwnd):
    return bool(u32.IsWindow(hwnd)) and not u32.IsIconic(hwnd)


def focus_window(hwnd):
    u32.SetForegroundWindow(hwnd)


def windowed_processes():
    """Exe-Namen aller Prozesse, die gerade ein sichtbares Fenster mit Titel haben."""
    pids = set()

    def callback(hwnd, _):
        if u32.IsWindowVisible(hwnd) and window_title(hwnd):
            pids.add(_window_pid(hwnd))
        return True

    u32.EnumWindows(WNDENUMPROC(callback), 0)
    return {name.lower() for pid, name in list_processes() if pid in pids}


SKIP_EXES = PROTECTED | {
    "update.exe", "powershell.exe", "pwsh.exe", "msiexec.exe", "rundll32.exe",
    "wscript.exe", "cscript.exe", "chrome_proxy.exe", "msedge_proxy.exe", "python.exe", "pythonw.exe",
    "py.exe", "pyw.exe", "control.exe", "mmc.exe", "applicationframehost.exe", "textinputhost.exe",
    "systemsettings.exe", "shellexperiencehost.exe", "searchhost.exe", "startmenuexperiencehost.exe",
}

_START_MENU_SCRIPT = r"""
[Console]::OutputEncoding = [Text.Encoding]::UTF8
# Store-Apps wie Teams: nur der Pfad (ohne Namen), fuer die Symbole. Verknuepfungen danach haben Vorrang.
Get-AppxPackage | Where-Object { $_.InstallLocation -and -not $_.IsFramework } | ForEach-Object {
  $dir = $_.InstallLocation
  try { $manifest = [xml](Get-Content -LiteralPath "$dir\AppxManifest.xml" -Raw -Encoding UTF8 -ErrorAction Stop) } catch { return }
  foreach ($app in $manifest.Package.Applications.Application) { if ($app.Executable) { "|$dir\$($app.Executable)" } }
}
$sh = New-Object -ComObject WScript.Shell
$dirs = "$env:ProgramData\Microsoft\Windows\Start Menu\Programs", "$env:AppData\Microsoft\Windows\Start Menu\Programs"
Get-ChildItem $dirs -Recurse -Filter *.lnk -ErrorAction SilentlyContinue | ForEach-Object {
  $t = $sh.CreateShortcut($_.FullName).TargetPath
  if ($t -like '*.exe') { "$($_.BaseName)|$t" }
}
"""


def parse_program_lines(lines):
    """Macht aus "Name|Pfad.exe"-Zeilen eine sortierte Liste [(name, exe)] ohne Duplikate."""
    programs = {}
    for line in lines:
        name, _, target = line.strip().partition("|")
        exe = normalize_exe(target)
        if not name or not exe or exe in SKIP_EXES or re.search(r"uninstall|deinstall", name + exe, re.I):
            continue
        if exe not in programs or len(name) < len(programs[exe]):
            programs[exe] = name
    return sorted(((name, exe) for exe, name in programs.items()), key=lambda item: item[0].lower())


def program_paths(lines):
    """exe-Name -> Pfad aus denselben Zeilen."""
    targets = [line.strip().partition("|")[2] for line in lines]
    return {normalize_exe(target): target for target in targets if target}


def start_menu_lines():
    """Liest "Name|Pfad.exe"-Zeilen aus dem Startmenue (dauert ein paar Sekunden)."""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", _START_MENU_SCRIPT],
            capture_output=True, timeout=90, creationflags=CREATE_NO_WINDOW,
        ).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return []
    return out.splitlines()


def search_programs(index, query, limit=8):
    """Sucht in [(name, exe)]; Treffer am Namensanfang zuerst."""
    q = query.strip().lower().removesuffix(".exe")
    if not q:
        return []
    starts, contains = [], []
    for name, exe in index:
        low, stem = name.lower(), exe.removesuffix(".exe")
        if low.startswith(q) or stem.startswith(q):
            starts.append((name, exe))
        elif q in low or q in stem:
            contains.append((name, exe))
    return (starts + contains)[:limit]


def foreground_window():
    """Liefert (hwnd, pid, titel) des aktiven Fensters.

    Eigene Fenster bleiben ohne Titel: Die Abfrage wartet auf deren Thread, und der wartet
    beim Schliessen womoeglich gerade auf diesen Durchlauf.
    """
    hwnd = u32.GetForegroundWindow()
    if not hwnd:
        return None, 0, ""
    pid = _window_pid(hwnd)
    return hwnd, pid, "" if pid == os.getpid() else window_title(hwnd)


def send_close_tab():
    u32.keybd_event(VK_CONTROL, 0, 0, 0)
    u32.keybd_event(VK_W, 0, 0, 0)
    u32.keybd_event(VK_W, 0, KEYEVENTF_KEYUP, 0)
    u32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)


def parse_list(text):
    """Zerlegt eine durch Komma/Semikolon/Zeilenumbruch getrennte Liste."""
    return [part.strip() for part in re.split(r"[,;\n]+", text or "") if part.strip()]


def normalize_site(text):
    """Kuerzt Links auf die Domain ("https://www.a.de/x" -> "a.de"); Stichwoerter bleiben."""
    word = text.strip().lower()
    if " " in word or "." not in word:
        return word
    host = re.split(r"[/?#:]", re.sub(r"^[a-z]+://", "", word))[0]
    if "." not in host and "://" not in word:  # kein Link, z. B. "c#.net"
        return word
    return host[4:] if host.startswith("www.") else host


def parse_sites(text):
    """Zerlegt eingefuegten Text in Webseiten; mehrere Links koennen durch
    Zeilenumbruch, Komma, Semikolon oder Leerzeichen getrennt sein."""
    # Pfade zuerst abschneiden, denn auch sie koennen Komma und Semikolon enthalten
    text = re.sub(r"([a-z]+://[^\s/,;]+)/(?:(?![,;](?:\s|$|www\.|[a-z]+://))\S)*", r"\1", text or "", flags=re.I)
    sites = []
    for part in parse_list(text):
        tokens = part.split()
        items = tokens if len(tokens) > 1 and all("." in token for token in tokens) else [part]
        for item in items:
            site = normalize_site(item)
            if site and site not in sites:
                sites.append(site)
    return sites


def normalize_exe(name):
    name = os.path.basename(name.strip().strip('"')).lower()
    if name and not name.endswith(".exe"):
        name += ".exe"
    return name


def build_needles(keywords):
    """Macht aus Stichwoertern/Domains Suchmuster fuer Fenstertitel.

    Browser zeigen im Titel den Seitentitel, nicht die URL. Aus "www.youtube.com"
    wird deshalb zusaetzlich "youtube" abgeleitet, aber nur als ganzes Wort:
    "bild.de" soll keine Seite ueber Bildung sperren.
    """
    needles = set()
    for keyword in keywords:
        word = keyword.strip().lower()
        if not word:
            continue
        host = normalize_site(word)
        if not host:
            continue
        labels = host.split(".")
        if len(labels) < 2 or " " in host:
            needles.add(re.escape(host))
            continue
        needles.add(rf"(?<![\w-]){re.escape(host)}")  # "x.com" ist nicht "netflix.com"
        if len(labels[-2]) >= 4:
            needles.add(rf"\b{re.escape(labels[-2])}\b")
    return needles


# Nur das letzte Vorkommen: "Opera - Wikipedia - Google Chrome" handelt wirklich von Opera
_BROWSER_NAME = re.compile(
    r"^(.*[-\u2013\u2014] |(?=[^-\u2013\u2014]*$))"
    r"(?:google chrome|mozilla firefox|microsoft\u200b? edge|brave|opera|vivaldi)(?: beta| dev| canary)?(?= [-\u2013\u2014(]| priva|$)")


def title_matches(title, needles):
    """Prueft den Seitentitel; der Name des Browsers zaehlt nicht mit ("maps.google.com" und "Google Chrome")."""
    title = _BROWSER_NAME.sub(r"\1", title.lower())
    return any(re.search(needle, title) for needle in needles)


class Blocker:
    def __init__(self, exes, keywords, grace=8.0):
        self.exes = {}  # exe -> Zeitpunkt, ab dem beendet statt nur um Schliessen gebeten wird
        self.needles = set()
        self.extend(exes, keywords, grace)
        self._asked = set()
        self.blocked_page = None  # (hwnd, titel) des Browserfensters mit gesperrter Seite

    def extend(self, exes, keywords, grace=8.0):
        """Sperrt weitere Programme und Webseiten mit; bereits gesperrte bekommen keinen Aufschub."""
        for exe in {normalize_exe(e) for e in exes} - PROTECTED:
            self.exes.setdefault(exe, time.monotonic() + grace)
        self.needles = self.needles | build_needles(keywords)

    def tick(self):
        """Ein Pruefdurchlauf. Liefert eine Liste lesbarer Ereignisse."""
        events = []
        procs = list_processes()
        own = os.getpid()
        now = time.monotonic()
        hits = [(pid, name, now < self.exes[name.lower()]) for pid, name in procs if name.lower() in self.exes and pid != own]
        new = {pid for pid, _, grace in hits if grace} - self._asked
        if new:
            close_windows(new)
            self._asked |= new
        killed = {name for pid, name, grace in hits if not grace and terminate(pid)}
        events += [f"{name} beendet" for name in sorted(killed)]

        previous = self.blocked_page
        self.blocked_page = self._find_blocked_page(procs) if self.needles else None
        if self.blocked_page and self.blocked_page != previous:
            events.append(f"Seite gesperrt: {self.blocked_page[1][:60]}")
        return events

    def _find_blocked_page(self, procs):
        names = {pid: name.lower() for pid, name in procs}
        hwnd, pid, title = foreground_window()
        if hwnd and names.get(pid) in BROWSERS:
            if title_matches(title, self.needles):
                return (hwnd, title)
        # Auch wenn ein anderes Fenster vorn ist, bleibt die Seite verdeckt,
        # solange das Browserfenster sie noch zeigt.
        if self.blocked_page:
            old = self.blocked_page[0]
            title = window_title(old)
            if window_usable(old) and title_matches(title, self.needles):
                return (old, title)
        return None


def parse_until(text, now=None):
    """Minuten bis zur Uhrzeit "12", "12:30" oder "12.30" (heute, sonst morgen); None bei ungueltiger Eingabe."""
    match = re.fullmatch(r"\s*(\d{1,2})(?:[:.](\d{2}))?\s*", text)
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2) or 0)
    if hour > 23 or minute > 59:
        return None
    now = now or datetime.datetime.now()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += datetime.timedelta(days=1)
    return (target.timestamp() - now.timestamp()) / 60  # beruecksichtigt die Zeitumstellung


# --- Waechter: haelt die App waehrend einer strikten Sperre am Leben ---

ERROR_ALREADY_EXISTS = 183
SYNCHRONIZE = 0x00100000

k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
k32.CreateMutexW.restype = wintypes.HANDLE
k32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
k32.OpenMutexW.restype = wintypes.HANDLE
k32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
k32.CreateEventW.restype = wintypes.HANDLE
k32.SetEvent.argtypes = [wintypes.HANDLE]
k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
k32.WaitForSingleObject.restype = wintypes.DWORD
u32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]


def mutex_names(data_dir=None):
    """Namen der Kennzeichen (App, Waechter), an denen sich beide Prozesse gegenseitig erkennen.

    Der Installer (installer.iss) prueft die Namen ohne Zusatz; ein eigener
    Datenordner (Tests) bekommt eigene Namen.
    """
    suffix = ""
    if data_dir:
        suffix = "." + hashlib.md5(os.path.normcase(os.path.abspath(data_dir)).encode()).hexdigest()[:10]
    return f"DeepWork.App{suffix}", f"DeepWork.Watch{suffix}"


def acquire_mutex(name):
    """Belegt das Kennzeichen bis zum Prozessende; None, wenn es schon ein anderer Prozess haelt."""
    ctypes.set_last_error(0)
    handle = k32.CreateMutexW(None, False, name)
    if handle and ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        k32.CloseHandle(handle)
        return None
    return handle or None


def mutex_exists(name):
    handle = k32.OpenMutexW(SYNCHRONIZE, False, name)
    if handle:
        k32.CloseHandle(handle)
    return bool(handle)


def launch_command(*args):
    """Befehl, der diese App (als .exe oder als Skript) erneut startet."""
    if getattr(sys, "frozen", False):
        return [sys.executable, *args]
    return [sys.executable, os.path.abspath(sys.argv[0]), *args]


def spawn_detached(command):
    """Startet ueber einen Zwischenprozess, damit "Prozessstruktur beenden" den neuen Prozess nicht mitnimmt."""
    subprocess.Popen(["cmd", "/c", "start", "", *command], creationflags=CREATE_NO_WINDOW, close_fds=True)


def request_show(app_mutex):
    """Bittet die bereits laufende Instanz, ihr Fenster nach vorn zu holen."""
    handle = k32.CreateEventW(None, False, False, app_mutex + ".Show")
    if handle:
        u32.AllowSetForegroundWindow(0xFFFFFFFF)
        k32.SetEvent(handle)
        k32.CloseHandle(handle)


def wait_for_show_requests(app_mutex, callback):
    """Ruft callback bei jedem weiteren Startversuch auf (laeuft endlos, fuer einen Hintergrundthread)."""
    handle = k32.CreateEventW(None, False, False, app_mutex + ".Show")
    while handle and k32.WaitForSingleObject(handle, 0xFFFFFFFF) == 0:
        callback()


def strict_session_active(config_path):
    try:
        with open(config_path, encoding="utf-8") as fh:
            config = json.load(fh)
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True  # Datei wird gerade geschrieben
    return bool(config.get("strict")) and config.get("session_end", 0) > time.time()


def run_watchdog(is_active, app_alive, start_app, interval=0.5, cooldown=3.0, sleep=time.sleep):
    """Startet die App neu, sobald sie waehrend einer strikten Sperre verschwindet."""
    last_start = None
    while is_active():
        if not app_alive() and (last_start is None or time.monotonic() - last_start >= cooldown):
            start_app()
            last_start = time.monotonic()
        sleep(interval)
