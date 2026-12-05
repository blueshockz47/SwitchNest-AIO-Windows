"""GitHub Releases updater for SwitchNest Windows. Standard-user GUI only."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
import tkinter as tk
from tkinter import ttk, messagebox

VERSION = "1.0.1-Beta"
REPOSITORY = "blueshockz47/SwitchNest-AIO"
API = f"https://api.github.com/repos/{REPOSITORY}/releases"
USER_AGENT = f"SwitchNest-AIO/{VERSION}"
MAX_ZIP_BYTES = 200 * 1024 * 1024


def version_tuple(version):
    """Compare semantic versions, treating a beta as older than its stable release."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)(?:[-.]?(beta)(?:[.-]?(\d+))?)?", version.strip(), re.I)
    if not m:
        return None
    major, minor, patch, beta, beta_number = m.groups()
    return (int(major), int(minor), int(patch), 0 if beta else 1, int(beta_number or 0))


def request(url):
    if not url.startswith('https://'):
        raise ValueError('Only HTTPS downloads are allowed')
    return urllib.request.Request(url, headers={'User-Agent': USER_AGENT, 'Accept': 'application/vnd.github+json'})


def latest_release():
    with urllib.request.urlopen(request(API), timeout=12) as r:
        releases = json.load(r)
    if not isinstance(releases, list):
        raise ValueError('Unexpected GitHub Releases response')
    candidates = [release for release in releases if not release.get('draft') and version_tuple(release.get('tag_name', ''))]
    if not candidates:
        return None
    data = max(candidates, key=lambda release: version_tuple(release['tag_name']))
    tag = data['tag_name']
    assets = data.get('assets', [])
    # The published beta and subsequent stable builds use one portable ZIP.
    filenames = (f'SwitchNest-AIO-{tag}.zip', f'SwitchNest-Windows-{tag}.zip')
    archives = [a for a in assets if a.get('name') in filenames]
    sums = [a for a in assets if a.get('name') in ('SHA256SUMS', 'SHA256SUMS.txt')]
    if not archives or not sums:
        raise ValueError('Release is missing the portable ZIP or SHA256SUMS.txt')
    archive = archives[0]
    for a in (archive, sums[0]):
        url = a.get('browser_download_url', '')
        if not url.startswith(f'https://github.com/{REPOSITORY}/releases/download/'):
            raise ValueError('Release asset URL is not in the official repository')
    return tag, data.get('body', ''), archive['browser_download_url'], sums[0]['browser_download_url'], archive['name']


def download(url, target, progress=None, max_bytes=MAX_ZIP_BYTES):
    target=Path(target)
    with urllib.request.urlopen(request(url), timeout=30) as response, target.open('wb') as out:
        total=int(response.headers.get('Content-Length','0'))
        if total > max_bytes:
            raise ValueError('Download exceeds size limit')
        count=0
        while True:
            chunk=response.read(128*1024)
            if not chunk: break
            count+=len(chunk)
            if count > max_bytes: raise ValueError('Download exceeds size limit')
            out.write(chunk)
            if progress: progress(count,total)


def verify(zip_path, sums_path, filename):
    sums=Path(sums_path).read_text(encoding='utf-8')
    expected=None
    for line in sums.splitlines():
        m=re.fullmatch(r'([0-9a-fA-F]{64})\s+\*?(.+)',line.strip())
        if m and m.group(2)==filename: expected=m.group(1).lower()
    if expected is None: raise ValueError('SHA256SUMS.txt has no matching archive checksum')
    h=hashlib.sha256()
    with Path(zip_path).open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    if h.hexdigest()!=expected: raise ValueError('Downloaded ZIP SHA-256 does not match')


def validate_zip(zip_path):
    with __import__('zipfile').ZipFile(zip_path) as z:
        names=z.namelist()
        if len(names)>2000: raise ValueError('Too many files in release')
        for item in z.infolist():
            name=item.filename.replace('\\','/')
            parts=Path(name).parts
            if name.startswith('/') or '..' in parts or ':' in name or not parts:
                raise ValueError('Unsafe ZIP path')
            if item.file_size>200*1024*1024:
                raise ValueError('Unexpectedly large file in ZIP')
        if not any(n.endswith(('SwitchNest-AIO.exe', 'SwitchNest-Windows.exe')) for n in names):
            raise ValueError('Release ZIP does not contain a SwitchNest AIO executable')
        if z.testzip(): raise ValueError('Corrupt ZIP archive')


