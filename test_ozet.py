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


class Sirketler(unittest.TestCase):
    def test_metinde_gecmeyen_sirket_alinmaz(self):
        r = {"baslik_tr": "B", "ozet": "Ö.", "kritik": [], "etki": ""}
        s, _ = ozet.check({**r, "sirketler": [{"ad": "Gözde Girişim", "kod": "GOZDE"}, {"ad": "Aselsan", "kod": "ASELS"}, {"ad": "", "kod": "X"}, {"ad": "Penta"}]},
                          "Gözde Girişim (GOZDE), Penta'yı sattı.")
        self.assertEqual((s["companies"], s["codes"]), ([["Gözde Girişim", "GOZDE"], ["Penta", ""]], ["GOZDE"]))
        self.assertEqual(ozet.check(r, "Metin")[0]["companies"], [])


class Metin(unittest.TestCase):
    def test_kesilen_bolumdeki_rakam_korunur(self):
        t = ozet.shorten("Dolgu cümlesi. " * 600 + "Şirket kârı 3,2 milyar lira oldu. Hava güzeldi.")
        self.assertIn("3,2 milyar", t)
        self.assertNotIn("Hava güzeldi", t)


class Ozetleme(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for p in (mock.patch.object(ozet, "CACHE", Path(d.name) / "ozet.json"), mock.patch.object(ozet, "PAUSE", 0), mock.patch.object(ozet, "RETRY_AFTER", -1),
                  mock.patch.object(ozet, "robots_for", lambda h: None),
                  mock.patch.dict(os.environ, {"GEMINI_API_KEY": "deneme"})):
            p.start()
            self.addCleanup(p.stop)

    def reply(self, req, timeout, rate=5):
        ids = json.loads(json.loads(req.data)["contents"][0]["parts"][0]["text"].split("HABERLER:\n")[1])
        self.assertNotIn("deneme", req.full_url)
        out = [{"id": x["id"], "baslik_tr": "Çeviri", "ozet": "Özet " + x["kaynak_baslik"], "kritik": [], "etki": "", "onem": rate} for x in ids]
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

    def test_ozet_yalniz_yazildigi_basliga_aittir(self):
        bist = {**item(1), "title": "Borsa günü yükselişle tamamladı", "lang": "tr"}
        avrupa = {**item(2), "title": "Avrupa borsaları yükselişle kapandı", "lang": "tr"}
        with mock.patch("urllib.request.urlopen", side_effect=self.reply) as u, mock.patch.object(ozet, "article_text", lambda it, robots: ("Metin", "AA")):
            ozet.summarize({"sirket": [bist]})
            # Aynı olayı veren öteki sitenin özeti kullanılır, yeniden sorulmaz.
            news = {"sirket": [{**item(3), "title": "Borsa yükseldi", "others": [{"source": "AA", "link": bist["link"], "title": bist["title"]}]}]}
            ozet.summarize(news)
            self.assertEqual((u.call_count, news["sirket"][0]["summary"]["text"]), (1, "Özet Borsa günü yükselişle tamamladı"))
            # Site aynı bağlantıda başka habere geçtiyse eski özet kullanılmaz: ne kendi haberinde ne de ona bağlanan haberde.
            news = {"sirket": [{**avrupa, "link": bist["link"]}]}
            ozet.summarize(news)
            self.assertEqual((u.call_count, news["sirket"][0]["summary"]["text"]), (2, "Özet Avrupa borsaları yükselişle kapandı"))
            self.assertNotIn("head", news["sirket"][0]["summary"])
        with mock.patch("urllib.request.urlopen", side_effect=OSError), mock.patch.object(ozet, "article_text", lambda it, robots: ("Metin", "AA")):
            news = {"sirket": [{k: v for k, v in bist.items() if k != "summary"}]}  # özet servisi yanıt vermezse yanlış özet yerine özet hiç gösterilmez
            ozet.summarize(news)
            self.assertNotIn("summary", news["sirket"][0])
        self.assertTrue(ozet.same_title("Borsa GÜNÜ yükselişle tamamladı!", "Borsa günü yükselişle tamamladı"))
        self.assertFalse(ozet.same_title("Treasury yields inch lower", "Treasury yields inch higher") or ozet.same_title(None, None))

    def test_servis_bir_an_yanit_vermezse_grup_sonda_yeniden_sorulur(self):
        busy = [urllib.error.HTTPError("u", 503, "", {}, io.BytesIO(b"{}")) for _ in range(2)]
        with mock.patch("urllib.request.urlopen", side_effect=lambda r, timeout: self.fail_first(busy, r, timeout)) as u:
            news = {"dunya": [item(i) for i in range(6)]}
            self.assertIsNone(ozet.summarize(news))
        self.assertEqual((u.call_count, sum("summary" in n for n in news["dunya"])), (4, 6))

    def fail_first(self, errors, req, timeout):
        if errors:
            raise errors.pop()
        return self.reply(req, timeout)

    def test_baslikla_uyusmayan_metin_atilir(self):
        asked = []

        def reply(req, timeout):
            news = json.loads(json.loads(req.data)["contents"][0]["parts"][0]["text"].split("HABERLER:\n")[1])
            asked.append([x["metin"] for x in news])
            out = [{"id": x["id"], "metin_konusu": "Borsa İstanbul kapanışı", "uyumlu": "BIST" not in x["metin"], "baslik_tr": "B",
                    "ozet": "BIST yükseldi." if "BIST" in x["metin"] else "Avrupa yükseldi.", "kritik": [], "etki": "", "onem": 5} for x in news]
            return io.BytesIO(json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps(out)}]}}]}).encode())

        with mock.patch("urllib.request.urlopen", side_effect=reply), mock.patch.object(ozet, "article_text", lambda it, robots: ("BIST 100 yükseldi", "TRT Haber")):
            for _ in range(3):  # sonraki saatlerde aynı yanlış metin için yeniden istek gitmez
                news = {"sirket": [{**item(1), "title": "Avrupa borsaları yükseldi"}]}
                ozet.summarize(news)
                self.assertEqual((news["sirket"][0]["summary"]["text"], news["sirket"][0]["summary"]["from"]), ("Avrupa yükseldi.", None))
        self.assertEqual(asked, [["BIST 100 yükseldi"], ["Avrupa borsaları yükseldi. Tanıtım"]])
        self.assertNotIn("_other", news["sirket"][0])

    def test_harfsiz_ozet_yeniden_yazdirilir(self):
        plain = "Gozde Girisim, portfoyundeki Penta Teknoloji paylarinin yuzde 20'sini satmak uzere sozlesme imzaladi ve islem sonrasi payi dusecek."
        good = "Gözde Girişim, portföyündeki Penta Teknoloji paylarının bir bölümünü satmak üzere sözleşme imzaladı ve işlem sonrası payı düşecek."
        self.assertTrue(ozet.no_turkish_letters({"text": plain}))
        self.assertTrue(ozet.no_turkish_letters({"text": "BIST 100 endeksi günü yükselisle tamamlarken döviz kurlarinda sinirli artislar görüldü, altin geriledi."}))
        self.assertFalse(ozet.no_turkish_letters({"text": good}) or ozet.no_turkish_letters({"text": "Kisa ozet"}))

        def reply(fixed_after):
            def f(req, timeout):
                prompts.append(json.loads(req.data)["contents"][0]["parts"][0]["text"])
                out = [{"id": 0, "baslik_tr": "B", "ozet": good if len(prompts) > fixed_after else plain.replace("20'sini", "bir kismini"), "kritik": [], "etki": "", "onem": 3}]
                return io.BytesIO(json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps(out)}]}}]}).encode())
            return f

        with mock.patch.object(ozet, "article_text", lambda it, robots: ("Metin", "AA")):
            prompts, news = [], {"sirket": [item(1)]}
            with mock.patch("urllib.request.urlopen", side_effect=reply(1)):
                ozet.summarize(news)  # aynı çalışmada bir kez daha, uyarıyla sorulur
            self.assertEqual((news["sirket"][0]["summary"]["text"], len(prompts)), (good, 2))
            self.assertEqual(["ÖNEMLİ" in p for p in prompts], [False, True])
            self.assertNotIn("rewrites", news["sirket"][0]["summary"])
            prompts = []
            with mock.patch("urllib.request.urlopen", side_effect=reply(99)):
                for _ in range(6):
                    ozet.summarize({"sirket": [item(2)]})
            self.assertEqual(len(prompts), 1 + ozet.REWRITES)  # düzelmiyorsa istek harcamayı bırakır

    def test_harfsiz_ozet_metin_okunamazsa_kalir(self):
        old = {"title_tr": "B", "text": "Sirket yeni tesis yatirimi icin finansman sagladi ve uretim kapasitesini gelecek yil iki katina cikarmayi planliyor.",
               "facts": [], "impact": "", "from": "Foreks", "scale": ozet.SCALE, "head": item(1)["title"]}
        ozet.CACHE.write_text(json.dumps({item(1)["link"]: old}), "utf-8")
        with mock.patch("urllib.request.urlopen") as u, mock.patch.object(ozet, "article_text", lambda it, robots: ("", None)):
            for _ in range(5):
                news = {"sirket": [item(1)]}
                ozet.summarize(news)
        self.assertEqual((u.call_count, news["sirket"][0]["summary"]["text"]), (0, old["text"]))
        # Kısa tanıtımdan yazılmış özet, metni artık denenmiyor olsa da yeniden yazdırılır.
        ozet.CACHE.write_text(json.dumps({item(1)["link"]: {**old, "from": None, "tries": ozet.TRIES}}), "utf-8")
        news = {"sirket": [item(1)]}
        with mock.patch("urllib.request.urlopen", side_effect=self.reply) as u, mock.patch.object(ozet, "article_text", lambda it, robots: ("", None)):
            ozet.summarize(news)
        self.assertEqual((u.call_count, news["sirket"][0]["summary"]["text"]), (1, "Özet Haber 1"))

    def test_onem_ozetle_birlikte_gelir(self):
        news = {"dunya": [item(1)], "yazarlar": [{**item(2), "author": "Yazar"}]}
        old = {"title_tr": "Eski", "text": "Eski özet", "facts": [], "impact": "", "from": "AA"}
        ozet.CACHE.write_text(json.dumps({i["link"]: {**old, "head": i["title"]} for l in news.values() for i in l}), "utf-8")
        with mock.patch("urllib.request.urlopen", side_effect=lambda r, timeout: self.reply(r, timeout, 8)) as u:
            ozet.summarize(news)  # önemi hiç sorulmamış haber bir kez yeniden sorulur, köşe yazısı sorulmaz
            self.assertEqual((u.call_count, news["dunya"][0]["summary"]["importance"]), (1, 8))
            self.assertEqual(news["yazarlar"][0]["summary"]["text"], "Eski özet")
            self.assertNotIn("scale", news["dunya"][0]["summary"])
            ozet.summarize({"dunya": [item(1)]})
            self.assertEqual(u.call_count, 1)
            with mock.patch.object(ozet, "SCALE", ozet.SCALE + 1):  # ölçek değişince bir kez daha sorulur
                for _ in range(2):
                    ozet.summarize({"dunya": [item(1)]})
            self.assertEqual(u.call_count, 2)

    def test_gecersiz_onem_bos_kalir_ve_yeniden_sorulmaz(self):
        self.assertEqual([ozet.importance(9, a) for a in ("yok", "şirket", "sektör", "piyasa", None)], [2, 5, 6, 9, 9])
        self.assertEqual([ozet.importance(v) for v in (0, 7, 10, 11, -1, None, "9", True)], [0, 7, 10, None, None, None, None, None])
        with mock.patch("urllib.request.urlopen", side_effect=lambda r, timeout: self.reply(r, timeout, 50)) as u, \
                mock.patch.object(ozet, "article_text", lambda it, robots: ("Metin", "AA")):
            for _ in range(3):
                news = {"dunya": [item(1)]}
                ozet.summarize(news)
            self.assertIsNone(news["dunya"][0]["summary"]["importance"])
            self.assertEqual(u.call_count, 1)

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

    def test_okunamayan_yazi_sonra_yeniden_denenir(self):
        text = {"v": ""}
        with mock.patch.object(ozet, "article_text", lambda it, robots: (text["v"], "AA" if text["v"] else None)), \
                mock.patch("urllib.request.urlopen", side_effect=self.reply) as u:
            first = {"ekonomi": [item(1)]}
            ozet.summarize(first)
            self.assertIsNone(first["ekonomi"][0]["summary"]["from"])
            ozet.summarize({"ekonomi": [item(1)]})  # hâlâ okunamıyor: istek gitmez, eldeki özet kalır
            self.assertEqual(u.call_count, 1)
            text["v"] = "Yazının tamamı"
            later = {"ekonomi": [item(1)]}
            ozet.summarize(later)
            self.assertEqual(u.call_count, 2)
            self.assertEqual(later["ekonomi"][0]["summary"]["from"], "AA")
            self.assertNotIn("tries", later["ekonomi"][0]["summary"])

    def test_okunamayan_yazi_her_guncellemede_denenmez(self):
        """Sayfa 15 dakikada bir güncellenirken deneme hakkı ilk saatte bitmesin."""
        reads = []
        with mock.patch("urllib.request.urlopen", side_effect=self.reply), mock.patch.object(ozet, "RETRY_AFTER", 45 * 60), \
                mock.patch.object(ozet, "article_text", lambda it, robots: reads.append(1) or ("", None)), mock.patch.object(ozet.time, "time") as clock:
            for minute in range(0, 121, 15):
                clock.return_value = 1e9 + 60 * minute
                news = {"ekonomi": [item(1)]}
                ozet.summarize(news)
        self.assertEqual(len(reads), 4)  # 0, 15, 60 ve 105. dakika
        self.assertNotIn("tried", news["ekonomi"][0]["summary"])

    def test_okunamayan_yazi_sonsuza_kadar_denenmez(self):
        reads = []
        with mock.patch.object(ozet, "article_text", lambda it, robots: (reads.append(1) or "", None)), \
                mock.patch("urllib.request.urlopen", side_effect=self.reply):
            for _ in range(8):
                ozet.summarize({"ekonomi": [item(1)], "dunya": [item(2, "WSJ")]})
        self.assertEqual(len(reads), 2 + ozet.TRIES)  # WSJ aboneliğe kapalı, yeniden denenmez

    def test_erisimi_reddeden_siteye_israr_edilmez(self):
        err = urllib.error.HTTPError("u", 403, "", {}, None)
        with mock.patch.object(ozet, "READS", {}), mock.patch("urllib.request.urlopen", side_effect=err) as u:
            self.assertEqual(ozet.read_page("https://x.test/1") + ozet.read_page("https://x.test/2"), "")
            self.assertEqual(u.call_count, 1)
            self.assertEqual(ozet.READS["x.test"], {"ok": 0, "hata": "HTTP 403"})

    def test_dolgu_etki_cumlesi_atilir(self):
        def impact(t):
            return ozet.check({"baslik_tr": "B", "ozet": "", "kritik": [], "etki": t}, "")[0]["impact"]
        self.assertEqual(impact("Haberin metninde piyasa etkisi belirtilmemiştir."), "")
        self.assertEqual(impact("Metinde açıkça belirtilen bir piyasa etkisi yer almamaktadır."), "")
        self.assertNotEqual(impact("Petrol fiyatlarının enflasyona etkisi belirtilmektedir."), "")
        self.assertNotEqual(impact("Hisselerde satış bekleniyor."), "")
        ozet.CACHE.write_text(json.dumps({"a": {"impact": "Haberin metninde piyasa etkisi belirtilmemiştir."}, "b": {"impact": "Satış."}, "c": {}}), "utf-8")
        self.assertEqual([s.get("impact") for s in ozet.load_cache().values()], ["", "Satış.", None])  # önceden kaydedilmişler de temizlenir

    def test_anahtar_yoksa(self):
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
            self.assertIn("anahtarı", ozet.summarize({"dunya": [item(1)]}))


if __name__ == "__main__":
    unittest.main()
