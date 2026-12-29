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
from calendar import monthrange
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import kaynaklar as k
from takvim import BANKS, ENGLISH, YEAR, days, fetch, plain

CACHE = Path(__file__).parent / "cache" / "beklenti.json"
HOURS = 6  # iki okuma arası
MEETINGS = {b[0]: days(b[4]) for b in BANKS}
SHORT = [m[:3] for m in ENGLISH]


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
}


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
                have = {**new, "source": name, "read": now.isoformat(timespec="seconds")}
            except Exception as e:  # bir kaynağın bozulması ötekileri durdurmasın
                print(f"::warning title=Beklenti::{name}: {type(e).__name__} {str(e)[:200]}")
        return code, have, bool(have) and (today - date.fromisoformat(have.get("on") or have["month"])).days <= most

    with ThreadPoolExecutor(len(SOURCES)) as pool:
        got = list(pool.map(load, SOURCES))
    CACHE.parent.mkdir(exist_ok=True)
    CACHE.write_text(json.dumps({code: have for code, have, _ in got if have}, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    return {code: {x: v for x, v in have.items() if x not in ("read", "before")} for code, have, good in got if good}
