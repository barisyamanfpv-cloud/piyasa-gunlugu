"""Hangi bildirimin gideceğine karar verir ve cihazlara haber verir.

Karar: topla.py içinden decide(). Gönderme: sayfa yayınlandıktan sonra "python bildirim.py".
Bildirimin metni sitedeki data/bildirim.json dosyasındadır. Cihaza yalnızca "yeni bir şey var" işareti gider,
metni cihaz kendisi okur; Apple'dan haber içeriği geçmez.

GitHub'daki gizli ayarlar: BILDIRIM_ANAHTAR (imza anahtarı), BILDIRIM_IPAD ve BILDIRIM_IPHONE (cihaz kodları).
"""
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "cache" / "bildirim.json"
OUT = ROOT / "site" / "data" / "bildirim.json"
MARKETS = ROOT / "site" / "data" / "piyasa.js"

# İmza anahtarının herkese açık yarısı; app.js içindekiyle aynı olmalı.
PUBLIC = "BPv3_6NGm393FuLM5XOWnFxwJgZbASwL1LvTHriwfKycMSm8OGLQU33Y6Cwl9UaQ_FVgpIqC9jWXU66hVoVeidc"
CONTACT = "mailto:noreply@example.com"  # servis bir iletişim adresi istiyor; kişisel bilgi verilmez
SERVICES = re.compile(r"(?:^|\.)push\.apple\.com$|^fcm\.googleapis\.com$|^updates\.push\.services\.mozilla\.com$")

TR = timezone(timedelta(hours=3))
MORNING = range(8, 12)    # sabah özeti bu saatlerdeki ilk güncellemede gider
AWAKE = range(7, 23)      # önemli gelişme yalnızca bu saatlerde
MAX_IMPORTANT = 3         # günde
KEEP_HOURS = 12           # cihaz kapalıysa bu süre içindekiler sonradan gösterilir
SECTIONS = ("dunya", "ekonomi", "siyaset")
# Yeni dönemi yayımlanınca bildirilen veriler. Fed ve ECB kararları karar günü haberlerden bildirilir.
DATA = ("tr_cpi", "tr_cpi_m", "tr_ppi", "tr_rate", "tr_gdp", "tr_ca", "us_cpi", "us_core", "us_nfp", "us_jobless", "us_pce", "us_gdp", "ea_cpi")
MONTHS = "Ocak Şubat Mart Nisan Mayıs Haziran Temmuz Ağustos Eylül Ekim Kasım Aralık".split()

# Bir haberin "önemli" sayılması için son 3 saatte kaç ayrı kaynakta çıkması gerektiği.
NEEDED = {"dunya": 3, "ekonomi": 3, "siyaset": 4, "sirket": 3}
# İngilizce kaynaklar aynı olaya çok farklı başlık atar; orada ortak konu kelimesi de sayılır ("Cuba" gibi).
NEEDED_TOPIC = 4
# Siyaset haberi yalnızca piyasayı ilgilendirebilecek bir olaysa bildirilir; tepki ve demeçler sayılmaz.
POLITICS = re.compile(r"seçim|kabine|istifa|görevden|atandı|yaptırım|anayasa|vergi|faiz|savaş|saldırı|ateşkes|olağanüstü|"
                      r"tutuklan|gözaltı|kayyum|kapatma davası|deprem|tarife|anlaşma|sınır", re.I)
REACTION = re.compile(r"tepki|kına|taziye|ilişkin açıklama|değerlendir|\bmesaj|[\"“']$|: [\"“']", re.I)
# Merkez bankasının kendi karar duyurusu tek başına yeterlidir.
OFFICIAL = {"Fed": re.compile(r"FOMC statement", re.I), "ECB": re.compile(r"^monetary policy decisions?", re.I)}
# Her gün tekrarlanan haberler: gün sonu kapanışı, altın fiyatı gibi.
ROUTINE = re.compile(
    r"güne .*(?:başla|yüksel|düş)|günü .*(?:kapat|tamamla|bitir)|(?:borsa|bist|piyasa).*(?:kapanış|kapandı|açılış|açıldı)|"
    r"(?:altın|döviz|dolar|euro|akaryakıt|benzin|motorin)\w* "
    r"(?:fiyat|kur)|ne kadar|kaç (?:tl|lira)|son durum|\bişte\b|hava durumu|stocks? (?:close|open|end)|stock futures|live updates", re.I)
# Bu kelimeler geçiyorsa olay sıradan sayılmaz.
STRONG = re.compile(r"rekor|tarihi|sert |çakıl|devre kesici|sürpriz|olağanüstü|\brecord|plunge|crash|surge|emergency|unexpected|halted", re.I)


def percent(s):
    return re.sub(r"\byüzde\s+([-+]?\d+(?:[.,]\d+)*)(?!\s+yüzde puan)", r"%\1", s, flags=re.I)


