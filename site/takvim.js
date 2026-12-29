"use strict";
// Takvim sekmesi: önemli veriler ve merkez bankası kararları. Tarihler window.MARKETS.takvim'den (takvim.py),
// değerler Veriler ve Ülkeler sekmelerinin verisinden gelir. Yardımcılar veri.js ve app.js'tedir.

const MODES = { gun: "Gün", hafta: "Hafta", ay: "Ay", yil: "Yıl" };
const cal = { mode: "hafta", day: "" }; // day: ekrandaki dönemin içinden bir gün; boşsa bugün
try { cal.mode = localStorage.getItem("takvim") in MODES ? localStorage.getItem("takvim") : cal.mode; } catch (e) { /* saklama kapalı */ }

const isoDay = t => new Date(t).toISOString().slice(0, 10);
const plus = (iso, n) => isoDay(Date.parse(iso) + n * DAY);
const trNow = () => new Date(Date.now() + 3 * 36e5).toISOString(); // Türkiye saati
const longDay = iso => when(iso, { day: "numeric", month: "long" });
const weekday = iso => when(iso, { weekday: "long" });

// Görünümün ilk ve son günü.
function span(mode, day) {
  const d = new Date(day), y = d.getUTCFullYear(), m = d.getUTCMonth();
  if (mode === "gun") return [day, day];
  if (mode === "hafta") { const first = plus(day, -((d.getUTCDay() + 6) % 7)); return [first, plus(first, 6)]; }
  return mode === "ay" ? [isoDay(Date.UTC(y, m, 1)), isoDay(Date.UTC(y, m + 1, 0))] : [y + "-01-01", y + "-12-31"];
}
function spanName(mode, [first, last]) {
  if (mode === "gun") return longDay(first) + " " + weekday(first);
  if (mode === "hafta") return (first.slice(0, 7) === last.slice(0, 7) ? new Date(first).getUTCDate() : longDay(first)) + " – " + longDay(last);
  return mode === "ay" ? when(first, { month: "long", year: "numeric" }) : first.slice(0, 4);
}

// Açıklama saati geçti mi? Saati belli olmayan kararlar gün bitince geçmiş sayılır.
const passed = (d, t) => trNow() >= d + "T" + (/^\d/.test(t) ? t : "23:59");

// Verinin takvimdeki dönemine ait değeri ve bir öncekini bulur.
function eventValues(item, e) {
  const p = points(item), at = Date.parse(e.p), i = passed(e.d, e.t) ? p.findIndex(x => x[0] === at) : -1;
  const before = p.filter(x => x[0] < at).pop(), first = (item.first || {})[e.p], prev = before ? before[1] : null;
  if (i < 0) return { now: null, prev, revised: "" };
  const now = first === undefined ? p[i][1] : first, last = valued(p[i][1], item.unit, item.dec); // ilk açıklanan değer; değiştiyse altında revizesi
  return { now, prev, revised: last === valued(now, item.unit, item.dec) ? "" : "revize " + last };
}

// Karar günündeki faiz. Yeni faiz çoğunda en geç ertesi gün yürürlüğe girer; cuma karar alan Japonya ve Rusya'da pazartesi, ECB'de sonraki hafta.
// Kaynak o güne yetişmeden faizin sabit kaldığı söylenemez, karar boş kalır.
const LAG = { US: 2, JP: 3, RU: 3, XM: 8 };
function decision(id, rate, d, t) {
  const p = points(rate), day = Date.parse(d), before = p.filter(x => x[0] < day).pop();
  const change = p.find(x => x[0] >= day && x[0] <= day + 10 * DAY);
  const settled = rate.checked && Date.parse(rate.checked) >= day + (LAG[id] || 1) * DAY;
  return { prev: before ? before[1] : null, now: !passed(d, t) ? null : change ? change[1] : settled && before ? before[1] : null };
}

function eventPeriod(item, e) {
  if (item.freq === "hafta") return longDay(e.p) + " haftası";
  return item.freq === "çeyrek" ? Math.floor(new Date(e.p).getUTCMonth() / 3) + 1 + ". çeyrek" : when(e.p, { month: "long" });
}

