"""Takvim sekmesi: önemli verilerin açıklanma günleri ve merkez bankası kararları (piyasa.js içinde "takvim").

Veri tarihleri kurumların kendi takvimlerinden günde bir kez okunur ve cache/takvim.json'da saklanır; bir kaynak
açılmazsa son okunan tarihler kalır. Okunmaya kapalı olan ya da yılda bir kez duyurulan tarihler (merkez bankaları,
ABD Çalışma Bakanlığı) aşağıda elle yazılıdır ve her yıl sonunda yenilenmelidir. Bütün saatler Türkiye saatidir.
"""
import html
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import kaynaklar as k

CACHE = Path(__file__).parent / "cache" / "takvim.json"
START = date(2026, 10, 1)  # saklanan ilk gün; ekranda içinde bulunulan ay ve önceki iki ay görünür
MONTHS = "Ocak Şubat Mart Nisan Mayıs Haziran Temmuz Ağustos Eylül Ekim Kasım Aralık".split()
ENGLISH = "January February March April May June July August September October November December".split()

# --- Elle yazılan tarihler (gün.ay) ---

YEAR = 2027
BANKS = [  # ülke kodu, ad, karar saati ve saat dilimi (saat yoksa açıklama), karar günleri
    ("TR", "TCMB", "14:00", "TR", "21.1 18.3 22.4 10.6 22.7 16.9 21.10 16.12"),
    ("US", "Fed", "14:00", "ET", "27.1 17.3 28.4 9.6 28.7 15.9 27.10 17.11"),
    ("XM", "ECB", "14:15", "CET", "4.2 18.3 29.4 10.6 22.7 9.9 28.10 16.12"),
    ("GB", "İngiltere", "12:00", "UK", "4.2 18.3 29.4 17.6 29.7 16.9 4.11 16.12"),
    ("JP", "Japonya", "sabah", "", "22.1 18.3 28.4 11.6 22.7 22.9 29.10 17.12"),
    ("CH", "İsviçre", "09:30", "CET", "18.3 24.6 23.9 16.12"),
    ("CA", "Kanada", "09:45", "ET", "27.1 3.3 28.4 2.6 21.7 8.9 27.10 8.12"),
    ("AU", "Avustralya", "14:30", "SYD", "9.2 23.3 4.5 22.6 10.8 21.9 2.11 14.12"),
    ("BR", "Brezilya", "gece", "", "27.1 17.3 28.4 16.6 4.8 22.9 27.10 8.12"),
    ("MX", "Meksika", "13:00", "MX", "11.2 18.3 6.5 24.6 12.8 23.9 4.11 16.12"),
    ("IN", "Hindistan", "sabah", "", "5.2"),
    ("KR", "Güney Kore", "sabah", "", "14.1 25.2 9.4 27.5 15.7 26.8 15.10 25.11"),
    ("ZA", "Güney Afrika", "gün içi", "", "28.1 18.3 27.5 22.7 29.9 25.11"),
    ("RU", "Rusya", "13:30", "TR", "12.2 19.3 30.4 11.6 30.7 10.9 22.10 17.12"),
]
# Geçen yılın gerçekleşen günleri. Yıl sonunda: YEAR ve yukarıdaki listeler yenilenir, biten yılın son çeyreği buraya yazılır.
EARLIER = 2026
PAST_BANKS = {"TR": "22.10 10.12", "US": "28.10 9.12", "XM": "29.10 17.12", "GB": "5.11 17.12", "JP": "30.10 18.12", "CH": "10.12", "CA": "28.10 9.12", "AU": "3.11 8.12",
              "BR": "4.11 9.12", "MX": "5.11 17.12", "IN": "7.10 4.12", "KR": "22.10 26.11", "ZA": "19.11", "RU": "23.10 18.12"}
