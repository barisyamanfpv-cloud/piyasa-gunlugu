"""Ücretsiz piyasa ve ekonomi verisi kaynakları.

Her işlev eskiden yeniye sıralı [(tarih, değer), …] ya da {kod: [(tarih, değer), …]} döndürür.
Önce resmî kaynak kullanılır; Yahoo yalnızca resmî ve ücretsiz karşılığı olmayan göstergeler içindir.
"""
import csv
import io
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import date, datetime, timedelta, timezone

UA = "Mozilla/5.0 (personal market page)"
EVDS = "https://evds3.tcmb.gov.tr/igmevdsms-dis/"


def get(url, headers=None, timeout=40, tries=2):
    """Baytları getirir. Site reddederse (4xx) ısrar etmez."""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*", **(headers or {})})
    for i in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code < 500 or i == tries - 1:
                raise
        except OSError:
            if i == tries - 1:
                raise
        time.sleep(3)


def text(url, **kw):
    return get(url, **kw).decode("utf-8-sig", "replace")


def number(s):
    try:
        return float(str(s).replace(",", ""))
    except ValueError:
        return None


def period(s):
    """"25-12-2026", "2026-11", "2026-3Ç", "2026-Q3", "2026-12-25" -> tarih (dönemin ilk günü)."""
    s = s.strip()
    if m := re.fullmatch(r"(\d{1,2})-(\d{1,2})-(\d{4})", s):
        return date(int(m[3]), int(m[2]), int(m[1]))
    if m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s):
        return date(int(m[1]), int(m[2]), int(m[3]))
    if m := re.fullmatch(r"(\d{4})-(?:Q([1-4])|([1-4])Ç)", s):
        return date(int(m[1]), 3 * int(m[2] or m[3]) - 2, 1)
    if m := re.fullmatch(r"(\d{4})-(\d{1,2})", s):
        return date(int(m[1]), int(m[2]), 1)
    raise ValueError(f"tarih anlaşılmadı: {s}")


def series(pairs):
    return sorted({d: v for d, v in pairs if v is not None}.items())


# --- Piyasa ---

QUOTED = {}  # sembol -> son işlemin borsadaki günü, Türkiye günü ve saati, seans açıksa bitişi


def turkish(t):
    return datetime.fromtimestamp(t, timezone(timedelta(hours=3))).strftime("%Y-%m-%dT%H:%M")


def yahoo(symbol, days=410):
    """Günlük kapanışlar; seans sürüyorsa son değer anlıktır."""
    now = int(time.time())
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?period1={now - days * 86400}&period2={now}&interval=1d"
    r = json.loads(get(url))["chart"]["result"][0]
    zone = timezone(timedelta(seconds=r["meta"].get("gmtoffset", 0)))
    close = r["indicators"]["quote"][0].get("close") or []
    days = [(datetime.fromtimestamp(t, zone).date(), v) for t, v in zip(r.get("timestamp") or [], close)]
    s = series((d, v) for d, v in days if v)
    price, traded = r["meta"].get("regularMarketPrice"), r["meta"].get("regularMarketTime")
    if traded:
        session = (r["meta"].get("currentTradingPeriod") or {}).get("regular") or {}
        trading = session.get("start", now) <= traded and now < session.get("end", 0) and now - traded < 2700  # yarım gün ve tatilde fiyat eskir
        QUOTED[symbol] = datetime.fromtimestamp(traded, zone).date(), turkish(traded), turkish(session["end"]) if trading else None
    if s and price and traded:  # son günün kapanışı listede geceleri boş kalabiliyor; son işlem fiyatı ayrıca verilir
        day = datetime.fromtimestamp(traded, zone).date()
        if day > s[-1][0]:
            s.append((day, price))
    empty = [d for d, v in days if not v and s and d < s[-1][0] and (len(s) == 1 or d > s[-2][0])]
    if len(s) == 1 or empty:  # bazı borsaların geçmişi verilmiyor ya da bir önceki gün boş; hiç değilse bir önceki kapanış
        last = json.loads(get(url.split("?")[0] + "?range=1d&interval=1d"))["chart"]["result"][0]["meta"].get("chartPreviousClose")
        day = empty[-1] if empty else s[0][0] - timedelta(days=3 if s[0][0].weekday() == 0 else 1)
        s = s[:-1] + [(day, last)] * bool(last) + s[-1:]
    return s


def vix():
    rows = csv.DictReader(io.StringIO(text("https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv")))
    return series((datetime.strptime(r["DATE"], "%m/%d/%Y").date(), number(r["CLOSE"])) for r in rows)


def ecb_fx():
    """1 birim para kaç dolar: {"TRY": [...], "EUR": [...]}. ECB referans kurlarından çapraz hesap."""
    z = zipfile.ZipFile(io.BytesIO(get("https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip")))
    rows = csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]), "utf-8"))
    names, out = [n.strip() for n in next(rows)], {}
    oldest = date.today() - timedelta(days=410)
    for row in rows:
        day = period(row[0])
        if day < oldest:
            break
        r = {n: number(v) for n, v in zip(names[1:], row[1:]) if n}
        out.setdefault("EUR", []).append((day, r["USD"]))
        for n, v in r.items():
            if v and n != "USD":
                out.setdefault(n, []).append((day, r["USD"] / v))
    return {n: series(s) for n, s in out.items()}