def short(s, limit):
    s = percent(s)
    return s if len(s) <= limit else s[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def headline(n):
    return n.get("title_tr") or n["title"]


def words(title):
    return {w[:5] for w in re.findall(r"\w+", title.lower()) if len(w) > 2}


def same_story(a, b):
    a, b = set(a), set(b)
    return len(a & b) >= 3 and len(a & b) / max(1, min(len(a), len(b))) >= 0.5


def important(news, sent):
    """Son saatlerde en çok kaynakta çıkan, daha önce bildirilmemiş haber."""
    found = []
    for section in (*SECTIONS, "sirket"):
        for n in news.get(section, []):
            official = n["source"] in OFFICIAL and OFFICIAL[n["source"]].search(n["title"])
            extra = max(n.get("recent", 0) - NEEDED[section], n.get("recent_topic", 0) - NEEDED_TOPIC)
            if not official and (extra < 0 or (ROUTINE.search(n["title"]) and not STRONG.search(n["title"]))):
                continue
            if section == "siyaset" and (not POLITICS.search(n["title"]) or REACTION.search(n["title"])):
                continue
            if section == "sirket" and not STRONG.search(n["title"]):  # tek şirketin olağan haberi bildirilmez
                continue
            links = {n["link"], *(o["link"] for o in n["others"])}
            topic = n.get("topic")
            if any(s["link"] in links or (topic and s.get("topic") == topic) or same_story(s["words"], words(n["title"])) for s in sent):
                continue
            roundup = len(re.findall(r",|—|;", n["title"]))  # birkaç konuyu birden anan başlık yerine olayı anlatan seçilsin
            found.append((bool(official), extra, -roundup, n))
    return max(found, key=lambda x: x[:3], default=(None,))[-1]


def amount(v, unit, dec):
    s = f"{abs(v):,.{dec}f}".translate(str.maketrans(",.", ".,"))
    minus = "-" if v < 0 and s.strip("0,.") else ""
    return f"{minus}%{s}" if unit == "%" else f"{minus}{s} {unit}"


def data_line(i):
    y, m, d = map(int, i["date"].split("-"))
    when = {"çeyrek": f"{(m + 2) // 3}. çeyrek", "ay": MONTHS[m - 1]}.get(i["freq"], f"{d} {MONTHS[m - 1]}")
    before = "" if i.get("prev") is None else ", önceki " + amount(i["prev"], i["unit"], i["dec"])
    return f"{i['name'].strip()} ({when}): {amount(i['last'], i['unit'], i['dec'])}{before}"


def releases(known):
    """Son bildirimden bu yana yeni dönemi yayımlanan önemli veriler: [(bölge, veri), …]. known: {kod: bildirilen dönem}."""
    try:
        t = MARKETS.read_text("utf-8")
        groups = json.loads(t[t.index("{"):].rstrip().rstrip(";"))["macro"]
    except (OSError, ValueError, KeyError):
        return []
    found = [(g["name"], i) for g in groups for i in g["items"] if i["id"] in DATA]
    for _, i in found:
        known.setdefault(i["id"], i["date"])  # ilk çalışmada bildirim yağmasın
    return sorted((x for x in found if x[1]["date"] > known[x[1]["id"]]), key=lambda x: DATA.index(x[1]["id"]))


def load_state():
    try:
        return json.loads(STATE.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def decide(news, now, devices=None):
    """Bu güncellemede gidecek bildirimi seçer (en fazla bir tane) ve sitedeki dosyaya yazar."""
    devices = os.environ.get("BILDIRIM_CIHAZ", "").split() if devices is None else devices
    state, local, new = load_state(), now.astimezone(TR), None
    if state.get("day") != local.date().isoformat():
        state = {**state, "day": local.date().isoformat(), "morning": False, "count": 0}
    recent = [n for n in state.get("list", []) if now - datetime.fromisoformat(n["time"]) < timedelta(hours=KEEP_HOURS)]
    sent = [s for s in state.get("sent", []) if now - datetime.fromisoformat(s["time"]) < timedelta(hours=48)]
    stamp = now.isoformat(timespec="seconds")
    known = state.get("devices", [])
    current = [hashlib.sha256(d.encode()).hexdigest()[:12] for d in devices]  # kodun kendisi depoya yazılmaz
    tops = [news[s][0] for s in SECTIONS if news.get(s)]
    told = dict(state.get("data", {}))
    data = releases(told)
    if not current:
        told.update({i["id"]: i["date"] for _, i in data})

    if set(current) - set(known):
        new = {"title": "Bildirimler açıldı", "body": "Sabah özeti ve önemli gelişmeler bu cihaza gelecek.", "link": ""}
    elif current and data and local.hour in AWAKE:
        places = list(dict.fromkeys(p for p, _ in data))
        new = {"title": "Veri açıklandı: " + ", ".join(places), "link": "veri",
               "body": "\n".join((f"{p}, " if len(places) > 1 else "") + data_line(i) for p, i in data[:5])}
        told.update({i["id"]: i["date"] for _, i in data})
    elif current and local.hour in MORNING and not state["morning"] and tops:
        new = {"title": "Günün öne çıkanları", "body": "\n".join("• " + short(headline(n), 90) for n in tops), "link": ""}
        state["morning"] = True
        sent += [{"time": stamp, "link": n["link"], "words": sorted(words(n["title"]))} for n in tops]
    elif current and local.hour in AWAKE and state["count"] < MAX_IMPORTANT:
        n = important(news, sent)
        if n:
            count = max(len(n["others"]) + 1, n.get("recent_topic", 0))
            text = (n.get("summary") or {}).get("text", "")
            new = {"title": "Önemli gelişme" + (f" · {count} kaynakta" if count > 1 else f" · {n['source']}"),
                   "body": short(headline(n), 120) + ("\n" + short(text, 160) if text else ""), "link": n["link"]}
            state["count"] += 1
            sent.append({"time": stamp, "link": n["link"], "topic": n.get("topic"), "words": sorted(words(n["title"]))})
    if new:
        recent = [{"id": stamp, "time": stamp, **new}] + recent[:2]
    state.update(list=recent, sent=sent, devices=current, data=told)
    for path, data in ((STATE, state), (OUT, {"send": bool(new), "list": recent})):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=0), "utf-8")
    return new


