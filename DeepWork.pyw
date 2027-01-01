"""Deep Work - sperrt Programme und Webseiten fuer eine festgelegte Zeit (Einstieg und Fenster)."""

import base64
import ctypes
import json
import logging
import logging.handlers
import os
import re
import sys
import threading
import time
import winreg
from ctypes import wintypes

import sperre_core as core
from daten import CONFIG_NAME, data_dir, import_legacy, legacy_dirs
from steuerung import Steuerung
from symbole import forget_site, site_icon
from toene import play

APP_ID = "DeepWork.App"  # AppUserModelID; steht genauso in installer.iss
DATA_DIR = data_dir()
CACHE_DIR = os.environ.get("DEEPWORK_DIR") or os.path.join(os.environ["LOCALAPPDATA"], "DeepWork")
LOGO_DIR = os.path.join(CACHE_DIR, "logos")
SOUND_DIR = os.path.join(CACHE_DIR, "toene")
RESOURCE_DIR = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
APP_MUTEX, WATCH_MUTEX = core.mutex_names(os.environ.get("DEEPWORK_DIR"))
COLORS = {
    True: "#10151f",
    False: "#eef1f6",
}  # Hintergrund dunkel/hell, wie in ui/index.html
MIN_SIZE = (400, 480)

u32 = core.u32
dwm = ctypes.WinDLL("dwmapi")


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [
        ("length", wintypes.UINT),
        ("flags", wintypes.UINT),
        ("showCmd", wintypes.UINT),
        ("ptMinPosition", wintypes.POINT),
        ("ptMaxPosition", wintypes.POINT),
        ("rcNormalPosition", wintypes.RECT),
    ]


