import ast
import pathlib
import unittest
ROOT=pathlib.Path(__file__).parent
class V11521Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ftp=(ROOT/'ftp_client.py').read_text(encoding='utf-8')
        cls.homebrew=(ROOT/'homebrew_manager.py').read_text(encoding='utf-8')
        cls.settings=(ROOT/'settings.py').read_text(encoding='utf-8')
    def test_sources_compile(self):
        for name in ('ftp_client.py','homebrew_manager.py','settings.py'):
            ast.parse((ROOT/name).read_text(encoding='utf-8'),filename=name)
    def test_verified_address_only(self):
        self.assertIn("'last_verified_ftp_ip'",self.settings)
        self.assertIn("self.remember_verified_ip(found[0])",self.ftp)
        self.assertIn("if verified:\n                self.remember_verified_ip(ip)",self.ftp)
        self.assertIn("self.choose_switch_ip(observed)",self.ftp)
        self.assertIn("self.last_ip_button",self.ftp)
        self.assertIn("self.remember_verified_ip(self.host.get())",self.ftp)
    def test_separate_status_and_address_bars(self):
        self.assertIn("self.wifi_state",self.ftp)
        self.assertIn("self.connection_state",self.ftp)
        self.assertIn("local_address.bind(\"<Return>\", self.local_go)",self.ftp)
        self.assertIn("remote_address.bind(\"<Return>\", self.remote_go)",self.ftp)
    def test_five_columns_and_distinct_colors(self):
        self.assertIn("column=i%5",self.homebrew)
        self.assertIn("highlightbackground=category_color",self.homebrew)
        self.assertIn("category_icon",self.homebrew)
    def test_no_hotspot_backend_modification(self):
        self.assertIn("switch_ftp_discovery.discover_ftp(current, port, gateway=gateway)",self.ftp)
if __name__=='__main__': unittest.main()
