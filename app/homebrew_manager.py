"""SwitchNest Windows homebrew catalog, conservative GitHub release downloads.
Based on the Linux SwitchNest v8 catalog approach. No unreviewed automatic installs.
"""
import base64
import ftplib
import hashlib
import json
import os
import subprocess
from pathlib import Path
import queue
import re
import tempfile
import threading
import tkinter as tk
from tkinter import ttk, messagebox
import urllib.request
import urllib.error
import urllib.parse
import webbrowser
import homebrew_discovery
import homebrew_asset_cache
import homebrew_artwork
from homebrew_catalog_order import FIRST_PARTY, PUBLISHED_SWITCHNEST, group_cards
import time
import switch_ftp_discovery

# Selected entries from Linux v8/homebrew.py. Catalog entries are candidates,
# not endorsements or compatibility guarantees.
CATALOG = [
    ('RetroArch','Emulation','NerdsMcGee/retroarch-s2'),
    ('SW2NES','Emulation','Rodpad/SW2NES'),
    ('SW2SNES','Emulation','Rodpad/SW2SNES'),
    ('SW2PS2','Emulation','Rodpad/SW2PS2'),
    ('Toronja (3DS)','Emulation','Olmectron/toronja'),
    ('OunceShell','Tools',''),
    ('Blacklist Tool (Switch 2)','Tools','s8n/blacklist-tool'),
    ('90DNS Tester','Tools','souldbminerr/90DNS-Tester'),
    ('Force Internal Speaker','Tools','souldbminerr/switch_internal_speakers_nro'),
    ('FTPD Plugin','Tools','NerdsMcGee/kaihen-ftpd-plugin'),
    ('Checkpoint','Tools','wowilookgood/Checkpoint'),
    ('PKSM','Tools','wowilookgood/PKSM'),
    ('NXGallery','Tools','wowilookgood/NXGallery'),
    ('Donkey Kong Country 2','Games','souldbminerr/DKC2Recomp-NX'),
    ('Donkey Kong Country 3','Games','souldbminerr/DKC3Recomp-NX'),
    ('xStarbound','Games','Sergaliciousnes/xStarbound-Switch2'),
    ('Super Mario 64 EX','Games','NerdsMcGee/sm64ex-alo-s2'),
    ('Sonic 3 AIR','Games','NerdsMcGee/sonic3air-s2'),
    ('Sonic Robo Blast 2','Games','misshexa66/SRB2-Ounce'),
    ('Dr. Robotnik Ring Racers','Games','misshexa66/RingRacers-Ounce'),
    ('UnleashedRecomp','Games','Lightmaxifrvr/UnleashedRecomp-NX2'),
    ('OpenRCT2','Games','souldbminerr/OpenRCT2-Switch'),
    ('Chiaki-ng/Akira','Streaming','chiaki-ng/akira-ounce'),
    ('Moonlight','Streaming',''),
    ('pokeplatinum','Games','cybervisi0n/pokeplatinum'),
    ('Dusklight','Games','wowilookgood/dusklight'),
    ('Nic Cage Eats Stuff','Games','PennyLoafer5/nces-switch2'),
    ('Angry Birds Reloaded','Games','githubuser77777/abreloaded_nx2'),
    ('Bad Apple!','Fun','souldbminerr/bad-apple-switch'),
    ('KaiTube','Streaming','Sank-kab/KaiTube'),
    ('Super Smash Bros. Melee','Games','Prlxd/melee-switch2-port'),
    ('KaiPlayer','Media','mizuiroame/kaiplayer'),
    ('Donut','Fun','Rix565/ouncedonut'),
]
CATEGORIES=['All','Tools','Games','Streaming','Emulation','Fun','Media','Other']
# Distinct, high-contrast category identities shared by headings and cards.
CATEGORY_STYLE = {
    'All': ('◈', '#72d6f4'),
    'SwitchNest': ('★', '#59ded2'),
    'Tools': ('🛠️', '#e5ad62'),
    'Games': ('🎮', '#79d69c'),
    'Streaming': ('📡', '#77baf5'),
    'Emulation': ('🕹️', '#b99aff'),
    'Fun': ('✨', '#f3a4cf'),
    'Media': ('🎵', '#f3c978'),
    'Other': ('📦', '#b3c4d6'),
}

MAX_NRO=100*1024*1024
MAX_ZIP=1024*1024*1024

# This tool edits persistent Switch 2 blacklist data. Its install is restricted
# to the dedicated Switch 2 .nro; generic ZIPs and other .nro assets aren't
# eligible for installation through this catalog entry.
BLACKLIST_REPO = 's8n/blacklist-tool'
BLACKLIST_ASSET = 'blacklist-tool-switch2.nro'
BLACKLIST_WARNING = (
    'Blacklist Tool can change persistent Nintendo Switch 2 FunctionBlackList data.\n'
    'Upstream warns that writing BCAT data may carry a console-ban risk and changes\n'
    'may persist across reboots or factory resets.\n\n'
    'SwitchNest only installs the .nro file; it does not modify your blacklist.\n'
    'Read the upstream README before running it, and use its backup/dump functions\n'
    'before making any changes.'
)


def release_assets(repo):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',repo):
        raise ValueError('Invalid repository identifier')
    url='https://api.github.com/repos/'+repo+'/releases/latest'
    request=urllib.request.Request(url,headers={'Accept':'application/vnd.github+json','User-Agent':'SwitchNest-Windows-Homebrew/1.1.0'})
    try:
        with urllib.request.urlopen(request,timeout=18) as response:
            raw=response.read(2*1024*1024+1)
    except urllib.error.HTTPError as exc:
        if exc.code==404:raise ValueError('No published latest GitHub release found; open the repository for manual instructions') from exc
        raise
    if len(raw)>2*1024*1024:raise ValueError('GitHub response too large')
    data=json.loads(raw)
    result=[]
    for a in data.get('assets',[]):
        name=a.get('name','')
        digest=a.get('digest') or ''
        size=a.get('size',0)
        url=a.get('browser_download_url','')
        if (re.fullmatch(r'[A-Za-z0-9_.() -]+',name) and name.lower().endswith(('.nro','.zip'))
            and isinstance(size,int) and 0<size<=(MAX_NRO if name.lower().endswith('.nro') else MAX_ZIP)
            and re.fullmatch(r'sha256:[a-fA-F0-9]{64}',digest)
            and url.startswith('https://github.com/'+repo+'/releases/download/')):
            result.append({'name':name,'digest':digest,'size':size,'url':url,'repo':repo})
    if repo == BLACKLIST_REPO:
        result = [a for a in result if a['name'] == BLACKLIST_ASSET]
    return data.get('tag_name','unknown'),result

