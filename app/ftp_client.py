"""Responsive FTP browser with background file transfers."""
import ftplib
import os
from pathlib import Path
import queue
import datetime
import time
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog
from ftp_transfer import Transfer, local_name
from settings import load, save
from ftp_icons import ICONS
import switch_ftp_discovery
from network import neighbours

class FTPPanel(ttk.Frame):
    def __init__(self, master, host, palette=None, gateway=None):
        super().__init__(master, style="FTP.TFrame")
        self.gateway_var = gateway
        self.ip_scan_active = False
        self.last_verified_ip = load().get('last_verified_ftp_ip', '')
        self.palette = palette or {"bg":"#10151e", "panel":"#1c2635", "panel2":"#223044",
                                   "fg":"#ecf3fa", "muted":"#a4b5c9", "accent":"#45c9b3",
                                   "border":"#334458"}
        self._configure_theme()
        self.file_icons = {name: tk.PhotoImage(master=self, data=encoded) for name, encoded in ICONS.items()}

        self.ftp = None
        self.transfer = None
        self.pending = []
        self.active_job = None
        self.completed_jobs = 0
        self.failed_jobs = 0
        self.history = []
        self.queue_paused = False
        self.ftp_healthy = False
        self.manual_disconnect = False
        self.entry_types = {}
        self.metadata = {}
        self.local_sort = ("name", False)
        self.remote_sort = ("name", False)
        self.local_back_stack = []
        self.local_forward_stack = []
        self.remote_back_stack = []
        self.remote_forward_stack = []
        self._navigation_locked = False
        self.job_rows = {}
        self.job_callbacks = {}
        self.job_options = {}
        self.job_sequence = 0
        self.active_job_id = None
        self.transfer_terminal = False
        self.last_progress = (0, None, 0)
        self.events = queue.Queue()
        self.closing = False
        self.auto_reconnect = tk.BooleanVar(value=True)
        self.reconnect_count = 0
        self.last_local_folder = prefs_folder = load().get('last_local_folder', '')
        self.last_remote_folder = load().get('last_remote_folder', '/')
        self.last_health_check = 0
        self.health_probe_active = False
        self.reconnect_after_id = None
        self.notification_after_id = None
        self.retry_jobs = []
        # Separate the controls row from the help row so the reminder does not
        # vertically shift Find Switch IP relative to Last IP and Connect.
        top = ttk.Frame(self, padding=(10,10,10,0), style="FTP.TFrame")
        top.pack(fill='x')
        prefs=load()
        self.host = tk.StringVar(value=prefs.get('ftp_host') or host)
        self.port = tk.StringVar(value=prefs.get('ftp_port','1337'))
        self.user = tk.StringVar(value=prefs.get('ftp_user','anonymous'))
        self.password = tk.StringVar(value='')
        for label, var, width in (('Host',self.host,18),('Port',self.port,6),('User',self.user,12),('Password',self.password,12)):
            ttk.Label(top,text=label, style="FTP.TLabel").pack(side='left')
            ttk.Entry(top,textvariable=var,width=width,show='*' if label=='Password' else '', style="FTP.TEntry").pack(side='left',padx=3)
        self.find_ip_button = ttk.Button(top, text='Find Switch IP', command=self.find_switch_ip, style="FTP.TButton")
        self.find_ip_button.pack(side='left', padx=5)
        self.last_ip_button = ttk.Button(top, text='Last IP', command=self.use_last_verified_ip, style='FTP.TButton')
        self.last_ip_button.pack(side='left', padx=3)
        self.connection_button = ttk.Button(top, text='Connect', command=self.toggle_connection, style="FTP.TButton")
        self.connection_button.pack(side='left', padx=5)
        self.connection_state = tk.StringVar(value='● Switch 2 FTP: Disconnected')
        self.connection_indicator = tk.Label(top, textvariable=self.connection_state, bg=self.palette['bg'], fg='#ef5350', font=('Segoe UI', 10, 'bold'))
        self.connection_indicator.pack(side='left', padx=8)
        reminder_row = tk.Frame(self, bg=self.palette['bg'])
        reminder_row.pack(fill='x', padx=12, pady=(3,5))
        reminder = tk.Label(
            reminder_row,
            text='Start the FTP server on your Switch 2 first, then click Find Switch IP.',
            bg='#173a46', fg='#d9f7f1', font=('Segoe UI', 9),
            padx=10, pady=5, anchor='w'
        )
        # Reserve the help row height; align to the actual button position
        # after layout, including DPI changes and window resizing.
        reminder_row.configure(height=reminder.winfo_reqheight())
        reminder_row.pack_propagate(False)
        def align_reminder(event=None):
            offset = self.find_ip_button.winfo_rootx() - reminder_row.winfo_rootx()
            width = reminder_row.winfo_width()
            x = max(0, min(offset, width - reminder.winfo_reqwidth()))
            reminder.place(x=x, y=0)
        top.bind('<Configure>', align_reminder, add='+')
        reminder_row.bind('<Configure>', align_reminder, add='+')
        self.find_ip_button.bind('<Configure>', align_reminder, add='+')
        reminder_row.after_idle(align_reminder)
        self.wifi_state = tk.StringVar(value='Wi-Fi: not checked')
        ttk.Label(self, textvariable=self.wifi_state, style='FTP.Path.TLabel').pack(anchor='w', padx=12)
        ttk.Checkbutton(self, text='Reconnect FTP automatically when a connection is lost', variable=self.auto_reconnect, style="FTP.TCheckbutton").pack(anchor='w',padx=12)
        self.path = tk.StringVar(value=self.last_remote_folder)
        # Two-pane browser: local Downloads on the left, Switch 2 FTP on the right.
        self.local_path = tk.StringVar(value=self.last_local_folder if os.path.isdir(self.last_local_folder) else self._downloads_folder())
        panes = ttk.Panedwindow(self, orient="horizontal", style="FTP.TPanedwindow")
        # Browser is packed after the fixed transfer footer.
        local_box = ttk.Frame(panes, style="FTP.Panel.TFrame", padding=10)
        remote_box = ttk.Frame(panes, style="FTP.Panel.TFrame", padding=10)
        panes.add(local_box, weight=1)
        panes.add(remote_box, weight=1)
        ttk.Label(local_box, text="THIS PC  /  FILE EXPLORER", style="FTP.Section.TLabel").pack(anchor="w", pady=(0, 8))
        local_address = ttk.Entry(local_box, textvariable=self.local_path, style="FTP.TEntry")
        local_address.pack(fill="x", pady=(0, 6))
        local_address.bind("<Return>", self.local_go)
        local_nav = ttk.Frame(local_box, style="FTP.Panel.TFrame")
        local_nav.pack(fill="x", pady=(0, 6))
        ttk.Button(local_nav, text="◀ Back", command=self.local_back, style="FTP.TButton").pack(side="left", padx=(0, 4))
        ttk.Button(local_nav, text="Forward ▶", command=self.local_forward, style="FTP.TButton").pack(side="left", padx=(0, 4))
        ttk.Button(local_nav, text="Up", command=self.local_up, style="FTP.TButton").pack(side="left", padx=(0, 5))
        ttk.Button(local_nav, text="Downloads", command=self.local_downloads, style="FTP.TButton").pack(side="left", padx=(0, 5))
        ttk.Button(local_nav, text="Browse...", command=self.local_browse, style="FTP.TButton").pack(side="left")
        ttk.Button(local_nav, text="Desktop", command=lambda: self._set_local_folder(str(Path.home() / 'Desktop')),
                   style="FTP.TButton").pack(side="left", padx=4)
        ttk.Button(local_nav, text="Documents", command=lambda: self._set_local_folder(str(Path.home() / 'Documents')),
                   style="FTP.TButton").pack(side="left", padx=4)
        self.local_filter = tk.StringVar()
        local_search_bar = ttk.Frame(local_box, style="FTP.Panel.TFrame")
        local_search_bar.pack(fill="x", pady=(0, 5))
        self.local_search = ttk.Entry(local_search_bar, textvariable=self.local_filter, style="FTP.TEntry")
        self.local_search.pack(side="left", fill="x", expand=True)
        ttk.Button(local_search_bar, text="Clear", command=lambda: self.local_filter.set(""),
                   style="FTP.TButton").pack(side="left", padx=(5, 0))
        ttk.Label(local_box, text="Filter PC filenames · Ctrl+F to search · Esc to clear",
                  style="FTP.Path.TLabel").pack(anchor="w")
        self.local_filter.trace_add("write", lambda *_: self.refresh_local())
        local_table = ttk.Frame(local_box, style="FTP.Panel.TFrame")
        local_table.pack(fill="both", expand=True)
        self.local_items = ttk.Treeview(local_table, columns=("name", "size", "type", "modified"), show="tree headings", height=6,
                                        selectmode="extended", style="FTP.Treeview")
        # The tree column owns BOTH the icon and filename. Keeping the filename
        # in a separate adjacent column caused image/text overlap on Windows DPI.
        self.local_items.configure(displaycolumns=("size", "type", "modified"))
        self.local_items.heading("#0", text="Name", command=lambda: self.sort_local("name"))
        self.local_items.column("#0", width=300, minwidth=170, stretch=True, anchor="w")
        for col, title, width in (("name", "Name", 235), ("size", "Size", 85), ("type", "Type", 85), ("modified", "Modified", 120)):
            self.local_items.heading(col, text=title, command=lambda c=col: self.sort_local(c))
            self.local_items.column(col, width=width, anchor="w", stretch=(col == "name"))
        self.local_items.pack(side="left", fill="both", expand=True)
        local_scroll = ttk.Scrollbar(local_table, orient="vertical", command=self.local_items.yview)
        local_scroll.pack(side="right", fill="y")
        self.local_items.configure(yscrollcommand=local_scroll.set)
        self.local_items.bind("<Double-1>", lambda event: self.local_open())
        self.local_items.bind("<Button-3>", self.local_context_menu)
        self.local_items.bind("<Delete>", lambda e: self.local_delete())
        self.local_items.bind("<F2>", lambda e: self.local_rename())
        self.local_items.bind("<F5>", lambda e: self.refresh_local())
        self.local_items.bind("<Control-a>", lambda e: self._select_all(self.local_items))
        self.local_items.bind("<Alt-Up>", lambda e: self.local_up())
        self.local_items.bind("<Control-f>", lambda e: self._focus_filter("local"))
        self.local_items.bind("<Escape>", lambda e: self._clear_filter("local"))
        self.local_search.bind("<Escape>", lambda e: self._clear_filter("local"))

        local_actions = ttk.Frame(local_box, style="FTP.Panel.TFrame")
        local_actions.pack(fill="x", pady=(8, 0))
        ttk.Button(local_actions, text="Upload to Switch 2  →", command=self.upload_local_selection,
                   style="FTP.Accent.TButton").pack(side="left", padx=(0, 8))
        ttk.Button(local_actions, text="Refresh PC", command=self.refresh_local,
                   style="FTP.TButton").pack(side="left")
        self.local_count = tk.StringVar(value="Loading PC files...")
        self.local_items.bind("<<TreeviewSelect>>", lambda e: self._selection_summary("local"), add="+")
        ttk.Label(local_box, textvariable=self.local_count, style="FTP.Path.TLabel").pack(anchor="w", pady=(5, 0))
        ttk.Label(remote_box, text="NINTENDO SWITCH 2  /  FTP", style="FTP.Section.TLabel").pack(anchor="w", pady=(0, 8))
        remote_address = ttk.Entry(remote_box, textvariable=self.path, style="FTP.TEntry")
        remote_address.pack(fill="x", pady=(0, 6))
        remote_address.bind("<Return>", self.remote_go)
        remote_nav = ttk.Frame(remote_box, style="FTP.Panel.TFrame")
        remote_nav.pack(fill="x", pady=(0, 6))
        ttk.Button(remote_nav, text="◀ Back", command=self.remote_back, style="FTP.TButton").pack(side="left", padx=(0, 4))
        ttk.Button(remote_nav, text="Forward ▶", command=self.remote_forward, style="FTP.TButton").pack(side="left", padx=(0, 4))
        ttk.Button(remote_nav, text="Home", command=self.remote_home, style="FTP.TButton").pack(side="left", padx=(0, 4))
        ttk.Button(remote_nav, text="Up", command=self.up, style="FTP.TButton").pack(side="left", padx=(0, 5))
        ttk.Button(remote_nav, text="Refresh", command=self.refresh, style="FTP.TButton").pack(side="left", padx=(0, 5))
        ttk.Button(remote_nav, text="/switch", command=lambda: self._remote_navigate('/switch'),
                   style="FTP.TButton").pack(side="left", padx=4)
        self.remote_filter = tk.StringVar()
        remote_search_bar = ttk.Frame(remote_box, style="FTP.Panel.TFrame")
        remote_search_bar.pack(fill="x", pady=(0, 5))
        self.remote_search = ttk.Entry(remote_search_bar, textvariable=self.remote_filter, style="FTP.TEntry")
        self.remote_search.pack(side="left", fill="x", expand=True)
        ttk.Button(remote_search_bar, text="Clear", command=lambda: self.remote_filter.set(""),
                   style="FTP.TButton").pack(side="left", padx=(5, 0))
        ttk.Label(remote_box, text="Filter Switch filenames · Ctrl+F to search · Esc to clear",
                  style="FTP.Path.TLabel").pack(anchor="w")
        self.remote_filter.trace_add("write", lambda *_: self.render_remote_cache())
        table_frame = ttk.Frame(remote_box, style="FTP.Panel.TFrame")
        table_frame.pack(fill="both", expand=True)
        columns = ("name", "size", "type", "modified")
        self.items = ttk.Treeview(table_frame, columns=columns, show="tree headings", height=6, selectmode="extended", style="FTP.Treeview")
        for col, title, width in (("name", "Name", 235), ("size", "Size", 85), ("type", "Type", 85), ("modified", "Modified", 120)):
            self.items.heading(col, text=title, command=lambda c=col: self.sort_remote(c))
            self.items.column(col, width=width, anchor="w", stretch=(col == "name"))
        self.items.configure(displaycolumns=("size", "type", "modified"))
        self.items.heading("#0", text="Name", command=lambda: self.sort_remote("name"))
        self.items.column("#0", width=300, minwidth=170, stretch=True, anchor="w")
        scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.items.yview)
        self.items.configure(yscrollcommand=scrollbar.set)
        self.items.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        remote_actions = ttk.Frame(remote_box, style="FTP.Panel.TFrame")
        remote_actions.pack(fill="x", pady=(8, 0))
        ttk.Button(remote_actions, text="←  Download to PC", command=self.download_to_local,
                   style="FTP.Accent.TButton").pack(side="left", padx=(0, 8))
        ttk.Button(remote_actions, text="New folder", command=self.mkdir,
                   style="FTP.TButton").pack(side="left", padx=(0, 8))
        
        self.items.bind("<Double-1>", lambda event: self.open_item())
        self.items.bind("<Delete>", lambda event: self.delete_selected())
        self.items.bind("<Button-3>", self.remote_context_menu)
        self.items.bind("<F2>", lambda e: self.rename_item())
        self.items.bind("<F5>", lambda e: self.refresh())
        self.items.bind("<Control-a>", lambda e: self._select_all(self.items))
        self.items.bind("<Alt-Up>", lambda e: self.up())
        self.items.bind("<Control-f>", lambda e: self._focus_filter("remote"))
        self.items.bind("<Escape>", lambda e: self._clear_filter("remote"))
        self.remote_search.bind("<Escape>", lambda e: self._clear_filter("remote"))

        self.remote_cache = []
        self.remote_count = tk.StringVar(value="0 items")
        ttk.Label(remote_box, textvariable=self.remote_count, style="FTP.Path.TLabel").pack(anchor="w", pady=(5, 0))
        self.items.bind("<<TreeviewSelect>>", lambda e: self._selection_summary("remote"), add="+")
        self._setup_drag_drop()
        self._setup_panel_drag_drop()
        self.refresh_local()
        footer = ttk.Frame(self, style="FTP.TFrame")
        footer.pack(side="bottom", fill="x")
        self.health_label=tk.StringVar(value='FTP: disconnected')
        self.notice = tk.StringVar(value='')
        ttk.Label(footer, textvariable=self.notice, style="FTP.Notice.TLabel").pack(anchor='w', padx=12)
        ttk.Label(footer,textvariable=self.health_label,padding=(12,2), style="FTP.TLabel").pack(anchor='w')
        # Transfer-only controls: file operations live in the appropriate panel's
        # context menu and keyboard shortcuts, avoiding redundant global actions.
        actions = ttk.Frame(footer, padding=(12, 3, 12, 5), style="FTP.TFrame")
        actions.pack(fill="x")
        self.controls = []
        left_controls = ttk.Frame(actions, style="FTP.TFrame")
        left_controls.pack(side="left")
        right_controls = ttk.Frame(actions, style="FTP.TFrame")
        right_controls.pack(side="right")
        self.cancel_button = ttk.Button(left_controls, text="Cancel transfer",
                                        command=self.cancel, state="disabled",
                                        style="FTP.TButton")
        self.cancel_button.pack(side="left", padx=(0, 6))
        self.queue_pause_button = ttk.Button(left_controls, text="Pause queue",
                                             command=self.toggle_queue_pause,
                                             style="FTP.TButton")
        self.queue_pause_button.pack(side="left", padx=(0, 6))
        ttk.Button(left_controls, text="Retry failed", command=self.retry_failed,
                   style="FTP.TButton").pack(side="left")
        ttk.Button(right_controls, text="Transfer history", command=self.show_history,
                   style="FTP.TButton").pack(side="right")
        ttk.Button(right_controls, text="Remove selected waiting",
                   command=self.remove_waiting_transfer,
                   style="FTP.TButton").pack(side="right", padx=(0, 6))
        self.queue_label = tk.StringVar(value="Queue: 0 waiting | 0 completed | 0 failed")
        queue_area = ttk.Frame(footer, style="FTP.TFrame", padding=(12, 0))
        queue_area.pack(fill="x")
        queue_header = ttk.Frame(queue_area, style="FTP.TFrame")
        queue_header.pack(fill="x")
        ttk.Label(queue_header, text="TRANSFERS", style="FTP.TLabel").pack(side="left")
        self.queue_tree = ttk.Treeview(queue_area, columns=("file", "direction", "progress", "speed", "eta", "state"), show="headings", height=3, style="FTP.Queue.Treeview")
        for col, label, width in (("file", "File", 240), ("direction", "Direction", 85), ("progress", "Progress", 90), ("speed", "Speed", 90), ("eta", "ETA", 80), ("state", "Status", 110)):
            self.queue_tree.heading(col, text=label)
            self.queue_tree.column(col, width=width, stretch=(col == "file"))
        queue_scroll = ttk.Scrollbar(queue_area, orient="vertical", command=self.queue_tree.yview)
        queue_scroll.pack(side="right", fill="y")
        self.queue_tree.configure(yscrollcommand=queue_scroll.set)
        self.queue_tree.pack(fill="x", pady=(3, 2))
        self.queue_empty = tk.StringVar(value="No transfers yet — drag files between panels or use Upload / Download")
        ttk.Label(queue_area, textvariable=self.queue_empty, style="FTP.TLabel").pack(anchor="w", pady=(2, 3))
        ttk.Label(footer, textvariable=self.queue_label, padding=(12, 0), style="FTP.TLabel").pack(anchor="w")
        self.progress=ttk.Progressbar(footer,mode='determinate',maximum=100,style='FTP.Horizontal.TProgressbar')
        self.progress.pack(fill='x',padx=12,pady=(2,4))
        self.status=tk.StringVar(value='Ready')
        ttk.Label(footer,textvariable=self.status,padding=(12,2), style="FTP.TLabel").pack(anchor='w')
        panes.pack(fill="both", expand=True, padx=10, pady=(4, 6))
        self.after(100,self.pump)
        self.after(15000, self.health_tick)

    def _configure_theme(self):
        """Match SwitchNest's dark Control Center without changing FTP operations."""
        c = self.palette
        style = ttk.Style(self)
        style.configure("FTP.TFrame", background=c["bg"])
        style.configure("FTP.Notice.TLabel", background=c["bg"], foreground=c["accent"], font=("Segoe UI", 10, "bold"))
        style.configure("FTP.Panel.TFrame", background=c["panel"])
        style.configure("FTP.Section.TLabel", background=c["panel"], foreground=c["accent"], font=("Segoe UI", 10, "bold"))
        style.configure("FTP.Path.TLabel", background=c["panel"], foreground=c["muted"], font=("Segoe UI", 9))
        style.configure("FTP.Accent.TButton", background=c["accent"], foreground="#10252b", font=("Segoe UI", 10, "bold"), padding=(12, 8), borderwidth=0)
        style.map("FTP.Accent.TButton", background=[("active", "#71dfcf")])
        style.configure("FTP.TLabel", background=c["bg"], foreground=c["fg"], font=("Segoe UI", 10))
        style.configure("FTP.TEntry", fieldbackground=c["panel2"], foreground=c["fg"],
                        insertcolor=c["fg"], bordercolor=c["border"], padding=6)
        style.configure("FTP.TButton", background=c["panel2"], foreground=c["fg"],
                        font=("Segoe UI", 10), padding=(12, 9), borderwidth=0)
        style.map("FTP.TButton", background=[("active", c["border"]), ("pressed", c["accent"])],
                  foreground=[("disabled", c["muted"])])
        style.configure("FTP.TCheckbutton", background=c["bg"], foreground=c["fg"], font=("Segoe UI", 10))
        style.map("FTP.TCheckbutton", background=[("active", c["bg"])], foreground=[("active", c["fg"])])
        style.configure("FTP.Treeview", background=c["panel"], fieldbackground=c["panel"],
                        foreground=c["fg"], rowheight=38, borderwidth=0, font=("Segoe UI", 12))
        style.map("FTP.Treeview", background=[("selected", c["accent"])],
                  foreground=[("selected", "#10252b")])
        style.configure("FTP.Treeview.Heading", background=c["panel2"], foreground=c["fg"],
                        relief="flat", font=("Segoe UI", 11, "bold"), padding=(9, 9))
        style.map("FTP.Treeview.Heading", background=[("active", c["border"])])
        style.configure("FTP.Queue.Treeview", background=c["panel"], fieldbackground=c["panel"],
                        foreground=c["fg"], rowheight=30, borderwidth=0, font=("Segoe UI", 10))
        style.map("FTP.Queue.Treeview", background=[("selected", c["accent"])],
                  foreground=[("selected", "#10252b")])
        style.configure("FTP.Vertical.TScrollbar", background=c["panel2"], troughcolor=c["bg"],
                        arrowcolor=c["fg"], borderwidth=0)
        style.configure("FTP.Horizontal.TProgressbar", background=c["accent"], troughcolor=c["panel2"],
                        borderwidth=0)

    @staticmethod
    def _downloads_folder():
        """Use the actual Windows Downloads known folder, including redirected paths."""
        if os.name == "nt":
            try:
                import ctypes
                import uuid
                from ctypes import wintypes
                # FOLDERID_Downloads: {374DE290-123F-4565-9164-39C4925E467B}
                folder_id = uuid.UUID("374de290-123f-4565-9164-39c4925e467b")
                guid_bytes = folder_id.bytes_le
                guid = (ctypes.c_byte * 16).from_buffer_copy(guid_bytes)
                result = ctypes.c_wchar_p()
                shell32 = ctypes.windll.shell32
                shell32.SHGetKnownFolderPath.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
                shell32.SHGetKnownFolderPath.restype = ctypes.c_long
                hr = shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(result))
                if hr == 0 and result.value and os.path.isdir(result.value):
                    path = result.value
                    ctypes.windll.ole32.CoTaskMemFree(ctypes.cast(result, ctypes.c_void_p))
                    return path
                if result.value:
                    ctypes.windll.ole32.CoTaskMemFree(ctypes.cast(result, ctypes.c_void_p))
            except Exception:
                pass
        home = Path.home()
        for candidate in (home / "Downloads", home / "OneDrive" / "Downloads", home):
            if candidate.is_dir():
                return str(candidate)
        return str(home)

    @staticmethod
    def _icon_type(filename, is_dir=False):
        if is_dir:
            return "folder"
        ext = Path(filename).suffix.casefold()
        if ext in {".nro", ".nsp", ".nca", ".nso", ".kip", ".elf"}:
            return "homebrew"
        if ext in {".zip", ".7z", ".rar", ".tar", ".gz", ".xz"}:
            return "archive"
        if ext in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg"}:
            return "image"
        if ext in {".mp4", ".mkv", ".avi", ".mov", ".webm"}:
            return "video"
        if ext in {".mp3", ".flac", ".wav", ".ogg", ".aac", ".m4a"}:
            return "audio"
        if ext in {".txt", ".md", ".json", ".ini", ".cfg", ".xml", ".pdf", ".doc", ".docx", ".log"}:
            return "document"
        return "file"

    def _focus_filter(self, side):
        search = self.local_search if side == "local" else self.remote_search
        search.focus_set()
        search.select_range(0, tk.END)
        return "break"

    def _clear_filter(self, side):
        (self.local_filter if side == "local" else self.remote_filter).set("")
        (self.local_items if side == "local" else self.items).focus_set()
        return "break"

    @staticmethod
    def _restore_selection(tree, names):
        """Restore only visible matching rows; never select a different file."""
        for iid in tree.get_children():
            if tree.item(iid, "text") in names:
                tree.selection_add(iid)

    def refresh_local(self):
        """Local listing, independent from FTP; preserve a consistent sorted view."""
        folder = self.local_path.get()
        previous_selection = {self.local_items.item(iid, "text") for iid in self.local_items.selection()}
        self.local_items.delete(*self.local_items.get_children())
        try:
            with os.scandir(folder) as scan:
                entries = list(scan)
            rows = []
            needle = self.local_filter.get().casefold().strip()
            for entry in entries:
                if needle and needle not in entry.name.casefold():
                    continue
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                    stat = entry.stat(follow_symlinks=False)
                    kind = "Folder" if is_dir else (Path(entry.name).suffix.lower().lstrip(".").upper() or "File")
                    icon = ""
                    rows.append((is_dir, entry.name, stat.st_size, stat.st_mtime, (icon + entry.name, "—" if is_dir else self._format_size(stat.st_size), kind, datetime.datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"))))
                except OSError:
                    rows.append((False, entry.name, -1, 0, (entry.name, "—", "Unavailable", "—")))
            key, reverse = self.local_sort
            index = {"name": 1, "size": 2, "type": None, "modified": 3}
            if key == "type":
                rows.sort(key=lambda r: (r[4][2].casefold(), r[1].casefold()), reverse=reverse)
            else:
                rows.sort(key=lambda r: (r[index[key]].casefold() if key == "name" else r[index[key]]), reverse=reverse)
            # Folders first when sorting by name; do not reorder size/date sorts.
            if key == "name": rows.sort(key=lambda r: not r[0])
            for row in rows:
                self.local_items.insert("", "end", text=row[1], values=row[4],
                                        image=self.file_icons[self._icon_type(row[1], row[0])])
            self._restore_selection(self.local_items, previous_selection)
            self._selection_summary("local")
        except OSError as exc:
            self.local_count.set(f"Cannot open PC folder: {exc}")
            self.local_items.insert("", "end", text="Folder unavailable — click Browse...", values=("Folder unavailable — click Browse...", "", "", ""))

    @staticmethod
    def _row_name(display):
        """Strip only our own visual prefix, never mutate the actual filename."""
        return display[2:] if display.startswith(("📁 ", "📄 ")) else display

    @staticmethod
    def _select_all(tree):
        tree.selection_set(tree.get_children())
        return "break"

    def _selection_summary(self, side):
        tree = self.local_items if side == "local" else self.items
        output = self.local_count if side == "local" else self.remote_count
        count = len(tree.get_children())
        selected = tree.selection()
        if selected:
            total = 0
            for iid in selected:
                values = tree.item(iid, "values")
                if side == "local" and values:
                    name = self._row_name(values[0])
                    try:
                        path = os.path.join(self.local_path.get(), name)
                        if os.path.isfile(path): total += os.path.getsize(path)
                    except OSError: pass
                elif side == "remote" and values:
                    info = self.metadata.get(str(values[0]).rsplit('/', 1)[-1], {})
                    try: total += int(info.get('size', 0))
                    except (ValueError, TypeError): pass
            output.set(f"{count} visible · {len(selected)} selected · {self._format_size(total)} selected")
        else:
            output.set(f"{count} visible · 0 selected")

    def sort_local(self, col):
        self.local_sort = (col, not self.local_sort[1] if self.local_sort[0] == col else False)
        self.refresh_local()

    def sort_remote(self, col):
        self.remote_sort = (col, not self.remote_sort[1] if self.remote_sort[0] == col else False)
        self.remote_cache = self._sort_remote_rows(self.remote_cache)
        self.render_remote_cache()

    def _set_local_folder(self, folder, remember=True):
        folder = os.path.abspath(os.path.expandvars(os.path.expanduser(folder)))
        if not os.path.isdir(folder):
            messagebox.showwarning("PC folder", "Folder does not exist: " + folder, parent=self)
            return
        previous = self.local_path.get()
        if remember and previous != folder:
            self.local_back_stack.append(previous)
            self.local_forward_stack.clear()
        self.local_path.set(folder)
        self.refresh_local()
        save(last_local_folder=folder)

    def local_go(self, event=None):
        self._set_local_folder(self.local_path.get(), remember=False)

    def local_back(self):
        if self.local_back_stack:
            target = self.local_back_stack.pop()
            self.local_forward_stack.append(self.local_path.get())
            self._set_local_folder(target, remember=False)

    def local_forward(self):
        if self.local_forward_stack:
            target = self.local_forward_stack.pop()
            self.local_back_stack.append(self.local_path.get())
            self._set_local_folder(target, remember=False)

    def local_downloads(self):
        self._set_local_folder(self._downloads_folder())

    def local_browse(self):
        folder = filedialog.askdirectory(title="Choose PC folder", initialdir=self.local_path.get(), parent=self)
        if folder:
            self._set_local_folder(folder)

    def local_up(self):
        current = self.local_path.get()
        parent = os.path.dirname(os.path.normpath(current))
        if parent and parent != current:
            self._set_local_folder(parent)

    def local_open(self):
        selected = self.local_items.selection()
        if not selected:
            return
        name = self._row_name(self.local_items.item(selected[0], "values")[0])
        candidate = os.path.join(self.local_path.get(), name)
        if os.path.isdir(candidate):
            self._set_local_folder(candidate)

    def upload_local_selection(self):
        selected = self.local_items.selection()
        if not selected:
            messagebox.showinfo("Select PC files", "Select files in the left panel first.", parent=self)
            return
        paths = [os.path.join(self.local_path.get(), self._row_name(self.local_items.item(i, "values")[0])) for i in selected]
        files = [p for p in paths if os.path.isfile(p)]
        folders = [p for p in paths if os.path.isdir(p)]
        if folders:
            self._queue_folders(folders)
        if files:
            self._queue_uploads(files)

    def download_to_local(self):
        if not self.ftp:
            messagebox.showwarning("Not connected", "Connect to FTP first.", parent=self)
            return
        names = self.selected_many()
        if not names:
            messagebox.showinfo("Select Switch files", "Select files in the right panel first.", parent=self)
            return
        folder = self.local_path.get()
        accepted = []
        for name in names:
            try:
                safe_name = local_name(name.rstrip("/").rsplit("/", 1)[-1])
            except ValueError:
                self.notify("Skipped a filename unsupported on Windows")
                continue
            target = os.path.join(folder, safe_name)
            if os.path.exists(target):
                messagebox.showwarning("Skipped existing file", "File already exists: " + target, parent=self)
                continue
            accepted.append((name, target))
        if accepted and not messagebox.askyesno("Download files", f"Download {len(accepted)} file(s) to {folder}?", parent=self):
            return
        for name, target in accepted:
            self.start_transfer("download", self._safe_remote(name), target)

    def busy(self):
        return bool(self.pending) or (self.transfer is not None and not self.transfer.done.is_set())

    def selected_many(self):
        return [self._row_name(self.items.item(iid,'values')[0]) for iid in self.items.selection()]

    def _setup_drag_drop(self):
        try:
            from tkinterdnd2 import TkinterDnD, DND_FILES
            TkinterDnD._require(self)
            TkinterDnD.DnDWrapper.drop_target_register(self.items, DND_FILES)
            TkinterDnD.DnDWrapper.dnd_bind(self.items,'<<Drop>>',self._on_drop)
            self.drop_enabled=True
        except (ImportError, RuntimeError, tk.TclError) as exc:
            self.drop_enabled=False
            self.status_note='Drag/drop unavailable: '+str(exc)

    def _setup_panel_drag_drop(self):
        """In-app drag gesture from one Treeview to the other; Explorer DnD remains separate."""
        self._drag_origin = None
        self._drag_start = None
        for tree, side in ((self.local_items, 'local'), (self.items, 'remote')):
            tree.bind('<ButtonPress-1>', lambda e, side=side: self._drag_begin(e, side), add='+')
            tree.bind('<ButtonRelease-1>', lambda e, side=side: self._drag_end(e, side), add='+')

    def _drag_begin(self, event, side):
        tree = self.local_items if side == 'local' else self.items
        row = tree.identify_row(event.y)
        self._drag_origin = (side, row) if row else None
        self._drag_start = (event.x_root, event.y_root)

    def _drag_end(self, event, side):
        origin = self._drag_origin
        start = self._drag_start
        self._drag_origin = None
        self._drag_start = None
        if not origin or not start or abs(event.x_root-start[0]) + abs(event.y_root-start[1]) < 12:
            return
        source, row = origin
        # Determine destination by absolute pointer coordinates, even if release
        # is delivered to the source widget by Tk's mouse grab.
        target = self.items if source == 'local' else self.local_items
        x, y = target.winfo_pointerxy()
        tx, ty = target.winfo_rootx(), target.winfo_rooty()
        if not (tx <= x < tx + target.winfo_width() and ty <= y < ty + target.winfo_height()):
            return
        if source == 'local':
            if row not in self.local_items.selection(): self.local_items.selection_set(row)
            self.upload_local_selection()
        else:
            if row not in self.items.selection(): self.items.selection_set(row)
            self.download_to_local()

    def _on_drop(self,event):
        try:
            paths=self.tk.splitlist(event.data)
            files=[p for p in paths if os.path.isfile(p)]
            folders=[p for p in paths if os.path.isdir(p)]
            if files:self._queue_uploads(files)
            if folders:self._queue_folders(folders)
            if not files and not folders:messagebox.showwarning('Drag and drop','No supported files or folders were dropped.',parent=self)
        except Exception as exc:
            messagebox.showerror('Drop failed',str(exc),parent=self)
        return 'copy'

    def _queue_status(self):
        active=1 if self.transfer and not self.transfer.done.is_set() else 0
        self.queue_label.set(f'Queue: {len(self.pending)} waiting | {active} active | {self.completed_jobs} completed | {self.failed_jobs} failed')
        if hasattr(self, 'queue_empty'):
            self.queue_empty.set('' if self.queue_tree.get_children() else 'No transfers yet — drag files between panels or use Upload / Download')

    def guard(self):
        if self.busy() or getattr(self, 'health_probe_active', False):
            messagebox.showinfo('Transfer active','Wait for the transfer or cancel it first.',parent=self)
            return False
        return True

    def _open_ftp(self, preserve_path=None):
        ftp = ftplib.FTP()
        try:
            ftp.connect(self.host.get(), int(self.port.get()), timeout=8)
            username = self.user.get()
            ftp.login(username, self.password.get())
            ftp.set_pasv(True)
            peer = ftp.sock.getpeername()
            ftp.switchnest_endpoint = (peer[0], peer[1], username)
            if preserve_path and preserve_path != '/':
                ftp.cwd(preserve_path)
            return ftp
        except Exception:
            try: ftp.close()
            except Exception: pass
            raise

    def remember_verified_ip(self, ip):
        """Persist only an FTP-banner-verified address, never a neighbour guess."""
        self.last_verified_ip = ip
        save(last_verified_ftp_ip=ip)

    def use_last_verified_ip(self):
        if not self.last_verified_ip or self.busy():
            return
        self.host.set(self.last_verified_ip)
        self.status.set('Using last verified FTP IP ' + self.last_verified_ip + ' — press Connect')

    def find_switch_ip(self):
        """Reuse Homebrew's bounded FTP probe and observed-neighbour fallback."""
        if self.ip_scan_active or self.busy():
            return
        try:
            port = int(self.port.get())
            if not 1 <= port <= 65535:
                raise ValueError()
        except ValueError:
            messagebox.showwarning('Invalid FTP port', 'Enter a port between 1 and 65535.', parent=self)
            return
        gateway = self.gateway_var.get() if self.gateway_var is not None else '192.168.137.1'
        current = self.host.get() or self.last_verified_ip
        self.ip_scan_active = True
        self.find_ip_button.configure(state='disabled')
        self.status.set('Finding Switch 2 FTP on the local hotspot...')
        self.wifi_state.set('Wi-Fi: scanning hotspot neighbours')
        def worker():
            try:
                found = switch_ftp_discovery.discover_ftp(current, port, gateway=gateway)
                try:
                    observed = neighbours(gateway)
                except (OSError, ValueError, RuntimeError):
                    observed = []
                self.emit('ip_scan', found, observed)
            except Exception as exc:
                self.emit('ip_scan_error', str(exc))
        threading.Thread(target=worker, daemon=True).start()

    def choose_switch_ip(self, devices, verified=False):
        dialog = tk.Toplevel(self)
        dialog.title('Choose Switch 2 IP')
        dialog.geometry('520x300')
        ttk.Label(dialog, text=('Select the FTP server:' if verified else
                  'Observed hotspot devices are not verified as Switch 2.'),
                  padding=10).pack(anchor='w')
        entries = tk.Listbox(dialog, height=7)
        entries.pack(fill='both', expand=True, padx=12, pady=6)
        for device in devices:
            entries.insert('end',f"{device['ip']}    {device.get('mac','')}    {device.get('state','')}")
        def select():
            if not entries.curselection():
                return
            ip = devices[entries.curselection()[0]]['ip']
            self.host.set(ip)
            if verified:
                self.remember_verified_ip(ip)
            self.status.set(('FTP verified at ' if verified else 'Selected unverified device ') +
                            ip + ' — press Connect')
            dialog.destroy()
        ttk.Button(dialog, text='Use selected IP', command=select).pack(pady=10)
        dialog.transient(self.winfo_toplevel())
        dialog.grab_set()

    def toggle_connection(self):
        if self.ftp and self.ftp_healthy:
            self.disconnect()
        else:
            self.connect()

    def update_connection_ui(self, connected, reason=''):
        self.connection_button.configure(text='Disconnect' if connected else 'Connect')
        self.connection_state.set('● Switch 2 FTP: Connected' if connected else '● Switch 2 FTP: Disconnected')
        self.connection_indicator.configure(fg='#45c98b' if connected else '#ef5350')
        if not connected:
            self.health_label.set('FTP: disconnected — check Switch 2 IP address; DHCP may assign a different IP')
            if reason:
                self.notice.set('Connection lost. Verify Switch 2 IP in its network settings, update Host, then Connect.')

    def disconnect(self):
        if not self.guard():
            return
        self.manual_disconnect = True
        old, self.ftp = self.ftp, None
        self.ftp_healthy = False
        if old:
            try: old.close()
            except Exception: pass
        self.status.set('FTP disconnected by user')
        self.update_connection_ui(False)

    def _reconnect(self):
        """Reconnect on demand, without replaying destructive FTP commands."""
        if self.manual_disconnect or not self.auto_reconnect.get():
            return False
        previous = self.path.get()
        old, self.ftp = self.ftp, None
        if old:
            try: old.close()
            except Exception: pass
        try:
            new_ftp = self._open_ftp(previous)
        except Exception as exc:
            self.ftp_healthy = False
            self.update_connection_ui(False, str(exc))
            self.status.set('FTP reconnect failed: ' + str(exc))
            return False
        old = self.ftp
        self.ftp = new_ftp
        if old:
            try: old.close()
            except Exception: pass
        self.reconnect_count += 1
        self.status.set(f'FTP reconnected ({self.reconnect_count})')
        self.ftp_healthy=True
        self.health_label.set('FTP: connected (recovered)')
        self.update_connection_ui(True)
        return True

    def recover_connection(self):
        if self.closing or self.busy(): return
        if self._reconnect():
            self.notify('FTP connection restored')
            self.refresh()

    def _read_operation(self, callback):
        """Retry only idempotent read/navigation operations on connection loss."""
        try:
            return callback()
        except (EOFError, OSError, ftplib.error_temp, ftplib.error_reply, ftplib.error_proto) as exc:
            if self._reconnect():
                return callback()
            raise exc

    def connect(self):
        if self.health_probe_active or (self.transfer is not None and not self.transfer.done.is_set()):return
        if self.pending and not self.queue_paused:return
        old, self.ftp = self.ftp, None
        if old:
            try: old.close()
            except Exception: pass
        self.manual_disconnect = False
        try:
            new_ftp = self._open_ftp()
            if self.ftp:
                try:self.ftp.close()
                except Exception:pass
            self.ftp = new_ftp
            self.remote_back_stack.clear()
            self.remote_forward_stack.clear()
            save(ftp_host=self.host.get(),ftp_port=self.port.get(),ftp_user=self.user.get())
            self.remember_verified_ip(self.host.get())
            self.status.set("FTP connected to " + self.host.get())
            if self.last_remote_folder not in ('', '/'):
                try:
                    self.ftp.cwd(self.last_remote_folder)
                except ftplib.all_errors:
                    self.ftp.cwd('/')
            self.ftp_healthy=True
            self.health_label.set('FTP: connected')
            self.update_connection_ui(True)
            self.refresh()
        except Exception as e:
            self.ftp_healthy = False
            self.update_connection_ui(False, str(e))
            messagebox.showerror('FTP connection failed', str(e) + '\\n\\nCheck the Switch 2 IP address. It may change when reconnecting to the hotspot.', parent=self)

    def selected(self):
        names=self.selected_many()
        return names[0] if names else None

    @staticmethod
    def _format_size(value):
        try:
            n=int(value)
            for unit in ('B','KiB','MiB','GiB','TiB'):
                if n < 1024 or unit=='TiB':return f'{n:.0f} {unit}' if unit=='B' else f'{n:.1f} {unit}'
                n/=1024
        except (TypeError,ValueError):return '—'

    @staticmethod
    def _format_date(value):
        try:return datetime.datetime.strptime(value[:14],'%Y%m%d%H%M%S').strftime('%Y-%m-%d %H:%M')
        except (TypeError,ValueError):return '—'

    def _listing(self):
        current=self.ftp.pwd()
        metadata={}
        # A complete MLSD response supplies names and metadata in one data
        # connection. Fall back to NLST/LIST for homebrew server compatibility.
        try:
            entries = list(self.ftp.mlsd())
            usable = [(name, facts) for name, facts in entries
                      if facts.get('type') not in ('cdir', 'pdir') and name not in ('.', '..')]
            if usable and all(facts.get('type') in ('file', 'dir') for name, facts in usable):
                return current, [name for name, facts in usable], {
                    name.rsplit('/',1)[-1]: facts for name, facts in usable}
            metadata = {name.rsplit('/',1)[-1]: facts for name, facts in usable
                        if facts.get('type') in ('file', 'dir')}
        except (*ftplib.all_errors, AttributeError, ValueError) as exc:
            if isinstance(exc, (OSError, EOFError, ftplib.error_temp, ftplib.error_reply, ftplib.error_proto)):
                raise
        names=self.ftp.nlst()
        if any(name.rsplit('/',1)[-1] not in metadata for name in names):
            lines = []
            self.ftp.retrlines('LIST', lines.append)
            for line in lines:
                fields = line.split(maxsplit=8)
                if len(fields) == 9 and fields[0][:1] in ('d', '-'):
                    metadata.setdefault(fields[8], {'type': 'dir' if fields[0][0] == 'd' else 'file', 'size': fields[4]})
        return current,names,metadata

    @staticmethod
    def _remote_display_name(path):
        """Show just the entry name; retain the complete FTP path for actions."""
        return str(path).rstrip('/').rsplit('/', 1)[-1] or '/'

    @staticmethod
    def _remote_folders_first(rows):
        """Stable folder-first grouping regardless of selected sort column."""
        return sorted(rows, key=lambda row: row[2][2] != 'Folder')

    def refresh(self):
        if not self.ftp or not self.guard():return
        try:
            current,entries,metadata=self._read_operation(self._listing)
            self.path.set(current)
            save(last_remote_folder=current)
            self.metadata=metadata
            for iid in self.items.get_children():self.items.delete(iid)
            rows=[]
            for item in entries:
                facts=metadata.get(item.rsplit('/',1)[-1],{})
                kind = "Folder" if facts.get('type') == 'dir' else (Path(item).suffix.lower().lstrip('.').upper() or "File")
                icon = ""
                size=self._format_size(facts.get('size'))
                modified=self._format_date(facts.get('modify'))
                rows.append((item, facts, (icon + item, size, kind, modified)))
            rows = self._sort_remote_rows(rows)
            self.remote_cache = rows
            needle = self.remote_filter.get().casefold().strip()
            for item, facts, values in rows:
                if needle and needle not in self._remote_display_name(item).casefold(): continue
                self.items.insert('',tk.END,text=self._remote_display_name(item),values=values,
                                  image=self.file_icons[self._icon_type(item, values[2] == 'Folder')])
            self._selection_summary("remote")
        except Exception as e:
            old, self.ftp = self.ftp, None
            if old:
                try: old.close()
                except Exception: pass
            self.ftp_healthy=False
            self.update_connection_ui(False, str(e))
            self.health_label.set('FTP: error — '+str(e)[:75])
            messagebox.showerror('FTP error',str(e),parent=self)

    def _sort_remote_rows(self, rows):
        key, reverse = self.remote_sort
        if key == 'size':
            rows.sort(key=lambda r: int(r[1].get('size', -1)) if str(r[1].get('size', '')).isdigit() else -1, reverse=reverse)
        elif key == 'modified':
            rows.sort(key=lambda r: r[1].get('modify', ''), reverse=reverse)
        elif key == 'type':
            rows.sort(key=lambda r: (r[2][2].casefold(), r[0].casefold()), reverse=reverse)
        else:
            rows.sort(key=lambda r: r[0].casefold(), reverse=reverse)
        rows = self._remote_folders_first(rows)
        return rows

    def render_remote_cache(self):
        if not hasattr(self, 'items'): return
        previous_selection = {self.items.item(iid, "text") for iid in self.items.selection()}
        self.items.delete(*self.items.get_children())
        needle = self.remote_filter.get().casefold().strip()
        for item, facts, values in self.remote_cache:
            if needle and needle not in self._remote_display_name(item).casefold(): continue
            self.items.insert('', tk.END, text=self._remote_display_name(item), values=values,
                              image=self.file_icons[self._icon_type(item, values[2] == 'Folder')])
        self._restore_selection(self.items, previous_selection)
        self._selection_summary("remote")

    def notify(self, message):
        self.notice.set(message)
        if self.notification_after_id:
            self.after_cancel(self.notification_after_id)
        self.notification_after_id = self.after(6500, lambda: self.notice.set(''))

    def retry_failed(self):
        if not self.retry_jobs:
            self.notify('No failed transfers to retry')
            return
        jobs = self.retry_jobs[:]
        self.retry_jobs.clear()
        queued = 0
        for job, endpoint, protect in jobs:
            direction, remote, local = job
            if direction == 'download' and os.path.lexists(local):
                continue
            if not self.ftp or self.ftp.switchnest_endpoint != endpoint:
                self.retry_jobs.append((job, endpoint, protect))
                continue
            self.start_transfer(direction, remote, local, protect_destination=protect)
            queued += 1
        self.notify(f'Requeued {queued} failed transfer(s). Reconnect to the original server to retry others.')

    def open_item(self):
        if not self.ftp or not self.guard():return
        item=self.selected()
        if item:
            try:self._remote_navigate(item)
            except ftplib.error_perm:messagebox.showinfo('File','Select Download to copy this file.',parent=self)

    def up(self):
        if self.ftp and self.guard():
            try:self._remote_navigate('..')
            except Exception as e:messagebox.showerror('FTP error',str(e),parent=self)

    def _remote_navigate(self, destination, remember=True):
        if not self.ftp or not self.guard(): return
        previous = self.ftp.pwd()
        self._read_operation(lambda: self.ftp.cwd(destination))
        current = self.ftp.pwd()
        if remember and previous != current:
            self.remote_back_stack.append(previous)
            self.remote_forward_stack.clear()
        self.refresh()

    def remote_go(self, event=None):
        target = self.path.get()
        if not target.startswith('/'):
            messagebox.showwarning('FTP path', 'Use an absolute FTP path beginning with /', parent=self)
            return
        try: self._remote_navigate(target)
        except Exception as exc: messagebox.showerror('FTP navigation', str(exc), parent=self)

    def remote_home(self):
        try: self._remote_navigate('/')
        except Exception as exc: messagebox.showerror('FTP navigation', str(exc), parent=self)

    def remote_back(self):
        if self.remote_back_stack and self.ftp:
            target = self.remote_back_stack[-1]
            try:
                current = self.ftp.pwd()
                self._remote_navigate(target, remember=False)
                self.remote_back_stack.pop()
                self.remote_forward_stack.append(current)
            except Exception as exc: messagebox.showerror('FTP navigation', str(exc), parent=self)

    def remote_forward(self):
        if self.remote_forward_stack and self.ftp:
            target = self.remote_forward_stack[-1]
            try:
                current = self.ftp.pwd()
                self._remote_navigate(target, remember=False)
                self.remote_forward_stack.pop()
                self.remote_back_stack.append(current)
            except Exception as exc: messagebox.showerror('FTP navigation', str(exc), parent=self)

    def _context_menu(self, event, tree, actions):
        iid = tree.identify_row(event.y)
        if iid and iid not in tree.selection(): tree.selection_set(iid)
        menu = tk.Menu(self, tearoff=False, background=self.palette['panel2'],
                       foreground=self.palette['fg'], activebackground=self.palette['accent'])
        for label, callback in actions:
            if label == '-': menu.add_separator()
            else: menu.add_command(label=label, command=callback)
        try: menu.tk_popup(event.x_root, event.y_root)
        finally: menu.grab_release()

    def local_context_menu(self, event):
        self._context_menu(event, self.local_items, [
            ('Open folder', self.local_open), ('Upload to Switch 2', self.upload_local_selection),
            ('-', None), ('New folder', self.local_mkdir), ('Rename', self.local_rename),
            ('Delete', self.local_delete), ('Refresh', self.refresh_local),
            ('Clear search', lambda: self.local_filter.set(''))])

    def remote_context_menu(self, event):
        self._context_menu(event, self.items, [
            ('Open folder', self.open_item), ('Download to PC folder', self.download_to_local),
            ('-', None), ('New folder', self.mkdir), ('Rename', self.rename_item),
            ('Delete selected', self.delete_selected), ('Refresh', self.refresh),
            ('Clear search', lambda: self.remote_filter.set(''))])

    def _local_selected_path(self):
        selected = self.local_items.selection()
        if not selected: return None
        return os.path.join(self.local_path.get(), self._row_name(self.local_items.item(selected[0], 'values')[0]))

    def local_mkdir(self):
        name = simpledialog.askstring('New PC folder', 'Folder name:', parent=self)
        if not name: return
        if name in ('.', '..') or any(c in name for c in '<>:"/\\|?*'):
            messagebox.showerror('Invalid name', 'Enter a valid Windows folder name.', parent=self)
            return
        try: os.mkdir(os.path.join(self.local_path.get(), name)); self.refresh_local()
        except OSError as exc: messagebox.showerror('New folder failed', str(exc), parent=self)

    def local_rename(self):
        path = self._local_selected_path()
        if not path or not os.path.exists(path): return
        name = simpledialog.askstring('Rename PC item', 'New name:', initialvalue=os.path.basename(path), parent=self)
        if not name or name == os.path.basename(path): return
        if name in ('.', '..') or any(c in name for c in '<>:"/\\|?*'):
            messagebox.showerror('Invalid name', 'Enter a valid Windows filename.', parent=self); return
        target = os.path.join(self.local_path.get(), name)
        if os.path.exists(target):
            messagebox.showwarning('Rename', 'Target already exists.', parent=self); return
        try: os.rename(path, target); self.refresh_local()
        except OSError as exc: messagebox.showerror('Rename failed', str(exc), parent=self)

    def local_delete(self):
        path = self._local_selected_path()
        if not path or not os.path.exists(path): return
        if os.path.isdir(path):
            messagebox.showinfo('PC folders', 'Local folder deletion is disabled for safety.', parent=self)
            return
        if not messagebox.askyesno('Delete PC file', f'Permanently delete this local file?\n\n{path}', icon='warning', default='no', parent=self): return
        try: os.remove(path); self.refresh_local()
        except OSError as exc: messagebox.showerror('Delete failed', str(exc), parent=self)

    def start_transfer(self,direction,remote,local,on_progress=None,on_complete=None,on_error=None,reuse_connection=False,protect_destination=False):
        """Append one job; the queue executes transfers sequentially in background threads."""
        if not self.ftp or not self.ftp_healthy:
            if on_error:
                on_error('Connect to the original FTP server before queuing a transfer.')
            else:
                self.notify('Connect to FTP first.')
            return
        job = (direction, remote, local)
        self.pending.append(job)
        self.job_sequence += 1
        row_id = str(self.job_sequence)
        self.job_rows[row_id] = job
        self.job_options[row_id] = (self.ftp.switchnest_endpoint, protect_destination)
        if any(cb is not None for cb in (on_progress,on_complete,on_error)):
            self.job_callbacks[row_id] = (on_progress,on_complete,on_error)
        self.queue_tree.insert("", "end", iid=row_id,
                               values=(os.path.basename(remote), direction.title(), "0%", "—", "—", "Waiting"))
        self._queue_status()
        self._start_next()

    def _start_next(self):
        if self.transfer is not None or not self.pending or self.closing or self.queue_paused or self.health_probe_active:return
        if not self.ftp or not self.ftp_healthy:
            self.status.set('FTP disconnected — reconnect before continuing the queue')
            return
        direction,remote,local=self.pending[0]
        candidate=(direction,remote,local)
        self.active_job_id = next((row_id for row_id, job in self.job_rows.items()
                                   if job == candidate and self.queue_tree.exists(row_id)
                                   and self.queue_tree.set(row_id, "state") == "Waiting"), None)
        if self.active_job_id is None:
            raise RuntimeError("Queued transfer row missing")
        endpoint,protect=self.job_options[self.active_job_id]
        if endpoint != self.ftp.switchnest_endpoint:
            self.active_job_id = None
            self.queue_paused = True
            self.queue_pause_button.configure(text='Resume queue')
            self.status.set('Queue belongs to a different FTP endpoint. Reconnect to it or remove the waiting jobs.')
            return
        self.pending.pop(0)
        self.active_job=candidate
        self.transfer_terminal=False
        self.queue_tree.set(self.active_job_id, "state", "Active")
        # Keep the latest 100 visible rows.
        finished = [row_id for row_id in self.queue_tree.get_children()
                    if self.queue_tree.set(row_id, "state") not in ("Waiting", "Active")]
        for old in finished[:-100]:
            self.queue_tree.delete(old)
            self.job_rows.pop(old, None)
            self.job_options.pop(old, None)
        host,port,username=endpoint
        self.transfer=Transfer(host,port,username,'',direction,remote,local,self.emit,
                               existing_ftp=self.ftp,protect_destination=protect)
        self.progress.configure(mode='determinate',value=0)
        self.status.set(f'{direction.capitalize()} started: {os.path.basename(remote)}')
        for b in self.controls:
            # Keep transfer buttons available to append jobs, disable mutations while queue runs.
            b.configure(state='normal' if b.cget('text') in ('Download','Upload','Upload files') else 'disabled')
        self.cancel_button.configure(state='normal')
        self.transfer.start()
        self._queue_status()

    def _safe_remote(self,item):
        current=self.path.get().rstrip('/')
        if item in ('','.','..') or '\x00' in item or '\\' in item:
            raise ValueError('Invalid remote filename')
        if item.startswith('/'):
            if current and not item.startswith(current+'/'):
                raise ValueError('Remote item outside current directory')
            return item
        if '/' in item:raise ValueError('Unexpected path in filename')
        return current+'/'+item

    def download(self):
        if not self.ftp:return
        names=self.selected_many()
        if not names:return
        if len(names)==1:
            item=names[0]
            try:
                default_name=local_name(item.rstrip('/').rsplit('/',1)[-1])
            except ValueError:
                default_name='download'
            local=filedialog.asksaveasfilename(initialfile=default_name,parent=self)
            if not local:return
            jobs=[(item,local)]
        else:
            folder=filedialog.askdirectory(title='Choose download folder',parent=self)
            if not folder:return
            jobs=[]
            for item in names:
                try:
                    jobs.append((item,os.path.join(folder,local_name(item.rstrip('/').rsplit('/',1)[-1]))))
                except ValueError:
                    self.notify('Skipped a filename unsupported on Windows')
        accepted=[]
        for item,local in jobs:
            if os.path.exists(local):
                messagebox.showwarning('Skipped existing file',f'File already exists: {local}',parent=self)
                continue
            accepted.append((item,local))
        if not accepted:return
        for item,local in accepted:
            self.start_transfer('download',self._safe_remote(item),local)

    def upload(self):
        if not self.ftp:return
        local=filedialog.askopenfilename(parent=self)
        if local:self._queue_uploads([local])

    def upload_many(self):
        if not self.ftp:return
        paths=filedialog.askopenfilenames(parent=self,title='Select files to upload')
        self._queue_uploads(paths)

    def upload_folder(self):
        if not self.ftp:return
        folder=filedialog.askdirectory(title='Select folder to upload recursively',parent=self)
        if folder:self._queue_folders([folder])

    def _queue_folders(self,folders):
        if not self.ftp:
            messagebox.showwarning('Not connected','Connect to FTP first.',parent=self)
            return
        if not self.guard():return
        folders=[os.path.abspath(p) for p in folders if os.path.isdir(p)]
        if not folders:return
        count=sum(len(files) for root,dirs,files in (entry for folder in folders for entry in os.walk(folder)))
        if not messagebox.askyesno('Upload folders',f'Upload {len(folders)} folder(s), containing {count} file(s)?\n\nExisting files will not be replaced.',default='no',parent=self):return
        base=self.path.get().rstrip('/')
        # Folder creation uses the browsing connection and is not replayed on error.
        # Build the complete directory tree before enqueuing transfers.
        try:
            jobs=[]
            for folder in folders:
                parent=os.path.dirname(folder)
                for root,dirs,files in os.walk(folder):
                    rel=os.path.relpath(root,parent).replace(os.sep,'/')
                    parts=rel.split('/')
                    current=base
                    for part in parts:
                        if part in ('','.','..'):raise ValueError('Unsafe folder name')
                        current+='/'+part
                        try:self.ftp.mkd(current)
                        except ftplib.error_perm as exc:
                            # Check existence; do not silently ignore permission errors.
                            original=self.ftp.pwd()
                            try:self.ftp.cwd(current)
                            except ftplib.all_errors:raise exc
                            finally:self.ftp.cwd(original)
                    for name in files:
                        local=os.path.join(root,name)
                        if os.path.isfile(local):jobs.append((current+'/'+name,local))
            for remote,local in jobs:self.start_transfer('upload',remote,local)
            self.status.set('Recursive folder uploads queued')
        except Exception as exc:messagebox.showerror('Folder upload failed',str(exc),parent=self)

    def _queue_uploads(self,paths):
        if not self.ftp:
            messagebox.showwarning('Not connected','Connect to FTP first.',parent=self)
            return
        paths=[str(p) for p in paths if os.path.isfile(p)]
        if not paths:return
        destination=self.path.get().rstrip('/') or '/'
        if not messagebox.askyesno('Confirm upload',f'Queue {len(paths)} file(s) for upload to {destination}?\n\nExisting filenames will be skipped.',default='no',parent=self):return
        for local in paths:
            remote=destination.rstrip('/')+'/'+os.path.basename(local)
            self.start_transfer('upload',remote,local)

    def delete_batch(self):
        if not self.ftp or not self.guard():return
        names=self.selected_many()
        if not names:return
        try:
            paths=[self._safe_remote(n) for n in names]
            directories=[p for p in paths if self._is_directory(p)]
            if directories:
                messagebox.showwarning('Batch delete','Batch deletion supports files only. Select empty folders individually.\n\n'+ '\n'.join(directories[:5]),parent=self)
                return
            if not messagebox.askyesno('Permanently delete selected files',f'Delete {len(paths)} selected file(s) permanently?\n\nThis cannot be undone.',icon='warning',default='no',parent=self):return
            successes=[]; failures=[]
            for remote in paths:
                try:self.ftp.delete(remote);successes.append(remote)
                except Exception as exc:failures.append(f'{remote}: {exc}')
            self.status.set(f'Batch deletion: {len(successes)} deleted, {len(failures)} failed')
            self.refresh()
            if failures:messagebox.showwarning('Batch deletion errors','\n'.join(failures[:10]),parent=self)
        except Exception as exc:messagebox.showerror('Batch deletion failed',str(exc),parent=self)

    def remove_waiting_transfer(self):
        """Remove selected waiting jobs only; never interrupt the active transfer."""
        removed = 0
        for row_id in self.queue_tree.selection():
            if not self.queue_tree.exists(row_id) or self.queue_tree.set(row_id, "state") != "Waiting":
                continue
            job = self.job_rows.pop(row_id, None)
            if job is None:
                continue
            try:
                self.pending.remove(job)
            except ValueError:
                continue
            self.queue_tree.delete(row_id)
            self.job_options.pop(row_id,None)
            self.job_callbacks.pop(row_id,None)
            removed += 1
        if removed:
            self.notify(f"Removed {removed} waiting transfer(s)")
        self._queue_status()

    def toggle_queue_pause(self):
        self.queue_paused=not self.queue_paused
        if not self.queue_paused:self._start_next()
        self.status.set('Queue paused (current transfer continues)' if self.queue_paused else 'Queue resumed')
        self.queue_pause_button.configure(text='Resume queue' if self.queue_paused else 'Pause queue')

    def show_history(self):
        win=tk.Toplevel(self);win.title('Transfer history — current session');win.geometry('800x350')
        cols=('time','result','direction','remote','details')
        tree=ttk.Treeview(win,columns=cols,show='headings')
        for col,width in zip(cols,(140,85,90,280,200)):
            tree.heading(col,text=col.capitalize());tree.column(col,width=width)
        tree.pack(fill='both',expand=True,padx=10,pady=10)
        for item in self.history:tree.insert('',tk.END,values=item)
        ttk.Label(win,text='Session-only history; no passwords or file contents stored.', style="FTP.TLabel").pack(anchor='w',padx=10)

    def delete_selected(self):
        # No batch destructive actions: existing single-item confirmation remains required.
        if len(self.selected_many())>1:
            messagebox.showinfo('Delete','Select one item at a time for confirmed deletion.',parent=self)
            return
        self.delete_file()

    def mkdir(self):
        if not self.ftp or not self.guard():return
        name=simpledialog.askstring('New folder','Folder name:',parent=self)
        if name:
            try:self.ftp.mkd(name);self.refresh()
            except Exception as e:messagebox.showerror('FTP error',str(e),parent=self)

    def _selected_remote(self):
        """Normalize a selection returned by NLST; reject traversal and other folders."""
        item = self.selected()
        if not item:
            raise ValueError('Select an item first.')
        current = self.ftp.pwd()
        if item in ('.', '..') or '\\' in item or '\x00' in item:
            raise ValueError('Unsafe remote filename')
        if item.startswith('/'):
            if not (item.startswith(current.rstrip('/') + '/') or current == '/'):
                raise ValueError('Selected item is outside the current folder')
            remote = item
        else:
            if '/' in item:
                raise ValueError('Unexpected path in selected filename')
            remote = current.rstrip('/') + '/' + item
        if remote in ('', '/') or remote.rstrip('/') == current.rstrip('/'):
            raise ValueError('Cannot modify the current directory')
        return remote

    def _is_directory(self, remote):
        current = self.ftp.pwd()
        try:
            self.ftp.cwd(remote)
            return True
        except ftplib.error_perm:
            return False
        finally:
            self.ftp.cwd(current)

    def rename_item(self):
        if not self.ftp or not self.guard():return
        try:
            remote = self._selected_remote()
            old_name = remote.rsplit('/',1)[-1]
            new_name = simpledialog.askstring('Rename', 'New name (in the same folder):', initialvalue=old_name, parent=self)
            if new_name is None:return
            if not new_name or new_name in ('.','..') or '/' in new_name or '\\' in new_name or '\x00' in new_name:
                raise ValueError('Enter a valid filename without path separators.')
            if new_name == old_name:return
            target = remote.rsplit('/',1)[0] + '/' + new_name
            if not messagebox.askyesno('Confirm rename', f'Rename\n{remote}\nto\n{target}?\n\nAn existing target may be replaced on some FTP servers.', default='no', parent=self):return
            # RNFR/RNTO is not retried: network errors may occur after rename succeeded.
            self.ftp.rename(remote, target)
            self.status.set('Renamed: '+target)
            self.refresh()
        except Exception as exc:messagebox.showerror('Rename failed',str(exc),parent=self)

    def delete_folder(self):
        if not self.ftp or not self.guard():return
        try:
            remote = self._selected_remote()
            if not self._is_directory(remote):
                messagebox.showwarning('Delete empty folder','Select a folder, not a file.',parent=self)
                return
            if not messagebox.askyesno('Delete empty folder',f'Permanently remove this EMPTY folder?\n\n{remote}\n\nNo files or subfolders will be deleted.',icon='warning',default='no',parent=self):return
            # RMD only removes empty directories on conforming FTP servers.
            self.ftp.rmd(remote)
            self.status.set('Removed empty folder: '+remote)
            self.refresh()
        except Exception as exc:messagebox.showerror('Delete folder failed (folder must be empty)',str(exc),parent=self)

    def delete_file(self):
        """Delete one selected regular remote file; never delete folders or recursively."""
        if not self.ftp or not self.guard():
            return
        item = self.selected()
        if not item:
            messagebox.showinfo('Delete file', 'Select a file first.', parent=self)
            return
        try:
            current = self.ftp.pwd()
            # nlst() may return full paths or bare names. Reject parent traversal.
            if item in ('.', '..') or '\\' in item or '\x00' in item:
                raise ValueError('Unsafe remote filename')
            if item.startswith('/'):
                remote = item
                if not (remote.startswith(current.rstrip('/') + '/') or current == '/'):
                    raise ValueError('Selected file is outside the current folder')
            else:
                if '/' in item:
                    raise ValueError('Unexpected path in selected filename')
                remote = current.rstrip('/') + '/' + item
            # Reject directories: do not allow accidental folder deletion.
            is_directory = False
            try:
                self.ftp.cwd(remote)
                is_directory = True
            except ftplib.error_perm:
                pass
            finally:
                self.ftp.cwd(current)
            if is_directory:
                messagebox.showwarning('Delete file', 'This is a folder. Folder deletion is not supported.', parent=self)
                return
            if not messagebox.askyesno('Permanently delete file',
                    f'Delete this file from your Switch 2?\n\n{remote}\n\nThis cannot be undone.',
                    icon='warning', default='no', parent=self):
                return
            self.ftp.delete(remote)
            self.status.set('Deleted: ' + remote)
            self.refresh()
        except Exception as exc:
            messagebox.showerror('Delete failed', str(exc), parent=self)

    def health_tick(self):
        if self.closing: return
        if self.ftp and not self.busy() and not self.health_probe_active:
            self.health_probe_active = True
            def check():
                try:
                    self.ftp.voidcmd('NOOP')
                    self.emit('health_ok')
                except (OSError, EOFError, *ftplib.all_errors) as exc:
                    self.emit('health_lost', str(exc))
            threading.Thread(target=check, daemon=True).start()
        self.after(15000, self.health_tick)

    def emit(self,*args):self.events.put(args)

    def pump(self):
        if self.closing:return
        try:
            while True:
                event=self.events.get_nowait()
                kind=event[0]
                if kind=='ip_scan':
                    self.ip_scan_active = False
                    self.find_ip_button.configure(state='normal')
                    _, found, observed = event
                    if len(found) == 1:
                        self.host.set(found[0])
                        self.remember_verified_ip(found[0])
                        self.wifi_state.set('Wi-Fi: FTP endpoint found on hotspot')
                        self.status.set('FTP verified at ' + found[0] + ' — press Connect')
                    elif len(found) > 1:
                        self.wifi_state.set('Wi-Fi: multiple FTP endpoints detected')
                        self.status.set('Multiple FTP servers found — select Switch 2')
                        self.choose_switch_ip([{'ip': ip, 'state': 'FTP verified'} for ip in found], verified=True)
                    elif observed:
                        self.wifi_state.set('Wi-Fi: neighbours observed; identity unverified')
                        self.status.set('No FTP response — choose an observed device (unverified)')
                        self.choose_switch_ip(observed)
                    else:
                        self.wifi_state.set('Wi-Fi: no hotspot neighbour detected')
                        self.status.set('No FTP server or observed hotspot device found')
                elif kind=='ip_scan_error':
                    self.ip_scan_active = False
                    self.find_ip_button.configure(state='normal')
                    self.status.set('Find Switch IP failed: ' + str(event[1]))
                elif kind=='health_ok':
                    self.health_probe_active=False
                    self.ftp_healthy=True
                    self.health_label.set('FTP: connected')
                    self.update_connection_ui(True)
                    self._start_next()
                elif kind=='health_lost':
                    self.health_probe_active=False
                    self.ftp_healthy=False
                    self.update_connection_ui(False, event[1] if len(event)>1 else '')
                    if self.auto_reconnect.get() and not self.manual_disconnect:
                        # Read-only connection recovery; never repeat transfers or mutations.
                        self.after(0, self.recover_connection)
                elif kind=='progress':
                    _,count,total,speed=event
                    if total:
                        self.progress.configure(mode='determinate',value=min(100,100*count/total))
                        fraction=f'{100*count/total:.1f}%'
                    else:
                        self.progress.configure(mode='indeterminate')
                        fraction='size unknown'
                    self.status.set(f'{count/1048576:.1f} MiB / {total/1048576:.1f} MiB' if total else f'{count/1048576:.1f} MiB')
                    eta_text = f'{max(0, (total-count)/speed):.0f}s' if total and speed > 0 else '—'
                    self.status.set(self.status.get()+f'  ({fraction}, {speed/1048576:.2f} MiB/s, ETA {eta_text})')
                    if self.active_job_id and self.queue_tree.exists(self.active_job_id):
                        eta = f'{max(0, (total-count)/speed):.0f}s' if total and speed > 0 else '—'
                        self.queue_tree.set(self.active_job_id, 'progress', fraction)
                        self.queue_tree.set(self.active_job_id, 'speed', f'{speed/1048576:.2f} MiB/s')
                        self.queue_tree.set(self.active_job_id, 'eta', eta)
                    if self.active_job_id:
                        callback = self.job_callbacks.get(self.active_job_id, (None,None,None))[0]
                        if callback:
                            try: callback(count, total)
                            except Exception: pass
                elif kind=='complete':
                    self.transfer_terminal=True
                    self._record_history('Complete',event[1])
                    self.completed_jobs+=1
                    if self.active_job_id and self.queue_tree.exists(self.active_job_id):
                        self.queue_tree.set(self.active_job_id, 'state', 'Complete')
                        self.queue_tree.set(self.active_job_id, 'progress', '100%')
                        self.queue_tree.set(self.active_job_id, 'eta', '0s')
                    self.status.set('Transfer complete: '+event[1]);self.progress.configure(value=100)
                    callback = self.job_callbacks.pop(self.active_job_id, (None,None,None))[1]
                    if callback:
                        try: callback()
                        except Exception: pass
                    self.notify('Transfer completed: ' + os.path.basename(event[1]))
                elif kind in ('error','cancelled'):
                    self.transfer_terminal=True
                    self._record_history(kind.capitalize(),event[1])
                    self.failed_jobs+=1
                    if self.active_job_id and self.queue_tree.exists(self.active_job_id):
                        self.queue_tree.set(self.active_job_id, 'state', kind.capitalize())
                    callback = self.job_callbacks.pop(self.active_job_id, (None,None,None))[2]
                    if callback:
                        try: callback(kind + ': ' + str(event[1]))
                        except Exception: pass
                    self.status.set(kind.capitalize()+': '+event[1])
                    self.notify('Transfer ' + kind + ': ' + event[1][:100])
                    if self.active_job and self.active_job_id in self.job_options:
                        endpoint, protect = self.job_options[self.active_job_id]
                        if kind == 'error' and not str(event[1]).startswith('Upload result unknown'):
                            self.retry_jobs.append((self.active_job, endpoint, protect))
                    if not self.transfer.reusable:
                        old, self.ftp = self.ftp, None
                        if old:
                            try: old.close()
                            except Exception: pass
                        self.ftp_healthy = False
                        self.queue_paused = True
                        self.queue_pause_button.configure(text='Resume queue')
                        self.update_connection_ui(False, str(event[1]))
                elif kind=='partial':
                    self._record_history('Partial',event[1])
        except queue.Empty:pass
        if self.transfer and self.transfer_terminal and self.transfer.done.is_set():
            self.transfer=None
            self.active_job=None
            self.active_job_id=None
            self.transfer_terminal=False
            if self.pending:
                self._start_next()
            else:
                for b in self.controls:b.configure(state='normal')
                self.cancel_button.configure(state='disabled')
                # Refresh listing only when no job is running.
                self.refresh_local()
                if self.ftp:
                    try:self.refresh()
                    except Exception:pass
        self._queue_status()
        self.after(100,self.pump)

    def _record_history(self,result,details):
        direction,remote,local=self.active_job or ('?','?','?')
        self.history.append((datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),result,direction,remote,str(details)))
        self.history=self.history[-500:]

    def cancel(self):
        if self.transfer and self.transfer.cancel():
            self.status.set('Cancelling active transfer; waiting jobs are kept.')
            self._queue_status()
        elif self.transfer:
            self.status.set('Finishing the current transfer…')

    def close(self):
        if self.busy():
            messagebox.showinfo('Transfer active','Cancel the transfer and wait for it to stop before closing.',parent=self)
            return
        self.closing=True
        if self.ftp:
            try:self.ftp.close()
            except Exception:pass
        self.destroy()

# Embedded FTPPanel deliberately has no separate Toplevel window.
