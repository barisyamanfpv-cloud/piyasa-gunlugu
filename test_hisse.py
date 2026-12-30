"""Hisse eşleştirme: yanlış şirkete bağlanmamalı, kod uydurulmamalı."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import hisse

NOW = datetime(2026, 12, 30, tzinfo=timezone.utc)
LISTS = {
    "day": "2026-12-30",
    "bist": {"THYAO": "turk hava yollari", "KAREL": "karel elektronik", "TCKRC": "kirac galvaniz", "YKSLN": "yukselen celik", "KRPLS": "koroplast",
             "KONTR": "kontrolmatik teknoloji", "ISCTR": "is bankasi c", "ISATR": "is bankasi a", "AVHOL": "avrupa yatirim holding", "PEKGY": "peker gyo",
             "PENTA": "penta teknoloji urunleri", "GLCVY": "gelecek varlik yonetimi", "TOASO": "tofas", "GARAN": "garanti bankasi"},
    "us": {"AAPL": ["Apple Inc", "Nasdaq"], "INTC": ["Intel Corporation", "Nasdaq"], "GS": ["Goldman Sachs Group, Inc", "NYSE"], "RIVN": ["Rivian Automotive, Inc", "Nasdaq"]},
}


def found(title, text="", lang="tr", **summary):
    n = {"title": title, "lang": lang, "summary": {"text": text, **summary}}
    return [s["code"] for s in hisse.Finder(LISTS).stocks(n)]


class Eslesme(unittest.TestCase):
    def test_adi_gecen_sirket_bulunur(self):
        self.assertEqual(found("THY, Airbus ile 35 uçaklık siparişini değiştirdi"), ["THYAO", "AIR"])
        self.assertEqual(found("Karel Elektronik’ten tahsisli sermaye artırımı"), ["KAREL"])
        self.assertEqual(found("Koroplast, rekabet cezasına karşı dava açtı"), ["KRPLS"])
        self.assertEqual(found("Peker GYO’dan birleşme işlemine onay"), ["PEKGY"])

    def test_siradan_kelime_sirket_sayilmaz(self):
        for title in ("Yükselen faizler ekonomiyi şekillendirecek", "Gelecek yıl büyüme bekleniyor", "Avrupa Yatırım Bankası'ndan yeni kredi",
                      "Karel Çapek'in oyunu sahnede", "Merkez Bankası faizi sabit tuttu", "Penta seviyesinde görüşme"):
            self.assertEqual(found(title), [], title)

    def test_ingilizce_baslikta_siradan_kelime_sirket_sayilmaz(self):
        self.assertEqual(found("US Intel chief resigns", "ABD istihbarat başkanı istifa etti.", "en", title_tr="ABD istihbarat başkanı istifa etti"), [])
        self.assertEqual(found("Intel cuts jobs", "Şirket küçülüyor.", "en", title_tr="Intel işten çıkarıyor"), ["INTC"])

    def test_gorus_bildiren_kurum_ilgili_hisse_degil(self):
        self.assertEqual(found("Goldman Sachs Fed tahminini değiştirdi"), [])
        self.assertEqual(found("Petrol geriledi", "Goldman Sachs fazla arz hesaplıyor."), [])
        self.assertEqual(found("Goldman Sachs yeni CEO'sunu açıkladı"), ["GS"])
        self.assertEqual(found("Garanti BBVA Yatırım hedef fiyatını açıkladı"), [])

    def test_ayni_sirketin_oteki_payi_yinelenmez(self):
        self.assertEqual(found("İş Bankası sermaye artırıyor"), ["ISCTR"])

    def test_haberin_yazdigi_kod(self):
        self.assertEqual(hisse.codes("Kıraç Galvaniz (TCKRC), KONTR’de inceleme; Fon (TMSF) açıkladı."), ["TCKRC", "KONTR", "TMSF"])
        self.assertEqual(found("Yeni tesis tamamlandı", codes=["TCKRC", "TMSF"]), ["TCKRC"])  # TMSF listede yok
        self.assertEqual(hisse.codes(" ".join(f"({c}ABCD)" for c in "ABCDEFGHIJKLM")), [])  # hisse listesi haber değildir

    def test_yapay_zekanin_yazdigi_sirket_dogrulanir(self):
        self.assertEqual(found("Araç geri çağrıldı", companies=[["Rivian", "RIVN"]]), ["RIVN"])
        self.assertEqual(found("Araç geri çağrıldı", companies=[["Rivian", "AAPL"], ["Olmayan Şirket", "OLMAZ"], ["Togg", ""]]), [])
        self.assertEqual(found("Tesis açıldı", companies=[["Kıraç Galvaniz", "TCKRC.IS"]]), ["TCKRC"])
        self.assertEqual(found("Sipariş", companies=[["Türk Hava Yolları", "YANLIS"]]), ["THYAO"])

    def test_ad_haberdeki_turkce_yazimla_gosterilir(self):
        s = hisse.Finder(LISTS).stocks({"title": "KIRAÇ Galvaniz yeni tesis açtı"})
        gyo = hisse.Finder({**LISTS, "bist": {"EGEGY": "egeyapi avrupa gyo"}}).stocks({"title": "Egeyapı Avrupa GYO'ya onay"})
        self.assertEqual(gyo[0]["name"], "Egeyapı Avrupa GYO")
        self.assertEqual(s, [{"code": "TCKRC", "name": "Kıraç Galvaniz", "market": "Borsa İstanbul"}])

    def test_kose_yazisina_eklenmez_ve_ara_alanlar_silinir(self):
        news = {"sirket": [{"title": "THY kâr açıkladı", "summary": {"text": "", "codes": ["THYAO"], "companies": []}}],
                "yazarlar": [{"title": "THY üzerine", "author": "A", "summary": {"text": "", "codes": [], "companies": []}}]}
        hisse.attach(news, LISTS)
        self.assertEqual(news["sirket"][0]["stocks"][0]["code"], "THYAO")
        self.assertNotIn("stocks", news["yazarlar"][0])
        for l in news.values():
            self.assertEqual(l[0]["summary"], {"text": ""})


class Listeler(unittest.TestCase):
    def test_bist_listesinde_yalniz_sirketler(self):
        page = "".join(f"<loc>https://www.foreks.com/sembol-detay/{i}/{c}/{n}/</loc>" for i, c, n in [
            ("H2037321", "tckrc", "kirac-galvaniz"), ("H2124", "akmgy", "akmerkez-gmyo"), ("H3540", "xbank", "bist-banka"), ("H4376", "tskbte", "tskb-temerr"),
            ("H1", "tlref", "turk-lirasi-gecelik-referans-faiz-orani"), ("o398", "dji", "amerika-endustriyel"), ("H9", "tebeav", "ttkomc311226007500bnp")])
        self.assertEqual(hisse.parse_bist(page), {"TCKRC": "kirac galvaniz", "AKMGY": "akmerkez gyo"})

    def test_abd_listesinde_fon_ve_varant_yok(self):
        nasdaq = ("Symbol|Security Name|Market Category|Test Issue|Financial Status|Round Lot Size|ETF|NextShares\n"
                  "AAPL|Apple Inc. - Common Stock|Q|N|N|40|N|N\nQQQ|Invesco QQQ Trust|G|N|N|100|Y|N\nABCW|Abc Corp - Warrant|G|N|N|100|N|N\nFile Creation Time: 1|||||||\n")
        other = "ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol\nBA|Boeing Company (The) Common Stock|N|BA|N|100|N|BA\n"
        self.assertEqual(hisse.parse_us(nasdaq, other), {"AAPL": ["Apple Inc", "Nasdaq"], "BA": ["Boeing Company (The)", "NYSE"]})

    def test_liste_alinamazsa_eldeki_kalir(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(hisse, "LISTS", Path(d) / "cache" / "h.json"):
            fail = mock.Mock(side_effect=OSError("kapalı"))
            self.assertEqual(hisse.refresh(fail, lambda u: True, NOW)["bist"], {})
            hisse.LISTS.parent.mkdir()
            hisse.LISTS.write_text(json.dumps(LISTS), "utf-8")
            self.assertEqual(hisse.refresh(fail, lambda u: True, NOW + timedelta(days=30)), LISTS)
            self.assertEqual(fail.call_count, 2)
            hisse.refresh(fail, lambda u: True, NOW + timedelta(days=2))  # bir haftadan yeni, sorulmaz
            hisse.refresh(fail, lambda u: False, NOW + timedelta(days=30))  # robots.txt kapalı, sorulmaz
            self.assertEqual(fail.call_count, 2)
