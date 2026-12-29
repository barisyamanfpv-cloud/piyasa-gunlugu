"""Çalıştırma: python -m unittest"""
import json
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import topla

NOW = datetime(2026, 12, 29, 18, tzinfo=timezone.utc)


def item(title, hours, importance=None, score=0.0, others=0, **kw):
    n = {"title": title, "link": title, "source": "AA", "date": (NOW - timedelta(hours=hours)).isoformat(timespec="seconds"),
         "others": [{}] * others, "score": score, "topic": None, **kw}
    return n if importance is None else {**n, "summary": {"importance": importance}}


def order(*items, category="ekonomi"):
    return [n["title"] for n in topla.arrange(list(items), category, NOW)]


class Siralama(unittest.TestCase):
    def test_once_onemliler_sonra_yeniden_eskiye(self):
        got = order(item("Kurye belgesi", 1, 2, 9.0, 4), item("Sanayi raporu", 5, 4), item("Petrol geriledi", 3, 6), item("Şirket haberi", 2, 3),
                    item("Fed faizi indirdi", 10, 9), item("Dolar yükseldi", 8, 7))
        self.assertEqual(got, ["Fed faizi indirdi", "Dolar yükseldi", "Petrol geriledi", "Kurye belgesi", "Şirket haberi", "Sanayi raporu"])

    def test_gece_cikan_onemli_haber_sabah_ustte_kalir(self):
        self.assertEqual(order(item("Fed faizi indirdi", 11, 9), item("Olağan açıklama", 0, 5))[0], "Fed faizi indirdi")

    def test_onem_verilmediyse_formul_kullanilir(self):
        self.assertEqual(order(item("Az kaynak", 1, score=1.0), item("Çok kaynak", 6, score=6.0), item("Orta", 2, score=3.0), item("Yeni", 0, score=0.5)),
                         ["Çok kaynak", "Orta", "Az kaynak", "Yeni"])
        # Formül önemi bilmez; çok kaynaklı ziyaret haberi önemli olduğu bilinen haberin önüne geçmez.
        self.assertEqual(order(item("Ziyaret", 1, score=12.6, others=4), item("Fed faizi indirdi", 6, 9))[0], "Fed faizi indirdi")

    def test_uc_sira_ayni_konuya_gitmez(self):
        got = order(item("Aralık enflasyonu yüzde 1 oldu", 1, 9), item("Enflasyonu bekleyen yüzde farkı", 1, 8), item("Petrol geriledi", 1, 7), item("Tahvil satıldı", 1, 7))
        self.assertNotIn("Enflasyonu bekleyen yüzde farkı", got[:3])
        same = [item("Yields rise", 1, 7, topic="treas"), item("Bonds fall", 1, 7, topic="treas"), item("Oil slips", 1, 6), item("Gold up", 1, 6)]
        self.assertEqual(sum(t in ("Yields rise", "Bonds fall") for t in order(*same, category="dunya")[:3]), 1)

    def test_daha_az_onemliler_dugmenin_arkasina_kalir(self):
        items = [item(f"Önemsiz{i}", i, 1) for i in range(20)] + [item(f"Önemli{i}", 20 + i / 10, 6) for i in range(23)]
        got = topla.arrange(items, "ekonomi", NOW)
        self.assertTrue(all(n["title"].startswith("Önemli") for n in got[:23]))
        for part in (got[3:23], got[23:]):
            self.assertEqual(part, sorted(part, key=lambda n: n["date"], reverse=True))
        self.assertEqual(len(got), 43)

    def test_yalniz_ekonomide_fazla_haber_var(self):
        words = [f"{a}{b}{a}" for a in "abcdefgh" for b in "klmnprst"]
        pool = [{"title": f"{w} {w[::-1]}x", "link": w, "source": "AA", "date": NOW, "desc": "", "img": ""} for w in words]
        self.assertEqual([len(topla.rank(pool, c, NOW)) for c in ("dunya", "ekonomi", "siyaset")], [23, 43, 23])

    def test_derleme_ve_gorus_one_cikmaz(self):
        reviews = ["Record-high gas prices, AI and inflation: the 2026 US economy in six charts", "8 charts that defined the year in global markets",
                   "Europe needs courage to tackle China’s economic threat | George Monbiot", "Opinion | Should Credit-Card Interest Rates Be Capped?",
                   "Küresel piyasalarda yıla damga vuran 8 grafik"]
        for title in reviews:
            self.assertTrue(topla.REVIEW_RE.search(title), title)
            self.assertEqual(order(item(title, 0, 9), item("Dolar yükseldi", 6, 5))[0], "Dolar yükseldi")
        for title in ("Treasury and European Bond Yields Climb Due to Geopolitical Concerns", "Fed raises rates for the first time this year",
                      "Borsa günü yükselişle kapattı", "Enflasyon yılın en yüksek seviyesinde", "Merkez Bankası 2027'ye ilişkin politika metnini yayımladı"):
            self.assertFalse(topla.REVIEW_RE.search(title), title)

    def test_az_haber_ve_bos_liste(self):
        self.assertEqual(order(), [])
        self.assertEqual(len(order(item("Tek", 1, 5))), 1)

    def test_one_cikan_sayisi_sayfayla_ayni(self):
        js = (Path(topla.__file__).parent / "site" / "app.js").read_text("utf-8")
        self.assertEqual(tuple(map(int, re.search(r"const LEADS = (\d+), OTHERS = (\d+)", js).groups())), (topla.LEADS, topla.OTHERS))


