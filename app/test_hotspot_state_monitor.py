"""Regression checks for non-mutating hotspot shutdown diagnostics."""
import ast
from pathlib import Path
import unittest


class HotspotStateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = Path(__file__).with_name('switchnest.py').read_text(encoding='utf-8')
        cls.tree = ast.parse(cls.source)
        cls.app = next(n for n in cls.tree.body if isinstance(n, ast.ClassDef) and n.name == 'App')
        cls.methods = {n.name: n for n in cls.app.body if isinstance(n, ast.FunctionDef)}

    def test_poll_uses_winrt_operational_state(self):
        method = ast.get_source_segment(self.source, self.methods['poll_tethering_state'])
        self.assertIn('hotspot_control.state()', method)
        self.assertNotIn('hotspot_control.start()', method)
        self.assertNotIn('hotspot_control.stop()', method)

    def test_worker_reports_via_queue(self):
        method = ast.get_source_segment(self.source, self.methods['poll_tethering_state'])
        self.assertIn('self.logq.put(("tethering_state", enabled, ""))', method)

    def test_off_state_alert_is_once_per_outage(self):
        method = ast.get_source_segment(self.source, self.methods['apply_tethering_state'])
        self.assertIn('not self.hotspot_off_alerted', method)
        self.assertIn('self.hotspot_off_alerted = True', method)
        self.assertIn('self.hotspot_off_alerted = False', method)

    def test_no_automatic_restart(self):
        method = ast.get_source_segment(self.source, self.methods['apply_tethering_state'])
        self.assertNotIn('hotspot_control.start(', method)
        self.assertNotIn('self.start_all(', method)

    def test_existing_service_backend_untouched(self):
        self.assertIn('from ftp_client import FTPPanel', self.source)
        self.assertIn('self.helper_command(\'status\'', self.source)


if __name__ == '__main__':
    unittest.main()
