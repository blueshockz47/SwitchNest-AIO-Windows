import ast
from pathlib import Path
import unittest

class HomebrewFTPStallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.homebrew=Path(__file__).with_name('homebrew_manager.py').read_text(encoding='utf-8')
        cls.panel=Path(__file__).with_name('ftp_client.py').read_text(encoding='utf-8')
        cls.transfer=Path(__file__).with_name('ftp_transfer.py').read_text(encoding='utf-8')
        for src in (cls.homebrew,cls.panel,cls.transfer):ast.parse(src)

    def test_no_listing_preflight(self):
        install=self.homebrew.split('    def install_download(self,path):',1)[1]
        self.assertNotIn('.nlst()',install)
        self.assertIn('reuse_connection=True,protect_destination=True',install)

    def test_transfer_reuses_session(self):
        self.assertIn('existing_ftp=self.ftp,',self.panel)
        self.assertIn('ftp = self.existing_ftp or ftplib.FTP()',self.transfer)
        self.assertIn('if self.existing_ftp is None:',self.transfer)

    def test_existing_destination_is_not_overwritten(self):
        self.assertIn('self._size(self.remote)',self.transfer)
        self.assertIn("raise FileExistsError('Remote destination already exists: ' + self.remote)",self.transfer)

if __name__=='__main__':
    unittest.main()
