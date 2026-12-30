"use strict";
const LEADS = 3, OTHERS = 20;  // "Öne çıkanlar" ve "Diğer haberler" sayısı; topla.py ile aynı olmalı
const FIRST = { yazarlar: 10 };  // köşe yazılarında başta gösterilen sayı
const $ = id => document.getElementById(id);
const wide = matchMedia("(min-width: 1000px)");
const tabs = document.querySelectorAll("nav button, #sections button");
const SECTIONS = [...document.querySelectorAll("#sections button")].map(b => b.dataset.tab); // Haberler sekmesinin bölümleri
const state = { tab: SECTIONS[0], section: SECTIONS[0], selected: {}, all: {} };
try { if (SECTIONS.includes(localStorage.getItem("bolum"))) state.tab = localStorage.getItem("bolum"); } catch (e) { /* saklama kapalı */ }
let rows = new Map(); // bağlantı -> { n, li, btn }

// "yüzde 0,65" -> "%0,65". "0,09 yüzde puan" ayrı bir birimdir, % yapılmaz.
const percent = s => s.replace(/(^|[^\wçğıöşü])yüzde\s+([-+]?\d+(?:[.,]\d+)*)(\s+yüzde puan)?/gi,
  (all, before, number, points) => before + (points ? number + points : "%" + number));

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text) e.textContent = percent(text);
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

// Köşe yazılarında saat değil gün önemlidir.
function day(iso, long) {
  const d = new Date(iso), days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(iso).setHours(0, 0, 0, 0)) / 864e5);
  if (days < 2) return days < 1 ? "bugün" : "dün";
  return d.toLocaleDateString("tr-TR", long ? { day: "numeric", month: "long", weekday: "long" } : { day: "numeric", month: "long" });
}
const byline = n => n.author ? n.author + " · " + n.source + " · " + day(n.date) : n.source + " · " + ago(n.date);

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
const FIGURE = new RegExp(`([%$€£₺]\\s?[-+]?${NUM}(?:\\s?${UNIT})*|${NUM}(?:\\s?${UNIT})+|\\d+(?:[.,]\\d+)+)`, "gi");

