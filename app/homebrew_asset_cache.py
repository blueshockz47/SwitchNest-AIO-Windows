"""Persistent 24-hour cache for SHA-256 eligible GitHub release assets."""
import json
import os
from pathlib import Path
import re
import time

TTL_SECONDS=24*3600
MAX_CACHE_BYTES=2*1024*1024
CACHE_PATH=Path(os.environ.get('LOCALAPPDATA',str(Path.home()/'AppData'/'Local')))/'SwitchNest'/'homebrew-release-assets.json'
_REPO=re.compile(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z')
_SHA=re.compile(r'sha256:[a-fA-F0-9]{64}\Z')

def valid_assets(repo,assets):
    if not isinstance(repo,str) or not _REPO.fullmatch(repo) or not isinstance(assets,list) or len(assets)>100:return False
    for a in assets:
        if not isinstance(a,dict) or a.get('repo')!=repo:return False
        name=a.get('name')
        if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9_.() -]+',name) or not name.lower().endswith(('.nro','.zip')):return False
        if not isinstance(a.get('size'),int) or not 0<a['size']<=1024**3:return False
        if not isinstance(a.get('digest'),str) or not _SHA.fullmatch(a['digest']):return False
        if not isinstance(a.get('url'),str) or not a['url'].startswith('https://github.com/'+repo+'/releases/download/'):return False
    return True

def load(path=None,now=None):
    path=Path(path or CACHE_PATH);now=time.time() if now is None else now
    try:
        if path.stat().st_size>MAX_CACHE_BYTES:return {}
        data=json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data,dict) or data.get('version')!=1:return {}
        entries=data.get('entries',{})
        if not isinstance(entries,dict) or len(entries)>500:return {}
        result={}
        for repo,item in entries.items():
            if not isinstance(item,dict):continue
            ts=item.get('checked_at');assets=item.get('assets')
            if isinstance(ts,(int,float)) and 0<=now-ts<TTL_SECONDS and valid_assets(repo,assets):
                result[repo]={'checked_at':ts,'version':str(item.get('version','unknown'))[:80],'assets':assets}
        return result
    except (OSError,ValueError,TypeError,KeyError):
        return {}

def save(entries,path=None):
    path=Path(path or CACHE_PATH)
    path.parent.mkdir(parents=True,exist_ok=True)
    payload={'version':1,'entries':entries}
    raw=json.dumps(payload,ensure_ascii=False)
    if len(raw.encode('utf-8'))>MAX_CACHE_BYTES:raise ValueError('Homebrew asset cache too large')
    tmp=path.with_name(path.name+'.tmp')
    try:
        tmp.write_text(raw,encoding='utf-8')
        os.replace(tmp,path)
    finally:
        tmp.unlink(missing_ok=True)
