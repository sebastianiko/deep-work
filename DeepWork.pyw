"""Deep Work - sperrt Programme und Webseiten fuer eine festgelegte Zeit."""
import ctypes
import json
import os
import sys
import threading
import time
import tkinter as tk
import winsound
from tkinter import font as tkfont
from tkinter import messagebox, ttk

from sperre_core import (SKIP_EXES, Blocker, acquire_mutex, build_needles, focus_window, installed_programs,
                         launch_command, mutex_exists, mutex_names, normalize_exe, parse_list, parse_sites,
                         parse_until, run_watchdog, search_programs, send_close_tab, show_window, spawn_detached,
                         strict_session_active, window_rect, windowed_processes)

FROZEN = getattr(sys, "frozen", False)
APP_DIR = os.environ.get("DEEPWORK_DIR") or os.path.dirname(
    sys.executable if FROZEN else os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
ICON_PATH = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "icon.ico")
APP_MUTEX, WATCH_MUTEX = mutex_names(APP_DIR)
QUICK_MINUTES = (15, 25, 45, 90)

DEFAULT_PROGRAMS = [
    {"name": "Teams", "exes": ["ms-teams.exe", "teams.exe"], "on": True},
    {"name": "Outlook", "exes": ["outlook.exe", "olk.exe"], "on": True},
    {"name": "Firefox", "exes": ["firefox.exe"], "on": False},
]


BG = "#12151c"
CARD = "#1b1f2a"
RAISED = "#262b3a"
HOVER = "#2f3547"
GRIP = "#525b73"
BORDER = "#2c3242"
TEXT = "#e6e9ef"
MUTED = "#8b93a7"
ACCENT = "#fca311"
ACCENT_HOVER = "#ffb733"
ACCENT_DIM = "#8a6a2a"
FONT = "SperreBase"
FONTS = {
    "SperreBase": ("Segoe UI", 10),
    "SperreBold": ("Segoe UI Semibold", 10),
    "SperreLarge": ("Segoe UI", 12),
    "SperreTitle": ("Segoe UI Semibold", 12),
    "SperreStatus": ("Segoe UI Semibold", 24),
}
ZOOM_MIN, ZOOM_MAX = 0.7, 2.0


def apply_theme(root, zoom=1.0):
    """Setzt Farben, Schriften und Abstaende; erneut aufrufbar, um den Zoom zu aendern."""
    def px(*values):
        return tuple(round(value * zoom) for value in values)

    if not hasattr(root, "sperre_fonts"):
        root.sperre_fonts = {name: tkfont.Font(root=root, name=name, family=family, size=size)
                             for name, (family, size) in FONTS.items()}
    for name, (_, size) in FONTS.items():
        root.sperre_fonts[name].configure(size=round(size * zoom))
    root.configure(bg=BG)
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=BG, foreground=TEXT, font=FONT, bordercolor=BORDER,
                    lightcolor=BORDER, darkcolor=BORDER, focuscolor=BG)
    style.configure("Muted.TLabel", foreground=MUTED)
    style.configure("Title.TLabel", font="SperreTitle")
    style.configure("Status.TLabel", font="SperreStatus")
    style.configure("TButton", background=RAISED, foreground=TEXT, borderwidth=0, padding=px(14, 7), relief="flat")
    style.map("TButton", background=[("disabled", CARD), ("active", HOVER)], foreground=[("disabled", "#555c6e")])
    style.configure("Small.TButton", padding=px(10, 3), foreground=MUTED)
    style.configure("Accent.TButton", background=ACCENT, foreground=BG, font="SperreBold", padding=px(22, 8))
    style.map("Accent.TButton", background=[("disabled", CARD), ("active", ACCENT_HOVER)],
              foreground=[("disabled", "#555c6e")])
    for name in ("TEntry", "TSpinbox"):
        style.configure(name, fieldbackground=CARD, foreground=TEXT, insertcolor=TEXT, padding=px(6),
                        background=RAISED, arrowcolor=TEXT, selectbackground=ACCENT, selectforeground=BG)
        style.map(name, bordercolor=[("focus", ACCENT)], lightcolor=[("focus", ACCENT)], darkcolor=[("focus", ACCENT)],
                  fieldbackground=[("disabled", BG)], foreground=[("disabled", MUTED)])
    style.configure("TCheckbutton", indicatorbackground=RAISED, indicatorforeground=BG, indicatormargin=(0, 0, 8, 0), indicatorsize=px(11)[0],
                    upperbordercolor=BORDER, lowerbordercolor=BORDER)
    style.map("TCheckbutton", indicatorbackground=[("selected", ACCENT)], background=[("active", BG)],
              foreground=[("disabled", MUTED)])
    style.configure("Vertical.TScrollbar", background=RAISED, troughcolor=CARD, arrowcolor=MUTED, borderwidth=0,
                    bordercolor=CARD, lightcolor=RAISED, darkcolor=RAISED, gripcount=0)
    style.map("Vertical.TScrollbar", background=[("disabled", CARD), ("active", HOVER)],
              arrowcolor=[("disabled", CARD)])


