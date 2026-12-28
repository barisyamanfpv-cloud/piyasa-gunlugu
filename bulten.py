"""Türkiye 5 yıllık CDS ve EM ortalaması (CDX EM): Halkbank'ın herkese açık günlük bülteninden (PDF).

CDS için ücretsiz, resmî bir günlük veri servisi yok. Bülten her iş günü sabahı yayımlanır ve bir önceki iş
gününün kapanışını verir. Kapanış ilk sayfadaki tablodan, son bir yılın günlük değerleri ikinci sayfadaki
grafiğin çizim noktalarından okunur. PDF, ek kütüphane gerekmesin diye burada sınırlı biçimde çözülür.
"""
import re
import zlib
from datetime import timedelta

import kaynaklar as k

MONTHS = "ocak subat mart nisan mayis haziran temmuz agustos eylul ekim kasim aralik".split()
FOLDER = "https://www.halkbank.com.tr/content/dam/corporate-website/tr/dokumanlar/yatirim/raporlar/halkbank-gunluk-bulten"
LIMIT = 30_000_000  # açılmış akış için üst sınır (bayt)
HEX = rb"<([0-9A-Fa-f]+)>"
TOKEN = re.compile(rb"\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]*>|/[^\s/\[\]()<>]+|\[|\]|[-+.\d]+|[A-Za-z'\"*]+", re.S)


def address(day):
    return f"{FOLDER}/{day.year}/{MONTHS[day.month - 1]}/Gunluk-Bulten-{day:%d-%m-%Y}.pdf"


def objects(raw):
    """PDF nesneleri: numara -> (başlık, açılmış akış)."""
    out = {}
    for m in re.finditer(rb"(?:^|[\r\n ])(\d+) 0 obj\b(.*?)endobj", raw, re.S):
        head, _, data = m[2].partition(b"stream")
        if data:
            data = data[:data.rfind(b"endstream")].lstrip(b"\r\n")
            if b"FlateDecode" in head:
                try:
                    data = zlib.decompressobj().decompress(data, LIMIT)
                except zlib.error:
                    data = b""
        out[int(m[1])] = (head, data)
    return out


def letters(data):
    """Yazı tipinin ToUnicode tablosu: karakter kodu -> harf."""
    out, u = {}, lambda h: bytes.fromhex(h.decode()).decode("utf-16-be", "replace")
    for block in re.findall(rb"beginbfchar(.*?)endbfchar", data, re.S):
        out.update({int(a, 16): u(b) for a, b in re.findall(HEX + rb"\s*" + HEX, block)})
    for block in re.findall(rb"beginbfrange(.*?)endbfrange", data, re.S):
        for a, b, c, many in re.findall(HEX + rb"\s*" + HEX + rb"\s*(?:" + HEX + rb"|\[(.*?)\])", block, re.S):
            first, last = int(a, 16), min(int(b, 16), int(a, 16) + 0xFFFF)
            if c:
                out.update({first + i: chr(int(c, 16) + i) for i in range(last - first + 1) if int(c, 16) + i < 0x110000})
            else:
                out.update({first + i: u(h) for i, h in enumerate(re.findall(HEX, many))})
    return out


def spelled(s, font):
    """Yazılar iki baytlık harf numarasıyla (<…>), sayılar düz metin olarak ((…)) gelir."""
    if s[:1] == b"(":
        return re.sub(rb"\\(.)", rb"\1", s[1:-1], flags=re.S).decode("cp1252", "replace")
    codes = bytes.fromhex(re.sub(rb"\s", b"", s[1:-1]).decode())
    return "".join(font.get(codes[i] << 8 | codes[i + 1], "") for i in range(0, len(codes) - 1, 2))


def forms(raw):
    """Bültendeki tablo ve grafikler (Form nesneleri): çizim komutları ve {yükseklik: [(x, yazı)]}."""
    objs = objects(raw)
    fonts = {}
    for num, (head, _) in objs.items():
        m = re.search(rb"/ToUnicode (\d+) 0 R", head)
        if m and int(m[1]) in objs:
            fonts[num] = letters(objs[int(m[1])][1])
    for head, data in objs.values():
        if b"/Subtype/Form" not in head.replace(b" ", b"") or not data:
            continue
        names = {n: fonts.get(int(i), {}) for n, i in re.findall(rb"/(F\d+) (\d+) 0 R", head)}
        rows, args, font, x, y = {}, [], {}, 0.0, 0.0
        for t in TOKEN.findall(data):
            if not (t[:1].isalpha() or t[:1] in b"'\""):
                args.append(t)
                continue
            try:
                if t == b"Tf":
                    font = names.get(args[-2][1:], {})
                elif t == b"Tm":
                    x, y = float(args[-2]), float(args[-1])
                elif t in (b"Td", b"TD"):
                    x, y = x + float(args[-2]), y + float(args[-1])
                elif t in (b"Tj", b"TJ"):
                    word = "".join(spelled(a, font) for a in args if a[:1] in b"<(")
                    rows.setdefault(round(y), []).append((x, word.strip()))
            except (IndexError, ValueError):
                pass
            args = []
        yield data, rows