def verified_download(asset,directory,progress=None):
    name=asset['name']
    expected=asset['digest'].split(':',1)[1].lower()
    directory=Path(directory)
    directory.mkdir(parents=True,exist_ok=True)
    target=directory/name
    if target.exists():raise FileExistsError('Download destination already exists: '+str(target))
    fd,tmp=tempfile.mkstemp(prefix='.switchnest-',dir=directory)
    size=0;digest=hashlib.sha256()
    try:
        with os.fdopen(fd,'wb') as output:
            req=urllib.request.Request(asset['url'],headers={'User-Agent':'SwitchNest-Windows-Homebrew/1.1.0'})
            with urllib.request.urlopen(req,timeout=45) as response:
                final=urllib.parse.urlsplit(response.geturl())
                if final.scheme!='https' or final.hostname not in ('github.com','release-assets.githubusercontent.com','objects.githubusercontent.com'):
                    raise ValueError('Unexpected download redirect')
                while True:
                    block=response.read(128*1024)
                    if not block:break
                    size+=len(block)
                    if size>asset['size']:raise ValueError('Download exceeds expected size')
                    output.write(block);digest.update(block)
                    if progress:progress(size,asset['size'])
        if size!=asset['size'] or digest.hexdigest()!=expected:
            raise ValueError('SHA-256 verification failed')
        # Never silently overwrite an existing local file.
        if target.exists():raise FileExistsError('Destination already exists')
        os.rename(tmp,target)
        return target
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def reveal_download(path):
    """Reveal a verified download in Windows Explorer, without a shell command."""
    target = Path(path).resolve(strict=True)
    if not target.is_file():
        raise FileNotFoundError(str(target))
    if os.name != 'nt':
        raise OSError('Opening Windows Explorer is supported only on Windows')
    # /select highlights the downloaded file and opens its containing folder.
    subprocess.Popen(['explorer.exe', '/select,', str(target)], close_fds=True)

