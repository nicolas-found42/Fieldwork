// This URL is kept so browsers with an older registration can retire it.
self.addEventListener("install", event => {
  event.waitUntil(self.skipWaiting());
});

self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    const scope = self.registration.scope;
    const prefix = "fieldwork-demo:" + scope + ":";
    const names = await caches.keys();
    await Promise.all(names.filter(name => name.startsWith(prefix)).map(name => caches.delete(name)));
    await self.clients.claim();
    const windows = await self.clients.matchAll({ type: "window" });
    await self.registration.unregister();
    const root = new URL(scope).pathname;
    for (const client of windows) {
      const path = new URL(client.url).pathname;
      if (path === root || path === root + "index.html") {
        void client.navigate(new URL("docs/", scope)).catch(() => {});
      }
    }
  })());
});
