"use strict";
const LEADS = 3;   // "Öne çıkanlar"
const FIRST = 10;  // başta gösterilen haber sayısı
const $ = id => document.getElementById(id);
const wide = matchMedia("(min-width: 1000px)");
const tabs = document.querySelectorAll("nav button");
const state = { tab: "dunya", selected: {}, all: {} };
let rows = new Map(); // bağlantı -> { n, li, btn }

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text) e.textContent = text;
  return e;
}

function link(href, text, cls) {
  const a = el("a", cls, text);
  a.href = href;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}

function ago(iso) {
  const min = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000));
  if (min < 1) return "az önce";
  if (min < 60) return min + " dk önce";
  const h = Math.round(min / 60);
  return h < 24 ? h + " saat önce" : "dün";
}

// Okunan haberler yalnızca bu cihazda saklanır.
const read = new Set();
try { JSON.parse(localStorage.getItem("okunan") || "[]").forEach(x => read.add(x)); } catch (e) { /* saklama kapalı */ }
function markRead(url) {
  read.add(url);
  try { localStorage.setItem("okunan", JSON.stringify([...read].slice(-500))); } catch (e) { /* saklama kapalı */ }
}

// Birimli veya ondalıklı rakamları vurgular ("%4,25", "96,5 milyar lira"); "BIST 100" gibi adlara dokunmaz.
const NUM = "\\d+(?:[.,]\\d+)*";
const UNIT = "(?:%|trilyon|milyar|milyon|baz puan|puan|bps|basis points?|dolar|lira|euro|TL)";
const FIGURE = new RegExp(`((?:[%$€£₺]\\s?|yüzde )${NUM}(?:\\s?${UNIT})*|${NUM}(?:\\s?${UNIT})+|\\d+(?:[.,]\\d+)+)`, "gi");
function withFigures(tag, text) {
  const e = el(tag);
  text.split(FIGURE).forEach((part, i) => e.append(i % 2 ? el("strong", "", part) : part));
  return e;
}

function story(n, withTitle) {
  const a = el("article", "story");
  if (withTitle) {
    a.append(el("h3", "", n.title_tr || n.title), el("p", "meta", n.source + ", " + ago(n.date)));
  }
  const s = n.summary;
  if (s) {
    if (s.text) a.append(el("p", "", s.text));
    if (s.facts.length) {
      const ul = el("ul");
      s.facts.forEach(f => ul.append(withFigures("li", f)));
      a.append(el("h4", "", "Kritik veriler"), ul);
    }
    if (s.impact) a.append(el("h4", "", "Piyasa etkisi"), el("p", "", s.impact));
  } else {
    const d = el("p", "", n.desc || "Bu haber için henüz özet yok.");
    if (n.desc) d.lang = n.lang;
    a.append(d);
  }
  a.append(link(n.link, "Habere git: " + n.source, "go"));
  if (n.others.length) {
    const o = el("div", "others", "Diğer kaynaklar:");
    n.others.forEach(x => o.append(link(x.link, x.source)));
    a.append(o);
  }
  if (n.title_tr) {
    const o = el("p", "note", "Özgün başlık: ");
    const t = el("span", "", n.title);
    t.lang = "en";
    o.append(t);
    a.append(o);
  }
  const note = !s ? (n.desc ? "Kaynağın kısa tanıtımı. Türkçe özet henüz hazır değil." : "")
    : s.from ? "Yapay zekâ özeti, " + s.from + " metninden."
    : "Haber metni aboneliğe kapalı. Yapay zekâ özeti yalnızca kaynağın kısa tanıtımına dayanıyor.";
  if (note) a.append(el("p", "note", note));
  return a;
}

function showStory() {
  document.querySelectorAll("#list .story").forEach(x => x.remove());
  let row = rows.get(state.selected[state.tab]);
  if (!row && wide.matches) row = rows.values().next().value; // okuma paneli boş kalmasın
  rows.forEach(r => {
    const on = r === row;
    r.btn.classList.toggle("active", on);
    r.btn.classList.toggle("read", read.has(r.n.link));
    if (wide.matches) {
      r.btn.removeAttribute("aria-expanded");
      r.btn.setAttribute("aria-current", on);
    } else {
      r.btn.removeAttribute("aria-current");
      r.btn.setAttribute("aria-expanded", on);
    }
  });
  if (wide.matches) $("reader").replaceChildren(...(row ? [story(row.n, true)] : []));
  else if (row) row.li.append(story(row.n, false));
}