class Sayfa(unittest.TestCase):
    def test_haber_bolumleri_haberler_sekmesinde(self):
        page = (Path(topla.__file__).parent / "site" / "index.html").read_text("utf-8")
        nav, main = page[page.index("<nav"):page.index("</nav>")], page[page.index("<main>"):]
        tabs = lambda part: re.findall(r'data-tab="(\w+)"', part)
        self.assertEqual(tabs(nav), ["haber", "yazarlar", "piyasa", "veri", "takvim", "ulke"])
        self.assertEqual(tabs(main), ["dunya", "ekonomi", "siyaset"])


class Akis(unittest.TestCase):
    def test_akistan_dusen_haber_hatirlanir(self):
        def feed(title, hours, source="Dünya", img=""):
            return {"title": title, "link": "https://x.test/" + title, "source": source, "date": NOW - timedelta(hours=hours), "desc": "", "img": img}
        with tempfile.TemporaryDirectory() as d, mock.patch.object(topla, "FEED_CACHE", Path(d) / "akis.json"):
            first = topla.remember([feed("a", 1), feed("a", 1, img="r"), feed("b", 34), feed("c", 1, "AA")], NOW)
            self.assertEqual([(i["title"], i["img"]) for i in first], [("a", "r"), ("b", ""), ("c", "")])
            later = topla.remember([feed("a", 1), feed("d", 0)], NOW + timedelta(hours=1))
            self.assertEqual([(i["title"], i["img"]) for i in later], [("a", "r"), ("d", ""), ("b", "")])  # AA'nın akışı uzundur, hatırlanmaz
            self.assertEqual([i["title"] for i in topla.remember([], NOW + timedelta(hours=3))], ["a", "d"])  # 36 saati geçen düşer
            topla.FEED_CACHE.write_text("bozuk", "utf-8")
            self.assertEqual(topla.remember([], NOW), [])

    def test_son_dakika_one_gecer(self):
        n = lambda title, source: {"title": title, "link": title, "source": source, "date": NOW, "desc": "", "img": ""}
        got = topla.rank([n("Borsa günü yükselişle kapattı", "AA"), n("Son dakika... Danıştay kararını verdi", "Dünya"), n("Son dakika haberi", "TRT Haber")], "ekonomi", NOW)
        self.assertEqual([x["source"] for x in got], ["Dünya", "AA", "TRT Haber"])
        rated = [{**x, "summary": {"importance": 5 if x["source"] == "AA" else 4}} for x in got]
        self.assertEqual([x["source"] for x in topla.arrange(rated, "ekonomi", NOW)], ["Dünya", "AA", "TRT Haber"])

    def test_ekonomi_bolumundeki_haber_kelime_gecmese_de_alinir(self):
        rss = "<rss><channel>" + "".join(f"<item><title>{t}</title><link>{l}</link><pubDate>Tue, 29 Dec 2026 17:00:00 +0000</pubDate></item>" for t, l in (
            ("Kavcıoğlu kararı", "https://www.dunya.com/ekonomi/a"), ("Futbolcunun acı günü", "https://www.dunya.com/gundem/b"),
            ("Faiz kararı", "https://www.dunya.com/gundem/c"))) + "</channel></rss>"
        with mock.patch.object(topla, "fetch", return_value=rss.encode()):
            _, got, _ = topla.load_feed(("ekonomi", "Dünya", "u", "ekonomi_tr"), NOW)
        self.assertEqual([i["title"] for i in got], ["Kavcıoğlu kararı", "Faiz kararı"])


if __name__ == "__main__":
    unittest.main()
