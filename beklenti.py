"""Sıradaki faiz kararları için beklentiler (piyasa.js içinde "beklenti").

İki tür kaynak var: merkez bankalarının kendi anketleri toplantı başına beklenen faizi verir ("path"); vadeli işlem
fiyatlarından ise yalnızca sıradaki toplantının en olası sonucu ve olasılığı çıkarılır ("d", "bp", "p").
Her kaynak birkaç saatte bir okunur ve cache/beklenti.json'da saklanır; açılmazsa eski değer eskiyene kadar kalır.
"""
import csv
import io
import json
import re
import urllib.error
import urllib.parse
import zipfile
from calendar import monthrange
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import kaynaklar as k
from takvim import BANKS, ENGLISH, YEAR, days, fetch, month, plain

CACHE = Path(__file__).parent / "cache" / "beklenti.json"
HOURS = 6  # iki okuma arası
MEETINGS = {b[0]: days(b[4]) for b in BANKS}
SHORT = [m[:3] for m in ENGLISH]
JP_HOLIDAYS = {date(YEAR, 4, 29), date(YEAR, 9, 23)}  # karardan sonraki güne gelen Japon tatilleri


def ahead(bank, today):
    """Sıradaki toplantı ve ondan önceki (yoksa None)."""
    past = [d for d in MEETINGS[bank] if d < today]
    return next(d for d in MEETINGS[bank] if d >= today), past[-1] if past else None


def quiet(bank, y, m):
    """O ay toplantı olmadığı kesin mi? Listede olmayan yıllar bilinmediği için sayılmaz."""
    return y == YEAR and not any((d.year, d.month) == (y, m) for d in MEETINGS[bank])


def likely(bp):
    """Fiyatlanan değişimi 25 baz puanlık adımların en olasısına ve olasılığına çevirir."""
    whole, part = divmod(abs(bp) / 25, 1)
    steps, p = (whole + 1, part) if part >= .5 else (whole, 1 - part)
    return {"bp": int(steps * (25 if bp > 0 else -25)), "p": round(100 * p)}


def after(meeting, before, average, bank):
    """Toplantı sonrası beklenen gecelik faiz. average(yıl, ay): vadelinin gösterdiği aylık ortalama; karar ertesi gün yürürlüğe girer."""
    follow = (meeting.replace(day=1) + timedelta(days=32)).replace(day=1)
    if quiet(bank, follow.year, follow.month):
        return average(follow.year, follow.month)  # sonraki ay toplantısızsa ortalaması doğrudan yeni faizdir
    n = monthrange(meeting.year, meeting.month)[1]
    if n - meeting.day < 7:
        raise ValueError("ay sonundaki toplantı ayrıştırılamıyor")
    return (average(meeting.year, meeting.month) * n - meeting.day * before) / (n - meeting.day)


# --- Vadeli işlem fiyatları ---

def fed(today, old):
    meeting, last = ahead("US", today)
    day, before = k.fred(["DFF"], today - timedelta(days=30))["DFF"][-1]
    if last and day <= last:
        raise ValueError("gecelik faiz son karardan eski")
    seen = []

    def average(y, m):
        s = k.yahoo(f"ZQ{'FGHJKMNQUVXZ'[m - 1]}{y % 100}.CBT", 20)
        seen.append(s[-1][0])
        return 100 - s[-1][1]
    bp = 100 * (after(meeting, before, average, "US") - before)
    return {"on": min(seen).isoformat(), "d": meeting.isoformat(), **likely(bp)}


def canada(today, old):
    meeting, _ = ahead("CA", today)
    page = plain(fetch("https://www.m-x.ca/en/trading/tools/canadian-interest-rate-expectations"))
    rates = {(int(y), ENGLISH.index(m) + 1): 100 - float(p) for m, y, p in re.findall(r"(\w+) (\d{4}) \(COA[A-Z]\d\d\) (\d\d\.\d+) [\d.]+%", page)}
    average = lambda y, m: rates[y, m]
    prior = meeting.replace(day=1) - timedelta(days=1)
    if (prior.year, prior.month) in rates and quiet("CA", prior.year, prior.month):
        before = average(prior.year, prior.month)
    elif meeting.day >= 15:  # toplantıya kadarki faiz, o ayın ortalamasından yeni faizin payı düşülerek bulunur
        n = monthrange(meeting.year, meeting.month)[1]
        before = (average(meeting.year, meeting.month) * n - (n - meeting.day) * after(meeting, 0, average, "CA")) / meeting.day
    elif old.get("d") == meeting.isoformat():  # önceki ayın vadelisi kapandı; son okunan değeri geçerli
        before = old["before"]
    else:
        raise ValueError("toplantı öncesi faiz bulunamadı")
    return {"on": today.isoformat(), "d": meeting.isoformat(), "before": round(before, 4), **likely(100 * (after(meeting, before, average, "CA") - before))}


