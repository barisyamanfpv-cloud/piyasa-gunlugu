"""Çalıştırma: python -m unittest"""
import io
import json
import tempfile
import unittest
import urllib.error
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

import beklenti as b

TODAY = date(2026, 12, 29)


def pages(table):
    """Adresin içinde geçen parçaya göre sayfa verir; bilinmeyen adres 404'tür."""
    def fetch(url):
        for part, page in table.items():
            if part in url:
                return page
        raise urllib.error.HTTPError(url, 404, "yok", {}, None)
    return mock.patch.object(b, "fetch", side_effect=fetch)


@mock.patch("builtins.print")
class Beklenti(unittest.TestCase):
    def test_en_olasi_karar(self, _):
        for bp, want in ((21, (25, 84)), (2.3, (0, 91)), (-9, (0, 64)), (-20, (-25, 80)), (30, (25, 80)), (45, (50, 80)), (0, (0, 100)), (-25, (-25, 100))):
            self.assertEqual(tuple(b.likely(bp).values()), want, bp)

    def test_toplanti_oncesi_ve_sonrasi(self, _):
        self.assertEqual(b.ahead("US", TODAY), (date(2027, 1, 27), None))
        self.assertEqual(b.ahead("US", date(2027, 1, 27))[0], date(2027, 1, 27))
        self.assertEqual(b.ahead("US", date(2027, 1, 28)), (date(2027, 3, 17), date(2027, 1, 27)))
        # Sonraki ay toplantısızsa onun ortalaması, değilse toplantı ayının ortalaması ayrıştırılır.
        self.assertEqual(b.after(date(2027, 1, 27), 4, lambda y, m: {(2027, 2): 4.25}[y, m], "US"), 4.25)
        self.assertAlmostEqual(b.after(date(2027, 3, 17), 4, lambda y, m: {(2027, 3): (17 * 4 + 14 * 4.25) / 31}[y, m], "US"), 4.25)
        self.assertRaises(ValueError, b.after, date(2027, 10, 27), 4, lambda y, m: 4, "US")

    def test_fed(self, _):
        with mock.patch.object(b.k, "fred", return_value={"DFF": [(date(2026, 12, 25), 4.14)]}), mock.patch.object(b.k, "yahoo", return_value=[(TODAY, 95.65)]) as yahoo:
            self.assertEqual(b.fed(TODAY, {}), {"on": "2026-12-29", "d": "2027-01-27", "bp": 25, "p": 84})
            self.assertEqual(yahoo.call_args[0][0], "ZQG27.CBT")
        with mock.patch.object(b.k, "fred", return_value={"DFF": [(date(2027, 1, 27), 4.14)]}):  # yeni faiz henüz gecelik orana yansımadı
            self.assertRaises(ValueError, b.fed, date(2027, 1, 28), {})

    def test_kanada(self, _):
        row = lambda month, code, price: f"<td>{month} ({code})</td><td>{price}</td><td>{100 - price:.3f}%</td>"
        with pages({"m-x.ca": row("December 2026", "COAZ26", 97.285) + row("January 2027", "COAF27", 97.225) + row("February 2027", "COAG27", 97.205)}):
            r = b.canada(TODAY, {})  # aralıkta da toplantı vardı; o ayın ortalaması kullanılmaz
        self.assertEqual((r["d"], r["bp"], r["p"], r["before"]), ("2027-01-27", 0, 91, 2.772))
        with pages({"m-x.ca": row("February 2027", "COAG27", 97.25) + row("March 2027", "COAH27", 97.02)}):
            r = b.canada(date(2027, 2, 10), {})
        self.assertEqual((r["d"], r["bp"], r["before"]), ("2027-03-03", 25, 2.75))
        with pages({"m-x.ca": row("March 2027", "COAH27", 97.02)}):
            self.assertEqual(b.canada(date(2027, 3, 2), r)["bp"], 25)
            self.assertRaises(ValueError, b.canada, date(2027, 3, 2), {})

    def test_avustralya(self, _):
        page = lambda p: json.dumps({"Nxt_RBA_Mtng_Dt": "2027-02-09", "Crnt_Stlmnt_Dt": "2026-12-24", "Mkt_Exptn_Rate": p, "Ftre_Cash_Rate_Change": -0.25})
        for p, want in ((9, (0, 91)), (70, (-25, 70))):
            with pages({"asx": page(p)}):
                r = b.australia(TODAY, {})
            self.assertEqual((r["d"], r["on"], r["bp"], r["p"]), ("2027-02-09", "2026-12-24", *want))

    def test_japonya(self, _):
        self.assertEqual(b.quarterly(2026, 12), (date(2026, 12, 16), date(2027, 3, 17)))
        self.assertEqual([b.effective(d) for d in b.MEETINGS["JP"][:3]], [date(2027, 1, 25), date(2027, 3, 19), date(2027, 4, 30)])  # 29 Nisan tatil
        row = lambda month, price: f"1,FUT_TOA3M_270316,,{month},,{price},,\r\n"
        table = {"index.html": '<a href="/x/rb_e20261229.csv">', "rb_e": row(202612, 98.5225) + row(202703, 98.315) + row(202706, 98.145) + row(202712, 98.03)}
        with pages(table), mock.patch.object(b, "overnight", side_effect=lambda d: 1.228 if d < date(2026, 12, 21) else 1.477) as tona:
            r = b.japan(TODAY, {})
            self.assertEqual((r["on"], r["d"], r["bp"], r["p"], min(r["tona"]), max(r["tona"])), ("2026-12-29", "2027-01-22", 0, 92, "2026-12-16", "2026-12-28"))
            tona.reset_mock()
            b.japan(date(2026, 12, 30), r)
            self.assertEqual([c[0][0] for c in tona.call_args_list], [TODAY])  # okunan günler yeniden sorulmaz
            self.assertRaises(ValueError, b.japan, date(2027, 1, 25), r)  # yeni faiz henüz gecelik orana yansımadı
            r = b.japan(date(2027, 1, 26), r)  # mart vadelisine nisan toplantısı da düşer: olasılık verilmez
            self.assertEqual((r["d"], r["bp"], r["about"], "p" in r), ("2027-03-18", 21, 1, False))
            r = b.japan(date(2027, 3, 23), r)
            self.assertEqual((r["d"], r["bp"], "about" in r), ("2027-04-28", 50, False))
            self.assertIn("about", b.japan(date(2027, 11, 2), {}))  # aralık vadelisine takvimi bilinmeyen 2028 toplantısı düşer

    def test_japonya_gecelik_faiz_dosyasi(self, _):
        for x in ("", "x:"):
            file = io.BytesIO()
            with zipfile.ZipFile(file, "w") as z:
                z.writestr("xl/worksheets/sheet1.xml", '<c r="A1" s="1" t="s"><v>5</v></c><c r="B1" s="0" /><c r="C5" s="2"><v>1.477</v></c><c r="C6" s="2"><v>1.479</v></c>'.replace("<c", "<" + x + "c").replace("</c", "</" + x + "c").replace("<v", "<" + x + "v").replace("</v", "</" + x + "v"))
            with mock.patch.object(b.k, "get", return_value=file.getvalue()) as get:
                self.assertEqual(b.overnight(date(2026, 12, 28)), 1.477)
            self.assertIn("/2026/md20261228.xlsx", get.call_args[0][0])
        for code, check in ((404, lambda: self.assertIsNone(b.overnight(TODAY))), (503, lambda: self.assertRaises(urllib.error.HTTPError, b.overnight, TODAY))):
            with mock.patch.object(b.k, "get", side_effect=urllib.error.HTTPError("", code, "", {}, None)):
                check()

    def test_tcmb_anketinde_ilk_toplanti(self, _):
        def survey(day):
            return mock.patch.object(b.k, "evds", side_effect=lambda codes, *_: {c: [(day, v)] for c, v in zip(codes, (36.0, 35.5, 34.8))})
        for day, first in ((date(2026, 12, 1), "2026-12-10"), (date(2027, 1, 1), "2027-01-21"), (date(2027, 2, 1), "2027-03-18")):
            with survey(day):
                self.assertEqual(b.turkey(TODAY, {})["path"][0], [first, 36.0])

    def test_ecb(self, _):
        csv = ("measure,item,frequency,time_stamp,vintage_date,value\nMEDIAN,DFR,GC,31/12/2026 00:00,01/12/2026 00:00,2.75\nMEDIAN,DFR,GC,28/02/2027 00:00,01/12/2026 00:00,2.75\n"
               "MEDIAN,DFR,GC,31/03/2027 00:00,01/12/2026 00:00,3\nMEDIAN,DFR,Q,31/03/2027 00:00,01/12/2026 00:00,9\nP25,DFR,GC,31/03/2027 00:00,01/12/2026 00:00,9\n")
        with pages({"index.en": '"ecb.smar261030_october.en.pdf" "ecb.smar261218_december.pdf?x"', "ecb.smar261218_december.en.csv": csv,
                    "round_dates": "29/10/2026,12/10/2026,14/10/2026,30/10/2026\r\n17/12/2026,30/11/2026,02/12/2026,18/12/2026\r\n", "all-releases": "<td>04-Feb-27</td> <td>18-Jan-27</td> <td>20-Jan-27</td>"}):
            self.assertEqual(b.ecb(TODAY, {}), {"month": "2026-12-01", "on": "2026-12-02", "path": [["2027-02-04", 2.75], ["2027-03-18", 3.0]]})
        self.assertEqual(b.numeric("9-Sep-27"), date(2027, 9, 9))

    def test_ingiltere_son_yayimlanan_ay(self, _):
        page = ("The survey was open from 2–4 December 2026 with responses. most likely expectation for Bank Rate after the following MPC meetings? 17 December 2026 MPC 4.00 4.25 4.25 87 "
                "4 February 2027 MPC 4.25 4.25 4.25 87 18 March 2027 MPC 4.25 4.50 4.50 87 Other table 4 February 2027 MPC 1.00 1.00 1.00 87")
        with pages({"december-2026": page}):
            self.assertEqual(b.england(date(2027, 2, 3), {}), {"on": "2026-12-04", "path": [["2027-02-04", 4.25], ["2027-03-18", 4.5]]})
        with pages({}):
            self.assertRaises(ValueError, b.england, TODAY, {})

    def test_brezilya(self, _):
        rows = [{"Data": d, "Reuniao": r, "Mediana": v} for d, r, v in (("2026-12-24", "R1/2027", 13.75), ("2026-12-24", "R2/2027", 13.5), ("2026-12-24", "R1/2028", 9), ("2026-12-23", "R3/2027", 9))]
        with pages({"olinda": json.dumps({"value": rows})}):
            self.assertEqual(b.brazil(TODAY, {}), {"on": "2026-12-24", "path": [["2027-01-27", 13.75], ["2027-03-17", 13.5]]})

    def test_toplama(self, _):
        good, now = mock.Mock(return_value={"on": "2026-12-29", "d": "2027-01-27", "bp": 0, "p": 91, "before": 2.7}), lambda *a: datetime(*a, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(b, "CACHE", Path(d) / "b.json"), mock.patch.object(b, "SOURCES", {"CA": (good, "Kaynak", 7)}), mock.patch.object(b, "DATA", {"Yok": mock.Mock(side_effect=OSError)}):
            self.assertEqual(b.collect(now(2026, 12, 29, 12)), {"CA": {"on": "2026-12-29", "d": "2027-01-27", "bp": 0, "p": 91, "source": "Kaynak"}})
            b.collect(now(2026, 12, 29, 14))
            self.assertEqual(good.call_count, 1)  # birkaç saatte bir okunur
            good.side_effect = OSError
            self.assertIn("CA", b.collect(now(2026, 12, 30, 12)))   # açılmayan kaynağın eski değeri kalır
            self.assertEqual(good.call_count, 2)
            self.assertEqual(b.collect(now(2027, 1, 10, 12)), {})   # ama eskiyince gösterilmez

    def test_karardan_sonra_beklenti_kalir(self, _):
        now = lambda *a: datetime(*a, tzinfo=timezone.utc)
        fed = mock.Mock(return_value={"on": "2027-01-26", "d": "2027-01-27", "bp": 25, "p": 84, "before": 4.1})
        survey = mock.Mock(return_value={"on": "2027-01-15", "path": [["2027-01-27", 13.75], ["2027-03-17", 13.5]]})
        with tempfile.TemporaryDirectory() as d, mock.patch.object(b, "CACHE", Path(d) / "b.json"), mock.patch.object(b, "SOURCES", {"US": (fed, "F", 7), "BR": (survey, "B", 21)}), \
                mock.patch.object(b, "DATA", {"Yok": mock.Mock(side_effect=OSError)}):
            self.assertNotIn("past", b.collect(now(2027, 1, 26, 12))["US"])
            fed.return_value = {"on": "2027-01-27", "d": "2027-01-27", "bp": 25, "p": 100}  # karar günü okunan fiyat kararı içerir
            self.assertEqual(b.collect(now(2027, 1, 27, 20))["US"]["past"], {"2027-01-27": {"d": "2027-01-27", "bp": 25, "p": 84}})
            fed.return_value, survey.return_value = {"on": "2027-01-28", "d": "2027-03-17", "bp": 0, "p": 70}, {"on": "2027-01-28", "path": [["2027-03-17", 13.5]]}
            got = b.collect(now(2027, 1, 28, 12))
        self.assertEqual((got["US"]["d"], list(got["US"]["past"])), ("2027-03-17", ["2027-01-27"]))
        self.assertEqual(got["BR"]["past"], {"2027-01-27": {"path": [["2027-01-27", 13.75]], "on": "2027-01-15"}})

    def test_tufe_beklentisi(self, _):
        months = [b.month(date(2026, 12, 1), i) for i in range(1, 15)]  # Kasım 2026 ve öncesi
        index = {m: 130.0 if m == date(2026, 11, 1) else 100.0 for m in months}
        def evds(more, on, values):
            return mock.patch.object(b.k, "evds", side_effect=lambda codes, *_: {**{c: [(on, v)] for c, v in zip(codes, values)}, codes[-1]: sorted({**index, **more}.items())})
        with evds({}, date(2026, 12, 1), (0.79, 3.85, 2.5, 29.93)):
            r = b.prices(TODAY)
        self.assertEqual([x["v"] for x in r["tr_cpi_m"].values()], [0.79, 3.85, 2.5])
        self.assertEqual(r["tr_cpi"][date(2026, 12, 1)], {"v": 29.93, "survey": "2026-12-01"})  # aralıkta anketin yıl sonu beklentisi
        self.assertAlmostEqual(r["tr_cpi"][date(2027, 1, 1)]["v"], (1.3 * 1.0079 * 1.0385 - 1) * 100)
        with evds({date(2026, 12, 1): 132, date(2027, 1, 1): 140}, date(2027, 1, 1), (4, 2, 2, 24)):  # açıklanan ayın beklentisi, açıklanan değerle değişmez
            r = b.prices(date(2027, 2, 5))
        self.assertAlmostEqual(r["tr_cpi"][date(2027, 1, 1)]["v"], (1.32 * 1.04 - 1) * 100)
        self.assertAlmostEqual(r["tr_cpi"][date(2027, 2, 1)]["v"], (1.40 * 1.02 - 1) * 100)

    def test_abd_modelleri(self, _):
        table = lambda caption, *rows: (f"<table><caption>Inflation, {caption} percent change</caption><tr>" + "".join(f'<th scope="col">{x}</th>' for x in ("Month", "CPI", "Core CPI", "PCE", "Core PCE", "Updated")) + "</tr>"
                                        + "".join("<tr>" + "".join(f"<td>{x}</td>" for x in r) + "</tr>" for r in rows) + '<tr> <td colspan="6">Note</td></tr></table>')
        page = table("month-over-month", ("January 2027", "0.2", "0.25", "0.1", "0.2", "1/14"), ("December 2026", "", "", "0.15", "0.28", "1/14")) + table("year-over-year", ("January 2027", "3.1", "2.8", "3.2", "3.3", "1/14"), ("December 2026", "", "", "3.57", "3.38", "1/14"))
        with pages({"clevelandfed": page}):
            r = b.nowcast(TODAY)
        dec, jan = date(2026, 12, 1), date(2027, 1, 1)
        self.assertEqual(r["us_cpi"][date(2026, 11, 1)], {"v": 3.73})  # geçmiş ayların son tahmini
        self.assertEqual({i: {m: v for m, v in x.items() if m >= dec} for i, x in r.items()}, {"us_core_m": {jan: {"v": 0.25}}, "us_cpi": {jan: {"v": 3.1}}, "us_core": {jan: {"v": 2.8}}, "us_pce": {jan: {"v": 3.3}, dec: {"v": 3.38}}})
        with pages({"clevelandfed": page.replace("Core PCE", "Services")}):
            self.assertRaises(ValueError, b.nowcast, TODAY)  # sütunlar değişirse yanlış değer yazılmaz
        with mock.patch.object(b.k, "fred", return_value={"GDPNOW": [(date(2026, 4, 1), 1.5), (date(2026, 7, 1), 3.3), (date(2026, 10, 1), 0.7758)]}):
            self.assertEqual(b.growth(TODAY), {"us_gdp": {date(2026, 7, 1): {"v": 3.3}, date(2026, 10, 1): {"v": 0.7758}}})

    def test_aciklanan_verinin_beklentisi_kalir(self, _):
        dec, jan, source = date(2026, 12, 1), date(2027, 1, 1), mock.Mock(return_value={"us_cpi": {date(2026, 12, 1): {"v": 3.4041}}})
        now = lambda *a: datetime(*a, tzinfo=timezone.utc)
        with mock.patch.object(b, "DATA", {"Model": source}):
            cache, _shown = b.figures({}, now(2027, 1, 12, 6), date(2027, 1, 12))
            b.figures(cache, now(2027, 1, 12, 9), date(2027, 1, 12))
            self.assertEqual(source.call_count, 1)
            source.return_value = {"us_cpi": {jan: {"v": 3.1}}}
            cache, shown = b.figures(cache, now(2027, 1, 14, 6), date(2027, 1, 14))
            self.assertEqual(shown, {"us_cpi": {dec.isoformat(): {"v": 3.404, "on": "2027-01-12", "source": "Model"}, jan.isoformat(): {"v": 3.1, "on": "2027-01-14", "source": "Model"}}})
            source.side_effect = OSError
            self.assertEqual(b.figures(cache, now(2027, 1, 15, 6), date(2027, 1, 15))[1], shown)  # okunamazsa eskisi, son görüldüğü günle kalır


if __name__ == "__main__":
    unittest.main()
