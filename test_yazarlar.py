import json
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import topla
import yazarlar

NOW = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)


def rss(*entries):
    return ("<rss><channel>" + "".join(
        f"<item><title>{t}</title><link>{l}</link><author>{a}</author><pubDate>{(NOW - timedelta(days=d)).isoformat()}</pubDate>"
        f"<description>Tanıtım</description></item>" for t, l, a, d in entries) + "</channel></rss>").encode()


class YazarTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = mock.patch.object(yazarlar, "CACHE", Path(d.name) / "yazilar.json")
        p.start()
        self.addCleanup(p.stop)

    def collect(self, sources, feeds, now=NOW):
        with mock.patch.object(yazarlar, "SOURCES", sources), mock.patch("builtins.print"):
            return yazarlar.collect(lambda u: feeds[u], topla.parse_feed, now)

    def test_ad_yazimi(self):
        self.assertEqual(yazarlar.name_case("Alaattin AKTAŞ"), "Alaattin Aktaş")
        self.assertEqual(yazarlar.name_case("Dr. S. Ali YILDIRIM"), "Dr. S. Ali Yıldırım")

    def test_siyaset_yazari_alinmaz(self):
        feeds = {"e": rss(("A", "https://e.test/1", "Alaattin AKTAŞ", 0), ("B", "https://e.test/2", "Zeynep GÜRCANLI", 0)),
                 "h": rss(("C", "https://h.test/yazarlar/noyan-dogan/c", "", 1), ("D", "https://h.test/yazarlar/siyasi-yazar/d", "", 1))}
        got, failed = self.collect([("E", "e", None), ("H", "h", {"noyan-dogan": "Noyan Doğan"})], feeds)
        self.assertEqual([i["author"] for i in got], ["Alaattin Aktaş", "Noyan Doğan"])
        self.assertEqual(failed, [])

    def test_akistan_dusen_yazi_dort_gun_kalir(self):
        source = [("E", "e", None)]
        self.collect(source, {"e": rss(("Eski", "https://e.test/1", "X", 0))})
        later = NOW + timedelta(days=2)
        got, _ = self.collect(source, {"e": rss(("Yeni", "https://e.test/2", "X", -2))}, later)
        self.assertEqual([i["title"] for i in got], ["Yeni", "Eski"])
        got, _ = self.collect(source, {"e": rss()}, NOW + timedelta(days=5))
        self.assertEqual([i["title"] for i in got], ["Yeni"])

    def test_yazi_metni_depoya_yazilmaz(self):
        feed = b"<rss><channel><item><title>T</title><link>https://e.test/1</link><author>X</author><pubDate>2026-12-28T09:00:00+00:00</pubDate><content>Uzun metin</content></item></channel></rss>"
        got, _ = self.collect([("E", "e", None)], {"e": feed})
        self.assertEqual(got[0]["_body"], "Uzun metin")
        self.assertNotIn("_body", json.loads(yazarlar.CACHE.read_text("utf-8"))[0])

    def test_istenmeyen_medya_grubu_kaynak_degil(self):
        urls = [f[2] for f in topla.FEEDS] + [s[1] for s in yazarlar.SOURCES]
        blocked = r"ahaber|sabah|atv\.|takvim|apara|aspor|yeniasir|fotomac|anews"
        self.assertEqual([u for u in urls if re.search(blocked, u)], [])


if __name__ == "__main__":
    unittest.main()
