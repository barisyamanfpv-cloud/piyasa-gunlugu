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

function newsItem(n, i) {
  const li = el("li", i < LEADS ? "lead" : "");
  li.append(link(n.link, n.title_tr || n.title, "title"));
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
  li.append(meta);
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
    ol.replaceChildren(...items.map(newsItem));
    if (!items.length) ol.append(el("li", "empty", "Son 36 saatte haber yok."));
  }
  const when = new Date(d.updated);
  const notes = ["Güncelleme: " + when.toLocaleString("tr-TR", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" })];
  const stale = Date.now() - when > 6 * 3600e3;
  if (stale) notes.push("veri 6 saatten eski");
  if (d.failed.length) notes.push("alınamayan kaynak: " + d.failed.join(", "));
  if (d.translation_warning) notes.push("bazı başlıklar çevrilemedi");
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
