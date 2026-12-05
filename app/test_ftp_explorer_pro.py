import ast
import pathlib
import unittest

SOURCE=(pathlib.Path(__file__).parent/'ftp_client.py').read_text(encoding='utf-8')
TREE=ast.parse(SOURCE)
CLASS=next(node for node in TREE.body if isinstance(node,ast.ClassDef) and node.name=='FTPPanel')
METHODS={node.name for node in CLASS.body if isinstance(node,ast.FunctionDef)}

class FTPExplorerProTests(unittest.TestCase):
    def test_syntax(self): ast.parse(SOURCE)
    def test_shortcuts(self):
        for method in ('_focus_filter','_clear_filter','_restore_selection'):
            self.assertIn(method,METHODS)
        for binding in ('<Control-f>','<Escape>'):
            self.assertGreaterEqual(SOURCE.count(binding),2)
    def test_both_search_bars(self):
        for side in ('local','remote'):
            self.assertIn('self.'+side+'_search = ttk.Entry(',SOURCE)
            self.assertIn('lambda: self.'+side+'_filter.set("")',SOURCE)
        self.assertEqual(SOURCE.count("('Clear search', lambda:"),2)
    def test_selection_restoration(self):
        self.assertIn('self._restore_selection(self.local_items, previous_selection)',SOURCE)
        self.assertIn('self._restore_selection(self.items, previous_selection)',SOURCE)
        self.assertIn('if tree.item(iid, "text") in names:',SOURCE)
    def test_single_address_bar_per_panel(self):
        for side in ('local', 'remote'):
            self.assertNotIn('self.'+side+'_breadcrumb', SOURCE)
        self.assertIn('local_address.bind("<Return>", self.local_go)', SOURCE)
        self.assertIn('remote_address.bind("<Return>", self.remote_go)', SOURCE)
    def test_existing_transfers_preserved(self):
        for method in ('upload_many','download','upload_folder','delete_batch','_start_next','find_switch_ip','toggle_connection','_on_drop'):
            self.assertIn(method,METHODS)
if __name__=='__main__': unittest.main()
