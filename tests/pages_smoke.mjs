// Build the documentation first with pages/build_docs.py.
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { readFile, readdir } from "node:fs/promises";
import { extname, relative, resolve, sep } from "node:path";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const root = resolve(".pages/fieldwork");
const prefix = "/Fieldwork/";
const types = {
  ".html": "text/html", ".js": "text/javascript", ".css": "text/css",
  ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png",
};
const errorPage = await readFile(resolve(root, "404.html"));
const oldPage = "<!doctype html><title>Old workspace</title><h1>Old cached workspace</h1>";
const oldWorker = [
  'const scope = self.registration.scope;',
  'const cache = "fieldwork-demo:" + scope + ":old-version";',
  'self.addEventListener("install", event => event.waitUntil((async () => {',
  '  const store = await caches.open(cache);',
  '  await store.add(scope);',
  '  await self.skipWaiting();',
  '})()));',
  'self.addEventListener("activate", event => event.waitUntil(self.clients.claim()));',
  'self.addEventListener("fetch", event => {',
  '  if (event.request.url === scope) {',
  '    event.respondWith(caches.open(cache).then(store => store.match(scope)));',
  '  }',
  '});',
].join("\n");
let previousRelease = false;
const server = createServer(async (request, response) => {
  const path = new URL(request.url, "http://localhost").pathname;
  if (!path.startsWith(prefix)) return response.writeHead(404).end();
  if (previousRelease && path === prefix) {
    return response.writeHead(200, { "Content-Type": "text/html" }).end(oldPage);
  }
  if (previousRelease && path === prefix + "offline.js") {
    return response.writeHead(200, { "Content-Type": "text/javascript" }).end(oldWorker);
  }
  const file = resolve(root, decodeURIComponent(path.slice(prefix.length)) + (path.endsWith("/") ? "index.html" : ""));
  if (relative(root, file).startsWith(".." + sep)) return response.writeHead(404).end();
  try {
    const contents = await readFile(file);
    response.writeHead(200, { "Content-Type": types[extname(file)] || "application/octet-stream" }).end(contents);
  } catch {
    response.writeHead(404, { "Content-Type": "text/html" }).end(errorPage);
  }
});
await new Promise(resolveListen => server.listen(0, "127.0.0.1", resolveListen));
const base = "http://127.0.0.1:" + server.address().port + prefix;
let browser;
try {
  assert.deepEqual((await readdir(root)).sort(), [".nojekyll", "404.html", "docs", "index.html", "offline.js"]);
  browser = await chromium.launch({ headless: true });
  const page = await browser.newPage();
  await page.goto(base + "#gtm-agent");
  await page.waitForURL(base + "docs/");
  await page.getByRole("heading", { name: "Fieldwork documentation" }).waitFor();
  await page.getByRole("link", { name: "Start on a laptop" }).click();
  await page.getByRole("heading", { name: "Open Fieldwork on your laptop" }).waitFor();
  const search = page.getByRole("searchbox", { name: "Search the manual" });
  await search.fill("Connect your sources");
  await page.locator("#results").getByRole("link", { name: /Connect your sources/ }).click();
  await page.getByRole("heading", { name: "Connect your sources" }).waitFor();
  assert.equal(await page.evaluate(async () => (await navigator.serviceWorker.getRegistrations()).length), 0);

  for (const oldPath of ["app.js", "startup.js", "browser-client.js", "desk-worker.js",
    "desk.zip", "offline-page.html", "runtime/pyodide.mjs"]) {
    const response = await page.request.get(base + oldPath);
    assert.equal(response.status(), 404, oldPath);
  }
  const missing = await page.goto(base + "missing/folder");
  assert.equal(missing.status(), 404);
  await page.getByRole("link", { name: "Open the Fieldwork manual" }).click();
  await page.waitForURL(base + "docs/");

  previousRelease = true;
  const returning = await browser.newPage();
  await returning.goto(base);
  await returning.evaluate(async () => {
    await caches.open("unrelated-site");
    await navigator.serviceWorker.register("./offline.js");
    await navigator.serviceWorker.ready;
  });
  await returning.waitForFunction(() => !!navigator.serviceWorker.controller);
  previousRelease = false;
  await returning.evaluate(async () => {
    const registration = await navigator.serviceWorker.getRegistration();
    void registration.update();
  });
  await returning.waitForURL(base + "docs/");
  await returning.getByRole("heading", { name: "Fieldwork documentation" }).waitFor();
  assert.deepEqual(await returning.evaluate(() => caches.keys()), ["unrelated-site"]);
  assert.equal(await returning.evaluate(async () => (await navigator.serviceWorker.getRegistrations()).length), 0);
  console.log("Pages manual, search, retired asset URLs, 404, and returning browser migration passed.");
} finally {
  await browser?.close();
  server.close();
}
