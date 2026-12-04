// Build replaces these literals with a content-derived version and the complete static file list.
const cachePrefix = `fieldwork-demo:${self.registration.scope}:`;
const cacheName = cachePrefix + "__VERSION__";
const files = __FILES__;
self.addEventListener("install", event => {
  event.waitUntil((async () => {
    const cache = await caches.open(cacheName);
    await cache.addAll(files.map(file => new Request(new URL(file,self.registration.scope), {cache:"reload"})));
    await self.skipWaiting();
  })());
});
self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    for (const name of await caches.keys())
      if (name.startsWith(cachePrefix) && name !== cacheName) await caches.delete(name);
    await self.clients.claim();
  })());
});
self.addEventListener("fetch", event => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || !url.href.startsWith(self.registration.scope)) return;
  event.respondWith((async () => {
    const cache = await caches.open(cacheName);
    const relative = url.pathname.slice(new URL(self.registration.scope).pathname.length);
    const key = new URL(relative || "index.html", self.registration.scope);
    return (await cache.match(key)) || fetch(event.request);
  })());
});
