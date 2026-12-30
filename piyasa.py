"""Piyasalar, ekonomik veriler ve ülke göstergeleri -> site/data/piyasa.js (window.MARKETS).

Haberlerden ayrı çalışır: burada bir kaynak aksarsa haberler etkilenmez, aksayan bölümün son iyi verisi
kendi tarihiyle gösterilir. Son iyi veri yayındaki sayfadan okunur; depoya yalnızca küçük bir durum
dosyası (cache/piyasa.json) yazılır.
"""
import json
import math
import os
import re
import statistics
import sys
import time
import urllib.error
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import bulten
import beklenti
import kaynaklar as k
import takvim

ROOT = Path(__file__).parent
OUT = ROOT / "site" / "data" / "piyasa.js"
STATE = ROOT / "cache" / "piyasa.json"
PAGE = "https://barisyamanfpv-cloud.github.io/piyasa-gunlugu/data/piyasa.js"
PREFIX = "window.MARKETS = "
EPOCH = date(1970, 1, 1)

old = {}        # önceki çalışmanın verisi: aksayan satırlar buradan tamamlanır
problems = []   # sayfada "alınamayan veri" olarak görünür
state = {"seen": {}, "hist": {}}


# --- Hesaplar ---

def back(d, months):
    y, m = divmod(d.year * 12 + d.month - 1 - months, 12)
    last = (date(y + (m == 11), (m + 1) % 12 + 1, 1) - timedelta(days=1)).day
    return date(y, m + 1, min(d.day, last))


def at(s, day, slack=10):
    """Verilen gündeki ya da ondan önceki en yakın değer."""
    i = bisect_right(s, (day, math.inf)) - 1
    return s[i][1] if i >= 0 and (day - s[i][0]).days <= slack else None


def changes(s, kind="pct"):
    """Gün, hafta, ay ve yılbaşından bu yana değişim: pct yüzde, bp baz puan, pt puan."""
    (last_day, last), slack = s[-1], 45 if kind == "bp_month" else 10
    bases = {"d": s[-2][1] if len(s) > 1 else None, "w": at(s, last_day - timedelta(days=7), slack),
             "m": at(s, back(last_day, 1), slack), "y": at(s, date(last_day.year - 1, 12, 31), slack)}
    if kind == "bp_month":  # aylık ortalamalarda gün ve hafta anlamsızdır
        bases["d"] = bases["w"] = None
    turn = {"pct": lambda b: (last / b - 1) * 100, "pt": lambda b: last - b}.get(kind, lambda b: (last - b) * 100)
    return {n: None if b is None else round(turn(b), 2 if kind != "pt" else 3) for n, b in bases.items()}


def sig(v, n=5):
    return float(f"{v:.{n}g}")


def packed(s, days):
    s = [p for p in s if p[0] >= s[-1][0] - timedelta(days=days)]
    return {**days_of(s), "v": [sig(v) for _, v in s]}


def days_of(s):
    """Günler yer kaplamasın diye ilk gün ve aradaki farklar olarak yazılır."""
    n = [(d - EPOCH).days for d, _ in s]
    return {"t": n[:1] + [b - a for a, b in zip(n, n[1:])]}


def unpacked(r):
    out, day = [], 0
    for gap, v in zip(r["t"], r["v"]):
        day += gap
        out.append((EPOCH + timedelta(days=day), v))
    return out


def clean(s):
    """Birkaç günlük hatalı fiyatları ayıklar: öncesi ve sonrası birbirine yakınken arada kalan değer ikisinden de uzaksa.

    Kalıcı sıçramalar (devalüasyon) korunur, çünkü sonraki değerler eskiye dönmez. Son gün hiç silinmez.
    """
    for _ in range(3):
        daily = [abs(b / a - 1) for (_, a), (_, b) in zip(s, s[1:])]
        limit = max(0.003, 6 * statistics.median(daily))
        keep = []
        for i, (d, v) in enumerate(s):
            before, after = [x for _, x in keep[-3:]], [x for _, x in s[i + 1:i + 4]]
            if before and after:
                b, a = statistics.median(before), statistics.median(after)
                if abs(v / b - 1) > limit and abs(v / a - 1) > limit and (v > b) == (v > a) and abs(a / b - 1) < max(limit, abs(v / b - 1) / 2):
                    continue
            keep.append((d, v))
        if len(keep) == len(s):
            break
        s = keep
    return s


def yoy(s, months=12):
    """Bir yıl (ya da bir ay) öncesine göre % değişim. Karşılaştırma ayı yayımlanmamışsa o dönem boş kalır."""
    v = {(d.year, d.month): x for d, x in s}
    return [(d, (x / v[b.year, b.month] - 1) * 100) for d, x in s if ((b := back(d, months)).year, b.month) in v]


def rolling(s, n=12):
    return [(s[i][0], sum(v for _, v in s[i - n + 1:i + 1])) for i in range(n - 1, len(s))]


def steps(s):
    """Politika faizi: yalnızca değiştiği günler."""
    out = s[:1]
    for d, v in s[1:]:
        if v != out[-1][1]:
            out.append((d, v))
    return out


def ytm(price, coupon, maturity, day):
    """Yıllık bileşik getiri (%). Kupon 182 günde bir; fiyat birikmiş faizi içerir."""
    flows, d = [], maturity
    while d > day:
        flows.append(((d - day).days / 364, coupon + (100 if d == maturity else 0)))
        d -= timedelta(days=182)
    low, high = 0.0, 5.0
    for _ in range(50):
        mid = (low + high) / 2
        low, high = (mid, high) if sum(c / (1 + mid) ** t for t, c in flows) > price else (low, mid)
    return low * 100


# --- Satırlar ve bölümler ---

def problem(name, e):
    print(f"::warning title=Piyasa::{name}: {type(e).__name__} {str(e)[:200]}")
    if name not in problems:
        problems.append(name)


def row(id, name, s, kind="pct", dec=2, **more):
    return {"id": id, "name": name, "last": round(s[-1][1], dec), "date": s[-1][0].isoformat(), "dec": dec,
            **changes(s, kind), **packed(s, 370), **more}


def quoted(r, symbol, session=False):
    """Son işlemin Türkiye saatiyle zamanı. Kaynağın son işlemi satırın gününe ait değilse saat yazılmaz."""
    day, at, end = k.QUOTED.get(symbol) or (None, None, None)
    if not day or day.isoformat() != r["date"]:
        return r
    return {**r, "at": at, **({"end": end} if session and end else {})}


