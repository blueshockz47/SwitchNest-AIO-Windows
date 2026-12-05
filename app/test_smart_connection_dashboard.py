import ast
import pathlib
import unittest

SOURCE = (pathlib.Path(__file__).parent / "switchnest.py").read_text(encoding="utf-8")
FTP = (pathlib.Path(__file__).parent / "ftp_client.py").read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)
APP = next(n for n in TREE.body if isinstance(n, ast.ClassDef) and any(isinstance(m, ast.FunctionDef) and m.name == "_build_overview" for m in n.body))
METHODS = {n.name: n for n in APP.body if isinstance(n, ast.FunctionDef)}

class SmartConnectionDashboardTests(unittest.TestCase):
    def test_syntax(self):
        ast.parse(SOURCE)
        ast.parse(FTP)

    def test_redundant_smart_connection_removed(self):
        overview = ast.get_source_segment(SOURCE, METHODS["_build_overview"])
        refresh = ast.get_source_segment(SOURCE, METHODS["refresh_dashboard"])
        for obsolete in ("SMART CONNECTION", "smart_connection", "smart_transfers",
                         "Connect to Switch 2 FTP", "dashboard_connect_ftp"):
            self.assertNotIn(obsolete, SOURCE)
        self.assertIn("self.service_cards", overview)
        self.assertIn("self.update_service_toggle()", refresh)

    def test_existing_ftp_discovery_preserved(self):
        self.assertIn("def find_switch_ip(", FTP)
        self.assertIn("def connect(", FTP)

    def test_transfer_controls_share_one_toolbar(self):
        self.assertIn('left_controls = ttk.Frame(actions', FTP)
        self.assertIn('right_controls = ttk.Frame(actions', FTP)
        for label in ("Cancel transfer", "Pause queue", "Retry failed",
                      "Remove selected waiting", "Transfer history"):
            self.assertEqual(FTP.count('text="' + label + '"'), 1)
        self.assertIn('command=self.remove_waiting_transfer', FTP)
        self.assertIn('command=self.show_history', FTP)

    def test_existing_hotspot_and_transfer_paths_preserved(self):
        for name in ("start_all", "stop_all", "poll_hotspot", "refresh_devices", "refresh_dashboard"):
            self.assertIn(name, METHODS)
        for name in ("def start_transfer(", "def _start_next(", "def toggle_queue_pause(", "def cancel("):
            self.assertIn(name, FTP)

if __name__ == "__main__":
    unittest.main()
