import ast
import ftplib
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from ftp_transfer import ProgressMeter, CHUNK
from unittest.mock import Mock

SOURCE = Path(__file__).with_name("ftp_client.py").read_text(encoding="utf-8")
PANEL = next(n for n in ast.parse(SOURCE).body if isinstance(n, ast.ClassDef) and n.name == "FTPPanel")
METHODS = {n.name:n for n in PANEL.body if isinstance(n, ast.FunctionDef)}

def method(name):
    ns = {"ftplib":ftplib}
    exec(compile(ast.Module(body=[METHODS[name]], type_ignores=[]), "<test>", "exec"), ns)
    return ns[name]

class ReliabilityTests(unittest.TestCase):
    def test_progress_throttling_and_final_count(self):
        events = []
        with patch('ftp_transfer.time.monotonic', side_effect=[0, 0.01, 0.1, 0.21, 0.22, 0.23]):
            meter = ProgressMeter(lambda *args: events.append(args), 100)
            for n in (10, 20, 30, 40):
                meter.advance(n)
            meter.advance(0, force=True)
        self.assertEqual([event[1] for event in events], [60, 100])
        self.assertTrue(all(event[3] > 0 for event in events))
        self.assertEqual(CHUNK, 256 * 1024)

    def test_complete_mlsd_avoids_redundant_listing(self):
        ftp = Mock()
        ftp.pwd.return_value = "/switch"
        ftp.mlsd.return_value = [
            (".", {"type": "cdir"}),
            ("bios", {"type": "dir"}),
            ("test.bin", {"type": "file", "size": "12"})]
        current, names, metadata = method("_listing")(SimpleNamespace(ftp=ftp))
        self.assertEqual(current, "/switch")
        self.assertEqual(names, ["bios", "test.bin"])
        self.assertEqual(metadata["bios"]["type"], "dir")
        ftp.nlst.assert_not_called()
        ftp.retrlines.assert_not_called()

    def test_list_fallback(self):
        ftp = Mock()
        ftp.pwd.return_value = "/"
        ftp.nlst.return_value = ["bios", "test.bin"]
        ftp.mlsd.side_effect = ftplib.error_perm("500 unsupported")
        ftp.retrlines.side_effect = lambda cmd, cb: [cb(line) for line in (
            "drwxr-xr-x 1 user group 0 Nov 24 12:00 bios",
            "-rw-r--r-- 1 user group 12 Nov 24 12:00 test.bin")]
        _, _, metadata = method("_listing")(SimpleNamespace(ftp=ftp))
        self.assertEqual(metadata["bios"]["type"], "dir")
        self.assertEqual(metadata["test.bin"]["size"], "12")

    def test_reset_not_swallowed(self):
        ftp = Mock()
        ftp.nlst.return_value = ["bios"]
        ftp.mlsd.side_effect = ConnectionResetError(10054, "reset")
        with self.assertRaises(ConnectionResetError):
            method("_listing")(SimpleNamespace(ftp=ftp))
        ftp.retrlines.assert_not_called()

    def test_transfer_footer_reserved_before_browser(self):
        body = ast.get_source_segment(SOURCE, METHODS["__init__"])
        self.assertLess(body.index('footer.pack(side="bottom"'), body.index('panes.pack(fill="both"'))
        self.assertIn("self.progress.pack(", body)
        self.assertIn("command=self.queue_tree.yview", body)

    def test_single_session_and_probe_guard(self):
        body = ast.get_source_segment(SOURCE, METHODS["_start_next"])
        self.assertIn("existing_ftp=self.ftp,", body)
        self.assertIn("self.health_probe_active", body)
        self.assertIn("self.ftp_healthy", body)

if __name__ == "__main__":
    unittest.main()