// Verinin beklentisi. Kaynakta on günden uzun süre görülmeyen beklenti eskimiş sayılır.
function dataHope(m, i, e) {
  const x = (((m.beklenti || {}).data || {})[i.id] || {})[e.p];
  if (!x || Date.parse(passed(e.d, e.t) ? e.d : trNow().slice(0, 10)) - Date.parse(x.on) > 10 * DAY) return null;
  const survey = x.survey ? when(x.survey, { month: "long" }).toLocaleLowerCase("tr") + " anketi" : "model", text = valued(x.v, i.unit, i.dec);
  return { text, small: survey, about: eventPeriod(i, e) + " için beklenti: " + text + ". Kaynak: " + x.source + (x.survey ? ", " + when(x.survey, { month: "long", year: "numeric" }) : "") + "." + (x.calc ? " Yıllık oran, anketteki aylık beklentilerden hesaplanmıştır." : "") };
}

function dataDetail(i, hope) {
  const box = macroDetail(i);
  if (!hope) return box;
  const all = el("div");
  all.append(el("p", "about", hope.about), box);
  return all;
}

// Takvimdeki olayları satırlara açar: bir açıklamada birden çok veri olabilir.
function calendarRows(m, first, last) {
  const c = m.takvim, items = new Map(m.macro.flatMap(g => g.items.map(i => [i.id, i]))), out = [];
  const country = new Map((m.world ? m.world.countries : []).map(x => [x.id, x]));
  c.events.filter(e => e.d >= first && e.d <= last).forEach(e => {
    const kind = c.kinds[e.k], known = kind.ids.map(id => items.get(id)).filter(Boolean);
    if (!known.length) out.push({ d: e.d, t: e.t, name: kind.ids.length ? kind.name : kind.name.replace(/^TCMB /, ""), small: kind.ids.length ? "" : "TCMB", id: "TR", report: true });
    const id = AREA_IDS[kind.area];
    known.forEach(i => {
      const v = eventValues(i, e), hope = dataHope(m, i, e);
      out.push({ d: e.d, t: e.t, name: i.name.trim(), small: [kind.area, eventPeriod(i, e), unitNote(i), e.e && !passed(e.d, e.t) ? "beklenen gün" : ""].filter(Boolean).join(" · "),
        prev: valued(v.prev, i.unit, i.dec), now: valued(v.now, i.unit, i.dec), revised: v.revised, hope, id, key: i.id + e.d, detail: () => dataDetail(i, hope) });
    });
  });
  c.banks.forEach(b => b.days.filter(([d]) => d >= first && d <= last).forEach(([d, t]) => {
    const x = country.get(b.id), v = x && x.rate ? decision(b.id, x.rate, d, t) : { prev: null, now: null };
    const hope = passed(d, t) || d === b.days.find(y => !passed(...y))[0] ? expectation(m, b, x, [d, t]) : null;
    out.push({ d, t, bank: true, id: b.id, name: bankName(b), small: x ? x.name + " · politika faizi" : "", prev: valued(v.prev, "%", 2), now: valued(v.now, "%", 2), hope: hope && { text: change(hope.bp), small: hope.small }, key: b.id + d, detail: () => bankDetail(b, x) });
  }));
  const order = t => ({ sabah: "05:00", "gün içi": "15:59", gece: "24:00" }[t] || t);
  return out.sort((a, b) => a.d + order(a.t) < b.d + order(b.t) ? -1 : a.d + order(a.t) > b.d + order(b.t) ? 1 : 0);
}

const bankName = b => (["TR", "US", "XM"].includes(b.id) ? b.name : b.name + " Merkez Bankası") + " faiz kararı";

function dateList(days) {
  const today = trNow().slice(0, 10), next = days.find(([d, t]) => !passed(d, t)), ul = el("ul", "dates");
  days.forEach(day => ul.append(el("li", day === next ? "next" : day[0] < today ? "past" : "", longDay(day[0]) + " " + when(day[0], { weekday: "short" }) + ", " + day[1])));
  return ul;
}

function bankDetail(b, country) {
  const box = el("div");
  box.append(el("h4", "", "Karar tarihleri, " + window.MARKETS.takvim.year), dateList(b.days.filter(([d]) => d.startsWith(window.MARKETS.takvim.year))));
  const hope = expectationText(window.MARKETS, b, country, b.days.find(([d, t]) => !passed(d, t)));
  if (hope) box.append(el("p", "about", hope));
  if (b.note) box.append(el("p", "about", b.note));
  if (country && country.rate) {
    const from = Date.now() - 10 * 365.25 * DAY, p = points(country.rate), before = p.filter(x => x[0] < from).pop();
    const shown = (before ? [[from, before[1]]] : []).concat(p.filter(x => x[0] >= from), [[Date.now(), p[p.length - 1][1]]]);
    box.append(el("h4", "", "Politika faizi"), chart([{ name: country.name, points: shown, kind: "step" }], { unit: "%", dec: 2, freq: "gün", label: country.name + " politika faizi" }));
  }
  return box;
}

