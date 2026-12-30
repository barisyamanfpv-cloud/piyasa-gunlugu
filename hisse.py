"""Haberde adı geçen borsa şirketlerini ve hisse kodlarını bulur.

Kod tahmin edilmez, iki açık listeden gelir: Borsa İstanbul için Foreks'in otomatik araçlara yayımladığı sembol listesi,
ABD için Nasdaq'ın günlük simge dosyası. Öteki ülkeler için aşağıdaki kısa tablo (WORLD) kullanılır. Yapay zekânın yazdığı
şirket de ancak bu listelerle eşleşirse gösterilir. Yatırım tavsiyesi değildir; yalnızca haberin kimi anlattığını yazar.
"""
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

LISTS = Path(__file__).resolve().parent / "cache" / "hisseler.json"
BIST_FILE = "https://www.foreks.com/sitemap-symbols.xml"
US_FILES = ("https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt", "https://www.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt")
REFRESH_DAYS = 7
MOST = 6  # bir haberde gösterilen en çok hisse

ASCII = str.maketrans("İIıŞşĞğÜüÖöÇçÂâÎîÛû’", "iiissgguuooccaaiiuu'")


def fold(s):
    """Türkçe harfleri sadeleştirir; uzunluk değişmez, böylece asıl metindeki yer bulunabilir."""
    return "".join(c.lower() if len(c.lower()) == 1 else c for c in s.translate(ASCII))


