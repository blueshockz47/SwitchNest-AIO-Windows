import ast
from pathlib import Path
import unittest

class HomebrewCopyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = Path(__file__).with_name('homebrew_manager.py').read_text(encoding='utf-8')
        ast.parse(cls.source)

    def test_cleanup_dialog_is_concise_and_safe(self):
        section = self.source.split('    def _prompt_local_cleanup(self,name,path):',1)[1].split('    def _install_failed(',1)[0]
        self.assertIn('Delete the downloaded NRO from this PC?', section)
        self.assertNotIn('The Switch 2 copy will be kept.', section)
        self.assertIn("default='no'", section)
        self.assertIn('if not answer:', section)

    def test_homebrew_heading(self):
        self.assertNotIn("text='Homebrew Manager'", self.source)
        self.assertNotIn("text='Browse Homebrew'", self.source)
        app = Path(__file__).with_name('switchnest.py').read_text(encoding='utf-8')
        ast.parse(app)
        self.assertIn("self.page_header.configure(text='Homebrew Manager' if name == 'Homebrew' else name)", app)

if __name__ == '__main__':
    unittest.main()
