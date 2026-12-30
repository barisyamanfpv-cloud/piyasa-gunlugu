import base64
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import bildirim

GIT_OPENSSL = Path(os.environ.get("ProgramFiles", "")) / "Git/usr/bin/openssl.exe"
OPENSSL = shutil.which("openssl") or (str(GIT_OPENSSL) if GIT_OPENSSL.exists() else None)
DEVICE = "https://web.push.apple.com/abc"


def tr(hour, day=28, minute=17):
    return datetime(2026, 12, day, hour, minute, tzinfo=bildirim.TR).astimezone(timezone.utc)


def news(title="Merkez Bankası faizi sürpriz biçimde artırdı", recent=1, section="ekonomi", source="AA", link="https://x.test/1"):
    n = {"title": title, "link": link, "source": source, "recent": recent, "others": [], "summary": {"text": "Politika faizi yüzde 40 oldu."}}
    return {"dunya": [], "ekonomi": [], "siyaset": [], section: [n]}


class Karar(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for name in ("STATE", "OUT", "MARKETS"):
            p = mock.patch.object(bildirim, name, Path(d.name) / f"{name}.json")
            p.start()
            self.addCleanup(p.stop)

    def decide(self, items, now, devices=(DEVICE,)):
        return bildirim.decide(items, now, list(devices))

    def ready(self, now):
        """Cihaz kurulmuş, kurulum bildirimi gitmiş."""
        self.assertEqual(self.decide(news(), now)["title"], "Bildirimler açıldı")

    def out(self):
        return json.loads(bildirim.OUT.read_text("utf-8"))

    def test_cihaz_yoksa_bildirim_yok(self):
        self.assertIsNone(self.decide(news(recent=5), tr(9), ()))
        self.assertEqual(self.out(), {"send": False, "list": []})

    def test_kurulum_bir_kez_haber_verilir(self):
        self.ready(tr(15))
        self.assertIsNone(self.decide(news(), tr(16)))
        self.assertEqual(self.decide(news(), tr(17), (DEVICE, DEVICE + "2"))["title"], "Bildirimler açıldı")

    def test_cihaz_kodu_depoya_yazilmaz(self):
        self.ready(tr(15))
        self.assertNotIn("apple", bildirim.STATE.read_text("utf-8") + bildirim.OUT.read_text("utf-8"))

    def test_sabah_ozeti_gunde_bir_kez(self):
        self.ready(tr(20, 27))
        self.assertIsNone(self.decide(news(), tr(7)))
        self.assertEqual(self.decide(news(), tr(8))["title"], "Günün öne çıkanları")
        self.assertIsNone(self.decide(news(), tr(9)))
        self.assertEqual(self.decide(news(), tr(10, 29))["title"], "Günün öne çıkanları")  # GitHub gecikse de gider

    def test_onemli_gelisme_kaynak_sayisina_bakar(self):
        self.ready(tr(13))
        self.assertIsNone(self.decide(news(recent=2), tr(14)))
        n = self.decide(news(recent=3), tr(15))
        self.assertIn("Önemli gelişme", n["title"])
        self.assertIn("%40", n["body"])
        self.assertEqual(n["link"], "https://x.test/1")
        self.assertIsNone(self.decide(news(recent=4), tr(16)))
        self.assertIsNone(self.decide(news(recent=4, link="https://x.test/2"), tr(17)))  # aynı olay, başka bağlantı

    def test_gunluk_sinir_ve_sessiz_saat(self):
        self.ready(tr(12))
        titles = ["Hükümet ihracata yeni vergi getirdi", "Dev banka iflas başvurusu yaptı", "Petrol boru hattı saldırıda durdu", "Kredi notu kararı açıklandı bugün"]
        got = [self.decide(news(t, 3, link=f"https://x.test/{t}"), tr(13 + i)) for i, t in enumerate(titles)]
        self.assertEqual([bool(g) for g in got], [True, True, True, False])
        for hour in (0, 6, 23):
            self.assertIsNone(self.decide(news("Bambaşka büyük gelişme yaşandı", 5, link="https://x.test/g"), tr(hour, 29)))

    def test_her_gunku_haber_onemli_degil(self):
        for t in ("Borsa günü düşüşle kapattı", "Altın fiyatlarında akşam hareketliliği: İşte 28 Aralık", "Borsa güne yükselişle başladı"):
            self.assertIsNone(bildirim.important(news(t, 5), []), t)
        for t in ("Borsa günü rekorla kapattı", "Hürmüz Boğazı ticari geçişe kapandı"):
            self.assertIsNotNone(bildirim.important(news(t, 3), []), t)

    def test_sirket_haberi_ancak_piyasayi_sarsarsa_bildirilir(self):
        for title in ("Kia, ABD'de 93 bin aracını geri çağırıyor", "New York borsası karışık açıldı"):
            self.assertIsNone(bildirim.important({**news(title, 5, "sirket")}, []), title)
        self.assertIsNotNone(bildirim.important(news("Borsa İstanbul'da devre kesici çalıştı", 3, "sirket"), []))
        self.assertEqual(bildirim.SECTIONS, ("dunya", "ekonomi", "siyaset"))  # sabah özeti üç başlık kalır

    def test_siyasette_demec_degil_olay(self):
        for t in ("Bakan Ersoy ve Bakan Çiftçi'den vize zirvesi", "TBMM Başkanı'ndan ABD'nin saldırısına ilişkin açıklama",
                  "Senatörden saldırıya tepki"):
            self.assertIsNone(bildirim.important(news(t, 5, "siyaset"), []), t)
        self.assertIsNotNone(bildirim.important(news("Meclis erken seçim kararı aldı", 4, "siyaset"), []))

    def test_dunyada_ortak_konu_sayilir(self):
        items = news("U.S. strikes Cuba", 1, "dunya", "WSJ")
        items["dunya"][0].update(topic="cuba", recent_topic=4)
        self.assertIsNotNone(bildirim.important(items, []))
        self.assertIsNone(bildirim.important(items, [{"link": "x", "topic": "cuba", "words": []}]))  # aynı konu iki gün susar

    def test_merkez_bankasi_duyurusu_tek_kaynakla_yeter(self):
        self.assertIsNotNone(bildirim.important(news("Federal Reserve issues FOMC statement", 1, "dunya", "Fed"), []))
        self.assertIsNone(bildirim.important(news("Federal Reserve issues FOMC statement", 1, "dunya", "BBC"), []))

    def markets(self, month, last=30.08, id="tr_cpi", place="Türkiye"):
        i = {"id": id, "name": "TÜFE, yıllık", "freq": "ay", "unit": "%", "dec": 2, "date": f"2026-{month}-01", "last": last, "prev": 32.114}
        bildirim.MARKETS.write_text("window.MARKETS = " + json.dumps({"macro": [{"name": place, "items": [i]}]}) + ";\n", "utf-8")

    def test_veri_aciklamasi_bir_kez_bildirilir(self):
        self.markets("10")
        self.ready(tr(20, 2))
        self.assertIsNone(self.decide(news(), tr(21, 2)))  # ilk kurulumda eski veriler bildirilmez
        self.markets("11")
        self.assertIsNone(self.decide(news(), tr(3, 3)))   # gece susar, sabah söyler
        n = self.decide(news(), tr(10, 3))
        self.assertEqual((n["title"], n["link"]), ("Veri açıklandı: Türkiye", "veri"))
        self.assertEqual(n["body"], "TÜFE, yıllık (Kasım): %30,08, önceki %32,11")
        self.assertEqual(self.decide(news(), tr(11, 3))["title"], "Günün öne çıkanları")  # sabah özeti kaybolmaz
        self.assertIsNone(self.decide(news(), tr(12, 3)))
        self.markets("12", id="tr_ip")
        self.assertIsNone(self.decide(news(), tr(13, 3)))  # listede olmayan veri

    def test_veri_dosyasi_yoksa_haberler_surer(self):
        self.ready(tr(12))
        bildirim.MARKETS.write_text("window.MARKETS = {bozuk", "utf-8")
        self.assertIsNone(self.decide(news(), tr(13)))

    def test_sayi_bicimi(self):
        self.assertEqual([bildirim.amount(*x) for x in ((-0.04, "%", 1), (-0.5, "%", 1), (1234.5, "milyar TL", 1), (-52, "bin kişi", 0))],
                         ["%0,0", "-%0,5", "1.234,5 milyar TL", "-52 bin kişi"])

    def test_kapali_cihaz_icin_son_bildirimler_kalir(self):
        self.ready(tr(20, 27))
        self.decide(news(), tr(8))
        self.decide(news(), tr(9))
        self.assertEqual((self.out()["send"], len(self.out()["list"])), (False, 1))
        self.decide(news(), tr(21))
        self.assertEqual(self.out()["list"], [])


class Gonderme(unittest.TestCase):
    def test_sayfadaki_anahtar_ayni(self):
        js = (bildirim.ROOT / "site" / "app.js").read_text("utf-8")
        self.assertEqual(re.search(r'PUSH_KEY = "([^"]+)"', js).group(1), bildirim.PUBLIC)
        self.assertEqual(len(base64.urlsafe_b64decode(bildirim.PUBLIC + "=")), 65)

    @unittest.skipUnless(OPENSSL, "openssl yok")
    def test_imza_dogrulanir(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"OPENSSL": OPENSSL}):
            d = Path(d)

            def run(*args, **kw):
                return subprocess.run([OPENSSL, *map(str, args)], check=True, capture_output=True, **kw).stdout
            run("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256", "-outform", "DER", "-out", d / "k")
            run("pkey", "-inform", "DER", "-in", d / "k", "-pubout", "-out", d / "p")
            der = (d / "k").read_bytes()
            i = der.index(bytes.fromhex("0201010420")) + 5
            for _ in range(20):  # r ve s'nin kısa çıktığı durumlar da denensin
                head, body, sig = bildirim.token("https://web.push.apple.com", bildirim.b64(der[i:i + 32]), 1000).split(".")
                raw = base64.urlsafe_b64decode(sig + "==")
                self.assertEqual(len(raw), 64)

                def integer(b):
                    b = b.lstrip(b"\0")
                    b = b"\0" + b if b[0] > 127 else b
                    return b"\x02" + bytes([len(b)]) + b
                seq = integer(raw[:32]) + integer(raw[32:])
                (d / "s").write_bytes(b"\x30" + bytes([len(seq)]) + seq)
                self.assertIn(b"OK", run("dgst", "-sha256", "-verify", d / "p", "-signature", d / "s", input=f"{head}.{body}".encode()))
            self.assertEqual(json.loads(base64.urlsafe_b64decode(body + "=="))["aud"], "https://web.push.apple.com")

    def test_taninmayan_adrese_gonderilmez(self):
        with mock.patch("urllib.request.urlopen") as u:
            for bad in ("https://evil.test/x", "http://web.push.apple.com/x", "https://push.apple.com.evil.test/x", "abc"):
                self.assertEqual(bildirim.push(bad, "k"), "cihaz kodu tanınmadı")
            u.assert_not_called()

    def test_hatalar(self):
        def fail(code):
            raise urllib.error.HTTPError("u", code, "", {}, io.BytesIO(b"neden"))

        def result(code):
            with mock.patch.object(bildirim, "token", return_value="t"), mock.patch("time.sleep"), \
                    mock.patch("urllib.request.urlopen", side_effect=lambda *a, **k: fail(code)) as u:
                return bildirim.push(DEVICE, "k"), u.call_count
        self.assertIn("yeniden açılmalı", result(410)[0])
        self.assertEqual(result(403), ("HTTP 403 neden", 1))
        self.assertEqual(result(503), ("HTTP 503 neden", 3))

    def test_eksik_anahtar(self):
        with self.assertRaises(ValueError):
            bildirim.token("https://web.push.apple.com", "kisa", 0)


if __name__ == "__main__":
    unittest.main()