# ECB'nin yayımlamadığı kurlar, ülkelerin kendi resmî kaynaklarından: 1 dolar kaç birim.

def peru(start):
    months = {m: i for i, m in enumerate("Ene Feb Mar Abr May Jun Jul Ago Set Oct Nov Dic".split(), 1)}
    d = json.loads(get(f"https://estadisticas.bcrp.gob.pe/estadisticas/series/api/PD04638PD/json/{start}/{date.today()}"))
    days = ((p["name"].split("."), p["values"][0]) for p in d["periods"])
    return series((date(2000 + int(y), months[m.replace("Sep", "Set")], int(d)), number(v)) for (d, m, y), v in days)


def colombia(start):
    q = urllib.parse.urlencode({"$where": f"vigenciadesde >= '{start}'", "$order": "vigenciadesde", "$limit": 1000})
    # Kur bir önceki günün işlemlerinden hesaplanır; o güne yazılır.
    return series((period(x["vigenciadesde"][:10]) - timedelta(days=1), number(x["valor"])) for x in json.loads(get(f"https://www.datos.gov.co/resource/32sa-8pi3.json?{q}")))


def argentina(start):
    today = datetime.now(timezone(timedelta(hours=-3))).date()  # Arjantin'de henüz gelmemiş gün istenirse hata verir
    d = json.loads(get(f"https://api.bcra.gob.ar/estadisticascambiarias/v1.0/Cotizaciones/USD?fechadesde={start}&fechahasta={today}&limit=1000"))
    return series((period(x["fecha"]), x["detalle"][0]["tipoCotizacion"]) for x in d["results"] if x["detalle"])


def ukraine(start):
    url = f"https://bank.gov.ua/NBU_Exchange/exchange_site?start={start:%Y%m%d}&end={date.today():%Y%m%d}&valcode=usd&sort=exchangedate&order=asc&json"
    return series((datetime.strptime(x["exchangedate"], "%d.%m.%Y").date(), x["rate_per_unit"]) for x in json.loads(get(url)))


def chile(start):
    out = []
    for year in range(start.year, date.today().year + 1):
        table = text(f"https://www.sii.cl/valores_y_fechas/dolar/dolar{year}.htm").split('id="table_export"')[1]
        for tr in re.findall(r"<tr.*?</tr>", table, re.S):
            if day := re.search(r"<th id='f(\d+)'", tr):
                for month, v in enumerate(re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S), 1):
                    v = number(v.strip().replace(".", "").replace(",", "."))
                    if v and int(day[1]) < 32:  # son satır aylık ortalamadır
                        out.append((date(year, month, int(day[1])), v))
    return [p for p in series(out) if p[0] >= start]


# --- Tahviller ---

def treasury(columns=("2 Yr", "10 Yr")):
    out = {c: [] for c in columns}
    for year in (date.today().year - 1, date.today().year):
        url = f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv"
        for r in csv.DictReader(io.StringIO(text(url))):
            for c in columns:
                out[c].append((datetime.strptime(r["Date"], "%m/%d/%Y").date(), number(r[c])))
    return {c: series(s) for c, s in out.items()}


def ecb(key, start):
    rows = csv.DictReader(io.StringIO(text(f"https://data-api.ecb.europa.eu/service/data/{key}?startPeriod={start}&format=csvdata")))
    return series((period(r["TIME_PERIOD"]), number(r["OBS_VALUE"])) for r in rows)


def boe(code, start):
    url = ("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp?csv.x=yes"
           f"&Datefrom={start:%d/%b/%Y}&Dateto=now&SeriesCodes={code}&CSVF=TN&UsingCodes=Y")
    return series((datetime.strptime(r[0], "%d %b %Y").date(), number(r[1])) for r in csv.reader(io.StringIO(text(url))) if len(r) == 2 and r[0][:1].isdigit())


def japan(column="10Y"):
    base, out = "https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/", []
    for path in ("historical/jgbcme_all.csv", "jgbcme.csv"):
        rows = list(csv.reader(io.StringIO(text(base + path))))
        head = next(i for i, r in enumerate(rows) if r and r[0] == "Date")
        at = rows[head].index(column)
        out += [(date(*map(int, r[0].split("/"))), number(r[at])) for r in rows[head + 1:] if len(r) > at and re.match(r"\d{4}/", r[0])]
    return series(out)


def canada():
    rows = csv.reader(io.StringIO(text("https://www.bankofcanada.ca/valet/observations/BD.CDN.10YR.DQ.YLD/csv?recent=300")))
    return series((period(r[0]), number(r[1])) for r in rows if len(r) == 2 and re.match(r"\d{4}-\d\d-\d\d$", r[0]))


