"""Çalıştırma: python -m unittest"""
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

import manset
import topla

NOW = datetime(2026, 12, 29, 18, tzinfo=timezone.utc)
B = "https://www.bloomberght.com/"
HOME = ('<a href="/menu-1"></a><div data-widget-type="headline"><a class="x" href="/faiz-3?utm=1"></a><a href="/faiz-3"></a><a href="https://reklam.test/r"></a>'
        '<a href="/petrol-5"></a></div><div data-widget-type="list"><a href="/liste-4"></a></div>')


def item(title, link, source="Bloomberg HT", hours=1):
    return {"title": title, "link": link, "source": source, "date": NOW - timedelta(hours=hours), "desc": "", "img": ""}


@mock.patch("builtins.print")
class Manset(unittest.TestCase):
    def test_baglantilar(self, _):
        self.assertEqual(manset.links(HOME, B), [B + "faiz-3", B + "petrol-5"])
        self.assertEqual(manset.links("<p>manşet yok</p>", B), [])

    def test_manset_isaretlenir(self, _):
        items = [item("Faiz", B + "faiz-3?x=1"), item("Liste", B + "liste-4")]
        self.assertEqual(manset.mark(items, lambda u: HOME.encode(), lambda h: SimpleNamespace(allow_all=True)), [])
        self.assertEqual([i.get("manset", False) for i in items], [True, False])

    def test_izin_vermeyen_ya_da_acilmayan_site_haberleri_bozmaz(self, _):
        asked, items = [], [item("Faiz", B + "faiz-3")]
        closed = lambda host: SimpleNamespace(allow_all=False, can_fetch=lambda ua, u: False)
        self.assertEqual(manset.mark(items, asked.append, closed), ["Bloomberg HT manşeti"])
        self.assertEqual(manset.mark(items, mock.Mock(side_effect=OSError), lambda h: SimpleNamespace(allow_all=True)), ["Bloomberg HT manşeti"])
        self.assertEqual((asked, items[0].get("manset")), ([], None))

    def test_manset_one_gecer(self, _):
        a, b = item("Borsa güne yükselişle başladı", "l1", "AA"), {**item("Bakanlık akaryakıt kararını duyurdu", "l2", hours=6), "manset": True}
        self.assertEqual([n["title"][:5] for n in topla.rank([a, b], "ekonomi", NOW)], ["Bakan", "Borsa"])
        n = lambda title, importance, front: {"title": title, "link": title, "source": "AA", "date": NOW.isoformat(), "others": [], "score": 0, "topic": None,
                                              "manset": front, "summary": {"importance": importance}}
        self.assertEqual([x["title"] for x in topla.arrange([n("Düz", 6, 0), n("Manşet", 5, 1), n("TCMB kararı", 9, 0)], "ekonomi", NOW)], ["TCMB kararı", "Manşet", "Düz"])


if __name__ == "__main__":
    unittest.main()
