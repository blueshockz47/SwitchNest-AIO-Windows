"""Persistent non-secret settings; passwords deliberately never saved."""
import json
import os
from pathlib import Path

CONFIG = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'SwitchNest' / 'settings.json'
DEFAULTS = {'gateway':'192.168.137.1','switch_ip':'192.168.137.235',
            'ftp_host':'','last_verified_ftp_ip':'','ftp_port':'1337','ftp_user':'anonymous',
            'last_local_folder':'','last_remote_folder':'/', 'auto_hotspot':'true'}

def load():
    try:
        data=json.loads(CONFIG.read_text(encoding='utf-8'))
        saved = {k:str(v) for k,v in data.items() if k in DEFAULTS}
        # Migrate the old release's port 21 to the user's confirmed 1337 default.
        # Explicit non-21 ports remain unchanged.
        if saved.get('ftp_port') == '21':
            saved['ftp_port'] = '1337'
        return {**DEFAULTS, **saved}
    except (OSError, ValueError, TypeError):
        return dict(DEFAULTS)

def save(**changes):
    current=load()
    current.update({k:str(v) for k,v in changes.items() if k in DEFAULTS})
    CONFIG.parent.mkdir(parents=True,exist_ok=True)
    temp=CONFIG.with_suffix('.tmp')
    temp.write_text(json.dumps(current,indent=2),encoding='utf-8')
    temp.replace(CONFIG)
