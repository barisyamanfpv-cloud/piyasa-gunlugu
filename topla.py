"""Haberleri ücretsiz RSS akışlarından toplar, sıralar, çevirir.

Çıktı: site/data/news.js  (sayfa bunu doğrudan yükler, sunucu gerekmez)
Yalnızca Python standart kütüphanesini kullanır.
"""
import html
import json
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

import bildirim
import hisse
import ozet
import manset
import resim
import yazarlar

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "site" / "data" / "news.js"
CACHE = ROOT / "cache" / "ceviri.json"
FEED_CACHE = ROOT / "cache" / "akis.json"
SHORT_FEEDS = {"Dünya", "Ekonomim"}  # akışı yalnızca son 5-10 saati tutan siteler
REMEMBERED = SHORT_FEEDS | {"Foreks", "Borsa Gündem"}  # akıştan düşen haberi hatırlanan siteler
STANDALONE = ROOT / "piyasa-gunlugu.html"

MAX_AGE_HOURS = 36
LEADS, OTHERS = 3, 20  # "Öne çıkanlar" ve "Diğer haberler" sayısı; site/app.js ile aynı olmalı
PER_CATEGORY = LEADS + OTHERS
EXTRA = {"ekonomi": 20, "sirket": 20}  # "daha göster" düğmesinin arkasındaki haber sayısı
# MyMemory anonim kullanımda günde yaklaşık 5.000 karaktere izin veriyor.
DAILY_CHAR_BUDGET = 4500

# (kategori, kaynak, adres, süzgeç)
FEEDS = [
    ("dunya", "CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html", "piyasa_en"),
    ("dunya", "CNBC", "https://www.cnbc.com/id/20910258/device/rss/rss.html", None),
    ("dunya", "Financial Times", "https://www.ft.com/rss/home/international", None),
    ("dunya", "MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories", "piyasa_en"),
    ("dunya", "WSJ", "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain", "piyasa_en"),
    ("dunya", "BBC", "https://feeds.bbci.co.uk/news/business/rss.xml", "piyasa_en"),
    ("dunya", "BBC", "https://feeds.bbci.co.uk/news/world/rss.xml", None),
    ("dunya", "Guardian", "https://www.theguardian.com/business/economics/rss", None),
    ("dunya", "Fed", "https://www.federalreserve.gov/feeds/press_monetary.xml", None),
    ("dunya", "ECB", "https://www.ecb.europa.eu/rss/press.html", None),
    ("ekonomi", "AA", "https://www.aa.com.tr/tr/rss/default?cat=ekonomi", None),
    ("ekonomi", "Bloomberg HT", "https://www.bloomberght.com/rss", None),
    ("ekonomi", "TRT Haber", "https://www.trthaber.com/ekonomi_articles.rss", None),
    # İlk akış 25 haber ve resim, ikincisi 50 haber verir.
    ("ekonomi", "Ekonomim", "https://www.ekonomim.com/rss", "ekonomi_tr"),
    ("ekonomi", "Ekonomim", "https://www.ekonomim.com/export/rss", "ekonomi_tr"),
    ("ekonomi", "Dünya", "https://www.dunya.com/rss", "ekonomi_tr"),
    ("ekonomi", "Dünya", "https://www.dunya.com/export/rss", "ekonomi_tr"),
    ("sirket", "Foreks", "https://www.foreks.com/rss", None),
    ("sirket", "Borsa Gündem", "https://www.borsagundem.com.tr/rss", None),
    ("sirket", "CNBC", "https://www.cnbc.com/id/19854910/device/rss/rss.html", None),
    ("sirket", "Financial Times", "https://www.ft.com/companies?format=rss", None),
    ("siyaset", "Cumhuriyet", "https://www.cumhuriyet.com.tr/rss/siyaset", None),
    ("siyaset", "AA", "https://www.aa.com.tr/tr/rss/default?cat=guncel", "siyaset_tr"),
    ("siyaset", "TRT Haber", "https://www.trthaber.com/gundem_articles.rss", "siyaset_tr"),
    ("siyaset", "NTV", "https://www.ntv.com.tr/turkiye.rss", "siyaset_tr"),
    ("siyaset", "Hürriyet", "https://www.hurriyet.com.tr/rss/gundem", "siyaset_tr"),
    ("siyaset", "Sözcü", "https://www.sozcu.com.tr/feeds-rss-category-gundem", "siyaset_tr"),
]

# Borsada izlenen ve bilinen Türk şirketleri
LISTED = (
    r"aselsan|turkcell|türk telekom|thy\b|türk hava yolları|pegasus|tüpraş|erdemir|şişecam|arçelik|vestel|ford otosan|tofaş|migros|petkim|"
    r"sabancı|akbank|yapı kredi|halkbank|vakıfbank|karpowership|trendyol|hepsiburada|baykar|tusaş|roketsan|havelsan|togg\b")