// Satıra dokununca altında ayrıntı açılır; açık satırlar ekran yenilenince de açık kalır.
function foldable(tr, btn, key, columns, detail) {
  const toggle = () => {
    const open = !(tr.nextSibling && tr.nextSibling.classList.contains("detail"));
    if (open) {
      const more = el("tr", "detail"), td = el("td");
      td.colSpan = columns;
      td.append(detail());
      more.append(td);
      tr.after(more);
      opened.add("takvim" + key);
    } else {
      tr.nextSibling.remove();
      opened.delete("takvim" + key);
    }
    btn.setAttribute("aria-expanded", open);
    tr.classList.toggle("open", open);
  };
  tr.classList.add("row");
  btn.type = "button";
  btn.setAttribute("aria-expanded", "false");
  tr.addEventListener("click", toggle);
  return () => { if (opened.has("takvim" + key)) toggle(); };
}

function headRow(names) {
  const thead = el("thead"), tr = el("tr");
  names.forEach(([name, cls]) => { const th = el("th", cls || "", name); th.scope = "col"; tr.append(th); });
  thead.append(tr);
  return thead;
}

function hopeCell(x) {
  const td = cell(x ? x.text : "–");
  if (x && x.small) td.append(el("small", "", x.small));
  return td;
}

// İleri dönemlerde ilk değer sütunu, o açıklamadan bir önceki değil elimizdeki en son değerdir.
function eventTable(rows, ahead) {
  const t = el("table", "events"), body = el("tbody"), today = trNow().slice(0, 10);
  t.append(el("caption", "hidden-text", "Takvim"), headRow([["Tarih"], ["Saat"], ["Veri"], [ahead ? "En son" : "Önceki", "n wide-only"], ["Beklenti", "n"], ["Açıklanan", "n"]]), body);
  rows.forEach((r, i) => {
    const tr = el("tr", r.bank ? "bank" : ""), date = el("td", "date"), what = el("th", "what"), name = label(r.name, r.small, r.id);
    if (!i || rows[i - 1].d !== r.d) date.append(el("strong", "", longDay(r.d)), el("small", r.d === today ? "now" : "", r.d === today ? "Bugün" : weekday(r.d)));
    else date.classList.add("same");
    if (rows[i + 1] && rows[i + 1].d === r.d) tr.classList.add("more");
    const now = cell(r.report ? "" : r.now, "strong");
    what.scope = "row";
    tr.append(date, el("td", "time", r.t), what, cell(r.report ? "" : r.prev, "wide-only"), hopeCell(r.report ? { text: "" } : r.hope), now);
    if (r.revised) now.append(el("small", "", r.revised));
    body.append(tr);
    if (r.detail) {
      const btn = el("button", "name");
      btn.append(name);
      what.append(btn);
      foldable(tr, btn, r.key, 6, r.detail)();
    } else what.append(name);
  });
  return t;
}

// Toplantıda beklenen değişim: sıradaki için güncel, geçmiştekiler için karardan önceki son beklenti.
// Anketler faizin düzeyini verir: son karar kaynağa yansımadan fark hesaplanamaz.
function expectation(m, b, country, next) {
  const all = (m.beklenti || {})[b.id] || {}, done = passed(...next), e = done ? (all.past || {})[next[0]] : all, rate = country && country.rate;
  if (!e || !rate || !(e.d || e.path)) return null;
  if (e.d) return e.d === next[0] ? { bp: e.bp, small: e.about ? "yaklaşık" : "%" + e.p + " olasılık" } : null;
  const level = e.path.find(([d]) => d === next[0]), last = b.days.filter(([d, t]) => passed(d, t)).pop(), from = done ? decision(b.id, rate, ...next).prev : rate.last;
  if (!level || from === null || (!done && last && decision(b.id, rate, ...last).now === null)) return null;
  return { bp: Math.round((level[1] - from) * 100), small: (e.on ? longDay(e.on) : when(e.month, { month: "long" }).toLocaleLowerCase("tr")) + " anketi" };
}
const change = bp => Math.abs(bp) < 5 ? "sabit" : (bp > 0 ? "+" : "-") + Math.abs(bp) + " bp";

function expectationText(m, b, country, next) {
  const e = (m.beklenti || {})[b.id], x = next && expectation(m, b, country, next);
  if (!x) return "";
  const path = (e.path || []).filter(([d]) => d >= next[0]);
  return longDay(next[0]) + " için beklenti: " + change(x.bp) + (e.d ? ", " + x.small : "") + ". Kaynak: " + e.source + ", " + (e.on ? when(e.on, { day: "numeric", month: "long", year: "numeric" }) : when(e.month, { month: "long", year: "numeric" })) + "."
    + (path.length ? " Ankette beklenen faiz: " + path.map(([d, v]) => longDay(d) + " " + valued(v, "%", 2)).join(", ") + "." : "");
}

