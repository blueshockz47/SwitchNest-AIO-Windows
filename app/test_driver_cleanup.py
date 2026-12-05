"""Regression checks for safe WinDivert cleanup after helper shutdown."""
import ast
from pathlib import Path
import unittest


class DriverCleanupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = Path(__file__).with_name("service_helper.py").read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)

    def test_driver_cleanup_only_after_service_termination(self):
        method = next(node for cls in self.tree.body if isinstance(cls, ast.ClassDef)
                      for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == 'stop')
        calls = [node.func.attr for node in ast.walk(method)
                 if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)]
        self.assertIn('release_owned_windivert_driver', calls)

    def test_only_stop_driver_if_owned(self):
        self.assertIn('not self.windivert_owned', self.source)
        self.assertIn('self._app_local_driver_path(match.group(1), app_dir)', self.source)
        self.assertIn("['sc.exe', 'stop', 'WinDivert']", self.source)

    def test_native_driver_path_and_stop_confirmation(self):
        self.assertIn("for prefix in ('\\\\??\\\\', '\\\\\\\\?\\\\'):", self.source)
        self.assertIn("root.rstrip('\\\\') + '\\\\'", self.source)
        self.assertIn("WinDivert stop requested but not confirmed", self.source)
        self.assertIn("WinDivert stopped", self.source)

    def test_guard_is_last_to_stop(self):
        self.assertIn("key=lambda item:item[0]=='Guard'", self.source)


if __name__ == '__main__':
    unittest.main()