def show_update_dialog(parent):
    win=tk.Toplevel(parent)
    win.title('SwitchNest AIO Update Manager')
    win.geometry('570x350')
    win.transient(parent)
    frame=ttk.Frame(win,padding=15);frame.pack(fill='both',expand=True)
    ttk.Label(frame,text=f'Installed version: v{VERSION}',font=('Segoe UI',12,'bold')).pack(anchor='w')
    status=tk.StringVar(value='Beta channel · Check SwitchNest AIO releases for updates.')
    ttk.Label(frame,textvariable=status,wraplength=530).pack(anchor='w',pady=8)
    notes=tk.Text(frame,height=8,wrap='word');notes.pack(fill='both',expand=True)
    progress=ttk.Progressbar(frame,mode='determinate');progress.pack(fill='x',pady=8)
    buttons=ttk.Frame(frame);buttons.pack(fill='x')
    check=ttk.Button(buttons,text='Check for Updates');check.pack(side='left',padx=4)
    install=ttk.Button(buttons,text='Download Update',state='disabled');install.pack(side='left',padx=4)
    ttk.Button(buttons,text='Close',command=win.destroy).pack(side='right',padx=4)
    state={'release':None,'busy':False}
    def ui(fn):
        try:win.after(0,fn)
        except (RuntimeError,tk.TclError):pass
    def check_update():
        if state['busy']:return
        state['busy']=True;check.configure(state='disabled');install.configure(state='disabled')
        status.set('Checking GitHub Releases...')
        def work():
            try:
                release=latest_release()
                def done():
                    if release is None:
                        state['release']=None
                        status.set('No SwitchNest AIO beta release has been published yet.')
                        notes.delete('1.0','end')
                        notes.insert('end','The first beta is being prepared. Check again after it is published on GitHub.')
                        return
                    state['release']=release
                    tag,body,*_=release
                    newer=version_tuple(tag)>version_tuple(VERSION)
                    status.set(f'{tag} available!' if newer else f'You are up to date (latest: {tag}).')
                    notes.delete('1.0','end');notes.insert('end',body or '(No release notes)')
                    if newer:install.configure(state='normal')
                ui(done)
            except Exception as exc:
                ui(lambda e=str(exc):status.set('Update check failed: '+e))
            finally:ui(lambda:(check.configure(state='normal'),state.update(busy=False)))
        threading.Thread(target=work,daemon=True).start()
    def get_update():
        if state['busy'] or not state['release']:return
        state['busy']=True;install.configure(state='disabled');check.configure(state='disabled')
        tag,body,zip_url,sums_url,filename=state['release']
        def work():
            try:
                folder=Path(tempfile.mkdtemp(prefix='switchnest-update-'))
                zpath=folder/filename;spath=folder/'SHA256SUMS.txt'
                def prog(done,total):
                    ui(lambda d=done,t=total:(progress.configure(value=(d*100/t if t else 0)),status.set(f'Downloaded {d//1024} KiB'+(f' of {t//1024} KiB' if t else ''))))
                download(zip_url,zpath,prog)
                download(sums_url,spath,max_bytes=1024*1024)
                verify(zpath,spath,filename)
                validate_zip(zpath)
                def finished():
                    status.set('Verified download ready. Install using the instructions below.')
                    notes.delete('1.0','end')
                    notes.insert('end',f'Archive: {zpath}\n\nFor safety, close SwitchNest and its helper, then extract the verified ZIP to a NEW folder. Run the new SwitchNest-AIO.exe normally. Do not overwrite a running installation. Your settings are stored in your Windows user profile and will remain available.\n\nThis version intentionally does not silently replace running EXEs.')
                    messagebox.showinfo('Update downloaded and verified','Update ZIP is ready at:\n'+str(zpath)+'\n\nClose SwitchNest, extract to a new folder, and run the new EXE.',parent=win)
                ui(finished)
            except Exception as exc:
                ui(lambda e=str(exc):status.set('Update failed: '+e))
            finally:ui(lambda:(check.configure(state='normal'),state.update(busy=False)))
        threading.Thread(target=work,daemon=True).start()
    check.configure(command=check_update);install.configure(command=get_update)
    return win
