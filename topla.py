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
import ozet
import manset
import resim
import yazarlar

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "site" / "data" / "news.js"
CACHE = ROOT / "cache" / "ceviri.json"
FEED_CACHE = ROOT / "cache" / "akis.json"
SHORT_FEEDS = {"Dünya", "Ekonomim"}  # akışı yalnızca son 5-10 saati tutan siteler
STANDALONE = ROOT / "piyasa-gunlugu.html"

MAX_AGE_HOURS = 36
LEADS, OTHERS = 3, 20  # "Öne çıkanlar" ve "Diğer haberler" sayısı; site/app.js ile aynı olmalı
PER_CATEGORY = LEADS + OTHERS
EXTRA = {"ekonomi": 20}  # "daha göster" düğmesinin arkasındaki haber sayısı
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
    ("siyaset", "Cumhuriyet", "https://www.cumhuriyet.com.tr/rss/siyaset", None),
    ("siyaset", "AA", "https://www.aa.com.tr/tr/rss/default?cat=guncel", "siyaset_tr"),
    ("siyaset", "TRT Haber", "https://www.trthaber.com/gundem_articles.rss", "siyaset_tr"),
    ("siyaset", "NTV", "https://www.ntv.com.tr/turkiye.rss", "siyaset_tr"),
    ("siyaset", "Hürriyet", "https://www.hurriyet.com.tr/rss/gundem", "siyaset_tr"),
    ("siyaset", "Sözcü", "https://www.sozcu.com.tr/feeds-rss-category-gundem", "siyaset_tr"),
]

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
KEYWORD_RE = {k: re.compile(r"(?<!\w)(?:" + v + ")", re.I) for k, v in KEYWORDS.items()}
# Başlığında bu kelimeler geçmese de sitenin kendi ekonomi ve finans bölümündeki haber alınır.
SECTION_RE = re.compile(r"^https://www\.(?:dunya|ekonomim)\.com/(?:ekonomi|finans|emtia|kuresel-ekonomi)/")
CATEGORY_KEYWORDS = {"dunya": "piyasa_en", "ekonomi": "ekonomi_tr", "siyaset": "siyaset_tr"}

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
        if filt and not KEYWORD_RE[filt].search(fold(title, category)) and not SECTION_RE.search(link):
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
    kept = {it["link"]: {**it, "date": it["date"].isoformat()} for it in out if it["source"] in SHORT_FEEDS}
    FEED_CACHE.parent.mkdir(exist_ok=True)
    FEED_CACHE.write_text(json.dumps(kept, ensure_ascii=False, indent=0), "utf-8")
    return out


def tokens(title, category):
    words = re.findall(r"\w+", fold(title, category))
    # İlk 5 harf, Türkçe ekleri kabaca eler.
    return {w[:5] for w in words if len(w) > 2 and w not in STOPWORDS}


def cluster(items, category):
    """Aynı olayı anlatan başlıkları gruplar."""
    groups = []
    for it in sorted(items, key=lambda x: x["date"], reverse=True):
        tk = tokens(it["title"], category)
        for g in groups:
            common = len(tk & g["tokens"])
            if common >= 3 and common / max(1, min(len(tk), len(g["tokens"]))) >= 0.5:
                g["items"].append(it)
                break
        else:
            groups.append({"tokens": tk, "items": [it]})
    return groups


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
            "lang": "en" if category == "dunya" else "tr",
            "desc": lead["desc"],
            "img": next((i["img"] for i in g["items"] if i["img"]), ""),
            "others": [{"source": s, "link": i["link"]} for s, i in by_source.items() if s != lead["source"]],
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
    while result and len(picked) < PER_CATEGORY + EXTRA.get(category, 0):
        best = max(result, key=lambda x: x["score"] + x["heat"] * 0.5 ** used.get(x["topic"], 0))
        result.remove(best)
        best["score"] = round(best["score"] + best.pop("heat") * 0.5 ** used.get(best["topic"], 0), 2)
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
    pools, failed = {"dunya": [], "ekonomi": [], "siyaset": []}, []
    for (category, source, url, _), items, err in results:
        print(f"{category:8} {source:16} {'HATA ' + err if err else len(items)}")
        if err:
            failed.append(source)
        else:
            pools[category].extend(items)
    if not any(pools.values()):
        sys.exit("Hiç haber alınamadı, önceki veri korunuyor.")
    pools["ekonomi"] = remember(pools["ekonomi"], now)
    failed += manset.mark(pools["ekonomi"], fetch)
    news = {k: rank(v, k, now) for k, v in pools.items()}
    resim.fill([n for lst in news.values() for n in lst])
    news["yazarlar"], failed_columns = yazarlar.collect(fetch, parse_feed, now)
    failed += failed_columns
    summary_warn = ozet.summarize(news)
    if summary_warn:
        print("ÖZET:", summary_warn)
    # Özetle birlikte başlığı çevrilmeyenler için yedek çeviri.
    warn = translate([n for n in news["dunya"] if "title_tr" not in n])
    if warn:
        print("ÇEVİRİ:", warn)
    for n in news["yazarlar"]:
        n.pop("_body", None)
    for n in news["dunya"]:
        original = f"{n['title']} {n['desc']}"
        n["title_tr"] = ozet.fix_strike(n.get("title_tr"), original) or n["title"]
        if "summary" in n:
            s = n["summary"]
            n["summary"] = {**s, "text": ozet.fix_strike(s["text"], original), "impact": ozet.fix_strike(s["impact"], original),
                            "facts": [ozet.fix_strike(f, original) for f in s["facts"]]}
    for category in pools:
        news[category] = arrange(news[category], category, now)
    note = bildirim.decide(news, now)
    if note:
        print("BİLDİRİM:", note["title"], "|", note["body"].replace("\n", " "))
    for lst in news.values():
        for n in lst:
            for k in ("recent", "recent_topic", "topic", "manset"):
                n.pop(k, None)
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