// Kritik verinin yönü: renk ve ok yalnızca artışı/azalışı gösterir, iyi ya da kötü demek değildir.
// "düşük", "gerilim", "artık", "artmadı" gibi yön bildirmeyen kelimeler bilerek dışarıda.
const TR = "\\wçğıöşü";
const words = list => new RegExp(`(^|[^${TR}])((?:${list})[${TR}]*)`, "gi");
const UP = words("artış|arttı|artır|artan|artar|artac|artma(?![dz])|yüksel(?!me[dz])|değer kazan|kazandıran|ralli|rally|daha yüksek|büyüdü|zam(?:mı|lı)?(?![" + TR + "])");
const DOWN = words("düşüş|düştü|düşür|düşer|düşec|düşme(?![dz])|azal(?!ma[dz])|gerile(?!me[dz])|daral(?!ma[dz])|küçüldü|değeri? kayb|kaybettiren|daha düşük|[iİ]ndi(?:r|(?![" + TR + "]))");
// İşaretli değişimler: "%-0,27", "-%0,3", "+144.000". "4%-4,25%" ve "25-30" gibi aralıklar sayılmaz.
const PLUS = /(^|[\s(,])(%\s?\+|\+%?)\d/, MINUS = /(^|[\s(,])(%\s?-|-%?)\d/;
function direction(text) {
  if (/sonlan|durdur|yavaşla/i.test(text)) return ""; // "artırımların sonlandırılması" artış değildir
  const up = PLUS.test(text) || text.search(UP) >= 0, down = MINUS.test(text) || text.search(DOWN) >= 0;
  return up === down ? "" : up ? "up" : "down"; // ikisi birden geçiyorsa belirsizdir
}

function withFigures(tag, text, dir) {
  const e = el(tag, dir);
  if (dir) {
    const arrow = el("span", "arrow", dir === "up" ? "▲" : "▼");
    arrow.setAttribute("aria-hidden", "true"); // yön metinde zaten yazıyor
    e.append(arrow, " ");
  }
  percent(text).split(FIGURE).forEach((part, i) => {
    if (i % 2) e.append(el("strong", "", part));
    else if (!dir) e.append(part);
    else part.split(dir === "up" ? UP : DOWN).forEach((p, j) => e.append(j % 3 === 2 ? el("span", "dir", p) : p));
  });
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

function contentNodes(c, column) {
  const out = [];
  if (c.text) out.push(el("p", "", c.text));
  if (c.facts.length) {
    const ul = el("ul");
    c.facts.forEach(f => {
      // "Gösterge: değer" biçimindeki maddeler tablo gibi iki sütuna ayrılır.
      const [, label, value] = f.match(/^([^:]{2,45}): (.+)$/) || [];
      const li = el("li");
      // Yön önce değerde aranır, yoksa göstergenin adında ("ihracat artış oranı"). Rakamsız maddeler ve olasılıklar renksiz kalır.
      const dir = !/\d/.test(value || f) ? "" : direction(value || f) || (/olasılı|ihtimal/i.test(label) ? "" : direction(f));
      if (label) li.append(el("span", "", label), withFigures("span", value, dir));
      else li.append(withFigures("span", f, dir));
      ul.append(li);
    });
    out.push(el("h4", "", "Kritik veriler"), ul);
  }
  if (c.impact) out.push(el("h4", "", column ? "Yazarın piyasa görüşü" : "Piyasa etkisi"), el("p", "", c.impact));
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

// Haberde adı geçen borsa şirketleri; kodlar toplama sırasında resmî listelerle doğrulanır (hisse.py).
function stockNodes(n) {
  if (!n.stocks || !n.stocks.length) return [];
  const ul = el("ul", "stocks");
  n.stocks.forEach(s => {
    const li = el("li");
    li.append(el("b", "", s.code), " " + s.name + (s.market === "Borsa İstanbul" ? "" : " · " + s.market));
    ul.append(li);
  });
  return [el("h4", "", n.stocks.length > 1 ? "İlgili hisseler" : "İlgili hisse"), ul];
}

// Sıra: başlık, özet, ilgili hisseler, kaynak ve saat, düğmeler.
function story(n, withTitle) {
  const a = el("article", "story");
  if (withTitle) a.append(el("h3", "", n.title_tr || n.title));
  const s = n.summary;
  const c = s ? { text: s.text, facts: s.facts, impact: s.impact }
    : { text: n.desc || "Henüz özet yok.", facts: [], impact: "" };
  // Kısa tanıtım İngilizceyse veya özet yanlışlıkla İngilizce geldiyse çeviri düğmesi çıkar.
  const english = s ? looksEnglish([c.text, ...c.facts, c.impact].join(" ")) : Boolean(n.desc) && n.lang === "en";
  const origin = !s ? (n.desc ? "Kaynağın kısa tanıtımı, özet henüz hazır değil." : "")
    : s.from ? "Yapay zekâ özeti" + (s.from === n.source ? "." : ", " + s.from + " metninden.")
    : (s.closed ? "Haber metni aboneliğe kapalı" : "Metnin tamamı okunamadı") + "; yapay zekâ özeti kaynağın kısa tanıtımına dayanıyor.";
  const meta = el("p", "meta", byline(n) + (origin ? " · " + origin : ""));
  const actions = el("div", "actions");
  actions.append(link(n.link, (n.author ? "Yazıya git: " : "Habere git: ") + n.source, "go"));
  if (english) {
    const t = translatable(n, c);
    actions.append(t.btn);
    a.append(t.body, ...stockNodes(n), meta, actions, t.info);
  } else a.append(...contentNodes(c, n.author), ...stockNodes(n), meta, actions);
  if (n.others.length) {
    const o = el("div", "others", "Diğer kaynaklar:");
    n.others.forEach(x => o.append(link(x.link, x.source)));
    a.append(o);
  }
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

// Resim kaynağın kendi adresinden gelir; açılmazsa haber resimsiz görünür.
function thumb(n) {
  const img = el("img", "thumb");
  img.alt = "";
  img.loading = "lazy";
  img.decoding = "async";
  img.referrerPolicy = "no-referrer";
  img.addEventListener("error", () => img.remove());
  img.src = n.img;
  return img;
}

function item(n, i) {
  const li = el("li", n.author ? "column" : i < LEADS ? "lead" : "");
  const btn = el("button", "item");
  btn.type = "button";
  const extra = n.others.length ? " · " + (n.others.length + 1) + " kaynakta" : "";
  const text = el("span", "text");
  if (n.author) text.append(el("span", "author", n.author), el("span", "headline", n.title), el("span", "meta", n.source));
  else text.append(el("span", "headline", n.title_tr || n.title), el("span", "meta", byline(n) + extra));
  btn.append(text);
  if (/^https:\/\//.test(n.img || "")) btn.append(thumb(n));
  btn.addEventListener("click", () => choose(n));
  li.append(btn);
  rows.set(n.link, { n, li, btn });
  return li;
}

function renderList() {
  const items = window.NEWS.news[state.tab] || [];
  const first = FIRST[state.tab] || LEADS + OTHERS;
  const shown = state.all[state.tab] ? items : items.slice(0, first);
  rows = new Map();
  const lis = shown.map(item);
  const out = [];
  const group = (name, part) => {
    if (!part.length) return;
    const ol = el("ol");
    ol.append(...part);
    out.push(el("h2", "", name), ol);
  };
  const columns = state.tab === "yazarlar";
  if (columns) {
    const days = new Map();
    shown.forEach((n, i) => { const d = day(n.date, true); days.set(d, (days.get(d) || []).concat(lis[i])); });
    days.forEach((part, d) => group(d[0].toUpperCase() + d.slice(1), part));
  } else {
    group("Öne çıkanlar", lis.slice(0, LEADS));
    group("Diğer haberler", lis.slice(LEADS, first));
    group("Daha fazla haber", lis.slice(first));
  }
  if (!items.length) out.push(el("p", "empty", columns ? "Son günlerde köşe yazısı yok." : "Son 36 saatte haber yok."));
  if (items.length > shown.length) {
    const more = el("button", "", items.length - shown.length + (columns ? " yazı" : " haber") + " daha göster");
    more.id = "more";
    more.type = "button";
    more.addEventListener("click", () => {
      state.all[state.tab] = true;
      renderList();
      rows.get(items[first].link).btn.focus({ preventScroll: true });
    });
    out.push(more);
  }
  $("list").replaceChildren(...out);
  showStory();
}

// Haber sekmeleri listeyi, veri sekmeleri tabloları gösterir.
function show() {
  const board = state.tab in BOARDS, news = SECTIONS.includes(state.tab);
  if (news) state.section = state.tab; // Haberler'e dönünce son bakılan bölüm açılır
  $("news").hidden = $("reader").hidden = board;
  $("sections").hidden = !news;
  $("board").hidden = !board;
  document.querySelector("main").classList.toggle("full", board);
  tabs.forEach(b => {
    const on = b.dataset.tab === state.tab || (news && b.dataset.tab === "haber"), bar = b.parentElement;
    b.setAttribute("aria-pressed", on);
    if (on) bar.scrollLeft = b.offsetLeft - (bar.clientWidth - b.offsetWidth) / 2; // telefonda seçili sekme görünür kalır
  });
  if (board) showBoard(state.tab);
  else if (window.NEWS) renderList();
}

function render(result) {
  const d = window.NEWS;
  const status = $("status");
  if (!d) {
    status.textContent = "Haber verisi yüklenemedi. İnternet bağlantınızı kontrol edip Yenile'ye dokunun.";
    status.className = "warn";
    return;
  }
  show();
  openWanted();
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
  if (result) notes.unshift(result);
  status.textContent = notes.join(" · ");
  status.className = stale || d.failed.length || /^Yenilenemedi/.test(result) ? "warn" : "";
}

// manual: düğmeye basıldıysa sonucu yazar; sayfa kendiliğinden yenilenince sessiz kalır.
function load(manual) {
  const btn = $("reload");
  btn.disabled = true;
  btn.textContent = "Yenileniyor…";
  const before = window.NEWS && window.NEWS.updated;
  const s = document.createElement("script");
  s.src = "data/news.js?t=" + Date.now();
  s.onload = s.onerror = e => {
    s.remove();
    loadMarkets(() => { if (state.tab in BOARDS) show(); });
    const result = e.type === "error" ? "Yenilenemedi, internet bağlantınızı kontrol edin"
      : window.NEWS && window.NEWS.updated !== before ? "Yeni haberler geldi" : "Yeni haber yok";
    render(manual ? result : "");
    btn.disabled = false;
    btn.textContent = "Yenile";
  };
  document.head.append(s);
}

// --- Bildirimler ---
const PUSH_KEY = "BPv3_6NGm393FuLM5XOWnFxwJgZbASwL1LvTHriwfKycMSm8OGLQU33Y6Cwl9UaQ_FVgpIqC9jWXU66hVoVeidc"; // herkese açık yarısı; gizli yarısı yalnızca GitHub'da
const SECRETS = "https://github.com/barisyamanfpv-cloud/piyasa-gunlugu/settings/secrets/actions/new";
const SECRET_NAME = /iPhone/.test(navigator.userAgent) ? "BILDIRIM_IPHONE" : "BILDIRIM_IPAD";
const canPush = "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
const remember = v => { try { v ? localStorage.setItem("bildirim", v) : localStorage.removeItem("bildirim"); } catch (e) { /* saklama kapalı */ } };
let wanted = ""; // bildirime dokununca açılacak haber

function button(text, cls, run) {
  const b = el("button", cls, text);
  b.type = "button";
  b.addEventListener("click", run);
  return b;
}

async function subscription() {
  const reg = await navigator.serviceWorker.getRegistration();
  return reg ? reg.pushManager.getSubscription() : null;
}

async function subscribe() {
  // Safari izin penceresini yalnızca doğrudan dokunuşla açar, bu yüzden ilk iş izindir.
  if (await Notification.requestPermission() !== "granted") return pushPanel();
  try {
    await navigator.serviceWorker.register("sw.js");
    const reg = await navigator.serviceWorker.ready;
    const key = Uint8Array.from(atob(PUSH_KEY.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0));
    await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
    pushPanel();
  } catch (e) {
    pushPanel("Bildirim kaydı açılamadı (" + e.name + "). İnternet bağlantınızı kontrol edip yeniden deneyin.");
  }
}

async function pushPanel(error) {
  const actions = el("div", "actions"), out = [el("h2", "", "Bildirimler")];
  const sub = canPush ? await subscription() : null;
  if (error) out.push(el("p", "", error));
  if (!canPush) {
    out.push(el("p", "", "iPad ve iPhone'da bildirimler yalnızca ana ekrana eklenen sayfada çalışır (iOS veya iPadOS 16.4 ve üstü)."),
      el("p", "", "Safari'de Paylaş düğmesine, sonra Ana Ekrana Ekle'ye dokunun. Sayfayı ana ekrandaki simgeden açıp yeniden buraya gelin."));
  } else if (Notification.permission === "denied") {
    out.push(el("p", "", "Bildirimlere izin verilmemiş. Cihazın Ayarlar → Bildirimler bölümünde Piyasa Günlüğü için izni açıp yeniden deneyin."));
  } else if (!sub) {
    out.push(el("p", "", "Her sabah 08.30 civarında günün üç başlığı, gün içinde en fazla üç önemli gelişme ve TÜFE, büyüme, istihdam gibi önemli veriler açıklanınca sonuçları gelir. 23.00 ile 07.00 arası sessizdir."));
    actions.append(button("Bildirimleri aç", "go", subscribe));
  } else {
    const steps = el("ol"), first = el("li"), second = el("li"), name = el("code", "", SECRET_NAME);
    first.append("Kodu kopyalayın ve ", link(SECRETS, "GitHub'daki gizli ayar sayfasını"), " açın.");
    second.append("Name kutusuna ", name, " yazın, Secret kutusuna kodu yapıştırın ve Add secret'a dokunun.");
    steps.append(first, second, el("li", "", "Bir saat içinde \"Bildirimler açıldı\" bildirimi gelir. Geldiyse kurulum tamamdır."));
    const code = el("code", "code");
    code.textContent = sub.endpoint;
    const copy = button("Kodu kopyala", "go", async () => {
      try { await navigator.clipboard.writeText(sub.endpoint); copy.textContent = "Kopyalandı"; remember(sub.endpoint); }
      catch (e) { getSelection().selectAllChildren(code); copy.textContent = "Seçildi, elle kopyalayın"; }
    });
    actions.append(copy, button("Bu cihazda kapat", "translate", async () => { await sub.unsubscribe(); remember(""); pushPanel(); }));
    let saved = "";
    try { saved = localStorage.getItem("bildirim") || ""; } catch (e) { /* saklama kapalı */ }
    out.push(el("p", "", saved === sub.endpoint ? "Bu cihazda bildirimler açık. Kodu GitHub'a eklediyseniz yapacak başka bir şey yok."
      : "Bu cihaz bildirim almaya hazır. Kodu GitHub'a bir kez eklemeniz gerekiyor:"), steps, code);
  }
  $("push").replaceChildren(...out, ...(actions.childNodes.length ? [actions] : []));
}

function togglePush(open) {
  $("push").hidden = !open;
  $("bell").setAttribute("aria-expanded", open);
}

// Cihaz kaydı kendiliğinden değiştiyse GitHub'daki kod eskimiştir; kullanıcı uyarılır.
async function checkPush() {
  let saved = "";
  try { saved = localStorage.getItem("bildirim") || ""; } catch (e) { /* saklama kapalı */ }
  if (!saved || !canPush) return;
  const sub = await subscription();
  if (sub && sub.endpoint === saved) return;
  await pushPanel("Bildirim kaydı yenilenmiş, bu cihaza bildirim gelmiyor olabilir. Aşağıdaki adımı yeniden yapın.");
  togglePush(true);
}

function openWanted() {
  if (!wanted || !window.NEWS) return;
  if (wanted in BOARDS) { // veri bildirimi
    state.tab = wanted;
    wanted = "";
    show();
    scrollTo(0, 0);
    return;
  }
  for (const [tab, items] of Object.entries(window.NEWS.news)) {
    const n = items.find(x => x.link === wanted || x.others.some(o => o.link === wanted));
    if (!n) continue;
    wanted = "";
    state.tab = tab;
    state.all[tab] = true;
    state.selected[tab] = n.link;
    markRead(n.link);
    show();
    rows.get(n.link).btn.scrollIntoView({ block: "start" });
    return;
  }
}

$("bell").hidden = !/^https?:$/.test(location.protocol); // dosyadan açılan önizlemede bildirim olmaz
$("bell").addEventListener("click", async () => {
  if (!$("push").hidden) return togglePush(false);
  await pushPanel();
  togglePush(true);
});
if (canPush) navigator.serviceWorker.addEventListener("message", e => { wanted = (e.data && e.data.haber) || ""; openWanted(); });
if (/^#haber=/.test(location.hash)) {
  try { wanted = decodeURIComponent(location.hash.slice(7)); } catch (e) { /* bozuk bağlantı */ }
  history.replaceState(null, "", location.pathname);
}
checkPush().catch(() => {});

tabs.forEach(b => b.addEventListener("click", () => {
  state.tab = b.dataset.tab === "haber" ? state.section : b.dataset.tab;
  if (SECTIONS.includes(state.tab)) try { localStorage.setItem("bolum", state.tab); } catch (e) { /* saklama kapalı */ }
  show();
  scrollTo(0, 0);
}));
$("reload").addEventListener("click", () => load(true));
document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
wide.addEventListener("change", () => { if (window.NEWS && !(state.tab in BOARDS)) showStory(); }); // iPad döndürülünce
if (window.NEWS) render(); // önizleme dosyasında veri sayfanın içindedir
else load();
