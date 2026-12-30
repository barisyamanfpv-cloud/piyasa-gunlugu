"use strict";
// Piyasalar, Veriler ve Ülkeler sekmeleri. Veri: data/piyasa.js (window.MARKETS). el() ve $() app.js'ten gelir.

const DAY = 864e5;
const opened = new Set();                 // açık satırlar
const spans = {};                         // grafikte seçilen süre
let drawn = "";                           // ekrandaki verinin sürümü
let asked = false;                        // veri dosyası en az bir kez istendi mi

const num = (v, dec) => v.toLocaleString("tr-TR", { minimumFractionDigits: dec, maximumFractionDigits: dec });
const when = (t, o) => new Date(t).toLocaleDateString("tr-TR", { timeZone: "UTC", ...o });
const shortDay = iso => when(iso, { day: "numeric", month: "short" });
const fullDay = iso => when(iso, { day: "numeric", month: "long", year: "numeric" });

// Günler ilk gün ve aradaki farklar olarak gelir.
function points(r) {
  let day = 0;
  return r.t.map((gap, i) => [(day += gap) * DAY, r.v[i]]);
}

function periodName(freq, iso, long) {
  if (freq === "ay") return when(iso, { month: long ? "long" : "short", year: "numeric" });
  if (freq === "çeyrek") return new Date(iso).getUTCFullYear() + " " + (Math.floor(new Date(iso).getUTCMonth() / 3) + 1) + ". çeyrek";
  return long ? fullDay(iso) : shortDay(iso);
}

function valued(v, unit, dec) {
  if (v === null || v === undefined) return "–";
  const n = num(v, dec);
  return unit === "%" ? (v < 0 && n !== num(0, dec) ? "-%" + num(-v, dec) : "%" + num(Math.abs(v), dec)) : n;
}

// Değişim hücresi: ok ve renk yalnızca yönü gösterir. unit "%" ise rakamın önüne yazılır.
function delta(v, dec, plain, unit = "") {
  const td = el("td", "n");
  if (v === null || v === undefined) { td.textContent = "–"; return td; }
  const text = unit + num(Math.abs(v), dec);
  if (text === unit + num(0, dec)) { td.textContent = text; return td; }
  td.classList.add(v > 0 ? "up" : "down");
  if (plain) { td.textContent = (v > 0 ? "+" : "-") + text; return td; }
  const arrow = el("span", "arrow", v > 0 ? "▲" : "▼");
  arrow.setAttribute("aria-hidden", "true");
  // Eksi görünür; artı yalnızca ekran okuyucu içindir, çünkü yeşil ok yeterli.
  td.append(arrow, ...(v > 0 ? [el("span", "sign", "+"), text] : ["-" + text]));
  return td;
}

// --- Grafik ---

const SVG = "http://www.w3.org/2000/svg";
function shape(tag, attrs, text) {
  const e = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text) e.textContent = text;
  return e;
}

function ticks(lo, hi, n) {
  const raw = (hi - lo) / n || 1, p = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map(m => m * p).find(s => s >= raw);
  const out = [];
  for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + step * 1e-6; v += step) out.push(Math.abs(v) < step / 1e6 ? 0 : v);
  return { out, dec: Math.max(0, step >= 1 && step % 1 === 0 ? 0 : Math.ceil(-Math.log10(step) - 1e-9) + (step / p === 2.5 ? 1 : 0)) };
}

function timeTicks(a, b, width) {
  const out = [], days = (b - a) / DAY, room = Math.max(2, Math.floor(width / 74));
  const months = [1, 2, 3, 6, 12, 24, 36, 60].find(m => days / 30.4 / m <= room) || 120;
  const d = new Date(a);
  let y = d.getUTCFullYear(), m = Math.ceil((d.getUTCMonth() + (d.getUTCDate() > 1 ? 1 : 0)) / Math.min(months, 12)) * Math.min(months, 12);
  if (months > 12) { y = Math.ceil((y + m / 12) / (months / 12)) * (months / 12); m = 0; }
  for (let t = Date.UTC(y, m); t <= b; m += months, t = Date.UTC(y, m)) {
    const jan = new Date(t).getUTCMonth() === 0;
    out.push([t, months >= 12 || jan ? String(new Date(t).getUTCFullYear()) : when(t, { month: "short" })]);
  }
  return out;
}

