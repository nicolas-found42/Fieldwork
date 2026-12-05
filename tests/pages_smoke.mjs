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
  const base = "http://127.0.0.1:" + server.address().port + "/fieldwork/";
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
  const nav = page.getByRole("navigation",{name:"Main navigation"});
  const account = page.locator("#account");
  const exchange = cmd => page.evaluate(async (args) =>
    (await import("./browser-client.js")).exchange(args),cmd);
  await page.getByRole("heading",{name:"Home",exact:true}).waitFor({timeout:90000});
  assert.equal(await account.count(),0);
  assert.equal((await exchange(null)).session,null);
  await nav.getByRole("link",{name:"Connections",exact:true}).click();
  await page.getByRole("heading",{name:"Connections",exact:true}).waitFor();
  await nav.getByRole("link",{name:"Vault",exact:true}).click();
  assert.equal(await page.locator("#source-scope").inputValue(),"all");
  assert.ok(await page.locator("#hits button[data-action=source]").count() > 0);
  await nav.getByRole("link",{name:"Review queue",exact:true}).click();
  await nav.getByRole("link",{name:"Activity",exact:true}).click();
  await page.getByRole("heading",{name:"Activity",exact:true}).waitFor();
  await nav.getByRole("link",{name:"Home",exact:true}).click();
  if (artifactDir) {
    await mkdir(artifactDir,{recursive:true});
    await page.screenshot({path:join(artifactDir,"fieldwork-home.png")});
    await page.setViewportSize({width:390,height:844});
    await page.screenshot({path:join(artifactDir,"fieldwork-home-mobile.png")});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.setViewportSize({width:1440,height:900});
  }
  await page.getByRole("link",{name:"Open gtm-agent",exact:true}).click();
  await account.selectOption("fenwick");
  await page.getByRole("button",{name:"Start session",exact:true}).click();
  await page.getByRole("button",{name:"End session",exact:true}).waitFor();
  let state = await exchange(null);
  const session = state.session;
  const otherAccount = Object.keys(state.accounts).find(id => id !== "fenwick");
  await nav.getByRole("link",{name:"Vault",exact:true}).click();
  await page.locator("#simulate-account").selectOption(otherAccount);
  await nav.getByRole("link",{name:"Home",exact:true}).click();
  await page.getByRole("link",{name:"Resume session",exact:true}).click();
  assert.equal(await account.inputValue(),"fenwick");
  await page.waitForFunction(() => !!navigator.serviceWorker.controller);
  const goOffline = page.getByRole("button",{name:"Go offline",exact:true});
  if (await goOffline.isVisible()) await goOffline.click();
  await page.getByRole("button",{name:"Reconnect & sync",exact:true}).waitFor();
  await page.waitForFunction(() => document.querySelector("#sync-status").textContent === "Offline");
  await context.setOffline(true);
  await page.goto(base + "#desk");
  assert.equal(await nav.getByRole("link",{name:"gtm-agent",exact:true}).getAttribute("aria-current"),"page");
  await page.reload();
  await page.getByRole("button",{name:"End session",exact:true}).waitFor({timeout:90000});
  assert.equal(await account.inputValue(),"fenwick");
  assert.equal((await exchange(null)).session,session);
  await page.locator("#composer").fill("Create a sales deck for the partner meeting.");
  await page.getByRole("button",{name:"Run request",exact:true}).click();
  let deck;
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
  const dialog = page.getByRole("dialog");
  const citation = dialog.locator('button[data-action="source"][data-return-job]').filter({visible:true}).first();
  if (!(await citation.isVisible())) await dialog.locator('[data-action="jump-evidence"]').click();
  await citation.click();
  await page.getByRole("button",{name:"Back to draft",exact:true}).click();
  await page.locator('dialog [data-action="approve"]').waitFor();
  assert.equal(await page.locator('dialog [data-action="approve"]').isEnabled(),false);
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
  if (artifactDir) {
    await nav.getByRole("link",{name:"gtm-agent",exact:true}).click();
    await page.screenshot({path:join(artifactDir,"fieldwork-gtm-agent.png"), fullPage:true});
  }
  await nav.getByRole("link",{name:"Vault",exact:true}).click();
  await page.locator("#simulate-account").selectOption("fenwick");
  await page.getByRole("button",{name:"Stage reply",exact:true}).click();
  await page.getByRole("button",{name:"Update staged",exact:true}).waitFor();
  await nav.getByRole("link",{name:"gtm-agent",exact:true}).click();
  assert.equal(await account.inputValue(),"fenwick");
  assert.equal((await exchange(null)).session,session);
  await account.focus();
  await context.setOffline(false);
  await page.getByRole("button", {name:"Go offline",exact:true}).waitFor();
  await page.waitForFunction(() => document.querySelector("#sync-status").textContent === "Simulated connection");
  assert.equal(new URL(page.url()).hash, "#gtm-agent");
  assert.ok(await account.evaluate(el => el === document.activeElement), "reconnection preserves working focus");
  await nav.getByRole("link",{name:"Review queue",exact:true}).click();
  await page.getByRole("button",{name:deck.title,exact:true}).first().click();
  await page.getByText("Sources changed",{exact:true}).first().waitFor();
  assert.equal(await page.locator('dialog [data-action="approve"]').isEnabled(),false);
  assert.equal((await exchange(null)).outbox.length,0);
  assert.deepEqual(external,[]);
  assert.deepEqual(errors,[]);
  console.log("Headless Pages: Home and shared tools, saved session through the legacy URL, offline deck and citations, PowerPoint download, and source-change approval gate on reconnect.");
} finally {
  if(browser) await browser.close();
  server.close();
}
