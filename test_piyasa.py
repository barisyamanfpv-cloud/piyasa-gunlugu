import json
import tempfile
import unittest
import urllib.error
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import bulten
import kaynaklar as k
import piyasa as p


def daily(start, values):
    return [(start + timedelta(days=i), v) for i, v in enumerate(values)]


class Hesap(unittest.TestCase):
    def test_degisimler(self):
        s = [(date(2025, 12, 31), 80.0), (date(2026, 11, 27), 90.0), (date(2026, 12, 21), 100.0), (date(2026, 12, 24), 105.0), (date(2026, 12, 28), 110.0)]
        self.assertEqual(p.changes(s), {"d": 4.76, "w": 10.0, "m": 22.22, "y": 37.5})
        self.assertEqual(p.changes([(d, v / 10) for d, v in s], "bp")["w"], 100.0)
        monthly = [(date(2025, 12, 1), 3.0), (date(2026, 10, 1), 3.2), (date(2026, 11, 1), 3.5)]
        self.assertEqual(p.changes(monthly, "bp_month"), {"d": None, "w": None, "m": 30.0, "y": 50.0})

    def test_eski_veri_karsilastirilmaz(self):
        self.assertIsNone(p.changes([(date(2026, 11, 1), 1.0), (date(2026, 12, 28), 2.0)])["w"])

    def test_ay_sonu(self):
        self.assertEqual(p.back(date(2026, 3, 31), 1), date(2026, 2, 28))
        self.assertEqual(p.back(date(2026, 1, 15), 1), date(2025, 12, 15))
        self.assertEqual(p.back(date(2026, 12, 1), -1), date(2027, 1, 1))

    def test_paketleme_geri_acilir(self):
        s = [(date(2026, 1, 2), 1.2345678), (date(2026, 1, 5), 12345.6), (date(2026, 3, 1), -0.5)]
        self.assertEqual(p.unpacked(p.packed(s, 400)), [(d, p.sig(v)) for d, v in s])

    def test_hatali_fiyat_ayiklanir_devaluasyon_kalir(self):
        base = [100 + i % 3 * 0.1 for i in range(30)]
        spike = base[:15] + [104.0] + base[15:]
        self.assertNotIn(104.0, [v for _, v in p.clean(daily(date(2026, 1, 1), spike))])
        fall = base[:15] + [v * 0.7 for v in base]
        self.assertEqual(len(p.clean(daily(date(2026, 1, 1), fall))), len(fall))

    def test_yillik_degisim_eksik_ayda_uydurulmaz(self):
        s = [(date(2025, 9, 1), 100.0), (date(2025, 11, 1), 102.0), (date(2026, 9, 1), 103.0), (date(2026, 10, 1), 104.0), (date(2026, 11, 1), 107.1)]
        self.assertEqual([(d.month, round(v, 2)) for d, v in p.yoy(s)], [(9, 3.0), (11, 5.0)])

    def test_faiz_degisiklikleri(self):
        self.assertEqual([v for _, v in p.steps(daily(date(2026, 1, 1), [40, 40, 38, 38, 38, 39.5]))], [40, 38, 39.5])

    def test_tahvil_getirisi(self):
        day = date(2026, 1, 5)  # iki kupon dönemi, dönem başına %5: yıllık bileşik %10,25
        self.assertAlmostEqual(p.ytm(100, 5, day + timedelta(days=364), day), 10.25, places=2)
        self.assertGreater(p.ytm(95, 5, day + timedelta(days=364), day), 10.25)

    def test_swap_haric_rezerv(self):
        days = daily(date(2026, 11, 1), [10000.0] * 60)
        table = [(date(2026, 11, 1), -30000.0)]  # 30 milyar yükümlülüğün 10 milyarı yurt içi, 20'si yurt dışı
        got = p.without_swaps([(date(2026, 12, 18), 34.0)], days, daily(date(2026, 11, 1), [0.0] * 60), table)
        self.assertEqual(got, [(date(2026, 12, 18), 4.0)])

    def test_kur_yonu(self):
        s = daily(date(2026, 1, 1), [0.02] * 200 + [0.019])
        r = p.currency("TRY", "Türk lirası", s)
        self.assertEqual((r["pair"], r["w"], round(r["last"], 2)), ("USD/TRY", -5.0, 52.63))  # lira değer kaybetti: eksi
        self.assertEqual(p.currency("EUR", "Euro", [(d, v * 50) for d, v in s])["pair"], "EUR/USD")


