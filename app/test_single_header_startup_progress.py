import ast
from pathlib import Path
import unittest

class SingleHeaderStartupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source=Path(__file__).with_name('switchnest.py').read_text(encoding='utf-8')
        ast.parse(cls.source)

    def method(self,name):
        src=self.source
        start=src.index('    def '+name+'(')
        end=src.find('\n    def ',start+5)
        return src[start:end if end>=0 else None]

    def test_single_page_header(self):
        self.assertIn("self.page_header.configure(text='Homebrew Manager' if name == 'Homebrew' else name)",self.method('show_page'))
        self.assertIn('self.page_subtitle.configure(text=',self.method('show_page'))
        for name in ('_build_overview','_build_ftp_page','_build_homebrew_page','_build_settings_page','_build_diagnostics_page','_build_updates_page'):
            self.assertNotIn('self._heading(page,',self.method(name).split('\n',4)[0:4].__str__())

    def test_startup_popup_and_real_verification(self):
        self.assertIn('tk.Toplevel(self)',self.method('_show_startup_dialog'))
        self.assertIn("mode='indeterminate'",self.method('_show_startup_dialog'))
        self.assertIn("self.helper_command('status', recover=False)",self.method('_verify_startup_services'))
        self.assertIn("('Guard', 'DNS', 'HTTP', 'Bridge')",self.method('_startup_verified'))
        self.assertIn('self._finish_startup_dialog()',self.method('_startup_verified'))

    def test_helper_start_off_main_thread(self):
        method=self.method('_start_helper_services')
        self.assertIn('threading.Thread(target=worker, daemon=True).start()',method)
        self.assertIn("self.logq.put(('start_helper_result', response, error))",method)
        self.assertIn('self._start_helper_result(line[1], line[2])',self.method('flush_log'))

if __name__=='__main__':
    unittest.main()