PAST = {"us_cpi": "14.10 10.11 10.12", "us_jobs": "2.10 6.11 4.12", "us_retail": "15.10 17.11 16.12", "jp_gdp": "16.11", "tr_report": "12.11"}
# İlk açıklanan değerler (BLS, BEA ve Census bültenleri). Sonrakileri piyasa.py kendisi saklar.
FIRST = {"us_nfp": {"2026-09-01": 29, "2026-10-01": 165}, "us_gdp": {"2026-07-01": 3.4}, "us_retail": {"2026-09-01": 0.8, "2026-10-01": 0.2}}
BANK_NOTES = {"IN": "Nisan ve sonrası henüz açıklanmadı.", "MX": "Basına göre bu yılki toplantılardan birinde faiz kararı alınmayacak; hangisi olduğu açıklanmadı."}
NEXT = {"tr_cpi": "4.1", "tr_ppi": "4.1", "tr_ip": "8.1", "tr_gdp": "1.3"}  # TÜİK bültenlerindeki "bir sonraki yayın" tarihleri; 2027 listesi çıkınca kullanılmaz
REPORT = "11.2 13.5 12.8 18.11"                            # TCMB Enflasyon Raporu
# Türkiye'de hafta içine gelen tatiller, yarım günler dahil (bayramlar: 8-11 Mart, 17-19 Mayıs)
HOLIDAYS = "1.1 8.3 9.3 10.3 11.3 23.4 17.5 18.5 19.5 15.7 30.8 28.10 29.10"
US_CPI = "13.1 11.2 10.3 13.4 12.5 10.6 14.7 11.8 14.9 14.10 10.11 10.12"
US_JOBS = "8.1 5.2 5.3 2.4 7.5 4.6 2.7 6.8 3.9 8.10 5.11 3.12"

# Veri türleri: bölge, yıl görünümündeki adı ve Veriler sekmesindeki karşılıkları. "year" olanlar yıl görünümünde de yer alır.
KINDS = {
    "tr_cpi": {"area": "Türkiye", "name": "Türkiye TÜFE", "ids": ["tr_cpi", "tr_cpi_m", "tr_core"], "year": True},
    "tr_ppi": {"area": "Türkiye", "name": "Türkiye Yİ-ÜFE", "ids": ["tr_ppi"]},
    "tr_gdp": {"area": "Türkiye", "name": "Türkiye büyüme", "ids": ["tr_gdp"], "year": True},
    "tr_ip": {"area": "Türkiye", "name": "Türkiye sanayi üretimi", "ids": ["tr_ip"], "year": True},
    "tr_jobless": {"area": "Türkiye", "name": "Türkiye işsizlik", "ids": ["tr_jobless"], "year": True},
    "tr_ca": {"area": "Türkiye", "name": "Türkiye cari denge", "ids": ["tr_ca"], "year": True},
    "tr_budget": {"area": "Türkiye", "name": "Türkiye bütçe dengesi", "ids": ["tr_budget"]},
    "tr_week": {"area": "Türkiye", "name": "TCMB haftalık verileri", "ids": ["tr_gross", "tr_net_x", "tr_dth", "tr_flow"]},
    "tr_report": {"area": "Türkiye", "name": "TCMB Enflasyon Raporu", "ids": [], "year": True},
    "us_cpi": {"area": "ABD", "name": "ABD TÜFE", "ids": ["us_cpi", "us_core", "us_core_m"], "year": True},
    "us_jobs": {"area": "ABD", "name": "ABD istihdam", "ids": ["us_nfp", "us_jobless"], "year": True},
    "us_pce": {"area": "ABD", "name": "ABD çekirdek PCE", "ids": ["us_pce"], "year": True},
    "us_gdp": {"area": "ABD", "name": "ABD büyüme (öncü)", "ids": ["us_gdp"], "year": True},
    "us_retail": {"area": "ABD", "name": "ABD perakende satışlar", "ids": ["us_retail"], "year": True},
    "us_ip": {"area": "ABD", "name": "ABD sanayi üretimi", "ids": ["us_ip"]},
    "us_claims": {"area": "ABD", "name": "ABD işsizlik başvuruları", "ids": ["us_claims"]},
    "ea_cpi": {"area": "Euro Bölgesi", "name": "Euro Bölgesi TÜFE (öncü)", "ids": ["ea_cpi", "ea_core"], "year": True},
    "ea_gdp": {"area": "Euro Bölgesi", "name": "Euro Bölgesi büyüme (öncü)", "ids": ["ea_gdp_q"], "year": True},
    "ea_jobless": {"area": "Euro Bölgesi", "name": "Euro Bölgesi işsizlik", "ids": ["ea_jobless"]},
    "ea_ip": {"area": "Euro Bölgesi", "name": "Euro Bölgesi sanayi üretimi", "ids": ["ea_ip"]},
    "jp_cpi": {"area": "Japonya", "name": "Japonya TÜFE", "ids": ["jp_cpi"], "year": True},
    "jp_gdp": {"area": "Japonya", "name": "Japonya büyüme (öncü)", "ids": ["jp_gdp"], "year": True},
}


# --- Gün, saat ve dönem ---

def sunday(year, month, n):
    """Ayın n'inci pazarı; n = -1 son pazar."""
    if n > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))
    last = date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)
    return last - timedelta(days=(last.weekday() + 1) % 7)


