import ast
import pathlib
import unittest
from unittest.mock import patch
import hotspot_control

ROOT = pathlib.Path(__file__).parent

class HotspotWifiSettingsTests(unittest.TestCase):
    def test_credential_boundaries(self):
        self.assertEqual(hotspot_control.validate_access_point('SwitchNest', '12345678'), ('SwitchNest','12345678'))
        for ssid,password in [('', '12345678'), ('x'*33,'12345678'), ('ok','short'), ('ok','a'*64), ('ok','1234567\n'), ('ok','pässword123')]:
            with self.subTest(ssid=ssid,password=password), self.assertRaises(ValueError):
                hotspot_control.validate_access_point(ssid,password)
    def test_running_hotspot_never_reconfigured(self):
        with patch.object(hotspot_control,'_manager') as manager:
            with patch.object(hotspot_control,'_is_on',return_value=True):
                with self.assertRaises(hotspot_control.HotspotError):
                    hotspot_control.configure_access_point('SwitchNest','12345678')
            manager.return_value.configure_access_point_async.assert_not_called()
    def test_ui_and_no_password_persistence(self):
        source=(ROOT/'switchnest.py').read_text(encoding='utf-8')
        ast.parse(source)
        self.assertNotIn('("Switch 2 IP address", self.switch_ip)',source)
        self.assertIn('Apply hotspot Wi-Fi settings',source)
        self.assertIn('self.hotspot_password.set("")',source)
        self.assertIn('hotspot_control.configure_access_point(ssid, password)',source)
        settings=(ROOT/'settings.py').read_text(encoding='utf-8')
        self.assertNotIn("'hotspot_password'",settings)
        self.assertNotIn("'hotspot_ssid'",settings)
if __name__ == '__main__': unittest.main()
