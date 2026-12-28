import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

import resim


def entry(body):
    return ET.fromstring(f'<item xmlns:media="http://search.yahoo.com/mrss/">{body}</item>')


class FeedTest(unittest.TestCase):
    def test_yeterli_en_kucuk_boy_secilir(self):
        e = entry("".join(f'<media:content url="https://a.test/{w}.jpg" width="{w}"/>' for w in (140, 700, 460)))
        self.assertEqual(resim.from_feed(e), "https://a.test/460.jpg")

    def test_boy_yoksa_kucuk_resim_etiketi(self):
        e = entry('<enclosure url="https://a.test/b.jpg" type="image/jpeg"/><media:thumbnail url="https://a.test/k.jpg"/>')
        self.assertEqual(resim.from_feed(e), "https://a.test/k.jpg")

    def test_resim_olmayanlar_atlanir(self):
        self.assertEqual(resim.from_feed(entry('<enclosure url="https://a.test/v.mp4" type="video/mp4"/><title>x</title>')), "")
        self.assertEqual(resim.from_feed(entry("<image>javascript:alert(1)</image>")), "")

    def test_kaynagin_kucuk_boyu_kullanilir(self):
        self.assertEqual(resim.safe("http://images.wsj.net/im-1"), "https://images.wsj.net/im-1?width=300&height=200")
        self.assertEqual(resim.safe("https://image.cnbcfm.com/a.jpeg?v=1&amp;w=1920&amp;h=1080"),
                         "https://image.cnbcfm.com/a.jpeg?v=1&w=300&h=169")
        self.assertEqual(resim.safe("https://baska.test/a.jpg?w=1920&h=1080"), "https://baska.test/a.jpg?w=1920&h=1080")


class PageTest(unittest.TestCase):
    def test_sayfadan_tamamlanir_ve_hatirlanir(self):
        page = b'<meta property="og:image" content="https://a.test/s.jpg"/>'
        items = [{"img": "", "source": "CNBC", "link": "https://c.test/1"}, {"img": "", "source": "Fed", "link": "https://f.test/1"}]
        with tempfile.TemporaryDirectory() as d, mock.patch.object(resim, "CACHE", Path(d) / "resim.json"), \
                mock.patch.object(resim.ozet, "robots_for", return_value=mock.Mock(allow_all=True)), \
                mock.patch("urllib.request.urlopen") as u:
            u.return_value.__enter__.return_value.read.return_value = page
            resim.fill(items)
            self.assertEqual([i["img"] for i in items], ["https://a.test/s.jpg", ""])
            items[0]["img"] = ""
            resim.fill(items)
            self.assertEqual(items[0]["img"], "https://a.test/s.jpg")
            self.assertEqual(u.call_count, 1)


if __name__ == "__main__":
    unittest.main()
