"""Türkiye ekonomi sayfası için Dünya, Bloomberg HT ve Ekonomim'in ana sayfa manşetlerini okur.

Akışlar yalnızca son birkaç saatin haberini tuttuğu için manşette kalan daha eski haberlerin başlığı ve saati
haberin kendi sayfasından alınır. Erişime izin vermeyen site zorlanmaz.
"""
import html
import json
import re
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import ozet
import resim

CACHE = Path(__file__).resolve().parent / "cache" / "manset.json"
PAGES = {"Dünya": "https://www.dunya.com/", "Bloomberg HT": "https://www.bloomberght.com/", "Ekonomim": "https://www.ekonomim.com/"}
MOST = 20     # site başına manşet
MAX_NEW = 15  # site başına, bir çalışmada açılan haber sayfası
PAUSE = 0.5
KEEP = 300
# Manşete giren ama ekonomi haberi olmayan bölümler; köşe yazıları kendi sayfasında.
SKIP = re.compile(r"/(?:spor|magazin|yasam|saglik|kultur-sanat|video|kose-yazisi|yazarlar)/")


def links(page, base):
    """Manşetteki haber bağlantıları, sitedeki sırayla. Reklamlar başka siteye gittiği için elenir."""
    start = page.find('data-widget-type="headline"')  # Bloomberg HT
    if start >= 0:
        end = page.find("data-widget-type=", start + 20)
        tags = re.findall(r"<a\b[^>]*>", page[start:end if end > 0 else start + 30000])
    else:  # Dünya ve Ekonomim: manset-1, manset-2, ... Sayfanın altındaki ikinci dizi aynı numaraları tekrarlar.
        first = {}
        for tag in re.findall(r"<a\b[^>]*>", page):
            m = re.search(r"\bclass=\"[^\"]*\bmanset-(\d+)\b", tag)
            if m:
                first.setdefault(m.group(1), tag)
        tags = first.values()
    out = []
    for tag in tags:
        m = re.search(r"\bhref=\"([^\"]+)\"", tag)
        link = urllib.parse.urljoin(base, html.unescape(m.group(1))).split("?")[0].split("#")[0] if m else ""
        same = urllib.parse.urlsplit(link).netloc == urllib.parse.urlsplit(base).netloc
        if same and urllib.parse.urlsplit(link).path.strip("/") and not SKIP.search(link) and link not in out:
            out.append(link)
    return out[:MOST]


def meta(page, name):
    for tag in re.findall(r"<meta\b[^>]*>", page):
        if re.search(rf"\b(?:property|name)=[\"']{re.escape(name)}[\"']", tag):
            m = re.search(r"\bcontent=\"([^\"]*)\"|\bcontent='([^']*)'", tag)
            return ozet.clean(m.group(1) or m.group(2)) if m else ""
    return ""


def article(page):
    """Haber sayfasından başlık, saat, tanıtım ve resim."""
    published = re.search(r'"datePublished"\s*:\s*"([^"]+)"', page)
    return {"title": re.sub(r"\s+[-|]\s+(?:Dünya Gazetesi|Ekonomim|Bloomberg HT)$", "", meta(page, "og:title")),
            "date": meta(page, "article:published_time") or meta(page, "datePublished") or (published.group(1) if published else ""),
            "desc": meta(page, "og:description"), "img": resim.from_page(page)}


def load(source, fetch, known, robots_for):
    """Sitenin manşet bağlantılarını ve bilinmeyenlerin bilgilerini verir. known: başlığı ve saati zaten bilinen bağlantılar."""
    base = PAGES[source]
    robots = robots_for(urllib.parse.urlsplit(base).netloc)
    allowed = lambda u: robots.allow_all or robots.can_fetch(ozet.UA, u)
    if not allowed(base):
        return None, {}
    try:
        found = links(fetch(base).decode("utf-8", "replace"), base)
    except Exception as e:
        print(f"manşet   {source:16} HATA {type(e).__name__}: {e}")
        return None, {}
    new = {}
    for link in [l for l in found if l not in known and allowed(l)][:MAX_NEW]:
        time.sleep(PAUSE)
        try:
            new[link] = article(fetch(link).decode("utf-8", "replace"))
        except Exception as e:
            if getattr(e, "code", None) in (401, 403, 429):  # site istemiyor; bu çalışmada bir daha sorulmaz
                break
    print(f"manşet   {source:16} {len(found)} haber, {len(new)} yeni")
    return found or None, new


def add(items, fetch, build, robots_for=ozet.robots_for):
    """Manşetteki haberleri işaretler, akışta olmayanları ekler. build(kaynak, bağlantı, bilgi) haber ya da None döner.

    Manşeti alınamayan siteleri verir.
    """
    try:
        cache = json.loads(CACHE.read_text("utf-8"))
    except (OSError, ValueError):
        cache = {}
    here = {it["link"].split("?")[0]: it for it in items}
    known = set(here) | set(cache)
    with ThreadPoolExecutor(len(PAGES)) as ex:
        results = list(ex.map(lambda s: load(s, fetch, known, robots_for), PAGES))
    failed = []
    for source, (found, new) in zip(PAGES, results):
        cache.update(new)
        if found is None:
            failed.append(source + " manşeti")
        for link in found or []:
            it = here.get(link)
            if it:  # akıştan düşünce sayfası yeniden açılmasın
                cache[link] = {"title": it["title"], "date": it["date"].isoformat(), "desc": it["desc"], "img": it["img"]}
            elif link in cache:
                it = build(source, link, cache[link])
                if it:
                    items.append(it)
                    here[link] = it
            if it:
                it["manset"] = True
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps(dict(list(cache.items())[-KEEP:]), ensure_ascii=False, indent=0), "utf-8")
    return failed