# Haberlerde unvanından farklı yazılan Türk şirketleri: kod -> (gösterilecek ad, haberdeki yazılışları)
LOCAL = {
    "THYAO": ("Türk Hava Yolları", "thy|turk hava yollari"), "EREGL": ("Erdemir", "erdemir|eregli demir"), "GARAN": ("Garanti BBVA", "garanti bbva(?! yatirim)|garanti bankasi"),
    "ISCTR": ("İş Bankası", "is bankasi"), "YKBNK": ("Yapı Kredi", "yapi kredi(?! yatirim| portfoy)"), "AKBNK": ("Akbank", "akbank"), "HALKB": ("Halkbank", "halkbank"),
    "VAKBN": ("VakıfBank", "vakifbank"), "KCHOL": ("Koç Holding", "koc holding"), "SAHOL": ("Sabancı Holding", "sabanci holding"), "SISE": ("Şişecam", "sisecam"),
    "TUPRS": ("Tüpraş", "tupras"), "ASELS": ("Aselsan", "aselsan"), "BIMAS": ("BİM", "bim(?=')|bim birlesik"), "MGROS": ("Migros", "migros"), "SOKM": ("Şok Marketler", "sok market"),
    "FROTO": ("Ford Otosan", "ford otosan"), "TOASO": ("Tofaş", "tofas"), "ARCLK": ("Arçelik", "arcelik"), "VESTL": ("Vestel", "vestel(?! beyaz)"), "TTKOM": ("Türk Telekom", "turk telekom"),
    "TCELL": ("Turkcell", "turkcell"), "PGSUS": ("Pegasus", "pegasus hava|pegasus(?=')"), "TAVHL": ("TAV Havalimanları", "tav havalimanlari"), "PETKM": ("Petkim", "petkim"), "SASA": ("SASA Polyester", "sasa polyester|sasa(?=')"),
    "HEKTS": ("Hektaş", "hektas"), "ENKAI": ("Enka İnşaat", "enka insaat|enka(?=')"), "KRDMD": ("Kardemir", "kardemir"), "EKGYO": ("Emlak Konut GYO", "emlak konut"), "ULKER": ("Ülker", "ulker biskuvi|ulker(?=')"),
    "CCOLA": ("Coca-Cola İçecek", "coca-cola icecek"), "DOAS": ("Doğuş Otomotiv", "dogus otomotiv"), "TURSG": ("Türkiye Sigorta", "turkiye sigorta"), "TSKB": ("TSKB", "tskb"), "KONTR": ("Kontrolmatik", "kontrolmatik"),
    "ENJSA": ("Enerjisa", "enerjisa"), "AKSEN": ("Aksa Enerji", "aksa enerji"), "ASTOR": ("Astor Enerji", "astor enerji"), "GUBRF": ("Gübretaş", "gubretas|gubre fabrikalari"), "ALARK": ("Alarko Holding", "alarko holding"), "DOHOL": ("Doğan Holding", "dogan holding"), "AGHOL": ("Anadolu Grubu", "anadolu grubu"),
    "TABGD": ("TAB Gıda", "tab gida"), "BRSAN": ("Borusan Boru", "borusan boru|borusan mannesmann"), "ODAS": ("Odaş", "odas elektrik|odas enerji"), "AYGAZ": ("Aygaz", "aygaz"), "LOGO": ("Logo Yazılım", "logo yazilim"),
    "KLYPV": ("Kalyon PV", "kalyon pv|kalyon gunes"), "TRALT": ("Türk Altın İşletmeleri", "turk altin isletmeleri|koza altin"),
    "ISMEN": ("İş Yatırım", "is yatirim"), "GEDIK": ("Gedik Yatırım", "gedik yatirim"), "ENPRA": ("Enpara Bank", "enpara"), "SKBNK": ("Şekerbank", "sekerbank"), "EFOR": ("Efor Yatırım", "efor yatirim"), "GOZDE": ("Gözde Girişim", "gozde girisim"), "PEKGY": ("Peker GYO", "peker gyo"),
}
# Yabancı şirketler: haberdeki yazılışı -> (kod, ad, borsa). ABD kodları günlük listeyle ayrıca doğrulanır.
WORLD = {
    "apple": ("AAPL", "Apple", ""), "microsoft": ("MSFT", "Microsoft", ""), "nvidia": ("NVDA", "Nvidia", ""), "google|alphabet": ("GOOGL", "Alphabet (Google)", ""),
    "amazon": ("AMZN", "Amazon", ""), "meta(?=')|meta platforms|facebook|instagram|whatsapp": ("META", "Meta", ""), "tesla": ("TSLA", "Tesla", ""), "oracle": ("ORCL", "Oracle", ""),
    "broadcom": ("AVGO", "Broadcom", ""), "intel": ("INTC", "Intel", ""), "amd": ("AMD", "AMD", ""), "micron": ("MU", "Micron", ""), "tsmc": ("TSM", "TSMC", ""), "qualcomm": ("QCOM", "Qualcomm", ""),
    "netflix": ("NFLX", "Netflix", ""), "uber": ("UBER", "Uber", ""), "snapchat|snap(?! election)": ("SNAP", "Snap", ""), "coinbase": ("COIN", "Coinbase", ""), "palantir": ("PLTR", "Palantir", ""),
    "palo alto networks": ("PANW", "Palo Alto Networks", ""), "crowdstrike": ("CRWD", "CrowdStrike", ""), "boeing": ("BA", "Boeing", ""), "stellantis": ("STLA", "Stellantis", ""), "general motors": ("GM", "General Motors", ""),
    "johnson & johnson": ("JNJ", "Johnson & Johnson", ""), "pfizer": ("PFE", "Pfizer", ""), "eli lilly": ("LLY", "Eli Lilly", ""), "moderna": ("MRNA", "Moderna", ""), "jpmorgan": ("JPM", "JPMorgan", ""),
    "goldman sachs": ("GS", "Goldman Sachs", ""), "morgan stanley": ("MS", "Morgan Stanley", ""), "bank of america": ("BAC", "Bank of America", ""), "citigroup": ("C", "Citigroup", ""), "wells fargo": ("WFC", "Wells Fargo", ""),
    "blackrock": ("BLK", "BlackRock", ""), "intercontinental exchange": ("ICE", "Intercontinental Exchange", ""), "exxon": ("XOM", "ExxonMobil", ""), "chevron": ("CVX", "Chevron", ""), "walmart": ("WMT", "Walmart", ""),
    "starbucks": ("SBUX", "Starbucks", ""), "mcdonald's": ("MCD", "McDonald's", ""), "nike": ("NKE", "Nike", ""), "walt disney|disney": ("DIS", "Walt Disney", ""), "alibaba": ("BABA", "Alibaba", ""), "nrg energy|nrg(?=')": ("NRG", "NRG Energy", ""),
    "american airlines": ("AAL", "American Airlines", ""), "berkshire hathaway": ("BRK.B", "Berkshire Hathaway", ""), "lockheed martin": ("LMT", "Lockheed Martin", ""), "ge vernova": ("GEV", "GE Vernova", ""),
    "sumitomo mitsui|smfg": ("SMFG", "Sumitomo Mitsui", ""), "toyota": ("TM", "Toyota", ""), "asml": ("ASML", "ASML", ""), "novo nordisk": ("NVO", "Novo Nordisk", ""), "spotify": ("SPOT", "Spotify", ""),
    "spacex": ("SPCX", "SpaceX", ""), "anthropic": ("ANT", "Anthropic", ""),
    "samsung sdi": ("006400", "Samsung SDI", "Kore"), "samsung(?! sdi)": ("005930", "Samsung Electronics", "Kore"), "sk hynix": ("000660", "SK Hynix", "Kore"), "kia": ("000270", "Kia", "Kore"), "hyundai": ("005380", "Hyundai Motor", "Kore"),
    "softbank": ("9984", "SoftBank", "Tokyo"), "byd": ("1211", "BYD", "Hong Kong"), "tencent": ("0700", "Tencent", "Hong Kong"), "xiaomi": ("1810", "Xiaomi", "Hong Kong"), "yes bank": ("YESBANK", "Yes Bank", "Hindistan"),
    "airbus": ("AIR", "Airbus", "Paris"), "kering|gucci": ("KER", "Kering", "Paris"), "lvmh": ("MC", "LVMH", "Paris"), "totalenergies": ("TTE", "TotalEnergies", "Paris"), "reckitt": ("RKT", "Reckitt", "Londra"),
    "hsbc": ("HSBA", "HSBC", "Londra"), "barclays": ("BARC", "Barclays", "Londra"), "volkswagen": ("VOW3", "Volkswagen", "Frankfurt"), "deutsche bank": ("DBK", "Deutsche Bank", "Frankfurt"), "siemens": ("SIE", "Siemens", "Frankfurt"),
    "icelandair": ("ICEAIR", "Icelandair", "İzlanda"), "nestle": ("NESN", "Nestlé", "Zürih"), "ubs": ("UBSG", "UBS", "Zürih"),
}
LEGAL = re.compile(r"\s+(?:ve|sanayi+|san\.|ticaret|tic\.|anonim|a\.\s*ş|a\.\s*o|t\.\s*a|t\.a\.ş|as\b|fabrikas[ıi]|fabrikalar[ıi]|i[şs]letmeleri|pazarlama)(?=[\s.]|$).*", re.I)
# Tek başına şirketi anlatan adlar. Öteki şirketler en az iki kelimeyle ya da hisse koduyla eşleşir:
# "Yükselen Çelik", "Gelecek Varlık" gibi adların ilk kelimesi sıradan cümlelerde de geçiyor.
SINGLE = set("""ahlatci akcansa akenerji akmerkez aksigorta albaraka arzum aydem bagfas banvit baticim bigchefs biotrend bossa brisa carrefoursa cemtas
cimsa cimentas datagate demisas derimod despec doktas egeplast erbosan europower fonet gentas gezinomi goknur grainturk inveo jantsa kalekim kaplamin karsan
kartonsan katmerciler kerevitas kimteks kizilbuk klimasan kocaer konfrut kordsa koroplast korteks mackolik margun meditera naturelgaz netas obase oncosem
otokar panelsan papilon parsan petrokent polisan sanica sarkuysan sarten sinpas smartiks soktas suwen tekfen teknosa torunlar tukas turcas tureks
vakko yatas yibitas yunsa zedur koton ebebek reeder enerya gulermak mopas baydoner tatlipinar hatsan borlease orzaks isvea netcad kaleseramik
katilimevim limak""".split())
# Haberde çoğunlukla görüş bildiren taraf olarak geçen kurumlar; hissesi ancak haber kurumun kendisini anlatıyorsa ilgilidir.
ANALYSTS = {"GS", "JPM", "MS", "BAC", "C", "WFC", "BLK", "BARC", "HSBA", "DBK", "UBSG", "ISMEN", "GEDIK", "INVEO", "INFO", "OSMEN", "OYYAT", "TERA", "SKYMD", "UNLU"}
OPINION_RE = re.compile(r"tahmin|beklenti|bekliyor|ongor|hedef fiyat|analist|ekonomist|stratejist|tavsiye|raporun|notunda|senaryo|yatirim bankalari")
# Sembol listesinde endeks, fon ve varantlar da var; şirket hissesi olmayanlar alınmaz.
NOT_SHARE_RE = re.compile(r"^bist-|temerr|portfoy|agirlik|sertifika|varant|-byf|-gms$|referans|iklim|surdurulebilirlik|istirakleri|^qnb-temiz")
SUFFIX_RE = re.compile(r",? (?:Inc|Incorporated|Corp|Corporation|Ltd|Limited|plc|N\.V|S\.A|Company|Co|Holdings?|Group)\b\.?.*$")


