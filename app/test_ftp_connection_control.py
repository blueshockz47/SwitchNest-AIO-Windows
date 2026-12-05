"""FTP connection control regressions."""
import ast
from pathlib import Path
import unittest

class FTPConnectionControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = Path('ftp_client.py').read_text(encoding='utf-8')
        cls.tree = ast.parse(cls.source)
        cls.panel = next(n for n in cls.tree.body if isinstance(n, ast.ClassDef) and n.name == 'FTPPanel')
        cls.methods = {n.name: n for n in cls.panel.body if isinstance(n, ast.FunctionDef)}
    def test_single_connect_button(self):
        self.assertIn('command=self.toggle_connection', self.source)
        self.assertNotIn("text='Reconnect',command=self.connect", self.source)
    def test_disconnect_methods(self):
        for method in ('toggle_connection','disconnect','update_connection_ui'):
            self.assertIn(method, self.methods)
    def test_manual_disconnect_blocks_reconnect(self):
        self.assertIn('if self.manual_disconnect or not self.auto_reconnect.get():', self.source)
    def test_manual_disconnect_closes_ftp(self):
        self.assertIn('old, self.ftp = self.ftp, None', self.source)
        self.assertIn('self.manual_disconnect = True', self.source)
    def test_ip_warning(self):
        self.assertIn('DHCP may assign a different IP', self.source)
        self.assertIn('Check the Switch 2 IP address', self.source)
    def test_connected_status_updated(self):
        self.assertIn('self.update_connection_ui(True)', self.source)
        self.assertIn('self.update_connection_ui(False', self.source)

if __name__ == '__main__':
    unittest.main()
