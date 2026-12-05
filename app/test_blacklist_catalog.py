"""Catalog-only tests; do not touch network or Windows APIs."""
import unittest
from unittest.mock import patch
import io
import json
import homebrew_manager as hb

class BlacklistCatalogTests(unittest.TestCase):
    def test_tools_entry(self):
        self.assertIn(('Blacklist Tool (Switch 2)', 'Tools', 's8n/blacklist-tool'), hb.CATALOG)
    def test_discovery_only_switch2_nro(self):
        asset = lambda name: dict(name=name, size=100, digest='sha256:'+'a'*64, browser_download_url='https://github.com/s8n/blacklist-tool/releases/download/v1.1.0/'+name)
        sample = dict(tag_name='v1.1.0', assets=[asset('blacklist-tool-switch2.nro'),asset('blacklist-tool.nro'),asset('blacklist-tool.zip')])
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self,*args): pass
            def read(self,n):return json.dumps(sample).encode()
        with patch.object(hb.urllib.request,'urlopen',return_value=FakeResponse()):
            version, assets=hb.release_assets('s8n/blacklist-tool')
        self.assertEqual(version,'v1.1.0')
        self.assertEqual([a['name'] for a in assets], ['blacklist-tool-switch2.nro'])
        self.assertEqual(assets[0]['digest'],'sha256:'+'a'*64)
    def test_no_change_other_repos(self):
        self.assertIn(('RetroArch','Emulation','NerdsMcGee/retroarch-s2'),hb.CATALOG)

if __name__=='__main__':unittest.main()