def australia():
    rows = list(csv.reader(io.StringIO(text("https://www.rba.gov.au/statistics/tables/csv/f2-data.csv"))))
    at = next(r for r in rows if r and r[0] == "Series ID").index("FCMYGBAG10D")
    return series((datetime.strptime(r[0], "%d-%b-%Y").date(), number(r[at])) for r in rows if len(r) > at and re.match(r"\d\d-\w{3}-\d{4}$", r[0]))


def sweden(start):
    return series((period(x["date"]), x["value"]) for x in json.loads(get(f"https://api.riksbank.se/swea/v1/Observations/SEGVB10YC/{start}")))


def norway():
    url = "https://data.norges-bank.no/api/data/GOVT_GENERIC_RATES/B.10Y.GBON.?lastNObservations=300&format=csv"
    return series((period(r["TIME_PERIOD"]), number(r["OBS_VALUE"])) for r in csv.DictReader(io.StringIO(text(url)), delimiter=";"))


def south_africa(start):
    """R209 (2036 vadeli) gösterge tahvilinin kapanış faizi."""
    url = f"https://custom.resbank.co.za/SarbWebApi/WebIndicators/Shared/GetTimeseriesObservations/MMRD709A/{start}/{date.today()}"
    return series((period(x["Period"][:10]), number(x["Value"])) for x in json.loads(get(url)))


# --- Ekonomik veriler ---

def fred(ids, start):
    """Aynı istekteki serilerin sıklığı aynı olmalı; yoksa FRED CSV yerine ZIP döndürür."""
    rows = csv.DictReader(io.StringIO(text(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={','.join(ids)}&cosd={start}")))
    out = {i: [] for i in ids}
    for r in rows:
        for i in ids:
            out[i].append((period(r["observation_date"]), number(r[i])))
    return {i: series(s) for i, s in out.items()}


def eurostat(dataset, start, **filters):
    q = urllib.parse.urlencode({"format": "JSON", "sinceTimePeriod": start, **filters})
    d = json.loads(get(f"https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/{dataset}?{q}"))
    if any(n != 1 for n, name in zip(d["size"], d["id"]) if name != "time"):
        raise ValueError(f"{dataset}: sorgu tek seri vermiyor")
    return series((period(t), d["value"].get(str(i))) for t, i in d["dimension"]["time"]["category"]["index"].items())


def oecd(flow, key, start):
    out = {}
    for r in csv.DictReader(io.StringIO(text(f"https://sdmx.oecd.org/public/rest/data/{flow}/{key}?startPeriod={start}&format=csvfile", timeout=60))):
        out.setdefault(r["REF_AREA"], []).append((period(r["TIME_PERIOD"]), number(r["OBS_VALUE"])))
    return {a: series(s) for a, s in out.items()}


def bis(name, freq, start, unit=None):
    """BIS toplu dosyası: {"TR": [...]}."""
    z = zipfile.ZipFile(io.BytesIO(get(f"https://data.bis.org/static/bulk/{name}_csv_flat.zip", timeout=90)))
    rows = csv.reader(io.TextIOWrapper(z.open(z.namelist()[0]), "utf-8"))
    col = {n.split(":")[0]: i for i, n in enumerate(next(rows))}
    f, a, t, v, u = (col[n] for n in ("FREQ", "REF_AREA", "TIME_PERIOD", "OBS_VALUE", "UNIT_MEASURE"))
    out = {}
    for r in rows:
        if r[t] >= start and r[f][0] == freq and (unit is None or r[u].startswith(unit)):
            x = number(r[v])
            if x is not None and x == x:
                out.setdefault(r[a].split(":")[0], []).append((period(r[t]), x))
    return {k: series(s) for k, s in out.items()}


def imf(code):
    return json.loads(get(f"https://www.imf.org/external/datamapper/api/v1/{code}", timeout=60))["values"][code]


# --- TCMB EVDS (ücretsiz anahtar ister) ---

FREQ = {"gün": 1, "hafta": 3, "ay": 5, "çeyrek": 6}


def evds(codes, start, freq):
    key = os.environ.get("EVDS_API_KEY", "").strip()
    if not key:
        raise PermissionError("EVDS_API_KEY yok")
    n = len(codes)
    url = (f"{EVDS}series={'-'.join(codes)}&startDate={start:%d-%m-%Y}&endDate={date.today():%d-%m-%Y}&type=json"
           f"&frequency={FREQ[freq]}&aggregationTypes={'-'.join(['last'] * n)}&formulas={'-'.join(['0'] * n)}")
    return evds_parse(json.loads(get(url, headers={"key": key})), codes)


def evds_parse(d, codes):
    out = {c: [] for c in codes}
    for r in d["items"]:
        day = period(r["Tarih"])
        for c in codes:
            v = r.get(c.replace(".", "_"))
            out[c].append((day, number(v) if v is not None else None))
    return {c: series(s) for c, s in out.items()}


def evds_list(group):
    key = os.environ.get("EVDS_API_KEY", "").strip()
    if not key:
        raise PermissionError("EVDS_API_KEY yok")
    d = json.loads(get(f"{EVDS}serieList/type=json&code={group}", headers={"key": key}, timeout=60))
    return [(x["SERIE_CODE"], x["SERIE_NAME"]) for x in (d if isinstance(d, list) else d["items"])]
