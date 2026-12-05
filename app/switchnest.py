"""SwitchNest Windows v1.1.4.9 — standard-user GUI with elevated service helper."""
import ctypes
import secrets
import shlex
from multiprocessing.connection import Listener
import argparse
import importlib
import time
import ipaddress
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk, messagebox
from ftp_client import FTPPanel
from homebrew_manager import HomebrewPanel
from settings import load, save
import hotspot_control
from network import neighbours
from updater import show_update_dialog
import switchnest_health_monitor

HERE = Path(__file__).resolve().parent
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOG_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "SwitchNest" / "logs"
SERVICE_MODULES = {"dns": "dns_server", "http": "http_server", "bridge": "dns_bridge", "guard": "offline_guard"}
_SINGLE_INSTANCE_MUTEX = None

def claim_single_instance():
    """Prevent duplicate GUI windows; service subprocesses skip this check."""
    global _SINGLE_INSTANCE_MUTEX
    kernel = ctypes.windll.kernel32
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    kernel.CreateMutexW.restype = ctypes.c_void_p
    _SINGLE_INSTANCE_MUTEX = kernel.CreateMutexW(None, False, "Local\\SwitchNest-Windows-GUI-v1")
    if not _SINGLE_INSTANCE_MUTEX:
        return True  # Never block startup if mutex API fails.
    return kernel.GetLastError() != 183

def service_entry(name, args, logfile=None):
    """EXE child-process mode. Run a service module, never create a Tk window."""
    if name not in SERVICE_MODULES:
        raise SystemExit("Unknown service: " + name)
    if logfile:
        path = Path(logfile)
        path.parent.mkdir(parents=True, exist_ok=True)
        stream = path.open("a", encoding="utf-8", buffering=1)
        sys.stdout = stream
        sys.stderr = stream
        print(f"[service] Starting {name}", flush=True)
    module = importlib.import_module(SERVICE_MODULES[name])
    sys.argv = [str(HERE / (SERVICE_MODULES[name] + ".py")), *args]
    try:
        module.main()
    except BaseException:
        import traceback
        traceback.print_exc()
        raise


def admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False

