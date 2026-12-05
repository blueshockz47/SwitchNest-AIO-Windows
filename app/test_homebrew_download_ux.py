"""Homebrew Download & Install should not open Windows Explorer."""
import ast
from pathlib import Path
import unittest


class HomebrewDownloadUXTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = Path(__file__).with_name("homebrew_manager.py").read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)
        cls.panel = next(n for n in cls.tree.body if isinstance(n, ast.ClassDef) and n.name == "HomebrewPanel")
        cls.methods = {n.name: n for n in cls.panel.body if isinstance(n, ast.FunctionDef)}

    def test_install_does_not_reveal_download_folder(self):
        poll = ast.get_source_segment(self.source, self.methods["poll"])
        start = poll.index("if install:", poll.index("elif data[0]=='downloaded':"))
        end = poll.index("else:", start)
        self.assertNotIn("self.open_download_folder(path)", poll[start:end])
        self.assertIn("self.install_download(path)", poll[start:end])

    def test_download_only_reveals_folder(self):
        poll = ast.get_source_segment(self.source, self.methods["poll"])
        start = poll.index("else:", poll.index("if install:", poll.index("elif data[0]=='downloaded':")))
        self.assertIn("self.open_download_folder(path)", poll[start:])

    def test_queued_transfer_not_mislabeled_installed(self):
        install = ast.get_source_segment(self.source, self.methods["install_download"])
        poll = ast.get_source_segment(self.source, self.methods["poll"])
        complete = ast.get_source_segment(self.source, self.methods["_install_complete"])
        self.assertIn("self.install_download(path)", poll)
        self.assertIn("on_complete=lambda:self._install_complete(name,path)", install)
        self.assertNotIn("Successfully installed on Switch 2", install)
        self.assertIn("Successfully installed on Switch 2", complete)


if __name__ == "__main__":
    unittest.main()