def australia(today, old):
    r = json.loads(fetch("https://www.asx.com.au/content/dam/asx/data/dynamic_text.csv"))  # uzantısı csv, içeriği JSON
    p, step = r["Mkt_Exptn_Rate"], round(100 * r["Ftre_Cash_Rate_Change"])
    return {"on": r["Crnt_Stlmnt_Dt"], "d": r["Nxt_RBA_Mtng_Dt"], "bp": step if p >= 50 else 0, "p": p if p >= 50 else 100 - p}


def quarterly(y, m):
    """Üç aylık vadelinin dönemi: vade ayının üçüncü çarşambasından üç ay sonrakine."""
    third = lambda y, m: date(y, m, 15) + timedelta(days=(2 - date(y, m, 15).weekday()) % 7)
    return third(y, m), third(y + (m + 3 > 12), (m + 2) % 12 + 1)


def effective(d):
    """Japonya'da karar sonraki iş günü yürürlüğe girer."""
    d += timedelta(days=1)
    while d.weekday() > 4 or d in JP_HOLIDAYS:
        d += timedelta(days=1)
    return d


def overnight(day):
    """Japonya Merkez Bankası'nın o gün için açıkladığı ortalama gecelik faiz; iş günü değilse ya da henüz yoksa None."""
    try:
        book = zipfile.ZipFile(io.BytesIO(k.get(f"https://www.boj.or.jp/en/statistics/market/short/mutan/d_release/md/{day:%Y}/md{day:%Y%m%d}.xlsx", timeout=25, tries=1)))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise
    sheet = book.read(min(n for n in book.namelist() if "worksheets/sheet" in n)).decode()
    sheet = re.sub(r"<(/?)\w+:", r"<\1", sheet)  # dosyada öğe adları "x:" önekli olabiliyor
    return next(float(v) for kind, v in re.findall(r"<c ([^>]*[^>/])>(?:<f[^>]*>[^<]*</f>)?<v>([^<]*)</v>", sheet) if 't="s"' not in kind)  # sırasıyla ortalama, en yüksek, en düşük


def japan(today, old):
    """Üç aylık TONA vadelileri. Döneme tek toplantı düşüyorsa olasılık, birden çok düşüyorsa kalan dönemin ortalama farkı ("about")."""
    base = "https://www.jpx.co.jp"
    link, day = re.search(r'href="([^"]*/rb_e(\d{8})\.csv)"', fetch(base + "/english/markets/derivatives/settlement-price/index.html")).groups()
    price = {(int(m[:4]), int(m[4:])): float(p) for m, p in re.findall(r"FUT_TOA3M_\d+,,(\d{6}),,([\d.]+)", fetch(base + link))}
    meeting, last = ahead("JP", today)
    change = effective(meeting)
    (first, end), rate = next((quarterly(*m), 100 - p) for m, p in sorted(price.items()) if (quarterly(*m)[1] - change).days >= 7)
    known, d = {x: v for x, v in old.get("tona", {}).items() if x >= (first - timedelta(days=7)).isoformat()}, min(first, today - timedelta(days=7))
    while d < today:  # dönemin geçen günlerinde gerçekleşen faiz geçerlidir
        if d.weekday() < 5 and d.isoformat() not in known and (v := overnight(d)):
            known[d.isoformat()] = v
        d += timedelta(days=1)
    latest = max(known)
    if last and latest < effective(last).isoformat():
        raise ValueError("gecelik faiz son karardan eski")
    n, before, now, paid = (end - first).days, max(change, first), known[latest], 0
    for i in range((before - first).days):
        past = [x for x in known if x <= (first + timedelta(days=i)).isoformat()]
        paid += known[max(past)] if past else now
    total = ((1 + rate / 100 * n / 365) ** (1 / n) - 1) * 36500 * n  # bileşik faizden günlük toplama
    bp = 100 * ((total - paid) / (end - before).days - now)
    shared = end.year > YEAR or any(change < effective(x) and (end - effective(x)).days >= 7 for x in MEETINGS["JP"])
    out = {"on": f"{day[:4]}-{day[4:6]}-{day[6:]}", "d": meeting.isoformat(), "tona": known}
    return {**out, "bp": round(bp), "about": 1} if shared else {**out, **likely(bp)}