# Kelime başı eşleşmesi: "faiz" -> "faizleri" de yakalanır.
KEYWORDS = {
    "piyasa_en": r"fed\b|federal reserve|ecb|central bank|interest rate|rate (?:cut|hike)|inflation|cpi\b|gdp|jobs?\b|unemployment|"
                 r"payroll|tariff|trade|econom|recession|market|stock|share|bond|yield|treasur|dollar|euro\b|yen\b|yuan|currenc|"
                 r"oil\b|opec|gas price|gold\b|bank|china|debt|deficit|sanction|investor|nasdaq|s&p|dow\b|crypto|bitcoin",
    "ekonomi_tr": r"faiz|enflasyon|tcmb|merkez bankas|fed\b|ecb|dolar|euro\b|kur\b|döviz|altın|petrol|borsa|bist|hisse|tahvil|"
                  r"ihracat|ithalat|cari|büyüme|işsizlik|asgari ücret|emekli|vergi|bütçe|ekonomi|banka|kredi|yatırım|sanayi|üretim|"
                  r"tüfe|üfe|rezerv|şimşek|karahan|spk|bddk|zam\b|konut|tarife",
    "siyaset_tr": r"cumhurbaşkan|erdoğan|bakan|meclis|tbmm|milletvekil|ak parti|chp|mhp|dem parti|iyi parti|özel\b|bahçeli|"
                  r"seçim|parti|anayasa|kabine|hükümet|muhalefet|diplomas|büyükelçi|nato|dışişleri|fidan\b|zirve|siyas|"
                  r"belediye başkan|kanun|yasa\b|imamoğlu|yargı|suriye|abd\b|avrupa birliği",
    # Yalnızca sıralamada kullanılır: tutar, el değiştirme ve sonuç bildiren haber öne geçer.
    "sirket": r"milyar|milyon|billion|bn\b|satın al|devral|devret|devredi|devir|birleşme|halka arz|sermaye artır|temettü|bilanço|sözleşme|ihale|"
              r"anlaşma|konkordato|iflas|tmsf|spk|geri alım|tesis|borsa günü|deal\b|stake|merger|takeover|acqui|[iı]po\b|earnings|profit|"
              r"shares?\b|stocks?\b|mn\b|sipariş|pay devri|" + LISTED,
}
# Başlığı aşağı çeken kalıplar: kişisel finans, magazin, hizmet haberi.
NOISE_RE = re.compile(
    r"\bmy\b|\bi'm\b|should i\b|affordable|golf|retire|cramer|op-ed|roundup|life savings|celebrit|"
    r"ne kadar oldu|kaç tl|canlı|kampanya|taziye|işte .*fiyat|avantajlı", re.I)
# Yeni gelişme olmayan yazılar: derleme, grafik dosyası, yıl özeti, görüş ("Başlık | Yazar Adı"). Yapay zekâ bunlara konusu
# önemli diye yüksek puan verebiliyor; öne çıkmazlar, saat sırasında kalırlar.
REVIEW_RE = re.compile(
    r"\bcharts\b|year in review|(?:defined|shaped|moments of|best of|worst of) (?:the|this) year|look(?:ing)? back|^opinion\b|\s\|\s|"
    r"\d+ grafik|grafiklerle|yıla damga|yılın özeti|\d{4}'?(?:n[iı]n|e|ye) (?:özeti|damga)", re.I)
REVIEW_CAP = 3
# Dünya gündeminde konu sayılmayacak kadar genel kelime kökleri (ilk 5 harf).
GENERIC = set("trump marke stock share price inves rates rate year years more first world bank banks finan economy econo "
              "again could will than about here these their into they have been most 2025 2026 2027 globa busin talk "
              "strik struc attac kille missi troop milit leade presi minis offic gover peopl repor warns calls deal talks plan plans".split())
# Şirket haberlerinde olayı ayırt etmeyen kökler: "X'ten 5 milyon dolarlık sözleşme" ile "Y'den 9 milyon dolarlık sözleşme" ayrı olaydır.
COMMON = set("milyo milya dolar lira euro sözle anlaş yatır hisse hisle satış satın şirke dolara dan den tan ten nin nın nun nün lik lık luk lük "
             "deki daki abd bin yıl geri yapay zeka 2026 2027 milli billi share stock deal pay agree chief ceo year".split())
