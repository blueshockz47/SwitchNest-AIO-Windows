"""Small display-only thumbnails. No binaries are fetched or executed here."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import os
import re
import struct
import tempfile
import time
from urllib.parse import quote
from urllib.request import build_opener, HTTPRedirectHandler, Request

from PIL import Image, ImageOps

from homebrew_icon_sources import PINNED

SIZE = 40
MAX_ASSET = 2 * 1024 * 1024
MAX_CACHED_IMAGE = 24 * 1024
CACHE_ENTRIES = 128
CACHE_TTL = 7 * 86400
CACHE_DIR = Path(os.environ.get('LOCALAPPDATA', str(Path.home()/'AppData'/'Local'))) / 'SwitchNest' / 'homebrew-thumbnails'
REPO = re.compile(r'[A-Za-z0-9_-][A-Za-z0-9_.-]*/[A-Za-z0-9_-][A-Za-z0-9_.-]*\Z')
PATH = re.compile(r'[A-Za-z0-9_. -]+(?:/[A-Za-z0-9_. -]+)*\.(?:png|jpe?g|webp)\Z', re.I)
PIN = re.compile(r'(?:HEAD|[0-9a-f]{40})\Z')
FORMATS = ['PNG', 'JPEG', 'WEBP']
PROBES = ('icon.png', 'icon.jpg', 'assets/icon.png')


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def source_urls(repo):
    if not isinstance(repo, str) or not REPO.fullmatch(repo):
        return ()
    known = PINNED.get(repo.casefold())
    if known:
        rows = [known]
    else:
        rows = [(repo, 'HEAD', p, None) for p in PROBES]
    return tuple(('https://raw.githubusercontent.com/' + name + '/' + rev + '/' + quote(path), digest)
                 for name, rev, path, digest in rows
                 if REPO.fullmatch(name) and PIN.fullmatch(rev) and PATH.fullmatch(path)
                 and not any(p in ('.','..') for p in path.split('/')))


def thumbnail(data):
    if not (0 < len(data) <= MAX_ASSET):
        raise ValueError('Artwork size is outside bounds')
    with Image.open(BytesIO(data), formats=FORMATS) as src:
        w, h = src.size
        if not (16 <= min(w,h) <= max(w,h) <= 2048) or getattr(src,'is_animated',False):
            raise ValueError('Artwork dimensions are outside bounds')
        image = ImageOps.exif_transpose(src).convert('RGBA')
        image.thumbnail((SIZE,SIZE), Image.Resampling.LANCZOS)
        final = Image.new('RGBA',(SIZE,SIZE))
        final.alpha_composite(image,((SIZE-image.width)//2,(SIZE-image.height)//2))
    out = BytesIO()
    final.save(out,'PNG')
    return out.getvalue()


def _save(path, data):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.tmp', delete=False) as f:
            tmp=Path(f.name)
            try:
                f.write(data)
            except Exception:
                f.close()
                tmp.unlink(missing_ok=True)
                raise
        try:
            os.replace(tmp,path)
        finally:
            tmp.unlink(missing_ok=True)
        entries=[(f.stat().st_mtime,f) for f in path.parent.glob('*.png')]
        for _,old in sorted(entries)[:-CACHE_ENTRIES]:
            old.unlink(missing_ok=True)
    except OSError:
        pass


def _cached(cache, name):
    path = cache / name
    try:
        if path.stat().st_size>MAX_CACHED_IMAGE or time.time()-path.stat().st_mtime>CACHE_TTL:
            return None
        return thumbnail(path.read_bytes())
    except (OSError,ValueError,Image.DecompressionBombError):
        return None


def fetch_icon(repo, cache=None, opener=None):
    urls = source_urls(repo)
    if not urls:
        return None
    cache = Path(cache or CACHE_DIR)
    name = sha256(repr(urls).encode()).hexdigest()+'.png'
    existing = _cached(cache,name)
    if existing is not None:
        return existing
    opener = opener or build_opener(_NoRedirect()).open
    for url, digest in urls:
        try:
            req = Request(url,headers={'User-Agent':'SwitchNest-Homebrew-Artwork/1','Accept':'image/png,image/jpeg,image/webp'})
            with opener(req,timeout=4) as response:
                raw = response.read(MAX_ASSET+1)
            if digest and sha256(raw).hexdigest()!=digest:
                continue
            image=thumbnail(raw)
        except (OSError,ValueError,Image.DecompressionBombError):
            continue
        _save(cache/name,image)
        return image
    return None


def from_nro(path):
    """Read only the ASET icon from a locally downloaded, verified NRO."""
    try:
        with Path(path).open('rb') as f:
            end=os.fstat(f.fileno()).st_size
            header=f.read(32)
            if len(header)!=32 or header[16:20]!=b'NRO0':
                return None
            asset=struct.unpack_from('<I',header,24)[0]
            if not 32<=asset<=end-56:
                return None
            f.seek(asset)
            aset=f.read(56)
            if len(aset)!=56 or aset[:8]!=b'ASET\0\0\0\0':
                return None
            offset,length=struct.unpack_from('<QQ',aset,8)
            if offset<56 or not 0<length<=MAX_ASSET or offset+length>end-asset:
                return None
            f.seek(asset+offset)
            raw=f.read(length)
            return thumbnail(raw) if len(raw)==length else None
    except (OSError,ValueError,Image.DecompressionBombError):
        return None
