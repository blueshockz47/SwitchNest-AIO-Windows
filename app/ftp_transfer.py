"""SwitchNest's synchronous FTP data pump, wrapped by the desktop queue worker."""
import ftplib
import json
import os
from pathlib import Path
import posixpath
import socket
import stat
import threading
import time
import uuid

CHUNK = 256 * 1024
PROGRESS_INTERVAL = 0.2
DATA_TIMEOUT = 15
PART = '.switchnest-part'
META = '.json'
UNAVAILABLE = {'500', '501', '502', '504', '550'}


class ProgressMeter:
    def __init__(self, emit, total, offset=0):
        self.emit, self.total = emit, total
        self.count = self.last_count = offset
        self.last_time = time.monotonic()
        self.speed = 0.0

    def advance(self, n, force=False):
        self.count += n
        now = time.monotonic()
        elapsed = now - self.last_time
        if not force and elapsed < PROGRESS_INTERVAL:
            return
        if elapsed > 0 and self.count > self.last_count:
            sample = (self.count - self.last_count) / elapsed
            self.speed = sample if not self.speed else 0.7 * self.speed + 0.3 * sample
        self.emit('progress', self.count, self.total, self.speed)
        self.last_time, self.last_count = now, self.count


class Cancelled(Exception):
    pass


def remote_path(value):
    """Treat paths as data, and require an absolute canonical file path."""
    if not isinstance(value, str) or not value.startswith('/') or value.endswith('/'):
        raise ValueError('Choose an absolute FTP file path')
    if any(ord(c) < 32 or ord(c) == 127 for c in value) or '\\' in value:
        raise ValueError('FTP filename contains an unsupported control character or separator')
    if any(p in ('', '.', '..') for p in value[1:].split('/')):
        raise ValueError('FTP path contains an empty or relative component')
    return value


def local_name(value):
    bad = '<>:"/\\|?*'
    reserved = {'CON', 'PRN', 'AUX', 'NUL', *(f'{p}{i}' for p in ('COM','LPT') for i in '123456789¹²³')}
    if (not value or value.endswith(('.', ' ')) or
            value.split('.', 1)[0].rstrip(' ').upper() in reserved or
            any(c in bad or ord(c) < 32 or ord(c) == 127 for c in value)):
        raise ValueError('Filename is not supported on Windows')
    return value


def _exists(path):
    return os.path.lexists(path)


def _publish_local(part, target):
    # Windows rename is no-replace. POSIX rename is not, so publish with an
    # exclusive hard link in the same directory, then drop the staging name.
    if os.name == 'nt':
        part.rename(target)
    else:
        os.link(part, target, follow_symlinks=False)
        try:
            part.unlink()
        except OSError:
            pass  # The completed target is already committed.