# Biri Avrupa borsasını, öteki Borsa İstanbul'u ya da biri altını, öteki doları anlatan haberler aynı olay sayılmaz.
PLACES = {"avrup", "york", "wall", "asya", "japon", "nasda"}
ASSETS = {"altın", "gümüş", "petro", "bitco", "brent", "bakır", "alümi", "gold", "oil", "ethe"}
# Çok başlıkta geçtiği için iki haberin aynı olduğunu göstermeyen kökler.
WEAK_TR = COMMON | set("2025 2028 türki dönem belli gözle yılın yılda aylık yıllı yüzde bakan cumhu erdoğ yardı genel içişl dışiş başla çıktı çıkan "
                       "fiyat karar parti büyük küres piyas ekono ticar artış arttı düşüş düştü yükse kapan kapat açıld günü güne borsa hedef etti edild "
                       "gelir tarif ücret asgar belir perso alına ziyar mesaj payla sekre haber kritik uzman tarih verdi işte spk banka".split())
WEAK_EN = GENERIC | set("2025 2026 2027 2028 high low recor hits climb slip fall rise yield treas dolla futur gains".split())
NUMBER_WORDS = {"iki": "2", "üç": "3", "dört": "4", "beş": "5", "altı": "6", "yedi": "7", "sekiz": "8", "dokuz": "9"}
KEYWORD_RE = {k: re.compile(r"(?<!\w)(?:" + v + ")", re.I) for k, v in KEYWORDS.items()}
# Başlığında bu kelimeler geçmese de sitenin kendi ekonomi ve finans bölümündeki haber alınır.
SECTION_RE = re.compile(r"^https://www\.(?:dunya|ekonomim)\.com/(?:ekonomi|finans|emtia|kuresel-ekonomi)/")
CATEGORY_KEYWORDS = {"dunya": "piyasa_en", "ekonomi": "ekonomi_tr", "siyaset": "siyaset_tr", "sirket": "sirket"}
ENGLISH = {f[1] for f in FEEDS if f[0] == "dunya"}  # İngilizce yayımlayan kaynaklar

# --- Şirket ve borsa haberi ayrımı ---
# "BIST" ve "NVIDIA" Türkçe küçük harfe çevrilince "bıst", "nvıdıa" olur; bu yüzden burada ı ile i aynı sayılır.
def plain(s):
    return s.replace("İ", "i").lower().replace("ı", "i")


NAMES = LISTED + (
    r"|tesla|apple\b|microsoft|nvidia|alphabet|google|amazon|openai|anthropic|spacex|samsung|tsmc|intel\b|oracle|boeing|airbus|stellantis|"
    r"volkswagen|toyota|kia\b|hyundai|byd\b|alibaba|johnson & johnson|snap(?:chat)?\b|coinbase|netflix|uber\b")
COMPANY_RE = re.compile(plain(
    r"(?<!\w)(?:borsa(?:\b|sı|lar|da|nın)|bist\b|hisse|temettü|bilanço|halka arz|sermaye artır|bedelsiz|geri alım program|hedef fiyat|"
    r"model portföy|wall street|nasdaq|s&p 500|viop|spk\b|kap['’]|yakın izleme|tahsisli|holding|a\.ş|şirketi(?:\b|n)|satın al(?:ma|dı|ıyor|acak)|"
    r"devral|devir işlem|birleşme işlem|konkordato|iflas|tmsf|geri çağır|ihalesin|iştirak|rekabet ceza|sipariş|gyo\b|" + NAMES + ")"))
# Aynı şirketin ya da borsa kapanışının ikinci haberi listede geriye düşer.
SUBJECT_RE = re.compile(plain(r"(?<!\w)(?:" + NAMES + r"|(?:borsa|bist 100) gün)"))
# "Masfen Enerji'den", "Panora GYO," gibi adlar; başlığın aslında aranır.
COMPANY_NAME_RE = re.compile(
    r"[A-ZÇĞİÖŞÜ][\w&.-]+ (?:Enerji|Savunma|Teknoloji|Elektronik|Girişim|Galvaniz|Gıda|Çimento|Sigorta|Otomotiv|Kimya|Tekstil|Çelik|İlaç|"
    r"Lojistik|Havacılık|Madencilik|Kola|Naturel|Motor|Makina|Kağıt|Cam)(?:['’,]|$)")
COMPANY_SECTION_RE = re.compile(r"^https://www\.(?:dunya|ekonomim)\.com/(?:sirketler|finans/(?:haberler/)?borsa)/")
OTHER_SECTION_RE = re.compile(r"^https://www\.(?:dunya|ekonomim)\.com/(?:spor|gundem|saglik|dunya|sehirler|advertorial|foto-galeri|video-galeri)/")
# Şirket veya borsa kelimesi geçse de haber olmayanlar: hazır listeler, anket, sponsorluk, genel öngörü; oda ve borsa birlikleri.
NOT_COMPANY_RE = re.compile(plain(
    r"en çok (?:alım satım|işlem yapan|yükselen)|bekleyen lot|para girişi|arz sonrası getiri|gün sonu not|tahmini anketi|sponsor|spor kulüb|ev sahipliği|"
    r"oda(?: ve |-)borsa|ticaret borsa|\d{4} (?:tahmin|perspektif)|öngörü|['’][ae] göre|nedir\b|ne zaman|advertorial"))
