import ast
import pathlib
import unittest

SOURCE=(pathlib.Path(__file__).parent/'switchnest.py').read_text(encoding='utf-8')

class HotspotSettingsPlacementTests(unittest.TestCase):
    def test_editor_only_in_settings_page(self):
        ast.parse(SOURCE)
        overview=SOURCE[SOURCE.index('def _build_overview(self):'):SOURCE.index('def _build_ftp_page(self):')]
        settings=SOURCE[SOURCE.index('def _build_settings_page(self):'):SOURCE.index('def _build_diagnostics_page(self):')]
        self.assertNotIn('self.hotspot_ssid = tk.StringVar()',overview)
        self.assertNotIn('Apply hotspot Wi-Fi settings',overview)
        self.assertIn('self.hotspot_ssid = tk.StringVar()',settings)
        self.assertIn('Apply hotspot Wi-Fi settings',settings)
        self.assertNotIn('Switch 2 IP address',settings)
if __name__=='__main__': unittest.main()