// lines: [{ name, points, kind: line | bar | step }]; hepsi aynı birimde olmalı, tek eksen vardır.
function chart(lines, { unit = "", dec = 2, freq = "gün", label }) {
  const box = el("div", "chart");
  if (lines.length > 1) {
    const legend = el("div", "legend");
    lines.forEach((l, i) => { const k = el("span", "key"); k.append(el("i", "s" + (i + 1)), l.name); legend.append(k); });
    box.append(legend);
  }
  const plot = el("div", "plot"), tip = el("div", "tip");
  tip.hidden = true;
  plot.append(tip);
  box.append(plot);
  const all = lines.flatMap(l => l.points);
  const t0 = Math.min(...all.map(p => p[0])), t1 = Math.max(...all.map(p => p[0]));
  let svg;
  const draw = () => {
    const W = plot.clientWidth, H = W < 480 ? 190 : 230;
    if (!W) return;
    if (svg) svg.remove();
    let lo = Math.min(...all.map(p => p[1])), hi = Math.max(...all.map(p => p[1]));
    const bars = lines.some(l => l.kind === "bar");
    if (bars) { lo = Math.min(0, lo); hi = Math.max(0, hi); }
    const pad = (hi - lo) * 0.08 || Math.abs(hi) * 0.05 || 1;
    if (!bars || lo < 0) lo -= pad;
    if (!bars || hi > 0) hi += pad;
    const y = ticks(lo, hi, 4), left = 6, right = Math.max(...y.out.map(v => num(v, y.dec).length)) * 8.4 + 14, top = 8, bottom = 26;
    const n = Math.max(...lines.map(l => l.points.length)), band = (W - left - right) / Math.max(n, 1);
    const inset = bars ? band / 2 : 5;
    const X = t => left + inset + (t1 === t0 ? 0.5 : (t - t0) / (t1 - t0)) * (W - left - right - 2 * inset);
    const Y = v => top + (hi - v) / (hi - lo) * (H - top - bottom);
    svg = shape("svg", { width: W, height: H, role: "img", "aria-label": label });
    y.out.forEach(v => svg.append(shape("line", { x1: left, x2: W - right + 4, y1: Y(v), y2: Y(v), class: v === 0 && lo < 0 ? "zero" : "grid" }),
      shape("text", { x: W - right + 9, y: Y(v) + 4.5, class: "axis" }, num(v, y.dec))));
    timeTicks(t0, t1, W).forEach(([t, text]) => {
      const x = X(t);
      if (x > left + 8 && x < W - right - 6) svg.append(shape("text", { x, y: H - 7, class: "axis", "text-anchor": "middle" }, text));
    });
    lines.forEach((l, i) => {
      if (l.kind === "bar") {
        const w = Math.max(1, Math.min(22, band - 2));
        l.points.forEach(([t, v]) => svg.append(shape("rect", { x: X(t) - w / 2, y: Math.min(Y(v), Y(0)), width: w, height: Math.max(0.5, Math.abs(Y(v) - Y(0))), rx: Math.min(2, w / 3), class: "bar" })));
        return;
      }
      let d = "";
      l.points.forEach(([t, v], j) => {
        if (j && l.kind === "step") d += "H" + X(t).toFixed(1);
        d += (j ? "L" : "M") + X(t).toFixed(1) + " " + Y(v).toFixed(1);
      });
      if (l.kind === "step") d += "H" + X(t1).toFixed(1);
      svg.append(shape("path", { d, class: "line l" + (i + 1) }));
    });
    const mark = shape("g", { class: "mark", visibility: "hidden" });
    svg.append(mark);
    plot.prepend(svg);

    const move = e => {
      const x = e.clientX - svg.getBoundingClientRect().left;
      const base = lines[0].kind === "step" && lines[1] ? lines[1].points : lines[0].points;
      const t = base.reduce((a, p) => Math.abs(X(p[0]) - x) < Math.abs(X(a) - x) ? p[0] : a, base[0][0]);
      const values = lines.map(l => { const past = l.points.filter(p => p[0] <= t); return past.length ? past[past.length - 1][1] : null; });
      mark.replaceChildren(shape("line", { x1: X(t), x2: X(t), y1: top, y2: H - bottom, class: "cross" }),
        ...values.flatMap((v, i) => v === null || lines[i].kind === "bar" ? [] : [shape("circle", { cx: X(t), cy: Y(v), r: 4.5, class: "dot d" + (i + 1) })]));
      mark.setAttribute("visibility", "visible");
      tip.replaceChildren(el("span", "", freq === "gün" || freq === "hafta" ? fullDay(t) : periodName(freq, t, true)),
        ...values.map((v, i) => el("strong", "", (lines.length > 1 ? lines[i].name + " " : "") + valued(v, unit, dec) + (unit && unit !== "%" ? " " + unit : ""))));
      tip.hidden = false;
      tip.style.left = Math.max(0, Math.min(W - tip.offsetWidth, X(t) - tip.offsetWidth / 2)) + "px";
    };
    svg.addEventListener("pointerdown", move);
    svg.addEventListener("pointermove", move);
    svg.addEventListener("pointerleave", () => { mark.setAttribute("visibility", "hidden"); tip.hidden = true; });
  };
  new ResizeObserver(draw).observe(plot);
  return box;
}

// --- Tablolar ---

// cols: [{ head, cls, cell(r) }]; ilk sütun satırın adıdır ve dokununca ayrıntı açılır.
function table(caption, cols, rows, detail) {
  const t = el("table"), head = el("tr"), body = el("tbody");
  t.append(el("caption", "hidden-text", caption));
  cols.forEach(c => { const th = el("th", c.cls || "", c.head); if (c.note) th.append(el("small", "", c.note)); if (c.flag) th.prepend(flag(c.flag)); th.scope = "col"; head.append(th); });
  const thead = el("thead");
  thead.append(head);
  rows.forEach(r => {
    const tr = el("tr", "row"), name = el("th", (cols[0].cls || "") + (/^ {2}/.test(r.name) ? " sub" : "")), btn = el("button", "name");
    tr.dataset.id = r.id;
    name.scope = "row";
    btn.type = "button";
    btn.append(cols[0].cell(r));
    name.append(btn);
    tr.append(name, ...cols.slice(1).map(c => { const x = c.cell(r); if (c.cls) x.className += " " + c.cls; return x; }));
    body.append(tr);
    const toggle = () => {
      const open = !(tr.nextSibling && tr.nextSibling.classList.contains("detail"));
      if (open) {
        const more = el("tr", "detail"), td = el("td");
        td.colSpan = cols.length;
        td.append(detail(r));
        more.append(td);
        tr.after(more);
        opened.add(caption + r.id);
      } else {
        tr.nextSibling.remove();
        opened.delete(caption + r.id);
      }
      btn.setAttribute("aria-expanded", open);
      tr.classList.toggle("open", open);
    };
    btn.setAttribute("aria-expanded", "false");
    tr.addEventListener("click", toggle);
    if (opened.has(caption + r.id)) toggle();
  });
  t.append(thead, body);
  return t;
}

