import unittest
from unittest.mock import patch
import switchnest_health_monitor as monitor


class HealthMonitorTests(unittest.TestCase):
    def test_gateway_present(self):
        with patch.object(monitor.socket, "socket") as factory:
            self.assertTrue(monitor.gateway_present("192.168.137.1"))
            factory.return_value.__enter__.return_value.bind.assert_called_once_with(("192.168.137.1", 0))

    def test_gateway_missing(self):
        with patch.object(monitor.socket, "socket", side_effect=OSError("not assigned")):
            self.assertFalse(monitor.gateway_present("192.168.137.1"))

    def test_http_reachable(self):
        with patch.object(monitor.socket, "create_connection") as factory:
            self.assertTrue(monitor.local_http_reachable("192.168.137.1"))
            factory.assert_called_once()

    def test_http_unreachable(self):
        with patch.object(monitor.socket, "create_connection", side_effect=OSError("refused")):
            self.assertFalse(monitor.local_http_reachable("192.168.137.1"))

    def test_snapshot_fails_closed(self):
        with patch.object(monitor, "gateway_present", return_value=True), patch.object(monitor, "local_http_reachable", return_value=True):
            result = monitor.snapshot()
        self.assertTrue(result.gateway_bindable)
        self.assertTrue(result.local_http_reachable)
        self.assertFalse(result.isolation_verified)
        self.assertEqual(result.guard_status, "not_independently_verified")

    def test_no_http_probe_when_gateway_missing(self):
        with patch.object(monitor, "gateway_present", return_value=False), patch.object(monitor, "local_http_reachable") as probe:
            result = monitor.snapshot()
        self.assertFalse(result.local_http_reachable)
        probe.assert_not_called()


if __name__ == "__main__":
    unittest.main()
