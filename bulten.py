"""Türkiye 5 yıllık CDS: Halkbank'ın herkese açık günlük bültenindeki (PDF) tablodan.

CDS için ücretsiz, resmî bir günlük veri servisi yok. Bülten her iş günü sabahı yayımlanır ve bir önceki iş
gününün kapanışını verir. PDF, ek kütüphane gerekmesin diye burada yalnızca metni için ve sınırlı biçimde okunur.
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


def table_rows(raw):
    """Bültendeki tabloların (Form nesneleri) satırları: soldan sağa hücre metinleri."""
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


def close_day(day):
    """Bültenin verdiği kapanış, önceki iş gününündür."""
    day -= timedelta(days=1)
    while day.weekday() > 4:
        day -= timedelta(days=1)
    return day


def cds(day):
    return close_day(day), cds_in(k.get(address(day), tries=1))