function nextDecisions(m) {
  const today = Date.parse(trNow().slice(0, 10)), country = new Map((m.world ? m.world.countries : []).map(x => [x.id, x]));
  const list = m.takvim.banks.map(b => ({ b, next: b.days.find(([d, t]) => !passed(d, t)) })).filter(x => x.next).sort((x, y) => x.next[0] < y.next[0] ? -1 : x.next[0] > y.next[0] ? 1 : 0);
  const box = el("div", "decisions"), t = el("table"), body = el("tbody");
  t.append(headRow([["Merkez bankası"], ["Tarih", "n"], ["Faiz", "n"], ["Beklenti", "n"]]), body);
  list.forEach(({ b, next }) => {
    const tr = el("tr"), name = el("th"), days = Math.round((Date.parse(next[0]) - today) / DAY), when = cell(longDay(next[0])), c = country.get(b.id);
    name.scope = "row";
    name.append(flagged(label(b.name), b.id));
    when.append(el("small", "", days < 1 ? "bugün" : days === 1 ? "yarın" : days + " gün sonra"));
    const x = expectation(m, b, c, next), hope = hopeCell(x && { text: change(x.bp), small: x.small });
    const rate = cell(valued(c && c.rate ? c.rate.last : null, "%", 2), "strong"), last = b.days.filter(([d, t]) => passed(d, t)).pop();
    if (c && c.rate && last && decision(b.id, c.rate, ...last).now === null) rate.append(el("small", "", longDay(last[0]) + " öncesi")); // son karar kaynağa henüz yansımadı
    tr.append(name, when, rate, hope);
    body.append(tr);
  });
  box.append(el("h2", "", "Sıradaki faiz kararları"), t, el("p", "about", "Beklenti, kararda beklenen değişimdir (100 bp = 1 puan). Olasılık yazanlar vadeli işlem fiyatlarından hesaplanır. Yaklaşık yazanda birden çok toplantı aynı vadeliye düştüğü için o dönemin ortalaması gösterilir. Ötekiler merkez bankalarının anketleridir. Ücretsiz kaynağı olmayanlar boştur."));
  return box;
}

function yearTable(title, year, rows) {
  const t = el("table", "year"), body = el("tbody"), names = Array.from({ length: 12 }, (_, i) => when(Date.UTC(2027, i, 1), { month: "short" }));
  t.append(headRow([[title], ...names.map(n => [n])]), body);
  rows.forEach(r => {
    const tr = el("tr", r.bank ? "bank" : ""), th = el("th"), btn = el("button", "name"), next = r.days.find(([d, t]) => !passed(d, t));
    th.scope = "row";
    btn.append(flagged(label(r.name, r.small), r.id));
    th.append(btn);
    tr.append(th, ...names.map((_, i) => {
      const td = el("td"), here = r.days.filter(([d]) => d.startsWith(year + "-" + String(i + 1).padStart(2, "0")));
      here.forEach(day => td.append(el("span", day === next ? "next" : passed(...day) ? "past" : "", String(new Date(day[0]).getUTCDate()))));
      if (!here.length) td.append(el("span", "none", "·"));
      return td;
    }));
    body.append(tr);
    foldable(tr, btn, "yil" + r.key, 13, r.detail)();
  });
  const box = el("div", "scroll");
  box.append(t);
  return box;
}

function yearView(m, year) {
  const c = m.takvim, items = new Map(m.macro.flatMap(g => g.items.map(i => [i.id, i]))), country = new Map((m.world ? m.world.countries : []).map(x => [x.id, x]));
  const banks = c.banks.map(b => { const x = country.get(b.id); return { bank: true, id: b.id, key: b.id, name: b.name, small: x && x.rate ? valued(x.rate.last, "%", 2) : "", days: b.days, detail: () => bankDetail(b, x) }; });
  const kinds = Object.entries(c.kinds).filter(([, k]) => k.year).map(([id, k]) => {
    const days = c.events.filter(e => e.k === id && e.d.startsWith(year)).map(e => [e.d, e.t]), i = items.get(k.ids[0]);
    return { key: id, id: AREA_IDS[k.area], name: k.name, small: c.waiting && k.area === "Türkiye" && k.ids.length ? c.year + " listesi bekleniyor" : "", days,
      detail: () => { const box = el("div"); box.append(el("h4", "", "Açıklanma tarihleri, " + year), dateList(days)); if (i) box.append(macroDetail(i)); return box; } };
  }).filter(k => k.days.length || k.small);
  return [yearTable("Faiz kararları", year, banks), yearTable("Önemli veriler", year, kinds)];
}