class Akis(unittest.TestCase):
    def setUp(self):
        for name, value in (("state", {"seen": {}, "hist": {}}), ("old", {}), ("problems", [])):
            m = mock.patch.object(p, name, value)
            m.start()
            self.addCleanup(m.stop)

    def released(self, items, day):
        for i in items:
            i.setdefault("kind", "line")
            i.setdefault("freq", "ay")
        fresh = p.released([{"items": items}], datetime(2026, 12, day, 9, tzinfo=timezone.utc))
        return fresh, [i["released"] for i in items]

    def test_aciklanma_gunu(self):
        cpi, week = {"id": "us_cpi", "date": "2026-10-01"}, {"id": "tr_net", "date": "2026-12-18", "freq": "hafta"}
        self.assertEqual(self.released([cpi, week], 25), ([], [None, "2026-12-24"]))
        self.assertEqual(self.released([{**cpi, "date": "2026-11-01"}], 26), (["us_cpi"], ["2026-12-26"]))
        self.assertEqual(self.released([{**cpi, "date": "2026-11-01"}], 28), ([], ["2026-12-26"]))

    def test_her_gun_yenilenen_veri_aciklama_sayilmaz(self):
        for day in (24, 25):
            self.assertEqual(self.released([{"id": "tr_funding", "freq": "gün", "date": f"2026-12-{day}"}], day), ([], [None]))

    def test_kaynak_aksarsa_eski_satir_kalir(self):
        def fail():
            raise OSError("kapalı")
        p.old["X"] = {"id": "X", "last": 1}
        with ThreadPoolExecutor(1) as pool, mock.patch("builtins.print"):
            self.assertEqual(p.rows(pool, [("Kaynak", "X", fail), ("Kaynak", "Y", fail), ("Kaynak", "Z", lambda: {"id": "Z"})]), [{"id": "X", "last": 1}, {"id": "Z"}])
        self.assertEqual(p.problems, ["Kaynak"])

    def test_abd_endeksleri_son_gunle_tamamlanir(self):
        first = date(2026, 1, 1)
        with mock.patch.object(p, "INDICES", {"ABD": [("SP500", "S&P 500")]}), mock.patch.object(k, "fred", return_value={"SP500": daily(first, [100.0] * 40)}), \
                mock.patch.object(k, "yahoo", return_value=daily(first, [99.0] * 40 + [110.0])) as yahoo, ThreadPoolExecutor(1) as pool:
            r = p.indices(pool, None)[0]["rows"][0]
            self.assertEqual((r["last"], r["d"]), (110.0, 10.0))
            yahoo.side_effect = OSError()
            self.assertEqual(p.indices(pool, None)[0]["rows"][0]["last"], 100.0)

    def test_butun_kaynaklar_kapaliyken_sayfa_bozulmaz(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(p, "OUT", Path(d) / "a/piyasa.js"), mock.patch.object(p, "STATE", Path(d) / "b/piyasa.json"), \
                mock.patch.object(k, "get", side_effect=OSError("ağ yok")), mock.patch.object(p, "load_old", return_value={"indices": [{"name": "ABD", "rows": []}], "times": {}}), \
                mock.patch.dict("os.environ", {"EVDS_API_KEY": "x"}), mock.patch("builtins.print"):
            p.main()
            data = json.loads(p.OUT.read_text("utf-8")[len(p.PREFIX):].rstrip().rstrip(";"))
        self.assertIn("TCMB EVDS", data["failed"])
        self.assertEqual(data["macro"], [])
        self.assertIn("updated", data)


class Kaynak(unittest.TestCase):
    def test_donemler(self):
        for s, d in (("25-12-2026", (2026, 12, 25)), ("2026-11", (2026, 11, 1)), ("2026-3Ç", (2026, 7, 1)), ("2026-Q4", (2026, 10, 1)), ("2026-12-25", (2026, 12, 25))):
            self.assertEqual(k.period(s), date(*d))
        self.assertRaises(ValueError, k.period, "2026")

    def test_evds(self):
        d = {"items": [{"Tarih": "26-12-2026", "TP_A": None}, {"Tarih": "25-12-2026", "TP_A": "1,234.5"}]}
        self.assertEqual(k.evds_parse(d, ["TP.A"]), {"TP.A": [(date(2026, 12, 25), 1234.5)]})

    def test_anahtar_yoksa_istek_gitmez(self):
        with mock.patch.dict("os.environ", {"EVDS_API_KEY": ""}), mock.patch.object(k, "get") as get:
            self.assertRaises(PermissionError, k.evds, ["TP.A"], date(2026, 1, 1), "gün")
            get.assert_not_called()

    def test_sili_tablosu(self):
        table = ('<table id="table_export"><tr><th>Día</th></tr><tr><th id=\'f24\'>24</th><td>&nbsp;</td><td style=\'x\'>1.017,05</td></tr>'
                 '<tr><th id=\'f32\'>Promedio</th><td>900,10</td><td>950,20</td></tr></table>')
        with mock.patch.object(k, "text", return_value=table):
            self.assertEqual(k.chile(date(date.today().year, 1, 1)), [(date(date.today().year, 2, 24), 1017.05)])

    def test_peru_aylari(self):
        d = {"periods": [{"name": "24.Set.26", "values": ["3.5"]}, {"name": "25.Set.26", "values": ["n.d."]}]}
        with mock.patch.object(k, "get", return_value=json.dumps(d)):
            self.assertEqual(k.peru(date(2026, 1, 1)), [(date(2026, 9, 24), 3.5)])

    def test_reddeden_site_zorlanmaz(self):
        with mock.patch.object(k.urllib.request, "urlopen", side_effect=urllib.error.HTTPError("u", 403, "x", {}, None)) as ask:
            self.assertRaises(urllib.error.HTTPError, k.get, "https://x.test")
            self.assertEqual(ask.call_count, 1)


def bulletin(value, name="Türkiye 5 Yıllık CDS"):
    """Bültendeki tablonun küçük bir benzeri: adlar harf numarasıyla, sayılar düz metinle yazılır."""
    codes = {c: i + 1 for i, c in enumerate(sorted(set(name)))}
    chars = "".join(f"<{i:04X}> <{ord(c):04X}>\n" for c, i in codes.items())
    label = "".join(f"{codes[c]:04X}" for c in name)
    draw = "".join(f"BT /F{f} 9 Tf 1 0 0 1 {x} {y} Tm 0 g -0.3 Tc[{s}] TJ ET\n" for f, x, y, s in (
        (1, 25, 95.4, f"<{label[:8]}>-7<{label[8:]}>"), (3, 690, 95.4, "(-3)"), (3, 441, 95.4, value), (3, 441, 52.6, "(5)9(,)5(03)")))
    out = b"%PDF-1.7\n"
    for n, head, data in ((5, "/Type/Font/Subtype/Type0/ToUnicode 6 0 R", None), (6, "/Filter/FlateDecode", f"1 beginbfchar\n{chars}endbfchar"),
                          (9, "/Type/XObject/Subtype/Form/Resources<</Font<</F1 5 0 R/F3 7 0 R>>>>/Filter/FlateDecode", draw)):
        out += f"{n} 0 obj\n<<{head}>>\n".encode() + (b"stream\r\n" + zlib.compress(data.encode()) + b"\nendstream\n" if data else b"") + b"endobj\n"
    return out


class Cds(unittest.TestCase):
    def test_tablodan_okunur(self):
        self.assertEqual(bulten.cds_in(bulletin("(28)9(1)")), 281)
        self.assertEqual(bulten.cds_in(bulletin("(1.024)")), 1024)

    def test_satir_yoksa_ya_da_deger_sacmaysa_uydurulmaz(self):
        for raw in (b"%PDF-1.7", b"<html>", bulletin("(281)", "Türkiye 2 Yıllık"), bulletin("(3)"), bulletin("(-)")):
            self.assertRaises(ValueError, bulten.cds_in, raw)

    def test_adres_ve_kapanis_gunu(self):
        self.assertTrue(bulten.address(date(2026, 8, 3)).endswith("/2026/agustos/Gunluk-Bulten-03-08-2026.pdf"))
        self.assertEqual(bulten.close_day(date(2026, 12, 28)), date(2026, 12, 25))
        self.assertEqual(bulten.close_day(date(2026, 12, 24)), date(2026, 12, 23))

    def test_eksik_gunler_tamamlanir_var_olan_yeniden_istenmez(self):
        today = datetime.now(timezone(timedelta(hours=3))).date()
        days = [d for d in (today - timedelta(days=i) for i in range(12)) if d.weekday() < 5]
        missing = urllib.error.HTTPError("u", 404, "yok", {}, None)

        def get(url, **kw):
            if url == bulten.address(days[0]):
                raise missing
            return bulletin("(300)" if url == bulten.address(days[1]) else "(240)")
        with mock.patch.object(p, "state", {"seen": {}, "hist": {}}), mock.patch.object(k, "get", side_effect=get) as ask:
            r = p.cds()
            self.assertEqual((r["last"], r["d"], r["w"], r["date"]), (300, 25.0, 25.0, bulten.close_day(days[1]).isoformat()))
            self.assertEqual(ask.call_count, len(days))
            p.cds()
            self.assertEqual(ask.call_count, len(days) + 1)
            ask.side_effect = urllib.error.HTTPError("u", 403, "x", {}, None)
            self.assertRaises(urllib.error.HTTPError, p.cds)


if __name__ == "__main__":
    unittest.main()
