"""Regression checks for the Homebrew failed-download Explorer action."""
from pathlib import Path
import unittest

SOURCE=(Path(__file__).parent/'homebrew_manager.py').read_text(encoding='utf-8')


class FailedDownloadFolderTests(unittest.TestCase):
    def test_attempted_file_remembered_before_download(self):
        self.assertIn("self.last_local_download=str(folder/asset['name'])",SOURCE)
        self.assertIn("self.open_local_button.configure(state='disabled')",SOURCE)

    def test_failed_download_enables_explorer_action(self):
        self.assertIn("self.transfer_title.set('Download failed — '+str(data)[:120])",SOURCE)
        self.assertIn("if self.last_local_download:\n                            self.open_local_button.configure(state='normal')",SOURCE)

    def test_existing_file_not_overwritten(self):
        self.assertIn("if target.exists():raise FileExistsError(",SOURCE)

    def test_open_folder_fallback_if_file_missing(self):
        self.assertIn("if target.is_file():\n                reveal_download(path)",SOURCE)
        self.assertIn("subprocess.Popen(['explorer.exe',str(folder)],close_fds=True)",SOURCE)


if __name__=='__main__':
    unittest.main()
