import ast
import pathlib
import unittest

SOURCE=(pathlib.Path(__file__).parent/'switchnest.py').read_text(encoding='utf-8')
NAV=SOURCE[SOURCE.index('self.nav_buttons = {}'):SOURCE.index('main = tk.Frame(shell, bg=c["bg"])')]
STYLES=SOURCE[SOURCE.index('def _nav_hover(self,'):SOURCE.index('def log(self,')]

class SidebarRedesignTests(unittest.TestCase):
    def test_syntax(self): ast.parse(SOURCE)
    def test_fixed_icon_cell_and_six_routes(self):
        self.assertIn('width=3, anchor="center"',NAV)
        self.assertIn('row.pack_propagate(False)',NAV)
        for name in ('Overview','FTP Manager','Homebrew','Settings','Diagnostics','Updates'):
            self.assertIn('("'+name+'",',NAV)
        self.assertIn('command=lambda name=page: self.show_page(name)',NAV)
    def test_active_hover_and_click(self):
        self.assertIn('self.active_nav_page = name',STYLES)
        self.assertIn('self._nav_style(name, selected=True)',STYLES)
        self.assertIn('if name == self.active_nav_page:',STYLES)
        self.assertIn('widget.bind("<Button-1>"',NAV)
        self.assertIn('widget.bind("<Enter>"',NAV)
    def test_existing_features(self):
        for name in ('def restart_hotspot(self):','def apply_hotspot_wifi(self):','def autosave_gateway(self):','def start_all(self):','def stop_all(self):'):
            self.assertIn(name,SOURCE)
        self.assertIn('SwitchNest AIO', SOURCE)
if __name__=='__main__': unittest.main()
