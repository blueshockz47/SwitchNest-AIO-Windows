"""Beta update metadata and release channel regression checks."""
import unittest
from unittest.mock import patch
import updater


class BetaUpdateTests(unittest.TestCase):
    def test_version_order(self):
        self.assertLess(updater.version_tuple('v1.0.0-Beta'), updater.version_tuple('v1.0.0'))
        self.assertLess(updater.version_tuple('v1.0.0-Beta.1'), updater.version_tuple('v1.0.0-Beta.2'))
        self.assertIsNone(updater.version_tuple('unexpected'))

    def test_public_aio_release_source(self):
        self.assertEqual(updater.REPOSITORY, 'blueshockz47/SwitchNest-AIO')
        self.assertTrue(updater.API.endswith('/releases'))

    def test_empty_releases_not_reported_as_up_to_date(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, *args): return b'[]'
        with patch('updater.urllib.request.urlopen', return_value=Response()):
            self.assertIsNone(updater.latest_release())


if __name__ == '__main__':
    unittest.main()
