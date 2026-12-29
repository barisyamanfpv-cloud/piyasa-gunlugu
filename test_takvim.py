"""Çalıştırma: python -m unittest"""
import json
import re
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

import takvim as t

TODAY = date(2026, 12, 29)
SITE = Path(t.__file__).parent / "site"


def listed(name, when, period, who="TÜİK"):
    return {"SorumluKisaAd": who, "Adi": name, "GTarih": when, "Donemi": period, "Link": ""}


@mock.patch("builtins.print")
class Takvim(unittest.TestCase):
    def test_saatler_turkiye_saatine_cevrilir(self, _):
        for d, clock, zone, want in ((date(2027, 1, 27), "14:00", "ET", "22:00"), (date(2027, 3, 17), "14:00", "ET", "21:00"), (date(2027, 11, 17), "14:00", "ET", "22:00"),
                                     (date(2027, 2, 4), "14:15", "CET", "16:15"), (date(2027, 4, 29), "14:15", "CET", "15:15"), (date(2027, 6, 17), "12:00", "UK", "14:00"),
                                     (date(2027, 2, 9), "14:30", "SYD", "06:30"), (date(2027, 6, 22), "14:30", "SYD", "07:30"), (date(2027, 2, 11), "13:00", "MX", "22:00")):
            self.assertEqual(t.local(d, clock, zone), (d, want), (d, zone))
        self.assertEqual((t.sunday(2027, 3, 2), t.sunday(2027, 11, 1), t.sunday(2027, 3, -1), t.sunday(2027, 10, -1), t.sunday(2027, 12, -1)),
                         (date(2027, 3, 14), date(2027, 11, 7), date(2027, 3, 28), date(2027, 10, 31), date(2027, 12, 26)))

    def test_donemler(self, _):
        self.assertEqual((t.month(date(2027, 1, 13), 1), t.month(date(2027, 1, 7), 2)), (date(2026, 12, 1), date(2026, 11, 1)))
        self.assertEqual([t.quarter(d) for d in (date(2027, 1, 28), date(2027, 3, 31), date(2027, 4, 29))], [date(2026, 10, 1), date(2026, 10, 1), date(2027, 1, 1)])
        self.assertEqual((t.week(date(2026, 12, 31), 3), t.week(date(2027, 11, 24), 2)), (date(2026, 12, 25), date(2027, 11, 20)))

    def test_merkez_bankalari(self, _):
        for b in t.BANKS:
            days = t.days(b[4])
            self.assertEqual(days, sorted(set(days)), b[1])
            self.assertTrue(all(d.weekday() < 5 for d in days), b[1])
        got = {b["id"]: b for b in t.banks()}
        self.assertEqual((len(got), got["TR"]["days"][2], got["US"]["days"][-1], got["BR"]["days"][2]), (14, ["2027-01-21", "14:00"], ["2027-11-17", "22:00"], ["2027-01-27", "gece"]))
        self.assertEqual((got["US"]["days"][:2], got["XM"]["days"][1], got["IN"]["days"][1]), ([["2026-10-28", "21:00"], ["2026-12-09", "22:00"]], ["2026-12-17", "16:15"], ["2026-12-04", "sabah"]))  # geçen yılın son kararları

    def test_turkiye_listesi(self, _):
        year = [listed("Tüketici Fiyat Endeksi (TÜFE)", "2026-12-03T10:00:00", "Kasım 2026"), listed("İşgücü İstatistikleri", "2026-12-30T10:00:00", "Kasım 2026"),
                listed("Haftalık Para ve Banka İstatistikleri", "2026-12-31T14:30:00", "52. Hafta 2026", "TCMB"), listed("Yoksulluk", "2026-12-30T10:00:00", "2026")]
        with mock.patch.object(t, "fetch", side_effect=lambda u: json.dumps(year if u.endswith("2026") else [])):
            out, more = t.turkey(TODAY)
        got = {(e["d"], e["k"]): e for e in out}
        self.assertTrue(more["waiting"])
        self.assertEqual(got["2026-12-30", "tr_jobless"]["p"], "2026-11-01")
        self.assertEqual((got["2027-01-04", "tr_cpi"]["p"], got["2027-01-08", "tr_ip"]["p"], got["2027-03-01", "tr_gdp"]["p"]), ("2026-12-01", "2026-11-01", "2026-10-01"))
        self.assertEqual(got["2026-12-31", "tr_week"]["p"], "2026-12-25")
        self.assertEqual(t.turkish_period("43. Hafta 2026", date(2026, 11, 2), "tr_week"), date(2026, 10, 23))  # tatil yüzünden pazartesiye kalan yayın
        # Resmî liste yayımlanınca elle yazılan tarihler ve tahminler kullanılmaz.
        new = [listed("Tüketici Fiyat Endeksi (TÜFE)", "2027-01-05T10:00:00", "Aralık 2026"), listed("Dönemsel Gayrisafi Yurt İçi Hasıla", "2027-03-02T10:00:00", "IV. Çeyrek: Ekim-Aralık, 2026"),
               listed("Haftalık Para ve Banka İstatistikleri", "2027-01-08T14:30:00", "1. Hafta 2027", "TCMB")]
        with mock.patch.object(t, "fetch", side_effect=lambda u: json.dumps(year if u.endswith("2026") else new)):
            out, more = t.turkey(TODAY)
        self.assertFalse(more["waiting"])
        self.assertEqual([(e["d"], e.get("p")) for e in out if e["k"] in ("tr_cpi", "tr_gdp") and e["d"] > "2026-12-29"], [("2027-01-05", "2026-12-01"), ("2027-03-02", "2026-10-01")])
        self.assertFalse(any(e.get("e") for e in out))
        with mock.patch.object(t, "fetch", side_effect=lambda u: json.dumps(new if u.endswith("2027") else [])):  # 2028 listesinin boş olması beklenir
            self.assertFalse(t.turkey(date(2027, 2, 1))[1]["waiting"])

    def test_tcmb_haftalik_beklenen_gunler(self, _):
        with mock.patch.object(t, "START", date(2026, 12, 28)):
            got = {e["p"]: e["d"] for e in t.weekly([{"d": "2026-12-31", "k": "tr_week", "p": "2026-12-25"}])}
        self.assertNotIn("2026-12-25", got)  # resmî listede olan hafta yinelenmez
        self.assertEqual((got["2027-01-01"], got["2027-07-09"], got["2027-08-27"]), ("2027-01-07", "2027-07-16", "2027-09-03"))
        self.assertEqual((got["2027-03-05"], got["2027-03-12"], got["2027-05-14"], got["2027-10-22"]), ("2027-03-17", "2027-03-18", "2027-05-25", "2027-11-01"))
        self.assertEqual((len(got), max(got.values())), (52, "2027-12-30"))
        # Kural geçmişte de tutuyor: 2026 tatilleri ve resmî yayın günleri.
        with mock.patch.multiple(t, YEAR=2026, START=date(2026, 1, 5), HOLIDAYS="19.3 20.3 23.4 1.5 19.5 26.5 27.5 28.5 29.5 15.7 28.10 29.10"):
            got = {e["p"]: e["d"] for e in t.weekly([])}
        self.assertEqual([got[p] for p in ("2026-03-13", "2026-04-17", "2026-05-15", "2026-05-22", "2026-05-29", "2026-07-10", "2026-10-23")],
                         ["2026-03-23", "2026-04-24", "2026-05-22", "2026-06-03", "2026-06-04", "2026-07-17", "2026-11-02"])

    def test_yabanci_takvimler(self, _):
        ics = "".join(f"BEGIN:VEVENT\r\nDTSTART;VALUE=DATE:{d}\r\nSUMMARY:{s}\r\nX-CATEGORY:{c}\r\nEND:VEVENT\r\n" for d, s, c in (
            ("20270106", "Flash estimate inflation euro area", "Data release\\,Euro indicators release"), ("20271029", "Flash estimate inflation euro area", "Euro indicators"),
            ("20270107", "Unemployment", "Euro indicators"), ("20270107", "Unemployment", "Statistics Explained"), ("20270430", "Preliminary flash estimate GDP - EU and euro area", "Euro indicators")))
        with mock.patch.object(t, "fetch", return_value=ics):
            self.assertEqual([(e["d"], e["t"], e["k"], e["p"]) for e in t.eurostat(TODAY)[0]], [("2027-01-06", "13:00", "ea_cpi", "2026-12-01"), ("2027-10-29", "12:00", "ea_cpi", "2027-10-01"),
                             ("2027-01-07", "13:00", "ea_jobless", "2026-11-01"), ("2027-04-30", "12:00", "ea_gdp", "2027-01-01")])
        dates = {"release_dates": ["2027-01-28T13:30:00+00:00", "2027-02-25T13:30:00+00:00"]}
        with mock.patch.object(t, "fetch", return_value=json.dumps({"Personal Income and Outlays": dates, "Gross Domestic Product": dates})):
            self.assertEqual([(e["d"], e["t"], e["k"], e["p"]) for e in t.bea(TODAY)[0]], [("2027-01-28", "16:30", "us_pce", "2026-12-01"), ("2027-02-25", "16:30", "us_pce", "2027-01-01"), ("2027-01-28", "16:30", "us_gdp", "2026-10-01")])
        with mock.patch.object(t, "fetch", return_value="<td>Advance Monthly Sales for Retail and Food Services</td> <td>July 16, 2027</td><td>8:30 AM</td><td>June 2027</td>"):
            self.assertEqual(t.census(TODAY)[0], [{"d": "2027-07-16", "t": "15:30", "k": "us_retail", "p": "2027-06-01"}])
        with mock.patch.object(t, "fetch", return_value="<p>January 2027 15-January-2027 Last Update: August 18, 2026"):
            self.assertEqual(t.fed(TODAY)[0], [{"d": "2027-01-15", "t": "17:15", "k": "us_ip", "p": "2026-12-01"}])

    def test_japonya_takvimi(self, _):
        row = lambda *c: "<tr>" + "".join(f"<td>{x}</td>" for x in c) + "</tr>"
        cpi = "<table>" + row("Survey month", "Date of release", "Survey month", "Date of release") + row("November", "December 18, 2026", "November", "November 27") + row("December", "January 22, 2027", "January, 2027", "January 29, 2027") + row("January, 2027", "February 19", "February", "February 26") + "</table>"
        gdp = "Oct.-Dec. 2026 (The First Preliminary) Monday, February 15, 2027 8:50AM (JST) Oct.-Dec. 2026 (The Second Preliminary) Tuesday, March 9, 2027 8:50AM (JST) Jan.-Mar. 2027 (The First Preliminary) No later than"
        with mock.patch.object(t, "fetch", side_effect=lambda u: cpi if "stat.go.jp" in u else gdp):
            self.assertEqual([(e["d"], e["t"], e["k"], e["p"]) for e in t.japan(TODAY)[0]], [("2026-12-18", "02:30", "jp_cpi", "2026-11-01"), ("2027-01-22", "02:30", "jp_cpi", "2026-12-01"),
                             ("2027-02-19", "02:30", "jp_cpi", "2027-01-01"), ("2027-02-15", "02:50", "jp_gdp", "2026-10-01")])

    def test_haftalik_basvurular_tatilde_one_alinir(self, _):
        got = {e["d"] for e in t.claims(TODAY)}
        self.assertTrue({"2026-10-01", "2026-11-25", "2026-12-23"} <= got)
        self.assertFalse({"2026-11-26", "2026-12-24"} & got)
        self.assertTrue({"2026-12-31", "2027-01-07", "2027-11-10", "2027-11-24"} <= got)
        self.assertFalse({"2027-11-11", "2027-11-25"} & got)

    def test_aksayan_kaynagin_eski_tarihleri_kalir(self, _):
        good = lambda today: ([t.event(date(2027, 1, 28), "16:30", "us_pce", date(2026, 12, 1))], {})
        now = datetime(2026, 12, 29, 12, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as d, mock.patch.object(t, "CACHE", Path(d) / "takvim.json"):
            with mock.patch.object(t, "SOURCES", {"BEA": good}):
                self.assertEqual(t.collect(now)["failed"], [])
            broken = mock.Mock(side_effect=OSError)
            with mock.patch.object(t, "SOURCES", {"BEA": broken}):
                self.assertEqual((t.collect(now)["failed"], broken.called), ([], False))  # aynı gün yeniden sorulmaz
                for day, stale in ((30, []), (6, ["BEA"])):
                    c = t.collect(datetime(2026 + (day == 6), 1 if day == 6 else 12, day, 12, tzinfo=timezone.utc))
                    self.assertEqual((c["failed"], c["stale"], any(e["k"] == "us_pce" for e in c["events"])), (["BEA"], stale, True))
            with mock.patch.object(t, "SOURCES", {"BEA": lambda today: ([t.event(date(2026, 12, 1), "16:30", "us_pce")], {})}):  # ileri tarihi olmayan liste bozuk sayılır
                self.assertEqual(t.collect(datetime(2027, 1, 8, tzinfo=timezone.utc))["failed"], ["BEA"])

    def test_onceki_iki_ay(self, _):
        source = mock.Mock(return_value=([t.event(date(2026, 10, 5), "10:00", "tr_cpi", date(2026, 9, 1)), t.event(date(2027, 3, 3), "10:00", "tr_cpi", date(2027, 2, 1))], {}))
        with tempfile.TemporaryDirectory() as d, mock.patch.object(t, "CACHE", Path(d) / "takvim.json"), mock.patch.object(t, "SOURCES", {"Kaynak": source}):
            t.CACHE.write_text(json.dumps({"Kaynak": {"day": "2026-12-29", "events": []}}), "utf-8")
            c = t.collect(datetime(2026, 12, 29, 12, tzinfo=timezone.utc))  # başlangıç günü değişince aynı gün de yeniden okunur
            self.assertEqual((c["from"], source.call_count), ("2026-10-01", 1))
            got = {(e["d"], e["k"]) for e in c["events"]}
            self.assertTrue({("2026-10-05", "tr_cpi"), ("2026-10-02", "us_jobs"), ("2026-12-10", "us_cpi"), ("2026-10-15", "us_retail"), ("2026-11-16", "jp_gdp"), ("2026-11-12", "tr_report")} <= got)
            c = t.collect(datetime(2027, 2, 3, 12, tzinfo=timezone.utc))
            self.assertEqual((c["from"], min(e["d"] for e in c["events"]) >= "2026-12-01"), ("2026-12-01", True))

    def test_gecmis_gunler_silinmez(self, _):
        e = lambda d, clock="10:00": t.event(date(*d), clock, "tr_cpi")
        got = t.merged([e((2026, 12, 28)), e((2027, 1, 5))], [e((2027, 1, 4))], TODAY)
        self.assertEqual([x["d"] for x in got], ["2026-12-28", "2027-01-04"])

    def test_sayfa(self, _):
        page, js = (SITE / "index.html").read_text("utf-8"), (SITE / "takvim.js").read_text("utf-8")
        self.assertIn('data-tab="takvim"', page)
        self.assertLess(page.index("veri.js"), page.index("takvim.js"))
        self.assertIn("m.takvim", js)
        scripts = len(re.findall(r'(?:src|href)="[^"]+\.(?:js|css)"', page))
        self.assertIn(f'site/index.html)" = {scripts}', (SITE.parent / ".github" / "workflows" / "guncelle.yml").read_text("utf-8"))  # sürüm numarası hepsine eklenir


if __name__ == "__main__":
    unittest.main()