def offset(zone, d):
    """O günkü UTC farkı (saat). Yaz saati geçişleri pazar sabahıdır; açıklamalar hafta içi olduğu için gün yeterlidir."""
    europe = sunday(d.year, 3, -1) <= d < sunday(d.year, 10, -1)
    return {"TR": 3, "MX": -6, "JP": 9, "UK": int(europe), "CET": 1 + europe,
            "ET": -4 if sunday(d.year, 3, 2) <= d < sunday(d.year, 11, 1) else -5,
            "SYD": 10 if sunday(d.year, 4, 1) <= d < sunday(d.year, 10, 1) else 11}[zone]


def local(d, clock, zone):
    """Yerel gün ve saat -> Türkiye günü ve saati."""
    at = datetime(d.year, d.month, d.day, *map(int, clock.split(":"))) + timedelta(hours=3 - offset(zone, d))
    return at.date(), at.strftime("%H:%M")


def month(d, back):
    """Verinin ait olduğu ay: açıklanma ayından "back" ay önce."""
    y, m = divmod(d.year * 12 + d.month - 1 - back, 12)
    return date(y, m + 1, 1)


def quarter(d):
    """Açıklandığı gün bitmiş olan son çeyrek."""
    return month(date(d.year, d.month - (d.month - 1) % 3, 1), 3)


def week(d, tail):
    """Haftalık verinin ait olduğu gün: önceki haftanın cuması (tail=3) ya da cumartesisi (tail=2)."""
    return d - timedelta(days=d.weekday() + tail)


def event(d, clock, kind, period=None, expected=False):
    return {"d": d.isoformat(), "t": clock, "k": kind, **({"p": period.isoformat()} if period else {}), **({"e": 1} if expected else {})}


def days(text, year=None):
    return [date(year or YEAR, int(x.split(".")[1]), int(x.split(".")[0])) for x in text.split()]


def plain(page):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"(?s)<(script|style)\b.*?</\1>|<[^>]+>", " ", page)))


def fetch(url):
    return k.text(url, timeout=25, tries=1)


# --- Kaynaklar ---

RIP = "https://www.resmiistatistik.gov.tr/Home/GetTakvimHaberBulteniListesi?dilId=1&yil="
TURKISH = {
    ("TÜİK", "Tüketici Fiyat Endeksi (TÜFE)"): "tr_cpi", ("TÜİK", "Yurt İçi Üretici Fiyat Endeksi"): "tr_ppi", ("TÜİK", "Sanayi Üretim Endeksi"): "tr_ip",
    ("TÜİK", "Dönemsel Gayrisafi Yurt İçi Hasıla"): "tr_gdp", ("TÜİK", "İşgücü İstatistikleri"): "tr_jobless", ("TCMB", "Ödemeler Dengesi İstatistikleri"): "tr_ca",
    ("HMB", "Merkezi Yönetim Bütçe Denge Tablosu"): "tr_budget", ("TCMB", "Haftalık Para ve Banka İstatistikleri"): "tr_week",
}


def turkish_period(text, day, kind):
    if kind == "tr_week":
        m = re.match(r"(\d+)\D+Hafta (\d{4})", text)
        return date.fromisocalendar(int(m[2]), int(m[1]), 5) if m else week(day, 3)
    if m := re.match(r"(IV|I{1,3})\. Çeyrek\D+(\d{4})", text):
        return date(int(m[2]), 3 * ["I", "II", "III", "IV"].index(m[1]) + 1, 1)
    m = re.match(r"(\w+) (\d{4})", text)
    return date(int(m[2]), MONTHS.index(m[1]) + 1, 1) if m and m[1] in MONTHS else None


def turkey(today):
    """Resmî İstatistik Programı takvimi. Yeni yılın listesi yayımlanana kadar TÜİK bültenlerinde yazan sıradaki tarihler kullanılır."""
    out, waiting = [], False
    for year in (today.year, today.year + 1):
        listed = json.loads(fetch(RIP + str(year)))
        waiting = waiting or (year == YEAR and not listed)
        for r in listed:
            if kind := TURKISH.get((r["SorumluKisaAd"], r["Adi"].strip())):
                d = date.fromisoformat(r["GTarih"][:10])
                out.append(event(d, r["GTarih"][11:16], kind, turkish_period(r["Donemi"], d, kind)))
    ahead = {e["k"] for e in out if e["d"] > today.isoformat()}
    for kind, text in NEXT.items():
        d = days(text)[0]
        if kind not in ahead and d >= today:
            out.append(event(d, "10:00", kind, quarter(d) if kind == "tr_gdp" else month(d, 2 if kind == "tr_ip" else 1)))
    return out, {"waiting": waiting}


