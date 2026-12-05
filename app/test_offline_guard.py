"""Offline Guard filter regression tests; no WinDivert driver required."""
import unittest
from offline_guard import build_filters

class GuardFilterTests(unittest.TestCase):
    def test_external_filter_uses_subnet_not_only_gateway(self):
        ingress, forward = build_filters(16, '192.168.137.1')
        self.assertIn('ifIdx == 16', ingress)
        self.assertIn('ip.DstAddr < 192.168.137.0', ingress)
        self.assertIn('ip.DstAddr > 192.168.137.255', ingress)
        self.assertNotIn('ip.DstAddr != 192.168.137.1', ingress)
        self.assertIn('ip.DstAddr < 224.0.0.0', forward)
    def test_bad_index(self):
        with self.assertRaises(ValueError): build_filters(0, '192.168.137.1')
    def test_public_gateway_rejected(self):
        with self.assertRaises(ValueError): build_filters(16, '8.8.8.8')

if __name__ == '__main__': unittest.main()
