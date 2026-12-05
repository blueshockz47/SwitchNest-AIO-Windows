"""Read-only Switch 2 homebrew discovery; community links are never install authorization."""
import json
import os
from pathlib import Path
import homebrew_catalog_sources
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

REDDIT_URL = 'https://www.reddit.com/r/switch2hacks/new.json?limit=25'
AGENT = 'SwitchNest-Windows-Homebrew/1.1.5.2 (read-only)'
MAX_BYTES = 1024 * 1024
REPO_RE = re.compile(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z')
POST_RE = re.compile(r'/r/switch2hacks/comments/[A-Za-z0-9]+/[^?#]*\Z', re.I)
TERMS = ('switch 2', 'switch2', 'kaihen', 'libounce', 'homebrew', 'release', 'github', 'port')
_cache = {}
_cache_until = 0
CACHE_PATH = Path.home() / 'AppData' / 'Local' / 'SwitchNest' / 'homebrew-discovery.json'
CACHE_SECONDS = 24 * 3600
DIRECTORY_URL = 'https://switch2homebrew.com/'

def load_cache(path=None, now=None):
    path = path or CACHE_PATH
    now = time.time() if now is None else now
    try:
        if path.stat().st_size > 2 * MAX_BYTES:
            return None
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict) or not isinstance(data.get('checked_at'), (int, float)):
            return None
        if not all(isinstance(data.get(key), list) for key in ('github', 'reddit', 'catalog', 'warnings')):
            return None
        return dict(data, cached=True, stale=(now - data['checked_at'] >= CACHE_SECONDS))
    except (OSError, ValueError, TypeError, KeyError):
        return None

def save_cache(data, path=None):
    path = path or CACHE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def get_json(url, opener=None):
    host = urlsplit(url).hostname
    if urlsplit(url).scheme != 'https' or host not in ('api.github.com', 'www.reddit.com'):
        raise ValueError('Unsupported discovery host')
    request = urllib.request.Request(url, headers={'User-Agent': AGENT, 'Accept': 'application/json'})
    with (opener or urllib.request.urlopen)(request, timeout=12) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('Discovery response too large')
    return json.loads(raw)

def github_updates(repos, fetch=get_json, limit=8):
    results = []
    warnings = []
    for repo in dict.fromkeys(repos):
        if not REPO_RE.fullmatch(repo) or any(part in ('.', '..') or part.startswith('.') for part in repo.split('/')):
            continue
        if len(results) >= limit:
            break
        try:
            data = fetch('https://api.github.com/repos/' + repo + '/releases/latest')
            tag = data.get('tag_name', 'unknown')
            if not isinstance(tag, str):
                continue
            results.append({'name': repo, 'version': tag[:80],
                            'url': 'https://github.com/' + repo + '/releases',
                            'status': 'GitHub metadata — verify compatibility before use'})
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 429):
                warnings.append('GitHub rate limit reached; try later')
                break
            warnings.append('GitHub release unavailable: ' + repo)
        except (OSError, ValueError, TypeError, KeyError):
            warnings.append('GitHub release unavailable: ' + repo)
    return results, warnings

def reddit_discover(fetch=get_json):
    data = fetch(REDDIT_URL)
    posts = []
    for item in data.get('data', {}).get('children', [])[:25]:
        post = item.get('data', {}) if isinstance(item, dict) else {}
        title, path = post.get('title'), post.get('permalink')
        if not isinstance(title, str) or not isinstance(path, str):
            continue
        if not POST_RE.fullmatch(path) or not any(t in title.casefold() for t in TERMS):
            continue
        posts.append({'name': title[:140], 'url': 'https://www.reddit.com' + path,
                      'status': 'Unverified Reddit discovery — open in browser only'})
    return posts[:15]

def check_now(repos, fetch=get_json, now=None, catalog_fetch=None, persistent=True, force=False):
    global _cache, _cache_until
    now = time.time() if now is None else now
    if not force and now < _cache_until:
        return dict(_cache, cached=True)
    if persistent and not force:
        disk = load_cache(now=now)
        if disk and not disk['stale']:
            _cache, _cache_until = disk, now + 3600
            return disk
    github, warnings = github_updates(repos, fetch=fetch)
    try:
        reddit = reddit_discover(fetch=fetch)
    except (OSError, ValueError, TypeError, KeyError):
        reddit = []
        warnings.append('Reddit unavailable; GitHub discovery still works')
    try:
        catalog, catalog_warnings = homebrew_catalog_sources.discover(fetch=catalog_fetch or homebrew_catalog_sources.get_text)
        warnings.extend(catalog_warnings)
    except (OSError, ValueError, TypeError, UnicodeError):
        catalog = []
        warnings.append('Community catalogs unavailable')
    result = {'github': github, 'reddit': reddit, 'catalog': catalog,
              'directory': DIRECTORY_URL, 'warnings': warnings,
              'cached': False, 'stale': False, 'checked_at': now}
    if persistent:
        try:
            save_cache(result)
        except OSError:
            warnings.append('Could not save homebrew discovery cache')
    _cache, _cache_until = result, now + 3600
    return result