COMPANY_EN_RE = re.compile(
    r"\b(?:deal|dealmaking|stake|shares?|stocks?|profits?|earnings|revenue|ipo|merger|takeover|acqui\w+|buyout|buyback|ceo|chief|boss|"
    r"settles?|settlement|lawsuit|hedge funds?|investment banks?|banks?|investors?|tech giants?|groups?|layoffs?|job cuts|payout|private equity|"
    r"bankruptc\w+|chips?|startup|owner|sales|factory|plant)\b|[$£€]\d", re.I)
NOT_COMPANY_EN_RE = re.compile(r"^firstft|year in a word|simple ways|house prices|/investingclub/|bitcoin|terroris", re.I)

STOPWORDS = set(
    "the a an of to in on for and or as at by with from is are was be after over amid says said how why what new its his her "
    "ve ile bir bu da de için olarak oldu olan en son dakika çok daha göre kadar sonra yeni ne mi mı var yok dedi "
    "açıkladı açıklama açıklandı bakan başkanı aralık ocak".split()
)


def fetch(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (personal RSS reader)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def lower_tr(s):
    return s.replace("İ", "i").replace("I", "ı").lower()


def fold(s, category):
    return s.lower() if category == "dunya" else lower_tr(s)


def clean(s):
    # Bazı akışlar metni iki kez kaçırıyor (&amp;#039;).
    s = html.unescape(html.unescape(s or "")).replace("\xad", "")
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s)).strip()


def parse_date(s):
    s = html.unescape((s or "").strip())
    if not s:
        return None
    for parser in (parsedate_to_datetime, datetime.fromisoformat):
        try:
            d = parser(s)
            return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
        except (ValueError, TypeError, IndexError):
            continue
    return None


def parse_feed(raw):
    """RSS ve Atom öğelerini (başlık, bağlantı, tarih) olarak verir."""
    items = []
    for el in ET.fromstring(raw.strip()).iter():
        if el.tag.rsplit("}", 1)[-1] not in ("item", "entry"):
            continue
        rec = {"img": resim.from_feed(el)}
        for ch in el:
            name = ch.tag.rsplit("}", 1)[-1]
            if name == "title":
                rec.setdefault("title", clean("".join(ch.itertext())))
            elif name == "link" and ch.get("rel", "alternate") == "alternate":
                rec.setdefault("link", (ch.get("href") or ch.text or "").strip())
            elif name in ("pubDate", "published", "updated", "date"):
                rec.setdefault("date", parse_date(ch.text))
            elif name in ("description", "summary"):
                rec.setdefault("desc", clean("".join(ch.itertext())))
            elif name in ("author", "creator"):
                person = next((c for c in ch if c.tag.endswith("}name")), ch)  # Atom adı ayrı etikette verir
                rec.setdefault("author", clean("".join(person.itertext())))
            elif name in ("content", "encoded") and (ch.text or len(ch)):
                rec.setdefault("body", clean("".join(ch.itertext())))
        items.append(rec)
    return items


def short_desc(s, title):
    """Kaynağın akışta verdiği kısa tanıtım; özet yoksa gösterilir."""
    if s == title:
        return ""
    return s if len(s) <= 500 else s[:500].rsplit(" ", 1)[0] + "…"


def company(title, link, source):
    """Haber bir şirketle ya da borsayla mı ilgili?"""
    if source in ENGLISH:
        return bool(source == "CNBC" or COMPANY_EN_RE.search(title)) and not NOT_COMPANY_EN_RE.search(title + " " + link)
    t = plain(title)
    if NOT_COMPANY_RE.search(t) or OTHER_SECTION_RE.search(link):
        return False
    return bool(COMPANY_RE.search(t) or COMPANY_NAME_RE.search(title) or COMPANY_SECTION_RE.search(link))


def subjects(title):
    """Başlıkta adı geçen bilinen şirketler; "borsa günü/güne" haberleri de tek konu sayılır."""
    return {re.sub(r"^bist 100", "borsa", m).removesuffix("chat") for m in SUBJECT_RE.findall(plain(title))}