def dark_title_bar(root):
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
    except (AttributeError, OSError):
        pass


def unique(items):
    return list(dict.fromkeys(items))


def migrate(raw):
    """Wandelt das alte Format (Voreinstellungen, Textfelder, Verlauf) in Haekchen-Listen um."""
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


def load_config():
    raw = {}
    try:
        with open(CONFIG_PATH, encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        pass
    config = {"programs": [], "sites": [], "minutes": 25, "strict": False, "session_end": 0, "geometry": "",
              "list_heights": [120, 120], "zoom": 1.0}
    lists = raw if "programs" in raw else migrate(raw)
    for key in config:
        if key in lists:
            config[key] = lists[key]
        elif key in raw:
            config[key] = raw[key]
    return config


def save_config(config):
    """Schreibt erst in eine Zwischendatei, damit ein Abbruch die Einstellungen nicht zerstoert."""
    temp = CONFIG_PATH + ".tmp"
    with open(temp, "w", encoding="utf-8") as fh:
        json.dump(config, fh, indent=2, ensure_ascii=False)
    for _ in range(20):
        try:
            os.replace(temp, CONFIG_PATH)
            return
        except PermissionError:  # der Waechter liest die Datei gerade
            time.sleep(0.02)


def play_done_sound():
    """Signalton beim Ablauf der Sperre; blockiert die Oberflaeche nicht."""
    path = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Media", "Alarm03.wav")
    flags = winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT
    try:
        if not os.path.exists(path):
            raise RuntimeError
        winsound.PlaySound(path, flags)
    except RuntimeError:
        winsound.MessageBeep(winsound.MB_ICONASTERISK)


def format_time(seconds):
    secs = int(seconds) + 1
    hours, rest = divmod(secs, 3600)
    return f"{hours:d}:{rest // 60:02d}:{rest % 60:02d}"


class Overlay:
    """Sperrbildschirm, der sich ueber das Browserfenster mit der gesperrten Seite legt."""

    BG = "#14213d"

    def __init__(self, root):
        self.hwnd = None
        self.win = tk.Toplevel(root, bg=self.BG)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        box = tk.Frame(self.win, bg=self.BG)
        box.place(relx=0.5, rely=0.5, anchor="center")
        tk.Label(box, text="Diese Seite ist gesperrt", bg=self.BG, fg="white",
                 font=("Segoe UI", 26, "bold")).pack()
        self.page = tk.Label(box, text="", bg=self.BG, fg="#aab4c8", font=("Segoe UI", 11))
        self.page.pack(pady=(6, 24))
        tk.Label(box, text="Wieder freigegeben in", bg=self.BG, fg="#aab4c8", font=("Segoe UI", 13)).pack()
        self.timer = tk.Label(box, text="", bg=self.BG, fg="#fca311", font=("Consolas", 54, "bold"))
        self.timer.pack()
        tk.Button(box, text="Tab schließen", command=self.close_tab, font=("Segoe UI", 11),
                  relief="flat", bg="#fca311", activebackground="#ffb733", padx=16, pady=6).pack(pady=(24, 0))

    def show(self, hwnd, title, remaining):
        self.hwnd = hwnd
        x, y, width, height = window_rect(hwnd)
        self.win.geometry(f"{width}x{height}{x:+d}{y:+d}")
        self.page.config(text=title[:90])
        self.timer.config(text=format_time(remaining))
        self.win.deiconify()
        self.win.lift()

    def hide(self):
        self.hwnd = None
        self.win.withdraw()

    def close_tab(self):
        if self.hwnd:
            focus_window(self.hwnd)
            self.win.after(150, send_close_tab)


class CheckList(ttk.Frame):
    """Scrollbare Liste mit einem Haekchen pro Eintrag ({"name", "on", ...})."""

    MIN_HEIGHT = 40
    zoom = 1.0

    def __init__(self, parent, items, on_change, label=lambda item: item["name"], height=120, on_resize=None):
        super().__init__(parent)
        self.items = items
        self.on_change = on_change
        self.on_resize = on_resize
        self.label = label
        self.locked = False
        self.drag = None
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self.canvas = tk.Canvas(self, height=height, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(self, command=self.canvas.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.canvas.config(yscrollcommand=scroll.set)
        self.inner = tk.Frame(self.canvas, bg=CARD)
        window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda _: self.canvas.config(scrollregion=self.canvas.bbox("all")))
        self.width = 0

        def fit_width(event):
            if event.width != self.width:  # nicht bei jeder Hoehenaenderung neu layouten
                self.width = event.width
                self.canvas.itemconfig(window, width=event.width)

        self.canvas.bind("<Configure>", fit_width)
        self.bind("<Enter>", lambda _: self.canvas.bind_all("<MouseWheel>", self.on_wheel))
        self.bind("<Leave>", lambda _: self.canvas.unbind_all("<MouseWheel>"))
        grip = tk.Frame(self, height=12, bg=BG, cursor="sb_v_double_arrow")
        grip.grid(row=1, column=0, columnspan=2, sticky="we")
        bar = tk.Frame(grip, width=56, height=4, bg=GRIP)
        bar.place(relx=0.5, rely=0.5, anchor="center")
        for widget in (grip, bar):
            widget.bind("<Enter>", lambda _: bar.config(bg=ACCENT))
            widget.bind("<Leave>", lambda _: self.drag or bar.config(bg=GRIP))
            widget.bind("<ButtonPress-1>", self.start_drag)
            widget.bind("<B1-Motion>", self.do_drag)
            widget.bind("<ButtonRelease-1>", lambda _: self.end_drag(bar))
        links = ttk.Frame(self)
        links.grid(row=2, column=0, columnspan=2, sticky="w")
        self.all_btn = ttk.Button(links, text="Alle", style="Small.TButton", command=lambda: self.set_all(True))
        self.all_btn.grid(row=0, column=0)
        self.none_btn = ttk.Button(links, text="Keine", style="Small.TButton", command=lambda: self.set_all(False))
        self.none_btn.grid(row=0, column=1, padx=6)
        self.render()

    def height(self):
        return int(self.canvas["height"])

    def start_drag(self, event):
        top = self.winfo_toplevel()
        self.drag = (event.y_root, self.height(), self.canvas.winfo_height(), top.winfo_width(), top.winfo_height())
        self.drag_y = event.y_root
        self.drag_pending = False

    def do_drag(self, event):
        """Merkt sich nur die Mausposition; gezeichnet wird einmal, sobald alle Mausereignisse abgearbeitet sind."""
        if not self.drag:
            return
        self.drag_y = event.y_root
        if not self.drag_pending:
            self.drag_pending = True
            self.after_idle(self.apply_drag)

    def apply_drag(self):
        """Zieht die Box groesser/kleiner; das Fenster waechst mit, damit der Griff der Maus folgt."""
        self.drag_pending = False
        if not self.drag:
            return
        y0, wanted, actual, win_width, win_height = self.drag
        top = self.winfo_toplevel()
        delta = max(self.drag_y - y0, self.MIN_HEIGHT - actual)
        room = max(0, top.winfo_screenheight() - 90 - win_height)  # Fenster nicht ueber den Bildschirm hinaus
        self.canvas.config(height=wanted + delta)
        if top.state() == "normal":
            top.geometry(f"{win_width}x{win_height + min(delta, room)}")
        top.update_idletasks()

    def end_drag(self, bar):
        if self.drag_pending:
            self.apply_drag()
        self.drag = None
        bar.config(bg=GRIP)
        if self.on_resize:
            self.on_resize()

    def on_wheel(self, event):
        if self.inner.winfo_height() > self.canvas.winfo_height():
            self.canvas.yview_scroll(-event.delta // 120, "units")

    def render(self, locked=None):
        """Bei laufender Sperre (locked) lassen sich Eintraege nur noch anhaken, nicht mehr loesen."""
        if locked is not None:
            self.locked = locked
        for widget in self.inner.winfo_children():
            widget.destroy()
        self.inner.columnconfigure(0, weight=1)
        for index, item in enumerate(self.items):
            self.render_row(index, item)
        if not self.items:
            tk.Label(self.inner, text="Noch keine Einträge", fg=MUTED, bg=CARD, font=FONT).grid(sticky="w", padx=10, pady=8)
        self.none_btn.config(state="disabled" if self.locked else "normal")

    def render_row(self, index, item):
        fixed = self.locked and item["on"]
        row = tk.Frame(self.inner, bg=CARD)
        row.grid(row=index, column=0, sticky="we")
        row.columnconfigure(1, weight=1)
        box_color = (ACCENT_DIM if fixed else ACCENT) if item["on"] else RAISED
        z = self.zoom
        box = tk.Canvas(row, width=round(16 * z), height=round(16 * z), bg=box_color, highlightthickness=0)
        if item["on"]:
            box.create_line(3 * z, 8 * z, 7 * z, 12 * z, 13 * z, 4 * z, fill=BG, width=max(2, round(2 * z)))
        box.grid(row=0, column=0, padx=(10, 10), pady=round(5 * z))
        name = tk.Label(row, text=self.label(item), anchor="w", bg=CARD, fg=MUTED if fixed else TEXT, font=FONT)
        name.grid(row=0, column=1, sticky="we")
        tinted = [row, name]
        clickable = [row, box, name]
        if not self.locked:
            remove = tk.Label(row, text="×", fg=MUTED, bg=CARD, cursor="hand2", padx=10, font="SperreLarge")
            remove.grid(row=0, column=2)
            remove.bind("<Button-1>", lambda _: self.remove(item))
            tinted.append(remove)
            clickable.append(remove)
        if fixed:
            return

        def tint(color):
            for widget in tinted:
                widget.config(bg=color)

        for widget in clickable:
            widget.bind("<Enter>", lambda _: tint(HOVER))
            widget.bind("<Leave>", lambda _: tint(CARD))
        for widget in (row, box, name):
            widget.config(cursor="hand2")
            widget.bind("<Button-1>", lambda _: self.toggle(item, not item["on"]))

    def toggle(self, item, value):
        item["on"] = value
        self.changed()

    def remove(self, item):
        self.items.remove(item)
        self.changed()

    def set_all(self, value):
        for item in self.items:
            item["on"] = value
        self.changed()

    def changed(self):
        self.render()
        self.on_change()


def program_label(item):
    exes = ", ".join(item["exes"])
    return item["name"] if exes == item["name"].lower() + ".exe" else f"{item['name']}   ({exes})"


class App:
    def __init__(self, root, guard=False):
        self.root = root
        self.guard = guard  # Waechterprozess fuer strikte Sperren verwenden
        self.watch_started = 0
        self.overlay = Overlay(root)
        self.config = load_config()
        self.programs = self.config["programs"]
        self.sites = self.config["sites"]
        self.blocker = None
        self.end_time = 0
        self.blocked = 0
        self.installed = None  # None = wird noch geladen
        self.index = []
        self.results = []

        root.title("Deep Work")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.zoom = min(ZOOM_MAX, max(ZOOM_MIN, float(self.config["zoom"])))
        CheckList.zoom = self.zoom
        apply_theme(root, self.zoom)
        frame = ttk.Frame(root, padding=20)
        frame.grid(sticky="nsew")
        self.frame = frame
        frame.columnconfigure(0, weight=1)

        title_row = frame.grid_size()[1]
        ttk.Label(frame, text="Programme sperren", style="Title.TLabel").grid(sticky="w")
        zoom_box = ttk.Frame(frame)
        zoom_box.grid(row=title_row, column=0, sticky="e")
        ttk.Button(zoom_box, text="-", width=2, style="Small.TButton",
                   command=lambda: self.set_zoom(self.zoom - 0.1)).grid(row=0, column=0)
        self.zoom_btn = ttk.Button(zoom_box, width=6, style="Small.TButton", command=lambda: self.set_zoom(1.0))
        self.zoom_btn.grid(row=0, column=1, padx=2)
        ttk.Button(zoom_box, text="+", width=2, style="Small.TButton",
                   command=lambda: self.set_zoom(self.zoom + 0.1)).grid(row=0, column=2)
        for keys, step in ((("plus", "KP_Add"), 0.1), (("minus", "KP_Subtract"), -0.1)):
            for key in keys:
                root.bind_all(f"<Control-{key}>", lambda _, step=step: self.set_zoom(self.zoom + step))
        root.bind_all("<Control-Key-0>", lambda _: self.set_zoom(1.0))
        root.bind_all("<Control-MouseWheel>", lambda event: self.set_zoom(self.zoom + (0.1 if event.delta > 0 else -0.1)))
        ttk.Label(frame, text="Programm suchen – tippen und aus der Liste wählen (z. B. Excel, Spotify)",
                  style="Muted.TLabel").grid(sticky="w", pady=(0, 4))
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(frame, textvariable=self.search_var, width=58, font=FONT)
        self.search_entry.grid(sticky="we", pady=(2, 0))
        self.search_entry.bind("<FocusIn>", lambda _: self.rebuild_index())
        self.search_entry.bind("<Down>", lambda _: self.move_result(1))
        self.search_entry.bind("<Up>", lambda _: self.move_result(-1))
        self.search_entry.bind("<Return>", lambda _: self.pick_result())
        self.search_entry.bind("<Escape>", lambda _: self.search_var.set(""))
        self.result_list = tk.Listbox(
            frame, height=1, activestyle="none", exportselection=False, bg=RAISED, fg=TEXT, font=FONT,
            selectbackground=ACCENT, selectforeground=BG, borderwidth=0, highlightthickness=1,
            highlightbackground=BORDER, highlightcolor=BORDER)
        result_row = frame.grid_size()[1]
        self.result_list.grid(row=result_row, sticky="we")
        self.result_list.grid_remove()
        self.result_list.bind("<ButtonRelease-1>", lambda _: self.pick_result())
        self.search_var.trace_add("write", lambda *_: self.update_results())
        heights = self.config["list_heights"]
        self.program_list = CheckList(frame, self.programs, self.on_lists_changed, label=program_label,
                                      height=heights[0], on_resize=self.save_layout)
        self.program_list.grid(row=result_row + 1, sticky="nsew", pady=(6, 18))
        frame.rowconfigure(result_row + 1, weight=1)

        ttk.Label(frame, text="Webseiten sperren", style="Title.TLabel").grid(sticky="w")
        ttk.Label(frame, text="Link oder Stichwort aus dem Tab-Titel einfügen (z. B. youtube.com)",
                  style="Muted.TLabel").grid(sticky="w", pady=(0, 4))
        site_row = ttk.Frame(frame)
        site_row.grid(sticky="we", pady=(2, 0))
        site_row.columnconfigure(0, weight=1)
        self.site_var = tk.StringVar()
        site_entry = ttk.Entry(site_row, textvariable=self.site_var, font=FONT)
        site_entry.grid(row=0, column=0, sticky="we")
        site_entry.bind("<Return>", lambda _: self.add_from_entry())
        site_entry.bind("<<Paste>>", self.on_paste)
        ttk.Button(site_row, text="Hinzufügen", command=self.add_from_entry).grid(row=0, column=1, padx=(8, 0))
        self.site_list = CheckList(frame, self.sites, self.on_lists_changed, height=heights[1],
                                   on_resize=self.save_layout)
        self.site_list.grid(sticky="nsew", pady=(6, 18))
        frame.rowconfigure(self.site_list.grid_info()["row"], weight=1)

        row = ttk.Frame(frame)
        row.grid(sticky="w", pady=(0, 8))
        ttk.Label(row, text="Dauer (Minuten)").grid(row=0, column=0)
        self.minutes_var = tk.StringVar(value=str(self.config["minutes"]))
        self.minutes_box = ttk.Spinbox(row, from_=1, to=720, textvariable=self.minutes_var, width=5, font=FONT)
        self.minutes_box.grid(row=0, column=1, padx=(10, 12))
        self.lockable = [self.minutes_box]
        for column, minutes in enumerate(QUICK_MINUTES, start=2):
            quick = ttk.Button(row, text=str(minutes), width=3, style="Small.TButton",
                               command=lambda minutes=minutes: self.set_minutes(minutes))
            quick.grid(row=0, column=column, padx=(0, 4))
            self.lockable.append(quick)
        row = ttk.Frame(frame)
        row.grid(sticky="w", pady=(0, 8))
        ttk.Label(row, text="oder bis").grid(row=0, column=0)
        self.until_var = tk.StringVar()
        until_entry = ttk.Entry(row, textvariable=self.until_var, width=6, font=FONT, justify="center")
        until_entry.grid(row=0, column=1, padx=8)
        until_entry.bind("<Return>", lambda _: self.start())
        ttk.Label(row, text="Uhr").grid(row=0, column=2)
        self.strict_var = tk.BooleanVar(value=self.config["strict"])
        self.strict_box = ttk.Checkbutton(row, text="Strikt (kein vorzeitiges Beenden)", variable=self.strict_var)
        self.strict_box.grid(row=0, column=3, padx=(24, 0))
        self.lockable += [until_entry, self.strict_box]

        self.status = ttk.Label(frame, text="Bereit", style="Status.TLabel")
        self.status.grid(pady=(10, 2))
        self.info = ttk.Label(frame, text="", style="Muted.TLabel", wraplength=400)
        self.info.grid()

        buttons = ttk.Frame(frame)
        buttons.grid(pady=(12, 0))
        self.start_btn = ttk.Button(buttons, text="Sperre starten", style="Accent.TButton", command=self.start)
        self.start_btn.grid(row=0, column=0, padx=5)
        self.stop_btn = ttk.Button(buttons, text="Sperre beenden", command=self.stop, state="disabled")
        self.stop_btn.grid(row=0, column=1, padx=5)
        dark_title_bar(root)
        self.zoom_btn.config(text=f"{round(self.zoom * 100)} %")
        self.update_minsize()
        if self.config["geometry"]:
            root.geometry(self.config["geometry"])
        self.wrap = 0

        def fit_info(event):
            if event.width != self.wrap:
                self.wrap = event.width
                self.info.config(wraplength=max(200, event.width - 60))

        frame.bind("<Configure>", fit_info)

        root.after(400, lambda: threading.Thread(target=self.load_installed, daemon=True).start())
        if self.config["session_end"] > time.time():
            self.begin(self.config["session_end"], grace=0)

    def running(self):
        return self.blocker is not None

    def update_minsize(self):
        """Kleinste Fenstergroesse, bei der nichts abgeschnitten wird; liefert (breite, hoehe)."""
        self.root.update_idletasks()
        lists = self.program_list.height() + self.site_list.height()
        widest = max(w.winfo_reqwidth() for w in self.frame.winfo_children() if w is not self.info)
        size = (widest + 40,
                self.root.winfo_reqheight() - lists + 2 * CheckList.MIN_HEIGHT)
        self.root.minsize(*size)
        return size

    def set_zoom(self, zoom):
        zoom = round(min(ZOOM_MAX, max(ZOOM_MIN, zoom)), 1)
        if zoom == self.zoom:
            return
        self.zoom = CheckList.zoom = self.config["zoom"] = zoom
        apply_theme(self.root, zoom)
        self.zoom_btn.config(text=f"{round(zoom * 100)} %")
        self.program_list.render()
        self.site_list.render()
        width, height = self.update_minsize()
        if self.root.state() == "normal":  # Fenster mitwachsen lassen, damit alles sichtbar bleibt
            self.root.geometry(f"{max(width, self.root.winfo_width())}x"
                               f"{max(height + 2 * 60, self.root.winfo_height())}")
        self.save_layout()

    # --- Dauer ---

    def set_minutes(self, minutes):
        self.minutes_var.set(str(minutes))
        self.until_var.set("")

    def save_layout(self):
        self.config["list_heights"] = [self.program_list.height(), self.site_list.height()]
        if self.root.state() == "normal":
            self.config["geometry"] = self.root.geometry()
        save_config(self.config)

    # --- Programmsuche ---

    def load_installed(self):
        self.installed = installed_programs()

    def rebuild_index(self):
        """Startmenue-Programme plus alles, was gerade mit Fenster laeuft."""
        index = list(self.installed or [])
        known = {exe for _, exe in index}
        for exe in sorted(windowed_processes() - known - SKIP_EXES):
            index.append((exe[:-4], exe))
        self.index = index

    def update_results(self):
        query = self.search_var.get().strip()
        if not query:
            self.result_list.grid_remove()
            return
        if not self.index or (self.installed and len(self.index) < len(self.installed)):
            self.rebuild_index()
        taken = {exe for item in self.programs for exe in item["exes"]}
        self.results = search_programs(self.index, query)
        for item in self.programs:  # bereits in der Liste: ebenfalls auffindbar, Auswahl hakt sie an
            if query.lower() in item["name"].lower() and not set(item["exes"]) & {exe for _, exe in self.results}:
                self.results.insert(0, (item["name"], item["exes"][0]))
        lines = [name if exe == name.lower() + ".exe" else f"{name}   ({exe})" for name, exe in self.results]
        exe = normalize_exe(query)
        direct = query.lower().endswith(".exe") or not self.results
        if direct and exe not in taken and exe not in {found for _, found in self.results}:
            self.results.append((exe[:-4], exe))
            lines.append(f"„{exe}“ direkt hinzufügen")
        if self.installed is None:
            lines.append("Installierte Programme werden noch geladen …")
        self.result_list.delete(0, "end")
        for line in lines:
            self.result_list.insert("end", line)
        self.result_list.config(height=len(lines))
        if self.results:
            self.result_list.selection_set(0)
        self.result_list.grid()

    def move_result(self, step):
        if not self.results or not self.result_list.winfo_ismapped():
            return "break"
        current = self.result_list.curselection()
        index = (current[0] + step if current else 0) % len(self.results)
        self.result_list.selection_clear(0, "end")
        self.result_list.selection_set(index)
        return "break"

    def pick_result(self):
        current = self.result_list.curselection()
        if not self.result_list.winfo_ismapped() or not current or current[0] >= len(self.results):
            return
        name, exe = self.results[current[0]]
        existing = next((item for item in self.programs if exe in item["exes"]), None)
        if existing:
            existing["on"] = True
        else:
            self.programs.append({"name": name, "exes": [exe], "on": True})
        self.search_var.set("")
        self.search_entry.focus_set()
        self.program_list.changed()

    # --- Webseiten ---

    def on_paste(self, event):
        try:
            text = self.root.clipboard_get()
        except tk.TclError:
            return "break"
        sites = parse_sites(text)
        if len(sites) > 1:
            self.add_sites(sites)
        else:
            entry = event.widget
            if entry.selection_present():
                entry.delete("sel.first", "sel.last")
            entry.insert("insert", text.strip())
        return "break"

    def add_from_entry(self):
        self.add_sites(parse_sites(self.site_var.get()))
        self.site_var.set("")

    def add_sites(self, names):
        by_name = {item["name"]: item for item in self.sites}
        for name in names:
            if name in by_name:
                by_name[name]["on"] = True
            else:
                self.sites.append({"name": name, "on": True})
        if names:
            self.site_list.changed()

    # --- Sperre ---

    def exes(self):
        return [exe for item in self.programs if item["on"] for exe in item["exes"]]

    def active_sites(self):
        return [item["name"] for item in self.sites if item["on"]]

    def on_lists_changed(self):
        if self.running():  # waehrend der Sperre neu Angehaktes sofort mitsperren
            self.blocker.exes |= {normalize_exe(exe) for exe in self.exes()}
            self.blocker.needles |= build_needles(self.active_sites())
            self.program_list.render(locked=True)
            self.site_list.render(locked=True)
        save_config(self.config)

    def start(self):
        if self.running():
            return
        until = self.until_var.get().strip()
        if until:
            minutes = parse_until(until)
            if minutes is None:
                messagebox.showerror("Deep Work", "Bitte eine Uhrzeit wie 12:00 eingeben.")
                return
        else:
            try:
                minutes = float(self.minutes_var.get().replace(",", "."))
                if minutes <= 0:
                    raise ValueError
            except ValueError:
                messagebox.showerror("Deep Work", "Bitte eine gültige Dauer in Minuten eingeben.")
                return
            self.config["minutes"] = int(minutes) if minutes == int(minutes) else minutes
        if self.site_var.get().strip():
            self.add_from_entry()
        if not self.exes() and not self.active_sites():
            messagebox.showerror("Deep Work", "Bitte mindestens ein Programm oder eine Webseite anhaken.")
            return
        self.config["strict"] = self.strict_var.get()
        self.begin(time.time() + minutes * 60, grace=8)

    def begin(self, end_time, grace):
        self.end_time = end_time
        self.config["session_end"] = end_time
        save_config(self.config)
        self.blocker = Blocker(self.exes(), self.active_sites(), grace=grace)
        self.blocked = 0
        self.set_locked(True)
        hint = "Weitere Programme und Webseiten kannst du jederzeit hinzufügen."
        self.info.config(text=("Laufende Programme werden in wenigen Sekunden geschlossen. " if grace else "") + hint)
        self.tick()

    def set_locked(self, locked):
        self.start_btn.config(state="disabled" if locked else "normal")
        self.stop_btn.config(state="normal" if locked and not self.config["strict"] else "disabled")
        for widget in self.lockable:
            widget.config(state="disabled" if locked else "normal")
        self.program_list.render(locked=locked)
        self.site_list.render(locked=locked)

    def tick(self):
        if not self.blocker:
            return
        remaining = self.end_time - time.time()
        if remaining <= 0:
            self.finish("Sperre abgelaufen")
            play_done_sound()
            return
        if self.guard and self.config["strict"]:
            self.ensure_watchdog()
        events = self.blocker.tick()
        if events:
            self.blocked += len(events)
            self.info.config(text=f"Blockiert: {self.blocked}  ·  zuletzt: {events[-1]}")
        if self.blocker.blocked_page:
            self.overlay.show(*self.blocker.blocked_page, remaining)
        else:
            self.overlay.hide()
        self.status.config(text=format_time(remaining), foreground=ACCENT)
        self.root.after(400, self.tick)

    def ensure_watchdog(self):
        """Sorgt dafuer, dass der Waechter laeuft, der diese App nach einem Abschuss neu startet."""
        if not mutex_exists(WATCH_MUTEX) and time.monotonic() - self.watch_started > 3:
            self.watch_started = time.monotonic()
            spawn_detached(launch_command("--watch"))

    def stop(self):
        if messagebox.askyesno("Deep Work", "Sperre wirklich vorzeitig beenden?"):
            self.finish("Sperre beendet")

    def finish(self, text):
        self.blocker = None
        self.overlay.hide()
        self.config["session_end"] = 0
        save_config(self.config)
        self.status.config(text=text, foreground=TEXT)
        self.set_locked(False)

    def on_close(self):
        if self.blocker:
            if self.config["strict"]:
                self.root.iconify()
                return
            if not messagebox.askyesno("Deep Work", "Die Sperre läuft noch. Beenden und Sperre aufheben?"):
                return
            self.finish("Sperre beendet")
        else:
            self.config["strict"] = self.strict_var.get()
        if self.root.state() == "normal":
            self.config["geometry"] = self.root.geometry()
        save_config(self.config)
        self.root.destroy()


def main():
    if "--watch" in sys.argv[1:]:
        if acquire_mutex(WATCH_MUTEX):
            run_watchdog(lambda: strict_session_active(CONFIG_PATH), lambda: mutex_exists(APP_MUTEX),
                         lambda: spawn_detached(launch_command()))
        return
    if not acquire_mutex(APP_MUTEX):  # laeuft schon: vorhandenes Fenster zeigen
        show_window("Deep Work")
        return
    root = tk.Tk()
    try:
        root.iconbitmap(default=ICON_PATH)
    except tk.TclError:
        pass
    App(root, guard=True)
    root.mainloop()


if __name__ == "__main__":
    main()