def fixing(r, clock, zone):
    """Günde bir kez, belli saatte belirlenen fiyat."""
    day, at = takvim.local(date.fromisoformat(r["date"]), clock, zone)
    return {**r, "at": f"{day}T{at}"}


def tried(source, id, make):
    """Bir satır alınamazsa eskisi (kendi tarihiyle) kalır."""
    try:
        return make()
    except Exception as e:
        problem(source, e)
        return old.get(id)


def rows(pool, jobs):
    return [r for r in pool.map(lambda j: tried(*j), jobs) if r]


def gather(id, s):
    """Kaynak yalnızca son günü veriyorsa geçmişi kendimiz biriktiririz."""
    h = state["hist"].setdefault(id, {})
    h.update({d.isoformat(): sig(v, 6) for d, v in s})
    for d in sorted(h)[:-270]:
        del h[d]
    return [(date.fromisoformat(d), v) for d, v in sorted(h.items())]


INDICES = {
    "ABD": [("SP500", "S&P 500"), ("NASDAQCOM", "Nasdaq Bileşik"), ("DJIA", "Dow Jones"), ("^RUT", "Russell 2000")],
    "Türkiye": [("XU100.IS", "BIST 100"), ("XBANK.IS", "BIST Banka")],
    "Avrupa": [("^STOXX", "STOXX Europe 600"), ("^STOXX50E", "Euro Stoxx 50"), ("^GDAXI", "DAX (Almanya)"), ("^FTSE", "FTSE 100 (İngiltere)"),
               ("^FCHI", "CAC 40 (Fransa)"), ("FTSEMIB.MI", "FTSE MIB (İtalya)"), ("^IBEX", "IBEX 35 (İspanya)")],
    "Asya-Pasifik": [("^N225", "Nikkei 225 (Japonya)"), ("^HSI", "Hang Seng (Hong Kong)"), ("000001.SS", "Shanghai (Çin)"), ("^KS11", "KOSPI (Güney Kore)"),
                     ("^TWII", "TAIEX (Tayvan)"), ("^NSEI", "Nifty 50 (Hindistan)"), ("^JKSE", "Jakarta (Endonezya)"), ("^AXJO", "ASX 200 (Avustralya)")],
    "Diğer gelişmekte olan ülkeler": [("^BVSP", "Bovespa (Brezilya)"), ("^MXX", "IPC (Meksika)"), ("^J203.JO", "JSE (Güney Afrika)"), ("WIG20.WA", "WIG20 (Polonya)")],
    "Küresel (ABD'de işlem gören fonlar, dolar)": [("URTH", "MSCI World"), ("EEM", "MSCI Emerging Markets")],
}
OFFICIAL = {"SP500": "^GSPC", "NASDAQCOM": "^IXIC", "DJIA": "^DJI"}  # FRED; bir gün geç geldiği için son günler Yahoo'dan tamamlanır


def indices(pool, usdtry):
    us = {}
    try:
        us = k.fred(list(OFFICIAL), date.today() - timedelta(days=410))
    except Exception as e:
        problem("FRED", e)

    def make(id, name):
        try:
            s = k.yahoo(OFFICIAL.get(id, id))
        except Exception:
            if not us.get(id):
                raise
            s = []
        if us.get(id):
            s = us[id] + [p for p in s if p[0] > us[id][-1][0]]
        if len(s) < 30:
            s = gather(id, s)
        return quoted(row(id, name, s), OFFICIAL.get(id, id), True)
    out = []
    for group, items in INDICES.items():
        part = rows(pool, [("Yahoo Finance", id, lambda id=id, name=name: make(id, name)) for id, name in items])
        if group == "Türkiye" and usdtry:
            tl = next((r for r in part if r["id"] == "XU100.IS"), None)
            if tl:  # dolar bazında: aynı günün kuruyla
                s = [(d, v * at(usdtry, d)) for d, v in unpacked(tl) if at(usdtry, d)]
                part.insert(1, {**row("BIST-USD", "BIST 100, dolar bazında", s), **{x: tl[x] for x in ("at", "end") if x in tl}})
        out.append({"name": group, "rows": part})
    return out


def percentile(r, s):
    year = [v for d, v in s if d > s[-1][0] - timedelta(days=366)]
    return {**r, "rank": round(100 * sum(v < year[-1] for v in year[:-1]) / max(1, len(year) - 1)), "low": round(min(year), 1), "high": round(max(year), 1)}


def risk(pool, usdtry):
    def vix():
        s = k.vix()
        return percentile(row("VIX", "VIX", s, "pt", note="ABD hisse oynaklığı"), s)

    def move():
        s = k.yahoo("^MOVE")
        return quoted(percentile(row("MOVE", "MOVE", s, "pt", note="ABD tahvil oynaklığı"), s), "^MOVE")

    def spread():
        s = k.fred(["BAMLH0A0HYM2"], date.today() - timedelta(days=410))["BAMLH0A0HYM2"]
        s = [(d, v * 100) for d, v in s]
        return percentile(row("HY", "ABD yüksek getirili tahvil farkı (bp)", s, "pt", 0, note="şirket tahvili risk primi"), s)

    def gram():
        s = k.yahoo("GC=F")
        s = [(d, v / 31.1034768 / at(usdtry, d)) for d, v in s if at(usdtry, d)]
        return quoted(row("GRAM", "Gram altın (TL)", s, note="ons ve USD/TRY'den hesaplanır"), "GC=F")
    y = lambda sym, name, dec=2, **more: ("Yahoo Finance", sym, lambda: quoted(row(sym, name, k.yahoo(sym), dec=dec, **more), sym))
    return [
        {"name": "Oynaklık ve risk primi", "kind": "pt", "rows": rows(pool, [("CBOE", "VIX", vix), ("Yahoo Finance", "MOVE", move), ("FRED", "HY", spread), ("Halkbank bülteni", "TRCDS", cds)])},
        {"name": "Dolar, altın, petrol ve emtia", "kind": "pct", "rows": rows(pool, [
            y("DX-Y.NYB", "Dolar endeksi (DXY)"), y("GC=F", "Altın (ons, $)", 0), ("Yahoo Finance", "GRAM", gram), y("SI=F", "Gümüş (ons, $)"),
            y("BZ=F", "Brent petrol ($)"), y("CL=F", "WTI petrol ($)"), y("TTF=F", "Doğal gaz, Avrupa TTF (€)"), y("HG=F", "Bakır (libre, $)"), y("BTC-USD", "Bitcoin ($)", 0)])},
    ]


