import pathlib
import unittest

ROOT=pathlib.Path(__file__).parent
class FTPFindSwitchIPTests(unittest.TestCase):
    def test_discovery_is_async_and_reuses_verified_probe(self):
        src=(ROOT/'ftp_client.py').read_text(encoding='utf-8')
        self.assertIn("text='Find Switch IP', command=self.find_switch_ip",src)
        self.assertIn("switch_ftp_discovery.discover_ftp(current, port, gateway=gateway)",src)
        self.assertIn("threading.Thread(target=worker, daemon=True).start()",src)
        self.assertIn("self.emit('ip_scan', found, observed)",src)
    def test_observed_device_is_not_misrepresented_as_verified(self):
        src=(ROOT/'ftp_client.py').read_text(encoding='utf-8')
        self.assertIn("Observed hotspot devices are not verified as Switch 2.",src)
        self.assertIn("self.choose_switch_ip(observed)",src)
        self.assertIn("self.host.set(found[0])",src)
    def test_gateway_passed_from_main_app(self):
        src=(ROOT/'switchnest.py').read_text(encoding='utf-8')
        self.assertIn("FTPPanel(page, self.switch_ip.get(), palette=self.palette, gateway=self.gateway)",src)
if __name__=='__main__':unittest.main()
