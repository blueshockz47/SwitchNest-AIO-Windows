import ast
import pathlib
import unittest

SOURCE=(pathlib.Path(__file__).parent/'switchnest.py').read_text(encoding='utf-8')

class HotspotPostchangeWarningTests(unittest.TestCase):
    def test_source_compiles(self):
        ast.parse(SOURCE)
    def test_warning_only_after_success(self):
        method=SOURCE[SOURCE.index('def apply_hotspot_wifi(self):'):SOURCE.index('def save_network(self):')]
        success=method.index('hotspot_control.configure_access_point(ssid, password)')
        warning=method.index('Important: Verify offline hotspot first')
        error=method.index('except Exception as exc:',success)
        self.assertLess(success,warning)
        self.assertLess(warning,error)
        self.assertIn('messagebox.showwarning(',method)
    def test_offline_phone_instruction(self):
        self.assertIn('Turn OFF mobile data (4G/5G)',SOURCE)
        self.assertIn('If websites still load, do NOT connect your Switch 2',SOURCE)
        self.assertIn('not proof that all Switch 2 traffic is blocked',SOURCE)
if __name__=='__main__': unittest.main()
