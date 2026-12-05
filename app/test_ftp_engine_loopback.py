"""Integration tests: only a local test fixture on 127.0.0.1 is contacted."""
import ftplib
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest

from ftp_transfer import META, PART, Transfer
try:
    from pyftpdlib.authorizers import DummyAuthorizer
    from pyftpdlib.handlers import FTPHandler, ThrottledDTPHandler
    from pyftpdlib.ioloop import IOLoop
    from pyftpdlib.servers import FTPServer
except ImportError:
    FTPServer = None


@unittest.skipIf(FTPServer is None, 'Install requirements-ftp-test.txt for loopback FTP tests')
class FTPEngineTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        home = Path(self.temp.name)
        self.server_path = home / 'server'
        self.client_path = home / 'client'
        self.server_path.mkdir()
        self.client_path.mkdir()
        self.commands = []
        self.ready = threading.Event()
        self.rest = True
        self.metadata = True
        self.close_after_rename = False
        self.inject_target = False
        case = self

        class Slow(ThrottledDTPHandler):
            write_limit = 16 * 1024

        class Server(FTPHandler):
            def ftp_REST(self, line):
                case.commands.append(('REST', line))
                if not case.rest:
                    return self.respond('502 Restart unavailable')
                return super().ftp_REST(line)

            def ftp_MDTM(self, path):
                if not case.metadata:
                    return self.respond('502 Timestamp unavailable')
                return super().ftp_MDTM(path)

            def ftp_RETR(self, path):
                case.ready.set()
                return super().ftp_RETR(path)

            def ftp_STOR(self, file, mode='w'):
                case.commands.append(('STOR', Path(file).name))
                return super().ftp_STOR(file, mode)

            def on_file_received(self, name):
                if case.inject_target:
                    (case.server_path / 'race.bin').write_bytes(b'keep')

            def ftp_RNTO(self, path):
                case.commands.append(('RNTO', Path(path).name))
                if case.close_after_rename:
                    self.fs.rename(self._rnfr, path)
                    self.close()
                    return
                return super().ftp_RNTO(path)

        auth = DummyAuthorizer()
        auth.add_user('fixture', 'local-test-only', str(self.server_path), perm='elradfmwMT')
        Server.authorizer = auth
        self.handler, self.slow_handler = Server, Slow
        self.loop = IOLoop()
        self.server = FTPServer(('127.0.0.1', 0), Server, ioloop=self.loop)
        self.port = self.server.socket.getsockname()[1]
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       kwargs={'timeout': .02, 'handle_exit': False}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.server.close_all()
        self.thread.join(3)

    def transfer(self, direction, remote, path, callback=None, borrowed=None):
        events = []
        def emit(*event):
            events.append(event)
            if callback:
                callback(*event)
        t = Transfer('127.0.0.1', self.port, 'fixture', 'local-test-only', direction,
                     remote, path, emit, existing_ftp=borrowed)
        t.start()
        return t, events

    def finish(self, t, events, kind):
        self.assertTrue(t.done.wait(7), events)
        self.assertEqual(events[-1][0], kind, events)
        self.assertEqual(sum(event[0] in ('complete','error','cancelled') for event in events), 1)
        return events[-1][1]

    def source(self, name='file.bin', data=None):
        f = self.server_path / name
        f.write_bytes(data if data is not None else bytes(range(256)) * 32768)
        return f

    def partial(self, path, remote, count, include_stamp=True):
        ftp = ftplib.FTP()
        ftp.connect('127.0.0.1', self.port, timeout=3)
        ftp.login('fixture','local-test-only')
        ftp.voidcmd('TYPE I')
        source = self.server_path / remote.lstrip('/')
        size = ftp.size(remote)
        modified = ftp.sendcmd('MDTM '+remote)[4:].strip() if include_stamp else None
        ftp.quit()
        part = Path(str(path)+PART)
        if count < 16 * 1024 * 1024:
            with source.open('rb') as f:
                part.write_bytes(f.read(count))
        else:
            with part.open('wb') as f:
                f.truncate(count)
        Path(str(part)+META).write_text(json.dumps(dict(v=1, host='127.0.0.1',
            port=self.port, user='fixture', remote=remote, size=size, modified=modified)))

    def test_roundtrip_multichunk_and_zero_byte(self):
        for name, data in [('payload.bin', os.urandom(3*1024*1024)), ('empty.bin', b'')]:
            local = self.client_path / name
            local.write_bytes(data)
            self.finish(*self.transfer('upload', '/'+name, local), 'complete')
            self.assertEqual((self.server_path/name).read_bytes(),data)
            local.unlink()
            self.finish(*self.transfer('download', '/'+name, local), 'complete')
            self.assertEqual(hashlib.sha256(local.read_bytes()).digest(),hashlib.sha256(data).digest())
            self.assertFalse(Path(str(local)+PART).exists())
        self.assertEqual(list(self.server_path.glob('*.switchnest-part')),[])

    def test_existing_files_and_target_created_while_uploading(self):
        target = self.source(data=b'keep')
        local = self.client_path/'upload.bin'
        local.write_bytes(b'new')
        self.finish(*self.transfer('upload','/file.bin',local),'error')
        self.assertEqual(target.read_bytes(),b'keep')
        self.inject_target = True
        self.finish(*self.transfer('upload','/race.bin',local),'error')
        self.assertEqual((self.server_path/'race.bin').read_bytes(),b'keep')
        self.assertEqual(len([v for k,v in self.commands if k=='RNTO']),0)
        self.assertEqual(list(self.server_path.glob('*.switchnest-part')),[])
        self.finish(*self.transfer('download','/file.bin',local),'error')
        self.assertEqual(local.read_bytes(),b'new')

    def test_resume_and_rest_unsupported_restart(self):
        remote = self.source()
        for supported in (True,False):
            self.rest = supported
            self.commands.clear()
            local = self.client_path / f'resume-{supported}.bin'
            self.partial(local,'/file.bin', 65000)
            self.finish(*self.transfer('download','/file.bin',local),'complete')
            self.assertIn(('REST','65000'),self.commands)
            self.assertEqual(local.read_bytes(),remote.read_bytes())

    @unittest.skipIf(os.name == "nt", "Sparse offset test runs on a POSIX filesystem")
    def test_resume_over_four_gibibytes_without_copying_prefix(self):
        offset = (1 << 32) + 99
        target = self.server_path/'sparse.bin'
        with target.open('wb') as f:
            f.seek(offset)
            f.write(b'known final bytes')
        local = self.client_path/'sparse.bin'
        self.partial(local,'/sparse.bin',offset)
        self.finish(*self.transfer('download','/sparse.bin',local),'complete')
        self.assertIn(('REST',str(offset)),self.commands)
        self.assertEqual(local.stat().st_size,target.stat().st_size)
        with local.open('rb') as f:
            f.seek(offset)
            self.assertEqual(f.read(),b'known final bytes')

    def test_restarts_if_timestamp_changes_or_is_unavailable(self):
        remote = self.source()
        for name in ('changed','no-stamp'):
            local = self.client_path / (name+'.bin')
            self.partial(local,'/file.bin',3000,include_stamp=name!='no-stamp')
            if name=='changed':
                m=remote.stat().st_mtime+5
                os.utime(remote,(m,m))
            self.commands.clear()
            self.finish(*self.transfer('download','/file.bin',local),'complete')
            self.assertFalse(self.commands)
            self.assertEqual(local.read_bytes(),remote.read_bytes())

    def test_cancellation_unblocks_data_and_keeps_resume_prefix(self):
        remote = self.source()
        self.handler.dtp_handler = self.slow_handler
        local = self.client_path/'cancel.bin'
        t, events = self.transfer('download','/file.bin',local)
        self.assertTrue(self.ready.wait(3))
        part = Path(str(local)+PART)
        deadline=time.monotonic()+3
        while part.stat().st_size==0 and time.monotonic()<deadline:
            time.sleep(.01)
        self.assertGreater(part.stat().st_size,0)
        start=time.monotonic()
        self.assertTrue(t.cancel())
        self.finish(t,events,'cancelled')
        self.assertLess(time.monotonic()-start,1.5)
        self.assertFalse(local.exists())
        self.assertTrue(part.exists())
        self.handler.dtp_handler = FTPHandler.dtp_handler
        self.finish(*self.transfer('download','/file.bin',local),'complete')
        self.assertEqual(local.read_bytes(),remote.read_bytes())
        self.assertTrue(any(kind=='REST' for kind,_ in self.commands))

    def test_unknown_rename_outcome_does_not_repeat_commit(self):
        self.close_after_rename = True
        local = self.client_path/'payload.bin'
        local.write_bytes(b'payload')
        note=self.finish(*self.transfer('upload','/ambiguous.bin',local),'error')
        self.assertIn('result unknown',note)
        self.assertEqual((self.server_path/'ambiguous.bin').read_bytes(),b'payload')
        self.assertEqual([x for x in self.commands if x[0]=='RNTO'],[('RNTO','ambiguous.bin')])

    def test_download_without_size_and_mtime_is_byte_exact(self):
        class Minimal(self.handler):
            def ftp_SIZE(self, path):
                return self.respond('502 Size unavailable')
        self.server.handler = Minimal
        self.metadata = False
        src = self.source(data=b'a\r\nb' * 10000)
        local = self.client_path/'unknown.bin'
        t, events = self.transfer('download','/file.bin',local)
        self.finish(t,events,'complete')
        self.assertEqual(local.read_bytes(),src.read_bytes())
        self.assertTrue(all(e[2] is None for e in events if e[0]=='progress'))

    def test_unowned_partial_is_not_replaced(self):
        self.source(data=b'server file')
        local = self.client_path/'existing-part.bin'
        partial = Path(str(local)+PART)
        partial.write_bytes(b'old user data')
        self.finish(*self.transfer('download','/file.bin',local),'error')
        self.assertEqual(partial.read_bytes(),b'old user data')
        self.assertFalse(local.exists())

    def test_borrowed_session_remains_usable_after_completed_transfer(self):
        self.source(data=b'test borrowed session')
        local = self.client_path/'borrowed.bin'
        ftp = ftplib.FTP()
        ftp.connect('127.0.0.1',self.port,timeout=3)
        ftp.login('fixture','local-test-only')
        try:
            t, events = self.transfer('download','/file.bin',local,borrowed=ftp)
            self.finish(t,events,'complete')
            self.assertTrue(t.reusable)
            self.assertTrue(ftp.voidcmd('NOOP').startswith('200'))
        finally:
            ftp.close()


if __name__ == '__main__':
    unittest.main()