def load_feed(feed, now):
    category, source, url, filt = feed
    try:
        records = parse_feed(fetch(url))
    except Exception as e:  # tek akışın hatası diğerlerini durdurmasın
        return feed, None, f"{type(e).__name__}: {e}"
    out = []
    for r in records:
        title, link, date = r.get("title"), r.get("link", ""), r.get("date")
        if not title or not date or not link.startswith(("https://", "http://")):
            continue
        if now - date > timedelta(hours=MAX_AGE_HOURS):
            continue
        if "/kose-yazisi/" in link or "/yazarlar/" in link:  # köşe yazıları ayrı bölümde
            continue
        if category == "sirket" and not company(title, link, source):
            continue
        if category == "siyaset" and "/ekonomi/" in link and company(title, link, source):
            continue
        title = re.sub(r"\bTürkiye(?=[A-ZÇĞİÖŞÜ])", "Türkiye-", title)  # TRT akışı kısa çizgiyi yutuyor: "TürkiyeAB"
        # Ekonomi sayfasındaki ve şirketlerle ilgili haberler kelime geçmese de alınır; siyaset akışında bu ayrıcalık yok.
        known = category == "ekonomi" and (SECTION_RE.search(link) or company(title, link, source))
        if filt and not known and not KEYWORD_RE[filt].search(fold(title, category)):
            continue
        out.append({"title": title, "link": link, "source": source, "date": min(date, now),
                    "desc": short_desc(r.get("desc", ""), title), "img": r["img"]})
    return feed, out, None


def remember(items, now):
    """Akışı kısa olan sitelerin haberlerini MAX_AGE_HOURS boyunca hatırlar; akıştan düşen haber listeden de düşmesin."""
    try:
        old = json.loads(FEED_CACHE.read_text("utf-8"))
    except (OSError, ValueError):
        old = {}
    out, seen = [], {}
    for it in items:  # aynı haber sitenin iki akışında da olabilir; resmi olan akıştan tamamlanır
        if it["link"] in seen:
            seen[it["link"]]["img"] = seen[it["link"]]["img"] or it["img"]
        else:
            seen[it["link"]] = it
            out.append(it)
    for link, it in old.items():
        date = datetime.fromisoformat(it["date"])
        if link in seen:
            seen[link]["img"] = seen[link]["img"] or it["img"]
        elif now - date <= timedelta(hours=MAX_AGE_HOURS):
            out.append({**it, "date": date})
    kept = {it["link"]: {**it, "date": it["date"].isoformat()} for it in out if it["source"] in REMEMBERED}
    FEED_CACHE.parent.mkdir(exist_ok=True)
    FEED_CACHE.write_text(json.dumps(kept, ensure_ascii=False, indent=0), "utf-8")
    return out


def tokens(title, category):
    words = re.findall(r"\w+", fold(title, category))
    # İlk 5 harf, Türkçe ekleri kabaca eler.
    found = {w[:5] for w in words if len(w) > 2 and w not in STOPWORDS}
    return found - COMMON if category == "sirket" else found


def figures(title):
    """Başlıktaki sayıların tam kısmı; yıllar ve "3. çeyrek" gibi sıra sayıları sayılmaz."""
    found = {n for n in re.findall(r"(?<![\w.,])\d+(?!\.\s)", title) if not re.fullmatch(r"20[23]\d", n)}
    return found | {NUMBER_WORDS[w] for w in re.findall(r"\w+", lower_tr(title)) if w in NUMBER_WORDS}


def names(title):
    """Türkçe başlıktaki özel adların kökleri. Her kelimesi büyük harfle başlayan başlıkta ayırt edilemez, boş döner."""
    title = re.sub(r"['’]\w+", "", title)
    words = re.findall(r"[^\W\d_]+", title)
    first = set(re.findall(r"(?:^|[:.!?…\"“‘']\s*|-\s+)([^\W\d_]+)", title))  # cümle başı zaten büyük harflidir
    big = [w for w in words if w[0].isupper() and len(w) > 1]
    if len(big) > 0.6 * len(words):
        return set()
    return {lower_tr(w)[:5] for w in big if w not in first or w.isupper()} - WEAK_TR - {"tl"}


ROUTINE_RE = re.compile(r"\b(?:borsa|stocks?|wall street)", re.I)
OPEN, CLOSE = {"açıld", "başla", "güne"}, {"kapan", "kapat", "tamam"}