# --- Gönderme ------------------------------------------------------------

def b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def raw_signature(der):
    """openssl'in DER imzasını, servisin beklediği 64 baytlık biçime çevirir."""
    def integer(i):
        size = der[i + 1]
        return der[i + 2:i + 2 + size].lstrip(b"\0").rjust(32, b"\0"), i + 2 + size
    r, i = integer(2)
    s, _ = integer(i)
    return r + s


def token(audience, key, now):
    """Mesajı bizim gönderdiğimizi kanıtlayan imzalı belge (VAPID, RFC 8292)."""
    secret = base64.urlsafe_b64decode(key + "=" * (-len(key) % 4))
    if len(secret) != 32:
        raise ValueError("imza anahtarı eksik veya hatalı kopyalanmış")
    head = b64(json.dumps({"typ": "JWT", "alg": "ES256"}).encode())
    body = b64(json.dumps({"aud": audience, "exp": int(now) + 6 * 3600, "sub": CONTACT}).encode())
    der = bytes.fromhex("30310201010420") + secret + bytes.fromhex("a00a06082a8648ce3d030107")
    with tempfile.TemporaryDirectory() as d:  # klasör yalnızca bu kullanıcıya açıktır ve hemen silinir
        path = Path(d) / "k"
        path.write_bytes(der)
        sign = subprocess.run([os.environ.get("OPENSSL", "openssl"), "dgst", "-sha256", "-sign", str(path), "-keyform", "DER"],
                              input=f"{head}.{body}".encode(), capture_output=True)
    if sign.returncode:
        raise ValueError("imza anahtarı okunamadı")
    return f"{head}.{body}.{b64(raw_signature(sign.stdout))}"


def push(device, key, now=None):
    """Cihaza boş bir işaret gönderir. Sonuç: None başarılı, metin ise hata."""
    url = urllib.parse.urlsplit(device)
    if url.scheme != "https" or not SERVICES.search(url.hostname or ""):
        return "cihaz kodu tanınmadı"
    req = urllib.request.Request(device, b"", {
        "Authorization": f"vapid t={token(f'https://{url.netloc}', key, now or time.time())}, k={PUBLIC}",
        "TTL": str(KEEP_HOURS * 3600), "Urgency": "high", "Topic": "gunluk", "Content-Type": "application/octet-stream"}, method="POST")
    for wait in (3, 10, None):
        try:
            with urllib.request.urlopen(req, timeout=15):
                return None
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                return "cihaz kaydı sona ermiş, bildirimler iPad'den yeniden açılmalı"
            error = f"HTTP {e.code} {e.read(200).decode('utf-8', 'replace')}".strip()
            if e.code < 500 and e.code != 429:
                return error
        except OSError as e:
            error = type(e).__name__
        if wait:
            time.sleep(wait)
    return error


def main():
    if not json.loads(OUT.read_text("utf-8"))["send"]:
        print("Yeni bildirim yok.")
        return
    key, devices = os.environ.get("BILDIRIM_ANAHTAR", "").strip(), os.environ.get("BILDIRIM_CIHAZ", "").split()
    if not key:
        print("::warning title=Bildirim::BILDIRIM_ANAHTAR tanımlı değil")
        return
    for i, device in enumerate(devices, 1):
        try:
            error = push(device, key)
        except ValueError as e:
            error = str(e)
        print(f"::warning title=Bildirim::{i}. cihaza gönderilemedi: {error}" if error else f"{i}. cihaza gönderildi.")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
