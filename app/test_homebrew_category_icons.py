import ast
import pathlib
import unittest
ROOT=pathlib.Path(__file__).parent
class CategoryIconsTests(unittest.TestCase):
    def test_distinct_category_icons(self):
        tree=ast.parse((ROOT/'homebrew_manager.py').read_text(encoding='utf-8'))
        node=next(n for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='CATEGORY_STYLE' for t in n.targets))
        styles=ast.literal_eval(node.value)
        for category in ('All','Tools','Games','Streaming','Emulation','Fun','Media','Other'):
            self.assertIn(category,styles)
        self.assertEqual(len({v[0] for v in styles.values()}),len(styles))
        self.assertEqual(len({v[1] for v in styles.values()}),len(styles))
        self.assertNotEqual(styles['Games'][0],styles['Emulation'][0])
    def test_cards_use_category_styles(self):
        src=(ROOT/'homebrew_manager.py').read_text(encoding='utf-8')
        self.assertIn("category_icon, category_color = CATEGORY_STYLE.get(cat",src)
        self.assertIn("CATEGORY_STYLE.get(kind",src)
if __name__=='__main__':unittest.main()
