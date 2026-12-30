import json
import re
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
import takvim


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

    def test_yayinda_butun_bolumler_yeniden_okunur(self):
        now, last = datetime(2026, 12, 29, 21, tzinfo=timezone.utc), "2026-12-29T16:00:00+00:00"
        with mock.patch.dict(p.os.environ, {"GITHUB_EVENT_NAME": "schedule"}):
            self.assertEqual((p.due(last, 6, now), p.due(last, 5, now), p.due(None, 6, now)), (False, True, True))
        with mock.patch.dict(p.os.environ, {"GITHUB_EVENT_NAME": "push"}):
            self.assertTrue(p.due(last, 6, now))

    def test_fiyatlar_haberlerden_seyrek_okunur(self):
        now = datetime(2026, 12, 29, 21, tzinfo=timezone.utc)
        with mock.patch.dict(p.os.environ, {"GITHUB_EVENT_NAME": "schedule"}):
            got = [p.due((now - timedelta(minutes=m)).isoformat(), p.HOURLY, now) for m in (15, 30, 45, 55, 60)]
        self.assertEqual(got, [False, False, False, True, True])

    def test_ilk_aciklanan_deger_saklanir(self):
        with mock.patch.object(p, "state", {}):
            items = {"us_nfp": {"date": "2026-11-01", "last": -6.0}, "tr_gross": {"date": "2026-12-18", "last": 143.3}}
            p.first_values(items)
            self.assertEqual(items["us_nfp"]["first"], {"2026-09-01": 29, "2026-10-01": 165, "2026-11-01": -6.0})
            self.assertNotIn("first", items["tr_gross"])  # haftalık TCMB verisi izlenmez
            items["us_nfp"]["last"] = 12.0  # revizyon ilk değeri değiştirmez
            p.first_values(items)
            items["us_nfp"].update(date="2026-12-01", last=50.0)
            p.first_values(items)
            self.assertEqual((items["us_nfp"]["first"]["2026-11-01"], items["us_nfp"]["first"]["2026-12-01"]), (-6.0, 50.0))

    def test_butun_kaynaklar_kapaliyken_sayfa_bozulmaz(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(p, "OUT", Path(d) / "a/piyasa.js"), mock.patch.object(p, "STATE", Path(d) / "b/piyasa.json"), \
                mock.patch.object(p.takvim, "CACHE", Path(d) / "c/takvim.json"), mock.patch.object(p.beklenti, "CACHE", Path(d) / "c/beklenti.json"), \
                mock.patch.object(k, "get", side_effect=OSError("ağ yok")), mock.patch.object(p, "load_old", return_value={"indices": [{"name": "ABD", "rows": []}], "times": {}}), \
                mock.patch.dict("os.environ", {"EVDS_API_KEY": "x"}), mock.patch("builtins.print"):
            p.main()
            data = json.loads(p.OUT.read_text("utf-8")[len(p.PREFIX):].rstrip().rstrip(";"))
        self.assertIn("TCMB EVDS", data["failed"])
        self.assertEqual(data["macro"], [])
        self.assertIn("updated", data)
        self.assertEqual((len(data["takvim"]["failed"]), len(data["takvim"]["banks"])), (6, 14))  # elle yazılan tarihler kalır
        self.assertFalse(data.get("beklenti"))
        self.assertIn("us_cpi", {e["k"] for e in data["takvim"]["events"]})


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

    def yahoo(self, days, price, traded, previous=None):
        at = lambda d: int(datetime(2026, 12, d, 6, 30, tzinfo=timezone.utc).timestamp())
        meta = {"gmtoffset": 10800, "regularMarketPrice": price, "regularMarketTime": at(traded), "chartPreviousClose": previous}
        chart = {"chart": {"result": [{"meta": meta, "timestamp": [at(d) for d, _ in days], "indicators": {"quote": [{"close": [v for _, v in days]}]}}]}}
        with mock.patch.object(k, "get", return_value=json.dumps(chart)):
            return [(d.day, v) for d, v in k.yahoo("X")]

    def test_yahoo_bos_kapanisi_son_fiyatla_tamamlanir(self):
        self.assertEqual(self.yahoo([(24, 10.0), (25, 11.0), (28, None)], 12.0, 28), [(24, 10.0), (25, 11.0), (28, 12.0)])
        self.assertEqual(self.yahoo([(23, 9.0), (24, 10.0), (25, None), (28, None)], 12.0, 28, 11.0), [(23, 9.0), (24, 10.0), (25, 11.0), (28, 12.0)])
        self.assertEqual(self.yahoo([(24, 10.0), (25, 11.0)], 11.0, 25), [(24, 10.0), (25, 11.0)])
        self.assertEqual(self.yahoo([(28, 12.0)], 12.0, 28, 11.0), [(25, 11.0), (28, 12.0)])

    def test_son_islemin_saati(self):
        now = int(datetime(2026, 12, 29, 20, 57, tzinfo=timezone.utc).timestamp())
        def ask(traded, start, end):
            meta = {"gmtoffset": -18000, "regularMarketPrice": 5.0, "regularMarketTime": traded, "currentTradingPeriod": {"regular": {"start": start, "end": end}}}
            chart = {"chart": {"result": [{"meta": meta, "timestamp": [now - 86400, traded], "indicators": {"quote": [{"close": [4.0, 5.0]}]}}]}}
            with mock.patch.object(k, "get", return_value=json.dumps(chart)), mock.patch.object(k.time, "time", return_value=now):
                s = k.yahoo("X")
            return p.quoted(p.row("X", "X", s), "X", True)
        r = ask(now - 60, now - 20000, now + 240)
        self.assertEqual((r["date"], r["at"], r["end"]), ("2026-12-29", "2026-12-29T23:56", "2026-12-30T00:01"))
        self.assertNotIn("end", ask(now - 60, now - 20000, now - 30))  # kapanmış
        self.assertNotIn("end", ask(now - 9000, now - 20000, now + 240))  # yarım gün: işlem durmuş
        self.assertNotIn("at", p.quoted({"date": "2026-12-28"}, "X"))  # saat başka güne ait
        self.assertNotIn("at", p.quoted({"date": "2026-12-28"}, "Y"))

    def test_gunluk_belirlenen_fiyatin_saati(self):
        at = lambda d, *zone: p.fixing({"date": d}, *zone)["at"]
        self.assertEqual([at("2026-12-29", "14:10", "CET"), at("2026-07-29", "14:10", "CET")], ["2026-12-29T16:10", "2026-07-29T15:10"])
        self.assertEqual([at("2026-12-29", "15:30", "ET"), at("2026-07-29", "15:30", "ET")], ["2026-12-29T23:30", "2026-07-29T22:30"])

    def test_reddeden_site_zorlanmaz(self):
        with mock.patch.object(k.urllib.request, "urlopen", side_effect=urllib.error.HTTPError("u", 403, "x", {}, None)) as ask:
            self.assertRaises(urllib.error.HTTPError, k.get, "https://x.test")
            self.assertEqual(ask.call_count, 1)


def bulletin(value, name="Türkiye 5 Yıllık CDS", lines=None, skew=0, last=date(2026, 12, 25)):
    """Bültenin küçük bir benzeri: adlar harf numarasıyla, sayılar düz metinle yazılır. lines: grafikteki iki çizginin değerleri, last: son günü."""
    names = ("Türkiye 5 Yıl Vadeli CDS (bp)", "CDX EM 5 Yıl Vadeli CDS (bp, sağ eksen)")
    codes = {c: i + 1 for i, c in enumerate(sorted(set("".join(names) + name)))}
    chars = "".join(f"<{i:04X}> <{ord(c):04X}>\n" for c, i in codes.items())
    write = lambda s: "".join(f"{codes[c]:04X}" for c in s)
    put = lambda items: "".join(f"BT /F{f} 9 Tf 1 0 0 1 {x} {y} Tm 0 g -0.3 Tc[{s}] TJ ET\n" for f, x, y, s in items)
    label = write(name)
    draw = [put(((1, 25, 95.4, f"<{label[:8]}>-7<{label[8:]}>"), (3, 690, 95.4, "(-3)"), (3, 441, 95.4, value), (3, 441, 52.6, "(5)9(,)5(03)")))]
    if lines:  # sol eksen 180-320, sağ eksen 100-240; bir gün 2 birim
        n = len(lines[0])
        days = [last]
        while len(days) < n:
            days.append(bulten.close_day(days[-1]))
        xs = [100 + 2 * (d - days[-1]).days + (skew if i == n // 2 else 0) for i, d in enumerate(reversed(days))]
        chart = f"97 55 m\n{xs[-1] + 2} 55 l\nS\n"
        for values, low in zip(lines, (180, 100)):
            chart += "q 5 w RG\n" + "".join(f"{x} {55 + (v - low) * 3} {'l' if i else 'm'}\n" for i, (x, v) in enumerate(zip(xs, values))) + "S Q\n"
        axis = [(3, x, 46 + 60 * i, f"({low + 20 * i})") for x, low in ((28, 180), (986, 100)) for i in range(8)]
        draw.append(chart + put(axis + [(1, 100, 556, f"<{write(names[0])}>"), (1, 494, 556, f"<{write(names[1])}>")]))
    out = b"%PDF-1.7\n"
    form = "/Type/XObject/Subtype/Form/Resources<</Font<</F1 5 0 R/F3 7 0 R>>>>/Filter/FlateDecode"
    for n, head, data in ((5, "/Type/Font/Subtype/Type0/ToUnicode 6 0 R", None), (6, "/Filter/FlateDecode", f"1 beginbfchar\n{chars}endbfchar"),
                          *((9 + i, form, d) for i, d in enumerate(draw))):
        out += f"{n} 0 obj\n<<{head}>>\n".encode() + (b"stream\r\n" + zlib.compress(data.encode()) + b"\nendstream\n" if data else b"") + b"endobj\n"
    return out


class Cds(unittest.TestCase):
    LINES = [[200 + i / 2 for i in range(160)] + [281], [120 + i / 4 for i in range(160)] + [173]]

    def test_tablodan_okunur(self):
        self.assertEqual(bulten.cds_in(bulletin("(28)9(1)")), 281)
        self.assertEqual(bulten.cds_in(bulletin("(1.024)")), 1024)

    def test_satir_yoksa_ya_da_deger_sacmaysa_uydurulmaz(self):
        for raw in (b"%PDF-1.7", b"<html>", bulletin("(281)", "Türkiye 2 Yıllık"), bulletin("(3)"), bulletin("(-)")):
            self.assertRaises(ValueError, bulten.cds_in, raw)

    def test_grafikten_iki_seri_okunur(self):
        turkey, em = bulten.history_in(bulletin("(281)", lines=self.LINES), date(2026, 12, 25))
        self.assertEqual((turkey[-1], em[-1]), ((date(2026, 12, 25), 281.0), (date(2026, 12, 25), 173.0)))
        self.assertEqual((turkey[-2][0], turkey[0][1], em[0][1], len(em)), (date(2026, 12, 24), 200.0, 120.0, 161))
        self.assertTrue(all(d.weekday() < 5 for d, _ in turkey))

    def test_grafik_degismisse_tahmin_edilmez(self):
        for raw in (bulletin("(281)"), bulletin("(281)", lines=self.LINES, skew=6), bulletin("(281)", lines=[self.LINES[0], self.LINES[1][:-5]])):
            self.assertRaises(ValueError, bulten.history_in, raw, date(2026, 12, 25))

    def test_adres_ve_kapanis_gunu(self):
        self.assertTrue(bulten.address(date(2026, 8, 3)).endswith("/2026/agustos/Gunluk-Bulten-03-08-2026.pdf"))
        self.assertEqual(bulten.close_day(date(2026, 12, 28)), date(2026, 12, 25))
        self.assertEqual(bulten.close_day(date(2026, 12, 24)), date(2026, 12, 23))

    def run_cds(self, old, get):
        with mock.patch.object(p, "old", old), mock.patch.object(k, "get", side_effect=get) as ask, mock.patch("builtins.print"):
            return p.cds(), ask.call_count

    def test_yayimlanmis_son_bulten_bir_kez_indirilir(self):
        today = datetime.now(timezone(timedelta(hours=3))).date()
        days = [d for d in (today - timedelta(days=i) for i in range(12)) if d.weekday() < 5]
        last = bulten.close_day(days[1])

        def get(url, **kw):
            if url == bulten.address(days[0]):
                raise urllib.error.HTTPError("u", 404, "yok", {}, None)
            return bulletin("(281)", lines=self.LINES, last=last)
        r, asked = self.run_cds({}, get)
        self.assertEqual((r["last"], r["date"], r["em"]["last"], r["em"]["date"], r["rank"], asked), (281, last.isoformat(), 173.0, last.isoformat(), 100, 2))
        self.assertEqual(len(p.unpacked(r)), 161)
        self.assertEqual(self.run_cds({"TRCDS": r}, get), (r, 1))  # bugünkü henüz yok, eldeki en yenisi
        # grafik okunamazsa tablodaki değer geçmişe eklenir, EM çizgisi kalır
        got, _ = self.run_cds({"TRCDS": {**r, "date": "2026-01-01"}}, lambda url, **kw: bulletin("(300)"))
        self.assertEqual((got["last"], got["em"]), (300, r["em"]))

        def refuse(url, **kw):
            raise urllib.error.HTTPError("u", 403, "x", {}, None)
        self.assertRaises(urllib.error.HTTPError, self.run_cds, {}, refuse)


class Bayrak(unittest.TestCase):
    def test_her_ulkenin_bayragi_var(self):
        site = Path(__file__).parent / "site"
        for c in p.COUNTRIES:
            self.assertTrue((site / "bayrak" / ("eu" if c == "XM" else c.lower())).with_suffix(".svg").is_file(), c)
        # Takvim ve Veriler bayrağı ülke adından bulur
        ids = json.loads(re.search(r"const AREA_IDS = (\{.*?\});", (site / "veri.js").read_text(encoding="utf-8"))[1])
        self.assertLessEqual({k["area"] for k in takvim.KINDS.values()} | {e[1] for e in p.ELSEWHERE.values()}, set(ids))
        self.assertLessEqual(set(ids.values()), set(p.COUNTRIES))


class EuroFaizi(unittest.TestCase):
    def test_euro_ulkelerinin_faizi_ecbden_gelir(self):
        def c(id, rate, cpi=None):
            return {"id": id, "rate": {"last": rate, "date": "2026-09-16"}, **({"cpi": {"last": cpi, "date": "2026-11-01"}} if cpi else {})}
        ecb = {"last": 2.75, "date": "2026-12-23", "prev": 2.5, "checked": "2026-12-29", "t": [1], "v": [2.75]}
        got = [c("DE", 2.5, 2.61), c("XM", 2.5, 3.7), c("FR", 2.5), c("PL", 3.75, 3.25)]
        p.freshen(got, {"ea_rate": ecb})
        self.assertEqual([x["rate"]["last"] for x in got], [2.75, 2.75, 2.75, 3.75])
        self.assertEqual([x["real"] for x in got], [0.1, -1.0, None, 0.5])  # reel faiz taze faizle hesaplanır (2,75 - 3,7 = -0,95)

    def test_kure_ulkeleri_tabloda_yer_almaz(self):
        self.assertFalse(set(p.GLOBE) & set(p.COUNTRIES))
        self.assertIn("filter(c => !c.globe)", (Path(__file__).parent / "site" / "veri.js").read_text(encoding="utf-8"))


class Dunya(unittest.TestCase):
    """Dünya teması: küredeki borsalar ve sayfanın yayın ayarı."""
    site = Path(__file__).parent / "site"

    def test_kuredeki_her_borsanin_verisi_ve_bayragi_var(self):
        block = re.search(r"const CITIES = \[(.*?)\];", (self.site / "borsa.js").read_text(encoding="utf-8"), re.S)[1]
        cities = re.findall(r'\["([A-Z]{2})", "([^"]+)", (-?[\d.]+), (-?[\d.]+), ([^\]]+)\]', block)
        self.assertEqual(len(cities), 19)
        known = {i for items in p.INDICES.values() for i, _ in items}
        names = {**p.COUNTRIES, **p.GLOBE}
        for area, name, lat, lon, ids in cities:
            self.assertEqual(name, names[area][1])  # özet penceresi ülke verisini bu listeden bulur
            self.assertTrue((self.site / "bayrak" / f"{area.lower()}.svg").is_file(), area)
            self.assertTrue(abs(float(lat)) < 66 and abs(float(lon)) <= 180, area)
            self.assertLessEqual(set(re.findall(r'"([^"]+)"', ids)), known, area)

    def test_kuredeki_her_ulkenin_dolar_kuru_var(self):
        js = (self.site / "borsa.js").read_text(encoding="utf-8")
        money = dict(re.findall(r'([A-Z]{2}): "([A-Z]{3})"', re.search(r"const MONEY = \{(.*?)\};", js)[1]))
        areas = set(re.findall(r'\["([A-Z]{2})", "', re.search(r"const CITIES = \[(.*?)\];", js, re.S)[1]))
        self.assertEqual(areas - set(money), {"US"})  # ABD'nin parası dolar
        self.assertLessEqual(set(money.values()), {*p.DM, *p.EM, *p.MANAGED})

    def test_kurenin_goruntuleri_sitede(self):
        for name in re.findall(r'"(doku/[^"]+)"', (self.site / "dunya.js").read_text(encoding="utf-8")):
            self.assertTrue((self.site / name).is_file(), name)

    def test_her_dosyaya_surum_numarasi_eklenir(self):
        page = (self.site / "index.html").read_text(encoding="utf-8")
        files = re.findall(r'"((?:style\.css|[a-z]+\.js))"', page)
        for name in files:
            self.assertTrue((self.site / name).is_file(), name)
        flow = (self.site.parent / ".github" / "workflows" / "guncelle.yml").read_text(encoding="utf-8")
        self.assertIn(f'site/index.html)" = {len(files)}\n', flow)

    def test_acilista_sade_tema(self):
        page = (self.site / "index.html").read_text(encoding="utf-8")
        self.assertIn('localStorage.getItem("tema") === "dunya"', page)
        self.assertNotIn("<html lang=\"tr\" data-tema", page)


if __name__ == "__main__":
    unittest.main()
