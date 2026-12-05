"""Static regression checks for automatic helper elevation and GUI isolation."""
import ast
from pathlib import Path
import unittest


class StartupElevationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = Path(__file__).with_name("switchnest.py").read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

    def test_gui_schedules_helper_after_startup(self):
        self.assertIn('self.after(900, self.ensure_helper)', self.source)

    def test_uac_only_for_helper(self):
        self.assertIn("ShellExecuteW(None,'runas',str(executable)", self.source)
        self.assertIn("SwitchNest-Service-Helper.exe", self.source)

    def test_main_gui_not_forced_elevated(self):
        build = Path(__file__).with_name("Build-EXE.ps1").read_text(encoding="utf-8")
        main = next(line for line in build.splitlines() if "--name SwitchNest-Windows " in line)
        self.assertNotIn("--uac-admin", main)
        helper = next(line for line in build.splitlines() if "--name SwitchNest-Service-Helper " in line)
        self.assertIn("--uac-admin", helper)

    def test_drag_and_drop_manager_preserved(self):
        self.assertIn("from ftp_client import FTPPanel", self.source)
        self.assertIn("self.ftp_panel = FTPPanel(", self.source)


if __name__ == "__main__":
    unittest.main()