def eurostat(today):
    names = {"Flash estimate inflation euro area": "ea_cpi", "Unemployment": "ea_jobless", "Industrial production": "ea_ip", "Preliminary flash estimate GDP - EU and euro area": "ea_gdp"}
    out = []
    for block in re.findall(r"(?s)BEGIN:VEVENT.*?END:VEVENT", fetch("https://ec.europa.eu/eurostat/o/calendars/eventsIcal?theme=0&category=0")):
        field = dict(re.findall(r"(?m)^(DTSTART|SUMMARY|X-CATEGORY)[^:\n]*:(.*?)\r?$", block))
        kind = names.get(field.get("SUMMARY", "").strip())
        if not kind or "Euro indicators" not in field.get("X-CATEGORY", ""):
            continue
        d = datetime.strptime(field["DTSTART"][:8], "%Y%m%d").date()
        late = d.day >= 25  # ay sonunda açıklanan veri bir ay daha tazedir
        period = quarter(d) if kind == "ea_gdp" else month(d, (0 if late else 1) if kind == "ea_cpi" else (1 if late else 2))
        out.append(event(*local(d, "11:00", "CET"), kind, period))
    return out, {}


def bea(today):
    data, out = json.loads(fetch("https://apps.bea.gov/API/signup/release_dates.json")), []
    for name, kind in (("Personal Income and Outlays", "us_pce"), ("Gross Domestic Product", "us_gdp")):
        for t in data[name]["release_dates"]:
            at = datetime.fromisoformat(t).astimezone(timezone(timedelta(hours=3)))
            if kind == "us_pce" or at.month % 3 == 1:  # büyümede yalnızca ilk (öncü) tahmin
                out.append(event(at.date(), at.strftime("%H:%M"), kind, month(at, 1) if kind == "us_pce" else quarter(at.date())))
    return out, {}


def census(today):
    out = []
    for name, d, y, h, m, half, ref, ref_year in re.findall(r"Advance Monthly Sales for Retail and Food Services (\w+) (\d+), (\d{4}) (\d+):(\d\d) ([AP]M) (\w+) (\d{4})", plain(fetch("https://www.census.gov/economic-indicators/calendar-listview.html"))):
        day = date(int(y), ENGLISH.index(name) + 1, int(d))
        out.append(event(*local(day, f"{int(h) % 12 + 12 * (half == 'PM')}:{m}", "ET"), "us_retail", date(int(ref_year), ENGLISH.index(ref) + 1, 1)))
    return out, {}


def fed(today):
    out = []
    for d, name, y in re.findall(r"\b(\d{1,2})-(\w+)-(\d{4})", plain(fetch("https://www.federalreserve.gov/releases/g17/release_dates.htm"))):
        if name in ENGLISH:
            day = date(int(y), ENGLISH.index(name) + 1, int(d))
            out.append(event(*local(day, "9:15", "ET"), "us_ip", month(day, 1)))
    return out, {}


def japan(today):
    out, year = [], None
    for row in re.findall(r"(?s)<tr\b.*?</tr>", fetch("https://www.stat.go.jp/english/data/cpi/1582.htm")):  # ilk iki sütun ülke geneli, sonrakiler Tokyo
        cells = [plain(c).strip() for c in re.findall(r"(?s)<t[hd]\b.*?</t[hd]>", row)]
        m = re.match(r"(\w+) (\d{1,2})(?:, ?(\d{4}))?$", cells[1]) if len(cells) > 1 else None
        if m and m[1] in ENGLISH:
            year = int(m[3] or year)  # yıl yalnızca değiştiği satırda yazar
            d = date(year, ENGLISH.index(m[1]) + 1, int(m[2]))
            out.append(event(*local(d, "8:30", "JP"), "jp_cpi", month(d, 1)))
    for name, d, y in re.findall(r"\(The First Preliminary\) \w+, (\w+) (\d{1,2}), (\d{4})", plain(fetch("https://www.esri.cao.go.jp/en/sna/kouhyou/kouhyou_top.html"))):
        d = date(int(y), ENGLISH.index(name) + 1, int(d))
        out.append(event(*local(d, "8:50", "JP"), "jp_gdp", quarter(d)))
    return out, {}


SOURCES = {"Resmî İstatistik Programı": turkey, "Eurostat": eurostat, "BEA": bea, "Census": census, "Fed": fed, "Japonya": japan}