# --- Merkez bankası anketleri ---

def turkey(today, old):
    """Piyasa Katılımcıları Anketi: ilk, ikinci ve üçüncü toplantı. İlk toplantı, anket ayındaki ya da sonraki ilk toplantıdır."""
    codes = [f"TP.PKAUO.S04.{x}.U" for x in "CFG"]
    got = k.evds(codes, today - timedelta(days=120), "ay")
    on = got[codes[0]][-1][0]
    meetings = [d for d in [date(2026, 12, 10)] + MEETINGS["TR"] if (d.year, d.month) >= (on.year, on.month)]
    return {"month": on.isoformat(), "path": [[d.isoformat(), got[c][-1][1]] for d, c in zip(meetings, codes) if got[c][-1][0] == on]}


def ecb(today, old):
    base = "https://www.ecb.europa.eu/stats/ecb_surveys/sma/"
    name = max(re.findall(r"ecb\.smar\d{6}_[a-z0-9_]+(?=(?:\.en)?\.pdf)", fetch(base + "html/index.en.html")))
    rows = [r for r in csv.DictReader(io.StringIO(fetch(f"{base}shared/pdf/{name}.en.csv"))) if r["measure"] == "MEDIAN" and r["item"] == "DFR" and r["frequency"] == "GC"]
    level = {tuple(int(x) for x in r["time_stamp"][3:10].split("/")): float(r["value"]) for r in rows}  # (ay, yıl)
    month = datetime.strptime(rows[0]["vintage_date"][:10], "%d/%m/%Y").date()
    out = {"month": month.isoformat(), "path": [[d.isoformat(), level[d.month, d.year]] for d in MEETINGS["XM"] if (d.month, d.year) in level]}
    # Anketin kapandığı gün: geçmiş yıllar ayrı bir listede, içinde bulunulan yıl sayfadaki tablodadır.
    calendar = fetch(base + "shared/pdf/list_of_sma_survey_round_dates.csv") + plain(fetch(base + "html/all-releases.en.html"))
    for council, close in re.findall(r"(\d\d?[/-]\w+[/-]\d+)[ ,]+\d\d?[/-]\w+[/-]\d+[ ,]+(\d\d?[/-]\w+[/-]\d+)", calendar):
        council, close = (numeric(x) for x in (council, close))
        if (council.year, council.month) == (month.year, month.month):
            out["on"] = close.isoformat()
    return out


def numeric(s):
    d, m, y = re.split("[/-]", s)
    return date(int(y) % 100 + 2000, int(m) if m.isdigit() else SHORT.index(m[:3]) + 1, int(d))


def england(today, old):
    first = today.replace(day=1)
    for _ in range(4):  # sonuçlar karardan bir gün sonra, toplantı ayının adıyla yayımlanır
        name = ENGLISH[first.month - 1].lower()
        try:
            page = plain(fetch(f"https://www.bankofengland.co.uk/markets/market-intelligence/survey-results/{first.year}/market-participants-survey-results-{name}-{first.year}"))
            break
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            first = (first - timedelta(days=1)).replace(day=1)
    else:
        raise ValueError("anket bulunamadı")
    word = lambda d, m, y: date(int(y), ENGLISH.index(m) + 1, int(d))
    level = {}
    for d, m, y, mid in re.findall(r"(\d{1,2}) (\w+) (\d{4}) MPC [\d.]+ ([\d.]+) [\d.]+ \d+", page[page.index("expectation for Bank Rate"):]):
        level.setdefault(word(d, m, y), float(mid))
    on = word(*re.search(r"survey was open from .{0,40}?[–-] ?(\d{1,2}) (\w+) (\d{4})", page).groups())
    return {"on": on.isoformat(), "path": [[d.isoformat(), level[d]] for d in MEETINGS["GB"] if d in level]}