u32.GetWindowPlacement.argtypes = [wintypes.HWND, ctypes.POINTER(WINDOWPLACEMENT)]
u32.MonitorFromRect.argtypes = [ctypes.POINTER(wintypes.RECT), wintypes.DWORD]
u32.MonitorFromRect.restype = wintypes.HANDLE
u32.SetWindowPos.argtypes = [
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
u32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
u32.GetWindow.restype = wintypes.HWND
u32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
u32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
dwm.DwmSetWindowAttribute.argtypes = [
    wintypes.HWND,
    wintypes.DWORD,
    ctypes.c_void_p,
    wintypes.DWORD,
]

SW_SHOWNORMAL, SW_SHOWMAXIMIZED, SW_MINIMIZE, SW_RESTORE = 1, 3, 6, 9
GWL_EXSTYLE, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = -20, 0x80, 0x40000
WS_EX_TOPMOST, GW_HWNDPREV = 0x8, 3
HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
SWP_NOSIZE, SWP_NOZORDER, SWP_NOACTIVATE = 0x1, 0x4, 0x10
SPI_GETWORKAREA = 0x30
NOTICE_SIZE, NOTICE_MARGIN = (380, 132), 16  # Hinweis vor Pausenende, bei 100 % Skalierung
PARKED = (-32000, -32000)  # Lage des Sperrbildschirms, solange er nicht gebraucht wird
SM_SHUTTINGDOWN = 0x2000


def system_dark():
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def shutting_down():
    return bool(u32.GetSystemMetrics(SM_SHUTTINGDOWN))


def read_ui(name):
    with open(os.path.join(RESOURCE_DIR, "ui", name), encoding="utf-8") as fh:
        return fh.read()


def app_version():
    with open(os.path.join(RESOURCE_DIR, "version_info.txt"), encoding="utf-8") as fh:
        return re.search(r"'ProductVersion', '([\d.]+)'", fh.read()).group(1)


def exe_icon(path):
    """Symbol eines Programms als Data-URL, sonst ""."""
    if not os.path.isfile(path):
        return ""
    try:
        from System.Drawing import Icon
        from System.Drawing.Imaging import ImageFormat
        from System.IO import MemoryStream

        stream = MemoryStream()
        Icon.ExtractAssociatedIcon(path).ToBitmap().Save(stream, ImageFormat.Png)
        return "data:image/png;base64," + base64.b64encode(bytes(stream.ToArray())).decode()
    except Exception:
        logging.exception("Symbol nicht lesbar: %s", path)
        return ""


class HauptApi:
    """Aus JavaScript aufrufbar. Attribute mit _ bleiben fuer die Oberflaeche unsichtbar."""

    def __init__(self, app):
        self._app = app
        self._steuerung = app.steuerung

    def toggle(self, kind, key, on):
        self._steuerung.toggle(kind, key, on)

    def set_all(self, kind, on):
        self._steuerung.set_all(kind, on)

    def remove(self, kind, key):
        self._steuerung.remove(kind, key)
        if kind == "sites" and not self._steuerung.running:
            forget_site(key, LOGO_DIR)

    def add_program(self, name, exe):
        return self._steuerung.add_program(name, exe)

    def add_sites(self, text):
        self._steuerung.add_sites(text)

    def search(self, query):
        return self._steuerung.search(query)

    def icon(self, kind, key):
        if kind == "sites":
            icon = site_icon(key, LOGO_DIR)
            if all(site["key"] != key for site in self._steuerung.state()["sites"]):
                forget_site(key, LOGO_DIR)  # waehrend des Ladens entfernt
            return icon
        return exe_icon(self._steuerung.exe_path(key))

    def set_option(self, key, value):
        self._steuerung.set_option(key, value)

    def start(self, minutes, until):
        return self._steuerung.start(minutes, until)

    def skip_break(self):
        self._steuerung.skip_break()

    def stop(self):
        self._steuerung.stop()

    def stop_and_quit(self):
        self._steuerung.stop()
        if not self._steuerung.running:
            self._app.window.destroy()


class OverlayApi:
    def __init__(self, app):
        self._app = app

    def close_tab(self):
        self._app.close_blocked_tab()

    def dismiss(self):
        self._app.steuerung.dismiss_warning()
        self._app.wake.set()


class App:
    def __init__(self, webview):
        self.webview = webview
        self.watch_started = 0
        self.page = None  # (fenster, titel) der gesperrten Seite
        self.wake = threading.Event()
        self.quitting = False
        self.ask_quit = False
        self.steuerung = Steuerung(
            DATA_DIR,
            on_strict=self.ensure_watchdog,
            sound=lambda kind: play(kind, SOUND_DIR),
        )
        self.window = webview.create_window(
            "Deep Work",
            html=read_ui("index.html").replace("{{version}}", app_version()),
            js_api=HauptApi(self),
            width=520,
            height=860,
            min_size=MIN_SIZE,
            background_color=COLORS[self.dark()],
        )
        self.overlay = webview.create_window(
            "Deep Work – Seite gesperrt",
            html=read_ui("overlay.html"),
            js_api=OverlayApi(self),
            x=PARKED[0],
            y=PARKED[1],
            frameless=True,
            easy_drag=False,
            on_top=True,
            focus=False,
            shadow=False,
            background_color="#10151f",
        )
        self.window.events.before_show += self.on_before_show
        self.window.events.closing += self.on_closing
        self.window.events.closed += self.on_closed
        self.overlay.events.before_show += self.on_overlay_before_show
        self.overlay.events.closing += lambda: self.quitting or shutting_down()

    def dark(self):
        theme = self.steuerung.config["theme"]
        return system_dark() if theme == "system" else theme == "dark"

    @staticmethod
    def hwnd(window):
        return window.native.Handle.ToInt32()

    # --- Fenster ---

    def on_before_show(self):
        """Stellt Lage und Groesse vom letzten Mal wieder her, sofern der Monitor noch da ist."""
        saved = self.steuerung.config["window"]
        hwnd = self.hwnd(self.window)
        self.style_title_bar()
        if not saved:
            return
        x, y, width, height = saved
        rect = wintypes.RECT(
            x, y, x + max(width, MIN_SIZE[0]), y + max(height, MIN_SIZE[1])
        )
        if u32.MonitorFromRect(ctypes.byref(rect), 0):
            from System.Windows.Forms import FormStartPosition, FormWindowState

            form = self.window.native
            form.StartPosition = FormStartPosition.Manual
            u32.SetWindowPos(
                hwnd, None, x, y, rect.right - x, rect.bottom - y, SWP_NOACTIVATE
            )
            if self.steuerung.config["maximized"]:
                form.WindowState = FormWindowState.Maximized

    def on_overlay_before_show(self):
        """Der Sperrbildschirm soll weder in der Taskleiste noch bei Alt+Tab auftauchen."""
        hwnd = self.hwnd(self.overlay)
        style = u32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        u32.SetWindowLongW(
            hwnd, GWL_EXSTYLE, (style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
        )

    def style_title_bar(self):
        """Titelleiste in der Farbe des Hintergrunds, damit alles wie aus einem Guss wirkt."""
        dark = self.dark()
        color = int(
            COLORS[dark][5:7] + COLORS[dark][3:5] + COLORS[dark][1:3], 16
        )  # BGR
        for attribute, value in ((20, int(dark)), (35, color)):
            value = ctypes.c_int(value)
            dwm.DwmSetWindowAttribute(
                self.hwnd(self.window), attribute, ctypes.byref(value), 4
            )

    def save_placement(self):
        place = WINDOWPLACEMENT(length=ctypes.sizeof(WINDOWPLACEMENT))
        hwnd = self.hwnd(self.window)
        if not u32.GetWindowPlacement(hwnd, ctypes.byref(place)):
            return
        if (
            place.showCmd == SW_SHOWNORMAL
        ):  # tatsaechliche Lage; rcNormalPosition zaehlt ab der Arbeitsflaeche
            self.steuerung.update_layout(
                window=list(core.window_rect(hwnd)), maximized=False
            )
        elif place.showCmd == SW_SHOWMAXIMIZED:
            rect = place.rcNormalPosition
            self.steuerung.update_layout(
                window=[
                    rect.left,
                    rect.top,
                    rect.right - rect.left,
                    rect.bottom - rect.top,
                ],
                maximized=True,
            )

    def on_closing(self):
        """Laeuft im Fensterthread: hier nichts aufrufen, das auf die Oberflaeche wartet."""
        self.save_placement()
        if self.steuerung.running and not shutting_down():
            if self.steuerung.strict_running:
                u32.ShowWindow(self.hwnd(self.window), SW_MINIMIZE)
            else:
                self.ask_quit = True
                self.wake.set()
            return False
        self.quitting = True
        return True

    def on_closed(self):
        self.overlay.destroy()

    def bring_to_front(self):
        self.window.events.shown.wait()
        hwnd = self.hwnd(self.window)
        if u32.IsIconic(hwnd):
            u32.ShowWindow(hwnd, SW_RESTORE)
        u32.SetForegroundWindow(hwnd)

    # --- Sperrbildschirm ---

    def on_page(self, page):
        if page != self.page:
            self.page = page
            self.wake.set()

    def hide_overlay(self):
        """Parkt den Sperrbildschirm ausserhalb aller Monitore.

        Wirklich verstecken geht nicht: Die Webansicht hielte sich dann auch nach dem
        Einblenden fuer unsichtbar und zeichnete nur eine leere Flaeche.
        """
        flags = SWP_NOACTIVATE | SWP_NOSIZE
        u32.SetWindowPos(self.hwnd(self.overlay), HWND_NOTOPMOST, *PARKED, 0, 0, flags)

    def show_notice(self, end):
        """Kleiner Hinweis unten rechts, dass die Pause gleich endet; nimmt den Fokus nicht weg."""
        self.overlay.run_js(f"notice({end * 1000})")
        area = wintypes.RECT()
        u32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(area), 0)
        scale = u32.GetDpiForSystem() / 96
        width, height = (round(value * scale) for value in NOTICE_SIZE)
        margin = round(NOTICE_MARGIN * scale)
        u32.SetWindowPos(
            self.hwnd(self.overlay),
            HWND_TOPMOST,
            area.right - width - margin,
            area.bottom - height - margin,
            width,
            height,
            SWP_NOACTIVATE,
        )

    def update_overlay(self, shown):
        """Zeigt gesperrte Seite oder Pausenhinweis; liefert, was jetzt zu sehen ist."""
        page = self.page
        warning = None if page else self.steuerung.break_warning()
        if warning:
            if warning != shown:
                self.show_notice(warning)
            return warning
        if not page:
            if shown:
                self.hide_overlay()
            return None
        if page != shown:
            config = self.steuerung.config
            begin, end = config["session_start"] * 1000, config["session_end"] * 1000
            breaks = self.steuerung.state()["breaks"]
            self.overlay.run_js(
                f"show({json.dumps(page[1])}, {begin}, {end}, {json.dumps(breaks)})"
            )
        overlay, browser = self.hwnd(self.overlay), page[0]
        flags = SWP_NOACTIVATE
        if u32.GetForegroundWindow() == browser:
            after = HWND_TOPMOST
        else:  # direkt ueber den Browser, damit andere Programme davor liegen koennen
            after = u32.GetWindow(browser, GW_HWNDPREV)
            if after == overlay:
                after, flags = None, flags | SWP_NOZORDER
            elif not after or u32.GetWindowLongW(after, GWL_EXSTYLE) & WS_EX_TOPMOST:
                after = HWND_NOTOPMOST
        u32.SetWindowPos(overlay, after, *core.window_rect(browser), flags)
        return page

    def close_blocked_tab(self):
        """Schickt Strg+W nur dann, wenn wirklich der Browser mit der gesperrten Seite vorn ist."""
        page = self.page
        if not page:
            return
        core.focus_window(page[0])
        time.sleep(0.15)
        if (
            core.foreground_window()[0] == page[0]
            and core.window_title(page[0]) == page[1]
        ):
            core.send_close_tab()

    # --- Hintergrund ---

    def ensure_watchdog(self):
        """Sorgt dafuer, dass der Waechter laeuft, der diese App nach einem Abschuss neu startet."""
        if (
            not core.mutex_exists(WATCH_MUTEX)
            and time.monotonic() - self.watch_started > 3
        ):
            self.watch_started = time.monotonic()
            core.spawn_detached(core.launch_command("--watch"))

    def update_window(self):
        """Traegt Aenderungen an Zustand und Sperrbildschirm in die Oberflaeche."""
        self.window.events.loaded.wait()
        self.overlay.events.loaded.wait()
        if u32.GetForegroundWindow() == self.hwnd(self.overlay):  # beim Start nach vorn geraten
            u32.SetForegroundWindow(self.hwnd(self.window))
        version, shown = None, None
        while not self.quitting:
            try:
                if self.steuerung.version != version:
                    state = self.steuerung.state()
                    self.window.run_js(f"apply({json.dumps(state)})")
                    version = state["version"]
                shown = self.update_overlay(shown)
                if self.ask_quit:
                    self.ask_quit = False
                    self.bring_to_front()
                    self.window.run_js("askStop(true)")
                self.style_title_bar()
            except Exception:
                if not self.quitting:
                    logging.exception("Oberflaeche konnte nicht aktualisiert werden")
                time.sleep(0.5)
            self.wake.wait(0.15)
            self.wake.clear()

    def run(self):
        def background():
            for target, args in (
                (self.steuerung.run, (self.on_page,)),
                (self.steuerung.load_installed, ()),
                (self.update_window, ()),
                (core.wait_for_show_requests, (APP_MUTEX, self.bring_to_front)),
            ):
                threading.Thread(target=target, args=args, daemon=True).start()

        self.webview.start(
            background,
            gui="edgechromium",
            private_mode=False,
            storage_path=os.path.join(CACHE_DIR, "webview"),
            icon=os.path.join(RESOURCE_DIR, "icon.ico"),
        )


def setup_logging():
    os.makedirs(DATA_DIR, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        os.path.join(DATA_DIR, "deepwork.log"),
        maxBytes=200_000,
        backupCount=1,
        encoding="utf-8",
        delay=True,
    )
    logging.basicConfig(
        level=logging.INFO,
        handlers=[handler],
        format="%(asctime)s %(levelname)s %(message)s",
    )


def main():
    if "--watch" in sys.argv[1:]:
        if core.acquire_mutex(WATCH_MUTEX):
            path = os.path.join(DATA_DIR, CONFIG_NAME)
            core.run_watchdog(
                lambda: core.strict_session_active(path),
                lambda: core.mutex_exists(APP_MUTEX),
                lambda: core.spawn_detached(core.launch_command()),
            )
        return
    if not core.acquire_mutex(APP_MUTEX):  # laeuft schon: vorhandenes Fenster zeigen
        core.request_show(APP_MUTEX)
        return
    setup_logging()
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
        ctypes.c_wchar_p(APP_ID)
    )
    try:
        if not os.environ.get("DEEPWORK_DIR"):
            import_legacy(DATA_DIR, legacy_dirs())
        import webview  # erst hier: der Waechter braucht keine Oberflaeche

        App(webview).run()
    except Exception as error:
        logging.exception("Start fehlgeschlagen")
        u32.MessageBoxW(
            None,
            f"Deep Work konnte nicht starten:\n{error}\n\nDetails: {DATA_DIR}\\deepwork.log",
            "Deep Work",
            0x10,
        )


if __name__ == "__main__":
    main()
