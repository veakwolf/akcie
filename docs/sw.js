// Offline support for Akcie Trnava.
// The app and the last downloaded deals are kept in the phone. Online, everything comes from the network
// first (so updates show up right away); without signal, or if the network takes too long, the saved copy is used.
const CACHE = "akcie-v1";
const CORE = ["./", "index.html", "deals.json", "images.json", "manifest.webmanifest", "icon-180.png", "icon-512.png"];
const FONTS = ["fonts.googleapis.com", "fonts.gstatic.com"];
const WAIT_MS = 4000;  // weak signal in a store: after this, show the saved copy

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(CORE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin === location.origin) e.respondWith(networkFirst(req));
  else if (FONTS.includes(url.hostname)) e.respondWith(staleWhileRevalidate(req));
  // Everything else (Supabase, product photos) goes straight to the network.
});

async function networkFirst(req) {
  const cache = await caches.open(CACHE);
  const net = fetch(req).then(res => {
    if (res.ok) cache.put(req.mode === "navigate" ? "./" : req, res.clone());
    return res;
  });
  net.catch(() => {});  // a failed download is handled below; don't log it as unhandled
  try {
    return await Promise.race([net, new Promise((_, reject) => setTimeout(reject, WAIT_MS))]);
  } catch {
    const saved = req.mode === "navigate"
      ? await cache.match("./")
      : await cache.match(req, { ignoreSearch: true });
    return saved || net;  // nothing saved yet: keep waiting for the network
  }
}

async function staleWhileRevalidate(req) {
  const cache = await caches.open(CACHE);
  const saved = await cache.match(req);
  const net = fetch(req).then(res => { if (res.ok || res.type === "opaque") cache.put(req, res.clone()); return res; });
  net.catch(() => {});
  return saved || net;
}