def parse_bist(page):
    """Kod -> sade harfli ad: .../sembol-detay/H2037321/tckrc/kirac-galvaniz -> TCKRC: "kirac galvaniz"."""
    out = {}
    for code, name in re.findall(r"/sembol-detay/H\d+/([a-z][a-z0-9]{3,4})/([a-z0-9-]+)", page):
        if not NOT_SHARE_RE.search(name):
            out[code.upper()] = re.sub(r"\bgmyo\b", "gyo", name.replace("-", " "))
    return out


def parse_us(*files):
    """Yalnızca şirket hisseleri; fon, varant, birim ve test kodları alınmaz."""
    out = {}
    for text in files:
        head, *lines = [l.strip().split("|") for l in text.strip().splitlines()]
        col = {h: i for i, h in enumerate(head)}
        for l in lines:
            if len(l) < len(head) or l[col["ETF"]] == "Y" or l[col["Test Issue"]] == "Y":
                continue
            name = l[col["Security Name"]]  # son satır dosyanın tarihidir, adı boştur
            if not name or re.search(r"warrant|\bunits?\b|\brights?\b|preferred|\bnotes?\b|debenture|\bfund\b|\btrust units", name, re.I):
                continue
            market = {"N": "NYSE", "A": "NYSE American"}.get(l[col["Exchange"]]) if "Exchange" in col else "Nasdaq"
            if market:
                name = re.split(r" - | Common | Class [A-C]\b| American Deposit| Ordinary | Unsponsored", name)[0]
                out[l[0]] = [name.strip(" ,."), market]
    return out


