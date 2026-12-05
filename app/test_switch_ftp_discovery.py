import unittest
from unittest.mock import patch
import switch_ftp_discovery as d

class FTPDiscoveryTests(unittest.TestCase):
    def test_candidates_bounded_and_private(self):
        hosts=d.candidate_hosts('192.168.137.116')
        self.assertEqual(hosts[0],'192.168.137.116')
        self.assertLessEqual(len(hosts),254)
        self.assertIn('192.168.137.252',hosts)
        self.assertNotIn('192.168.138.2',hosts)
        self.assertNotIn('8.8.8.8',hosts)
    def test_invalid_port(self):
        with self.assertRaises(ValueError):d.discover_ftp(port=65536)
    def test_valid_banner_only(self):
        class FakeSocket:
            def __init__(self,banner):self.banner=banner
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def settimeout(self,value):pass
            def recv(self,n):return self.banner
        with patch.object(d,'candidate_hosts',return_value=['192.168.137.2','192.168.137.3']):
            with patch.object(d.socket,'create_connection',side_effect=lambda addr,timeout:FakeSocket(b'220 FTP ready' if addr[0].endswith('.2') else b'HTTP')):
                self.assertEqual(d.discover_ftp(),['192.168.137.2'])
if __name__=='__main__':unittest.main()
