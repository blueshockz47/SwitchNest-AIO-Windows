import ast
from pathlib import Path
import unittest

class ShutdownDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gui=Path(__file__).with_name('switchnest.py').read_text(encoding='utf-8')
        cls.homebrew=Path(__file__).with_name('homebrew_manager.py').read_text(encoding='utf-8')
        ast.parse(cls.gui);ast.parse(cls.homebrew)

    def test_cleanup_prompt_has_real_newlines(self):
        prompt=self.homebrew.split('    def _prompt_local_cleanup(self,name,path):',1)[1].split('    def _install_failed(',1)[0]
        self.assertIn("default='no'",prompt)
        self.assertIn("Successfully installed: ",prompt)
        self.assertNotIn("'Successfully installed on Switch 2!\\\\n",prompt)

    def test_shutdown_is_backgrounded(self):
        close=self.gui.split('    def close(self):',1)[1].split('    def _shutdown_worker(',1)[0]
        self.assertIn('tk.Toplevel(self)',close)
        self.assertIn('mode="indeterminate"',close)
        self.assertIn('threading.Thread(target=self._shutdown_worker,daemon=True).start()',close)
        self.assertNotIn('self.helper_command("stop")',close)

    def test_shutdown_result_only_on_main_thread(self):
        self.assertIn("self.logq.put(('shutdown_finished',errors))",self.gui)
        self.assertIn('self._finish_shutdown(line[1])',self.gui)
        self.assertIn("self.helper_command(\"stop\")",self.gui)
        self.assertIn("if self.shutdown_pending:",self.gui)

if __name__=='__main__':
    unittest.main()