def refresh(fetch, allowed, now=None):
    """Listeleri haftada bir yeniler. Kaynak açılmazsa ya da eksik gelirse eldeki liste kalır."""
    now = now or datetime.now(timezone.utc)
    old = load()
    if old["day"] and now - datetime.fromisoformat(old["day"]).replace(tzinfo=timezone.utc) < timedelta(days=REFRESH_DAYS):
        return old
    try:
        if not all(map(allowed, (BIST_FILE, *US_FILES))):
            raise RuntimeError("robots.txt izin vermiyor")
        bist = parse_bist(fetch(BIST_FILE).decode("utf-8", "replace"))
        us = parse_us(*(fetch(u).decode("utf-8", "replace") for u in US_FILES))
        if len(bist) < 400 or len(us) < 3000:
            raise RuntimeError(f"liste eksik ({len(bist)}, {len(us)})")
    except Exception as e:
        print(f"HİSSE LİSTESİ: yenilenemedi ({type(e).__name__}: {e})")
        return old
    new = {"day": now.date().isoformat(), "bist": bist, "us": us}
    LISTS.parent.mkdir(exist_ok=True)
    LISTS.write_text(json.dumps(new, ensure_ascii=False, separators=(",", ":"), sort_keys=True), "utf-8")
    return new


def load():
    try:
        return json.loads(LISTS.read_text("utf-8"))
    except (OSError, ValueError):
        return {"day": "", "bist": {}, "us": {}}


# İki kelimesi de sıradan olan ya da başka bir kurumu çağrıştıran adlar ("Avrupa Yatırım Bankası").
VAGUE = {"avrupa yatirim", "global yatirim", "euro yatirim", "dunya holding", "ata yatirim", "yeni gimat", "yesil yatirim", "yesil yapi",
         "bati ege", "ekim turizm", "euro trend", "turk ilac"}


def proper(s):
    """Haberde büyük harfle yazılmış adı düzeltir: "PAPİLON Savunma" -> "Papilon Savunma"."""
    lower = lambda w: w.replace("I", "ı").replace("İ", "i").lower()
    return " ".join(w[0] + lower(w[1:]) if len(w) > 3 and w.isupper() else w for w in s.split())


