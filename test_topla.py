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

    def test_ekonomi_ve_sirkette_fazla_haber_var(self):
        words = [f"{a}{b}{a}" for a in "abcdefgh" for b in "klmnprst"]
        pool = [{"title": f"{w} {w[::-1]}x", "link": w, "source": "AA", "date": NOW, "desc": "", "img": ""} for w in words]
        self.assertEqual([len(topla.rank(pool, c, NOW)) for c in ("dunya", "ekonomi", "siyaset", "sirket")], [23, 43, 23, 43])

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
        self.assertEqual(tabs(main), ["dunya", "ekonomi", "siyaset", "sirket"])


class Sirket(unittest.TestCase):
    """Başlıklar 30 Aralık 2026 akışlarından."""
    def item(self, title, source="Foreks", link="", hours=1):
        return {"title": title, "link": link or "https://x.test/" + title + source, "source": source, "date": NOW - timedelta(hours=hours), "desc": "", "img": ""}

    def test_sirket_ve_borsa_haberi_taninir(self):
        for t in ("ASELSAN'dan 274 milyon dolarlık dev anlaşma: Güdümlü mühimmat tedarik edecek", "Borsa günü yükselişle tamamladı",
                  "Karel Elektronik’ten 4,2 Milyar TL’lik Tahsisli Sermaye Artırımı", "Peker GYO’dan DIGH Maslak ile Birleşme İşlemine SPK Onayı",
                  "Masfen Enerji'den 540,3 milyon TL'lik GES satış anlaşması", "Gözde Girişim, Penta'nın yüzde 20'sini 22 milyon dolara satıyor",
                  "THY, Airbus ile 35 Uçaklık Sipariş Planında Değişikliğe Gitti", "New York borsası karışık seyirle açıldı",
                  "BIST 100 rekor kırdı", "NVIDIA ÇİN İÇİN YENİ ÇİP ÜRETECEK",
                  "SPK: Tasfiye sürecindeki 131 fondan 97'sinin tasfiyesi tamamlandı", "QNB Invest Tofaş için \"endeksin üzerinde getiri\" tavsiyesini korudu"):
            self.assertTrue(topla.company(t, "https://x.test/a", "Foreks"), t)
        self.assertTrue(topla.company("Dijital medyada yeni dönem", "https://www.dunya.com/sirketler/a", "Dünya"))
        self.assertTrue(topla.company("Japan’s SMFG to take control of India’s Yes Bank in $5.7bn deal", "https://www.ft.com/content/a", "Financial Times"))

    def test_listeler_ve_genel_haberler_alinmaz(self):
        for t in ("Borsa İstanbul’da gün sonu: Tavan ve tabanda bekleyen lotlar", "HSBC'nin en çok alım satım yaptığı hisseler",
                  "Günün en çok yükselen ve düşen hisseleri", "ForInvest Haber borsa kapanış tahmini anketi sonuçlandı",
                  "Oda ve borsaların Yüksek Disiplin Kuruluna ilişkin yönetmelik değişti", "TOBB ve oda-borsa seçimlerinde yeni düzenleme",
                  "Turkcell, Trabzonspor'un stadyum ve forma sponsoru oldu", "Hizmet üretici fiyatları kasımda aylık geriledi",
                  "Bedelli askerlik ücreti ne kadar olacak? Gözler 4 Ocak'ta", "Altın fiyatları bir ayın dibinden toparlandı, gözler Fed tutanaklarında",
                  "İşsizlik oranı kasımda yüzde 9,3'e yükseldi", "Bitcoin yükselişte, ancak Fed beklentileri kazançları sınırlıyor",
                  "Hazine, 2027 yılı için piyasa yapıcı bankaları belirledi", "Türkiye Enerji Bakanlığı açıkladı"):
            self.assertFalse(topla.company(t, "https://x.test/a", "Foreks"), t)
        self.assertFalse(topla.company("Real Madrid hisselerini satıyor", "https://www.dunya.com/spor/a", "Dünya"))
        for t in ("FirstFT: 2028 campaign impact of Trump’s Cuba strikes", "UK house prices fell this year for first time since 2023, says Nationwide",
                  "UAE to try Flydubai co-pilot for terrorism", "Germany blames Russia for foiled arson attack on key defence supplier"):
            self.assertFalse(topla.company(t, "https://www.ft.com/content/a", "Financial Times"), t)

    def test_ayni_olay_iki_bolumde_cikmaz(self):
        snap, oil = "Snap agrees to pay $500 million in child safety settlement", "Oil jumps after tanker attack near Hormuz strait"
        got = topla.separate({"siyaset": [],
            "dunya": [self.item("Snap agrees to pay up to $500m in child safety settlement", "BBC"), self.item("Fed holds rates", "WSJ"),
                      *(self.item(oil, s) for s in ("BBC", "WSJ", "Guardian"))],
            "ekonomi": [self.item("Aselsan'dan 274 milyon dolarlık sözleşme", "Bloomberg HT"), self.item("İşsizlik yükseldi", "AA"),
                        self.item("Aselsan 274 milyon dolarlık sözleşme imzaladı", "Foreks")],
            "sirket": [self.item(snap, "CNBC"), self.item(oil, "CNBC")]})
        titles = {k: sorted(i["source"] for i in v) for k, v in got.items()}
        # Üç kaynağın yazdığı olay dünya gündeminde kalır.
        self.assertEqual(titles, {"siyaset": [], "dunya": ["BBC", "CNBC", "Guardian", "WSJ", "WSJ"], "ekonomi": ["AA"], "sirket": ["BBC", "Bloomberg HT", "CNBC", "Foreks"]})

    def test_ayni_sirketin_ikinci_haberi_geriye_duser(self):
        self.assertEqual(topla.subjects("Snapchat uzlaştı") & topla.subjects("Snap agrees to pay"), {"snap"})
        self.assertEqual(topla.subjects("BIST 100 günü artıda tamamladı"), topla.subjects("Borsa güne yükselişle başladı"))
        pool = [self.item("Tesla hisseleri 3 milyar dolar geriledi"), self.item("Tesla Berlin'de yeni fabrika kuruyor"), self.item("Koroplast rekabet cezasına dava açtı")]
        self.assertEqual([n["title"][:5] for n in topla.rank(pool, "sirket", NOW)], ["Tesla", "Korop", "Tesla"])

    def test_benzer_cumleli_ayri_olaylar_birlesmez(self):
        def groups(*titles):
            return len(topla.cluster([self.item(t) for t in titles], "sirket"))
        self.assertEqual(groups("ASELSAN'dan 274 milyon dolarlık sözleşme", "Altınay Savunma'dan 16,5 milyon dolarlık yeni sözleşme"), 2)
        self.assertEqual(groups("Borsa günü yükselişle kapattı", "Avrupa borsaları günü yükselişle kapattı", "New York borsası günü yükselişle kapattı"), 3)
        self.assertEqual(groups("THY, Airbus ile 35 Uçaklık Sipariş Planında Değişikliğe Gitti", "Icelandair'den Airbus'a 4 ek uçak siparişi"), 2)
        self.assertEqual(groups("Borsa günü yükselişle kapattı", "Altın günü düşüşle kapattı"), 2)
        self.assertEqual(groups("ASELSAN'dan 274 milyon dolarlık dev anlaşma", "Aselsan'dan 274 milyon dolarlık sözleşme"), 1)
        self.assertEqual(groups("Stellantis, ABD'deki batarya girişimindeki hissesini Samsung SDI'ya satıyor",
                                "Samsung SDI, Stellantis'in ABD'deki batarya yatırımını 811,9 milyon dolara devralıyor"), 1)

    def test_yalniz_ayni_olay_eslesir(self):
        """30 Aralık 2026 başlıkları: konusu yakın ama ayrı haberler eşleşince özet yanlış haberden yazılıyordu."""
        def same(a, b, category="ekonomi", hours=0):
            return topla.same_event(self.item(a), {**self.item(b), "date": NOW - timedelta(hours=hours)}, category)
        for a, b, category in [
                ("Avrupa borsaları yükselişle kapandı", "Borsa günü yükselişle tamamladı", "ekonomi"),
                ("New York borsası günü düşüşle kapattı", "New York borsası düşüşle açıldı", "sirket"),
                ("Restaurant bankruptcies hit record high in 2026", "Record-high gas prices, AI and inflation: the 2026 US economy in six charts", "dunya"),
                ("Türkiye-İtalya ticaretinde 2027 için 30,7 milyar dolar beklentisi", "Türkiye'nin 2027 ekonomi ajandasında dezenflasyon ve ticaret diplomasisi öne çıkacak", "ekonomi"),
                ("Türkiye ile Ukrayna ticaretinde yeni dönem", "Türkiye-AB ticaretinde yeni dönem", "ekonomi"),
                ("Küresel piyasalarda gözler Fed'in toplantı tutanaklarına çevrildi", "Altında gözler Fed tutanaklarında", "ekonomi"),
                ("Ticaret Bakanlığı'na 245 personel alınacak", "Sağlık Bakanlığı'na 29 bin 51 personel alınacak", "ekonomi"),
                ("SPK'dan 12 yatırım fonu için yeni karar: Tasfiyede son aşamaya gelindi", "SPK'dan altı yatırım fonu için tasfiye kararı", "sirket"),
                ("Peker GYO’dan DIGH Maslak ile Birleşme İşlemine SPK Onayı", "SPK kararları açıklandı: 5 bankaya borçlanma, 3 şirkete birleşme onayı", "sirket"),
                ("Özgür Özel, Tunç Soyer'i evinde ziyaret etti", "Özgür Özel, İlksen Özalper'i cezaevinde ziyaret etti", "siyaset")]:
            self.assertFalse(same(a, b, category) or same(b, a, category), (a, b))
        for a, b, category in [
                ("Avrupa borsaları yükselişle kapandı", "Avrupa borsaları günü yükselişle kapattı", "sirket"),
                ("Türkiye-İtalya ticaretinde 2027 için 30,7 milyar dolar beklentisi", "Türkiye ile İtalya ticaret hacminin 30 milyar doları aşması bekleniyor", "ekonomi"),
                ("Fed tutanaklarında faiz artışı sinyali: Enflasyon riskleri öne çıktı", "Fed tutanakları: Neredeyse tüm üyelerden ilave faiz artışı sinyali", "ekonomi"),
                ("TÜRK-İŞ açıkladı: Açlık ve yoksulluk sınırı belli oldu", "Türk-İş açlık sınırı 39 bin 801 TL'ye yükseldi", "ekonomi"),
                ("MÜSİAD'dan \"Made with Europe\" çağrısı", "MÜSİAD'dan Avrupa'ya kritik öneri: 'Made in EU' yerine 'Made with Europe'", "ekonomi"),
                ("Cuba’s president says he will not ‘kneel before the empire’ after US strikes", "Cuba 'will not kneel before the empire', President Díaz-Canel says", "dunya"),
                ("Bakan Fidan, Arap Birliği Genel Sekreteri ile görüştü", "Dışişleri Bakanı Fidan, Arap Ligi Genel Sekreteri Fehmi ile görüştü", "siyaset")]:
            self.assertTrue(same(a, b, category) and same(b, a, category), (a, b))
        close = "Avrupa borsaları yükselişle kapandı"
        self.assertTrue(same(close, close, "sirket", 2))
        self.assertFalse(same(close, close, "sirket", 24))  # dünkü kapanış

    def test_dil_kaynaga_gore(self):
        got = topla.rank([self.item("Oracle signs $15bn deal", "CNBC"), self.item("Koroplast dava açtı")], "sirket", NOW)
        self.assertEqual({n["source"]: n["lang"] for n in got}, {"CNBC": "en", "Foreks": "tr"})

    def test_yapay_zekanin_sirket_dedigi_haber_tasinir(self):
        news = {"ekonomi": [{"title": "a", "summary": {"area": "şirket"}}, {"title": "b", "summary": {"area": "ekonomi"}}, {"title": "c"}], "sirket": []}
        topla.move_companies(news)
        self.assertEqual([[n["title"] for n in news[k]] for k in ("ekonomi", "sirket")], [["b", "c"], ["a"]])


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

    def test_sirket_haberi_siyasete_girmez(self):
        rss = "<rss><channel>" + "".join(f"<item><title>{t}</title><link>{l}</link><pubDate>Tue, 29 Dec 2026 17:00:00 +0000</pubDate></item>" for t, l in (
            ("Kia ABD'de 93 bin aracını geri çağırıyor", "https://www.aa.com.tr/tr/ekonomi/kia/1"), ("CHP'den Meclis'te açıklama", "https://www.aa.com.tr/tr/politika/2"))) + "</channel></rss>"
        with mock.patch.object(topla, "fetch", return_value=rss.encode()):
            _, politics, _ = topla.load_feed(("siyaset", "AA", "u", "siyaset_tr"), NOW)
            _, economy, _ = topla.load_feed(("ekonomi", "AA", "u", "ekonomi_tr"), NOW)
        self.assertEqual([i["title"] for i in politics], ["CHP'den Meclis'te açıklama"])
        self.assertIn("Kia ABD'de 93 bin aracını geri çağırıyor", [i["title"] for i in economy])
        both = {"title": "Kia 93 bin aracını geri çağırıyor", "link": "l", "source": "AA", "date": NOW}
        self.assertEqual(topla.separate({"dunya": [], "ekonomi": [both], "siyaset": [dict(both)], "sirket": []})["siyaset"], [])


if __name__ == "__main__":
    unittest.main()
