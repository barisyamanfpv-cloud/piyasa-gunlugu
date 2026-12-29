"""Çalıştırma: python -m unittest"""
import json
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import manset
import topla

NOW = datetime(2026, 12, 29, 18, tzinfo=timezone.utc)
OPEN = lambda host: SimpleNamespace(allow_all=True)


def slide(n, href):
    return f'<a href="{href}" title="Kısa" class="swiper-slide manset-{n}" target="_blank"><img></a>'


def page(title, date):
    return (f'<meta property="og:title" content="{title} - Dünya Gazetesi" /><meta property="og:description" content="Tanıtım &#039;x&#039;" />'
            f'<meta name="datePublished" content="{date}" /><meta property="og:image" content="https://img.test/a.jpg" />')


D = "https://www.dunya.com/ekonomi/"
HOME = {
    "https://www.dunya.com/": slide(1, D + "a-1") + slide(2, D + "b-2?utm=x") + slide(3, "https://reklam.test/c") + slide(4, "https://www.dunya.com/spor/d-4")
    + '<a class="swiper-slide manset-alt-1" href="https://www.dunya.com/ekonomi/ust-9">' + slide(5, D + "eski-5") + slide(1, D + "ikinci-dizi-7"),
    "https://www.bloomberght.com/": '<a href="/menu-1"></a><div data-widget-type="headline"><a href="/faiz-3"></a><a href="/faiz-3"></a></div><div data-widget-type="list"><a href="/liste-4"></a></div>',
    "https://www.ekonomim.com/": slide(1, "https://www.ekonomim.com/kose-yazisi/z/1") + slide(2, "https://www.ekonomim.com/ekonomi/e-1"),
    D + "b-2": page("Kavcıoğlu kararı", "2026-12-29T15:00:00+03:00"),
    D + "eski-5": page("Eski haber", "2026-12-20T15:00:00+03:00"),
    "https://www.ekonomim.com/ekonomi/e-1": page("ÖTV artışı yok", "2026-12-29T12:00:00+03:00"),
}


def feed_item(title, link, source, hours=1):
    return {"title": title, "link": link, "source": source, "date": NOW - timedelta(hours=hours), "desc": "", "img": ""}


class Manset(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for p in (mock.patch.object(manset, "CACHE", Path(d.name) / "manset.json"), mock.patch.object(manset, "PAUSE", 0), mock.patch("builtins.print")):
            p.start()
            self.addCleanup(p.stop)
        self.asked = []

    def fetch(self, url):
        self.asked.append(url)
        return HOME[url].encode()

    def add(self, items, fetch=None, robots=OPEN):
        return manset.add(items, fetch or self.fetch, lambda s, l, i: topla.headline_item(s, l, i, NOW), robots)

    def test_baglantilar(self):
        self.assertEqual(manset.links(HOME["https://www.dunya.com/"], "https://www.dunya.com/"), [D + "a-1", D + "b-2", D + "eski-5"])
        self.assertEqual(manset.links(HOME["https://www.bloomberght.com/"], "https://www.bloomberght.com/"), ["https://www.bloomberght.com/faiz-3"])
        self.assertEqual(manset.links("<p>manşet yok</p>", "https://www.dunya.com/"), [])

    def test_akistaki_isaretlenir_eksik_olan_eklenir(self):
        items = [feed_item("A", D + "a-1", "Dünya"), feed_item("Faiz", "https://www.bloomberght.com/faiz-3?x=1", "Bloomberg HT"), feed_item("Başka", D + "z-9", "Dünya")]
        self.assertEqual(self.add(items), [])
        self.assertEqual({i["title"]: i.get("manset", False) for i in items},
                         {"A": True, "Faiz": True, "Başka": False, "Kavcıoğlu kararı": True, "ÖTV artışı yok": True})  # 36 saatten eskisi girmez
        added = next(i for i in items if i["title"] == "Kavcıoğlu kararı")
        self.assertEqual((added["date"].hour, added["desc"], added["img"]), (12, "Tanıtım 'x'", "https://img.test/a.jpg"))
        # Haber sayfaları bir kez açılır; akıştan düşen manşet haberi de önbellekten gelir.
        self.asked.clear()
        later = []
        self.add(later)
        self.assertEqual(sorted(self.asked), sorted(["https://www.dunya.com/", "https://www.bloomberght.com/", "https://www.ekonomim.com/"]))
        self.assertEqual({i["title"] for i in later}, {"A", "Faiz", "Kavcıoğlu kararı", "ÖTV artışı yok"})

    def test_izin_vermeyen_site_acilmaz_haberler_kalir(self):
        closed = lambda host: SimpleNamespace(allow_all=False, can_fetch=lambda ua, u: False)
        items = [feed_item("A", D + "a-1", "Dünya")]
        self.assertEqual(self.add(items, robots=closed), ["Dünya manşeti", "Bloomberg HT manşeti", "Ekonomim manşeti"])
        self.assertEqual((self.asked, len(items)), ([], 1))

    def test_reddeden_siteye_israr_edilmez(self):
        def fetch(url):
            if url.startswith(D):
                self.asked.append(url)
                raise urllib.error.HTTPError(url, 403, "", {}, None)
            return HOME[url].encode()
        self.add([], fetch)
        self.assertEqual(len(self.asked), 1)

    def test_manset_one_gecer(self):
        a, b = feed_item("Borsa güne yükselişle başladı", "l1", "AA"), {**feed_item("Bakanlık akaryakıt kararını duyurdu", "l2", "Dünya", 6), "manset": True}
        self.assertEqual([n["title"][:5] for n in topla.rank([a, b], "ekonomi", NOW)], ["Bakan", "Borsa"])
        n = lambda title, importance, front: {"title": title, "link": title, "source": "AA", "date": NOW.isoformat(), "others": [], "score": 0, "topic": None,
                                              "manset": front, "summary": {"importance": importance}}
        self.assertEqual([x["title"] for x in topla.arrange([n("Düz", 6, 0), n("Manşet", 5, 1), n("TCMB kararı", 9, 0)], "ekonomi", NOW)], ["TCMB kararı", "Manşet", "Düz"])


if __name__ == "__main__":
    unittest.main()