const cell = (text, cls) => el("td", "n " + (cls || ""), text);
// id verilirse bayrak, küçük satırdaki ülke adının yanına konur.
function label(name, small, id) {
  const s = el("span", "", name.trim());
  if (small) s.append(el("small", "", small));
  if (small && id) s.lastChild.prepend(flag(id));
  return s;
}

// Bayraklar (site/bayrak) ülke adının yanında durduğu için ekran okuyucuya okunmaz. XM, Euro Bölgesi'dir.
const AREA_IDS = { "Türkiye": "TR", "ABD": "US", "Euro Bölgesi": "XM", "İngiltere": "GB", "Japonya": "JP", "Çin": "CN", "Hindistan": "IN", "Güney Kore": "KR" };
function flag(id) {
  const img = el("img", "flag");
  img.alt = "";
  img.addEventListener("error", () => img.remove());
  img.src = "bayrak/" + (id === "XM" ? "eu" : id.toLowerCase()) + ".svg";
  return img;
}

function flagged(name, id) {
  name.className = "flagged";
  name.prepend(flag(id));
  return name;
}

function section(title, note, ...parts) {
  const s = el("section", "part");
  s.append(el("h2", "", title));
  if (note) s.append(el("p", "about", note));
  s.append(...parts);
  return s;
}

function jump(names) {
  const bar = el("div", "jump");
  names.forEach(([name, target]) => bar.append(button(name, "translate", () => target.scrollIntoView({ block: "start", behavior: "smooth" }))));
  return bar;
}

// --- Piyasalar ---

function marketDetail(r, unit, dec, extra) {
  const box = el("div"), p = points(r), v = p.map(x => x[1]);
  if (p.length > 5) {
    const lines = r.em ? [{ name: "Türkiye CDS", points: p, kind: "line" }, { name: r.em.name, points: points(r.em), kind: "line" }] : [{ name: r.name, points: p, kind: "line" }];
    box.append(chart(lines, { unit, dec, freq: r.monthly ? "ay" : "gün", label: r.name + ", son bir yıl" }));
    const low = valued(Math.min(...v), unit, dec), high = valued(Math.max(...v), unit, dec);
    extra = r.em ? extra.concat("Türkiye CDS'inin son bir yıldaki en düşüğü " + low + ", en yükseği " + high + ".") : ["Son bir yılın en düşüğü " + low + ", en yükseği " + high + "."].concat(extra || []);
  } else extra = ["Bu göstergenin geçmişi sayfa güncellendikçe birikiyor."].concat(extra || []);
  box.append(el("p", "about", extra.concat(r.at ? "Son fiyat: " + fullDay(r.at.slice(0, 10)) + " " + r.at.slice(11) + ", Türkiye saati." : "Son veri: " + (r.monthly ? periodName("ay", r.date, true) + " ortalaması" : fullDay(r.date)) + ".").join(" ")));
  if (r.id === revealed) box.append(button("Yukarı dön", "translate up-again", goBack));
  return box;
}

// Fiyatın Türkiye saatiyle günü ve saati; günde bir yayımlanan verinin saati yoktur.
const stamp = (r, month) => when((r.at || r.date).slice(0, 10), { day: "numeric", month }) + (r.at ? " " + r.at.slice(11) : "");
const trading = r => Boolean(r && r.end && trNow() < r.end);

// Satırların en az yarısı aynı zamana aitse o zaman tablonun başlığına, yalnızca farklı olanlar kendi satırına yazılır.
function stamps(rows) {
  const same = (a, b) => a.at && b.at ? Math.abs(Date.parse(a.at + "Z") - Date.parse(b.at + "Z")) <= 6e5 : !a.at && !b.at && a.date === b.date;
  const count = r => rows.filter(x => same(x, r)).length;
  let main = rows.reduce((a, r) => count(r) > count(a) ? r : a, rows[0]);
  if (main && count(main) * 2 < rows.length) main = null;
  return { head: main ? stamp(main, "long") + (trading(main) ? " · seans açık" : "") : "",
    row: r => main && same(r, main) ? "" : stamp(r, "short") + (trading(r) && !trading(main) ? " · açık" : "") };
}

// Tahvil faizinde değişim baz puan gelir, % puan olarak gösterilir: 25 bp = 0,25.
const points100 = v => v === null || v === undefined ? v : v / 100;
const yieldMoves = r => ({ ...r, d: points100(r.d), w: points100(r.w), m: points100(r.m), y: points100(r.y) });

function changeCols(dec, unit) {
  return [["Gün", "d"], ["Hafta", "w"], ["Ay", "m", "wide-only"], ["Yılbaşı", "y"]].map(([head, key, cls]) => ({ head, cls: "n " + (cls || ""), cell: r => delta(r[key], dec, false, unit) }));
}

// Son bir yılın en düşük ve en yüksek kapanışına uzaklık. Geçmişi bir yıla yakın olmayan satırda gösterilmez.
function yearRange(r) {
  const p = points(r), end = p[p.length - 1][0], year = p.filter(x => x[0] > end - 366 * DAY);
  if (end - year[0][0] < 330 * DAY) return null;
  const v = year.map(x => x[1]);
  return { low: (r.last / Math.min(...v, r.last) - 1) * 100, high: (r.last / Math.max(...v, r.last) - 1) * 100 };
}

