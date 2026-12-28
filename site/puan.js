"use strict";
/* Kişisel puanlama: puanlar yalnızca bu cihazda saklanır, sıralamayı bu cihazda değiştirir.
   Her puan, haberin kelimelerine ve kaynağına küçük bir ağırlık olarak dağıtılır. */
const Puan = (() => {
  const KEY = "puanlar", MAX = 1000;
  const STOP = new Set(("ve ile bir bu da de için olarak oldu olan son çok daha göre kadar sonra yeni ne var yok dedi en ise ya " +
    "the and for with from after over says said how why what new its his her are was has have this that will not can could " +
    "yüzde dakika ilk iki gün yıl 2025 2026 2027").split(" ").map(w => w.slice(0, 5)));
  let ratings = {}, model = null;
  try { ratings = JSON.parse(localStorage.getItem(KEY) || "{}") || {}; } catch (e) { /* saklama kapalı */ }

  // İlk 5 harf Türkçe ekleri kabaca eler: "faizi", "faizler" -> "faizi", "faizl"; kısa kökler için 4 harf de eklenir.
  function words(n) {
    const text = (n.title + " " + (n.title_tr || "")).toLocaleLowerCase("tr");
    const out = new Set();
    for (const w of text.match(/[\p{L}\p{N}]+/gu) || []) {
      if (w.length > 2 && !STOP.has(w.slice(0, 5))) out.add(w.length > 5 ? w.slice(0, 5) : w).add(w.slice(0, 4));
    }
    return [...out];
  }

  function save() {
    const kept = Object.entries(ratings).sort((a, b) => b[1].t - a[1].t).slice(0, MAX);
    ratings = Object.fromEntries(kept);
    model = null;
    try { localStorage.setItem(KEY, JSON.stringify(ratings)); return true; } catch (e) { return false; }
  }

  function learn() {
    const all = Object.values(ratings);
    // Hep yüksek veya hep düşük puan verilirse orta nokta kişiye göre kayar.
    const mid = (25 + all.reduce((a, r) => a + r.p, 0)) / (5 + all.length);
    const sum = {}, count = {};
    for (const r of all) {
      for (const f of [...r.w, "@" + r.s]) {
        sum[f] = (sum[f] || 0) + (r.p - mid) / 5;
        count[f] = (count[f] || 0) + 1;
      }
    }
    // Az örnekle aceleci karar vermemek için ağırlık sıfıra doğru çekilir.
    const weight = {};
    for (const f in sum) weight[f] = sum[f] / (count[f] + (f[0] === "@" ? 5 : 2));
    return weight;
  }

  // Yedek metni: sürüm ve puanlar. Başlık (b), yedeği insan da okuyabilsin diye yazılır.
  const backup = () => JSON.stringify({ piyasaPuan: 1, puanlar: ratings });

  // Yapıştırılan metin güvenilir sayılmaz: yalnızca beklenen biçimdeki kayıtlar alınır.
  function restore(text) {
    let data;
    try { data = JSON.parse(text); } catch (e) { return null; }
    if (!data || data.piyasaPuan !== 1 || !data.puanlar || typeof data.puanlar !== "object") return null;
    let added = 0;
    for (const [url, r] of Object.entries(data.puanlar)) {
      const ok = /^https?:\/\//.test(url) && r && Number.isInteger(r.p) && r.p >= 0 && r.p <= 10 && typeof r.s === "string" &&
        Array.isArray(r.w) && r.w.every(w => typeof w === "string") && Number.isFinite(r.t);
      if (!ok || (ratings[url] && ratings[url].t >= r.t)) continue; // cihazdaki daha yeniyse korunur
      ratings[url] = { p: r.p, b: String(r.b || "").slice(0, 300), s: r.s.slice(0, 60), w: r.w.slice(0, 80).map(w => w.slice(0, 5)), t: Math.min(r.t, Date.now()) };
      added++;
    }
    return { added, saved: save() };
  }

  // Sıralama puanına eklenecek kişisel katkı; yaklaşık -6 ile +6 arası.
  function boost(n) {
    if (!Object.keys(ratings).length) return 0;
    model = model || learn();
    const hits = words(n).map(w => model[w] || 0).sort((a, b) => Math.abs(b) - Math.abs(a)).slice(0, 4);
    const v = 5 * hits.reduce((a, b) => a + b, 0) / 2 + 3 * (model["@" + n.source] || 0);
    return Math.max(-6, Math.min(6, v));
  }

  return {
    get: n => (ratings[n.link] ? ratings[n.link].p : null),
    set(n, p) {
      if (p === null) delete ratings[n.link];
      else ratings[n.link] = { p, b: n.title_tr || n.title, s: n.source, w: words(n), t: Date.now() };
      return save();
    },
    count: () => Object.keys(ratings).length,
    clear() { ratings = {}; return save(); },
    backup,
    restore,
    boost,
    sort: items => items.map(n => ({ n, v: n.score + boost(n) })).sort((a, b) => b.v - a.v).map(x => x.n),
  };
})();
