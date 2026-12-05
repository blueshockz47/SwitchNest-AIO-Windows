import ast
from pathlib import Path
import unittest

class DeviceTableNavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source=Path(__file__).with_name('switchnest.py').read_text(encoding='utf-8')
        ast.parse(cls.source)

    def test_device_columns_do_not_stretch(self):
        self.assertIn('self.device_list.column(key,width=width,minwidth=width,anchor="w",stretch=False)',self.source)
        self.assertIn('self.device_list.heading(key,text=title,anchor="w")',self.source)

    def test_sidebar_only_relayouts_previous_page(self):
        section=self.source.split('    def show_page(self, name):',1)[1].split('    def log(self, line):',1)[0]
        self.assertIn('if name == self.active_nav_page',section)
        self.assertIn('self.pages[previous].pack_forget()',section)
        self.assertNotIn('for page in self.pages.values()',section)
        self.assertIn('self.after_idle(self.homebrew_panel.on_homebrew_open)',section)

if __name__=='__main__':
    unittest.main()
