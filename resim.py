"""Haberlerin küçük resim adreslerini bulur.

Resimler indirilmez ve depoya kopyalanmaz; sayfa onları kaynağın kendi adresinden gösterir.
"""
import html
import json
import re
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import ozet

CACHE = Path(__file__).resolve().parent / "cache" / "resim.json"
KEEP = 600
MIN_WIDTH = 200  # liste resmi 120px; keskin ekranda iki katı gerekir
# Akışında resim vermeyen ama haber sayfasında veren kaynaklar.
# Fed ve ECB her sayfada aynı kurumsal görseli kullandığı için burada yok.
FROM_PAGE = {"CNBC"}

# Kaynağın kendi sunduğu küçük boylar: iPad'de gereksiz veri inmesin.
SMALLER = [
    (r"^(https://images\.(?:wsj|mktw)\.net/im-\d+)(?:\?.*)?$", r"\1?width=300&height=200"),
    (r"^(https://images\.ntv\.com\.tr/[^?]+)(?:\?.*)?$", r"\1?width=300&format=webp"),
    (r"^(https://image\.dunya\.com/rcman/)Cw\d+h\d+q\d+gc/", r"\1Cw320h180q90gc/"),
    (r"^(https://img\.ekonomim\.com/rcman/)Cw\d+h\d+q\d+gc/", r"\1Cw320h180q90gc/"),
    (r"^(https://img\.ekonomim\.com/)storage/", r"\1rcman/Cw320h180q90gc/storage/"),
    (r"^(https://cdnuploads\.aa\.com\.tr/.*/thumbs)_b_c_", r"\1_s_c_"),
    (r"^(https://image\.cnbcfm\.com/.*[?&]w=)\d+(&h=)\d+", r"\g<1>300\g<2>169"),
]


def safe(url):
    """Yalnızca https adresi kabul edilir; küçük boyu varsa ona çevrilir."""
    url = re.sub(r"^http://", "https://", html.unescape(url or "").strip())
    if not re.match(r"https://[^\s\"'<>\\]+$", url):
        return ""
    for pattern, new in SMALLER:
        url = re.sub(pattern, new, url)
    return url


def from_feed(entry):
    """Akış öğesindeki resimlerden listeye en uygun olanı seçer."""
    found = []
    for el in entry.iter():
        name = el.tag.rsplit("}", 1)[-1]
        if name in ("content", "thumbnail", "enclosure"):
            url, kind = el.get("url"), el.get("type") or el.get("medium") or "image"
            if not url or not kind.startswith("image"):
                continue
        elif name == "image":
            url = el.text
        else:
            continue
        width = el.get("width") or ""
        url = safe(url)
        if url:
            found.append((name, int(width) if width.isdigit() else 0, url))
    if not found:  # bazı akışlar resmi tanıtım metninin içinde verir
        for el in entry:
            if el.tag.rsplit("}", 1)[-1] == "description":
                m = re.search(r"<img\b[^>]*\bsrc=[\"']([^\"']+)", el.text or "")
                return safe(m.group(1)) if m else ""
    big = [f for f in found if f[1] >= MIN_WIDTH]
    if big:
        return min(big, key=lambda f: f[1])[2]
    return next((u for n, _, u in found if n == "thumbnail"), found[0][2] if found else "")


def from_page(page):
    m = re.search(r"<meta\b[^>]*\bproperty=[\"']og:image[\"'][^>]*>", page)
    m = m and re.search(r"\bcontent=[\"']([^\"']+)", m.group(0))
    return safe(m.group(1)) if m else ""


def fill(items):
    """Akışında resim olmayan haberlerin resmini haber sayfasından tamamlar."""
    try:
        cache = json.loads(CACHE.read_text("utf-8"))
    except (OSError, ValueError):
        cache = {}
    todo = [it for it in items if not it["img"] and it["source"] in FROM_PAGE and it["link"] not in cache]
    hosts = {urllib.parse.urlsplit(it["link"]).netloc for it in todo}

    def one(it):
        rp = robots[urllib.parse.urlsplit(it["link"]).netloc]
        if not (rp.allow_all or rp.can_fetch(ozet.UA, it["link"])):
            return None
        try:
            req = urllib.request.Request(it["link"], headers={"User-Agent": ozet.UA})
            with urllib.request.urlopen(req, timeout=12) as r:
                return from_page(r.read(300_000).decode("utf-8", "replace"))
        except Exception:
            return None  # sonraki saatte yeniden denenir

    with ThreadPoolExecutor(6) as ex:
        robots = dict(zip(hosts, ex.map(ozet.robots_for, hosts)))
        for it, url in zip(todo, ex.map(one, todo)):
            if url is not None:
                cache[it["link"]] = url
    for it in items:
        it["img"] = it["img"] or safe(cache.get(it["link"]))
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps(dict(list(cache.items())[-KEEP:]), ensure_ascii=False, indent=0), "utf-8")