def cds():
    """Türkiye 5 yıllık CDS ve EM ortalaması, yayımlanmış en yeni bültenden. Aynı bülten ikinci kez indirilmez."""
    today, have = datetime.now(timezone(timedelta(hours=3))).date(), old.get("TRCDS")
    for day in (today - timedelta(days=i) for i in range(12)):
        if day.weekday() > 4:
            continue
        if have and have["date"] >= bulten.close_day(day).isoformat():
            return have
        try:
            last, value, s, em = bulten.cds(day)
            break
        except urllib.error.HTTPError as e:
            if e.code != 404:  # 404: bülten henüz yayımlanmadı ya da tatil
                raise
    else:
        raise ValueError("son 12 günde bülten yok")
    if not s:  # grafik okunamadıysa tablodaki kapanış eldeki geçmişe eklenir
        s = (unpacked(have) if have else []) + [(last, value)]
    peer = {"name": "EM ortalaması (CDX EM)", "last": em[-1][1], "date": em[-1][0].isoformat(), **packed(em, 370)} if em else have and have.get("em")
    r = percentile(row("TRCDS", "Türkiye CDS, 5 yıl (bp)", s, dec=0, pct=True), s)
    return {**r, "em": peer} if peer else r


DM = {"EUR": "Euro", "GBP": "İngiliz sterlini", "JPY": "Japon yeni", "CHF": "İsviçre frangı", "CAD": "Kanada doları", "AUD": "Avustralya doları",
      "NZD": "Yeni Zelanda doları", "SEK": "İsveç kronu", "NOK": "Norveç kronu", "DKK": "Danimarka kronu", "ISK": "İzlanda kronu",
      "SGD": "Singapur doları", "HKD": "Hong Kong doları", "ILS": "İsrail şekeli"}
EM = {"TRY": "Türk lirası", "BRL": "Brezilya reali", "MXN": "Meksika pesosu", "ZAR": "Güney Afrika randı", "INR": "Hindistan rupisi", "CNY": "Çin yuanı",
      "IDR": "Endonezya rupiahı", "KRW": "Güney Kore wonu", "TWD": "Tayvan doları", "THB": "Tayland bahtı", "MYR": "Malezya ringgiti", "PHP": "Filipinler pesosu",
      "PLN": "Polonya zlotisi", "HUF": "Macar forinti", "CZK": "Çek korunası", "RON": "Rumen leyi", "CLP": "Şili pesosu", "COP": "Kolombiya pesosu", "PEN": "Peru solu"}
# Sabitlenen ya da sıkı yönetilen kurlar ortalamayı bozar; gösterilir ama ortalamaya girmez.
MANAGED = {"ARS": "Arjantin pesosu", "EGP": "Mısır lirası", "NGN": "Nijerya nairası", "PKR": "Pakistan rupisi", "VND": "Vietnam dongu",
           "KZT": "Kazakistan tengesi", "RUB": "Rus rublesi", "UAH": "Ukrayna grivnası", "KWD": "Kuveyt dinarı"}
PEGGED = [("USD/SAR", "Suudi riyali", 3.75), ("USD/AED", "BAE dirhemi", 3.6725), ("USD/QAR", "Katar riyali", 3.64)]  # resmî sabit kur
LOCAL = {"PEN": ("Peru Merkez Bankası", k.peru), "COP": ("Kolombiya resmî kuru", k.colombia), "CLP": ("Şili resmî kuru", k.chile),
         "ARS": ("Arjantin Merkez Bankası", k.argentina), "UAH": ("Ukrayna Merkez Bankası", k.ukraine)}
TCMB = ("PKR", "KZT", "RUB")
DIRECT = {"EUR", "GBP", "AUD", "NZD"}  # piyasada "1 birim kaç dolar" diye yazılır


def weekly_moves(s):
    return [(v / b - 1) * 100 for d, v in s if (b := at(s, d - timedelta(days=7), 4)) and d - timedelta(days=7) >= s[0][0]]


def currency(code, name, s):
    """s: 1 birimin dolar değeri. Artı değişim, para biriminin dolara karşı değer kazandığını gösterir."""
    r = row(code, name, s, dec=6)
    quote = s[-1][1] if code in DIRECT else 1 / s[-1][1]
    moves = weekly_moves(s)
    usual = math.sqrt(sum(x * x for x in moves) / len(moves)) if len(moves) > 100 else None
    shown = [v if code in DIRECT else 1 / v for v in r["v"]]
    return {**r, "pair": f"{code}/USD" if code in DIRECT else f"USD/{code}", "last": sig(quote, 6), "v": [sig(v) for v in shown],
            "dec": 4 if quote < 20 else 2 if quote < 1000 else 0, "usual": usual and round(usual, 2),
            "z": round(r["w"] / usual, 1) if usual and usual > 0.05 and r["w"] is not None else None}


def fx(pool, e):
    end = e["EUR"][-1][0]

    start = date.today() - timedelta(days=410)

    def through_tcmb(code):
        s, usd = k.evds([f"TP.DK.{code}.A.YTL", "TP.DK.USD.A.YTL"], start, "gün").values()
        return [(d, v / at(usd, d)) for d, v in s]

    def make(code, name):
        if code in e:
            return fixing(currency(code, name, e[code]), "14:10", "CET")  # ECB'nin duyurduğu olağan belirleme saati
        s = through_tcmb(code) if code in TCMB else [(d, 1 / v) for d, v in (LOCAL[code][1](start) if code in LOCAL else clean(k.yahoo(f"{code}=X")))]
        return quoted(currency(code, name, [(d, v) for d, v in s if d <= end and d.weekday() < 5]), f"{code}=X")
    source = lambda c: "ECB" if c in e else "TCMB EVDS" if c in TCMB else LOCAL[c][0] if c in LOCAL else "Yahoo Finance"
    group = lambda names: rows(pool, [(source(c), c, lambda c=c, n=n: make(c, n)) for c, n in names.items()])
    dm, em, managed = group(DM), group(EM), group(MANAGED)
    average = {n: round(statistics.mean([r[n] for r in em if r[n] is not None]), 2) for n in "dwmy"}
    for r in em:
        r["gap"] = None if r["w"] is None else round(r["w"] - average["w"], 2)
        r["gap_m"] = None if r["m"] is None else round(r["m"] - average["m"], 2)
        # Fark, kurun kendi olağan haftalık hareketinin yarısını aşınca ayrışma sayılır.
        r["apart"] = 0 if r["gap"] is None or not r["usual"] or abs(r["gap"]) < max(0.25, r["usual"] / 2) else 1 if r["gap"] > 0 else -1
    em.sort(key=lambda r: -(r["gap"] if r["gap"] is not None else -99))
    pegged = [{"pair": p, "name": n, "last": v} for p, n, v in PEGGED]
    return {"dm": dm, "em": em, "managed": managed, "pegged": pegged, "average": average, "date": end.isoformat()}


