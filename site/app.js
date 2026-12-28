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

// --- İsteğe bağlı çeviri (MyMemory, ücretsiz, anahtarsız) ---
const translated = new Map();  // İngilizce metin -> Türkçesi
const inTurkish = new Set();   // Türkçesi gösterilen haberler

const looksEnglish = t => (t.match(/\b(the|and|of|to|is|are|in|for|with|that|as)\b/gi) || []).length >= 2 && !/[ğışİ]/.test(t);

async function translateOne(text) {
  if (!text) return "";
  if (translated.has(text)) return translated.get(text);
  // Servis istek başına 500 bayt kabul ediyor; metin cümle sonlarından bölünür.
  const chunks = [];
  for (const part of text.match(/\S[^]*?(?:[.!?]+\s+|$)/g) || [text]) {
    const last = chunks[chunks.length - 1];
    if (last !== undefined && (last + part).length <= 400) chunks[chunks.length - 1] = last + part;
    else for (let i = 0; i < part.length; i += 400) chunks.push(part.slice(i, i + 400));
  }
  const out = [];
  for (const c of chunks) {
    const r = await fetch("https://api.mymemory.translated.net/get?langpair=en%7Ctr&q=" + encodeURIComponent(c.trim()));
    const d = await r.json().catch(() => ({}));
    const t = d.responseData && d.responseData.translatedText;
    if (r.status === 429 || String(d.responseStatus) === "429" || d.quotaFinished || /MYMEMORY WARNING/i.test(t || "")) throw new Error("kota");
    if (!r.ok || String(d.responseStatus) !== "200" || !t) throw new Error("servis");
    out.push(new DOMParser().parseFromString(t, "text/html").body.textContent);
  }
  translated.set(text, out.join(" "));
  return translated.get(text);
}

async function translateContent(c) {
  const facts = [];
  const text = await translateOne(c.text);
  for (const f of c.facts) facts.push(await translateOne(f));
  return { text, facts, impact: await translateOne(c.impact) };
}

function contentNodes(c) {
  const out = [];
  if (c.text) out.push(el("p", "", c.text));
  if (c.facts.length) {
    const ul = el("ul");
    c.facts.forEach(f => {
      // "Gösterge: değer" biçimindeki maddeler tablo gibi iki sütuna ayrılır.
      const [, label, value] = f.match(/^([^:]{2,45}): (.+)$/) || [];
      const li = el("li");
      if (label) li.append(el("span", "", label), withFigures("span", value));
      else li.append(withFigures("span", f));
      ul.append(li);
    });
    out.push(el("h4", "", "Kritik veriler"), ul);
  }
  if (c.impact) out.push(el("h4", "", "Piyasa etkisi"), el("p", "", c.impact));
  return out;
}

// İngilizce kalan metni ve yanında çeviri düğmesini gösterir.
function translatable(n, c) {
  const body = el("div");
  const btn = el("button", "translate");
  const info = el("p", "note");
  btn.type = "button";
  info.setAttribute("role", "status");
  const show = (content, lang) => {
    body.replaceChildren(...contentNodes(content));
    body.lang = lang;
    btn.textContent = lang === "tr" ? "İngilizcesini göster" : "Türkçeye çevir";
    info.textContent = lang === "tr" ? "Makine çevirisi, hata içerebilir." : "";
  };
  const toTurkish = async () => {
    btn.disabled = true;
    btn.textContent = "Çevriliyor…";
    try {
      show(await translateContent(c), "tr");
      inTurkish.add(n.link);
    } catch (e) {
      show(c, "en");
      info.textContent = e.message === "kota"
        ? "Bugünkü ücretsiz çeviri sınırı doldu. Yarın yeniden deneyin."
        : "Çeviri servisine ulaşılamadı. Biraz sonra yeniden deneyin.";
    }
    btn.disabled = false;
  };
  btn.addEventListener("click", () => {
    if (body.lang === "tr") { inTurkish.delete(n.link); show(c, "en"); } else toTurkish();
  });
  show(c, "en");
  if (inTurkish.has(n.link)) toTurkish();
  return { body, btn, info };
}

// Sıra: başlık, özet, kaynak ve saat, düğmeler, puan.
function story(n, withTitle) {
  const a = el("article", "story");
  if (withTitle) a.append(el("h3", "", n.title_tr || n.title));
  const s = n.summary;
  const c = s ? { text: s.text, facts: s.facts, impact: s.impact }
    : { text: n.desc || "Bu haber için henüz özet yok.", facts: [], impact: "" };
  // Kısa tanıtım İngilizceyse veya özet yanlışlıkla İngilizce geldiyse çeviri düğmesi çıkar.
  const english = s ? looksEnglish([c.text, ...c.facts, c.impact].join(" ")) : Boolean(n.desc) && n.lang === "en";
  const origin = !s ? (n.desc ? "Kaynağın kısa tanıtımı, özet henüz hazır değil." : "")
    : s.from ? "Yapay zekâ özeti" + (s.from === n.source ? "." : ", " + s.from + " metninden.")
    : "Haber metni aboneliğe kapalı; yapay zekâ özeti kaynağın kısa tanıtımına dayanıyor.";
  const meta = el("p", "meta", n.source + " · " + ago(n.date) + (origin ? " · " + origin : ""));
  const actions = el("div", "actions");
  actions.append(link(n.link, "Habere git: " + n.source, "go"));
  if (english) {
    const t = translatable(n, c);
    actions.append(t.btn);
    a.append(t.body, meta, actions, t.info);
  } else a.append(...contentNodes(c), meta, actions);
  a.append(rateBox(n));
  if (n.others.length) {
    const o = el("div", "others", "Diğer kaynaklar:");
    n.others.forEach(x => o.append(link(x.link, x.source)));
    a.append(o);
  }
  return a;
}

