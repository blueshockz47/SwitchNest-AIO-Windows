import unittest
from unittest.mock import patch
import homebrew_discovery as d

class DiscoveryTests(unittest.TestCase):
    def test_github_metadata(self):
        rows,warnings=d.github_updates(['NerdsMcGee/retroarch-s2'],fetch=lambda url:{'tag_name':'v1.2'})
        self.assertEqual(rows[0]['version'],'v1.2')
        self.assertEqual(warnings,[])
    def test_invalid_repo_ignored(self):
        rows,_=d.github_updates(['../evil'],fetch=lambda url: self.fail('must not fetch'))
        self.assertEqual(rows,[])
    def test_reddit_rejects_untrusted_links(self):
        def fake(url):
            return {'data':{'children':[{'data':{'title':'Switch 2 homebrew release','permalink':'https://evil.example/'}}]}}
        self.assertEqual(d.reddit_discover(fake),[])
    def test_reddit_discovery_is_unverified(self):
        def fake(url):
            return {'data':{'children':[{'data':{'title':'Switch 2 homebrew release','permalink':'/r/switch2hacks/comments/abc123/a_post/'}}]}}
        self.assertIn('Unverified',d.reddit_discover(fake)[0]['status'])
    def test_reddit_failure_keeps_github(self):
        def fake(url):
            if 'reddit' in url:raise OSError('offline')
            return {'tag_name':'v2'}
        with patch.object(d,'_cache_until',0):
            result=d.check_now(['NerdsMcGee/retroarch-s2'],fetch=fake,now=100000, persistent=False, catalog_fetch=lambda url: 'IZSTORE2' if url.endswith('.tsv') else '{"include": []}')
        self.assertEqual(len(result['github']),1)
        self.assertEqual(result['reddit'],[])
    def test_discovery_host_allowlist(self):
        with self.assertRaises(ValueError):
            d.get_json('https://example.com/file')
    def test_cache_roundtrip(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'cache.json'
            data={'github':[],'reddit':[],'catalog':[],'warnings':[],'checked_at':100}
            d.save_cache(data,path)
            self.assertFalse(d.load_cache(path,now=101)['stale'])
            self.assertTrue(d.load_cache(path,now=1000000)['stale'])

    def test_community_sources_reject_unsafe_repo(self):
        import homebrew_catalog_sources as catalog
        self.assertEqual(catalog.repo_from_url('https://evil.example/a/b'),'')
        self.assertEqual(catalog.repo_from_url('https://github.com/a/b'),'a/b')

if __name__=='__main__':unittest.main()