def same_event(a, b, category, ta=None, tb=None):
    """İki başlık aynı olayı mı anlatıyor? Kararsız kalınan yerde hayır der: iki ayrı haber, yanlış eşleşen haberden iyidir."""
    ta, tb = ta or tokens(a["title"], category), tb or tokens(b["title"], category)
    common = ta & tb
    n, share = len(common), len(common) / max(1, min(len(ta), len(tb)))
    strong = len(common - (WEAK_EN if category == "dunya" else WEAK_TR))
    routine = ROUTINE_RE.search(a["title"]) and ROUTINE_RE.search(b["title"])
    # Şirket başlığında genel kelimeler sayılmadığı için iki ortak kelime de yeter, ama başlığın çoğu olmalı.
    if not (n >= 4 and share >= 0.5 or n == 3 and (share >= 0.6 or strong == 3 and share >= 0.5) or category == "sirket" and n == 2 and share > 0.6):
        return False
    if not (strong >= 2 or n >= 3 and share >= 0.8 or routine):
        return False
    if (ta ^ tb) & ASSETS or (routine or category == "sirket") and (ta ^ tb) & PLACES:
        return False
    if routine and (ta & OPEN and tb & CLOSE or ta & CLOSE and tb & OPEN):  # açılış ile kapanış ayrı haberdir
        return False
    if abs(a["date"] - b["date"]) > timedelta(hours=8 if routine else 24):  # dünkü kapanış bugünkü kapanış değildir
        return False
    na, nb = figures(a["title"]), figures(b["title"])
    if na and nb and not na & nb:
        return False
    if category != "dunya" and not (n >= 4 and share >= 0.65):
        pa, pb = names(a["title"]), names(b["title"])
        if pa - pb and pb - pa:  # "Türkiye-AB ticareti" ile "Türkiye-Ukrayna ticareti"
            return False
    return True


def cluster(items, category):
    """Aynı olayı anlatan başlıkları gruplar."""
    groups = []
    for it in sorted(items, key=lambda x: x["date"], reverse=True):
        tk = tokens(it["title"], category)
        for g in groups:
            if same_event(g["items"][0], it, category, g["tokens"], tk):
                g["items"].append(it)
                break
        else:
            groups.append({"tokens": tk, "items": [it]})
    return groups


def separate(pools):
    """Şirket ve borsa haberlerini kendi bölümüne taşır; aynı olay iki bölümde birden çıkmaz."""
    out = {**pools, "dunya": [], "ekonomi": [], "sirket": []}
    english = [it for it in pools["sirket"] if it["source"] in ENGLISH]
    fresh = {id(it) for it in english}
    for g in cluster(pools["dunya"] + english, "dunya"):
        world = {it["source"] for it in g["items"] if id(it) not in fresh}
        # En az üç kaynağın yazdığı olay dünya gündemidir, orada kalır.
        out["sirket" if len(world) < 3 and any(id(it) in fresh for it in g["items"]) else "dunya"] += g["items"]
    for g in cluster(pools["ekonomi"] + [it for it in pools["sirket"] if it["source"] not in ENGLISH], "sirket"):
        mine = sum(company(it["title"], it["link"], it["source"]) for it in g["items"])
        out["sirket" if 2 * mine >= len(g["items"]) else "ekonomi"] += g["items"]
    for k in ("dunya", "sirket"):  # aynı haber iki akışta da olabilir
        out[k] = list({it["link"]: it for it in out[k]}.values())
    links = {it["link"] for it in out["sirket"]}
    out["siyaset"] = [it for it in pools["siyaset"] if it["link"] not in links]
    return out


def move_companies(news):
    """Başlığından anlaşılmayan şirket haberini özet sırasında yapay zekâ ayırır; o da yeni bölüme geçer."""
    moved = [n for n in news["ekonomi"] if (n.get("summary") or {}).get("area") == "şirket"]
    news["ekonomi"] = [n for n in news["ekonomi"] if n not in moved]
    news["sirket"] += moved