function rateBox(n) {
  const box = el("div", "rate");
  const title = el("span", "rate-label", "Önemi");
  title.id = "rate-title";
  const scale = el("div", "scale");
  scale.setAttribute("role", "group");
  scale.setAttribute("aria-labelledby", title.id);
  const info = el("p", "note");
  info.setAttribute("role", "status");
  const btns = [];
  const paint = () => btns.forEach((b, p) => b.setAttribute("aria-pressed", Puan.get(n) === p));
  for (let p = 0; p <= 10; p++) {
    const b = el("button");
    b.type = "button";
    b.append(el("span", "", String(p)));
    b.setAttribute("aria-label", p + " puan" + (p === 0 ? ", önemsiz" : p === 10 ? ", çok önemli" : ""));
    b.addEventListener("click", () => {
      const next = Puan.get(n) === p ? null : p;
      const ok = Puan.set(n, next);
      paint();
      document.querySelector(".rated").replaceWith(ratingTools()); // sayı ve düğmeler güncel kalsın
      info.textContent = !ok ? "Puan bu cihaza kaydedilemedi."
        : next === null ? "Puan geri alındı."
        : "Kaydedildi, sıralama sonraki yenilemede değişir. Geri almak için aynı puana dokunun.";
    });
    btns.push(b);
  }
  scale.append(...btns);
  paint();
  box.append(title, scale, info);
  return box;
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
  const personal = Puan.boost(n) >= 1.5 ? " · ilginize göre" : "";
  btn.append(el("span", "headline", n.title_tr || n.title), el("span", "meta", n.source + " · " + ago(n.date) + extra + personal));
  btn.addEventListener("click", () => choose(n));
  li.append(btn);
  rows.set(n.link, { n, li, btn });
  return li;
}

// Puanların yedeği: kopyala, geri yükle, sıfırla.
function ratingTools(message) {
  const box = el("div", "rated");
  const count = Puan.count();
  const row = el("div", "tools");
  const info = el("p", "", message || "");
  info.setAttribute("role", "status");
  const area = el("textarea");
  area.rows = 4;
  area.spellcheck = false;
  area.hidden = true;
  const confirmBtn = el("button", "", "Yükle");
  confirmBtn.type = "button";
  confirmBtn.hidden = true;
  const add = (text, fn) => {
    const b = el("button", "", text);
    b.type = "button";
    b.addEventListener("click", fn);
    row.append(b);
  };
  const open = (label, value, loading) => {
    area.setAttribute("aria-label", label);
    area.placeholder = loading ? label : "";
    area.value = value;
    area.readOnly = !loading;
    area.hidden = false;
    confirmBtn.hidden = !loading;
    area.focus();
    if (!loading) area.select();
  };
  if (count) {
    add("Puanları kopyala", async () => {
      const text = Puan.backup();
      try {
        await navigator.clipboard.writeText(text);
        area.hidden = confirmBtn.hidden = true;
        info.textContent = count + " puan kopyalandı. Saklamak için Notlar uygulamasına yapıştırın.";
      } catch (e) {
        open("Puan yedeği", text, false);
        info.textContent = "Otomatik kopyalanamadı. Seçili metni elle kopyalayın.";
      }
    });
  }
  add("Geri yükle", () => {
    open("Kopyaladığınız yedek metnini buraya yapıştırın", "", true);
    info.textContent = "";
  });
  if (count) {
    add("Sıfırla", () => {
      if (!confirm("Verdiğiniz tüm puanlar silinsin mi? Yedeğiniz yoksa geri alınamaz.")) return;
      Puan.clear();
      renderList();
    });
  }
  confirmBtn.addEventListener("click", () => {
    const r = Puan.restore(area.value.trim());
    if (!r) {
      info.textContent = "Bu metin bir puan yedeği değil. Yedeğin tamamını yapıştırdığınızdan emin olun.";
      return;
    }
    renderList();
    const text = !r.saved ? "Puanlar bu cihaza kaydedilemedi."
      : r.added ? r.added + " puan yüklendi, sıralama güncellendi."
      : "Yedekte yeni puan yok; bu cihazdaki puanlar korundu.";
    document.querySelector(".rated").replaceWith(ratingTools(text));
  });
  box.append(el("p", "", count ? count + " haber puanladınız. Puanlar yalnızca bu cihazda saklanır." : "Henüz haber puanlamadınız."),
    row, area, confirmBtn, info);
  return box;
}

function renderList() {
  const items = Puan.sort(window.NEWS.news[state.tab] || []);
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
  out.push(ratingTools());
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
  $("date").textContent = new Date().toLocaleDateString("tr-TR", { weekday: "long", day: "numeric", month: "long", year: "numeric" });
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
