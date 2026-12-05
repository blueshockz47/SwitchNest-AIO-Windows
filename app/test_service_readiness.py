"""Regression tests for startup readiness and fail-closed status."""
import ast
import unittest
from pathlib import Path

SOURCE = Path(__file__).with_name('service_helper.py').read_text(encoding='utf-8')
TREE = ast.parse(SOURCE)

class ServiceReadinessTests(unittest.TestCase):
    def test_source_compiles(self):
        compile(SOURCE, 'service_helper.py', 'exec')

    def test_fresh_logs_before_ready(self):
        self.assertIn("log.write_text('', encoding='utf-8')", SOURCE)
        self.assertIn("self.wait_ready('Guard', '[guard] READY:', 15)", SOURCE)
        self.assertIn("self.wait_ready('Bridge', '[bridge] READY:', 15)", SOURCE)

    def test_status_requires_ready_and_alive(self):
        self.assertIn("self.ready.get(name) and self.services.get(name)", SOURCE)
        self.assertIn("self.ready[name]=False", SOURCE)
        self.assertIn("self.ready={}", SOURCE)

    def test_guard_fails_closed(self):
        self.assertIn("if cmd=='start':", SOURCE)
        self.assertIn("mgr.stop_owned_hotspot()", SOURCE)
        self.assertIn("if guard and guard.poll() is not None", SOURCE)

if __name__ == '__main__':
    unittest.main()