function choose(n) {
  const btn = rows.get(n.link).btn;
  const before = btn.getBoundingClientRect().top;
  const closing = !wide.matches && state.selected[state.tab] === n.link;
  state.selected[state.tab] = closing ? null : n.link;
  markRead(n.link);
  showStory();
  // Üstteki açık özet kapanınca dokunulan başlık yerinden kaymasın.
  scrollBy(0, btn.getBoundingClientRect().top - before);
  $("reader").scrollTop = 0;
}

function item(n, i) {
  const li = el("li", i < LEADS ? "lead" : "");
  const btn = el("button", "item");
  btn.type = "button";
  const extra = n.others.length ? " · " + (n.others.length + 1) + " kaynakta" : "";
  btn.append(el("span", "headline", n.title_tr || n.title), el("span", "meta", n.source + " · " + ago(n.date) + extra));
  btn.addEventListener("click", () => choose(n));
  li.append(btn);
  rows.set(n.link, { n, li, btn });
  return li;
}

function renderList() {
  const items = window.NEWS.news[state.tab] || [];
  const shown = state.all[state.tab] ? items : items.slice(0, FIRST);
  rows = new Map();
  const lis = shown.map(item);
  const out = [];
  const group = (name, part) => {
    if (!part.length) return;
    const ol = el("ol");
    ol.append(...part);
    out.push(el("h2", "", name), ol);
  };
  group("Öne çıkanlar", lis.slice(0, LEADS));
  group("Diğer haberler", lis.slice(LEADS));
  if (!items.length) out.push(el("p", "empty", "Son 36 saatte haber yok."));
  if (items.length > shown.length) {
    const more = el("button", "", items.length - shown.length + " haber daha göster");
    more.id = "more";
    more.type = "button";
    more.addEventListener("click", () => {
      state.all[state.tab] = true;
      renderList();
      rows.get(items[FIRST].link).btn.focus({ preventScroll: true });
    });
    out.push(more);
  }
  $("list").replaceChildren(...out);
  tabs.forEach(b => b.setAttribute("aria-pressed", b.dataset.tab === state.tab));
  showStory();
}

function render() {
  const d = window.NEWS;
  const status = $("status");
  if (!d) {
    status.textContent = "Haber verisi yüklenemedi. İnternet bağlantınızı kontrol edip Yenile'ye dokunun.";
    status.className = "warn";
    return;
  }
  renderList();
  const when = new Date(d.updated);
  const sameDay = when.toDateString() === new Date().toDateString();
  const time = when.toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit" });
  const notes = ["Son güncelleme: " + (sameDay ? "bugün " : when.toLocaleDateString("tr-TR", { day: "numeric", month: "long" }) + " ") + time];
  const stale = Date.now() - when > 6 * 3600e3;
  if (stale) notes.push("veri 6 saatten eski");
  if (d.failed.length) notes.push("alınamayan kaynak: " + d.failed.join(", "));
  if (d.translation_warning) notes.push("bazı başlıklar çevrilemedi");
  if (d.summary_warning) notes.push("bazı özetler henüz hazır değil");
  status.textContent = notes.join(" · ");
  status.className = stale || d.failed.length ? "warn" : "";
}

function load() {
  const btn = $("reload");
  btn.disabled = true;
  btn.textContent = "Yenileniyor…";
  const s = document.createElement("script");
  s.src = "data/news.js?t=" + Date.now();
  s.onload = s.onerror = () => {
    s.remove();
    render();
    btn.disabled = false;
    btn.textContent = "Yenile";
  };
  document.head.append(s);
}

tabs.forEach(b => b.addEventListener("click", () => {
  state.tab = b.dataset.tab;
  if (window.NEWS) renderList();
  scrollTo(0, 0);
}));
$("reload").addEventListener("click", load);
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
wide.addEventListener("change", () => { if (window.NEWS) showStory(); }); // iPad döndürülünce
if (window.NEWS) render();
else load();