class Finder:
    def __init__(self, lists):
        self.bist, self.us = lists["bist"], lists["us"]
        self.names = [(p, self.local(c)) for c, (_, p) in LOCAL.items() if c in self.bist]
        known = re.compile("|".join(p for _, p in LOCAL.values()))
        for code, name in self.bist.items():
            words = name.split()
            two = " ".join(words[:2])
            if words[0] in SINGLE:
                self.names.append((words[0], self.local(code)))
            elif len(words) > 1 and len(words[0]) > 1 and two not in VAGUE and not known.match(name):
                self.names.append((re.escape(two).replace(r"\ ", " "), {**self.local(code), "spelled": True}))
        for pattern, (code, name, market) in WORLD.items():
            if market or code in self.us:
                self.names.append((pattern, {"code": code, "name": name, "market": market or self.us[code][1]}))
        self.names = [(re.compile(r"(?<![\w-])(?:" + p + r")(?![\w-])"), s) for p, s in self.names]

    def local(self, code):
        name = LOCAL[code][0] if code in LOCAL else self.bist[code].title().replace("Gyo", "GYO")
        return {"code": code, "name": name, "market": "Borsa İstanbul"}

    def by_name(self, text):
        """Metinde adı geçen şirketler, geçiş sırasıyla. Şirket adının her kelimesi büyük harfle başlar; "gelecek yatırım" eşleşmez."""
        text = re.sub(r"\s", " ", text)
        plain, found = fold(text), []
        for pattern, stock in self.names:
            for m in pattern.finditer(plain):
                written = text[m.start():m.end()]
                if not written[0].isupper() or stock.get("spelled") and not all(w[0].isupper() or not w[0].isalpha() for w in written.split()):
                    continue
                if stock["market"] == "Borsa İstanbul" and stock["code"] not in LOCAL:
                    name = proper(written)  # Türkçe harfler haberdeki yazımdan
                    if self.bist[stock["code"]].endswith(" gyo") and not name.endswith("GYO"):
                        name += " GYO"
                    stock = {"code": stock["code"], "name": name, "market": stock["market"]}
                found.append((m.start(), stock))
                break
        return [s for _, s in sorted(found, key=lambda x: x[0])]

    def by_code(self, codes):
        return [self.local(c) for c in codes if c in self.bist]

    def confirm(self, name, code):
        """Yapay zekânın yazdığı şirket. Bilinen adla eşleşmezse kodu listede olmalı ve listedeki ad da tutmalı."""
        known = self.by_name(name[:1].upper() + name[1:])
        if known:
            return known[0]
        code = re.sub(r"\.(?:IS|E)$", "", code.strip().upper())
        first = next(iter(re.findall(r"\w{3,}", fold(name))), None)
        if code in self.bist and first in self.bist[code].split():
            return {**self.local(code), "name": LOCAL[code][0] if code in LOCAL else proper(name)}
        if code in self.us and first in re.findall(r"\w+", fold(self.us[code][0])):
            return {"code": code, "name": SUFFIX_RE.sub("", self.us[code][0]), "market": self.us[code][1]}
        return None

    def stocks(self, n):
        s = n.get("summary") or {}
        # Çevrilmiş haberde yalnızca Türkçe metin: İngilizce başlıkta "Intel", "Snap" sıradan kelime de olabiliyor.
        head = " . ".join(filter(None, [s.get("title_tr") if n.get("lang") == "en" else n["title"], n.get("title_tr"), s.get("text") or n.get("desc")]))
        found = self.by_name(head)
        title = {x["code"] for x in self.by_name(n.get("title_tr") or n["title"])}
        found = [x for x in found if x["code"] not in ANALYSTS or x["code"] in title and not OPINION_RE.search(fold(head))]
        found += self.by_code(s.get("codes") or []) + [x for x in (self.confirm(*c) for c in s.get("companies") or []) if x]
        return list({x["code"]: x for x in found}.values())[:MOST]


# Haber metnindeki "Karel Elektronik (KAREL)" ve "KONTR'de" yazımları.
CODE_RE = re.compile(r"\(([A-Z]{4,5})(?:\.(?:IS|E))?\)|(?<![\w(])([A-Z]{5})(?=['’]| pay| hisse)")


def codes(text):
    """Haberin kendi yazdığı hisse kodları. Çok sayıda kod varsa haber değil, hisse listesidir."""
    found = list(dict.fromkeys(a or b for a, b in CODE_RE.findall(text)))
    return found if len(found) <= 2 * MOST else []


def attach(news, lists):
    finder = Finder(lists)
    for section in news.values():
        for n in section:
            if not n.get("author"):
                n["stocks"] = finder.stocks(n)
            for k in ("codes", "companies"):
                (n.get("summary") or {}).pop(k, None)
