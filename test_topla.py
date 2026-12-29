"""Çalıştırma: python -m unittest"""
import re
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
