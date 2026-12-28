"""Ekonomi yazarlarının köşe yazılarını toplar. Siyaset yazarları alınmaz.

Genel gazetelerde yazarlar karışık olduğu için ekonomi yazarları tek tek seçilir.
A Haber ve aynı gruptaki yayınlar (Sabah, Takvim, A Para, Yeni Asır, ATV) kullanıcının isteğiyle kaynak değildir.
"""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

CACHE = Path(__file__).resolve().parent / "cache" / "yazilar.json"
MAX_AGE_DAYS = 4   # pazartesi sabahı cuma yazıları da görünsün
MAX_ITEMS = 50

# (kaynak, akış, yazarlar). Yazar listesi yoksa akıştaki herkes alınır (ekonomi gazeteleri).
# Listede anahtar, yazı bağlantısında geçen yazar adıdır.
SOURCES = [
    ("Ekonomim", "https://www.ekonomim.com/rss/yazarlar", None),
    ("Dünya", "https://www.dunya.com/rss/yazarlar", None),
    ("Habertürk", "https://www.haberturk.com/rss/yazarlar.xml", {"abdurrahman-yildirim": "Abdurrahman Yıldırım"}),
    ("Hürriyet", "https://www.hurriyet.com.tr/rss/yazarlar", {
        "noyan-dogan": "Noyan Doğan", "zeynel-balci": "Zeynel Balcı", "yasemin-salih": "Yasemin Salih",
        "sefer-levent": "Sefer Levent"}),
    ("Cumhuriyet", "https://www.cumhuriyet.com.tr/rss/yazarlar", {
        "oztin-akguc": "Öztin Akgüç", "jale-ozgenturk": "Jale Özgentürk", "nergis-simsek": "Nergis Şimşek",
        "erinc-yeldan": "Erinç Yeldan", "sehriban-kirac": "Şehriban Kıraç"}),
    ("mahfiegilmez.com", "https://www.mahfiegilmez.com/feeds/posts/default", {"mahfiegilmez": "Mahfi Eğilmez"}),
]
# Ekonomi gazetelerinde siyaset ve dış politika yazanlar.
NOT_ECONOMY = {"Zeynep Gürcanlı"}


def name_case(s):
    """"Alaattin AKTAŞ" -> "Alaattin Aktaş"."""
    return " ".join(w[0] + w[1:].replace("İ", "i").replace("I", "ı").lower() if len(w.strip(".")) > 1 and w.isupper() else w
                    for w in s.split())


def author_of(rec, only):
    if only is None:
        name = name_case(rec.get("author", ""))
        return "" if name in NOT_ECONOMY else name
    return next((name for slug, name in only.items() if slug in rec["link"]), "")


def portrait(url):
    """Yazar fotoğrafları karedir; yatay kırpılırsa yüz kesilir. Fotoğrafı olmayanın genel görseli atılır."""
    return "" if "/default." in url else url.replace("/Cw320h180q90gc/", "/Cw200h200q90gc/")


def load(source, fetch, parse_feed, now):
    name, url, only = source
    try:
        records = parse_feed(fetch(url))
    except Exception as e:
        print(f"yazarlar {name:16} HATA {type(e).__name__}: {e}")
        return None
    out = []
    for r in records:
        title, date = r.get("title"), r.get("date")
        if not title or not date or not re.match(r"https?://", r.get("link", "")):
            continue
        author = author_of(r, only)
        if author:
            body = r.get("body", "")
            desc = r.get("desc") or body
            out.append({"title": title, "link": r["link"], "source": name, "author": author, "date": min(date, now).isoformat(timespec="seconds"),
                        "lang": "tr", "desc": desc if len(desc) <= 300 else desc[:300].rsplit(" ", 1)[0] + "…",
                        "img": portrait(r["img"]), "others": [], "_body": body})
    print(f"yazarlar {name:16} {len(out)}")
    return out


def collect(fetch, parse_feed, now):
    """Yazıları yeniden eskiye verir. Akışlar yalnızca son yazıları tuttuğu için öncekiler önbellekten eklenir."""
    try:
        items = {it["link"]: it for it in json.loads(CACHE.read_text("utf-8"))}
    except (OSError, ValueError):
        items = {}
    failed = []
    with ThreadPoolExecutor(6) as ex:
        for source, got in zip(SOURCES, ex.map(lambda s: load(s, fetch, parse_feed, now), SOURCES)):
            if got is None:
                failed.append(source[0])
            for it in got or []:
                items[it["link"]] = it
    fresh = [it for it in items.values() if now - datetime.fromisoformat(it["date"]) <= timedelta(days=MAX_AGE_DAYS)]
    fresh = sorted(fresh, key=lambda it: it["date"], reverse=True)[:MAX_ITEMS]
    CACHE.parent.mkdir(exist_ok=True)
    # Yazının kendisi (_body) depoya yazılmaz; yalnızca başlık, bağlantı ve kısa tanıtım.
    CACHE.write_text(json.dumps([{k: v for k, v in it.items() if k != "_body"} for it in fresh], ensure_ascii=False, indent=0), "utf-8")
    return fresh, failed
