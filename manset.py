"""Türkiye ekonomi sayfası için Bloomberg HT ana sayfa manşetini okur ve oradaki haberleri işaretler.

Dünya ve Ekonomim ana sayfalarını GitHub sunucularına kapalı tutuyor (403); zorlanmaz, akışları kullanılır.
"""
import html
import re
import urllib.parse

import ozet

PAGES = {"Bloomberg HT": "https://www.bloomberght.com/"}
MOST = 20


def links(page, base):
    """Manşetteki haber bağlantıları, sitedeki sırayla."""
    start = page.find('data-widget-type="headline"')
    if start < 0:
        return []
    end = page.find("data-widget-type=", start + 20)
    out = []
    for href in re.findall(r"<a\b[^>]*\bhref=\"([^\"]+)\"", page[start:end if end > 0 else start + 30000]):
        link = urllib.parse.urljoin(base, html.unescape(href)).split("?")[0].split("#")[0]
        if urllib.parse.urlsplit(link).netloc == urllib.parse.urlsplit(base).netloc and link not in out:
            out.append(link)
    return out[:MOST]


def mark(items, fetch, robots_for=ozet.robots_for):
    """Manşetteki haberlere "manset" işareti koyar. Manşeti alınamayan siteleri verir."""
    failed = []
    for source, base in PAGES.items():
        robots, found = robots_for(urllib.parse.urlsplit(base).netloc), []
        if robots.allow_all or robots.can_fetch(ozet.UA, base):
            try:
                found = links(fetch(base).decode("utf-8", "replace"), base)
            except Exception as e:
                print(f"manşet   {source:16} HATA {type(e).__name__}: {e}")
        if not found:
            failed.append(source + " manşeti")
        marked = [it for it in items if it["link"].split("?")[0] in found]
        for it in marked:
            it["manset"] = True
        print(f"manşet   {source:16} {len(found)} haber, {len(marked)} eşleşti")
    return failed
