from hashlib import sha256
from io import BytesIO
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image
import homebrew_artwork as art
from homebrew_catalog_order import PUBLISHED_SWITCHNEST, group_cards


def png(size=(64,32)):
    stream=BytesIO()
    Image.new('RGBA',size,(1,25,79,255)).save(stream,'PNG')
    return stream.getvalue()


class ArtworkTests(unittest.TestCase):
    def test_thumbnail_keeps_shape(self):
        image=Image.open(BytesIO(art.thumbnail(png())))
        self.assertEqual(image.size,(40,40))
        self.assertEqual(image.getbbox(),(0,10,40,30))

    def test_original_jpeg_icon(self):
        stream=BytesIO()
        Image.new('RGB',(128,128),'red').save(stream,'JPEG')
        self.assertEqual(Image.open(BytesIO(art.thumbnail(stream.getvalue()))).size,(40,40))
    
    def test_decode_type_and_size_limits(self):
        for data in (b'<svg/>', png((2049,32)), b'x'*(art.MAX_ASSET+1)):
            with self.assertRaises((ValueError,OSError)):
                art.thumbnail(data)

    def test_source_domain_and_pins(self):
        for bad in ('../tool', 'https://other.invalid/img', 'owner/repo?x=y', 'owner/../x'):
            self.assertEqual(art.source_urls(bad),())
        out=art.source_urls('Rodpad/SW2SNES')
        self.assertEqual(len(out),1)
        self.assertTrue(out[0][0].startswith('https://raw.githubusercontent.com/Rodpad/SW2SNES/'))
        self.assertEqual(len(out[0][1]),64)
        self.assertTrue(all('owner/repo/HEAD/' in url for url,_ in art.source_urls('owner/repo')))

    def test_mismatch_then_verified_cache_reusable_offline(self):
        data=png()
        for digest,expected in [('0'*64,False), (sha256(data).hexdigest(),True)]:
            with tempfile.TemporaryDirectory() as d:
                with patch.object(art,'PINNED',{'owner/repo':['owner/repo','f'*40,'icon.png',digest]}):
                    hits=[]
                    def network(req,timeout):
                        hits.append(req.full_url)
                        return BytesIO(data)
                    self.assertEqual(bool(art.fetch_icon('owner/repo',d,network)),expected)
                    if expected:
                        def unavailable(*a,**kw):
                            self.fail('Disk cache unexpectedly accessed the network')
                        self.assertTrue(art.fetch_icon('owner/repo',d,unavailable))
                    self.assertEqual(len(hits),1)

    def test_embedded_nro_bounds(self):
        data=png()
        header=bytearray(32)
        header[16:20]=b'NRO0'
        struct.pack_into('<I',header,24,32)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'app.nro'
            def write(offset,n):
                aset=b'ASET\0\0\0\0'+struct.pack('<QQ',offset,n)+b'\0'*32
                p.write_bytes(header+aset+data)
            write(56,len(data));self.assertTrue(art.from_nro(p))
            write(32,len(data));self.assertIsNone(art.from_nro(p))
            write(56,len(data)+1);self.assertIsNone(art.from_nro(p))

    def test_first_party_group_and_filters(self):
        cards=[('Third-party game','Games','owner/repo',False)]
        cards.extend((*i,False) for i in PUBLISHED_SWITCHNEST)
        all_groups=group_cards(cards,'All','')
        self.assertEqual(next(iter(all_groups)),'SwitchNest')
        self.assertEqual(len(all_groups['SwitchNest']),3)
        self.assertEqual(sum(map(len,all_groups.values())),4)
        tools=group_cards(cards,'Tools','')
        self.assertNotIn('SwitchNest',tools)
        self.assertEqual({row[0] for row in tools['Tools']},{'NS2xZilla','NS2xUSBDirect'})
        self.assertEqual(list(group_cards(cards,'All','third')),['Games'])


if __name__=='__main__':
    unittest.main()