function rangeCols() {
  return [["Dipten", "low"], ["Tepeden", "high"]].map(([head, key]) => ({ head, cls: "n wide-only", cell: r => { const y = yearRange(r); return cell(y ? valued(y[key], "%", 1) : "–"); } }));
}

function indexTable(g) {
  const at = stamps(g.rows);
  return table(g.name, [{ head: g.name, note: at.head, cell: r => label(r.name, at.row(r)) },
    { head: "Son", cls: "n", cell: r => cell(num(r.last, r.last >= 1000 ? 0 : r.dec)) }, ...changeCols(2, "%"), ...rangeCols()], g.rows, r => marketDetail(r, "", r.last >= 1000 ? 0 : r.dec));
}

function riskTable(g) {
  const at = stamps(g.rows);
  const cols = [{ head: g.name, note: at.head, cell: r => label(r.name, [r.note, at.row(r)].filter(Boolean).join(" · ")) }, { head: "Son", cls: "n", cell: r => cell(num(r.last, r.last >= 10000 ? 0 : r.dec)) }];
  const pt = changeCols(1), pct = changeCols(2, "%"); // CDS'in değişimi bu grupta da % gösterilir
  if (g.kind === "pt") cols.push(...pt.map((c, i) => ({ ...c, cell: r => (r.pct ? pct : pt)[i].cell(r) })), { head: "1 yıldaki yeri", cls: "n", cell: r => cell("%" + r.rank) });
  else cols.push(...pct);
  const place = r => "Son bir yıldaki günlerin %" + r.rank + "'inde bugünkünden düşüktü. ";
  return table(g.name, cols, g.rows, r => marketDetail(r, "", r.last >= 10000 ? 0 : r.dec, r.em ? versusEm(r) :
    g.kind === "pt" ? [place(r) + "Yüksek değer, risk iştahının zayıf olduğunu gösterir."] : []));
}

// Türkiye CDS'i EM ortalamasının neresinde: bugünkü fark ve farkın bir yıllık aralığı.
function versusEm(r) {
  const em = new Map(points(r.em)), gaps = points(r).filter(([t]) => em.has(t)).map(([t, v]) => [t, v - em.get(t)]);
  if (!gaps.length) return [];
  const [t, gap] = gaps[gaps.length - 1], low = gaps.reduce((a, g) => g[1] < a[1] ? g : a), high = gaps.reduce((a, g) => g[1] > a[1] ? g : a);
  const side = v => num(Math.abs(v), 0) + " bp " + (v < 0 ? "altında" : "üzerinde");
  return ["Türkiye, EM ortalamasının " + side(gap) + ": ortalama " + num(em.get(t), 0) + " bp, Türkiye bunun " + num((em.get(t) + gap) / em.get(t), 1) + " katı.",
    "Son bir yılda en yakın olduğu gün " + side(low[1]) + " (" + fullDay(low[0]) + "), en uzak olduğu gün " + side(high[1]) + " (" + fullDay(high[0]) + ").",
    "EM ortalaması, gelişmekte olan ülkelerin CDS'lerinin ağırlıklı ortalaması olan CDX EM endeksidir; Türkiye de içindedir."];
}

// Haftalık hareketin, kurun kendi olağan haftalık hareketine oranı.
function versusUsual(r) {
  if (r.z === null || r.z === undefined) return cell("–");
  const a = Math.abs(r.z), td = cell(num(a, 1) + " kat", a >= 2 ? "strong" : a >= 1.5 ? "notable" : "");
  return td;
}

function gapCell(max) {
  return r => {
    const td = el("td", "n gap"), bar = el("span", "gapbar"), fill = el("i", r.gap > 0 ? "plus" : "minus");
    if (r.gap === null || r.gap === undefined) return cell("–");
    fill.style.width = Math.min(50, Math.abs(r.gap) / max * 50) + "%";
    bar.append(fill);
    bar.setAttribute("aria-hidden", "true");
    const v = el("span", r.apart ? (r.gap > 0 ? "chip up" : "chip down") : "", (r.gap > 0 ? "+%" : r.gap < 0 ? "-%" : "%") + num(Math.abs(r.gap), 2));
    td.append(bar, v);
    return td;
  };
}

function fxDetail(r) {
  const said = r.usual ? "Bu kurda bir haftalık olağan hareket ±%" + num(r.usual, 1) + "; son haftadaki hareket %" + num(Math.abs(r.w), 2) + "." : "";
  return marketDetail(r, "", r.dec, [said].filter(Boolean));
}

function fxTable(name, rows, max) {
  const at = stamps(rows);
  const cols = [{ head: name, note: at.head, cell: r => label(r.name, [r.pair, at.row(r)].filter(Boolean).join(" · ")) }, { head: "Son", cls: "n", cell: r => cell(num(r.last, r.dec)) },
    ...changeCols(2, "%"), { head: "Hafta / olağan", cls: "n " + (max ? "wide-only" : ""), cell: versusUsual }];
  if (max) cols[5].cls += "wide-only"; // telefonda yer ayrışma sütununa kalır
  if (max) cols.push({ head: "EM ortalamasına fark", cls: "n", cell: gapCell(max) });
  return table(name, cols, rows, fxDetail);
}

