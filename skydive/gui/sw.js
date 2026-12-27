// Keeps the app's own files so it opens without a connection.
// It never touches /api or /ws: live data and pictures are never stored.
const CACHE = "skydive-shell-3";
const SHELL = [
  "/", "/manifest.json",
  "/css/base.css", "/css/parts.css", "/css/fly.css", "/css/glass.css",
  "/js/main.js", "/js/api.js", "/js/approvals.js", "/js/describe.js", "/js/dom.js",
  "/js/frames.js", "/js/i18n.js", "/js/icons.js", "/js/live.js", "/js/login.js",
  "/js/sheet.js", "/js/stage.js", "/js/steps.js", "/js/store.js", "/js/viewport.js", "/js/voice.js",
  "/js/lang/en.js", "/js/lang/de.js", "/js/lang/hub.de.js",
  "/js/tabs/fly.js", "/js/tabs/screens.js", "/js/tabs/activity.js", "/js/tabs/settings.js",
  "/icons/icon.svg", "/icons/icon-180.png", "/icons/icon-192.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE)
      .then((cache) => cache.addAll(SHELL.map((url) => new Request(url, { cache: "reload" }))))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((names) => Promise.all(names.filter((n) => n !== CACHE).map((n) => caches.delete(n))))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin) return;
  if (!SHELL.includes(url.pathname)) return;
  event.respondWith(networkFirst(event.request, url.pathname));
});

// Newest files first, the saved copy only when the hub does not answer in time.
async function networkFirst(request, path) {
  const cache = await caches.open(CACHE);
  try {
    const fresh = await fetch(request, { signal: AbortSignal.timeout(4000) });
    if (fresh.ok && !fresh.redirected) await cache.put(path, fresh.clone());
    return fresh;
  } catch (error) {
    const saved = await cache.match(path);
    if (saved) return saved;
    throw error;
  }
}
