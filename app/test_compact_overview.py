import ast
from pathlib import Path
import unittest

SOURCE = (Path(__file__).parent / "switchnest.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)
APP = next(node for node in TREE.body if isinstance(node, ast.ClassDef) and node.name == "App")
METHODS = {node.name: node for node in APP.body if isinstance(node, ast.FunctionDef)}

class CompactOverviewTests(unittest.TestCase):
    def test_overview_removes_duplicate_service_health(self):
        overview = ast.get_source_segment(SOURCE, METHODS["_build_overview"])
        self.assertNotIn('self._heading(page, "Service health")', overview)
        self.assertNotIn("textvariable=self.dashboard", overview)
        self.assertNotIn("textvariable=self.recovery_status", overview)
        self.assertNotIn("variable=self.auto_recover", overview)

    def test_recovery_setting_retained_in_settings(self):
        settings = ast.get_source_segment(SOURCE, METHODS["_build_settings_page"])
        self.assertIn("Automatically restart failed services (experimental)", settings)
        self.assertIn("variable=self.auto_recover", settings)
        self.assertIn("recover = bool(self.auto_recover.get())", SOURCE)

    def test_core_controls_and_ftp_remain(self):
        overview = ast.get_source_segment(SOURCE, METHODS["_build_overview"])
        for value in ("Connected devices", "Refresh devices", "Restart hotspot",
                      "Windows Mobile Hotspot Settings"):
            self.assertIn(value, overview)
        for name in ("start_all", "stop_all", "refresh_dashboard", "refresh_devices", "poll_hotspot"):
            self.assertIn(name, METHODS)
        self.assertIn("FTPPanel(page", SOURCE)
        self.assertIn("HomebrewPanel(page", SOURCE)

if __name__ == "__main__":
    unittest.main()