function apartText(fx) {
  const list = (sign, order) => fx.em.filter(r => r.apart === sign).sort((a, b) => order * (a.gap - b.gap)).map(r => r.name + " (" + (r.gap > 0 ? "+" : "-") + "\u2060%" + num(Math.abs(r.gap), 1) + ")").join(", ");
  const box = el("div", "apart"), a = fx.average.w;
  box.append(el("p", "", "EM para birimleri son haftada dolara karşı ortalama %" + num(Math.abs(a), 2) + (a < 0 ? " değer kaybetti." : " değer kazandı.")));
  for (const [title, text, cls] of [["Olumlu ayrışanlar", list(1, -1), "up"], ["Olumsuz ayrışanlar", list(-1, 1), "down"]]) {
    const p = el("p"), b = el("strong", cls, title + ": ");
    p.append(b, text || "yok");
    box.append(p);
  }
  return box;
}

// Üstteki kutudan aynı verinin aşağıdaki satırına iner, fiyatını ve grafiğini açar; önceki kutunun açtığı satır kapanır.
let revealed = "", from = 0; // kutunun açtığı satır ve kutuya dokunulduğunda sayfanın yeri
const rowOf = id => $("board").querySelector(`tr[data-id="${CSS.escape(id)}"] .name`);
function fold(id) {
  const btn = rowOf(id);
  if (btn && btn.getAttribute("aria-expanded") === "true") btn.click();
}

// Grafiğin altındaki düğme: satırı kapatır, kutuya dokunulan yere döner.
function goBack() {
  const tile = $("board").querySelector(`.tile[data-row="${CSS.escape(revealed)}"]`);
  fold(revealed);
  revealed = "";
  if (tile) tile.focus({ preventScroll: true });
  scrollTo({ top: from, behavior: "smooth" });
}

function reveal(id) {
  const btn = rowOf(id);
  fold(revealed);
  fold(id); // elle açılmışsa düğmesiyle birlikte yeniden açılır
  revealed = id;
  from = scrollY;
  btn.click();
  btn.focus({ preventScroll: true });
  // Grafik bir sonraki karede çizilir ve satır yüksekliklerini değiştirebilir; önce onun yerleşmesi beklenir.
  requestAnimationFrame(() => requestAnimationFrame(() => btn.scrollIntoView({ block: "start", behavior: "smooth" })));
}

function tile(name, r, dec, unit, deltaDec, moveUnit) {
  const d = button("", "tile", () => reveal(r.id)), change = el("span", "changes");
  d.dataset.row = r.id;
  d.append(el("span", "what", name), el("strong", "", valued(r.last, unit, dec)));
  for (const [key, text] of [["d", "gün"], ["w", "hafta"]]) {
    const x = delta(r[key], deltaDec, false, moveUnit), s = el("span", x.className);
    s.append(...x.childNodes);
    const pair = el("span");
    pair.append(text + " ", s);
    change.append(pair);
  }
  d.append(change, el("span", "at", stamp(r, "long")));
  return d;
}

function marketsBoard(m) {
  const find = id => [...m.indices || [], ...m.risk || [], ...m.yields || []].flatMap(g => g.rows).concat(m.fx ? [...m.fx.dm, ...m.fx.em] : []).find(r => r.id === id);
  const tiles = el("div", "tiles");
  [["BIST 100", "XU100.IS", 0], ["S&P 500", "SP500", 0], ["Dolar/TL", "TRY", 2, "", 2, 1], ["Euro/Dolar", "EUR", 4], ["Dolar endeksi", "DX-Y.NYB", 2], ["Altın (ons)", "GC=F", 0], ["Brent petrol", "BZ=F", 1],
    ["VIX", "VIX", 1, "", 1], ["ABD 10 yıl", "US10", 2, "%"], ["Türkiye 10 yıl", "TR10", 2, "%"], ["Türkiye CDS, 5 yıl", "TRCDS", 0]].forEach(([name, id, dec, unit = "", dd = 2, flip]) => {
    const r = find(id);
    // Kur kutusunda çift dolar/TL olarak yazıldığından yön de ona göredir.
    if (r) tiles.append(tile(name, flip ? { ...r, d: inverse(r.d), w: inverse(r.w) } : unit === "%" ? yieldMoves(r) : r, dec, unit, dd, id === "VIX" ? "" : "%"));
  });
  const parts = [], push = (name, s) => { parts.push([name, s]); return s; };
  if (m.indices) push("Borsalar", section("Borsalar", "Yerel para biriminde % değişim. Açık borsalarda son fiyat gün içi fiyattır. \"Dipten\" ve \"Tepeden\", son bir yılın en düşük ve en yüksek kapanışına uzaklıktır. Bir satıra dokununca son bir yılın grafiği açılır.", stacked(m.indices.filter(g => g.rows.length).map(indexTable))));
  if (m.risk) push("Risk ve emtia", section("Risk iştahı ve emtia", "VIX, MOVE ve CDS yükseldikçe piyasadaki tedirginlik artar. VIX, MOVE ve ABD tahvil farkında değişim puan, diğerlerinde %.", pairs(m.risk.filter(g => g.rows.length).map(riskTable))));
  if (m.fx) {
    const fx = m.fx, max = Math.max(...fx.em.map(r => Math.abs(r.gap || 0)), 0.5);
    push("Kurlar", section("Kurlar, dolara karşı", "Yeşil, para biriminin dolara karşı değer kazandığını gösterir. \"Hafta / olağan\", son haftadaki hareketin o kurun kendi olağan haftalık hareketine oranıdır; 1,5 katı ve üzeri vurgulanır. Kurların çoğu ECB'nin günde bir kez belirlediği referans kurudur.",
      el("h3", "", "Gelişmekte olan ülkeler (EM)"), apartText(fx), fxTable("Para birimi, EM", fx.em, max),
      el("h3", "", "Gelişmiş ülkeler"), fxTable("Para birimi, gelişmiş", fx.dm),
      el("h3", "", "Yönetilen ve sabit kurlar"), el("p", "about", "EM ortalamasına katılmaz. " + fx.pegged.map(p => p.name + " (" + p.pair + ") " + num(p.last, p.last === 3.6725 ? 4 : 2)).join(", ") + " düzeyinde dolara sabittir."),
      fxTable("Para birimi, yönetilen", fx.managed)));
  }
  if (m.yields) {
    push("Tahviller", section("Tahvil faizleri", "Değişimler % puan: faiz %5,00'ten %5,25'e çıkarsa %0,25 yazar. Türkiye faizleri TCMB'nin günlük gösterge değerlerinden hesaplanan bileşik faizdir, ABD faizleri Hazine'nin günlük verisidir.", pairs(m.yields.filter(g => g.rows.length).map(g => {
      const at = stamps(g.rows);
      const cols = [{ head: g.name, note: g.monthly ? "" : at.head, cell: r => label(r.name, g.monthly ? periodName("ay", r.date) : at.row(r)) }, { head: "Faiz", cls: "n", cell: r => cell("%" + num(r.last, 2)) }];
      cols.push(...changeCols(2, "%").filter((c, i) => !g.monthly || i > 1).map(c => ({ ...c, cls: g.monthly ? "n" : c.cls, cell: r => c.cell(yieldMoves(r)) })));
      return table(g.name, cols, g.rows, r => marketDetail(r, "%", 2, g.monthly ? ["Günlük resmî ve ücretsiz veri bulunmadığından aylık ortalama gösterilir (OECD)."] : []));
    }))));
  }
  const cds = find("TRCDS"), about = [el("p", "about", "Bir kutuya dokununca aşağıdaki satırına inilir ve son bir yılın grafiği açılır." + (cds ? " Türkiye CDS baz puandır ve " + when(cds.date, { day: "numeric", month: "long" }) + " kapanışını gösterir (Halkbank günlük bülteni). VIX'te değişim puandır." : ""))];
  return [tiles, ...about, jump(parts), ...parts.map(p => p[1])];
}

