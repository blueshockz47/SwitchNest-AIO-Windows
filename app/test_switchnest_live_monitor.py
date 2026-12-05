"""Regression checks for the v1.1.5.1 read-only monitoring integration."""
import ast
from pathlib import Path
import unittest
from unittest.mock import patch
import switchnest_health_monitor as monitor
import network


class LiveMonitorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = Path("switchnest.py").read_text(encoding="utf-8")
        cls.tree = ast.parse(cls.source)
        cls.app = next(n for n in cls.tree.body if isinstance(n, ast.ClassDef) and n.name == "App")
        cls.methods = {n.name: n for n in cls.app.body if isinstance(n, ast.FunctionDef)}

    def test_monitor_methods_exist(self):
        for name in ("poll_live_health", "apply_live_health", "request_health_snapshot", "show_health_snapshot"):
            self.assertIn(name, self.methods)

    def test_live_probe_uses_worker_thread(self):
        self.assertIn("threading.Thread(target=worker, daemon=True).start()", self.source)

    def test_live_monitor_never_sets_isolation_verified(self):
        with patch.object(monitor, "gateway_present", return_value=True), patch.object(monitor, "local_http_reachable", return_value=True):
            self.assertFalse(monitor.snapshot().isolation_verified)

    def test_device_scan_uses_neighbour_cache(self):
        self.assertIn("neighbours(gateway)", self.source)
        self.assertIn("may be stale", self.source)

    def test_watchdog_does_not_claim_running(self):
        self.assertIn("Independent watchdog: NOT VERIFIED", self.source)

    def test_no_network_mutation_calls_in_monitor_methods(self):
        for name in ("poll_live_health", "apply_live_health"):
            node = self.methods[name]
            calls = [n for n in ast.walk(node) if isinstance(n, ast.Call)]
            for call in calls:
                if isinstance(call.func, ast.Attribute):
                    self.assertNotIn(call.func.attr, {"stop", "Popen", "run_ps", "helper_command", "systemctl"})

    def test_neighbour_lookup_error_is_handled_by_worker(self):
        self.assertIn('self.logq.put(("live_health", generation, None, [], str(exc)))', self.source)


if __name__ == "__main__":
    unittest.main()