# --- Tahviller ---

BOND = re.compile(r"\(\s*(\d\d)\.(\d\d)\.(\d{4})\s+(\d\d)\.(\d\d)\.(\d{4})\s*\)\s*Değer\s*\((\d+)T2\)")
KNOWN_BONDS = [  # liste alınamazsa
    ("TP.TRT140727T14", "( 16.07.2025 14.07.2027 ) Değer (24T2)"), ("TP.TRT131027T36", "( 15.10.2025 13.10.2027 ) Değer (24T2)"),
    ("TP.TRT150328T24", "( 18.03.2026 15.03.2028 ) Değer (24T2)"), ("TP.TRT130928T38", "( 16.09.2026 13.09.2028 ) Değer (24T2)"),
    ("TP.TRT160431T35", "( 22.04.2026 16.04.2031 ) Değer (61T2)"), ("TP.TRT021030T18", "( 08.10.2025 02.10.2030 ) Değer (61T2)"),
    ("TP.TRT050935T13", "( 17.09.2025 05.09.2035 ) Değer (121T2)"), ("TP.TRT270934T18", "( 09.10.2024 27.09.2034 ) Değer (121T2)")]


def turkish_bonds():
    """TCMB'nin günlük gösterge değerlerinden bileşik faiz. Her vadede en son ihraç edilen sabit kuponlu tahvil izlenir."""
    try:
        listed = [x for x in k.evds_list("bie_pydibs") if BOND.search(x[1])] or KNOWN_BONDS
    except Exception as e:
        print(f"Tahvil listesi alınamadı, bilinen tahviller kullanılıyor: {type(e).__name__}")
        listed = KNOWN_BONDS
    start, chains = date.today() - timedelta(days=400), {"24": {}, "61": {}, "121": {}}
    for code, name in listed:
        m = BOND.search(name)
        issue, maturity = date(int(m[3]), int(m[2]), int(m[1])), date(int(m[6]), int(m[5]), int(m[4]))
        if m[7] in chains and maturity > date.today():
            chains[m[7]].setdefault(issue, (code, maturity))
    out = []
    for kind, tenor in (("24", 2), ("61", 5), ("121", 10)):
        chain = sorted(chains[kind].items())
        first = max((i for i, (issue, _) in enumerate(chain) if issue <= start), default=0)
        chain = chain[first:]
        codes = [c for _, (c, _) in chain]
        data = k.evds(codes + [f"{c}.ORAN" for c in codes], start, "gün")
        s = []
        for i, (issue, (code, maturity)) in enumerate(chain):
            end = chain[i + 1][0] if i + 1 < len(chain) else date.max
            coupon = data[f"{code}.ORAN"][-1][1]
            for d, price in data[code]:
                if issue <= d < end and d.weekday() < 5:
                    # Değer, bir önceki iş gününün piyasasını yansıtır.
                    s.append((d - timedelta(days=3 if d.weekday() == 0 else 1), ytm(price, coupon, maturity, d)))
        out.append(row(f"TR{tenor}", f"Türkiye {tenor} yıl", s, "bp"))
    return out


MONTHLY = {"DEU": "Almanya", "FRA": "Fransa", "ITA": "İtalya", "ESP": "İspanya", "CHE": "İsviçre", "KOR": "Güney Kore", "CHN": "Çin", "IND": "Hindistan",
           "POL": "Polonya", "HUN": "Macaristan", "CZE": "Çekya", "ROU": "Romanya", "MEX": "Meksika", "CHL": "Şili", "COL": "Kolombiya", "ISR": "İsrail"}


def yields(pool):
    start = date.today() - timedelta(days=410)
    one = lambda id, name, make: lambda: row(id, name, make(), "bp")
    daily = rows(pool, [
        ("ECB", "EA10", one("EA10", "Euro Bölgesi, AAA (Almanya'ya yakın)", lambda: k.ecb("YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y", start))),
        ("Bank of England", "GB10", one("GB10", "İngiltere", lambda: k.boe("IUDMNPY", start))),
        ("Japonya Maliye Bakanlığı", "JP10", one("JP10", "Japonya", lambda: [p for p in k.japan() if p[0] >= start])),
        ("Bank of Canada", "CA10", one("CA10", "Kanada", k.canada)),
        ("Avustralya Merkez Bankası", "AU10", one("AU10", "Avustralya", lambda: [p for p in k.australia() if p[0] >= start])),
        ("İsveç Merkez Bankası", "SE10", one("SE10", "İsveç", lambda: k.sweden(start))),
        ("Norveç Merkez Bankası", "NO10", one("NO10", "Norveç", k.norway)),
        ("Güney Afrika Merkez Bankası", "ZA10", one("ZA10", "Güney Afrika", lambda: k.south_africa(start)))])
    us = []
    try:
        us = [fixing(row({"2 Yr": "US2", "10 Yr": "US10"}[c], {"2 Yr": "ABD 2 yıl", "10 Yr": "ABD 10 yıl"}[c], s, "bp"), "15:30", "ET")  # Hazine'nin fiyat topladığı saat
              for c, s in k.treasury().items()]
    except Exception as e:
        problem("ABD Hazinesi", e)
        us = [old[i] for i in ("US2", "US10") if i in old]
    try:
        tr = turkish_bonds()
    except Exception as e:
        problem("TCMB EVDS", e)
        tr = [old[i] for i in ("TR2", "TR5", "TR10") if i in old]
    monthly = []
    try:
        data = k.oecd("OECD.SDD.STES,DSD_STES@DF_FINMARK,4.0", "+".join(MONTHLY) + ".M.IRLT.PA.....", f"{date.today().year - 2}-01")
        monthly = [row(f"{c}10", n, data[c], "bp_month", monthly=True) for c, n in MONTHLY.items() if c in data and (date.today() - data[c][-1][0]).days < 150]
    except Exception as e:
        problem("OECD", e)
        monthly = [old[f"{c}10"] for c in MONTHLY if f"{c}10" in old]
    return [{"name": "Türkiye", "rows": tr}, {"name": "ABD", "rows": us}, {"name": "10 yıllık tahviller, günlük", "rows": daily},
            {"name": "10 yıllık tahviller, aylık ortalama", "monthly": True, "rows": monthly}]