const inverse = v => v === null || v === undefined ? v : (1 / (1 + v / 100) - 1) * 100;

// Çok sütunlu tablolar yan yana sığmaz; alt alta ve sütunları aynı hizada durur.
function stacked(tables) {
  const box = pairs(tables);
  box.classList.add("stacked");
  return box;
}

function pairs(tables) {
  const box = el("div", "pairs");
  box.append(...tables);
  return box;
}

// --- Veriler ---

function historyTables(i) {
  const p = points(i), box = el("div", "history"), text = v => valued(v, i.unit, i.dec);
  const list = (title, rows) => {
    const t = el("table", "small"), b = el("tbody");
    t.append(el("caption", "", title));
    rows.forEach(([k, v]) => { const tr = el("tr"), th = el("th", "", k); th.scope = "row"; tr.append(th, cell(v)); b.append(tr); });
    t.append(b);
    return t;
  };
  if (i.kind === "step") return list("Son değişiklikler", p.slice(-12).reverse().map(([t, v]) => [fullDay(t), text(v)]));
  const names = { ay: "Son 12 ay", hafta: "Son 12 hafta", "çeyrek": "Son 12 çeyrek", "gün": "Son 12 iş günü" };
  box.append(list(names[i.freq], p.slice(-12).reverse().map(([t, v]) => [periodName(i.freq, t, i.freq !== "ay"), text(v)])));
  const years = new Map();
  p.forEach(([t, v]) => { const y = new Date(t).getUTCFullYear(); years.set(y, (years.get(y) || []).concat(v)); });
  const sum = i.kind === "bar" && i.unit !== "%" && i.freq !== "gün";
  if (years.size > 2 && !(i.kind === "bar" && !sum)) {
    const now = Math.max(...years.keys()), first = Math.min(...years.keys());
    box.append(list(sum ? "Yıllık toplam" : "Yıl sonları", [...years].reverse().filter(([y]) => !sum || y !== first).slice(0, 11)
      .map(([y, v]) => [y === now ? y + (sum ? " (şimdiye dek)" : " (son veri)") : String(y), text(sum ? v.reduce((a, b) => a + b, 0) : v[v.length - 1])])));
  }
  return box;
}

function macroDetail(i) {
  const box = el("div"), p = points(i), end = Math.max(p[p.length - 1][0], i.checked ? Date.parse(i.checked) : 0);
  if (i.kind === "step") p.push([end, p[p.length - 1][1]]);
  const years = (end - p[0][0]) / DAY / 365.25;
  const options = [1, 3, 10].filter((n, k, a) => !k || years > a[k - 1] + 0.3);
  const hold = el("div");
  const show = n => {
    spans[i.id] = n;
    let part = p.filter(x => x[0] >= end - n * 365.25 * DAY);
    if (i.kind === "step") { // seçilen sürenin başındaki faiz de çizilir
      const before = p.filter(x => x[0] < end - n * 365.25 * DAY).pop();
      if (before) part = [[end - n * 365.25 * DAY, before[1]], ...part];
    }
    hold.replaceChildren(chart([{ name: i.name, points: part, kind: i.kind }], { unit: i.unit, dec: i.dec, freq: i.freq, label: i.name.trim() + ", " + n + " yıl" }));
    buttons.forEach(([b, m]) => b.setAttribute("aria-pressed", m === n));
  };
  const buttons = options.map(n => [button(n === 10 && years < 9.5 ? "Tümü" : n + " yıl", "span", () => show(n)), n]);
  const bar = el("div", "spans");
  bar.append(...buttons.map(b => b[0]));
  if (options.length > 1) box.append(bar);
  box.append(hold);
  show(options.includes(spans[i.id]) ? spans[i.id] : options.includes(i.freq === "hafta" ? 1 : 3) ? (i.freq === "hafta" ? 1 : 3) : options[options.length - 1]);
  if (i.note) box.append(el("p", "about", i.note));
  box.append(historyTables(i), el("p", "about", "Kaynak: " + i.src + (i.unit === "%" ? "" : " · Birim: " + i.unit)));
  return box;
}

