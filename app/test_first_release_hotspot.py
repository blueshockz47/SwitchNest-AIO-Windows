"""First-release regression checks for Mobile Hotspot control (no hardware required)."""
import asyncio
import unittest
from unittest.mock import patch
import hotspot_control


class FakeManager:
    def __init__(self, state="on"):
        self.tethering_operational_state = state
        self.calls = 0

    async def start_tethering_async(self):
        self.calls += 1
        raise AssertionError("Unexpected hotspot start")

    async def stop_tethering_async(self):
        self.calls += 1
        raise AssertionError("Unexpected hotspot stop")


class HotspotRegressionTests(unittest.TestCase):
    def test_existing_hotspot_is_not_restarted_or_claimed(self):
        manager = FakeManager("on")
        with patch.object(hotspot_control, "_manager", return_value=manager):
            self.assertFalse(asyncio.run(hotspot_control._change(True)))
        self.assertEqual(manager.calls, 0)

    def test_already_off_hotspot_is_not_stopped_again(self):
        manager = FakeManager("off")
        with patch.object(hotspot_control, "_manager", return_value=manager):
            self.assertFalse(asyncio.run(hotspot_control._change(False)))
        self.assertEqual(manager.calls, 0)

    def test_valid_hotspot_credentials(self):
        self.assertEqual(hotspot_control.validate_access_point("SwitchNest-2", "12345678"),
                         ("SwitchNest-2", "12345678"))

    def test_reject_invalid_credentials(self):
        for ssid, password in [
            ("", "12345678"),
            ("x" * 33, "12345678"),
            ("SwitchNest", "short"),
            ("SwitchNest", "a" * 64),
            ("SwitchNest", "password\n"),
        ]:
            with self.subTest(ssid=ssid, password=password):
                with self.assertRaises(ValueError):
                    hotspot_control.validate_access_point(ssid, password)


if __name__ == "__main__":
    unittest.main()
