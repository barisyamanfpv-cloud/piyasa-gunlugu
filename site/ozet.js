"use strict";
// Küre görünümünde bir borsaya dokununca açılan özet: endeks, ülkenin son verileri, faiz ve enflasyon grafiği, IMF tahminleri.
// Sayılar Piyasalar, Veriler ve Ülkeler sayfalarıyla aynı veriden okunur (MARKETS).
const Ozet = (() => {
  const EURO = ["DE", "FR", "IT", "ES"], RATE = { TR: "TCMB politika faizi", US: "Fed politika faizi (üst bant)" };
  // Veriler sayfasından özete girenler; enflasyon, büyüme ve politika faizi her ülkede zaten ilk satırlarda.
  const PICK = {
    TR: ["tr_core", "tr_ppi", "tr_funding", "tr_gross", "tr_net", "tr_net_x", "tr_dth", "tr_flow", "tr_ca_12", "tr_budget_12", "tr_ip", "tr_jobless"],
    US: ["us_core", "us_pce", "us_nfp", "us_jobless", "us_claims", "us_retail", "us_ip"],
    XM: ["ea_core", "ea_gdp_q", "ea_ip", "ea_jobless"],
  };
  const IMF = [["growth", "Büyüme"], ["jobless", "İşsizlik"], ["ca", "Cari denge / GSYH"], ["budget", "Bütçe dengesi / GSYH"], ["debt", "Kamu borcu / GSYH"], ["income", "Kişi başı gelir"]];
  const box = document.getElementById("ozet");
  let city = null;

  // rows: [ad, hücre, hücre, …]; hücre yazı ya da hazır td olabilir.
  function sheet(title, heads, rows, cls) {
    const t = el("table", cls || ""), head = el("tr"), thead = el("thead"), body = el("tbody");
    t.append(el("caption", "", title));
    heads.forEach(h => { const th = el("th", "", h); th.scope = "col"; head.append(th); });
    thead.append(head);
    rows.forEach(([name, ...cells]) => {
      const tr = el("tr"), th = el("th");
      th.scope = "row";
      th.append(name);
      tr.append(th, ...cells.map((c, i) => typeof c === "string" ? el("td", i ? "n" : "n strong", c) : c));
      body.append(tr);
    });
    t.append(thead, body);
    return t;
  }

  const known = v => v !== null && v !== undefined;
  const month = (freq, date) => periodName(freq, date), changed = date => "değişti " + when(date, { day: "numeric", month: "short", year: "2-digit" });
  const line = i => [label(i.name, unitNote(i)), valued(i.last, i.unit, i.dec), valued(i.prev, i.unit, i.dec), i.kind === "step" ? changed(i.date) : month(i.freq, i.date)];

  function economy(c) {
    const rows = [], pct = (v, dec = 1) => valued(v, "%", dec), before = c.cpi && c.cpi.v ? c.cpi.v[c.cpi.v.length - 2] : null;
    if (c.cpi) rows.push([label("Enflasyon, yıllık"), pct(c.cpi.last), pct(before), month("ay", c.cpi.date)]);
    if (c.rate) rows.push([label(RATE[c.id] || (EURO.includes(c.id) ? "ECB mevduat faizi" : "Politika faizi")), pct(c.rate.last, 2), pct(c.rate.prev, 2), changed(c.rate.date)]);
    if (known(c.real)) rows.push([label("Reel faiz", "politika faizi eksi enflasyon"), pct(c.real), "", ""]);
    if (c.gdp) rows.push([label("Büyüme, yıllık"), pct(c.gdp.last), pct(c.gdp.prev), month("çeyrek", c.gdp.date)]);
    return rows;
  }

  function forecast(c, year) {
    const next = String(Number(year) + 1), show = (v, id) => !known(v) ? "–" : id === "income" ? num(v, 0) + " $" : valued(v, "%", 1);
    return IMF.filter(([id]) => c[id] && known(c[id][year])).map(([id, name]) => [label(name), show(c[id][year], id), show(c[id][next], id)]);
  }

  function draw() {
    const m = window.MARKETS, year = String(new Date(m.updated).getUTCFullYear());
    const c = ((m.world || {}).countries || []).find(x => x.id === city.id), items = new Map(m.macro.flatMap(g => g.items.map(i => [i.id, i])));
    const all = new Map((m.indices || []).flatMap(g => g.rows.map(r => [r.id, r]))), own = city.ids.map(i => all.get(i)).filter(Boolean);
    const picked = id => (PICK[id] || []).map(i => items.get(i)).filter(Boolean).map(line);
    const head = el("div", "bas"), title = el("h2", "", city.name), body = el("div", "govde");
    title.prepend(flag(city.id));
    head.append(title, button("Kapat", "kapa", () => close()));
    const moves = r => ["d", "w", "m", "y"].map(k => delta(r[k], 2, false, "%"));
    if (own.length) body.append(sheet("Borsa", ["Endeks", "Son", "Gün", "Hafta", "Ay", "Yıl"], own.map(r => [label(r.name.replace(/ \(.*\)/, ""), stamp(r, "long")), num(r.last, r.last >= 1000 ? 0 : r.dec), ...moves(r)]), "borsa"));
    if (c) {
      const rows = [...economy(c), ...(EURO.includes(c.id) ? [] : picked(c.id))], ahead = forecast(c, year);
      if (rows.length) body.append(sheet("Ekonomi", ["Gösterge", "Son", "Önceki", "Dönem"], rows));
      if (EURO.includes(c.id)) body.append(sheet("Euro Bölgesi", ["Gösterge", "Son", "Önceki", "Dönem"], picked("XM")));
      if (c.cpi || c.rate) body.append(el("h3", "", "Enflasyon ve politika faizi, 10 yıl"), countryChart(c));
      if (!c.cpi && !c.rate) body.append(el("p", "about", "Son enflasyon, politika faizi ve büyüme verileri kullandığımız kaynaklarda (BIS, OECD) yer almıyor."));
      if (ahead.length) body.append(sheet("IMF tahminleri", ["Gösterge", year, String(Number(year) + 1)], ahead, "imf"));
    }
    if (!c) body.append(el("p", "about", "Bu ülkenin ekonomi verileri şu anda alınamadı."));
    const kept = box.querySelector(".govde") ? box.querySelector(".govde").scrollTop : 0;
    box.replaceChildren(head, body);
    body.scrollTop = kept;
  }

  // Pencere yatayda solda, dikeyde altta durur; küre kalan boşluğa kayar.
  function room() {
    if (!city) return;
    const r = box.getBoundingClientRect(), side = r.width < innerWidth * .6;
    Dunya.room(side ? r.right : 0, side ? 0 : innerHeight - r.top);
  }

  function open(c) {
    const other = !city || city.id !== c.id;
    city = c;
    if (other) box.replaceChildren();
    draw();
    box.setAttribute("aria-label", c.name + " özeti");
    box.hidden = false;
    Borsa.select(c.id);
    room();
    Dunya.focus(c.lat, c.lon);
    box.focus({ preventScroll: true });
  }

  function close() {
    if (!city) return false;
    city = null;
    box.hidden = true;
    Borsa.select(null);
    Dunya.room(0, 0);
    Dunya.unfocus();
    return true;
  }

  addEventListener("resize", room);
  addEventListener("piyasa", () => { if (city && window.MARKETS) draw(); });
  return { open, close };
})();