const unitNote = i => i.unit === "%" ? "" : i.unit;
function macroTable(name, items) {
  return table(name + (/^us_/.test(items[0].id) ? ", ABD" : ""), [
    { head: name, flag: AREA_IDS[name], cell: i => label(i.name, unitNote(i)) },
    { head: "Son", cls: "n strong", cell: i => cell(valued(i.last, i.unit, i.dec)) },
    { head: "Önceki", cls: "n", cell: i => cell(valued(i.prev, i.unit, i.dec)) },
    { head: "Geçen yıl", cls: "n wide-only", cell: i => cell(valued(i.ago, i.unit, i.dec)) },
    { head: "Dönem", cls: "n", cell: i => cell(i.kind === "step" ? "değişti " + when(i.date, { day: "numeric", month: "short", year: "2-digit" }) : periodName(i.freq, i.date)) }], items, macroDetail);
}

// Uzun listeler konusuna göre bölünür; listede olmayan veri son bölüme düşer.
const TOPICS = {
  "Türkiye": [["Enflasyon ve faiz", /^tr_(cpi|core|ppi|rate|funding)/], ["Büyüme, istihdam, cari denge ve bütçe", /^tr_(gdp|ip|jobless|ca|budget)/],
    ["Rezervler", /^tr_(gross|gold|net)/], ["Döviz mevduatı ve yabancı akımları", /./]],
  "ABD": [["Enflasyon ve faiz", /^us_(cpi|core|pce|rate)/], ["Büyüme ve istihdam", /./]],
};
function byTopic(g) {
  let left = g.items;
  return (TOPICS[g.name] || [[g.name, /./]]).map(([name, ids]) => {
    const items = left.filter(i => ids.test(i.id));
    left = left.filter(i => !items.includes(i));
    return { name, items };
  }).filter(t => t.items.length);
}

function dataBoard(m) {
  const today = new Date(), from = new Date(today - 7 * DAY).toISOString().slice(0, 10);
  const fresh = m.macro.flatMap(g => g.items.map(i => ({ ...i, place: g.name }))).filter(i => i.released && i.released > from).sort((a, b) => b.released < a.released ? -1 : b.released > a.released ? 1 : 0);
  const parts = [];
  if (fresh.length) {
    const t = table("Son 7 günde açıklananlar", [
      { head: "Gösterge", cell: i => label(i.name, [i.place, periodName(i.freq, i.date), unitNote(i)].filter(Boolean).join(" · "), AREA_IDS[i.place]) },
      { head: "Son", cls: "n strong", cell: i => cell(valued(i.last, i.unit, i.dec)) },
      { head: "Önceki", cls: "n", cell: i => cell(valued(i.prev, i.unit, i.dec)) },
      { head: "Açıklandı", cls: "n", cell: i => cell(shortDay(i.released)) }], fresh, macroDetail);
    parts.push(["Son 7 gün", section("Son 7 günde açıklananlar", "Bir satıra dokununca aylık ve yıllık geçmişi açılır.", t)]);
  }
  const areas = new Map();
  m.macro.forEach(g => areas.set(g.area, (areas.get(g.area) || []).concat(g)));
  areas.forEach((groups, area) => {
    const s = section(area, "", pairs(groups.flatMap(byTopic).map(t => macroTable(t.name, t.items))));
    if (AREA_IDS[area]) s.firstChild.prepend(flag(AREA_IDS[area]));
    parts.push([area, s]);
  });
  return [jump(parts), ...parts.map(p => p[1])];
}

// --- Ülkeler ---

// Enflasyon ve politika faizi, son 10 yıl; küredeki borsa özeti de kullanır (ozet.js).
function countryChart(c) {
  const lines = [], from = Date.now() - 10.2 * 365.25 * DAY;
  const all = c.rate ? points(c.rate) : [], inside = all.filter(p => p[0] >= from), before = all.filter(p => p[0] < from).pop();
  if (c.cpi && c.cpi.t) lines.push({ name: "Enflasyon", points: points(c.cpi).filter(p => p[0] >= from), kind: "line" });
  if (all.length) lines.push({ name: "Politika faizi", points: (before ? [[from, before[1]], ...inside] : inside).concat([[Date.now(), all[all.length - 1][1]]]), kind: "step" });
  return lines.length ? chart(lines, { unit: "%", dec: 2, freq: "ay", label: c.name + ": enflasyon ve politika faizi, 10 yıl" }) : "";
}

