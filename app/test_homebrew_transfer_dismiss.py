"""Regression checks for the Homebrew completed-transfer dismiss control."""
import pathlib
import unittest

SOURCE = (pathlib.Path(__file__).parent / "homebrew_manager.py").read_text(encoding="utf-8")


class TransferDismissTests(unittest.TestCase):
    def test_dismiss_only_after_completion(self):
        self.assertIn("def dismiss_transfer_banner(self):", SOURCE)
        self.assertIn("if self.transfer_dismiss_ready:", SOURCE)
        self.assertIn("self.transfer_banner.pack_forget()", SOURCE)
        self.assertIn("if not install:\n                            self.set_transfer_dismiss_ready(True)", SOURCE)
        self.assertIn("self.install_title.set('✓ Successfully installed on Switch 2: '+name)\n        self.set_transfer_dismiss_ready(True)", SOURCE)

    def test_new_download_disables_dismiss(self):
        self.assertIn("self.set_transfer_dismiss_ready(False)\n        self.install_label.pack_forget()", SOURCE)
        self.assertIn("self.dismiss_transfer_button.pack_forget()", SOURCE)

    def test_install_failure_cannot_be_dismissed_as_success(self):
        self.assertIn("def _install_failed(self,error):\n        self.set_transfer_dismiss_ready(True)", SOURCE)


if __name__ == "__main__":
    unittest.main()
