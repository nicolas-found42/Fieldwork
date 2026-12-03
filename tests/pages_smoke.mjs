// Build the demo first. PLAYWRIGHT_MODULE may point to an existing local install.
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { readFile, mkdir } from "node:fs/promises";
import { extname, resolve, relative, join } from "node:path";
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");

const root = resolve(".pages");
const artifactDir = process.argv[2];
const types = { ".js":"text/javascript", ".mjs":"text/javascript", ".html":"text/html", ".css":"text/css", ".wasm":"application/wasm", ".json":"application/json", ".svg":"image/svg+xml" };
const server = createServer(async (request, response) => {
  const path = new URL(request.url, "http://localhost").pathname;
  const file = resolve(root, "." + path + (path.endsWith("/") ? "index.html" : ""));
  if (relative(root, file).startsWith("..")) { response.writeHead(403).end(); return; }
  try {
    const contents = await readFile(file);
    response.writeHead(200, { "Content-Type": types[extname(file)] || "application/octet-stream" });
    response.end(contents);
  } catch { response.writeHead(404).end(); }
});
await new Promise(r => server.listen(0,"127.0.0.1",r));
let browser;
try {
  browser = await chromium.launch({headless:true, executablePath:process.env.CHROME_BIN});
  const context = await browser.newContext({ viewport:{width:1440,height:900} });
  const page = await context.newPage();
  const errors = [], external = [];
  const base = "http://127.0.0.1:" + server.address().port + "/gtm-agent-demo/";
  context.on("request", req => {
    if (!req.url().startsWith(base) && /^https?:/.test(req.url())) external.push(req.url());
  });
  page.on("pageerror", err => errors.push(String(err)));
  page.on("console", message => {
    if (message.type() === "error" || message.type() === "warning") console.error("browser",message.text());
  });
  await page.goto(base);
  try {
    await page.evaluate(() => Promise.race([
      import("./browser-client.js").then(module => module.exchange(null)),
      new Promise((_, reject) => setTimeout(() => reject(Error(document.body.innerText)), 45000))
    ]));
  } catch (error) {
    console.error(await page.locator("body").innerText());
    throw error;
  }
  await page.getByRole("button",{name:"Start session",exact:true}).waitFor({timeout:90000});
  await page.waitForFunction(() => !!navigator.serviceWorker.controller);
  const exchange = cmd => page.evaluate(async (args) =>
    (await import("./browser-client.js")).exchange(args),cmd);
  await page.getByRole("button",{name:"Start session",exact:true}).click();
  await page.waitForFunction(() => document.body.innerText.includes("End session"));
  await context.setOffline(true);
  await page.reload();
  await page.getByRole("button",{name:"End session",exact:true}).waitFor({timeout:90000});
  await exchange({action:"request",account:"fenwick",prompt:"Create a sales deck for the partner meeting."});
  let state, deck;
  for (let attempt=0;attempt<150;attempt++) {
    state=await exchange(null);
    deck=state.jobs.find(j=>j.kind==="deck");
    if (deck && ["ready","blocked"].includes(deck.stage)) break;
    await new Promise(r => setTimeout(r,200));
  }
  assert.equal(deck?.stage,"ready", JSON.stringify(deck?.issue ?? state?.events?.[0]));
  assert.ok(deck.pack?.length);
  assert.equal(state.outbox.length,0);
  await page.reload();
  await page.getByRole("button", {name:deck.title,exact:true}).first().waitFor();
  // Activate two controls in the same frame, before the browser dispatches a queued hashchange.
  await page.evaluate(id => {
    document.querySelector('nav a[href="#queue"]').click();
    const trigger = [...document.querySelectorAll('button[data-action="detail"]')].find(el => el.dataset.id === id);
    trigger.focus();
    trigger.click();
  }, deck.id);
  await page.getByRole("heading",{name:"Review queue",exact:true}).waitFor();
  await page.keyboard.press("Tab");
  assert.ok(await page.evaluate(() => document.querySelector("dialog").contains(document.activeElement)),
    "Review should retain focus when opened during navigation");
  await page.keyboard.press("Escape");
  assert.equal(await page.evaluate(() => document.activeElement?.dataset.id),deck.id);
  await page.getByRole("button",{name:deck.title,exact:true}).first().click();
  const pendingDownload = page.waitForEvent("download");
  await page.locator('[data-action="export"][data-format="pptx"]').click();
  const download = await pendingDownload;
  assert.ok(download.suggestedFilename().endsWith(".pptx"));
  const zip = await readFile(await download.path());
  assert.equal(zip.readUInt32LE(0), 0x04034b50);
  assert.ok(zip.includes(Buffer.from("ppt/notesSlides/notesSlide")));
  if (artifactDir) {
    await mkdir(artifactDir,{recursive:true});
    await page.screenshot({path:join(artifactDir,"pages-offline-deck.png")});
  }
  await page.reload();
  const restored=await exchange(null);
  assert.ok(restored.jobs.some(j=>j.id===deck.id && j.stage==="ready"));
  assert.deepEqual(external,[]);
  assert.deepEqual(errors,[]);
  console.log("Headless Pages: offline reload, persistent session, new verified sales deck, linked sources, review UI, downloadable PowerPoint with notes, repeat reload, zero external requests and page errors.");
} finally {
  if(browser) await browser.close();
  server.close();
}
