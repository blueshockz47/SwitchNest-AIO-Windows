import ast
from pathlib import Path
import unittest

class PostInstallCleanupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source=Path(__file__).with_name('homebrew_manager.py').read_text(encoding='utf-8')
        cls.tree=ast.parse(cls.source)

    def method(self,name):
        for node in ast.walk(self.tree):
            if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)) and node.name==name:
                return ast.get_source_segment(self.source,node)
        self.fail('missing method: '+name)

    def test_prompt_only_after_completion(self):
        self.assertIn('self._prompt_local_cleanup(name,path)',self.method('_install_complete'))
        self.assertNotIn('_prompt_local_cleanup',self.method('_install_failed'))

    def test_explicit_opt_in_and_safe_default(self):
        src=self.method('_prompt_local_cleanup')
        self.assertIn('messagebox.askyesno',src)
        self.assertIn("default='no'",src)
        self.assertIn('if not answer:',src)
        self.assertIn('resolved.unlink()',src)

    def test_deletes_only_local_verified_nro(self):
        src=self.method('_prompt_local_cleanup')
        self.assertIn("SwitchNest-Homebrew",src)
        self.assertIn("resolved.parent!=download_root",src)
        self.assertIn("resolved.suffix.lower()!='.nro'",src)
        self.assertIn("resolved.name!=name",src)
        self.assertNotIn('ftp.delete(',src)

if __name__=='__main__':
    unittest.main()