class Transfer:
    def __init__(self, host, port, username, password, direction, remote, local,
                 emit, existing_ftp=None, protect_destination=False):
        self.host, self.port, self.username, self.password = host, int(port), username, password
        self.direction, self.remote, self.local, self.emit = direction, remote, Path(local), emit
        self.cancelled, self.done = threading.Event(), threading.Event()
        self.ftp = self.data = self.thread = None
        self.existing_ftp = existing_ftp
        # The old caller argument remains accepted. All uploads now protect the destination.
        self._lock = threading.Lock()
        self._committing = False
        self._broken = False
        self.reusable = False
        self._part = self._manifest = self._remote_stage = None

    def start(self):
        if self.thread is not None:
            raise RuntimeError('A transfer instance can only run once')
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def cancel(self):
        with self._lock:
            if self.done.is_set() or self._committing:
                return False
            self.cancelled.set()
            # Shutdown wakes a blocked reader or writer without racing ftplib's
            # control file object. Only the worker closes the control session.
            for stream in (self.data, getattr(self.ftp, 'sock', None)):
                if stream is not None:
                    try:
                        stream.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
        return True

    def _check(self):
        if self.cancelled.is_set():
            raise Cancelled('Transfer cancelled')

    def _commit(self):
        with self._lock:
            self._check()
            self._committing = True

    def _size(self, name):
        self.ftp.voidcmd('TYPE I')
        try:
            size = self.ftp.size(name)
        except ftplib.error_perm as exc:
            if str(exc)[:3] not in UNAVAILABLE and str(exc)[:3] != '200':
                raise
            return None
        except ftplib.error_reply as exc:
            if str(exc)[:3] == '200':
                return None
            raise
        return size if isinstance(size, int) and size >= 0 else None

    def _modified(self, name):
        try:
            reply = self.ftp.sendcmd('MDTM ' + name)
        except ftplib.error_perm as exc:
            if str(exc)[:3] not in UNAVAILABLE:
                raise
            return None
        stamp = reply[4:].strip().split('.', 1)[0]
        return reply.startswith('213 ') and len(stamp) == 14 and stamp.isascii() and stamp.isdecimal() and reply[4:].strip() or None

    def _remote_stamp(self):
        return self._size(self.remote), self._modified(self.remote)

    def _absent(self):
        if self._size(self.remote) is not None:
            raise FileExistsError('Remote destination already exists: ' + self.remote)
        try:
            reply = self.ftp.sendcmd('MLST ' + self.remote)
        except ftplib.error_perm as exc:
            if str(exc)[:3] not in UNAVAILABLE:
                raise
        else:
            if reply.startswith('250'):
                raise FileExistsError('Remote destination already exists: ' + self.remote)
            raise RuntimeError('Unexpected FTP status while checking the destination')
        # A 550 alone can mean "not permitted", not "not found". Require a
        # successful parent listing instead of guessing that a file is absent.
        parent, name = posixpath.split(self.remote)
        try:
            result = self.ftp.nlst(parent or '/')
        except ftplib.error_perm as exc:
            raise RuntimeError('Could not verify the remote destination. No file was replaced.') from exc
        if any(posixpath.basename(item.rstrip('/')).casefold() == name.casefold() for item in result):
            raise FileExistsError('Remote destination already exists: ' + self.remote)

    def _data_channel(self, command, offset=0):
        self._check()
        # NLST/LIST can switch ftplib's session to ASCII. Always reassert binary.
        self.ftp.voidcmd('TYPE I')
        stream = self.ftp.transfercmd(command, rest=offset or None)
        with self._lock:
            self.data = stream
        try:
            stream.settimeout(DATA_TIMEOUT)
            self._check()
            return stream
        except BaseException:
            self._finish_data(stream)
            self._broken = True
            raise

    def _finish_data(self, stream):
        with self._lock:
            self.data = None
        stream.close()

    def _download(self):
        local = self.local
        if _exists(local):
            raise FileExistsError(f'Destination already exists: {local}')
        part, meta = Path(str(local) + PART), Path(str(local) + PART + META)
        total, stamp = self._remote_stamp()
        peer = self.ftp.sock.getpeername()
        identity = {'v': 1, 'host': peer[0], 'port': peer[1], 'user': self.username, 'remote': self.remote}
        info = {**identity, 'size': total, 'modified': stamp}
        offset = 0
        if _exists(part) or _exists(meta):
            if (part.is_symlink() or meta.is_symlink() or not part.is_file() or
                    not meta.is_file() or meta.stat().st_size > 16384):
                raise FileExistsError('Unrecognized partial; move it aside before retrying')
            try:
                previous = json.loads(meta.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                raise FileExistsError('Unreadable partial metadata; move it aside before retrying')
            if not isinstance(previous, dict) or any(previous.get(k) != v for k, v in identity.items()):
                raise FileExistsError('Existing partial belongs to a different transfer')
            left = part.stat().st_size
            if total is not None and stamp and previous == info and 0 < left < total:
                offset = left
        else:
            with part.open('xb'):
                pass
            try:
                with meta.open('x', encoding='utf-8') as out:
                    json.dump(info, out)
            except Exception:
                part.unlink()
                raise
        self._part, self._manifest = part, meta
        if not offset:
            # Atomically refresh the manifest before using a new local prefix.
            # Truncate first so a crash cannot leave a previous prefix labeled as new.
            with part.open('wb'):
                pass
            self._replace_meta(meta, info)
        if offset:
            try:
                stream = self._data_channel('RETR ' + self.remote, offset)
            except ftplib.error_perm as exc:
                if str(exc)[:3] not in UNAVAILABLE:
                    raise
                offset = 0
                stream = self._data_channel('RETR ' + self.remote)
        else:
            stream = self._data_channel('RETR ' + self.remote)
        meter = ProgressMeter(self.emit, total, offset)
        self.emit('progress', offset, total, 0.0)
        self._broken = True  # Never reuse a session without the final transfer response.
        try:
            with part.open('ab' if offset else 'wb') as output:
                while True:
                    self._check()
                    block = stream.recv(CHUNK)
                    if not block:
                        break
                    if total is not None and meter.count + len(block) > total:
                        raise IOError('Download exceeded the expected size')
                    output.write(block)
                    meter.advance(len(block))
                output.flush()
                os.fsync(output.fileno())
        finally:
            self._finish_data(stream)
        self._check()
        self.ftp.voidresp()
        self._broken = False
        if total is not None and meter.count != total:
            raise IOError(f'Incomplete download: expected {total} bytes, got {meter.count}')
        if (stamp and self._modified(self.remote) != stamp) or (total is not None and self._size(self.remote) != total):
            # This prefix can no longer be trusted, even if a future retry sees
            # the original timestamp. Force a fresh download next time.
            self._replace_meta(meta, {**info, 'modified': None})
            raise IOError('Remote file changed during the download; retry to restart')
        self._commit()
        _publish_local(part, local)
        self._part = None
        try:
            meta.unlink()
        except OSError:
            pass
        meter.advance(0, force=True)

    @staticmethod
    def _replace_meta(meta, info):
        temp = meta.with_name(meta.name + '.' + uuid.uuid4().hex)
        try:
            with temp.open('x', encoding='utf-8') as out:
                json.dump(info, out)
            os.replace(temp, meta)
        finally:
            if temp.exists():
                temp.unlink()

    def _upload(self):
        self._absent()
        with self.local.open('rb') as source:
            before = os.fstat(source.fileno())
            if not stat.S_ISREG(before.st_mode):
                raise ValueError('Only regular local files can be uploaded')
            total = before.st_size
            meter = ProgressMeter(self.emit, total)
            parent = posixpath.dirname(self.remote)
            self._remote_stage = parent.rstrip('/') + '/.switchnest-' + uuid.uuid4().hex + PART
            stream = self._data_channel('STOR ' + self._remote_stage)
            self._broken = True
            try:
                while True:
                    self._check()
                    block = source.read(CHUNK)
                    if not block:
                        break
                    if meter.count + len(block) > total:
                        raise IOError('The local file grew during the upload')
                    stream.sendall(block)
                    meter.advance(len(block))
            finally:
                self._finish_data(stream)
            self._check()
            self.ftp.voidresp()
            self._broken = False
            after = os.fstat(source.fileno())
            if meter.count != total or (after.st_size, after.st_mtime_ns) != (total, before.st_mtime_ns):
                raise IOError('Local file changed during the upload')
        reported = self._size(self._remote_stage)
        if reported is not None and reported != total:
            raise IOError('Server reports an incomplete staged upload')
        self._absent()
        self._commit()
        self.ftp.rename(self._remote_stage, self.remote)
        self._remote_stage = None
        meter.advance(0, force=True)

    def _run(self):
        outcome = ('error', 'Transfer did not finish')
        try:
            remote_path(self.remote)
            if self.direction == 'download':
                local_name(self.local.name)
            elif self.direction != 'upload':
                raise ValueError('Choose upload or download')
            self._check()
            ftp = self.existing_ftp or ftplib.FTP()
            with self._lock:
                self.ftp = ftp
            if self.existing_ftp is None:
                ftp.connect(self.host, self.port, timeout=12)
                ftp.login(self.username, self.password)
                ftp.set_pasv(True)
            self._check()
            ftp.voidcmd('TYPE I')
            (self._download if self.direction == 'download' else self._upload)()
            outcome = ('complete', str(self.local))
        except Cancelled:
            outcome = ('cancelled', 'Transfer cancelled')
        except Exception as exc:
            if isinstance(exc, (ConnectionError, TimeoutError, EOFError, ftplib.error_proto, ftplib.error_temp, ftplib.error_reply)):
                self._broken = True
            # A lost response after RNTO can leave a completed upload. Never retry
            # a rename automatically or assume the final name is absent.
            if self._committing and self._remote_stage and self._broken:
                outcome = ('error', 'Upload result unknown. Reconnect and check the destination before retrying.')
            elif self.cancelled.is_set():
                outcome = ('cancelled', 'Transfer cancelled')
            else:
                outcome = ('error', str(exc) or type(exc).__name__)
        finally:
            self.reusable = bool(self.ftp is not None and not self._broken and not self.cancelled.is_set())
            if self._part and self._part.exists():
                self.emit('partial', str(self._part))
            if self._remote_stage:
                if self.reusable and not self._committing:
                    try:
                        self.ftp.delete(self._remote_stage)
                        self._remote_stage = None
                    except ftplib.all_errors:
                        self.reusable = False
                if self._remote_stage:
                    self.emit('partial', 'Remote partial may remain: ' + self._remote_stage)
            if self.ftp and (self.existing_ftp is None or not self.reusable):
                try:
                    self.ftp.close()
                except OSError:
                    pass
            try:
                self.emit(*outcome)
            finally:
                self.done.set()