function calendarNote(c, first) {
  return [cal.mode === "yil" ? "Rakamlar ayın günüdür, renkli olan sıradaki tarihtir. Satıra dokununca tarihler, saatler ve geçmiş açılır."
    : "Saatler Türkiye saatidir. Satıra dokununca geçmişi açılır." + " Beklenen gün: resmî takvimi henüz yayımlanmamış haftalık veri. Verilerde beklenti Türkiye TÜFE için TCMB anketi, ABD enflasyonu için Cleveland Fed, ABD büyümesi için Atlanta Fed modelidir; ötekilerin ücretsiz kaynağı yoktur.",
  cal.mode !== "yil" && first < "2027" ? "Ekim-aralık 2026'da Açıklanan sütunu, ABD istihdamı, büyümesi ve perakende satışları dışında, verinin bugünkü değeridir; sonraki aylarda ilk açıklanan rakam, değişirse altında revizesi yazar." : "",
  c.waiting ? "Türkiye'nin " + c.year + " veri takvimi yayımlanınca eksik tarihler kendiliğinden eklenir." : "",
  c.stale.length ? "Son günlerde güncellenemeyen takvim: " + c.stale.join(", ") + "." : ""].filter(Boolean).join(" ");
}

function calendarBoard(m) {
  const box = el("div", "calendar"), c = m.takvim;
  if (!c) return [el("p", "empty", "Takvim henüz hazır değil.")];
  const draw = () => {
    const today = trNow().slice(0, 10), low = cal.mode === "yil" ? c.year + "-01-01" : c.from, clamp = d => d < low ? low : d > c.to ? c.to : d;
    const [first, last] = span(cal.mode, clamp(cal.day || today)), now = span(cal.mode, clamp(today));
    const go = (day, focus) => { cal.day = day; draw(); const b = focus && box.querySelector(focus); if (b && !b.disabled) b.focus({ preventScroll: true }); };
    const bar = el("div", "controls"), modes = el("div", "spans"), step = el("div", "step");
    modes.append(...Object.entries(MODES).map(([id, name]) => {
      const b = button(name, "span", () => {
        cal.mode = id;
        try { localStorage.setItem("takvim", id); } catch (e) { /* saklama kapalı */ }
        go("", '[data-mode="' + id + '"]');
      });
      b.dataset.mode = id;
      b.setAttribute("aria-pressed", id === cal.mode);
      return b;
    }));
    const back = button("‹", "arrow-button back", () => go(plus(first, -1), ".back")), forward = button("›", "arrow-button forward", () => go(plus(last, 1), ".forward"));
    back.setAttribute("aria-label", "Önceki");
    forward.setAttribute("aria-label", "Sonraki");
    back.disabled = first <= low;
    forward.disabled = last >= c.to;
    const title = el("strong", "title", spanName(cal.mode, [first, last]));
    title.setAttribute("aria-live", "polite");
    step.append(back, title, forward);
    if (first !== now[0]) step.append(button(cal.mode === "gun" ? "Bugün" : cal.mode === "hafta" ? "Bu hafta" : cal.mode === "ay" ? "Bu ay" : "Bu yıl", "translate", () => go("", ".back")));
    bar.append(modes, step);
    const parts = [bar];
    if (cal.mode === "yil") parts.push(...yearView(m, first.slice(0, 4)));
    else {
      const rows = calendarRows(m, first, last), left = el("div"), cols = el("div", "columns");
      const key = el("span", "mark", "Merkez bankası kararı");
      key.prepend(el("i"));
      if (rows.some(r => r.bank)) bar.append(key);
      if (rows.length) left.append(eventTable(rows, first > today));
      else {
        const next = calendarRows(m, last, c.to).find(r => r.d > last);
        left.append(el("p", "empty", (cal.mode === "gun" ? "Bu gün" : "Bu dönemde") + " için önemli veri ya da karar yok." + (next ? " Sıradaki: " + longDay(next.d) + ", " + next.name + "." : "")));
      }
      cols.append(left, nextDecisions(m));
      parts.push(cols);
    }
    parts.push(el("p", "about", calendarNote(c, first)));
    box.replaceChildren(...parts);
  };
  draw();
  return [box];
}
