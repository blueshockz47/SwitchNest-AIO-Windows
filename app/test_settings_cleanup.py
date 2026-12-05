import ast
import pathlib
import unittest

SOURCE=(pathlib.Path(__file__).parent/'switchnest.py').read_text(encoding='utf-8')
SETTINGS=SOURCE[SOURCE.index('def _build_settings_page(self):'):SOURCE.index('def _build_diagnostics_page(self):')]

class SettingsCleanupTests(unittest.TestCase):
    def test_syntax(self): ast.parse(SOURCE)
    def test_removed_controls(self):
        for label in ('"Save settings"', '"Check hotspot"', '"Diagnose gateway"'):
            self.assertNotIn(label, SETTINGS)
    def test_wifi_configuration_retained(self):
        self.assertIn('Apply hotspot Wi-Fi settings',SETTINGS)
        self.assertIn('Refresh current SSID',SETTINGS)
        self.assertIn('Important: Verify offline hotspot first',SOURCE)
    def test_gateway_save_feedback(self):
        self.assertIn('Gateway changed — checking and saving',SOURCE)
        self.assertIn('Gateway updated and saved:',SOURCE)
        self.assertIn('Invalid gateway address — not saved',SOURCE)
        self.assertIn('Gateway save failed',SOURCE)
        self.assertIn('textvariable=self.gateway_save_status',SETTINGS)
    def test_autosave_validated(self):
        code=SOURCE[SOURCE.index('def autosave_gateway(self):'):SOURCE.index('def save_network(self):')]
        self.assertIn('ipaddress.IPv4Address(candidate)',code)
        self.assertIn('if address == switch:',code)
        self.assertIn('save(gateway=address)',code)
        self.assertIn('gateway.trace_add("write", self.schedule_gateway_save)',SOURCE)
        self.assertIn('self.after(600, self.autosave_gateway)',SOURCE)
if __name__=='__main__': unittest.main()
