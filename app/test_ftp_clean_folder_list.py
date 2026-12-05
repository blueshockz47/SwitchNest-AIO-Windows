import ast
from pathlib import Path
import unittest

class FTPCleanFolderListTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source=Path(__file__).with_name('ftp_client.py').read_text(encoding='utf-8')
        cls.tree=ast.parse(cls.source)

    def test_display_basename(self):
        node=next(n for n in ast.walk(self.tree) if isinstance(n,ast.FunctionDef) and n.name=='_remote_display_name')
        namespace={}
        exec(compile(ast.Module(body=[node],type_ignores=[]),'<test>','exec'),namespace)
        name=namespace['_remote_display_name']
        self.assertEqual(name('/switch/blacklist-tool/report.txt'),'report.txt')
        self.assertEqual(name('/switch/Checkpoint/'),'Checkpoint')
        self.assertEqual(name('/switch/abreloaded_nx.nro'),'abreloaded_nx.nro')

    def test_folder_first_preserves_sort_within_groups(self):
        node=next(n for n in ast.walk(self.tree) if isinstance(n,ast.FunctionDef) and n.name=='_remote_folders_first')
        namespace={}
        exec(compile(ast.Module(body=[node],type_ignores=[]),'<test>','exec'),namespace)
        rows=[('/switch/a.nro',{},('a.nro','1','NRO','')),
              ('/switch/Zfolder',{},('Zfolder','—','Folder','')),
              ('/switch/b.nro',{},('b.nro','2','NRO','')),
              ('/switch/Afolder',{},('Afolder','—','Folder',''))]
        result=namespace['_remote_folders_first'](rows)
        self.assertEqual([r[0] for r in result],
                         ['/switch/Zfolder','/switch/Afolder','/switch/a.nro','/switch/b.nro'])

    def test_full_remote_path_retained_for_actions(self):
        self.assertIn("text=self._remote_display_name(item),values=values",self.source)
        self.assertIn("self._row_name(self.items.item(iid,'values')[0])",self.source)
        self.assertIn('rows = self._remote_folders_first(rows)',self.source)

if __name__=='__main__':
    unittest.main()