class HomebrewPanel(ttk.Frame):
    def __init__(self,master,ftp_panel,palette,gateway=None):
        super().__init__(master,style='SN.TFrame')
        self.ftp_panel=ftp_panel;self.palette=palette;self.gateway_var=gateway
        self.events=queue.Queue();self.busy=False;self.selected=None;self.assets=[]
        self.community=[];self.release_states={};self.discovery_rows=[];self.known_versions={}
        self._icon_targets={};self._icon_images={};self._embedded=set()
        self._icon_pending=set();self._icon_attempted=set();self._icon_job=None
        self._icon_placeholder=tk.PhotoImage(master=self,width=homebrew_artwork.SIZE,height=homebrew_artwork.SIZE)
        self.release_cache_entries=homebrew_asset_cache.load()
        self.asset_cache={repo:list(item['assets']) for repo,item in self.release_cache_entries.items()}
        self.pending_asset_checks=set();self.release_menus={}
        self.daily_check_started=False
        self.last_auto_check=0
        for repo,entry in self.release_cache_entries.items():
            assets=entry['assets']
            self.release_states[repo]=('NRO Available — Download & Install' if any(a['name'].lower().endswith('.nro') for a in assets) else 'ZIP Available — Download Only' if assets else 'No verified release assets')
        self.search=tk.StringVar();self.category=tk.StringVar(value='All')
        self._filter_job=None
        self._last_render_key=None
        self.catalog_count=tk.StringVar(value='Loading catalog…')
        self.status=tk.StringVar(value='Catalog entries are candidates, not verified binaries. Choose an app to inspect releases.')
        self.progress=tk.DoubleVar(value=0)
        ftpbar=ttk.Frame(self,style='SN.TFrame');ftpbar.pack(fill='x',pady=(0,9))
        ttk.Label(ftpbar,text='Switch 2 FTP',style='SN.TLabel').pack(side='left',padx=(0,10))
        ttk.Label(ftpbar,text='Host',style='Muted.TLabel').pack(side='left')
        ttk.Entry(ftpbar,textvariable=self.ftp_panel.host,width=18,style='SN.TEntry').pack(side='left',padx=(4,10))
        ttk.Label(ftpbar,text='Port',style='Muted.TLabel').pack(side='left')
        ttk.Entry(ftpbar,textvariable=self.ftp_panel.port,width=6,style='SN.TEntry').pack(side='left',padx=(4,10))
        self.ftp_toggle=ttk.Button(ftpbar,text='Connect',command=self.ftp_panel.toggle_connection,style='SN.TButton')
        self.ftp_toggle.pack(side='left',padx=(0,10))
        self.ftp_indicator=tk.Label(ftpbar,text='● Disconnected',bg=palette['bg'],fg='#ef5350',font=('Segoe UI',10,'bold'))
        self.ftp_indicator.pack(side='left',padx=(0,12))
        self.find_ip_button=ttk.Button(ftpbar,text='Find Switch IP',command=self.find_switch_ip,style='SN.TButton')
        self.find_ip_button.pack(side='left')
        # Keep the prerequisite next to the action while preserving FTP controls.
        tk.Label(
            ftpbar,
            text='Start the FTP server on your Switch 2 first, then click Find Switch IP.',
            bg='#173a46', fg='#d9f7f1', font=('Segoe UI', 9),
            padx=10, pady=5, anchor='w'
        ).pack(side='left',padx=(12,0))
        self.ftp_panel.connection_state.trace_add('write',lambda *_:self.update_ftp_status())
        self.update_ftp_status()
        tools=ttk.Frame(self,style='SN.TFrame');tools.pack(fill='x',pady=(4,6))
        ttk.Label(tools,text='Find homebrew',style='Muted.TLabel').pack(side='left',padx=(0,7))
        self.search_entry=ttk.Entry(tools,textvariable=self.search,style='SN.TEntry',width=32)
        self.search_entry.pack(side='left',padx=(0,10))
        ttk.Label(tools,text='Category',style='Muted.TLabel').pack(side='left',padx=(0,6))
        ttk.Combobox(tools,textvariable=self.category,values=CATEGORIES,state='readonly',width=13).pack(side='left',padx=(0,8))
        ttk.Button(tools,text='Clear filters',command=self.reset,style='SN.TButton').pack(side='left',padx=(0,8))
        self.check_button=ttk.Button(tools,text='Check Now',command=self.check_now,style='SN.TButton')
        self.check_button.pack(side='right')
        ttk.Label(tools,text='GitHub · Reddit · BrewStore · i2zs',style='Muted.TLabel').pack(side='right',padx=8)
        check_row=ttk.Frame(self,style='SN.TFrame');check_row.pack(fill='x',pady=(0,7))
        self.check_label=tk.StringVar(value='Ready to check for releases')
        ttk.Label(check_row,textvariable=self.check_label,style='Muted.TLabel').pack(side='left',padx=(0,10))
        # Canvas provides a colored, animated progress strip with readable
        # centered text (ttk.Progressbar cannot display text inside its track).
        self.check_progress=tk.Canvas(check_row,height=29,bg='#132c39',highlightthickness=0)
        self.check_progress.pack(side='left',fill='x',expand=True)
        self.check_progress.pack_forget()
        self.check_animation=None
        self.check_phase=0
        self.job_kind=None
        self.search.trace_add('write',lambda *_:self.schedule_refresh())
        self.category.trace_add('write',lambda *_:self.schedule_refresh())
        ttk.Label(self,textvariable=self.catalog_count,style='Muted.TLabel').pack(anchor='w',pady=(0,4))
        area=ttk.Frame(self,style='SN.TFrame');area.pack(fill='both',expand=True)
        self.catalog_area=area
        canvas=tk.Canvas(area,bg=palette['bg'],highlightthickness=0)
        self.catalog_canvas=canvas
        scroll=ttk.Scrollbar(area,orient='vertical',command=canvas.yview)
        def on_scroll(first,last):
            scroll.set(first,last)
            self.schedule_artwork()
        canvas.configure(yscrollcommand=on_scroll)
        scroll.pack(side='right',fill='y');canvas.pack(side='left',fill='both',expand=True)
        self.cards=tk.Frame(canvas,bg=palette['bg'])
        canvas.bind('<Button-3>',lambda event:self.background_menu(event))
        window=canvas.create_window((0,0),window=self.cards,anchor='nw')
        self.cards.bind('<Configure>',lambda e:canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>',lambda e:canvas.itemconfigure(window,width=e.width))
        # Bind only the catalog and its card widgets, never the whole application.
        # Windows delivers wheel events to the widget directly beneath the pointer.
        self._bind_catalog_wheel(canvas)
        self._bind_catalog_wheel(self.cards)
        # The context menu is the only action surface. No duplicate release
        # list, asset combobox or action toolbar.
        self.discovery_links=[]
        self.discovery_list=None
        self.chosen=tk.StringVar(value='')
        self.asset_box=ttk.Combobox(self,state='readonly')
        self.asset_box.set('')
        # Place transfer feedback above the scrollable catalog, not below it.
        self.transfer_banner=tk.Frame(self,bg='#123b43',highlightbackground='#20bda7',highlightthickness=1)
        self.transfer_title=tk.StringVar(value='Downloading homebrew…')
        self.transfer_header=tk.Frame(self.transfer_banner,bg='#123b43')
        self.transfer_header.pack(fill='x',padx=12,pady=(7,2))
        self.dismiss_transfer_button=tk.Button(
            self.transfer_header,text='×',command=self.dismiss_transfer_banner,
            bg='#c62828',fg='#ffffff',activebackground='#e53935',
            activeforeground='#ffffff',relief='flat',bd=0,
            font=('Segoe UI',12,'bold'),cursor='hand2',width=3)
        self.transfer_text=tk.Label(self.transfer_header,textvariable=self.transfer_title,
                                    bg='#123b43',fg='#f5ffff',font=('Segoe UI',10,'bold'),anchor='w')
        self.transfer_text.pack(side='left',fill='x',expand=True)
        self.transfer_dismiss_ready=False
        self.transfer_progress=ttk.Progressbar(self.transfer_banner,variable=self.progress,maximum=100,
                                              style='HomebrewDownload.Horizontal.TProgressbar')
        self.transfer_progress.pack(fill='x',padx=12,pady=(0,8))
        self.install_progress=tk.DoubleVar(value=0)
        self.install_title=tk.StringVar(value='Installing to Switch 2')
        self.install_label=tk.Label(self.transfer_banner,textvariable=self.install_title,bg='#123b43',fg='#f5ffff',font=('Segoe UI',10,'bold'),anchor='w')
        self.install_bar=ttk.Progressbar(self.transfer_banner,variable=self.install_progress,maximum=100,style='HomebrewDownload.Horizontal.TProgressbar')
        self.install_percent=tk.StringVar(value='0%')
        self.install_percent_label=tk.Label(self.transfer_banner,textvariable=self.install_percent,bg='#123b43',fg='#43e4c3',font=('Segoe UI',10,'bold'),anchor='e')
        self.last_local_download=None
        self.open_local_button=ttk.Button(self.transfer_banner,text='Open Local Folder',
                                          command=self.open_local_download_folder,state='disabled')
        self.transfer_percent=tk.StringVar(value='0%')
        tk.Label(self.transfer_banner,textvariable=self.transfer_percent,bg='#123b43',
                 fg='#43e4c3',font=('Segoe UI',10,'bold')).pack(anchor='e',padx=12,pady=(0,6))
        style=ttk.Style(self)
        style.configure('HomebrewDownload.Horizontal.TProgressbar',
                        troughcolor='#27434d',background='#20c997',bordercolor='#123b43',
                        lightcolor='#20c997',darkcolor='#20c997',thickness=15)
        self.open_local_button.pack(anchor='e',padx=12,pady=(0,8))
        self.transfer_banner.pack(fill='x',pady=(5,8),before=area)
        self.transfer_banner.pack_forget()

        self.refresh();self.after(120,self.poll)
        self.after(300, self.load_cached_discovery)

    def set_transfer_dismiss_ready(self, ready):
        """Completed or failed transfers may be dismissed; never hide an active transfer."""
        self.transfer_dismiss_ready=bool(ready)
        if ready:
            self.dismiss_transfer_button.pack(side='right',padx=(8,0))
        else:
            self.dismiss_transfer_button.pack_forget()

    def dismiss_transfer_banner(self):
        if self.transfer_dismiss_ready:
            self.transfer_banner.pack_forget()
            self.set_transfer_dismiss_ready(False)

    def update_ftp_status(self):
        connected=bool(self.ftp_panel.ftp and self.ftp_panel.ftp_healthy)
        self.ftp_toggle.configure(text='Disconnect' if connected else 'Connect')
        self.ftp_indicator.configure(text='● Connected' if connected else '● Disconnected',
                                     fg='#45c98b' if connected else '#ef5350')

    def hotspot_gateway(self):
        return self.gateway_var.get() if self.gateway_var is not None else '192.168.137.1'

    def choose_observed_ip(self,devices):
        dialog=tk.Toplevel(self)
        dialog.title('Choose Switch 2 IP — verify device')
        dialog.geometry('520x300')
        ttk.Label(dialog,text='Select the Switch 2 address. Observed devices are not FTP verified.',padding=10).pack(anchor='w')
        entries=tk.Listbox(dialog,height=7)
        entries.pack(fill='both',expand=True,padx=12,pady=6)
        for device in devices:
            entries.insert('end',f"{device['ip']}    {device['mac']}    {device['state']}")
        def select():
            if not entries.curselection():return
            ip=devices[entries.curselection()[0]]['ip']
            self.ftp_panel.host.set(ip)
            self.check_label.set('Selected '+ip+' · Start FTP on Switch 2, then press Connect')
            dialog.destroy()
        ttk.Button(dialog,text='Use selected IP',command=select).pack(pady=10)

    def find_switch_ip(self):
        if self.busy:return
        try:
            port=int(self.ftp_panel.port.get())
            if not 1<=port<=65535:raise ValueError()
        except ValueError:
            messagebox.showwarning('Invalid FTP port','Enter a port between 1 and 65535.',parent=self)
            return
        current=self.ftp_panel.host.get()
        self.find_ip_button.configure(state='disabled')
        self.check_label.set('Searching local hotspot addresses for FTP…')
        def worker():
            try:
                gateway=self.hotspot_gateway()
                found=switch_ftp_discovery.discover_ftp(current,port,gateway=gateway)
                try:
                    from network import neighbours
                    observed=neighbours(gateway)
                except (OSError,ValueError,RuntimeError):
                    observed=[]
                self.events.put(('ip_scan',(found,observed)))
            except Exception as exc:self.events.put(('ip_scan_error',str(exc)))
        threading.Thread(target=worker,daemon=True).start()

    def on_homebrew_open(self):
        self.schedule_artwork()
        if self.daily_check_started and time.time()-self.last_auto_check<homebrew_discovery.CACHE_SECONDS:return
        self.daily_check_started=True
        self.last_auto_check=time.time()
        # Disk/cache parsing and catalog rendering must not block sidebar navigation.
        self.after(50, self._load_homebrew_open_cache)

    def _load_homebrew_open_cache(self):
        def worker():
            try:
                cached = homebrew_discovery.load_cache()
                self.events.put(('open_cache', cached))
            except Exception as exc:
                self.events.put(('open_cache_error', str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def load_cached_discovery(self):
        cached=homebrew_discovery.load_cache()
        if cached:
            self.show_discovery(cached)

    def animate_check_progress(self):
        if self.job_kind!='check' or not self.check_progress.winfo_exists():
            self.check_animation=None
            return
        canvas=self.check_progress
        width=max(100,canvas.winfo_width())
        height=max(24,canvas.winfo_height())
        canvas.delete('all')
        canvas.create_rectangle(0,0,width,height,fill='#153847',outline='#368ca5',width=1)
        # Moving teal/green stripe: activity indicator, not a fake percentage.
        segment=max(75,width//3)
        left=(self.check_phase*9)%(width+segment)-segment
        canvas.create_rectangle(max(0,left),1,min(width,left+segment),height-1,
                                fill='#087f8c',outline='')
        stripe=18
        for x in range(left,left+segment,stripe):
            if x+stripe>0 and x<width:
                canvas.create_line(x+stripe//2,2,x+stripe,height-2,
                                   fill='#17b6a0',width=3)
        canvas.create_text(width//2,height//2,
                           text='Please wait checking sources for new homebrew releases',
                           fill='#ffffff',font=('Segoe UI',9,'bold'))
        self.check_phase+=1
        self.check_animation=self.after(65,self.animate_check_progress)

    def start_check_animation(self):
        self.check_progress.pack(side='left',fill='x',expand=True)
        if self.check_animation is None:
            self.check_phase=0
            self.check_animation=self.after(0,self.animate_check_progress)

    def stop_check_animation(self):
        if self.check_animation is not None:
            self.after_cancel(self.check_animation)
            self.check_animation=None
        self.check_progress.delete('all')
        self.check_progress.pack_forget()

    def check_now(self):
        if self.busy:
            return
        self.status.set('Checking homebrew releases and community catalogs...')
        self.check_label.set('Checking GitHub, Reddit, BrewStore and i2zs…')
        self.check_button.configure(state='disabled')
        self.start_check_animation()
        repos=[repo for _,_,repo in CATALOG if repo]
        self.start_job(lambda:('discover', homebrew_discovery.check_now(repos, force=True)),kind='check')

    def open_discovery(self):
        selected=self.discovery_list.curselection()
        if selected and selected[0] < len(self.discovery_links):
            webbrowser.open(self.discovery_links[selected[0]])

    @staticmethod
    def _wheel_steps(event):
        """Normalize Windows wheel deltas and Linux/X11 wheel buttons."""
        number = getattr(event, 'num', None)
        if number == 4:
            return -1
        if number == 5:
            return 1
        delta = getattr(event, 'delta', 0)
        if not delta:
            return 0
        return -max(1, round(abs(delta) / 120)) if delta > 0 else max(1, round(abs(delta) / 120))

    def _on_catalog_wheel(self, event):
        steps = self._wheel_steps(event)
        if steps:
            self.catalog_canvas.yview_scroll(steps, 'units')
        return 'break'

    def _bind_catalog_wheel(self, widget):
        widget.bind('<MouseWheel>', self._on_catalog_wheel)
        widget.bind('<Button-4>', self._on_catalog_wheel)
        widget.bind('<Button-5>', self._on_catalog_wheel)

    def schedule_refresh(self):
        """Coalesce fast typing into one catalog redraw on the Tk event loop."""
        if self._filter_job is not None:
            self.after_cancel(self._filter_job)
        self._filter_job=self.after(180,self.refresh)

    def reset(self):
        self.search.set('');self.category.set('All');self.refresh()

    def refresh(self):
        if self._filter_job is not None:
            self.after_cancel(self._filter_job)
            self._filter_job=None
        q=self.search.get().casefold().strip();category=self.category.get()
        render_key=(q,category,tuple((item.get('name'),item.get('category'),item.get('repo')) for item in self.community),tuple(sorted(self.release_states.items())))
        if render_key==self._last_render_key:
            return
        self._last_render_key=render_key
        for child in self.cards.winfo_children():child.destroy()
        self._icon_targets.clear()
        curated=[(n,c,r,False) for n,c,r in (*PUBLISHED_SWITCHNEST,*CATALOG)]
        seen={r.casefold() for _,_,r,_ in curated if r}
        community=[]
        for item in self.community:
            repo=item.get('repo','')
            if not repo or repo.casefold() in seen:continue
            seen.add(repo.casefold())
            community.append((item.get('name',repo)[:100],item.get('category','Other'),repo,True))
        groups=group_cards(curated+community,category,q)
        row=0
        for kind,items in groups.items():
            title=tk.Label(self.cards,text=f"{CATEGORY_STYLE.get(kind, CATEGORY_STYLE['Other'])[0]}  {kind}  ·  {len(items)} apps",font=('Segoe UI Emoji',11,'bold'),
                           bg=self.palette['panel2'],fg=CATEGORY_STYLE.get(kind, CATEGORY_STYLE['Other'])[1],anchor='w',padx=12,pady=7)
            title.grid(row=row,column=0,columnspan=5,sticky='ew',padx=4,pady=(7,3))
            self._bind_catalog_wheel(title)
            row+=1
            for i,(name,cat,repo,unverified) in enumerate(items):
                category_icon, category_color = CATEGORY_STYLE.get(cat, CATEGORY_STYLE['Other'])
                card=tk.Frame(self.cards,bg=self.palette['panel'],highlightbackground=category_color,highlightthickness=1)
                card.grid(row=row+i//5,column=i%5,sticky='nsew',padx=4,pady=3)
                heading=tk.Frame(card,bg=self.palette['panel'])
                heading.pack(fill='x',padx=9,pady=(7,5))
                key=repo.casefold()
                image=self._icon_images.get(key)
                logo=tk.Label(heading,image=image or self._icon_placeholder,
                              text='' if image else category_icon,compound='center',
                              font=('Segoe UI Emoji',15),bg=self.palette['panel2'],fg=category_color)
                logo.pack(side='left',padx=(0,8))
                if key:self._icon_targets[key]=(repo,card,logo)
                tk.Label(heading,text=name,font=('Segoe UI',11,'bold'),bg=self.palette['panel'],fg=self.palette['fg'],
                         anchor='w',wraplength=145,justify='left').pack(side='left',fill='x',expand=True)
                state=self.release_states.get(repo, 'Release Not Checked' if repo else 'Manual Instructions')
                if state.startswith('NRO Available'):
                    status_label,status_color='● NRO available','#45c98b'
                elif state.startswith('ZIP'):
                    status_label,status_color='● ZIP available','#f6b85b'
                elif state=='Release Not Checked':
                    status_label,status_color='○ Release not checked',self.palette['muted']
                else:
                    status_label,status_color=state,self.palette['muted']
                tk.Label(card,text=status_label,font=('Segoe UI',9,'bold'),bg=self.palette['panel'],
                         fg=status_color,anchor='w').pack(fill='x',padx=10)
                source_label=('SwitchNest · official repo' if key in FIRST_PARTY else 'Community · unverified' if unverified else 'GitHub project' if repo else 'Manual instructions')
                tk.Label(card,text=source_label,font=('Segoe UI',9),bg=self.palette['panel'],
                         fg=self.palette['muted'],anchor='w').pack(fill='x',padx=10,pady=(3,9))
                # Entire card is the interaction target; no duplicate action button.
                for widget in (card,*card.winfo_children(),*heading.winfo_children()):
                    self._bind_catalog_wheel(widget)
                    widget.bind('<Button-3>',lambda event,x=(name,cat,repo):self.context_menu(event,x))
                    widget.bind('<Button-1>',lambda event,x=(name,cat,repo):self.select(x))
                    widget.bind('<Double-Button-1>',lambda event,x=(name,cat,repo):self.open_card_releases(x))
            row+=(len(items)+4)//5
        for i in range(5):self.cards.columnconfigure(i,weight=1,uniform='cards')
        self.catalog_count.set(f'{sum(map(len,groups.values()))} projects · {len(community)} community additions · verified NROs only')
        self.schedule_artwork()

    def schedule_artwork(self):
        if self._icon_job is None:
            self._icon_job=self.after_idle(self.load_visible_artwork)

    def load_visible_artwork(self):
        self._icon_job=None
        canvas=self.catalog_canvas
        if not canvas.winfo_viewable():
            return
        top=canvas.canvasy(0);bottom=canvas.canvasy(canvas.winfo_height())
        for key,(repo,card,_) in self._icon_targets.items():
            if len(self._icon_pending)>=3 or len(self._icon_attempted)>=64:
                break
            if key in self._icon_attempted or key in self._icon_images:
                continue
            if card.winfo_y()>bottom+32 or card.winfo_y()+card.winfo_height()<top-32:
                continue
            self._icon_attempted.add(key);self._icon_pending.add(key)
            def worker(r=repo,k=key):
                data=None
                try:
                    data=homebrew_artwork.fetch_icon(r)
                finally:
                    self.events.put(('artwork',k,data,False))
            threading.Thread(target=worker,daemon=True).start()

    def apply_artwork(self,key,data,embedded):
        self._icon_pending.discard(key)
        if data and (embedded or key not in self._embedded):
            try:
                image=tk.PhotoImage(master=self,data=base64.b64encode(data).decode('ascii'),format='png')
            except tk.TclError:
                image=None
            if image:
                self._icon_images[key]=image
                if embedded:self._embedded.add(key)
                if key in self._icon_targets:
                    self._icon_targets[key][2].configure(image=image,text='')
        self.schedule_artwork()

    def open_card_releases(self,item):
        self.select(item)
        self.check_releases()

    def context_menu(self,event,item):
        self.select(item)
        repo=item[2]
        menu=tk.Menu(self,tearoff=0)
        # Keep the menu usable without a separate manual release-check step.
        # Metadata is fetched asynchronously and cached per repository.
        menu.add_command(label='Download ZIP / NRO',state='disabled',
                         command=lambda r=repo:self.download_for_repo(r,False))
        menu.add_command(label='Download & Install NRO',state='disabled',
                         command=lambda r=repo:self.download_for_repo(r,True))
        menu.add_separator()
        menu.add_command(label='View GitHub Repository',command=self.open_repo)
        if repo in self.asset_cache and time.time()-self.release_cache_entries.get(repo,{}).get('checked_at',0)<homebrew_asset_cache.TTL_SECONDS:
            self.configure_asset_menu(menu,repo)
        else:
            self.asset_cache.pop(repo,None)
            self.release_cache_entries.pop(repo,None)
        if repo and repo not in self.asset_cache and repo not in self.pending_asset_checks:
            self.pending_asset_checks.add(repo)
            self.release_states[repo]='Checking GitHub release…'
            self.status.set('Checking GitHub release assets for '+repo+'…')
            def work():
                try:self.events.put(('asset_check',repo,release_assets(repo),None))
                except Exception as exc:self.events.put(('asset_check',repo,None,str(exc)))
            threading.Thread(target=work,daemon=True).start()
        self.release_menus[repo]=menu
        try:menu.tk_popup(event.x_root,event.y_root)
        finally:menu.grab_release()

    def configure_asset_menu(self,menu,repo):
        assets=self.asset_cache.get(repo,[])
        downloadable=any(a['name'].lower().endswith(('.zip','.nro')) for a in assets)
        installable=any(a['name'].lower().endswith('.nro') for a in assets)
        try:
            menu.entryconfigure(0,state='normal' if downloadable else 'disabled')
            menu.entryconfigure(1,state='normal' if installable else 'disabled')
        except tk.TclError:pass

    def download_for_repo(self,repo,install):
        if not self.selected or self.selected[2]!=repo:
            self.status.set('Select the homebrew project again before downloading')
            return
        self.assets=list(self.asset_cache.get(repo,[]))
        self.download(install)

    def background_menu(self,event):
        # Empty canvas area is intentionally not associated with any app.
        return

    def show_discovery(self,report):
        previous=dict(self.known_versions)
        # Discovery metadata remains available to the catalog without a second list.
        self.discovery_links=[]
        for row in report['github']:
            repo=row['name'];version=row['version']
            if repo in previous and previous[repo]!=version:
                self.status.set('New GitHub release: '+repo+' '+version)
            self.known_versions[repo]=version
            self.discovery_links.append(row['url'])
        for row in report['reddit']:
            self.discovery_links.append(row['url'])
        self.community=report.get('catalog',[])
        self.refresh()
        self.check_label.set(f"{len(report['github'])} GitHub releases · {len(self.community)} community projects")
        self.status.set(f"{len(report['github'])} GitHub releases · {len(report['reddit'])} Reddit posts · {len(self.community)} unverified community projects"+
                        (' · Cached data' if report.get('cached') else '')+
                        (' · '+'; '.join(report.get('warnings',[])[:3]) if report.get('warnings') else ''))
    def select(self,item):
        if self.selected != item:
            self.assets=list(self.asset_cache.get(item[2],[]));self.asset_box['values']=();self.asset_box.set('')
        self.selected=item
        self.chosen.set(item[0]+' — '+item[1])
        if item[2] == BLACKLIST_REPO:
            self.status.set('Switch 2 only. WARNING: Writing blacklist data may carry a ban risk and persist across reboots. Check releases and read upstream instructions.')
        else:
            self.status.set('Select Check GitHub Releases. Some apps require manual installation or additional files.')
    def open_repo(self):
        if not self.selected:return
        repo=self.selected[2]
        webbrowser.open('https://github.com/'+repo if repo else 'https://ouncebrew.github.io/hblist/')
    def start_job(self,fn,kind=None):
        if self.busy:return
        self.busy=True;self.job_kind=kind
        def run():
            try:self.events.put(('done',fn()))
            except Exception as exc:self.events.put(('error',str(exc)))
        threading.Thread(target=run,daemon=True).start()
    def check_releases(self):
        if not self.selected or not self.selected[2]:
            messagebox.showinfo('Manual homebrew','This catalog entry has no configured GitHub release source.',parent=self)
            return
        repo=self.selected[2];self.status.set('Checking published releases for '+repo+'...')
        self.check_label.set('Checking releases for '+repo+'…')
        self.start_check_animation()
        self.start_job(lambda:('releases',repo,*release_assets(repo)),kind='check')
    def choose_asset(self,install):
        candidates=[(i,a) for i,a in enumerate(self.assets) if not install or a['name'].lower().endswith('.nro')]
        if not candidates:return -1
        if len(candidates)==1:return candidates[0][0]
        popup=tk.Toplevel(self)
        popup.title('Choose verified release asset')
        popup.transient(self.winfo_toplevel())
        popup.grab_set()
        popup.resizable(False,False)
        ttk.Label(popup,text='Select an asset to '+('install' if install else 'download')+':').pack(padx=16,pady=(12,8))
        selected=tk.IntVar(value=-1)
        box=ttk.Combobox(popup,state='readonly',width=65,values=[a['name']+' ('+str(round(a['size']/1048576,1))+' MiB)' for _,a in candidates])
        box.pack(padx=16,pady=(0,12))
        box.current(0)
        buttons=ttk.Frame(popup)
        buttons.pack(pady=(0,12))
        def confirm():
            selected.set(candidates[box.current()][0])
            popup.destroy()
        ttk.Button(buttons,text='Continue',command=confirm).pack(side='left',padx=5)
        ttk.Button(buttons,text='Cancel',command=popup.destroy).pack(side='left',padx=5)
        popup.protocol('WM_DELETE_WINDOW',popup.destroy)
        popup.wait_window()
        return selected.get()

    def download(self,install):
        if self.busy:return
        idx=self.choose_asset(install)
        if idx<0 or idx>=len(self.assets):
            messagebox.showwarning('Select an asset','Check releases and select a verified NRO or ZIP asset first.',parent=self);return
        asset=self.assets[idx]
        if install and not asset['name'].lower().endswith('.nro'):
            messagebox.showwarning('Manual installation','ZIP packages require manual review. Use Download Only.',parent=self);return
        if asset['repo'] == BLACKLIST_REPO:
            if asset['name'] != BLACKLIST_ASSET:
                messagebox.showerror('Unsupported asset','Only the upstream Switch 2 NRO is supported for this entry.',parent=self);return
            if not messagebox.askyesno('Blacklist Tool — important warning', BLACKLIST_WARNING + '\n\nContinue with the file '+('installation?' if install else 'download?'), icon='warning', parent=self,default='no'):
                return
        if install and not self.ftp_panel.ftp:
            messagebox.showwarning('FTP disconnected','Connect your Switch 2 in the FTP Manager first.',parent=self);return
        if not messagebox.askyesno('Confirm '+('installation' if install else 'download'),
            f"{asset['name']}\nSource: {asset['repo']}\nSHA-256 verification required.\n"+
            ('Upload to /switch/ without overwriting existing files?\nFTP is unencrypted.' if install else 'Save to your Windows Downloads folder?'),
            parent=self,default='no'):return
        self.set_transfer_dismiss_ready(False)
        self.install_label.pack_forget();self.install_bar.pack_forget();self.install_percent_label.pack_forget()
        self.install_progress.set(0);self.install_percent.set('0%')
        folder=Path(self.ftp_panel._downloads_folder())/'SwitchNest-Homebrew'
        # Keep the attempted destination so a failed download can open its folder.
        self.last_local_download=str(folder/asset['name'])
        self.open_local_button.configure(state='disabled')
        self.progress.set(0);self.transfer_percent.set('0%')
        self.transfer_title.set('⬇ Downloading and verifying: '+asset['name'])
        self.status.set('Downloading and verifying '+asset['name'])
        self.transfer_banner.pack(fill='x',pady=(5,8),before=self.catalog_area)
        def work():
            path=verified_download(asset,folder,lambda n,t:self.events.put(('progress',n*100/t)))
            if Path(path).suffix.casefold()=='.nro':
                icon=homebrew_artwork.from_nro(path)
                if icon:
                    self.events.put(('artwork',asset['repo'].casefold(),icon,True))
            return ('downloaded',str(path),install)
        self.start_job(work)
    def finish_check(self):
        if self.job_kind=='check':
            self.stop_check_animation()
            self.check_button.configure(state='normal')
            self.check_label.set('Release check finished')
        self.job_kind=None

    def poll(self):
        try:
            # Limit work per Tk cycle so a burst of release updates cannot starve navigation.
            for _ in range(12):
                event=self.events.get_nowait()
                kind,data=event[:2]
                if kind=='artwork':
                    self.apply_artwork(data,event[2],event[3])
                    continue
                if kind=='open_cache':
                    if data and not data.get('stale'):
                        self.show_discovery(data)
                        self.check_label.set('Daily discovery already checked · cached results')
                    else:
                        self.after(200, self.check_now)
                    continue
                if kind=='open_cache_error':
                    self.status.set('Cached discovery unavailable: '+str(data))
                    self.after(200, self.check_now)
                    continue
                if kind=='asset_check':
                    _,repo,result,error=event
                    self.pending_asset_checks.discard(repo)
                    if error:
                        self.release_states[repo]='Release check failed'
                        self.status.set('Could not check '+repo+': '+error)
                        self.asset_cache[repo]=[]
                    else:
                        version,assets=result
                        self.asset_cache[repo]=assets
                        self.release_cache_entries[repo]={'checked_at':time.time(),'version':version,'assets':assets}
                        try:homebrew_asset_cache.save(self.release_cache_entries)
                        except (OSError,ValueError):pass
                        self.release_states[repo]=('NRO Available — Download & Install' if any(a['name'].lower().endswith('.nro') for a in assets)
                                                   else 'ZIP Available — Download Only' if any(a['name'].lower().endswith('.zip') for a in assets)
                                                   else 'No SHA-256 verified release assets')
                        self.status.set(f'{repo}: {len(assets)} verified assets in {version}')
                    if self.selected and self.selected[2]==repo:self.assets=list(self.asset_cache[repo])
                    menu=self.release_menus.get(repo)
                    if menu:self.configure_asset_menu(menu,repo)
                    self.refresh()
                elif kind=='ip_scan':
                    self.find_ip_button.configure(state='normal')
                    found,observed=data
                    if len(found)==1:
                        self.ftp_panel.host.set(found[0])
                        self.check_label.set('FTP verified at '+found[0]+' · Press Connect')
                    elif len(found)>1:
                        self.check_label.set('Multiple FTP servers found · Select your Switch 2')
                        self.choose_observed_ip([{'ip':ip,'mac':'FTP verified','state':'FTP ready'} for ip in found])
                    elif observed:
                        self.check_label.set('FTP not responding · Select an observed device IP (unverified)')
                        self.choose_observed_ip(observed)
                    else:
                        self.check_label.set('No device found · Reconnect Switch 2 and refresh devices in Overview')
                elif kind=='ip_scan_error':
                    self.find_ip_button.configure(state='normal')
                    self.check_label.set('IP search failed: '+str(data))
                elif kind=='progress':
                    self.progress.set(data)
                    self.transfer_percent.set(f'{data:.0f}%')
                elif kind=='error':
                    self.busy=False;self.finish_check();self.status.set('Error: '+data)
                    if self.transfer_banner.winfo_manager():
                        self.transfer_title.set('Download failed — '+str(data)[:120])
                        self.set_transfer_dismiss_ready(True)
                        # A pre-existing destination is never overwritten. Let the
                        # user inspect it (or the containing folder) in Explorer.
                        if self.last_local_download:
                            self.open_local_button.configure(state='normal')
                elif kind=='done':
                    self.busy=False;self.finish_check()
                    if data[0]=='discover':
                        self.show_discovery(data[1])
                    elif data[0]=='releases':
                        _,repo,version,assets=data
                        if not self.selected or repo!=self.selected[2]:continue
                        self.release_states[repo]=('NRO Available — Download & Install' if any(a['name'].lower().endswith('.nro') for a in assets)
                                                   else 'ZIP Only — Manual Install' if any(a['name'].lower().endswith('.zip') for a in assets)
                                                   else 'No verified release assets')
                        self.refresh()
                        self.asset_cache[repo]=assets
                        self.release_cache_entries[repo]={'checked_at':time.time(),'version':version,'assets':assets}
                        try:homebrew_asset_cache.save(self.release_cache_entries)
                        except (OSError,ValueError):pass
                        self.assets=assets;self.asset_box['values']=[a['name']+'  ('+str(round(a['size']/1048576,1))+' MiB)' for a in assets]
                        if assets:self.asset_box.current(0)
                        self.status.set(f'{len(assets)} verified release assets found for {version}. ZIPs are download-only.')
                    elif data[0]=='downloaded':
                        _,path,install=data;self.progress.set(100)
                        self.last_local_download=path
                        self.open_local_button.configure(state='normal')
                        self.transfer_percent.set('100%')
                        self.transfer_title.set('✓ Download verified: '+Path(path).name)
                        if not install:
                            self.set_transfer_dismiss_ready(True)
                        if install:
                            # Keep Explorer closed for Download & Install.
                            # A verified local download is not proof of FTP completion.
                            self.status.set('SHA-256 verified: '+path+' · Preparing FTP upload...')
                            self.install_download(path)
                        else:
                            self.status.set('Verified download saved: '+path)
                            self.open_download_folder(path)
        except queue.Empty:pass
        if self.winfo_exists():self.after(120,self.poll)
    def open_local_download_folder(self):
        path=self.last_local_download
        if not path:
            return
        try:
            target=Path(path)
            if target.is_file():
                reveal_download(path)
            else:
                folder=(Path(self.ftp_panel._downloads_folder())/'SwitchNest-Homebrew').resolve()
                if not folder.is_dir():
                    raise FileNotFoundError(str(folder))
                if os.name!='nt':
                    raise OSError('Windows Explorer is available only on Windows')
                subprocess.Popen(['explorer.exe',str(folder)],close_fds=True)
        except (OSError,ValueError) as exc:
            self.status.set('Could not open local download folder: '+str(exc))

    def open_download_folder(self,path):
        try:
            reveal_download(path)
        except (OSError, ValueError) as exc:
            # A verified download is still successful if Explorer cannot launch.
            self.status.set('Verified download saved: '+path+' (Could not open folder: '+str(exc)+')')

    def _install_progress_update(self,count,total):
        if total:
            percent=min(100,100*count/total)
            self.install_progress.set(percent)
            self.install_percent.set(f'{percent:.0f}%')
        else:
            self.install_percent.set(f'{count/1048576:.1f} MiB sent')

    def _install_complete(self,name,path):
        self.install_progress.set(100)
        self.install_percent.set('100%')
        self.install_title.set('✓ Successfully installed on Switch 2: '+name)
        self.set_transfer_dismiss_ready(True)
        self.status.set('FTP upload completed successfully: /switch/'+name+' · Ready to launch from Homebrew.')
        # Ask only after a confirmed FTP completion. No is the safe default.
        self.after(0,lambda:self._prompt_local_cleanup(name,path))

    def _prompt_local_cleanup(self,name,path):
        answer=messagebox.askyesno(
            'Installed on Switch 2',
            'Successfully installed: ' + name + '\n\n'
            'Delete the downloaded NRO from this PC?',
            icon='question',default='no',parent=self)
        if not answer:
            self.status.set('Installed on Switch 2; local download kept: '+path)
            return
        try:
            local=Path(path)
            download_root=(Path(self.ftp_panel._downloads_folder())/'SwitchNest-Homebrew').resolve()
            resolved=local.resolve(strict=True)
            if resolved.parent!=download_root or resolved.suffix.lower()!='.nro' or resolved.name!=name or not resolved.is_file():
                raise ValueError('Local download is outside the verified Homebrew download folder')
            resolved.unlink()
            self.status.set('Installed on Switch 2; local download deleted: '+str(resolved))
        except (OSError,ValueError) as exc:
            self.status.set('Installed on Switch 2; could not delete local file: '+str(exc))
            messagebox.showwarning('Local cleanup failed',
                'The Switch 2 upload succeeded, but the Windows file could not be deleted.\\n\\n'+str(exc),
                parent=self)

    def _install_failed(self,error):
        self.set_transfer_dismiss_ready(True)
        self.install_title.set('✗ Installation failed: '+str(error)[:100])
        self.status.set('FTP upload did not complete: '+str(error))

    def install_download(self,path):
        ftp=self.ftp_panel
        name=Path(path).name
        self.install_label.pack(fill='x',padx=12,pady=(5,2))
        self.install_bar.pack(fill='x',padx=12,pady=(0,4))
        self.install_percent_label.pack(anchor='e',padx=12,pady=(0,7))
        self.install_title.set('Preparing Switch 2 FTP upload: /switch/'+name)
        self.install_progress.set(0)
        self.install_percent.set('0%')
        if not ftp.ftp or not ftp.ftp_healthy:
            self._install_failed('FTP disconnected; verified download remains saved.')
            return
        if ftp.busy() or getattr(ftp,'install_preflight_active',False):
            self._install_failed('FTP busy; wait for the active transfer and retry.')
            return
        try:
            # Single-session Switch 2 FTP servers can hang on a second login or NLST.
            # The transfer worker checks the destination with SIZE on this same session.
            ftp.start_transfer('upload','/switch/'+name,path,
                on_progress=lambda count,total:self._install_progress_update(count,total),
                on_complete=lambda:self._install_complete(name,path),
                on_error=lambda error:self._install_failed(error),
                reuse_connection=True,protect_destination=True)
            self.install_title.set('Uploading '+name+' to Switch 2…')
            self.status.set('Installing to /switch/'+name+' via FTP…')
        except Exception as exc:
            self._install_failed(str(exc))
