"use strict";
// Tema seçimi cihazda saklanır. Dünya teması veya dünya simgesi seçilmedikçe kürenin görüntüleri indirilmez.
(() => {
  const root = document.documentElement, $ = id => document.getElementById(id);
  const btn = $("tema"), icon = $("kure"), line = $("gun"), canvas = $("dunya"), header = document.querySelector("header");
  const IST = [41.01, 28.98], clock = t => new Date(t).toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Istanbul" });
  let own = root.dataset.tema === "dunya", globe = false, back = 0; // seçili tema, küre görünümü, dönülecek yer

  function daylight() {
    const { ready, failed } = Dunya.where();
    if (!ready) { line.textContent = failed ? "Dünya bu cihazda açılamadı" : "Dünya yükleniyor…"; return; }
    const now = Date.now(), a = Dunya.altitude(now, ...IST), next = Dunya.nextEdge(now, ...IST), rising = Dunya.altitude(now + 6e4, ...IST) > a;
    const state = a > -0.833 ? "gündüz" : a > -6 ? (rising ? "şafak söküyor" : "hava kararıyor") : "gece";
    line.textContent = "İstanbul'da " + state + " · gün " + (next.rise ? "doğumu " : "batımı ") + clock(next.t);
  }

  function apply() {
    const world = own || globe;
    if (world) root.dataset.tema = "dunya"; else root.removeAttribute("data-tema");
    root.toggleAttribute("data-kure", globe);
    btn.textContent = own ? "Tema: Dünya" : "Tema: Sade";
    btn.setAttribute("aria-pressed", own);
    icon.setAttribute("aria-pressed", globe);
    icon.title = globe ? "Sayfaya dön" : "Dünyayı ve borsaları göster";
    icon.setAttribute("aria-label", icon.title);
    Dunya.full = globe;
    if (!own) Dunya.settle(); // Sade'den açılınca küre doğrudan tam ekran gelir
    if (world) { Dunya.start(canvas); room(); daylight(); } else Dunya.stop();
    dispatchEvent(new Event("resize"));
  }

  btn.addEventListener("click", () => {
    own = !own;
    try { localStorage.setItem("tema", own ? "dunya" : "sade"); } catch (e) { /* saklama kapalı */ }
    apply();
  });

  // Dünya simgesi: sayfa çekilir, yalnızca küre ve borsalar kalır. Aynı düğme veya Esc sayfayı geri getirir; seçili tema değişmez.
  function show(on) {
    if (on) back = scrollY; else Ozet.close();
    globe = on;
    apply();
    scrollTo(0, on ? 0 : back);
  }
  icon.addEventListener("click", () => show(!globe));
  addEventListener("keydown", e => { if (e.key === "Escape" && globe && !Ozet.close()) show(false); });

  // Küre fareyle veya parmakla tutulup çevrilir. Bırakıldıktan 4 saniye sonra kendi dönüşüne devam eder.
  let hand = null;
  header.addEventListener("pointerdown", e => {
    if (hand || e.button || !root.dataset.tema || e.target.closest("button, input, a")) return;
    hand = { id: e.pointerId, x: e.clientX, y: e.clientY, far: 0 };
    header.setPointerCapture(e.pointerId);
    header.classList.add("tutuyor");
    Dunya.grab();
  });
  header.addEventListener("pointermove", e => {
    if (!hand) { header.classList.toggle("ustunde", globe && Boolean(Borsa.at(e.clientX, e.clientY))); return; }
    if (e.pointerId !== hand.id) return;
    hand.far += Math.abs(e.clientX - hand.x) + Math.abs(e.clientY - hand.y);
    Dunya.drag(e.clientX - hand.x, e.clientY - hand.y);
    hand.x = e.clientX; hand.y = e.clientY;
  });
  ["pointerup", "pointercancel", "lostpointercapture"].forEach(n => header.addEventListener(n, e => {
    if (!hand || e.pointerId !== hand.id) return;
    const still = n === "pointerup" && hand.far < 8;
    hand = null;
    header.classList.remove("tutuyor");
    Dunya.release();
    // Sürüklemeden dokunulduysa oradaki borsanın özeti açılır (ozet.js).
    const city = still && globe && Borsa.at(e.clientX, e.clientY);
    if (city) Ozet.open(city);
  }));

  setInterval(() => { if (root.dataset.tema && !document.hidden) daylight(); }, 30e3);
  Dunya.onready = daylight;
  const room = () => { Dunya.hold = header.offsetHeight - 60; };
  addEventListener("resize", room);
  apply();
})();
