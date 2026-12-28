"""Çalıştırma: python -m unittest"""
import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import ozet


def item(n, source="AA"):
    return {"title": f"Haber {n}", "link": f"https://x.test/{n}", "source": source, "others": [], "desc": "Tanıtım", "lang": "en"}


class RakamDenetimi(unittest.TestCase):
    def run_check(self, text, **kw):
        r = {"baslik_tr": "B", "ozet": "", "kritik": [], "etki": "", **kw}
        return ozet.check(r, text)

    def test_ayrac_farki_kabul(self):
        s, d = self.run_check("Index rose 1.5% to 1,250.50 and CPI was 4.50 percent",
                              kritik=["Endeks %1,5 artışla 1.250,50 oldu", "TÜFE %4,5"])
        self.assertEqual((len(s["facts"]), d), (2, 0))

    def test_uydurma_rakam_atilir(self):
        s, d = self.run_check("Fed held rates at 4.25%.", ozet="Fed faizi %4,25'te tuttu. Yıl sonu beklentisi %3,75 oldu.",
                              kritik=["Faiz %4,25", "Beklenti %3,75"])
        self.assertEqual(s["facts"], ["Faiz %4,25"])
        self.assertEqual(s["text"], "Fed faizi %4,25'te tuttu.")
        self.assertEqual(d, 2)

    def test_yaziyla_sayi(self):
        s, _ = self.run_check("The Fed plans two hikes", kritik=["Fed 2 artırım planlıyor"])
        self.assertEqual(len(s["facts"]), 1)


class Metin(unittest.TestCase):
    def test_kesilen_bolumdeki_rakam_korunur(self):
        t = ozet.shorten("Dolgu cümlesi. " * 600 + "Şirket kârı 3,2 milyar lira oldu. Hava güzeldi.")
        self.assertIn("3,2 milyar", t)
        self.assertNotIn("Hava güzeldi", t)


class Ozetleme(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for p in (mock.patch.object(ozet, "CACHE", Path(d.name) / "ozet.json"), mock.patch.object(ozet, "PAUSE", 0),
                  mock.patch.object(ozet, "robots_for", lambda h: None),
                  mock.patch.dict(os.environ, {"GEMINI_API_KEY": "deneme"})):
            p.start()
            self.addCleanup(p.stop)

    def reply(self, req, timeout):
        ids = json.loads(json.loads(req.data)["contents"][0]["parts"][0]["text"].split("HABERLER:\n")[1])
        self.assertNotIn("deneme", req.full_url)
        out = [{"id": x["id"], "baslik_tr": "Çeviri", "ozet": "Özet " + x["kaynak_baslik"], "kritik": [], "etki": ""} for x in ids]
        return io.BytesIO(json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps(out)}]}}]}).encode())

    def test_ozetler_ve_onbellek(self):
        news = {"dunya": [item(i) for i in range(6)]}
        with mock.patch("urllib.request.urlopen", side_effect=self.reply) as u:
            self.assertIsNone(ozet.summarize(news))
            self.assertEqual(u.call_count, 2)
            self.assertEqual(news["dunya"][5]["summary"]["text"], "Özet Haber 5")
            self.assertNotIn("_text", news["dunya"][0])
            ozet.summarize({"dunya": [item(i) for i in range(6)]})
            self.assertEqual(u.call_count, 2)

    def test_kota_dolunca_haberler_kalir(self):
        err = urllib.error.HTTPError("u", 429, "", {}, None)
        news = {"dunya": [item(1)]}
        with mock.patch("urllib.request.urlopen", side_effect=err):
            self.assertIn("sınırı doldu", ozet.summarize(news))
        self.assertNotIn("summary", news["dunya"][0])

    def test_gecici_hatada_yeniden_dener(self):
        err = urllib.error.HTTPError("u", 503, "", {}, None)
        news, calls = {"dunya": [item(1)]}, []

        def flaky(req, timeout):
            calls.append(1)
            if len(calls) == 1:
                raise err
            return self.reply(req, timeout)

        with mock.patch("urllib.request.urlopen", side_effect=flaky):
            self.assertIsNone(ozet.summarize(news))
        self.assertIn("summary", news["dunya"][0])

    def test_hata_nedeni_yazilir(self):
        body = io.BytesIO(b'{"error":{"status":"NOT_FOUND"}}')
        err = urllib.error.HTTPError("u", 404, "", {}, body)
        with mock.patch("urllib.request.urlopen", side_effect=err):
            self.assertIn("404 NOT_FOUND", ozet.summarize({"dunya": [item(1)]}))

    def test_gunluk_sinir_asilmaz(self):
        with mock.patch.object(ozet, "DAILY_REQUESTS", 2), \
                mock.patch("urllib.request.urlopen", side_effect=self.reply) as u:
            self.assertIn("günlük", ozet.summarize({"dunya": [item(i) for i in range(20)]}))
            self.assertEqual(u.call_count, 2)
            ozet.summarize({"dunya": [item(i) for i in range(30, 40)]})
            self.assertEqual(u.call_count, 2)
            # Ertesi gün sayaç sıfırlanır.
            ozet.CACHE.with_name("kota.json").write_text('{"gun": "2020-01-01", "istek": 2}', "utf-8")
            ozet.summarize({"dunya": [item(50)]})
            self.assertEqual(u.call_count, 3)

    def test_bozuk_sayacta_istek_gonderilmez(self):
        ozet.CACHE.with_name("kota.json").write_text("bozuk", "utf-8")
        with mock.patch("urllib.request.urlopen", side_effect=self.reply) as u:
            self.assertIn("günlük", ozet.summarize({"dunya": [item(1)]}))
            u.assert_not_called()

    def test_cevrilmeyen_baslik_kullanilmaz(self):
        self.assertFalse(ozet.turkish("Fed holds rates", "Fed holds rates"))
        self.assertFalse(ozet.turkish("Markets brace for the Fed", "Another headline"))
        self.assertFalse(ozet.turkish(None, "x"))
        self.assertTrue(ozet.turkish("Fed faizi sabit tuttu", "Fed holds rates"))
        self.assertTrue(ozet.turkish("Trump'tan Çin'e 'AI for all' mesajı", "Trump to China"))

    def test_askeri_strike_grev_olmaz(self):
        self.assertEqual(ozet.fix_strike("Küba Grevi ve Çip Yasası", "Cuba Strike, Chip Bill"), "Küba Saldırısı ve Çip Yasası")
        self.assertEqual(ozet.fix_strike("Küba grevi", "Oil falls"), "Küba grevi")
        self.assertEqual(ozet.fix_strike("Boeing grevi", "Boeing workers strike"), "Boeing grevi")
        self.assertIsNone(ozet.fix_strike(None, "Cuba strike"))

    def test_anahtar_yoksa(self):
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            self.assertIn("anahtarı", ozet.summarize({"dunya": [item(1)]}))


if __name__ == "__main__":
    unittest.main()
