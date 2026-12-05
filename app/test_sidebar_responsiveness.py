"""Regression checks for nonblocking periodic monitoring and sidebar work."""
import ast
from pathlib import Path
import unittest


class SidebarResponsivenessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gui = Path(__file__).with_name("switchnest.py").read_text(encoding="utf-8")
        cls.homebrew = Path(__file__).with_name("homebrew_manager.py").read_text(encoding="utf-8")
        cls.gui_tree = ast.parse(cls.gui)
        cls.homebrew_tree = ast.parse(cls.homebrew)

    def test_helper_status_is_backgrounded(self):
        self.assertIn("threading.Thread(target=worker, daemon=True).start()", self.gui)
        method = self.gui.split("    def monitor_services(self):",1)[1].split("    def apply_helper_status(",1)[0]
        self.assertIn("self.logq.put(('helper_status_result', response))", method)
        self.assertIn("threading.Thread(target=worker, daemon=True).start()", method)

    def test_homebrew_cache_does_not_load_on_navigation_callback(self):
        method = self.homebrew.split("    def on_homebrew_open(self):",1)[1].split("    def _load_homebrew_open_cache(",1)[0]
        self.assertNotIn("homebrew_discovery.load_cache()", method)
        self.assertIn("self.after(50, self._load_homebrew_open_cache)", method)

    def test_homebrew_queue_has_tick_budget(self):
        method = self.homebrew.split("    def poll(self):",1)[1]
        self.assertIn("for _ in range(12):", method)

    def test_hotspot_and_ftp_modules_preserved(self):
        self.assertIn("from ftp_client import FTPPanel", self.gui)
        self.assertIn("hotspot_control.start()", self.gui)


if __name__ == "__main__":
    unittest.main()
