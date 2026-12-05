import ast
from pathlib import Path
import unittest

class OpenLocalFolderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source=Path(__file__).with_name('homebrew_manager.py').read_text(encoding='utf-8')
        ast.parse(cls.source)

    def test_manual_button(self):
        self.assertIn("text='Open Local Folder'",self.source)
        self.assertIn('command=self.open_local_download_folder',self.source)
        self.assertIn("state='disabled'",self.source)
        self.assertIn("self.open_local_button.configure(state='normal')",self.source)

    def test_manual_action_reveals_download_or_opens_folder(self):
        method=self.source.split('    def open_local_download_folder(self):',1)[1].split('    def open_download_folder(',1)[0]
        self.assertIn('reveal_download(path)',method)
        self.assertIn("subprocess.Popen(['explorer.exe',str(folder)]",method)

    def test_install_does_not_automatically_open_explorer(self):
        section=self.source.split("elif data[0]=='downloaded':",1)[1].split('    def open_local_download_folder(',1)[0]
        install=section.split('if install:',1)[1].split('else:',1)[0]
        self.assertNotIn('open_download_folder(',install)
        self.assertIn('self.open_download_folder(path)',section)

if __name__=='__main__':
    unittest.main()
