"""Regression tests for Offline Guard privilege checks and filter safety."""
import unittest
from unittest.mock import patch
import offline_guard


class GuardDiagnosticsTests(unittest.TestCase):
    def test_local_broadcast_not_blocked(self):
        ingress, forwarded = offline_guard.build_filters(12, '192.168.137.1')
        self.assertIn('224.0.0.0', ingress)
        self.assertIn('192.168.137.0', forwarded)
        self.assertIn('192.168.137.255', forwarded)

    def test_invalid_interface_rejected(self):
        with self.assertRaises(ValueError):
            offline_guard.build_filters(0, '192.168.137.1')

    def test_non_windows_privilege_check_noop(self):
        with patch.object(offline_guard.os, 'name', 'posix'):
            offline_guard.require_admin()

    def test_windows_standard_user_rejected(self):
        class Shell:
            def IsUserAnAdmin(self):
                return 0
        class Windll:
            shell32 = Shell()
        with patch.object(offline_guard.os, 'name', 'nt'), patch.object(offline_guard.ctypes, 'windll', Windll(), create=True):
            with self.assertRaisesRegex(PermissionError, 'elevated'):
                offline_guard.require_admin()


if __name__ == '__main__':
    unittest.main()