# --- Ekonomik veriler ---

SPAN = {"ay": 3700, "çeyrek": 3700, "hafta": 1100, "gün": 3700}


def item(id, name, s, freq, unit="%", dec=1, kind="line", src="", note=""):
    s = s if freq != "gün" else [p for p in s if p[0] >= s[-1][0] - timedelta(days=SPAN["gün"])]
    out = {"id": id, "name": name, "freq": freq, "unit": unit, "dec": dec, "kind": kind, "src": src, "note": note}
    if kind == "step":  # politika faizi: son değişiklik önemlidir
        c = steps(s)
        return {**out, "last": c[-1][1], "date": c[-1][0].isoformat(), "prev": c[-2][1] if len(c) > 1 else None, "checked": s[-1][0].isoformat(),
                "ago": at(s, back(s[-1][0], 12), 40), **days_of(c), "v": [v for _, v in c]}
    ago = at(s, back(s[-1][0], 12), 8)
    return {**out, "last": round(s[-1][1], dec + 1), "date": s[-1][0].isoformat(), "prev": round(s[-2][1], dec + 1), "prevDate": s[-2][0].isoformat(),
            "ago": None if ago is None else round(ago, dec + 1), **packed(s, SPAN[freq])}


def turkey():
    y, start = date.today().year, date(date.today().year - 11, 1, 1)
    src = "TCMB EVDS"
    month = k.evds(["TP.TUKFIY2025.GENEL", "TP.FE25.OKTG04", "TP.YURTICIUFE.BE36", "TP.ODANA6.Q01", "TP.TSANAYTKVM2021.BCD", "TP.TSANAYMT2021.BCD",
                    "TP.MEA.TOPLAM.TIG08", "TP.KB.GEL001", "TP.KB.GID001", "TP.DOVVARNC.K14"], start, "ay")
    cpi, core, ppi, ca, ip, ip_sa, jobless, income, spending, swaps = month.values()
    week = k.evds(["TP.AB.TOPLAM", "TP.AB.C1", "TP.AB.N06", "TP.DK.USD.A.YTL",
                   "TP.HPBITABLO4.2", "TP.HPBITABLO5.1", "TP.HPBITABLO5.2", "TP.HPBITABLO5.7", "TP.MKNETHAR.M7", "TP.MKNETHAR.M8", "TP.MKNETHAR.M21"],
                  date(y - 3, 1, 1), "hafta")
    gross, gold, net_tl, usd, fx_all, fx_move, fx_people, fx_firms, equity, bonds, total = week.values()
    day = k.evds(["TP.PY.P02.1H", "TP.APIFON4"], date(y - 10, 1, 1), "gün")
    # Günlük: ay sonu stoku, aylık tabloyla aynı güne denk gelmeli.
    bought, sold = k.evds(["TP.SWAPTEKTAR.TOTALSTOKALIMYONLU", "TP.SWAPTEKTAR.TOTALSTOKSATIMYONLU"], date(y - 3, 1, 1), "gün").values()
    gdp = k.evds(["TP.GSYIH40.IFC.B1GQ"], start, "çeyrek")["TP.GSYIH40.IFC.B1GQ"]
    bn = lambda s: [(d, v / 1000) for d, v in s]
    net = [(d, v / at(usd, d) / 1e6) for d, v in net_tl if at(usd, d)]
    income = dict(income)
    budget = [(d, (income[d] - v) / 1e6) for d, v in spending if d in income]
    return [i for i in [
        item("tr_cpi", "TÜFE, yıllık", yoy(cpi), "ay", dec=2, src="TÜİK"),
        item("tr_cpi_m", "TÜFE, aylık", yoy(cpi, 1), "ay", dec=2, kind="bar", src="TÜİK"),
        item("tr_core", "Çekirdek TÜFE (C endeksi), yıllık", yoy(core), "ay", dec=2, src="TÜİK"),
        item("tr_ppi", "Yİ-ÜFE, yıllık", yoy(ppi), "ay", dec=2, src="TÜİK"),
        item("tr_ppi_m", "Yİ-ÜFE, aylık", yoy(ppi, 1), "ay", dec=2, kind="bar", src="TÜİK"),
        item("tr_rate", "TCMB politika faizi (1 hafta repo)", day["TP.PY.P02.1H"], "gün", dec=2, kind="step", src=src),
        item("tr_funding", "TCMB ağırlıklı ortalama fonlama maliyeti", day["TP.APIFON4"][-800:], "gün", dec=2, src=src,
             note="Bankaların TCMB'den fiilen borçlandığı ortalama faiz. Politika faizinden yüksekse para politikası göründüğünden sıkıdır."),
        item("tr_gross", "Brüt rezerv", bn(gross), "hafta", "milyar $", 1, src=src),
        item("tr_gold", "Brüt rezervin altın kısmı", bn(gold), "hafta", "milyar $", 1, src=src),
        item("tr_net", "Net uluslararası rezerv", net, "hafta", "milyar $", 1, src=src, note="Haftanın son iş günü kuruyla dolara çevrilir."),
        item("tr_net_x", "Swap hariç net rezerv (hesaplanan)", without_swaps(net, bought, sold, swaps), "hafta", "milyar $", 1, src=src,
             note="TCMB bu rakamı ayrıca yayımlamaz. Net rezervden TCMB swap stoku düşülerek hesaplanır; yurt dışı merkez bankası swapları ayda bir "
                  "açıklandığı için basındaki rakamlardan birkaç yüz milyon dolar sapabilir."),
        item("tr_dth", "Yurt içi yerleşiklerin döviz mevduatı", bn(fx_all), "hafta", "milyar $", 1, src=src, note="Altın dahil kıymetli maden hesapları içindedir."),
        item("tr_dth_w", "Döviz mevduatında haftalık değişim, parite etkisi hariç", bn(fx_move), "hafta", "milyar $", 2, "bar", src),
        item("tr_dth_p", "  Gerçek kişiler", bn(fx_people), "hafta", "milyar $", 2, "bar", src),
        item("tr_dth_f", "  Tüzel kişiler", bn(fx_firms), "hafta", "milyar $", 2, "bar", src),
        item("tr_flow", "Yabancıların haftalık net alımı, toplam", total, "hafta", "milyon $", 0, "bar", src, "Yurt içi piyasada hisse, DİBS ve özel sektör borçlanma senetleri. Fiyat ve kur etkisinden arındırılmıştır."),
        item("tr_flow_e", "  Hisse senedi", equity, "hafta", "milyon $", 0, "bar", src),
        item("tr_flow_b", "  DİBS (kesin alım)", bonds, "hafta", "milyon $", 0, "bar", src),
        item("tr_ca", "Cari işlemler dengesi, aylık", bn(ca), "ay", "milyar $", 1, "bar", "TCMB"),
        item("tr_ca_12", "Cari işlemler dengesi, 12 aylık toplam", bn(rolling(ca)), "ay", "milyar $", 1, src="TCMB"),
        item("tr_ip", "Sanayi üretimi, yıllık", yoy(ip), "ay", src="TÜİK", note="Takvim etkisinden arındırılmış."),
        item("tr_ip_m", "Sanayi üretimi, aylık", yoy(ip_sa, 1), "ay", kind="bar", src="TÜİK", note="Mevsim ve takvim etkisinden arındırılmış."),
        item("tr_jobless", "İşsizlik oranı", jobless, "ay", src="TÜİK", note="Mevsim etkisinden arındırılmış."),
        item("tr_gdp", "Büyüme (GSYH), yıllık", yoy(gdp), "çeyrek", src="TÜİK"),
        item("tr_budget", "Merkezi yönetim bütçe dengesi, aylık", budget, "ay", "milyar TL", 1, "bar", "Hazine ve Maliye Bakanlığı"),
        item("tr_budget_12", "Bütçe dengesi, 12 aylık toplam", rolling(budget), "ay", "milyar TL", 0, src="Hazine ve Maliye Bakanlığı")]]