def run_ps(command):
    return subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                          capture_output=True, text=True, timeout=12, creationflags=CREATE_NO_WINDOW)

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("SwitchNest Windows v1.0.1-Beta — Control Center")
        self.geometry("1060x710")
        self.minsize(920, 610)
        # Maximized window, not exclusive fullscreen: taskbar and window controls remain available.
        try:
            self.state("zoomed")
        except tk.TclError:
            pass
        self.configure(bg="#10151e")
        self.brand_icon = None
        try:
            asset_dir = Path(getattr(sys, '_MEIPASS', HERE))
            self.brand_icon = tk.PhotoImage(file=str(asset_dir / 'switchnest-logo.png'))
            self.iconphoto(True, self.brand_icon)
        except (tk.TclError, OSError):
            pass
        prefs=load()
        self.gateway = tk.StringVar(value=prefs['gateway'])
        self.switch_ip = tk.StringVar(value=prefs['switch_ip'])
        self.gateway_save_job = None
        self.gateway_save_status = tk.StringVar(value="✓ Gateway saved")
        self.gateway.trace_add("write", self.schedule_gateway_save)
        self.services = {}
        self.helper_conn = None
        self.helper_listener = None
        self.helper_lock = threading.Lock()
        self.helper_starting = False
        self.pending_helper_start = None
        self.startup_dialog = None
        self.startup_message = None
        self.startup_pending = False
        self.pending_helper_timeout = None
        self.helper_status = {}
        self.helper_ready = False
        self.service_args = {}
        self.auto_recover = tk.BooleanVar(value=False)
        self.auto_hotspot = tk.BooleanVar(value=prefs.get("auto_hotspot", "true") == "true")
        self.hotspot_owned = False
        self.hotspot_transition = False
        self.hotspot_job = 0
        self.hotspot_restart_pending = False
        self.hotspot_info_pending = False
        self.hotspot_timeout_id = None
        self.last_restart = {}
        self.restart_counts = {name: 0 for name in ("DNS", "HTTP", "Bridge")}
        self.last_recovery = {}
        self.stopping_services = False
        self.shutdown_pending = False
        self.shutdown_dialog = None
        self.services_requested = False
        self.logq = queue.Queue()
        self.status = tk.StringVar(value="Ready. Start Services to enable Windows Mobile Hotspot automatically.")
        self.hotspot_indicator = tk.StringVar(value="Checking hotspot gateway...")
        self.device_probe_pending = False
        self.hotspot_probe_pending = False
        self.helper_status_probe_pending = False
        self.tethering_probe_pending = False
        self.last_tethering_state = None
        self.hotspot_off_alerted = False
        self.live_probe_pending = False
        self.live_monitor_enabled = tk.BooleanVar(value=True)
        self.live_monitor_generation = 0
        self.build()
        self.after(600, self.poll_hotspot)
        self.after(12000, self.poll_tethering_state)
        self.after(1200, self.refresh_hotspot_info)
        self.after(200, self.flush_log)
        self.after(1500, self.refresh_dashboard)
        self.after(3000, self.monitor_services)
        self.after(2500, self.poll_live_health)
        self.protocol("WM_DELETE_WINDOW", self.close)
        # Request UAC for the network helper after the GUI is visible. Keep the
        # GUI unelevated so Explorer-to-FTP drag-and-drop continues to work.
        if os.name == "nt":
            self.after(900, self.ensure_helper)
        if admin():
            self.log("WARNING: GUI is elevated. For Explorer drag-and-drop, launch SwitchNest normally (not Run as administrator).")
        else:
            self.log("GUI runs as standard user; starting services will request elevation for a separate helper.")

    def build(self):
        """Linux-inspired Control Center shell; existing Windows service backend untouched."""
        self.palette = {"bg": "#10151e", "sidebar": "#151d29", "panel": "#1c2635",
                        "panel2": "#223044", "fg": "#ecf3fa", "muted": "#a4b5c9",
                        "accent": "#45c9b3", "border": "#334458"}
        c = self.palette
        style = ttk.Style(self)
        style.theme_use("clam")
        # Respect Windows text scaling while retaining sharp native text rendering.
        try:
            from tkinter import font as tkfont
            for name in ("TkDefaultFont", "TkTextFont", "TkHeadingFont", "TkMenuFont"):
                font = tkfont.nametofont(name)
                font.configure(family="Segoe UI", size=10)
        except tk.TclError:
            pass
        style.configure("SN.TFrame", background=c["bg"])
        style.configure("Panel.TFrame", background=c["panel"])
        style.configure("SN.TLabel", background=c["bg"], foreground=c["fg"], font=("Segoe UI", 10))
        style.configure("Muted.TLabel", background=c["bg"], foreground=c["muted"], font=("Segoe UI", 10))
        style.configure("Panel.TLabel", background=c["panel"], foreground=c["fg"], font=("Segoe UI", 10))
        style.configure("SN.TEntry", fieldbackground=c["panel2"], foreground=c["fg"], insertcolor=c["fg"], padding=8)
        style.configure("SN.TButton", font=("Segoe UI", 10), padding=(12, 8))
        style.configure("Accent.TButton", font=("Segoe UI", 10, "bold"), padding=(12, 9),
                        background=c["accent"], foreground="#10252b")
        style.map("Accent.TButton", background=[("active", "#71dfcf")])
        style.configure("SN.TCheckbutton", background=c["bg"], foreground=c["fg"], font=("Segoe UI", 10))
        style.map("SN.TCheckbutton", background=[("active", c["bg"])], foreground=[("active", c["fg"])])

        style.configure("Devices.Treeview",background=c["panel"],fieldbackground=c["panel"],
                        foreground=c["fg"],rowheight=34,borderwidth=0,font=("Segoe UI",10))
        style.configure("Devices.Treeview.Heading",background=c["panel2"],foreground=c["fg"],
                        relief="flat",font=("Segoe UI",10,"bold"),padding=(10,9))
        style.map("Devices.Treeview",background=[("selected",c["accent"])],
                  foreground=[("selected","#10252b")])
        style.map("Devices.Treeview.Heading",background=[("active",c["panel2"])])
        shell = tk.Frame(self, bg=c["bg"])
        shell.pack(fill="both", expand=True)
        sidebar = tk.Frame(shell, bg=c["sidebar"], width=310)
        sidebar.pack(side="left", fill="y")
        # Reserve a fixed-width navigation rail so the full brand and menu labels remain visible.
        sidebar.configure(width=310)
        sidebar.pack_propagate(False)
        brand_row = tk.Frame(sidebar, bg=c["sidebar"])
        brand_row.pack(fill="x", padx=18, pady=(25, 2))
        if self.brand_icon:
            self.brand_small = self.brand_icon.subsample(12, 12)
            tk.Label(brand_row, image=self.brand_small, bg=c["sidebar"]).pack(side="left", padx=(0, 9))
        tk.Label(brand_row, text="SwitchNest", font=("Segoe UI", 19, "bold"),
                 fg=c["accent"], bg=c["sidebar"], anchor="w").pack(side="left")
        tk.Label(sidebar, text="CONTROL CENTER", font=("Segoe UI", 8, "bold"),
                 fg=c["muted"], bg=c["sidebar"], anchor="w").pack(fill="x", padx=22, pady=(0, 24))
        # Consistent two-column navigation: fixed-width icon cell and aligned label.
        self.nav_buttons = {}
        self.nav_items = {}
        self.active_nav_page = None
        nav_specs = (
            ("Overview", "\u2302"), ("FTP Manager", "\u25a3"),
            ("Homebrew", "\u25c6"), ("Settings", "\u2699"),
            ("Diagnostics", "\u2637"), ("Updates", "\u21bb"),
        )
        for page, glyph in nav_specs:
            row = tk.Frame(sidebar, bg=c["sidebar"], height=54, cursor="hand2")
            row.pack(fill="x", padx=9, pady=2)
            row.pack_propagate(False)
            accent = tk.Frame(row, bg=c["sidebar"], width=3)
            accent.pack(side="left", fill="y")
            accent.pack_propagate(False)
            icon = tk.Label(row, text=glyph, width=3, anchor="center",
                            font=("Segoe UI Symbol", 17), bg=c["sidebar"], fg=c["fg"],
                            cursor="hand2")
            icon.pack(side="left", padx=(10, 5))
            button = tk.Button(row, text=page, anchor="w", relief="flat", bd=0,
                               font=("Segoe UI", 11), padx=0, pady=9,
                               bg=c["sidebar"], fg=c["fg"], activebackground=c["panel2"],
                               activeforeground=c["accent"], cursor="hand2",
                               command=lambda name=page: self.show_page(name))
            button.pack(side="left", fill="both", expand=True)
            self.nav_buttons[page] = button
            self.nav_items[page] = (row, accent, icon, button)
            for widget in (row, accent, icon, button):
                widget.bind("<Enter>", lambda event, name=page: self._nav_hover(name, True))
                widget.bind("<Leave>", lambda event, name=page: self._nav_hover(name, False))
            for widget in (row, accent, icon):
                widget.bind("<Button-1>", lambda event, name=page: self.show_page(name))
        tk.Frame(sidebar, bg=c["border"], height=1).pack(side="bottom", fill="x", padx=20, pady=(0, 6))
        tk.Label(sidebar, text="●  SwitchNest Windows v1.0.1-Beta", bg=c["sidebar"],
                 fg=c["accent"], font=("Segoe UI", 9)).pack(side="bottom", pady=(12, 9))
        main = tk.Frame(shell, bg=c["bg"])
        main.pack(side="left", fill="both", expand=True)
        self.page_header = tk.Label(main, text="Overview", bg=c["bg"], fg=c["fg"],
                                    font=("Segoe UI", 23, "bold"), anchor="w")
        self.page_header.pack(fill="x", padx=28, pady=(24, 3))
        self.page_subtitle = tk.Label(main, text="", bg=c["bg"], fg=c["muted"],
                                      font=("Segoe UI", 10), anchor="w")
        self.page_subtitle.pack(fill="x", padx=29)
        self.page_host = tk.Frame(main, bg=c["bg"])
        self.page_host.pack(fill="both", expand=True, padx=28, pady=20)
        self.pages = {}
        for name in self.nav_buttons:
            self.pages[name] = tk.Frame(self.page_host, bg=c["bg"])
        self._build_overview()
        self._build_ftp_page()
        self._build_homebrew_page()
        self._build_settings_page()
        self._build_diagnostics_page()
        self._build_updates_page()
        # Keyboard navigation avoids mouse travel and does not rebuild page widgets.
        for index, page_name in enumerate(self.nav_buttons, start=1):
            self.bind(f"<Alt-Key-{index}>", lambda event, name=page_name: self.show_page(name))
        self.bind("<Control-Tab>", self._next_page)
        self.bind("<Control-Shift-Tab>", self._previous_page)
        self.show_page("Overview")
        self.refresh_devices()
        self.log("Windows Mobile Hotspot/ICS remains responsible for DHCP and port 53.")
        self.log("Start Services to enable Mobile Hotspot automatically (if supported by Windows).")
        self.log("Do not elevate the main GUI; the network helper requests its own privileges.")

    def _heading(self, parent, title, subtitle=None):
        c = self.palette
        ttk.Label(parent, text=title, style="SN.TLabel", font=("Segoe UI", 14, "bold")).pack(anchor="w", pady=(0, 4))
        if subtitle:
            ttk.Label(parent, text=subtitle, style="Muted.TLabel", wraplength=650).pack(anchor="w", pady=(0, 16))

    def _button(self, parent, title, callback, accent=False):
        return ttk.Button(parent, text=title, command=callback,
                          style="Accent.TButton" if accent else "SN.TButton")

    def _build_overview(self):
        page = self.pages["Overview"]
        # Scrollable Overview keeps settings reachable at high display scaling.
        viewport = tk.Frame(page, bg=self.palette["bg"])
        viewport.pack(fill="both", expand=True)
        overview_canvas = tk.Canvas(viewport, bg=self.palette["bg"], highlightthickness=0)
        overview_scroll = ttk.Scrollbar(viewport, orient="vertical", command=overview_canvas.yview)
        overview_canvas.configure(yscrollcommand=overview_scroll.set)
        overview_scroll.pack(side="right", fill="y")
        overview_canvas.pack(side="left", fill="both", expand=True)
        content = tk.Frame(overview_canvas, bg=self.palette["bg"])
        content_window = overview_canvas.create_window((0, 0), window=content, anchor="nw")
        content.bind("<Configure>", lambda event: overview_canvas.configure(
            scrollregion=overview_canvas.bbox("all")))
        overview_canvas.bind("<Configure>", lambda event: overview_canvas.itemconfigure(
            content_window, width=event.width))
        page = content
        # Quick-start safety reminder, matching the Linux Overview layout.
        reminder = tk.Frame(page, bg=self.palette["panel"], highlightbackground=self.palette["border"],
                            highlightthickness=1, padx=16, pady=12)
        reminder.pack(fill="x", pady=(0, 16))
        tk.Label(reminder, text="◆  Before You Connect", bg=self.palette["panel"],
                 fg=self.palette["fg"], font=("Segoe UI", 13, "bold")).pack(anchor="w")
        tk.Label(reminder, text="Follow these 5 quick steps before using SwitchNest.",
                 bg=self.palette["panel"], fg=self.palette["muted"],
                 font=("Segoe UI", 9)).pack(anchor="w", pady=(1, 9))
        steps = (
            ("1. Airplane Mode", "Turn on Airplane Mode on your Switch 2."),
            ("2. Start Services", "Start the SwitchNest hotspot and confirm DNS, HTTP and Bridge show RUNNING."),
            ("3. Test With Your Phone", "Connect to SwitchNest Wi-Fi, turn off mobile data and verify there is no internet."),
            ("4. Connect Your Switch 2", "Enable Wi-Fi, connect to SwitchNest and disable IPv6 if available in your network setup."),
            ("5. Use at Your Own Risk!", "Jailbreaking your console or modifying system files may permanently damage or brick your system."),
        )
        for heading, detail in steps:
            item = tk.Frame(reminder, bg=self.palette["panel"])
            item.pack(fill="x", pady=3)
            tk.Label(item, text=heading, bg=self.palette["panel"], fg=self.palette["fg"],
                     font=("Segoe UI", 10, "bold")).pack(anchor="w")
            if heading == "2. Start Services":
                detail_row = tk.Frame(item, bg=self.palette["panel"])
                detail_row.pack(anchor="w", fill="x")
                before, keyword = detail.rsplit("RUNNING", 1)[0], "RUNNING"
                tk.Label(detail_row, text=before, bg=self.palette["panel"],
                         fg=self.palette["muted"], font=("Segoe UI", 9)).pack(side="left")
                tk.Label(detail_row, text=keyword, bg=self.palette["panel"],
                         fg=self.palette["accent"], font=("Segoe UI", 9, "bold")).pack(side="left")
                tk.Label(detail_row, text=".", bg=self.palette["panel"],
                         fg=self.palette["muted"], font=("Segoe UI", 9)).pack(side="left")
            else:
                tk.Label(item, text=detail, bg=self.palette["panel"], fg=self.palette["muted"],
                         font=("Segoe UI", 9), justify="left", wraplength=670).pack(anchor="w")
        tip = tk.Frame(reminder, bg="#183b4a", padx=10, pady=9,
                       highlightbackground="#316d80", highlightthickness=1)
        tip.pack(fill="x", pady=(10, 0))
        tk.Label(tip, text="TIP! Using Router Wi-Fi + 90DNS?", bg="#183b4a",
                 fg=self.palette["accent"], font=("Segoe UI", 10, "bold")).pack(anchor="w")
        tk.Label(tip, text="You can use FTP Manager and Homebrew Manager without starting the SwitchNest hotspot.",
                 bg="#183b4a", fg=self.palette["fg"], font=("Segoe UI", 9),
                 wraplength=670, justify="left").pack(anchor="w", pady=(3, 0))
        tk.Label(tip, text="Connect your PC and Switch 2 to the same router network, then start the FTP server on your Switch 2. 90DNS alone is not a complete isolation guarantee.",
                 bg="#183b4a", fg=self.palette["muted"], font=("Segoe UI", 9),
                 wraplength=670, justify="left").pack(anchor="w", pady=(3, 0))
        cards = tk.Frame(page, bg=self.palette["bg"])
        cards.pack(fill="x", pady=(0, 18))
        self.service_cards = {}
        for idx, name in enumerate(("Hotspot", "DNS", "HTTP", "Bridge")):
            card = tk.Frame(cards, bg=self.palette["panel"], padx=16, pady=13)
            card.grid(row=0, column=idx, sticky="nsew", padx=(0, 9) if idx < 3 else 0)
            cards.grid_columnconfigure(idx, weight=1, uniform="service")
            tk.Label(card, text=name.upper(), bg=self.palette["panel"], fg=self.palette["muted"],
                     font=("Segoe UI", 9, "bold")).pack(anchor="w")
            value = tk.Label(card, text="Check manually" if name == "Hotspot" else "STOPPED",
                             bg=self.palette["panel"], fg=self.palette["fg"] if name == "Hotspot" else "#ff4d4f",
                             font=("Segoe UI", 13, "bold"))
            value.pack(anchor="w", pady=(8, 1))
            self.service_cards[name] = value
        actions = ttk.Frame(page, style="SN.TFrame")
        actions.pack(fill="x", pady=(0, 14))
        self.services_toggle = self._button(actions, "Start services", self.toggle_services, True)
        self.services_toggle.pack(side="left", padx=(0, 8))
        self._button(actions, "Refresh", self.refresh).pack(side="left")
        self._button(actions, "Restart hotspot", self.restart_hotspot).pack(side="left", padx=(8, 0))
        ttk.Label(page, textvariable=self.status, style="Muted.TLabel", wraplength=700).pack(anchor="w", pady=(4, 15))
        self.dashboard = tk.StringVar(value="Service status pending")
        self.recovery_status = tk.StringVar(value="Auto-recovery: OFF")
        self._heading(page, "Connected devices")
        self.device_status=tk.StringVar(value="Checking Windows hotspot neighbor table…")
        ttk.Label(page,textvariable=self.device_status,style="Muted.TLabel").pack(anchor="w",pady=(0,5))
        self.device_list=ttk.Treeview(page,columns=("ip","mac","state","ftp"),show="headings",height=3,style="Devices.Treeview")
        for key,title,width in (("ip","IP address",160),("mac","MAC address",190),
                                ("state","Windows neighbor state",220),("ftp","FTP",165)):
            self.device_list.heading(key,text=title,anchor="w")
            self.device_list.column(key,width=width,minwidth=width,anchor="w",stretch=False)
        # Fixed columns keep values next to their headings instead of spreading
        # them across the full window on high-resolution displays.
        self.device_list.pack(anchor="w",pady=(0,10))
        self.device_list.tag_configure('even',background=self.palette['panel'])
        self.device_list.tag_configure('odd',background=self.palette['panel2'])
        self._button(page,"Refresh devices",self.refresh_devices).pack(anchor="w",pady=(0,12))
        self._button(page, "Windows Mobile Hotspot Settings",
                     lambda: os.startfile("ms-settings:network-mobilehotspot")).pack(anchor="w", pady=(0, 16))

        def overview_wheel(event):
            number = getattr(event, "num", None)
            delta = getattr(event, "delta", 0)
            direction = -1 if number == 4 or delta > 0 else 1 if number == 5 or delta < 0 else 0
            if direction:
                overview_canvas.yview_scroll(direction * 3, "units")
            return "break"

        def bind_overview_wheel(widget):
            widget.bind("<MouseWheel>", overview_wheel)
            widget.bind("<Button-4>", overview_wheel)
            widget.bind("<Button-5>", overview_wheel)
            for child in widget.winfo_children():
                bind_overview_wheel(child)

        bind_overview_wheel(content)
        bind_overview_wheel(overview_canvas)

    def _build_ftp_page(self):
        page = self.pages["FTP Manager"]
        self.ftp_panel = FTPPanel(page, self.switch_ip.get(), palette=self.palette, gateway=self.gateway)
        self.ftp_panel.pack(fill="both", expand=True)

    def _build_homebrew_page(self):
        page = self.pages["Homebrew"]
        self.homebrew_panel = HomebrewPanel(page, self.ftp_panel, self.palette, gateway=self.gateway)
        self.homebrew_panel.pack(fill="both", expand=True)

    def _build_settings_page(self):
        page = self.pages["Settings"]
        for label, var in (("Hotspot gateway", self.gateway),):
            row = ttk.Frame(page, style="SN.TFrame")
            row.pack(fill="x", pady=9)
            ttk.Label(row, text=label, style="SN.TLabel", width=23).pack(side="left")
            ttk.Entry(row, textvariable=var, style="SN.TEntry", width=25).pack(side="left")
        ttk.Label(page, textvariable=self.gateway_save_status, style="Muted.TLabel").pack(anchor="w", pady=(0, 9))
        self._heading(page, "Mobile Hotspot Wi-Fi", "Change the Wi-Fi name and password while the hotspot is stopped")
        self.current_hotspot_ssid = tk.StringVar(value="Current SSID: checking Windows...")
        ttk.Label(page, textvariable=self.current_hotspot_ssid, style="Muted.TLabel").pack(anchor="w", pady=(4, 8))
        self._button(page, "Refresh current SSID", self.refresh_hotspot_info).pack(anchor="w", pady=(0, 8))
        self.hotspot_ssid = tk.StringVar()
        self.hotspot_password = tk.StringVar()
        for label, var, secret in (("Hotspot Wi-Fi name", self.hotspot_ssid, False),
                                   ("New Wi-Fi password", self.hotspot_password, True)):
            row = ttk.Frame(page, style="SN.TFrame")
            row.pack(fill="x", pady=9)
            ttk.Label(row, text=label, style="SN.TLabel", width=23).pack(side="left")
            entry = ttk.Entry(row, textvariable=var, style="SN.TEntry", width=25,
                              show="*" if secret else "")
            entry.pack(side="left")
            if secret:
                self.hotspot_password_entry = entry
            else:
                self.hotspot_ssid_entry = entry
        ttk.Label(page, text="Your Wi-Fi password is never saved by SwitchNest.",
                  style="Muted.TLabel").pack(anchor="w", pady=4)
        self.hotspot_wifi_apply_button = self._button(page, "Apply hotspot Wi-Fi settings", self.apply_hotspot_wifi)
        self.hotspot_wifi_apply_button.pack(anchor="w", pady=6)
        self.hotspot_wifi_lock_status = tk.StringVar()
        ttk.Label(page, textvariable=self.hotspot_wifi_lock_status, style="Muted.TLabel").pack(anchor="w", pady=(0, 6))
        self.update_hotspot_wifi_controls()
        ttk.Label(page, text="Gateway changes are saved automatically when the address is valid.",
                  style="Muted.TLabel").pack(anchor="w", pady=(4, 12))
        ttk.Checkbutton(page, text="Automatically start/stop Windows Mobile Hotspot with services",
                        variable=self.auto_hotspot, command=self.save_hotspot_preference).pack(anchor="w", pady=8)
        ttk.Checkbutton(page, text="Automatically restart failed services (experimental)",
                        variable=self.auto_recover, style="SN.TCheckbutton").pack(anchor="w", pady=8)
        self._heading(page, "Offline connection")
        ttk.Label(page, text="Forwarding controls do not by themselves prove internet isolation.",
                  style="Muted.TLabel").pack(anchor="w", pady=8)
        self._button(page, "Disable hotspot forwarding", self.offline).pack(anchor="w")

    def _build_diagnostics_page(self):
        page = self.pages["Diagnostics"]
        row = ttk.Frame(page, style="SN.TFrame")
        row.pack(fill="x", pady=(0, 10))
        self._button(row, "Refresh service status", self.refresh).pack(side="left", padx=(0, 8))
        self._button(row, "Check hotspot", self.check).pack(side="left", padx=(0, 8))
        self._button(row, "Health snapshot", self.request_health_snapshot).pack(side="left", padx=(0, 8))
        ttk.Checkbutton(row, text="Live monitoring (10s)", variable=self.live_monitor_enabled, style="SN.TCheckbutton").pack(side="left")
        self.health_report = tk.StringVar(value="Health snapshot not yet requested. Isolation is not verified.")
        ttk.Label(page, textvariable=self.health_report, style="Muted.TLabel", wraplength=760).pack(anchor="w", pady=(0, 5))
        self.watchdog_report = tk.StringVar(value="Independent watchdog: not verified; no safety authorization")
        ttk.Label(page, textvariable=self.watchdog_report, style="Muted.TLabel", wraplength=760).pack(anchor="w", pady=(0, 5))
        self.device_report = tk.StringVar(value="Devices: awaiting neighbour-cache scan (not a live association list)")
        ttk.Label(page, textvariable=self.device_report, style="Muted.TLabel", wraplength=760).pack(anchor="w", pady=(0, 10))
        self.logs = tk.Text(page, height=20, state="disabled", wrap="word", bg="#0c121b",
                            fg="#cfe1ed", insertbackground="#cfe1ed", relief="flat",
                            font=("Consolas", 10), padx=13, pady=12)
        self.logs.pack(fill="both", expand=True)

    def _build_updates_page(self):
        page = self.pages["Updates"]
        from updater import VERSION
        ttk.Label(page, text="Installed version", style="Muted.TLabel").pack(anchor="w", pady=(0, 3))
        ttk.Label(page, text="SwitchNest AIO v" + VERSION, font=("Segoe UI", 16, "bold")).pack(anchor="w", pady=(0, 15))
        ttk.Label(page, text="Release channel: Beta", style="Muted.TLabel").pack(anchor="w", pady=(0, 10))
        ttk.Label(page, text="Check for official SwitchNest AIO beta releases on GitHub. "
                             "Updates are downloaded and verified before you install them.",
                  style="Muted.TLabel", wraplength=740).pack(anchor="w", pady=(0, 15))
        self._button(page, "Check for Updates", lambda: show_update_dialog(self), True).pack(anchor="w", pady=(0, 15))
        ttk.Label(page, text="To update safely, close SwitchNest and extract the new portable version "
                             "into a separate folder. Your running application will not be replaced.",
                  style="Muted.TLabel", wraplength=740).pack(anchor="w")

    def _cycle_page(self, step):
        """Switch cached pages without reconstructing their controls."""
        names = tuple(self.nav_buttons)
        if not names:
            return "break"
        current = self.active_nav_page
        index = names.index(current) if current in names else 0
        self.show_page(names[(index + step) % len(names)])
        return "break"

    def _next_page(self, event=None):
        return self._cycle_page(1)

    def _previous_page(self, event=None):
        return self._cycle_page(-1)

    def _nav_hover(self, name, entering):
        """Subtle hover state; never override the selected page."""
        if name == self.active_nav_page:
            return
        self._nav_style(name, hover=entering)

    def _nav_style(self, name, selected=False, hover=False):
        row, accent, icon, button = self.nav_items[name]
        bg = self.palette["panel2"] if selected else (self.palette["panel"] if hover else self.palette["sidebar"])
        fg = self.palette["accent"] if selected else self.palette["fg"]
        row.configure(bg=bg)
        accent.configure(bg=self.palette["accent"] if selected else bg)
        icon.configure(bg=bg, fg=fg)
        button.configure(bg=bg, fg=fg, activebackground=self.palette["panel2"],
                         activeforeground=self.palette["accent"])

    def show_page(self, name):
        # Avoid re-layout and reloading Homebrew when the active tab is clicked.
        if name == self.active_nav_page and self.pages[name].winfo_manager():
            return
        previous = self.active_nav_page
        if previous in self.pages:
            self.pages[previous].pack_forget()
        self.pages[name].pack(fill="both", expand=True)
        self.page_header.configure(text='Homebrew Manager' if name == 'Homebrew' else name)
        self.page_subtitle.configure(text={"Overview":"Your Switch 2 companion for FTP transfers, homebrew discovery, and managed Windows hotspot services","FTP Manager":"Manage files on your Switch 2 without leaving SwitchNest","Homebrew":"Curated catalog • verified GitHub releases • FTP installation","Settings":"Configure hotspot, network, and application settings","Diagnostics":"Service activity and recovery events","Updates":"Official SwitchNest AIO beta releases and verified downloads"}.get(name, ''))
        self.active_nav_page = name
        if previous in self.nav_items:
            self._nav_style(previous, selected=False)
        self._nav_style(name, selected=True)
        if name == "Homebrew" and hasattr(self,"homebrew_panel"):
            self.after_idle(self.homebrew_panel.on_homebrew_open)

    def log(self, line):
        self.logq.put(str(line))

    def flush_log(self):
        try:
            # Process a bounded batch so log bursts cannot starve sidebar clicks.
            for _ in range(48):
                line = self.logq.get_nowait()
                if isinstance(line, tuple) and line[0] == "start_helper_result":
                    self._start_helper_result(line[1], line[2])
                    continue
                if isinstance(line, tuple) and line[0] == "startup_verified":
                    self._startup_verified(line[1])
                    continue
                if isinstance(line, tuple) and line[0] == "startup_safety_stop":
                    if not line[1]:
                        self.hotspot_owned = False
                    else:
                        messagebox.showerror('Offline protection',
                            'Could not stop hotspot after startup failure: '+line[1]+
                            '. Turn off Mobile Hotspot manually.', parent=self)
                    continue
                if isinstance(line, tuple) and line[0] == "shutdown_finished":
                    self._finish_shutdown(line[1])
                    continue
                if isinstance(line, tuple) and line[0] == "helper_status_result":
                    self.apply_helper_status(line[1])
                    continue
                if isinstance(line, tuple) and line[0] == "helper_connected":
                    self._helper_connected()
                    continue
                if isinstance(line, tuple) and line[0] == "helper_failed":
                    self._helper_failed(line[1])
                    continue
                if isinstance(line, tuple) and line[0] == "hotspot_result":
                    self._hotspot_result(*line[1:])
                    continue
                if isinstance(line, tuple) and line[0] == "live_health":
                    self.apply_live_health(*line[1:])
                    continue
                if isinstance(line, tuple) and line[0] == "health_snapshot":
                    self.show_health_snapshot(line[1])
                    continue
                if isinstance(line, tuple) and line[0] == "device_scan":
                    self.device_probe_pending=False
                    self.show_devices(line[1],line[2])
                    continue
                if isinstance(line, tuple) and line[0] == "hotspot_info":
                    self.hotspot_info_pending = False
                    self.current_hotspot_ssid.set(line[1])
                    continue
                if isinstance(line, tuple) and line[0] == "gateway_diagnostic":
                    self.gateway_diagnostic.set(line[1])
                    self.log("[gateway] " + line[1])
                    continue
                if isinstance(line, tuple) and line[0] == "tethering_state":
                    self.apply_tethering_state(*line[1:])
                    continue
                if isinstance(line, tuple) and line[0] == "hotspot_probe":
                    self.set_hotspot_indicator(line[1])
                    continue
                self.logs.configure(state="normal")
                self.logs.insert("end", line.rstrip() + "\n")
                self.logs.see("end")
                self.logs.configure(state="disabled")
        except queue.Empty:
            pass
        self.after(25 if not self.logq.empty() else 200, self.flush_log)

    def poll_live_health(self):
        """Non-mutating probes; worker does not touch Tk or block the event loop."""
        if self.live_monitor_enabled.get() and not self.live_probe_pending:
            self.live_probe_pending = True
            gateway = self.gateway.get().strip()
            generation = self.live_monitor_generation
            def worker():
                try:
                    health = switchnest_health_monitor.snapshot(gateway)
                    devices = neighbours(gateway) if health.gateway_bindable else []
                    self.logq.put(("live_health", generation, health, devices, None))
                except Exception as exc:
                    self.logq.put(("live_health", generation, None, [], str(exc)))
            threading.Thread(target=worker, daemon=True).start()
        self.after(10000, self.poll_live_health)

    def apply_live_health(self, generation, health, devices, error):
        if generation != self.live_monitor_generation:
            return
        self.live_probe_pending = False
        self.watchdog_report.set("Independent watchdog: NOT VERIFIED | Guard activity is not proof of isolation")
        if error:
            self.device_report.set("Device scan unavailable: " + error)
            return
        self.show_health_snapshot(health, log=False)
        self.device_report.set(
            "Neighbour-cache devices (may be stale): " +
            (", ".join(d["ip"] + " (" + d["state"] + ")" for d in devices[:12]) if devices else "none detected")
        )
        card = self.service_cards.get("Hotspot")
        if card:
            card.configure(text="Gateway detected" if health.gateway_bindable else "Gateway missing",
                           fg=self.palette["accent"] if health.gateway_bindable else "#f4be68")

    def request_health_snapshot(self):
        """Read-only local probes in worker thread; never block Tk."""
        gateway = self.gateway.get().strip()
        self.health_report.set("Checking local gateway and HTTP service...")
        def worker():
            try:
                result = switchnest_health_monitor.snapshot(gateway)
                self.logq.put(("health_snapshot", result))
            except Exception as exc:
                self.logq.put(("health_snapshot", str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def show_health_snapshot(self, result, log=True):
        if isinstance(result, str):
            self.health_report.set("Health check unavailable: " + result + " | Isolation NOT verified")
            return
        message = ("Gateway: " + ("detected" if result.gateway_bindable else "not detected") +
                   " | Local HTTP: " + ("reachable" if result.local_http_reachable else "unreachable") +
                   " | Internet isolation: NOT independently verified")
        self.health_report.set(message)
        if log:
            self.log("[health] " + message)

    def validate(self):
        try:
            gateway = str(ipaddress.IPv4Address(self.gateway.get().strip()))
            switch = str(ipaddress.IPv4Address(self.switch_ip.get().strip()))
            if gateway == switch:
                raise ValueError("Gateway and Switch IP must differ")
            return gateway, switch
        except ValueError as exc:
            messagebox.showerror("Invalid network configuration", str(exc), parent=self)
            return None

    def refresh_hotspot_info(self):
        """Read SSID in the background; never retrieve or display the passphrase."""
        if self.hotspot_info_pending:
            return
        self.hotspot_info_pending = True
        def worker():
            try:
                ssid = hotspot_control.access_point_info()
                status = "Current SSID: " + ssid
            except Exception as exc:
                status = "Current SSID unavailable: " + str(exc)
            self.logq.put(("hotspot_info", status))
        threading.Thread(target=worker, daemon=True).start()

    def diagnose_gateway(self):
        """Non-mutating adapter/IP check; do not infer internet isolation."""
        try:
            gateway = str(ipaddress.IPv4Address(self.gateway.get().strip()))
        except ValueError:
            messagebox.showerror("Gateway", "Enter a valid IPv4 gateway first.", parent=self)
            return
        self.gateway_diagnostic.set("Checking Windows IPv4 adapters and hotspot state...")
        def worker():
            try:
                result = run_ps("Get-NetIPAddress -AddressFamily IPv4 | Select-Object -ExpandProperty IPAddress")
                if result.returncode != 0:
                    report = "Windows IP query failed: " + result.stderr.strip()[:180]
                elif gateway in [line.strip() for line in result.stdout.splitlines()]:
                    report = "Gateway " + gateway + " is assigned locally; this does not verify isolation."
                else:
                    report = "Gateway " + gateway + " is missing. Enable Mobile Hotspot, then retry. Check Windows Mobile Hotspot settings and configured gateway."
                try:
                    report += " Mobile Hotspot: " + ("ON." if hotspot_control.state() else "OFF.")
                except Exception:
                    report += " Mobile Hotspot state unavailable."
            except Exception as exc:
                report = "Gateway diagnostic unavailable: " + str(exc)
            self.logq.put(("gateway_diagnostic", report))
        threading.Thread(target=worker, daemon=True).start()

    def restart_hotspot(self):
        """Only restart a SwitchNest-owned hotspot after confirmed service stop."""
        if self.hotspot_transition or self.pending_helper_start is not None or self.hotspot_restart_pending:
            self.status.set("Wait for the current hotspot operation to finish.")
            return
        if not self.auto_hotspot.get() or not self.hotspot_owned or not self.services_requested:
            messagebox.showinfo("Restart hotspot",
                "Safe restart requires a running SwitchNest-owned hotspot and automatic hotspot control. Start services first; a hotspot enabled manually in Windows will not be restarted.", parent=self)
            return
        if not messagebox.askyesno("Restart hotspot",
                "Disconnect all hotspot clients, stop SwitchNest services, and restart the hotspot? Your Switch 2 will need to reconnect.", parent=self):
            return
        self.hotspot_restart_pending = True
        self.stop_all()
        if self.services_requested and not self.hotspot_transition:
            self.hotspot_restart_pending = False
            self.status.set("Restart canceled: services could not be stopped.")

    def update_hotspot_wifi_controls(self):
        """Fail closed: Wi-Fi credentials can only be edited when tethering is confirmed OFF."""
        unlocked = self.last_tethering_state == "off" and not self.hotspot_transition and not self.services_requested
        widget_state = "normal" if unlocked else "disabled"
        for widget in (self.hotspot_ssid_entry, self.hotspot_password_entry, self.hotspot_wifi_apply_button):
            widget.configure(state=widget_state)
        self.hotspot_wifi_lock_status.set(
            "Wi-Fi settings are locked while the hotspot or services are running."
            if not unlocked else "")

    def apply_hotspot_wifi(self):
        if self.last_tethering_state != "off" or self.hotspot_transition or self.services_requested:
            messagebox.showwarning("Hotspot Wi-Fi settings locked",
                                   "Stop the hotspot and SwitchNest services before changing the Wi-Fi name or password.",
                                   parent=self)
            return
        # Recheck Windows state in the worker before writing; the backend also rejects active tethering.
        ssid = self.hotspot_ssid.get().strip()
        password = self.hotspot_password.get()
        try:
            hotspot_control.validate_access_point(ssid, password)
        except ValueError as exc:
            messagebox.showerror("Invalid Wi-Fi settings", str(exc), parent=self)
            return
        if not messagebox.askyesno("Change hotspot Wi-Fi",
                                   "Apply the new SSID and password? The hotspot must be stopped. Your Switch 2 will need to reconnect.",
                                   parent=self):
            return
        self.hotspot_password.set("")
        def worker():
            try:
                hotspot_control.configure_access_point(ssid, password)
                self.logq.put(("hotspot_info", "Current SSID: " + ssid))
                self.after(0, lambda: self.log("Windows Mobile Hotspot Wi-Fi settings updated. Reconnect Switch 2 using the new credentials."))
                self.after(0, lambda: messagebox.showwarning(
                    "Important: Verify offline hotspot first",
                    "Wi-Fi name/password updated successfully.\n\n"
                    "Before reconnecting your Switch 2, connect your phone to the new hotspot. "
                    "Turn OFF mobile data (4G/5G) and disable any other internet connection on your phone.\n\n"
                    "Verify that the phone has NO internet access through the hotspot. "
                    "If websites still load, do NOT connect your Switch 2 until the hotspot isolation is fixed.\n\n"
                    "A phone test is a precaution, not proof that all Switch 2 traffic is blocked.",
                    parent=self))
            except Exception as exc:
                error = str(exc)
                self.after(0, lambda: messagebox.showerror("Hotspot Wi-Fi settings", error, parent=self))
        threading.Thread(target=worker, daemon=True).start()

    def schedule_gateway_save(self, *_):
        """Debounce gateway edits; never persist partial or invalid addresses."""
        if self.gateway_save_job is not None:
            self.after_cancel(self.gateway_save_job)
        self.gateway_save_status.set("Gateway changed — checking and saving…")
        self.gateway_save_job = self.after(600, self.autosave_gateway)

    def autosave_gateway(self):
        self.gateway_save_job = None
        candidate = self.gateway.get().strip()
        try:
            address = str(ipaddress.IPv4Address(candidate))
            switch = str(ipaddress.IPv4Address(self.switch_ip.get().strip()))
            if address == switch:
                self.gateway_save_status.set("⚠ Gateway must differ from Switch 2 IP — not saved")
                return
        except ValueError:
            self.gateway_save_status.set("⚠ Invalid gateway address — not saved")
            return
        try:
            if address != load().get("gateway"):
                save(gateway=address)
                self.log("Hotspot gateway saved automatically: " + address)
                self.gateway_save_status.set("✓ Gateway updated and saved: " + address)
            else:
                self.gateway_save_status.set("✓ Gateway saved: " + address)
        except Exception as exc:
            self.gateway_save_status.set("⚠ Gateway save failed — retry editing the address")
            self.log("Gateway save failed: " + str(exc))

    def save_network(self):
        if self.validate():
            save(gateway=self.gateway.get(),switch_ip=self.switch_ip.get())
            self.log('Network settings saved (no passwords stored).')

    def detect_ip(self):
        gateway=self.gateway.get().strip()
        try:
            ipaddress.IPv4Address(gateway)
            entries=neighbours(gateway)
        except Exception as exc:
            messagebox.showerror('IP discovery failed',str(exc),parent=self)
            return
        if not entries:
            messagebox.showinfo('No devices detected','Reconnect the Switch 2 to the hotspot and retry. Discovery only sees devices in the Windows neighbour cache.',parent=self)
            return
        if len(entries)==1:
            self.switch_ip.set(entries[0]['ip'])
            self.log('Single neighbour found: '+entries[0]['ip']+' ('+entries[0]['mac']+'). Verify it is your Switch 2 before starting services.')
            return
        dialog=tk.Toplevel(self)
        dialog.title('Select Switch 2 IP — verify MAC/device')
        dialog.geometry('500x290')
        ttk.Label(dialog,text='Multiple devices found. Select your Switch 2:',padding=10).pack(anchor='w')
        lb=tk.Listbox(dialog)
        lb.pack(fill='both',expand=True,padx=10)
        for entry in entries:lb.insert('end',f"{entry['ip']}    {entry['mac']}    {entry['state']}")
        def choose():
            if lb.curselection():
                self.switch_ip.set(entries[lb.curselection()[0]]['ip'])
                dialog.destroy()
        ttk.Button(dialog,text='Use selected IP',command=choose).pack(pady=8)

    def save_hotspot_preference(self):
        save(auto_hotspot="true" if self.auto_hotspot.get() else "false")

    def toggle_services(self):
        """Single control: start when stopped; stop when running."""
        if self.hotspot_transition or self.pending_helper_start is not None:
            self.log("Service startup is already in progress; please wait.")
            return
        if self.services_requested or any(info.get('running') for info in self.helper_status.values()):
            self.stop_all()
        else:
            self.start_all()

    def update_service_toggle(self):
        running = any(info.get('running') for info in self.helper_status.values())
        # During initial helper elevation, keep Start available if the helper
        # has not yet accepted the requested start command.
        active = running or self.services_requested
        if hasattr(self, 'services_toggle'):
            self.services_toggle.configure(text='Stop services' if active else 'Start services')

    def refresh_dashboard(self):
        statuses=[]
        for name in ('DNS','HTTP','Bridge'):
            info=self.helper_status.get(name,{})
            statuses.append(f"{name}: {'running' if info.get('running') else 'stopped'}")
        # Hotspot presence is only verified by a manual Check hotspot operation.
        self.dashboard.set(' | '.join(statuses)+' | FTP: on demand | Hotspot: check manually')
        recovery = []
        for name in ('DNS', 'HTTP', 'Bridge'):
            count = self.restart_counts[name]
            last = self.last_recovery.get(name, 'never')
            recovery.append(f'{name}: {count} restarts (last: {last})')
        self.recovery_status.set('Auto-recovery: ' + ('ON' if self.auto_recover.get() else 'OFF') + ' | ' + ' | '.join(recovery))
        for name in ('DNS', 'HTTP', 'Bridge'):
            running = self.helper_status.get(name, {}).get('running', False)
            card = self.service_cards.get(name)
            if card:
                card.configure(text='RUNNING' if running else 'STOPPED',
                               fg=self.palette['accent'] if running else '#ff4d4f')
        self.update_service_toggle()
        self.after(1500,self.refresh_dashboard)

    def poll_hotspot(self):
        """Check for the configured gateway on a background thread; never touch Tk from worker."""
        if not self.hotspot_probe_pending:
            self.hotspot_probe_pending = True
            gateway = self.gateway.get().strip()
            def worker():
                try:
                    result = run_ps("Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop | "
                                    "Select-Object -ExpandProperty IPAddress")
                    addresses = result.stdout.splitlines()
                    state = ("gateway" if result.returncode == 0 and gateway in [x.strip() for x in addresses]
                             else "unknown" if result.returncode else "missing")
                except Exception:
                    state = "unknown"
                self.logq.put(("hotspot_probe", state))
            threading.Thread(target=worker, daemon=True).start()
        self.after(6000, self.poll_hotspot)

    def poll_tethering_state(self):
        """Read the actual WinRT tethering state without changing the network."""
        self.update_hotspot_wifi_controls()
        if not self.tethering_probe_pending and not self.hotspot_transition:
            self.tethering_probe_pending = True
            def worker():
                try:
                    enabled = hotspot_control.state()
                    self.logq.put(("tethering_state", enabled, ""))
                except Exception as exc:
                    self.logq.put(("tethering_state", None, str(exc)))
            threading.Thread(target=worker, daemon=True).start()
        self.after(15000, self.poll_tethering_state)

    def apply_tethering_state(self, enabled, error):
        self.tethering_probe_pending = False
        if self.hotspot_transition:
            return
        if error:
            if self.last_tethering_state != "unknown":
                self.log("[hotspot] WinRT tethering state unavailable: " + error)
            self.last_tethering_state = "unknown"
            self.update_hotspot_wifi_controls()
            return
        previous = self.last_tethering_state
        self.last_tethering_state = "on" if enabled else "off"
        self.update_hotspot_wifi_controls()
        if enabled:
            self.hotspot_off_alerted = False
            if previous == "off":
                self.log("[hotspot] Windows Mobile Hotspot returned to ON.")
            return
        # Never restart tethering blindly: doing so could expose the console
        # before Guard/DNS isolation is re-established.
        if self.services_requested and not self.stopping_services and not self.hotspot_off_alerted:
            self.hotspot_off_alerted = True
            self.status.set("Windows Mobile Hotspot switched OFF while services were active.")
            self.log("[hotspot] ALERT: Windows reports tethering OFF while SwitchNest services are active. "
                     "Automatic restart suppressed to preserve fail-closed isolation. "
                     "Check Windows Mobile Hotspot power saving and Wi-Fi adapter events.")
            messagebox.showwarning("Mobile Hotspot switched OFF",
                "Windows Mobile Hotspot turned OFF while SwitchNest services were running.\n\n"
                "SwitchNest did not automatically restart it, because offline isolation "
                "must be reverified before reconnecting your Switch 2.\n\n"
                "Check Mobile Hotspot > Power saving and Windows Wi-Fi adapter power management.",
                parent=self)

    def set_hotspot_indicator(self, state):
        self.hotspot_probe_pending = False
        if state == "gateway":
            message = "Hotspot gateway detected. Confirm Mobile Hotspot is ON in Windows Settings."
            color = self.palette["accent"]
            card_text = "Gateway detected"
        elif state == "missing":
            message = "Hotspot gateway not detected."
            color = "#f4be68"
            card_text = "Gateway missing"
        else:
            message = "Hotspot status could not be verified. Check Windows Mobile Hotspot Settings."
            color = "#f4be68"
            card_text = "Unknown"
        self.hotspot_indicator.set(message)
        self.service_cards["Hotspot"].configure(text=card_text, fg=color)

    def check(self):
        a = self.validate()
        if not a:
            return
        gateway, _ = a
        result = run_ps("Get-NetIPAddress -AddressFamily IPv4 | Select-Object InterfaceAlias,IPAddress | Format-Table -HideTableHeaders")
        self.log("Local IPv4 addresses:\n" + (result.stdout.strip() or result.stderr.strip()))
        self.status.set("Hotspot gateway present" if gateway in result.stdout else "Gateway not detected — enable Mobile Hotspot first")

    def offline(self):
        if self.helper_conn is None:
            self.ensure_helper()
            return
        result=self.helper_command('offline')
        if result and result.get('ok'):
            self.log('Forwarding configuration: '+result.get('output',''))
            self.log('Warning: forwarding disabled is not a complete firewall isolation policy.')
        else:
            messagebox.showwarning('Offline isolation','Forwarding change failed. Do not assume internet is blocked.',parent=self)

    def _cancel_helper_pending(self):
        self.pending_helper_start = None
        if self.pending_helper_timeout is not None:
            self.after_cancel(self.pending_helper_timeout)
            self.pending_helper_timeout = None
        self.services_toggle.configure(state='normal')

    def _helper_connected(self):
        if self.pending_helper_start is None:
            return
        args = self.pending_helper_start
        self._cancel_helper_pending()
        self.log('[helper] Elevation approved; continuing Start services automatically.')
        self._startup_step('Preparing hotspot and network services…')
        # Schedule on the Tk main loop, after the helper connection is established.
        self.after(0, lambda: self._start_validated(*args))

    def _helper_failed(self, reason):
        if self.pending_helper_start is not None:
            self._cancel_helper_pending()
            self.status.set('Service startup canceled: ' + reason)
            self._finish_startup_dialog()
        self.log('[helper] ' + reason)

    def _helper_wait_timeout(self):
        self.pending_helper_timeout = None
        if self.pending_helper_start is not None:
            self._helper_failed('Timed out waiting for elevated helper. Check the UAC prompt.')

    def _start_validated(self, gateway, switch):
        if self.helper_conn is None:
            self.status.set('Elevated helper is not connected; services not started.')
            self._finish_startup_dialog()
            return
        if not self.auto_hotspot.get():
            if not self._gateway_ready(gateway):
                self._finish_startup_dialog()
                messagebox.showerror('Hotspot not ready',
                    f'{gateway} is not assigned to this PC. Enable Windows Mobile Hotspot first.', parent=self)
                return
            self._start_helper_services(gateway, switch)
            return
        self.hotspot_transition = True
        self.hotspot_job += 1
        job = self.hotspot_job
        self.services_toggle.configure(state='disabled')
        self.status.set('Starting Windows Mobile Hotspot...')
        self._startup_step('Starting Windows Mobile Hotspot…')
        self.hotspot_timeout_id=self.after(100000,lambda j=job:self._hotspot_watchdog(j,'start'))
        def worker():
            changed = False
            try:
                try:
                    changed = hotspot_control.start()
                except hotspot_control.HotspotError as exc:
                    # WinRT sometimes reports a timeout after Windows already switched ON.
                    # Only recover if a fresh tethering-state query confirms ON.
                    if 'timed out' not in str(exc).lower():
                        raise
                    if not hotspot_control.state():
                        raise
                    changed = True
                if not hotspot_control.wait_gateway(gateway):
                    raise hotspot_control.HotspotError(
                        f'Hotspot gateway {gateway} was not assigned within 35 seconds. '
                        'Windows tethering may be ON, but the expected gateway is absent. '
                        'Offline services were not started.')
                if not hotspot_control.state():
                    raise hotspot_control.HotspotError(
                        'Hotspot gateway is present but Windows tethering state is OFF. '
                        'Offline services were not started.')
                self.logq.put(('hotspot_result', job, 'start', changed, gateway, switch, ''))
            except Exception as exc:
                self.logq.put(('hotspot_result', job, 'start', changed, gateway, switch, str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def ensure_helper(self):
        """Create authenticated loopback IPC; only the helper is elevated."""
        if self.helper_conn is not None:
            return True
        if self.helper_starting:
            self.log('Helper elevation is pending; approve the UAC prompt.')
            return False
        if not getattr(sys, 'frozen', False):
            helper_path = HERE / 'service_helper.py'
            executable = sys.executable
            params = [str(helper_path)]
        else:
            helper_path = Path(sys.executable).resolve().parent / 'SwitchNest-Service-Helper.exe'
            executable = str(helper_path)
            params = []
        if not helper_path.is_file():
            messagebox.showerror('Missing service helper', f'Cannot find {helper_path}. Keep the full extracted dist folder.', parent=self)
            return False
        token = secrets.token_bytes(32)
        listener = Listener(('127.0.0.1', 0), authkey=token)
        port = listener.address[1]
        params += ['--port', str(port), '--auth', token.hex(), '--main-exe', str(sys.executable if getattr(sys,'frozen',False) else HERE/'switchnest.py')]
        arguments = subprocess.list2cmdline(params)
        self.helper_listener = listener
        self.helper_starting = True
        def accept():
            try:
                conn = listener.accept()
                self.helper_conn = conn
                self.helper_ready = True
                self.log('[helper] Elevated service helper connected.')
                self.logq.put(('helper_connected',))
            except Exception as exc:
                self.logq.put(('helper_failed', 'Connection failed: '+str(exc)))
            finally:
                self.helper_starting = False
                try: listener.close()
                except Exception: pass
        threading.Thread(target=accept,daemon=True).start()
        rc=ctypes.windll.shell32.ShellExecuteW(None,'runas',str(executable),arguments,str(HERE),1)
        if rc <= 32:
            self.logq.put(('helper_failed', f'Elevation canceled or failed (code {rc}).'))
            self.helper_starting=False
            try: listener.close()
            except Exception: pass
            return False
        self.log('[helper] Approve the UAC prompt; services will start automatically after approval.')
        return False

    def helper_command(self, command, **kwargs):
        if self.helper_conn is None:
            return None
        try:
            with self.helper_lock:
                self.helper_conn.send({'command':command, **kwargs})
                timeout = 45 if command == 'start' else 3
                if not self.helper_conn.poll(timeout):
                    raise TimeoutError(f'Elevated helper did not respond within {timeout} seconds')
                response = self.helper_conn.recv()
            if not response.get('ok',False):
                self.log('[helper] '+response.get('error','Unknown error'))
            return response
        except (OSError,EOFError,TimeoutError) as exc:
            self.log('[helper] Lost connection: '+str(exc))
            self.helper_conn = None
            return None

    def _gateway_ready(self, gateway):
        try:
            result = run_ps('Get-NetIPAddress -AddressFamily IPv4 | Select-Object -ExpandProperty IPAddress')
            return result.returncode == 0 and gateway in result.stdout.splitlines()
        except (OSError, subprocess.TimeoutExpired):
            return False

    def _start_helper_services(self, gateway, switch):
        self._startup_step('Starting offline guard, DNS, HTTP and Bridge…')
        def worker():
            try:
                response = self.helper_command('start', gateway=gateway, switch_ip=switch)
                error = ''
            except Exception as exc:
                response = None
                error = str(exc)
            self.logq.put(('start_helper_result', response, error))
        threading.Thread(target=worker, daemon=True).start()

    def _show_startup_dialog(self):
        if self.startup_dialog is not None:
            return
        self.startup_pending = True
        popup = tk.Toplevel(self)
        self.startup_dialog = popup
        popup.title('Starting SwitchNest')
        popup.resizable(False, False)
        popup.transient(self)
        popup.protocol('WM_DELETE_WINDOW', lambda: None)
        popup.configure(bg=self.palette['panel'])
        tk.Label(popup, text='Starting SwitchNest services…',
                 bg=self.palette['panel'], fg=self.palette['fg'],
                 font=('Segoe UI', 13, 'bold')).pack(padx=26, pady=(22, 9))
        self.startup_message = tk.StringVar(value='Preparing DNS, HTTP and Bridge…')
        tk.Label(popup, textvariable=self.startup_message,
                 bg=self.palette['panel'], fg=self.palette['muted'],
                 font=('Segoe UI', 10)).pack(padx=26, pady=(0, 13))
        bar = ttk.Progressbar(popup, mode='indeterminate', length=290)
        bar.pack(padx=26, pady=(0, 22))
        bar.start(12)
        popup.update_idletasks()
        x=self.winfo_rootx()+max(0,(self.winfo_width()-popup.winfo_width())//2)
        y=self.winfo_rooty()+max(0,(self.winfo_height()-popup.winfo_height())//2)
        popup.geometry(f'+{x}+{y}')
        popup.grab_set()

    def _startup_step(self, message):
        if self.startup_message is not None:
            self.startup_message.set(message)

    def _finish_startup_dialog(self):
        self.startup_pending = False
        if self.startup_dialog is not None:
            try: self.startup_dialog.grab_release()
            except tk.TclError: pass
            self.startup_dialog.destroy()
            self.startup_dialog = None
            self.startup_message = None

    def _start_helper_result(self, response, error):
        if error or not response or not response.get('ok'):
            self._finish_startup_dialog()
            self.status.set('Offline guard or service startup failed; verify hotspot safety.')
            self.log('[offline] Startup failed: ' + (error or 'Helper did not confirm start'))
            if self.hotspot_owned:
                # Do not block Tk while stopping a hotspot after a failed start.
                def stop_failed_hotspot():
                    try:
                        hotspot_control.stop()
                        self.logq.put(('startup_safety_stop', ''))
                    except Exception as exc:
                        self.logq.put(('startup_safety_stop', str(exc)))
                threading.Thread(target=stop_failed_hotspot, daemon=True).start()
            else:
                messagebox.showerror('Offline protection',
                    'Service startup failed. A manually enabled hotspot may still have Internet access. '
                    'Turn off Mobile Hotspot manually before connecting Switch 2.', parent=self)
            return
        self.save_network()
        self.services_requested = True
        self.update_service_toggle()
        self.status.set('Services launched; verifying DNS, HTTP and Bridge health...')
        self._startup_step('Checking DNS, HTTP, Bridge and offline guard…')
        self.log('[helper] Services launched; waiting for health verification.')
        self.after(250, self._verify_startup_services)

    def _verify_startup_services(self):
        if not self.startup_pending:
            return
        def worker():
            try:
                response = self.helper_command('status', recover=False)
            except Exception as exc:
                response = {'ok': False, 'error': str(exc)}
            self.logq.put(('startup_verified', response))
        threading.Thread(target=worker, daemon=True).start()

    def _startup_verified(self, response):
        if not self.startup_pending:
            return
        if response and response.get('ok'):
            self.apply_helper_status(response)
            required = ('Guard', 'DNS', 'HTTP', 'Bridge')
            if all(self.helper_status.get(name, {}).get('running', False) for name in required):
                self._finish_startup_dialog()
                self.status.set('Services running: Guard, DNS, HTTP and Bridge. Verify offline isolation separately.')
                return
        self._finish_startup_dialog()
        self.status.set('Services launched, but readiness could not be confirmed. Check Diagnostics.')
        messagebox.showwarning('Service verification',
            'Startup was requested, but not all services were confirmed running. '
            'Check Diagnostics and verify offline isolation before connecting Switch 2.',
            parent=self)

    def start_all(self):
        if self.pending_helper_start is not None or self.hotspot_transition or self.startup_pending:
            self.log('Service startup is already in progress.')
            return
        args = self.validate()
        if not args:
            return
        self._show_startup_dialog()
        if self.helper_conn is None:
            self._startup_step('Waiting for Windows administrator approval…')
            self.pending_helper_start = args
            self.services_toggle.configure(state='disabled')
            self.status.set('Waiting for Windows administrator approval...')
            self.pending_helper_timeout = self.after(90000, self._helper_wait_timeout)
            self.ensure_helper()
            return
        self._start_validated(*args)

    def stop_all(self):
        response = self.helper_command('stop') if self.helper_conn else None
        if self.helper_conn and not (response and response.get('ok')):
            self.status.set('Unable to stop services; hotspot left unchanged.')
            return
        self.services_requested = False
        self.helper_status = {}
        self.update_service_toggle()
        if self.auto_hotspot.get() and self.hotspot_owned:
            self.hotspot_transition = True
            self.hotspot_job += 1
            job = self.hotspot_job
            self.services_toggle.configure(state='disabled')
            self.status.set('Stopping Windows Mobile Hotspot...')
            self.hotspot_timeout_id=self.after(45000,lambda j=job:self._hotspot_watchdog(j,'stop'))
            def worker():
                try:
                    hotspot_control.stop()
                    self.logq.put(('hotspot_result', job, 'stop', False, '', '', ''))
                except Exception as exc:
                    self.logq.put(('hotspot_result', job, 'stop', False, '', '', str(exc)))
            threading.Thread(target=worker, daemon=True).start()
        else:
            self.status.set('Services stopped. Existing Windows Mobile Hotspot left unchanged.')

    def _hotspot_watchdog(self,job,action):
        self.hotspot_timeout_id=None
        if job!=self.hotspot_job or not self.hotspot_transition:
            return
        # A hung WinRT call must not permanently disable the GUI.
        self.hotspot_job+=1
        self.hotspot_transition=False
        self.services_toggle.configure(state='normal')
        self.services_requested=False
        self.hotspot_restart_pending = False
        self.update_service_toggle()
        self.status.set('Mobile Hotspot '+action+' timed out. Check Windows Mobile Hotspot Settings before retrying.')
        self.log('[hotspot] '+action+' timed out; state is unknown. Confirm in Windows Settings.')
        if action == 'start': self._finish_startup_dialog()
        messagebox.showwarning('Mobile Hotspot timeout',
            'Windows did not finish the hotspot '+action+' operation. '
            'Check the hotspot state in Windows Settings before starting services again. '
            'Do not assume the Switch 2 is offline.',parent=self)

    def _hotspot_result(self, job, action, changed, gateway, switch, error):
        if job != self.hotspot_job:
            return
        self.hotspot_transition = False
        if self.hotspot_timeout_id is not None:
            self.after_cancel(self.hotspot_timeout_id)
            self.hotspot_timeout_id=None
        self.services_toggle.configure(state='normal')
        if error:
            if action == 'start': self._finish_startup_dialog()
            self.hotspot_restart_pending = False
            self.status.set('Windows Mobile Hotspot: ' + error)
            self.log('[hotspot] ' + error)
            if changed:
                self.hotspot_owned = True  # Preserve ownership if Windows started it.
            self.services_requested=False
            self.update_service_toggle()
            messagebox.showwarning('Mobile Hotspot', error + '\nYou can enable it manually in Windows Settings.', parent=self)
            return
        if action == 'start':
            self.hotspot_owned = changed
            self.helper_command('hotspot_owned', owned=changed) if self.helper_conn else None
            self.log('[hotspot] ' + ('Started by SwitchNest.' if changed else 'Already enabled; leaving ownership with Windows/user.'))
            self._start_helper_services(gateway, switch)
        else:
            self.hotspot_owned = False
            if self.helper_conn:
                self.helper_command('hotspot_owned', owned=False)
            self.status.set('SwitchNest services and SwitchNest-owned hotspot stopped.')
            self.log('[hotspot] Stopped SwitchNest-owned Mobile Hotspot.')
            if self.hotspot_restart_pending:
                self.hotspot_restart_pending = False
                self.status.set('Hotspot stopped; restarting services...')
                self.after(250, self.start_all)

    def monitor_services(self):
        """Never block Tk while waiting for elevated helper IPC."""
        if self.helper_conn and not self.helper_status_probe_pending:
            self.helper_status_probe_pending = True
            recover = bool(self.auto_recover.get())
            def worker():
                try:
                    response = self.helper_command('status', recover=recover)
                except Exception as exc:
                    self.logq.put('[helper] Status probe failed: ' + str(exc))
                    response = None
                self.logq.put(('helper_status_result', response))
            threading.Thread(target=worker, daemon=True).start()
        self.after(3000, self.monitor_services)

    def apply_helper_status(self, response):
        self.helper_status_probe_pending = False
        if not response or not response.get('ok'):
            return
        self.helper_status = response.get('services', {})
        self.services_requested = any(info.get('running') for info in self.helper_status.values())
        self.update_service_toggle()
        required = ('Guard', 'DNS', 'HTTP', 'Bridge')
        all_ready = all(self.helper_status.get(name, {}).get('running', False) for name in required)
        if all_ready and self.status.get() == 'Services launched; verifying DNS, HTTP and Bridge health...':
            self.refresh()
            self.status.set('All services running: Guard, DNS, HTTP and Bridge. Verify offline isolation with a phone.')
        for name, info in self.helper_status.items():
            self.restart_counts[name] = info.get('restarts', 0)
            self.last_recovery[name] = info.get('last_recovery', 'never')
        for line in response.get('events', []):
            self.log(line)

    def refresh_devices(self):
        if self.device_probe_pending:return
        self.device_probe_pending=True
        gateway=self.gateway.get()
        self.device_status.set('Reading observed hotspot devices…')
        def worker():
            try:
                devices=neighbours(gateway)
                error=''
            except Exception as exc:
                devices=[];error=str(exc)
            self.logq.put(('device_scan',devices,error))
        threading.Thread(target=worker,daemon=True).start()

    def show_devices(self,devices,error):
        if not hasattr(self,'device_list'):return
        for row in self.device_list.get_children():self.device_list.delete(row)
        if error:
            self.device_status.set('Device lookup unavailable: '+error[:120])
            return
        for index,item in enumerate(devices):
            ftp_state='FTP connected' if (self.ftp_panel.ftp and self.ftp_panel.ftp_healthy
                      and self.ftp_panel.host.get()==item['ip']) else 'Not verified'
            self.device_list.insert('', 'end',values=(item['ip'],item['mac'],item['state'],ftp_state),tags=('even' if index%2==0 else 'odd',))
        self.device_status.set(f'{len(devices)} observed device(s) · Neighbor entries are not proof of live association')

    def refresh(self):
        self.refresh_devices()
        parts = [f"{name}: {'running' if info.get('running') else 'stopped'}"
                 for name, info in self.helper_status.items()]
        self.status.set(" | ".join(parts) if parts else "No SwitchNest services running")

    def ftp(self):
        self.show_page("FTP Manager")


    def close(self):
        if self.shutdown_pending:
            return
        if self.ftp_panel.busy():
            messagebox.showinfo("Transfer active",
                "Cancel the FTP transfer and wait for it to stop before exiting.",parent=self)
            self.show_page("FTP Manager")
            return
        if self.pending_helper_start is not None:
            self._cancel_helper_pending()
        if self.gateway_save_job is not None:
            self.after_cancel(self.gateway_save_job)
            self.gateway_save_job = None
            self.autosave_gateway()
        self.shutdown_pending = True
        self.shutdown_dialog = tk.Toplevel(self)
        popup = self.shutdown_dialog
        popup.title("Closing SwitchNest")
        popup.resizable(False,False)
        popup.transient(self)
        popup.protocol("WM_DELETE_WINDOW",lambda:None)
        popup.configure(bg=self.palette["panel"])
        tk.Label(popup,text="Closing SwitchNest…",
                 font=("Segoe UI",13,"bold"),fg=self.palette["fg"],
                 bg=self.palette["panel"]).pack(padx=30,pady=(23,9))
        tk.Label(popup,text="Please wait while services are stopping.",
                 font=("Segoe UI",10),fg=self.palette["muted"],
                 bg=self.palette["panel"]).pack(padx=30,pady=(0,16))
        progress=ttk.Progressbar(popup,mode="indeterminate",length=300)
        progress.pack(padx=30,pady=(0,25))
        progress.start(12)
        popup.update_idletasks()
        x=self.winfo_rootx()+max(0,(self.winfo_width()-popup.winfo_width())//2)
        y=self.winfo_rooty()+max(0,(self.winfo_height()-popup.winfo_height())//2)
        popup.geometry(f"+{x}+{y}")
        popup.grab_set()
        self.ftp_panel.closing = True
        # Network shutdown can take several seconds; never block the Tk loop.
        threading.Thread(target=self._shutdown_worker,daemon=True).start()

    def _shutdown_worker(self):
        errors=[]
        if self.ftp_panel.ftp:
            try: self.ftp_panel.ftp.close()
            except Exception as exc: errors.append('FTP: '+str(exc))
        if self.helper_conn:
            try:
                response=self.helper_command("stop")
                if not response or not response.get("ok"):
                    errors.append('Services: stop was not confirmed')
            except Exception as exc:
                errors.append('Services: '+str(exc))
        if self.hotspot_owned and self.auto_hotspot.get():
            try: hotspot_control.stop()
            except Exception as exc: errors.append('Hotspot: '+str(exc))
        if self.helper_conn:
            try: self.helper_command("quit")
            except Exception as exc: errors.append('Helper: '+str(exc))
            try: self.helper_conn.close()
            except Exception: pass
        self.logq.put(('shutdown_finished',errors))

    def _finish_shutdown(self,errors):
        if self.shutdown_dialog:
            try: self.shutdown_dialog.grab_release()
            except tk.TclError: pass
            self.shutdown_dialog.destroy()
            self.shutdown_dialog = None
        if errors:
            messagebox.showwarning('SwitchNest shutdown',
                'SwitchNest could not confirm that every service stopped.\n\n'
                + '\n'.join(errors[:5])
                + '\n\nPlease check Windows services and hotspot status.',parent=self)
        self.destroy()

def enable_windows_dpi_awareness():
    """Opt in before creating Tk; Windows otherwise bitmap-scales the whole UI."""
    if os.name != "nt":
        return
    try:
        # Per-monitor V2: crisp text on mixed-DPI displays (Windows 10+).
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError, ValueError):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError, ValueError):
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except (AttributeError, OSError, ValueError):
                pass

def main():
    parser = argparse.ArgumentParser(description="SwitchNest Windows")
    parser.add_argument("--service", choices=tuple(SERVICE_MODULES))
    parser.add_argument("--log-file")
    options, remaining = parser.parse_known_args()
    if options.service:
        if remaining and remaining[0] == "--":
            remaining = remaining[1:]
        service_entry(options.service, remaining, options.log_file)
        return
    if os.name != "nt":
        raise SystemExit("SwitchNest Windows GUI must run on Windows.")
    if not claim_single_instance():
        ctypes.windll.user32.MessageBoxW(None, "SwitchNest is already running.", "SwitchNest Windows", 0x40)
        return
    enable_windows_dpi_awareness()
    App().mainloop()

if __name__ == "__main__":
    main()