def rank(items, category, now):
    kw = KEYWORD_RE[CATEGORY_KEYWORDS[category]]
    # Konu sıcaklığı: aynı kelimeyi kaç ayrı kaynak kullanıyor? (yalnızca dünya)
    seen, seen_now = {}, {}
    if category == "dunya":
        for it in items:
            for t in tokens(it["title"], category) - GENERIC:
                seen.setdefault(t, set()).add(it["source"])
                if now - it["date"] <= timedelta(hours=3):
                    seen_now.setdefault(t, set()).add(it["source"])
    result = []
    for g in cluster(items, category):
        lead, by_source = g["items"][0], {}
        for it in g["items"]:
            by_source.setdefault(it["source"], it)
        age = (now - lead["date"]).total_seconds() / 3600
        hits = len(set(kw.findall(fold(lead["title"], category))))
        score = 3 * (len(by_source) - 1) + min(hits, 3) - age / 8
        if NOISE_RE.search(fold(lead["title"], category)):
            score -= 4
        front = len({i["source"] for i in g["items"] if i.get("manset")})  # kaç sitenin manşetinde
        if front:
            score += 3 + front
        # Manşetini göremediğimiz sitelerin kendi önem işareti; öne çıkarken manşet gibi sayılır.
        if any(i["source"] in SHORT_FEEDS and lower_tr(i["title"]).startswith("son dakika") for i in g["items"]):
            score += 2
            front = max(front, 1)
        topic = max(sorted(g["tokens"] & seen.keys()), key=lambda t: len(seen[t]), default=None)
        heat = 1.5 * (len(seen[topic]) - 1) if topic else 0
        result.append({
            "title": lead["title"],
            "link": lead["link"],
            "source": lead["source"],
            "date": lead["date"].isoformat(timespec="seconds"),
            "lang": "en" if category == "dunya" or lead["source"] in ENGLISH else "tr",
            "desc": lead["desc"],
            "img": next((i["img"] for i in g["items"] if i["img"]), ""),
            "others": [{"source": s, "link": i["link"], "title": i["title"]} for s, i in by_source.items() if s != lead["source"]],
            "score": score,
            # Son 3 saatte bu olayı yazan ayrı kaynak sayısı; bildirim kararında kullanılır.
            "recent": len({i["source"] for i in g["items"] if now - i["date"] <= timedelta(hours=3)}),
            "recent_topic": len(seen_now.get(topic, ())),
            "topic": topic,
            "manset": front,
            "heat": heat,
        })
    # Aynı konunun her yeni haberinde sıcaklık puanı yarılanır, liste tek konuya boğulmaz.
    picked, used = [], {}
    named = {}  # şirket bölümünde: şirket -> kaç haberi seçildi
    def repeat(x):
        return 2 * max((named.get(s, 0) for s in subjects(x["title"])), default=0) if category == "sirket" else 0
    while result and len(picked) < PER_CATEGORY + EXTRA.get(category, 0):
        best = max(result, key=lambda x: x["score"] + x["heat"] * 0.5 ** used.get(x["topic"], 0) - repeat(x))
        result.remove(best)
        best["score"] = round(best["score"] + best.pop("heat") * 0.5 ** used.get(best["topic"], 0) - repeat(best), 2)
        for s in subjects(best["title"]):
            named[s] = named.get(s, 0) + 1
        topic = best["topic"]
        used[topic] = used.get(topic, 0) + 1
        picked.append(best)
    return picked


def arrange(items, category, now):
    """En önemli LEADS haberi başa alır, sonraki OTHERS haberi yeniden eskiye dizer; artanlar yine yeniden eskiye en sona kalır.

    Önemi (0-10) özetle birlikte yapay zekâ verir. Vermediği haberde puan formülü kullanılır; formül önemi
    bilmediği için en çok 7 sayılır. Türkiye ekonomide manşetteki haber 2 puan öne geçer.
    """
    def weight(n):
        given, cap = (n.get("summary") or {}).get("importance"), REVIEW_CAP if REVIEW_RE.search(n["title"]) else 10
        if given is None:
            return min(max(n["score"], 0), 7, cap)
        age = (now - datetime.fromisoformat(n["date"])).total_seconds() / 3600
        front = n.get("manset", 0)
        return min(given, cap) + 0.5 * min(len(n["others"]), 3) + (1.5 + 0.5 * front if front else 0) - age / 12

    def alike(a, b):
        if category == "sirket" and subjects(a["title"]) & subjects(b["title"]):
            return True
        return (a.get("topic") and a["topic"] == b.get("topic")) or len(tokens(a["title"], category) & tokens(b["title"], category)) >= 2

    leads, rest = [], list(items)
    while rest and len(leads) < LEADS:  # üç sıra da aynı konuya gitmesin
        best = max(rest, key=lambda n: (weight(n) - 2 * sum(1 for l in leads if alike(n, l)), n["score"]))
        rest.remove(best)
        leads.append(best)
    rest.sort(key=lambda n: (weight(n), n["score"]), reverse=True)
    newest = lambda part: sorted(part, key=lambda n: n["date"], reverse=True)
    return leads + newest(rest[:OTHERS]) + newest(rest[OTHERS:])


def translate(items):
    """İngilizce başlıkları Türkçeye çevirir. Kota biterse başlık özgün kalır."""
    try:
        cache = json.loads(CACHE.read_text("utf-8"))
    except (OSError, ValueError):
        cache = {}
    texts = cache.get("texts", {})
    today = datetime.now(timezone.utc).date().isoformat()
    used = cache.get("used", 0) if cache.get("day") == today else 0
    error, todo = None, []
    for it in items:
        t = it["title"]
        if t in texts or t in todo:
            continue
        if used + len(t) > DAILY_CHAR_BUDGET:
            error = "günlük ücretsiz çeviri sınırı doldu"
            break
        todo.append(t)
        used += len(t)

    def one(t):
        q = urllib.parse.urlencode({"langpair": "en|tr", "q": t})
        try:
            r = json.loads(fetch("https://api.mymemory.translated.net/get?" + q))
            if str(r.get("responseStatus")) != "200" or r.get("quotaFinished"):
                raise RuntimeError(str(r.get("responseDetails") or "kota doldu"))
            return t, clean(r["responseData"]["translatedText"]), None
        except Exception as e:
            return t, None, f"çeviri servisi yanıt vermedi ({e})"

    # Ücretsiz servisi yormamak için en fazla 4 eşzamanlı istek.
    with ThreadPoolExecutor(4) as ex:
        for t, tr, err in ex.map(one, todo):
            if tr:
                texts[t] = tr
            error = error or err
    for it in items:
        if texts.get(it["title"]):
            it["title_tr"] = texts[it["title"]]
    CACHE.parent.mkdir(exist_ok=True)
    recent = dict(list(texts.items())[-1500:])
    CACHE.write_text(json.dumps({"day": today, "used": used, "texts": recent}, ensure_ascii=False, indent=0), "utf-8")
    return error