def without_swaps(net, bought, sold, table):
    """Net rezerv - yurt içi swap stoku - yurt dışı merkez bankası swapları.

    table: aylık döviz likiditesi tablosundaki toplam swap yükümlülüğü (eksi, milyon $). Yurt içi alım yönlü stok
    bundan düşülünce yurt dışı merkez bankalarıyla yapılan swaplar kalır.
    """
    foreign = []
    for d, v in table:
        end = back(d, -1) - timedelta(days=1)
        foreign.append((d, max(0.0, -v - (at(bought, end) or 0))))
    out = []
    for d, v in net:
        last = [f for m, f in foreign if m <= d]
        if last and at(bought, d) is not None:
            out.append((d, v - (at(bought, d) - (at(sold, d) or 0) + last[-1]) / 1000))
    return out


def america():
    start = date(date.today().year - 11, 1, 1)
    m = k.fred(["CPIAUCNS", "CPILFENS", "CPIAUCSL", "CPILFESL", "PCEPILFE", "PAYEMS", "UNRATE", "INDPRO", "RSAFS"], start)
    q = k.fred(["A191RL1Q225SBEA"], start)["A191RL1Q225SBEA"]
    claims = k.fred(["ICSA"], date.today() - timedelta(days=1100))["ICSA"]
    fed = k.fred(["DFEDTARU"], start)["DFEDTARU"]
    jobs = [(b[0], b[1] - a[1]) for a, b in zip(m["PAYEMS"], m["PAYEMS"][1:]) if back(b[0], 1) == a[0]]
    return [
        item("us_cpi", "TÜFE (CPI), yıllık", yoy(m["CPIAUCNS"]), "ay", src="BLS"),
        item("us_cpi_m", "TÜFE (CPI), aylık", yoy(m["CPIAUCSL"], 1), "ay", kind="bar", src="BLS"),
        item("us_core", "Çekirdek TÜFE, yıllık", yoy(m["CPILFENS"]), "ay", src="BLS"),
        item("us_core_m", "Çekirdek TÜFE, aylık", yoy(m["CPILFESL"], 1), "ay", kind="bar", src="BLS"),
        item("us_pce", "Çekirdek PCE, yıllık", yoy(m["PCEPILFE"]), "ay", src="BEA", note="Fed'in izlediği enflasyon göstergesi."),
        item("us_nfp", "Tarım dışı istihdam", jobs, "ay", "bin kişi", 0, "bar", "BLS"),
        item("us_jobless", "İşsizlik oranı", m["UNRATE"], "ay", src="BLS"),
        item("us_claims", "Haftalık işsizlik başvuruları", [(d, v / 1000) for d, v in claims], "hafta", "bin", 0, src="ABD Çalışma Bakanlığı"),
        item("us_gdp", "Büyüme (GSYH), çeyreklik, yıllıklandırılmış", q, "çeyrek", kind="bar", src="BEA"),
        item("us_retail", "Perakende satışlar, aylık", yoy(m["RSAFS"], 1), "ay", kind="bar", src="Census Bureau"),
        item("us_ip", "Sanayi üretimi, yıllık", yoy(m["INDPRO"]), "ay", src="Fed"),
        item("us_rate", "Fed politika faizi (üst bant)", fed, "gün", dec=2, kind="step", src="Fed")]


def europe():
    start = date.today().year - 11
    hicp = lambda code: k.eurostat("prc_hicp_minr", f"{start}-01", geo="EA", coicop18=code, unit="RCH_A")
    gdp = lambda unit: k.eurostat("namq_10_gdp", f"{start}-Q1", geo="EA21", unit=unit, s_adj="SCA", na_item="B1GQ")
    return [
        item("ea_cpi", "TÜFE (HICP), yıllık", hicp("TOTAL"), "ay", src="Eurostat"),
        item("ea_core", "Çekirdek TÜFE, yıllık", hicp("TOT_X_NRG_FOOD"), "ay", src="Eurostat"),
        item("ea_gdp", "Büyüme (GSYH), yıllık", gdp("CLV_PCH_SM"), "çeyrek", src="Eurostat"),
        item("ea_gdp_q", "Büyüme (GSYH), çeyreklik", gdp("CLV_PCH_PRE"), "çeyrek", kind="bar", src="Eurostat"),
        item("ea_jobless", "İşsizlik oranı", k.eurostat("une_rt_m", f"{start}-01", geo="EA21", s_adj="SA", age="TOTAL", unit="PC_ACT", sex="T"), "ay", src="Eurostat"),
        item("ea_ip", "Sanayi üretimi, yıllık", k.eurostat("sts_inpr_m", f"{start}-01", geo="EA21", nace_r2="B-D", s_adj="CA", unit="PCH_SM"), "ay", src="Eurostat"),
        item("ea_rate", "ECB mevduat faizi", k.ecb("FM/D.U2.EUR.4F.KR.DFR.LEV", f"{start}-01-01"), "gün", dec=2, kind="step", src="ECB")]


