import pathlib
import unittest

ROOT=pathlib.Path(__file__).parent

class HotspotStartConfirmationTests(unittest.TestCase):
    def test_winrt_timeout_checks_operational_state(self):
        source=(ROOT/'hotspot_control.py').read_text(encoding='utf-8')
        self.assertIn('except asyncio.TimeoutError as exc:',source)
        self.assertIn('if _is_on(manager) == enable:',source)
        self.assertIn('operational state could not be confirmed',source)

    def test_gui_requires_gateway_and_tethering(self):
        source=(ROOT/'switchnest.py').read_text(encoding='utf-8')
        self.assertIn('if not hotspot_control.wait_gateway(gateway):',source)
        self.assertIn('if not hotspot_control.state():',source)
        self.assertIn('Offline services were not started.',source)
        self.assertIn('self.after(100000,lambda j=job:self._hotspot_watchdog(j,\'start\'))',source)

if __name__=='__main__':
    unittest.main()
