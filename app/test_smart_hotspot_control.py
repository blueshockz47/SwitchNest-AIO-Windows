import ast
import pathlib
import unittest
from unittest.mock import MagicMock, patch

ROOT = pathlib.Path(__file__).parent
SOURCE = (ROOT/'switchnest.py').read_text(encoding='utf-8')

class SmartHotspotTests(unittest.TestCase):
    def test_source_compiles(self):
        ast.parse(SOURCE)
    def test_ssid_only_and_settings_placement(self):
        settings=SOURCE[SOURCE.index('def _build_settings_page(self):'):SOURCE.index('def _build_diagnostics_page(self):')]
        overview=SOURCE[SOURCE.index('def _build_overview(self):'):SOURCE.index('def _build_ftp_page(self):')]
        self.assertIn('self.current_hotspot_ssid',settings)
        self.assertIn('Refresh current SSID',settings)
        self.assertNotIn('self.current_hotspot_ssid',overview)
        self.assertIn('hotspot_control.access_point_info()',SOURCE)
        self.assertNotIn('access_point_info().passphrase',SOURCE)
    def test_restart_requires_owned_running_hotspot(self):
        self.assertIn('not self.auto_hotspot.get() or not self.hotspot_owned or not self.services_requested',SOURCE)
        self.assertIn('self.hotspot_restart_pending = True',SOURCE)
        self.assertIn('self.after(250, self.start_all)',SOURCE)
        self.assertIn('self.hotspot_restart_pending = False',SOURCE)
        self.assertIn('self.stop_all()',SOURCE)
    def test_diagnostics_are_read_only(self):
        part=SOURCE[SOURCE.index('def diagnose_gateway(self):'):SOURCE.index('def restart_hotspot(self):')]
        self.assertIn('Get-NetIPAddress -AddressFamily IPv4',part)
        self.assertIn('hotspot_control.state()',part)
        self.assertNotIn('Set-NetIPAddress',part)
        self.assertNotIn('hotspot_control.start()',part)
    def test_previous_features_still_present(self):
        self.assertIn('def apply_hotspot_wifi(self):',SOURCE)
        self.assertIn('def detect_ip(self):',SOURCE)
        self.assertIn('def start_all(self):',SOURCE)
        self.assertIn('def stop_all(self):',SOURCE)
if __name__=='__main__': unittest.main()
