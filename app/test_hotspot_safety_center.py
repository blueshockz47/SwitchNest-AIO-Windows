import ast
import pathlib
import unittest

ROOT = pathlib.Path(__file__).parent
SOURCE = (ROOT / "switchnest.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)
APP = next(n for n in TREE.body if isinstance(n, ast.ClassDef) and n.name == "App")
METHODS = {n.name: n for n in APP.body if isinstance(n, ast.FunctionDef)}

class CompactOverviewTests(unittest.TestCase):
    def test_python_syntax(self):
        ast.parse(SOURCE)

    def test_safety_center_and_smart_connection_absent(self):
        overview = ast.get_source_segment(SOURCE, METHODS["_build_overview"])
        for obsolete in ("Hotspot Safety Center", "Run safety check (read-only)",
                         "SMART CONNECTION", "Connect to Switch 2 FTP"):
            self.assertNotIn(obsolete, overview)
        self.assertNotIn("run_safety_check", METHODS)
        self.assertNotIn("apply_safety_report", METHODS)

    def test_core_hotspot_and_overview_preserved(self):
        for name in ("start_all", "stop_all", "poll_hotspot", "refresh_devices",
                     "refresh_dashboard", "offline"):
            self.assertIn(name, METHODS)
        overview = ast.get_source_segment(SOURCE, METHODS["_build_overview"])
        for text in ("Connected devices", "Restart hotspot", "Refresh devices"):
            self.assertIn(text, overview)

if __name__ == "__main__":
    unittest.main()
