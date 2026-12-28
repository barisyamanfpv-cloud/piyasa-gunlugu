"use strict";
const LEADS = 3;
const statusEl = document.getElementById("status");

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

// Açık özetler: veri yenilenince veya haberden dönünce kapanmasın.
const open = new Set();

function summaryPanel(n) {
  const p = el("div", "panel");
  const s = n.summary;
  if (s) {
    if (s.text) p.append(el("p", "", s.text));
    if (s.facts.length) {
      p.append(el("h4", "", "Kritik veriler"));
      const ul = el("ul");
      s.facts.forEach(f => ul.append(el("li", "", f)));
      p.append(ul);
    }
    if (s.impact) p.append(el("h4", "", "Piyasa etkisi"), el("p", "", s.impact));
    p.append(el("p", "note", s.from
      ? "Yapay zekâ özeti, " + s.from + " metninden."
      : "Haber metni açık değil. Yapay zekâ özeti yalnızca kaynağın kısa tanıtımına dayanıyor."));
  } else {
    const d = el("p", "", n.desc || "Bu haber için henüz özet yok.");
    if (n.desc) d.lang = n.lang;
    p.append(d);
    if (n.desc) p.append(el("p", "note", "Kaynağın kısa tanıtımı. Özet henüz hazır değil."));
  }
  p.append(link(n.link, "Habere git: " + n.source, "go"));
  return p;
}

function newsItem(n, i, key) {
  const li = el("li", i < LEADS ? "lead" : "");
  const id = "ozet-" + key + "-" + i;
  const h = el("h3");
  const btn = el("button", "title", n.title_tr || n.title);
  btn.type = "button";
  const panel = summaryPanel(n);
  panel.id = id;
  btn.setAttribute("aria-controls", id);
  const show = on => { btn.setAttribute("aria-expanded", on); panel.hidden = !on; };
  btn.addEventListener("click", () => {
    const on = panel.hidden;
    show(on);
    if (on) open.add(n.link); else open.delete(n.link);
  });
  show(open.has(n.link));
  h.append(btn);
  li.append(h);
  if (n.title_tr) {
    const o = el("p", "original", n.title);
    o.lang = "en";
    li.append(o);
  }
  const meta = el("p", "meta", n.source + ", " + ago(n.date));
  if (n.others.length) {
    meta.append(". Ayrıca: ");
    n.others.forEach((o, k) => meta.append(k ? ", " : "", link(o.link, o.source)));
  }
  li.append(meta, panel);
  return li;
}

function render() {
  const d = window.NEWS;
  if (!d) {
    statusEl.textContent = "Haber verisi yüklenemedi.";
    statusEl.className = "warn";
    return;
  }
  for (const [key, items] of Object.entries(d.news)) {
    const ol = document.querySelector("#" + key + " ol");
    ol.replaceChildren(...items.map((n, i) => newsItem(n, i, key)));
    if (!items.length) ol.append(el("li", "empty", "Son 36 saatte haber yok."));
  }
  const when = new Date(d.updated);
  const notes = ["Güncelleme: " + when.toLocaleString("tr-TR", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" })];
  const stale = Date.now() - when > 6 * 3600e3;
  if (stale) notes.push("veri 6 saatten eski");
  if (d.failed.length) notes.push("alınamayan kaynak: " + d.failed.join(", "));
  if (d.translation_warning) notes.push("bazı başlıklar çevrilemedi");
  if (d.summary_warning) notes.push("bazı haberler özetlenemedi");
  statusEl.textContent = notes.join(" · ");
  statusEl.className = stale || d.failed.length ? "warn" : "";
}

function load() {
  const s = document.createElement("script");
  s.src = "data/news.js?t=" + Date.now();
  s.onload = s.onerror = () => { s.remove(); render(); };
  document.head.append(s);
}

const tabs = document.querySelectorAll("nav button");
function select(tab) {
  document.body.dataset.tab = tab;
  tabs.forEach(b => b.setAttribute("aria-pressed", b.dataset.tab === tab));
}
tabs.forEach(b => b.addEventListener("click", () => { select(b.dataset.tab); scrollTo(0, 0); }));
document.getElementById("reload").addEventListener("click", load);
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
select("dunya");
if (window.NEWS) render();
else load();
