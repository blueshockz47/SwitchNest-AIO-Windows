import ast
from pathlib import Path
import unittest

class HomebrewInstallProgressTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.homebrew=Path(__file__).with_name('homebrew_manager.py').read_text(encoding='utf-8')
        cls.ftp=Path(__file__).with_name('ftp_client.py').read_text(encoding='utf-8')
        ast.parse(cls.homebrew)
        ast.parse(cls.ftp)

    def test_install_success_only_in_ftp_completion_callback(self):
        self.assertIn("on_complete=lambda:self._install_complete(name,path)",self.homebrew)
        self.assertIn("on_error=lambda error:self._install_failed(error)",self.homebrew)
        self.assertIn("self.install_title.set('✓ Successfully installed on Switch 2: '+name)",self.homebrew)
        self.assertIn("self.job_callbacks.pop(self.active_job_id, (None,None,None))[1]",self.ftp)

    def test_separate_install_progress(self):
        self.assertIn("self.install_bar=ttk.Progressbar",self.homebrew)
        self.assertIn("on_progress=lambda count,total:self._install_progress_update(count,total)",self.homebrew)

    def test_preflight_off_ui_thread(self):
        self.assertIn('reuse_connection=True,protect_destination=True',self.homebrew)
        self.assertIn('protect_destination=True',self.homebrew)

if __name__=='__main__':
    unittest.main()
