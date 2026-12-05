import ast
from pathlib import Path
import unittest

class SingleSessionPreflightTests(unittest.TestCase):
    def test_no_separate_preflight_login(self):
        homebrew=Path(__file__).with_name('homebrew_manager.py').read_text(encoding='utf-8')
        transfer=Path(__file__).with_name('ftp_transfer.py').read_text(encoding='utf-8')
        ast.parse(homebrew);ast.parse(transfer)
        method=homebrew.split('    def install_download(self,path):',1)[1]
        self.assertIn('reuse_connection=True,protect_destination=True',method)
        self.assertNotIn('connection.nlst()',method)
        self.assertIn('ftp = self.existing_ftp or ftplib.FTP()',transfer)
        self.assertIn('self._size(self.remote)',transfer)
        self.assertIn('Remote destination already exists',transfer)

if __name__=='__main__':
    unittest.main()