def table_rows(raw):
    """Satırlar yukarıdan aşağıya, hücre metinleri soldan sağa."""
    for _, rows in forms(raw):
        for _, cells in sorted(rows.items(), reverse=True):
            yield [c for _, c in sorted(cells) if c]


def cds_in(raw):
    """Tablodaki "Türkiye 5 Yıllık CDS" satırının kapanış değeri (baz puan)."""
    for cells in table_rows(raw):
        if cells and re.fullmatch(r"Türkiye\s*5\s*Yıllık\s*CDS", cells[0]) and len(cells) > 1:
            v = float(cells[1].replace(".", "").replace(",", "."))
            if 30 <= v <= 3000:
                return v
    raise ValueError("bültende CDS satırı bulunamadı")


def history_in(raw, last):
    """Grafikteki iki çizgi: Türkiye CDS'i (sol eksen) ve CDX EM (sağ eksen), son değerin günü `last`.

    Çizginin her noktası bir iş günüdür. Beklenen düzen bozulmuşsa tahmin yürütülmez, hata verilir.
    """
    n = rb"(-?[\d.]+)"
    for data, rows in forms(raw):
        words = [(x, y, w) for y, cells in rows.items() for x, w in cells]
        names = [w for _, w in sorted((x, w) for x, _, w in words if "CDS" in w)]
        if len(names) != 2 or not names[0].startswith("Türkiye 5 Yıl") or not names[1].startswith("CDX EM 5 Yıl"):
            continue
        base = re.search(n + rb" " + n + rb" m\s+" + n + rb" " + n + rb" l\s+S", data)  # alttaki eksen çizgisi
        paths = [[(float(x), float(y)) for x, y in re.findall(n + rb" " + n + rb" [ml]\b", p)]
                 for p in re.findall(rb"(?:-?[\d.]+ -?[\d.]+ [ml]\s+){100,}", data)]
        if not base or base[2] != base[4] or len(paths) != 2 or len(paths[0]) != len(paths[1]):
            break
        days = [last]
        while len(days) < len(paths[0]):
            days.append(close_day(days[-1]))
        days.reverse()
        middle, out = (float(base[1]) + float(base[3])) / 2, []
        for path, side in zip(paths, (lambda x: x < middle, lambda x: x > middle)):
            axis = sorted((y, float(w)) for x, y, w in words if side(x) and re.fullmatch(r"\d+", w))
            (y0, v0), (y1, v1) = axis[0], axis[-1]
            width = (path[-1][0] - path[0][0]) / (days[-1] - days[0]).days
            if v1 <= v0 or any(abs((x - path[0][0]) / width - (d - days[0]).days) > 0.9 for (x, _), d in zip(path, days)):
                raise ValueError("bültendeki CDS grafiği beklenen düzende değil")
            out.append([(d, round(v0 + (y - float(base[2])) * (v1 - v0) / (y1 - y0), 1)) for d, (_, y) in zip(days, path)])
        return out
    raise ValueError("bültende CDS grafiği bulunamadı")


def close_day(day):
    """Bültenin verdiği kapanış, önceki iş gününündür."""
    day -= timedelta(days=1)
    while day.weekday() > 4:
        day -= timedelta(days=1)
    return day


def cds(day):
    """O günkü bültenden (kapanış günü, tablodaki değer, Türkiye geçmişi, EM geçmişi). Grafik okunamazsa geçmişler boştur."""
    raw, last = k.get(address(day), tries=1), close_day(day)
    value = cds_in(raw)
    try:
        turkey, em = history_in(raw, last)
        if abs(turkey[-1][1] - value) > 2:
            raise ValueError("bültendeki CDS grafiği tabloyla uyuşmuyor")
    except ValueError as e:
        print(f"::warning title=Piyasa::CDS grafiği: {e}")
        turkey = em = []
    return last, value, turkey, em