def claims(today):
    """ABD işsizlik başvuruları her perşembe açıklanır; perşembe resmî tatilse bir gün önce."""
    out, d = [], START + timedelta(days=(3 - START.weekday()) % 7)
    while d <= max(date(YEAR, 12, 31), today + timedelta(days=60)):
        holiday = (d.month, d.day) in ((1, 1), (6, 19), (7, 4), (11, 11), (12, 25)) or (d.month == 11 and 22 <= d.day <= 28) or d == date(2026, 12, 24)  # o yıl arifede açıklanmadı
        day = d - timedelta(days=holiday)
        out.append(event(*local(day, "8:30", "ET"), "us_claims", week(day, 2), True))
        d += timedelta(days=7)
    return out


def weekly(official):
    """TCMB haftalık verileri: resmî listede olmayan haftalar için beklenen gün. Yayın haftanın dördüncü tam iş günündedir (tatil yoksa perşembe)."""
    known, holidays, out, monday = {e.get("p") for e in official if e["k"] == "tr_week"}, set(days(HOLIDAYS)), [], START - timedelta(days=START.weekday())
    while monday <= date(YEAR, 12, 31):
        d, left = monday, 4
        while left := left - (d.weekday() < 5 and d not in holidays):
            d += timedelta(days=1)
        if week(monday, 3).isoformat() not in known:
            out.append(event(d, "14:30", "tr_week", week(monday, 3), True))
        monday += timedelta(days=7)
    return out


def fixed(today):
    out = [event(d, "10:30", "tr_report") for d in days(PAST["tr_report"], EARLIER) + days(REPORT)]
    for kind, text in (("us_cpi", US_CPI), ("us_jobs", US_JOBS), ("us_retail", "")):  # perakende satışların yeni tarihleri Census'tan okunur
        out += [event(*local(d, "8:30", "ET"), kind, month(d, 1)) for d in days(PAST[kind], EARLIER) + days(text)]
    out += [event(*local(d, "8:50", "JP"), "jp_gdp", quarter(d)) for d in days(PAST["jp_gdp"], EARLIER)]
    return out + claims(today)


def banks():
    out = []
    for code, name, clock, zone, text in BANKS:
        when = [local(d, clock, zone) if zone else (d, clock) for d in days(PAST_BANKS[code], EARLIER) + days(text)]
        out.append({"id": code, "name": name, "days": [[d.isoformat(), t] for d, t in when], **({"note": BANK_NOTES[code]} if code in BANK_NOTES else {})})
    return out


# --- Birleştirme ---

def merged(old, new, today):
    """Geçmiş günler sabit kalır (kaynak eskiyi silebilir), bugün ve sonrası yeni listeden gelir."""
    today = today.isoformat()
    keep = {(e["d"], e["k"]): e for e in old if e["d"] < today}
    for e in new:
        if e["d"] >= today or (e["d"], e["k"]) not in keep:
            keep[e["d"], e["k"]] = e
    return [e for e in sorted(keep.values(), key=lambda e: (e["d"], e["t"], e["k"])) if e["d"] >= START.isoformat()]


def collect(now=None):
    today = (now or datetime.now(timezone.utc)).astimezone(timezone(timedelta(hours=3))).date()
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}

    def load(name):
        have = cache.get(name, {"day": "", "events": []})
        if have["day"] == today.isoformat() and have.get("since") == START.isoformat():  # günde bir kez yeterli
            return name, have, None
        try:
            new, more = SOURCES[name](today)
            if not any(e["d"] >= today.isoformat() for e in new):
                raise ValueError("ileri tarih yok")
            return name, {"day": today.isoformat(), "since": START.isoformat(), "events": merged(have["events"], new, today), **more}, None
        except Exception as e:  # bir kaynağın bozulması ötekileri durdurmasın
            print(f"::warning title=Takvim::{name}: {type(e).__name__} {str(e)[:200]}")
            return name, have, name

    with ThreadPoolExecutor(len(SOURCES)) as pool:
        got = list(pool.map(load, SOURCES))
    cache = {name: have for name, have, _ in got if have["day"]}
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    failed = [name for _, _, name in got if name]
    stale = [name for name in failed if cache.get(name, {"day": ""})["day"] < (today - timedelta(days=7)).isoformat()]
    listed = [e for have in cache.values() for e in have["events"] if not (e["k"] == "tr_week" and e.get("e"))]
    events = merged([], fixed(today) + listed + weekly(listed), START)
    first = max(START, month(today, 2)).isoformat()
    events = [e for e in events if e["d"] >= first]
    return {"from": first, "to": max([date(YEAR, 12, 31).isoformat()] + [e["d"] for e in events]), "year": YEAR, "kinds": KINDS, "events": events, "banks": banks(),
            "waiting": bool(cache.get("Resmî İstatistik Programı", {}).get("waiting")), "failed": failed, "stale": stale}