def brazil(today, old):
    query = {"$top": 40, "$orderby": "Data desc", "$format": "json", "$filter": "baseCalculo eq 0", "$select": "Data,Reuniao,Mediana"}
    rows = json.loads(fetch("https://olinda.bcb.gov.br/olinda/servico/Expectativas/versao/v1/odata/ExpectativasMercadoSelic?" + urllib.parse.urlencode(query, quote_via=urllib.parse.quote)))["value"]
    on = max(r["Data"] for r in rows)
    level = {r["Reuniao"]: r["Mediana"] for r in rows if r["Data"] == on}
    return {"on": on, "path": [[d.isoformat(), level[f"R{i}/{YEAR}"]] for i, d in enumerate(MEETINGS["BR"], 1) if f"R{i}/{YEAR}" in level]}


SOURCES = {  # kod, kaynağın adı, değerin en çok kaç gün eski olabileceği
    "TR": (turkey, "TCMB Piyasa Katılımcıları Anketi", 75), "US": (fed, "Fed fonları vadeli işlemleri", 7), "XM": (ecb, "ECB parasal analistler anketi", 110),
    "GB": (england, "İngiltere Merkez Bankası piyasa katılımcıları anketi", 110), "CA": (canada, "Montreal Borsası CORRA vadeli işlemleri", 7),
    "AU": (australia, "ASX gecelik faiz vadeli işlemleri", 10), "BR": (brazil, "Brezilya Merkez Bankası Focus anketi", 21),
    "JP": (japan, "Japonya Borsası TONA vadeli işlemleri", 10),
}


# --- Takvimdeki verilerin beklentisi: {veri: {dönem: değer}} ---

def prices(today):
    """TCMB anketi: anket ayının ve sonraki iki ayın aylık TÜFE'si; aynı ay için son anket geçerlidir. Yıllığı endeksten hesaplanır; aralıkta anketin yıl sonu beklentisidir."""
    codes, index = [f"TP.PKAUO.S01.{x}.U" for x in "ABCD"], "TP.TUKFIY2025.GENEL"
    got = {c: dict(s) for c, s in k.evds(codes + [index], today - timedelta(days=500), "ay").items()}
    out = {"tr_cpi_m": {}, "tr_cpi": {}}
    for on in [d for d in sorted(got[codes[0]]) if d >= month(today, 4)]:
        level = dict(got[index])
        for i, c in enumerate(codes[:3]):
            m, v = month(on, -i), got[c].get(on)
            if v is None:
                break
            out["tr_cpi_m"][m] = {"v": v, "survey": on.isoformat()}
            if month(m, 1) in level and month(m, 12) in level:
                expected = level[month(m, 1)] * (1 + v / 100)
                out["tr_cpi"][m] = {"v": 100 * (expected / level[month(m, 12)] - 1), "survey": on.isoformat(), "calc": 1}
                level.setdefault(m, expected)
            if m.month == 12 and on in got[codes[3]]:
                out["tr_cpi"][m] = {"v": got[codes[3]][on], "survey": on.isoformat()}
    return out


# Modelin geçmiş aylar için açıklamadan önceki son tahminleri (aynı sayfadaki grafik verisinden bir kez alındı): eylül, ekim, kasım 2026
NOWCASTS = {"us_cpi": (3.6, 3.741, 3.73), "us_core": (2.39, 2.482, 2.873), "us_core_m": (0.201, 0.211, 0.211), "us_pce": (3.052, 3.213, 3.359)}


def nowcast(today):
    """Cleveland Fed'in günlük enflasyon modeli. Açıklanan verinin hücresi boşalır."""
    page = fetch("https://www.clevelandfed.org/indicators-and-data/inflation-nowcasting")
    out = {i: {date(2026, 9 + n, 1): {"v": v} for n, v in enumerate(row)} for i, row in NOWCASTS.items()}
    for caption, columns in (("month-over-month", {2: "us_core_m"}), ("year-over-year", {1: "us_cpi", 2: "us_core", 4: "us_pce"})):
        table = re.search(rf"(?s)<caption>[^<]*{caption}.*?</table>", page)[0]
        if "Month CPI Core CPI PCE Core PCE Updated" not in " ".join(plain(table).split()):
            raise ValueError("tablo değişmiş")
        for row in re.findall(r"(?s)<tr>\s*(<td>.*?)</tr>", table):
            cells = [plain(c).strip() for c in re.findall(r"(?s)<td>(.*?)</td>", row)]
            name, year = cells[0].split()
            for i, item in columns.items():
                if cells[i]:
                    out.setdefault(item, {})[date(int(year), ENGLISH.index(name) + 1, 1)] = {"v": float(cells[i])}
    return out