# BIS kodu: (IMF ve OECD kodu, ad, gelişmiş mi)
COUNTRIES = {
    "TR": ("TUR", "Türkiye", 0), "US": ("USA", "ABD", 1), "XM": ("EA20", "Euro Bölgesi", 1), "DE": ("DEU", "Almanya", 1), "GB": ("GBR", "İngiltere", 1),
    "JP": ("JPN", "Japonya", 1), "CH": ("CHE", "İsviçre", 1), "CA": ("CAN", "Kanada", 1), "AU": ("AUS", "Avustralya", 1), "SE": ("SWE", "İsveç", 1),
    "NO": ("NOR", "Norveç", 1), "IL": ("ISR", "İsrail", 1),
    "CN": ("CHN", "Çin", 0), "IN": ("IND", "Hindistan", 0), "ID": ("IDN", "Endonezya", 0), "KR": ("KOR", "Güney Kore", 0), "TH": ("THA", "Tayland", 0),
    "MY": ("MYS", "Malezya", 0), "PH": ("PHL", "Filipinler", 0), "BR": ("BRA", "Brezilya", 0), "MX": ("MEX", "Meksika", 0), "CL": ("CHL", "Şili", 0),
    "CO": ("COL", "Kolombiya", 0), "PE": ("PER", "Peru", 0), "AR": ("ARG", "Arjantin", 0), "PL": ("POL", "Polonya", 0), "HU": ("HUN", "Macaristan", 0),
    "CZ": ("CZE", "Çekya", 0), "RO": ("ROU", "Romanya", 0), "ZA": ("ZAF", "Güney Afrika", 0), "SA": ("SAU", "Suudi Arabistan", 0), "RU": ("RUS", "Rusya", 0)}
# Yalnızca küredeki borsa özetinde görünür (globe); Ülkeler tablosunda yer almaz.
GLOBE = {"FR": ("FRA", "Fransa", 1), "IT": ("ITA", "İtalya", 1), "ES": ("ESP", "İspanya", 1), "HK": ("HKG", "Hong Kong", 1), "TW": ("TWN", "Tayvan", 1)}
EURO = ("DE", "FR", "IT", "ES")  # politika faizi ECB'nin
IMF = {"growth": "NGDP_RPCH", "ca": "BCA_NGDPD", "debt": "GGXWDG_NGDP", "budget": "GGXCNL_NGDP", "jobless": "LUR", "income": "NGDPDPC"}
ELSEWHERE = {"gb": ("GB", "İngiltere", "GBR"), "jp": ("JP", "Japonya", "JPN"), "cn": ("CN", "Çin", "CHN"), "in": ("IN", "Hindistan", "IND"), "kr": ("KR", "Güney Kore", "KOR")}


# BIS'in geç işlediği kararlar; BIS o güne ulaşınca kullanılmaz. Hindistan verisi 19 Ekim 2026'da kalmıştı, 4 Aralık kararı RBI duyurusundan.
LATE_RATES = {"IN": [(date(2026, 12, 4), 6.0)]}


def world(pool):
    start, every = date.today().year - 11, {**COUNTRIES, **GLOBE}
    cpi, rate, gdp = pool.submit(k.bis, "WS_LONG_CPI", "M", f"{start}-01", "771"), pool.submit(k.bis, "WS_CBPOL", "D", f"{start}-01-01"), pool.submit(
        k.oecd, "OECD.SDD.NAD,DSD_NAMAIN1@DF_QNA_EXPENDITURE_GROWTH_OECD,1.1", f"Q..{'+'.join(c[0] for c in every.values() if c[0] not in ('HKG', 'TWN'))}.S1..B1GQ......GY.", f"{start}-Q1")
    outlook = {n: pool.submit(k.imf, code) for n, code in IMF.items()}
    cpi, rate, gdp, outlook = cpi.result(), rate.result(), gdp.result(), {n: f.result() for n, f in outlook.items()}
    for code, known in LATE_RATES.items():
        if rate.get(code):
            rate[code] = rate[code] + [x for x in known if x[0] > rate[code][-1][0]]
    year, out = date.today().year, []
    for code, (iso, name, developed) in every.items():
        c = {"id": code, "name": name, "developed": bool(developed), **({"globe": True} if code in GLOBE else {})}
        if cpi.get(code):
            c["cpi"] = {"last": round(cpi[code][-1][1], 2), "date": cpi[code][-1][0].isoformat(), **packed(cpi[code], 3700)}
        r = rate.get("XM" if code in EURO else code)
        if r and (date.today() - r[-1][0]).days < 120:
            s = steps(r)
            c["rate"] = {"last": s[-1][1], "date": s[-1][0].isoformat(), "prev": s[-2][1] if len(s) > 1 else None,
                         "checked": r[-1][0].isoformat(), **days_of(s), "v": [v for _, v in s]}
        if gdp.get(iso) and (date.today() - gdp[iso][-1][0]).days < 300:
            c["gdp"] = {"last": round(gdp[iso][-1][1], 1), "date": gdp[iso][-1][0].isoformat(), "prev": round(gdp[iso][-2][1], 1) if len(gdp[iso]) > 1 else None}
        for n, data in outlook.items():
            v = data.get("EURO" if code == "XM" else iso) or {}
            c[n] = {str(y): round(v[str(y)], 1) for y in (year - 1, year, year + 1) if str(y) in v}
        out.append(c)
    macros = []
    for p, (code, name, iso) in ELSEWHERE.items():
        part = [item(f"{p}_cpi", "TÜFE, yıllık", cpi[code], "ay", src="BIS")]
        if gdp.get(iso):
            part.append(item(f"{p}_gdp", "Büyüme (GSYH), yıllık", gdp[iso], "çeyrek", src="OECD"))
        if rate.get(code):
            part.append(item(f"{p}_rate", "Politika faizi", rate[code], "gün", dec=2, kind="step", src="BIS"))
        macros.append({"name": name, "area": "Avrupa" if p == "gb" else "Asya", "items": part})
    return {"countries": out, "macros": macros}


# --- Birleştirme ---

LINKED = {"TR": ("tr_cpi", "tr_rate", "tr_gdp"), "US": ("us_cpi", "us_rate", None), "XM": ("ea_cpi", "ea_rate", "ea_gdp")}


