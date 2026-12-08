/* 只缓存静态界面。联网优先以便更新，离线时使用已存的界面。 */
const CACHE = "medqa-b-v3";
const SHELL = ["/", "/manifest.json", "/icon.png", "/icon-192.png", "/mobile",
  "/assets/experience.css", "/assets/library.js", "/assets/health-hero.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k.startsWith("medqa-b-") && k !== CACHE)
        .map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  // 动态数据永不缓存
  if (!SHELL.includes(url.pathname)) return;
  e.respondWith(
    caches.open(CACHE).then(async (cache) => {
      try {
        const response = await fetch(req);
        if (response.ok) await cache.put(req, response.clone()).catch(() => {});
        return response;
      } catch (_) {
        return (await cache.match(req)) || Response.error();
      }
    })
  );
});