def growth(today):
    return {"us_gdp": {day: {"v": v} for day, v in k.fred(["GDPNOW"], today - timedelta(days=200))["GDPNOW"][-2:]}}


DATA = {"TCMB Piyasa Katılımcıları Anketi": prices, "Cleveland Fed enflasyon modeli": nowcast, "Atlanta Fed GDPNow modeli": growth}


def figures(cache, now, today):
    """Veri açıklanınca kaynak o dönemi bırakır, son beklenti kalır. "on", değerin kaynakta son görüldüğü gündür."""
    def load(name):
        have = cache.get(name, {})
        if have and now - datetime.fromisoformat(have["read"]) < timedelta(hours=HOURS, minutes=-10):
            return name, have
        try:
            new = DATA[name](today)
            if not any(new.values()):
                raise ValueError("beklenti yok")
        except Exception as e:
            print(f"::warning title=Beklenti::{name}: {type(e).__name__} {str(e)[:200]}")
            return name, have
        items = {i: dict(v) for i, v in have.get("items", {}).items()}
        for i, values in new.items():
            items.setdefault(i, {}).update({p.isoformat(): {**x, "v": round(x["v"], 3), "on": today.isoformat()} for p, x in values.items()})
        return name, {"read": now.isoformat(timespec="seconds"), "items": items}

    with ThreadPoolExecutor(len(DATA)) as pool:
        got = {name: have for name, have in pool.map(load, DATA) if have}
    return got, {i: {p: {**x, "source": name} for p, x in v.items()} for name, have in got.items() for i, v in have["items"].items()}


def remember(have, code, today):
    """Karardan sonra da görünsün diye sıradaki toplantının beklentisini saklar; karar günü yazılmaz, fiyatlar kararı içerir."""
    meeting = next((d for d in MEETINGS[code] if d >= today), None)
    if meeting and today < meeting:
        day, level = meeting.isoformat(), dict(have.get("path", []))
        if have.get("d") == day:
            have["past"][day] = {x: have[x] for x in ("d", "bp", "p", "about") if x in have}
        elif day in level:
            have["past"][day] = {"path": [[day, level[day]]], **{x: have[x] for x in ("on", "month") if x in have}}


def collect(now=None):
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(timezone(timedelta(hours=3))).date()
    try:
        cache = json.loads(CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}

    def load(code):
        make, name, most = SOURCES[code]
        have = cache.get(code, {})
        if not have or now - datetime.fromisoformat(have["read"]) >= timedelta(hours=HOURS, minutes=-10):
            try:
                new = make(today, have)
                if not (new.get("d") or new.get("path")):
                    raise ValueError("ileri toplantı yok")
                have = {**new, "past": have.get("past", {}), "source": name, "read": now.isoformat(timespec="seconds")}
            except Exception as e:  # bir kaynağın bozulması ötekileri durdurmasın
                print(f"::warning title=Beklenti::{name}: {type(e).__name__} {str(e)[:200]}")
        good = bool(have) and (today - date.fromisoformat(have.get("on") or have["month"])).days <= most
        if good:
            have.setdefault("past", {})
            remember(have, code, today)
        return code, have, good

    with ThreadPoolExecutor(len(SOURCES)) as pool:
        got = list(pool.map(load, SOURCES))
    data, shown = figures(cache.get("data", {}), now, today)
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps({**{code: have for code, have, _ in got if have}, "data": data}, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    out = {"data": shown} if shown else {}
    for code, have, good in got:
        past = {d: x for d, x in have.get("past", {}).items() if d <= today.isoformat()}
        row = {**({x: v for x, v in have.items() if x not in ("read", "before", "tona", "past")} if good else {}), **({"past": past} if past else {})}
        if row:
            out[code] = row
    return out