def freshen(countries, items):
    """Türkiye, ABD ve Euro Bölgesi kartları kendi kaynağının daha taze verisini gösterir; reel faiz en son hesaplanır.
    BIS birkaç gün geriden geldiği için euro ülkelerinin faizi doğrudan ECB'den alınır."""
    for c in countries:
        for n, id in zip(("cpi", "rate", "gdp"), LINKED.get(c["id"], ())):
            i = items.get(id)
            if i and (n == "rate" or not c.get(n) or i["date"] >= c[n]["date"]):
                c[n] = {"last": i["last"], "date": i["date"], "prev": i["prev"], **({"checked": i["checked"]} if n == "rate" else {}), **({"t": i["t"], "v": i["v"]} if n != "gdp" else {})}
    ecb = next((c.get("rate") for c in countries if c["id"] == "XM"), None)
    for c in countries:
        if c["id"] in EURO and ecb:
            c["rate"] = ecb
        c["real"] = round(c["rate"]["last"] - c["cpi"]["last"], 1) if c.get("rate") and c.get("cpi") else None


def released(groups, now):
    """Yeni dönemi ilk kez görülen veri "bugün açıklandı" sayılır."""
    fresh = []
    for g in groups:
        for i in g["items"]:
            if i["freq"] == "gün" and i["kind"] != "step":  # her gün yenilenen veri "açıklama" sayılmaz
                i["released"] = None
                continue
            known, today = state["seen"].get(i["id"]), now.astimezone(timezone(timedelta(hours=3))).date().isoformat()
            if known is None:  # ilk kurulum: açıklanma günü bilinmiyor; haftalık TCMB verileri perşembe günü yayımlanır
                day = (date.fromisoformat(i["date"]) + timedelta(days=6)).isoformat() if i["freq"] == "hafta" and i["id"][:3] == "tr_" else None
                known = {"p": i["date"], "r": day if day and day <= today else None}
            elif known["p"] < i["date"]:
                known = {"p": i["date"], "r": i["date"] if i["kind"] == "step" else today}
                fresh.append(i["id"])
            state["seen"][i["id"]] = known
            i["released"] = i["date"] if i["kind"] == "step" else known["r"]
    return fresh


def first_values(items):
    """Takvimdeki verilerin ilk açıklanan değerini saklar; sonraki revizyonlar bunu değiştirmez."""
    kept = state.setdefault("first", {})
    for id in sorted({x for n, kind in takvim.KINDS.items() if n != "tr_week" for x in kind["ids"]} & items.keys()):
        mine = kept.get(id) or dict(takvim.FIRST.get(id, {}))
        mine.setdefault(items[id]["date"], items[id]["last"])
        items[id]["first"] = kept[id] = dict(sorted(mine.items())[-20:])


HOURLY = 0.8  # Haberler 15 dakikada bir güncellenir; fiyat kaynakları bunun için daha sık yorulmaz, saatte bir okunur.


def due(last, hours, now):
    """Bölümün yeniden okunma zamanı geldi mi? Yeni kod yayınlanınca beklenmez, sonucu hemen görünür."""
    return not last or os.environ.get("GITHUB_EVENT_NAME") == "push" or now - datetime.fromisoformat(last) >= timedelta(hours=hours)


def load_old():
    try:
        if os.environ.get("GITHUB_ACTIONS"):
            t = k.text(f"{PAGE}?t={int(time.time())}")
        else:
            t = OUT.read_text(encoding="utf-8")
        return json.loads(t[len(PREFIX):].rstrip().rstrip(";"))
    except Exception as e:
        print(f"Önceki piyasa verisi yok: {type(e).__name__}")
        return {}


def index(data):
    out = {}
    for g in data.get("indices", []) + data.get("risk", []) + data.get("yields", []):
        out.update({r["id"]: r for r in g["rows"]})
    for part in ("dm", "em", "managed"):
        out.update({r["id"]: r for r in data.get("fx", {}).get(part, [])})
    return out


def main():
    global old, state
    now, before = datetime.now(timezone.utc), load_old()
    old = index(before)
    try:
        state = {**state, **json.loads(STATE.read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        pass
    times = dict(before.get("times", {}))

    def part(name, hours, source, make):
        """Bölümü günceller; kaynağı aksarsa ya da henüz yeniyse öncekini kullanır."""
        if name in before and not due(times.get(name), hours, now):
            return before[name]
        began = time.time()
        try:
            data = make()
            times[name] = now.isoformat(timespec="seconds")
            print(f"{name}: {time.time() - began:.0f} sn")
            return data
        except Exception as e:
            problem(source, e)
            return before.get(name)

    with ThreadPoolExecutor(6) as outer, ThreadPoolExecutor(4) as market, ThreadPoolExecutor(8) as other:
        try:
            e = k.ecb_fx()
        except Exception as x:
            problem("ECB", x)
            e = None
        usdtry = e and e.get("TRY")
        jobs = {
            "indices": (HOURLY, "Yahoo Finance", lambda: indices(market, usdtry)),
            "risk": (HOURLY, "Yahoo Finance", lambda: risk(market, usdtry)),
            "fx": (HOURLY, "ECB", lambda: fx(market, e)),
            "yields": (2, "Tahvil faizleri", lambda: yields(other)),
            "turkey": (0, "TCMB EVDS", turkey),
            "america": (0, "FRED", america),
            "europe": (2, "Eurostat", europe),
            "world": (6, "BIS, OECD ve IMF", lambda: world(other)),
            "takvim": (0, "Takvim", lambda: takvim.collect(now)),
            "beklenti": (0, "Faiz beklentileri", lambda: beklenti.collect(now)),
        }
        got = {n: outer.submit(part, n, *j) for n, j in jobs.items()}
        got = {n: f.result() for n, f in got.items()}

    w = got["world"] or {"countries": [], "macros": []}
    groups = [{"name": n, "area": a, "items": got[p]} for n, a, p in (("Türkiye", "Türkiye", "turkey"), ("ABD", "ABD", "america"), ("Euro Bölgesi", "Avrupa", "europe")) if got[p]]
    groups += w["macros"]
    items = {i["id"]: i for g in groups for i in g["items"]}
    freshen(w["countries"], items)
    fresh = released(groups, now)
    first_values(items)
    data = {**{n: v for n, v in got.items() if v}, "macro": groups, "fresh": fresh, "failed": sorted(problems), "updated": now.isoformat(timespec="seconds"), "times": times}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(PREFIX + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
    STATE.parent.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    print(f"Piyasa verisi: {OUT.stat().st_size // 1024} KB, {len(items)} ekonomik veri, {len(w['countries'])} ülke, yeni: {', '.join(fresh) or 'yok'}, aksayan: {', '.join(problems) or 'yok'}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
