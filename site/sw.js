"use strict";
// Yalnızca bildirim gösterir; sayfayı önbelleğe almaz, bu yüzden eski sayfa kalmaz.
const KEEP = 12 * 3600e3;

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));

// Gelen işaret boştur; metin sitedeki dosyadan okunur ve bu cihazda gösterilmemiş olanlar seçilir.
async function pending() {
  const store = await caches.open("bildirim");
  const hit = await store.match("gorulen");
  const seen = hit ? await hit.json() : [];
  let last = { id: "genel", title: "Piyasa Günlüğü", body: "Yeni haberler var.", link: "" };
  for (let i = 0; i < 5; i++) {
    if (i) await new Promise(r => setTimeout(r, 3000)); // yayın birkaç saniye gecikebilir
    try {
      const r = await fetch("data/bildirim.json?t=" + Date.now(), { cache: "no-store" });
      const list = (await r.json()).list;
      const fresh = list.filter(n => !seen.includes(n.id) && Date.now() - new Date(n.time) < KEEP);
      if (fresh.length) {
        await store.put("gorulen", new Response(JSON.stringify([...fresh.map(n => n.id), ...seen].slice(0, 20))));
        return fresh.reverse();
      }
      last = list[0] || last;
    } catch (e) { /* bağlantı yoksa yeniden dene */ }
  }
  return [last];
}

self.addEventListener("push", e => e.waitUntil((async () => {
  for (const n of await pending()) {
    await self.registration.showNotification(n.title, { body: n.body, tag: n.id, icon: "icon.png", lang: "tr", data: n.link });
  }
})()));

self.addEventListener("notificationclick", e => {
  e.notification.close();
  e.waitUntil((async () => {
    const link = e.notification.data || "";
    const pages = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    if (!pages.length) return self.clients.openWindow("./#haber=" + encodeURIComponent(link));
    pages[0].postMessage({ haber: link });
    return pages[0].focus();
  })());
});