def write_standalone(data):
    """Stil, betik ve veriyi tek HTML dosyasında birleştirir; önizlemede ve çift tıklamayla açılır."""
    site = ROOT / "site"
    page = (site / "index.html").read_text("utf-8")
    payload = json.dumps(data).replace("<", "\\u003c")  # başlıktaki "</script>" sayfayı bozamasın
    market = site / "data" / "piyasa.js"
    parts = {
        '<link rel="stylesheet" href="style.css">': "<style>\n" + (site / "style.css").read_text("utf-8") + "</style>",
        '<script src="veri.js"></script>': "<script>\n" + (market.read_text("utf-8") if market.exists() else "") + "</script>\n<script>\n"
                                           + (site / "veri.js").read_text("utf-8") + "</script>",
        '<script src="app.js"></script>': f"<script>window.NEWS = {payload};</script>\n<script>\n"
                                          + (site / "app.js").read_text("utf-8") + "</script>",
    }
    for old, new in parts.items():
        if old not in page:
            raise RuntimeError(f"index.html içinde bulunamadı: {old}")
        page = page.replace(old, new)
    STANDALONE.write_text(page, "utf-8")


def main():
    now = datetime.now(timezone.utc)
    with ThreadPoolExecutor(12) as ex:
        results = list(ex.map(lambda f: load_feed(f, now), FEEDS))
    pools, failed = {"dunya": [], "ekonomi": [], "siyaset": [], "sirket": []}, []
    for (category, source, url, _), items, err in results:
        print(f"{category:8} {source:16} {'HATA ' + err if err else len(items)}")
        if err:
            failed.append(source)
        else:
            pools[category].extend(items)
    if not any(pools.values()):
        sys.exit("Hiç haber alınamadı, önceki veri korunuyor.")
    pools["ekonomi"] = remember(pools["ekonomi"] + [it for it in pools["sirket"] if it["source"] not in ENGLISH], now)
    pools["sirket"] = [it for it in pools["sirket"] if it["source"] in ENGLISH]
    failed += manset.mark(pools["ekonomi"], fetch)
    pools = separate(pools)
    news = {k: rank(v, k, now) for k, v in pools.items()}
    resim.fill([n for lst in news.values() for n in lst])
    news["yazarlar"], failed_columns = yazarlar.collect(fetch, parse_feed, now)
    failed += failed_columns
    summary_warn = ozet.summarize(news)
    if summary_warn:
        print("ÖZET:", summary_warn)
    # Özetle birlikte başlığı çevrilmeyenler için yedek çeviri.
    english = [n for k in pools for n in news[k] if n["lang"] == "en"]
    warn = translate([n for n in english if "title_tr" not in n])
    if warn:
        print("ÇEVİRİ:", warn)
    for n in news["yazarlar"]:
        n.pop("_body", None)
    for n in english:
        original = f"{n['title']} {n['desc']}"
        n["title_tr"] = ozet.fix_strike(n.get("title_tr"), original) or n["title"]
        if "summary" in n:
            s = n["summary"]
            n["summary"] = {**s, "text": ozet.fix_strike(s["text"], original), "impact": ozet.fix_strike(s["impact"], original),
                            "facts": [ozet.fix_strike(f, original) for f in s["facts"]]}
    move_companies(news)
    for category in pools:
        news[category] = arrange(news[category], category, now)
    note = bildirim.decide(news, now)
    if note:
        print("BİLDİRİM:", note["title"], "|", note["body"].replace("\n", " "))
    for lst in news.values():
        for n in lst:
            for k in ("recent", "recent_topic", "topic", "manset"):
                n.pop(k, None)
            (n.get("summary") or {}).pop("area", None)
    hisse.attach(news, hisse.refresh(fetch, ozet.allowed, now))
    data = {"updated": now.isoformat(timespec="seconds"), "failed": sorted(set(failed)), "translation_warning": warn,
            "summary_warning": summary_warn, "news": news}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text("window.NEWS = " + json.dumps(data) + ";\n", "utf-8")
    tmp.replace(OUT)
    write_standalone(data)
    print({k: len(v) for k, v in news.items()}, "->", OUT)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