function countryDetail(c, m) {
  const box = el("div", "country");
  box.append(countryChart(c));
  const facts = el("dl"), year = String(new Date(m.updated).getUTCFullYear()), next = String(Number(year) + 1);
  const fact = (k, v, small) => { if (!v) return; const d = el("div"); d.append(el("dt", "", k)); const dd = el("dd", "", v); if (small) dd.append(el("small", "", small)); d.append(dd); facts.append(d); };
  const pct = v => valued(v, "%", 1), outlook = (n, unit) => c[n] && c[n][year] !== undefined ? [unit ? num(c[n][year], 0) + unit : pct(c[n][year]), next + " tahmini: " + (c[n][next] === undefined ? "–" : unit ? num(c[n][next], 0) + unit : pct(c[n][next]))] : [];
  if (c.gdp) fact("Büyüme, yıllık", pct(c.gdp.last), periodName("çeyrek", c.gdp.date));
  fact("Büyüme, " + year + " (IMF)", ...outlook("growth"));
  if (c.cpi) fact("Enflasyon, yıllık", valued(c.cpi.last, "%", 1), periodName("ay", c.cpi.date, true));
  if (c.rate) fact("Politika faizi", valued(c.rate.last, "%", 2), "son değişiklik " + fullDay(c.rate.date) + (c.rate.prev === null || c.rate.prev === undefined ? "" : ", önceki " + valued(c.rate.prev, "%", 2)));
  if (c.real !== null && c.real !== undefined) fact("Reel faiz", pct(c.real), "politika faizi eksi enflasyon");
  fact("İşsizlik (IMF)", ...outlook("jobless"));
  fact("Cari denge / GSYH (IMF)", ...outlook("ca"));
  fact("Kamu borcu / GSYH (IMF)", ...outlook("debt"));
  fact("Bütçe dengesi / GSYH (IMF)", ...outlook("budget"));
  fact("Kişi başı gelir (IMF)", ...outlook("income", " $"));
  box.append(facts);
  return box;
}

function countriesBoard(m) {
  const year = String(new Date(m.updated).getUTCFullYear()), list = m.world ? m.world.countries.filter(c => !c.globe) : [];
  const growth = c => c.gdp ? cell(valued(c.gdp.last, "%", 1)) : c.growth && c.growth[year] !== undefined ? cell(valued(c.growth[year], "%", 1) + "*") : cell("–");
  const signed = v => { const td = cell(v === null || v === undefined ? "–" : valued(v, "%", 1)); if (v) td.className += v < 0 ? " down" : " up"; return td; };
  const cols = title => [{ head: title, cell: c => flagged(label(c.name), c.id) },
    { head: "Büyüme", cls: "n", cell: growth }, { head: "Enflasyon", cls: "n", cell: c => cell(c.cpi ? valued(c.cpi.last, "%", 1) : "–") },
    { head: "Politika faizi", cls: "n strong", cell: c => cell(c.rate ? valued(c.rate.last, "%", 2) : "–") }, { head: "Reel faiz", cls: "n", cell: c => signed(c.real) },
    { head: "Cari denge", cls: "n wide-only", cell: c => signed(c.ca[year]) }, { head: "Bütçe", cls: "n wide-only", cell: c => signed(c.budget[year]) }, { head: "Kamu borcu", cls: "n wide-only", cell: c => cell(c.debt[year] === undefined ? "–" : valued(c.debt[year], "%", 0)) }];
  const part = (title, d) => section(title, "", table(title, cols("Ülke"), list.filter(c => c.developed === d), c => countryDetail(c, m)));
  const em = part("Gelişmekte olan ülkeler", false), dm = part("Gelişmiş ülkeler", true);
  return [jump([["Gelişmekte olan ülkeler", em], ["Gelişmiş ülkeler", dm]]),
    el("p", "about", "Bir ülkeye dokununca kartı açılır. Büyüme son çeyreğin yıllık oranıdır; * işaretliler IMF'nin " + year + " tahminidir. Cari denge, bütçe ve borç GSYH'ye oranla, IMF " + year + " tahmini."), em, dm];
}

// --- Ekran ---

const BOARDS = { piyasa: marketsBoard, veri: dataBoard, takvim: m => calendarBoard(m), ulke: countriesBoard }; // calendarBoard: takvim.js
let boardTab = "";
function showBoard(tab) {
  const m = window.MARKETS, board = $("board");
  if (!m) { board.replaceChildren(el("p", "empty", asked ? "Piyasa verisi yüklenemedi. İnternet bağlantınızı kontrol edip Yenile'ye dokunun." : "Veriler yükleniyor…")); drawn = ""; return; }
  if (boardTab === tab && drawn === m.updated) return;
  boardTab = tab;
  drawn = m.updated;
  // Fiyatlar haberlerden seyrek okunur; bu sayfada onların okunduğu saat yazar.
  const t = new Date(tab === "piyasa" && m.times && m.times.indices || m.updated), at = t.toLocaleString("tr-TR", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
  const info = el("p", "about stamp", (tab === "piyasa" ? "Son yenilenme: " + at + ". Her fiyatın kendi günü ve saati yanında yazar (Türkiye saati); saati olmayanlar günde bir yayımlanır." : "Veriler " + at + " itibarıyla.")
    + (m.failed.length ? " Bu saatte alınamayan kaynak: " + m.failed.join(", ") + "; o satırlarda son iyi veri kendi tarihiyle duruyor." : ""));
  board.replaceChildren(...(tab === "takvim" ? [] : [info]), ...BOARDS[tab](m));
}

function loadMarkets(done) {
  const s = document.createElement("script");
  s.src = "data/piyasa.js?t=" + Date.now();
  s.onload = s.onerror = () => { s.remove(); asked = true; done(); dispatchEvent(new Event("piyasa")); };
  document.head.append(s);
}
