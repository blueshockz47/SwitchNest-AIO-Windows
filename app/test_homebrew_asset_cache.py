import tempfile
import unittest
from pathlib import Path
import homebrew_asset_cache as cache

class ReleaseAssetCacheTests(unittest.TestCase):
    def test_persists_and_expires(self):
        repo='NerdsMcGee/retroarch-s2'
        asset={'repo':repo,'name':'release.nro','size':123,'digest':'sha256:'+'a'*64,
               'url':'https://github.com/'+repo+'/releases/download/v1/release.nro'}
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'cache.json'
            cache.save({repo:{'checked_at':100,'version':'v1','assets':[asset]}},path)
            self.assertEqual(len(cache.load(path,now=101)[repo]['assets']),1)
            self.assertEqual(cache.load(path,now=100+cache.TTL_SECONDS),{})
    def test_rejects_unverified_asset(self):
        self.assertFalse(cache.valid_assets('x/y',[{'repo':'x/y','name':'bad.zip','size':1,'digest':'','url':'https://evil.com'}]))
    def test_corrupt_cache_fails_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'cache.json'
            path.write_text('invalid',encoding='utf-8')
            self.assertEqual(cache.load(path),{})
if __name__=='__main__':unittest.main()
