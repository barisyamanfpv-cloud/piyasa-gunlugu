"use strict";
// Borsalar kürede kendi şehirlerinde durur; küre döndükçe değerleriyle öne gelir, arkaya geçince kaybolur.
// Değerler Piyasalar sayfasındaki tabloyla aynı veriden okunur. Sıra önceliktir: yer kalmazsa sondakinin yalnızca noktası görünür.
const Borsa = (() => {
  const CITIES = [["TR", "Türkiye", 41.1, 29, "XU100.IS"], ["US", "ABD", 40.71, -74.01, "SP500", "NASDAQCOM", "DJIA"], ["DE", "Almanya", 50.11, 8.68, "^GDAXI"], ["GB", "İngiltere", 51.51, -0.1, "^FTSE"], ["JP", "Japonya", 35.68, 139.78, "^N225"],
    ["CN", "Çin", 31.23, 121.47, "000001.SS"], ["HK", "Hong Kong", 22.28, 114.16, "^HSI"], ["IN", "Hindistan", 19.06, 72.86, "^NSEI"], ["FR", "Fransa", 48.87, 2.34, "^FCHI"], ["KR", "Güney Kore", 37.52, 126.93, "^KS11"], ["BR", "Brezilya", -23.55, -46.63, "^BVSP"],
    ["ZA", "Güney Afrika", -26.1, 28.06, "^J203.JO"], ["AU", "Avustralya", -33.86, 151.21, "^AXJO"], ["IT", "İtalya", 45.46, 9.18, "FTSEMIB.MI"], ["ES", "İspanya", 40.42, -3.69, "^IBEX"], ["PL", "Polonya", 52.23, 21.02, "WIG20.WA"], ["MX", "Meksika", 19.43, -99.17, "^MXX"],
    ["TW", "Tayvan", 25.03, 121.56, "^TWII"], ["ID", "Endonezya", -6.22, 106.81, "^JKSE"]];
  // Dolar kuru, Piyasalar sayfasındaki kur tablosundan; ABD'nin parası dolar olduğu için kuru yok.
  const MONEY = { TR: "TRY", DE: "EUR", FR: "EUR", IT: "EUR", ES: "EUR", GB: "GBP", PL: "PLN", ZA: "ZAR", JP: "JPY", CN: "CNY", HK: "HKD", IN: "INR", KR: "KRW", TW: "TWD", ID: "IDR", AU: "AUD", BR: "BRL", MX: "MXN" };
  const header = document.querySelector("header"), box = document.getElementById("borsalar"), panel = document.getElementById("ozet");
  const NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg");
  let chosen = null, retry = 0, list = [], seen = "", walls = [], area = null;

  function build() {
    const rows = new Map((MARKETS.indices || []).flatMap(g => g.rows.map(r => [r.id, r])));
    const fx = MARKETS.fx || {}, money = new Map(["dm", "em", "managed"].flatMap(n => (fx[n] || []).map(r => [r.id, r])));
    seen = MARKETS.updated;
    svg.replaceChildren();
    box.replaceChildren(svg);
    list = CITIES.map(([id, name, lat, lon, ...ids]) => {
      const own = ids.map(i => rows.get(i)).filter(r => r && r.d !== null && r.d !== undefined);
      if (!own.length) return null;
      const line = document.createElementNS(NS, "line"), dot = el("i", own[0].d < 0 ? "down" : "up"), tag = el("div", "tag");
      // Bayrak, ülke adı, endeks, değer, değişim ve dolar kuru; ülkenin öteki endeksleri alt satırlarda hizalı durur.
      const rate = money.get(MONEY[id]);
      tag.append(flag(id), el("strong", "", name), ...own.flatMap(r => [el("span", "ad", r.name.replace(/ \(.*\)| Bileşik/g, "")),
        el("b", "", num(r.last, r.last >= 1000 ? 0 : r.dec)), el("span", r.d < 0 ? "down" : r.d > 0 ? "up" : "", valued(r.d, "%", 2))]));
      if (rate) tag.append(el("span", "cift", rate.pair), el("b", "kur", num(rate.last, rate.dec)));
      svg.append(line);
      svg.after(dot); // noktalar altta kalır, yazının üstüne gelmez
      box.append(tag);
      return { id, name, ids, lat, lon, line, dot, tag, w: tag.offsetWidth, h: tag.offsetHeight, spot: null, ox: 0, oy: 0, shown: false, since: 0 };
    }).filter(Boolean);
    mark();
  }
  const mark = () => list.forEach(c => { c.tag.classList.toggle("secili", c.id === chosen); c.dot.classList.toggle("secili", c.id === chosen); });

  // Başlıktaki yazı ve düğmelerin üstüne etiket gelmez.
  function measure() {
    const h = header.getBoundingClientRect(), top = h.top;
    walls = [...header.querySelectorAll("h1, #date, #status, #tools, #gun"), panel].map(x => x.getBoundingClientRect()).filter(r => r.width).map(r => [r.left - 8, r.top - top - 6, r.right + 8, r.bottom - top + 6]);
    area = [8, 58, h.width - 8, h.height - 8];
    // Yer darsa (iPad dik) kur alt satıra iner, özet penceresi açıkken yalnızca seçilen borsada yazar; ölçü değişince etiketin yeri yeniden aranır.
    const shape = panel.offsetWidth ? "dar tek" : h.width < 1000 ? "dar" : "";
    if (box.className !== shape) { box.className = shape; list.forEach(c => { c.spot = null; c.shown = false; }); }
    list.forEach(c => { c.w = c.tag.offsetWidth; c.h = c.tag.offsetHeight; });
  }

  const SPOTS = [];
  [16, 58, 104, 150, 200].forEach(dx => [0, -28, 28, -56, 56, -84, 84, -112, 112, -140, 140, -168, 168].forEach(dy => { if (dx > 16 || Math.abs(dy) < 30) [1, -1].forEach(side => SPOTS.push([side * dx, dy, dx * .9 + Math.abs(dy)])); }));
  const rect = (c, s) => { const x = s[0] > 0 ? c.x + s[0] : c.x + s[0] - c.w, y = c.y + s[1] - c.h / 2; return [x, y, x + c.w, y + c.h]; };
  // Etiketi noktaya bağlayan çizgiler birbirini kesmesin, başka etiketin üstünden geçmesin.
  const side = (a, b, c) => Math.sign((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]));
  const cross = (a, b) => side(a[0], a[1], b[0]) !== side(a[0], a[1], b[1]) && side(b[0], b[1], a[0]) !== side(b[0], b[1], a[1]);
  const over = (l, r) => [.25, .5, .75, 1].some(k => { const x = l[0][0] + (l[1][0] - l[0][0]) * k, y = l[0][1] + (l[1][1] - l[0][1]) * k; return x > r[0] && x < r[2] && y > r[1] && y < r[3]; });
  const link = (c, s) => [[c.x, c.y], [c.x + s[0], c.y + s[1]]];
  const hit = (a, b, gap) => a[0] < b[2] + gap && a[2] > b[0] - gap && a[1] < b[3] + gap && a[3] > b[1] - gap;

  const inside = r => r[0] > area[0] && r[2] < area[2] && r[1] > area[1] && r[3] < area[3] && !walls.some(w => hit(r, w, 0));

  // Etiketler birlikte yerleşir: her biri sırayla, ötekilerin yerine göre en uygun yeri seçer; birkaç turda oturur.
  function arrange(front) {
    front.forEach(c => { // yakın komşuların ortası: etiket kümenin dışına doğru açılır
      const near = front.filter(o => o !== c && Math.hypot(o.x - c.x, o.y - c.y) < 190);
      c.mx = near.length ? near.reduce((s, o) => s + o.x, 0) / near.length : area[2] / 2;
      c.my = near.length ? near.reduce((s, o) => s + o.y, 0) / near.length : c.y;
      c.pull = near.length;
    });
    const cost = (c, s, others) => {
      const r = rect(c, s), l = link(c, s);
      if (!inside(r)) return 1e6;
      let sum = s[2] + (c.shown && s === c.spot ? -30 : 0);
      if (s[0] * (c.x - c.mx) < 0) sum += c.pull ? 20 + Math.min(60, Math.abs(c.x - c.mx)) : 12;
      if (c.pull && s[1] * (c.y - c.my) < 0) sum += Math.min(30, Math.abs(s[1]) * .5);
      front.forEach(o => { if (o !== c && (hit(r, [o.x - 6, o.y - 6, o.x + 6, o.y + 6], 0) || over(l, [o.x - 6, o.y - 6, o.x + 6, o.y + 6]))) sum += 260; });
      others.forEach(o => {
        if (!o.spot) return;
        const q = rect(o, o.spot), k = link(o, o.spot);
        if (hit(r, q, 3)) sum += 1000;
        if (cross(l, k)) sum += 120;
        if (over(l, q) || over(k, r)) sum += 120;
      });
      return sum;
    };
    const settle = order => { for (let pass = 0; pass < 4; pass++) {
      let moved = false;
      order.forEach((c, i) => {
        const others = order.filter((o, j) => o !== c && o.spot && (pass || j < i || o.shown));
        let best = c.spot, low = c.spot ? cost(c, c.spot, others) : Infinity;
        SPOTS.forEach(s => { const v = cost(c, s, others); if (v < low - .01) { low = v; best = s; } });
        if (best !== c.spot) { c.spot = best; moved = true; }
      });
      if (!moved) break;
    } };
    const total = () => front.reduce((sum, c) => sum + cost(c, c.spot, front.filter(o => o !== c)), 0);
    settle(front);
    // Çizgiler yine de karıştıysa baştan, başka sıralarla dener; belirgin biçimde iyisi varsa ona geçer.
    if (front.length < 3 || performance.now() < retry) return;
    retry = performance.now() + 900;
    let low = total() - 90, keep = front.map(c => c.spot);
    if (low < 45 * front.length - 90) return;
    [(a, b) => a.y - b.y, (a, b) => b.y - a.y, (a, b) => a.x - b.x, (a, b) => b.x - a.x].forEach(by => {
      front.forEach(c => { c.spot = null; });
      settle([...front].sort(by));
      const v = total();
      if (v < low) { low = v; keep = front.map(c => c.spot); }
    });
    front.forEach((c, i) => { c.spot = keep[i]; });
  }

  let turn = 0;
  function frame() {
    if (!window.MARKETS) return;
    if (seen !== MARKETS.updated) { build(); measure(); }
    const now = performance.now();
    list.forEach(c => {
      const p = Dunya.project(c.lat, c.lon);
      c.x = p.x; c.y = p.y; c.z = p.z;
      c.front = p.z > (c.front ? .33 : .37) && p.y > area[1] - 6 && p.y < area[3] - 4 && p.x > area[0] && p.x < area[2];
    });
    // Kenara yakın şehirde yalnızca nokta durur, değeri biraz daha öne gelince yazılır.
    list.forEach(c => { c.near = c.front && c.z > (c.near ? .44 : .48); if (!c.near) { c.shown = false; c.spot = null; } });
    const front = list.filter(c => c.near).sort((a, b) => (b.id === chosen) - (a.id === chosen)); // seçilen borsanın yeri önce ayrılır
    if (turn++ % 10 === 0) arrange(front);
    // Etiket yeni yerine kayarak gider; çakışma o anki yerine göre bakılır.
    front.forEach(c => { if (c.shown && c.spot) { c.ox += (c.spot[0] - c.ox) * .16; c.oy += (c.spot[1] - c.oy) * .16; } });
    front.forEach((c, i) => {
      const r = c.spot && rect(c, c.shown ? [c.ox, c.oy] : c.spot);
      const show = Boolean(r) && inside(r) && !front.slice(0, i).some(o => o.shown && hit(r, rect(o, [o.ox, o.oy]), 0));
      if (show === c.shown || (show && now - c.since < 400)) return; // hemen gizlenir, titremesin diye gecikmeli görünür
      if (show) [c.ox, c.oy] = c.spot;
      c.shown = show;
      c.since = now;
    });
    list.forEach(c => {
      const on = c.near && c.shown;
      c.dot.style.opacity = c.front ? 1 : 0;
      c.tag.style.opacity = on ? 1 : 0;
      c.line.style.opacity = on && (Math.abs(c.ox) > 24 || Math.abs(c.oy) > 18) ? .75 : 0;
      c.dot.style.transform = `translate(${c.x.toFixed(1)}px,${c.y.toFixed(1)}px)`;
      const x = c.ox > 0 ? c.x + c.ox : c.x + c.ox - c.w;
      c.tag.style.transform = `translate(${x.toFixed(1)}px,${(c.y + c.oy - c.h / 2).toFixed(1)}px)`;
      [["x1", c.x], ["y1", c.y], ["x2", c.x + c.ox], ["y2", c.y + c.oy]].forEach(([k, v]) => c.line.setAttribute(k, v.toFixed(1)));
    });
  }

  addEventListener("resize", () => requestAnimationFrame(measure));
  const watch = new ResizeObserver(measure);
  watch.observe(document.getElementById("gun"));
  watch.observe(panel);
  panel.addEventListener("animationend", measure); // pencere kayarak açılır, yeri durunca kesinleşir
  addEventListener("scroll", () => { box.style.opacity = Math.max(0, 1 - scrollY / 50); }, { passive: true });

  measure();
  Dunya.onframe = frame;
  addEventListener("piyasa", Dunya.touch); // küre dururken veri gelirse etiketler yine çizilir
  Dunya.touch();

  // Verilen noktadaki borsa: önce görünen etiketler, sonra yakındaki noktalar (parmak için geniş pay).
  function at(x, y) {
    const top = y - header.getBoundingClientRect().top;
    const tag = list.find(c => { const r = c.near && c.shown && rect(c, [c.ox, c.oy]); return r && x > r[0] - 3 && x < r[2] + 3 && top > r[1] - 4 && top < r[3] + 4; });
    const near = c => Math.hypot(c.x - x, c.y - top), dot = list.filter(c => c.front && near(c) < 18).sort((a, b) => near(a) - near(b))[0];
    return tag || dot || null;
  }
  const select = id => { chosen = id; mark(); measure(); Dunya.touch(); };
  return { at, select };
})();
