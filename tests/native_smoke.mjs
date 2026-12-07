// Execute the compiled shell's menu and hotkey bridge in a headless browser.
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const bundleArg = process.argv[2];
assert.ok(bundleArg, "Usage: node tests/native_smoke.mjs Fieldwork.app [screenshots]");
const bundle = resolve(bundleArg);
const screenshots = process.argv[3];
const bin = join(bundle, "Contents/MacOS/Fieldwork");
const resources = join(bundle, "Contents/Resources");
const bundleInfo = join(bundle, "Contents/Info.plist");
const plist = (key) => execFileSync("plutil", ["-extract", key, "raw", bundleInfo], {
  encoding: "utf8", stdio: ["ignore", "pipe", "ignore"],
}).trim();

function serviceURL(child) {
  return new Promise((resolve, reject) => {
    const lines = createInterface({ input: child.stdout });
    const timeout = setTimeout(() => reject(Error("Bundled service startup timed out")), 20000);
    const finish = () => {
      clearTimeout(timeout);
      lines.close();
    };
    child.once("error", (error) => { finish(); reject(error); });
    child.once("exit", (code) => { finish(); reject(Error(`Bundled service exited with ${code}`)); });
    lines.on("line", (line) => {
      const ready = line.match(/^Fieldwork is ready at http:\/\/127\.0\.0\.1:(\d+)\/$/);
      if (!ready) return;
      finish();
      resolve(`http://localhost:${ready[1]}/`);
    });
  });
}

async function holdAction(page, action, transform) {
  const url = "**/api/action?*";
  let release;
  let start;
  const released = new Promise(resolve => { release = resolve; });
  const started = new Promise(resolve => { start = resolve; });
  const matches = request => request.url().includes("/api/action")
    && request.postDataJSON()?.action === action;
  const routeAction = async route => {
    if (!matches(route.request())) return route.continue();
    start();
    await released;
    if (!transform) return route.continue();
    if (typeof transform !== "function") return route.fulfill({ json: transform });
    const response = await route.fetch();
    const json = transform(await response.json());
    await route.fulfill({ response, json });
  };
  await page.route(url, routeAction);
  const response = page.waitForResponse(res => matches(res.request()));
  return { started, async finish() {
    release();
    await (await response).finished();
    await page.unroute(url, routeAction);
  } };
}

const scratch = await mkdtemp(join(tmpdir(), "fieldwork-native-smoke-"));
let server;
let browser;
try {
  execFileSync(bin, ["--self-test"], { stdio: "inherit", timeout: 20000 });
  execFileSync(bin, ["--probe-immediate-quit"], {
    env: { ...process.env, FIELDWORK_DATA: join(scratch, "immediate-quit") },
    stdio: "inherit",
    timeout: 25000,
  });
  const [start, end] = JSON.parse(execFileSync(bin, ["--session-commands"], { encoding: "utf8", timeout: 20000 }));
  assert.deepEqual(start.arguments, { active: true });
  assert.deepEqual(end.arguments, { active: false });
  const childEnv = { ...process.env, PYTHONDONTWRITEBYTECODE: "1" };
  const bundledPython = join(bundle, "Contents/MacOS/FieldworkPython");
  let python;
  try {
    python = plist("FieldworkPython");
  } catch {
    assert.equal(plist("FieldworkBundledPython"), "true");
    python = bundledPython;
    childEnv.PYTHONHOME = join(resources, "python");
    delete childEnv.PYTHONPATH;
    childEnv.PYTHONNOUSERSITE = "1";
  }
  try {
    childEnv.FIELDWORK_VOICE_CLI = plist("FieldworkVoiceCLI");
  } catch {
    // Voice is an optional local dependency in a portable bundle.
  }
  const documents = join(scratch, "documents");
  const network = join(scratch, "online");
  const localNote = join(documents, "Harbor inspection.md");
  const inspectionNote = (when) => `---\norg: Harbor Equipment\n---\n# Receiving checklist\n\n`
    + `Harbor Equipment will inspect the first shipment ${when}.\n`;
  await mkdir(documents);
  const workspace = join(scratch,"session");
  await mkdir(workspace);
  await writeFile(localNote,inspectionNote("on Tuesday"));
  await writeFile(join(documents,"Workshop.md"),"---\norg: Ridge Studio\n---\n# Workshop\n\nRidge Studio will send its agenda.\n");
  // Keep the laptop service reachable over loopback and control only its route probe.
  const startTestService = `
import sys
from pathlib import Path
import app
app.network_route_available = Path(sys.argv[2]).is_file
app.serve(Path(sys.argv[1]), 0, "recorded", {"label": "Test workspace"})
`;
  server = spawn(python, ["-c",startTestService,workspace,network],
    { cwd: resources, env: childEnv, stdio: ["ignore", "pipe", "inherit"] });
  const base = await serviceURL(server);
  browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_BIN });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const errors = [];
  const outside = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  await page.route("**/*", (route) => {
    if (new URL(route.request().url()).origin === new URL(base).origin) return route.continue();
    outside.push(route.request().url());
    return route.abort();
  });
  await page.addInitScript(() => {
    window.shellMessages = [];
    window.webkit = {
      messageHandlers: { fieldworkSession: { postMessage: (active) => window.shellMessages.push(active) } },
    };
    window.micRequests = 0;
    window.lateTrackStopped = false;
    navigator.mediaDevices.getUserMedia = () => {
      ++window.micRequests;
      return new Promise((resolve) => {
        window.allowLateMic = () => resolve({
          getTracks: () => [{ stop: () => { window.lateTrackStopped = true; } }],
        });
      });
    };
  });
  const api = async () => {
    const response = await fetch(new URL("/api/state", base));
    assert.equal(response.status, 200);
    return response.json();
  };
  const action = async (name, args) => {
    const response = await fetch(new URL("/api/action",base), {
      method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({action:name,...args}),
    });
    const result = await response.json();
    assert.equal(response.status,200,JSON.stringify(result.error));
    return result;
  };
  const nav = page.getByRole("navigation",{name:"Main navigation"});
  const gotoTab = name => nav.getByRole("link",{name,exact:true}).click();
  const account = page.locator("#account");
  const expression = (command) => `(async (active) => { ${command.script} })(${JSON.stringify(command.arguments.active)})`;
  const invoke = (command) => page.evaluate(expression(command));
  await page.goto(base);
  await page.getByRole("heading", { name: "Your local workspace.", exact: true }).waitFor();
  assert.equal(await account.count(),0);
  const initial = await api();
  assert.equal(initial.session, null);
  assert.deepEqual(initial.accounts,{});
  await gotoTab("Connections");
  await page.getByRole("heading",{name:"Connections",exact:true}).waitFor();
  await gotoTab("Vault");
  assert.equal(await page.locator("#source-scope").inputValue(),"all");
  await gotoTab("Review queue");
  await gotoTab("Activity");
  await gotoTab("Home");

  assert.equal(await invoke(start), "active");
  const firstSession = (await api()).session;
  assert.ok(firstSession);
  await page.getByRole("heading",{name:"Sales & Market",exact:true}).waitFor();
  assert.equal(await invoke(start), "active", "repeat start keeps the same session");
  assert.equal((await api()).session, firstSession);
  if (initial.voice) {
    await page.waitForFunction(() => window.micRequests === 1);
    assert.match(await page.locator("main").innerText(), /Waiting for the microphone/);
  }
  if (screenshots) {
    await mkdir(screenshots, { recursive: true });
    await page.screenshot({ path: join(screenshots, "native-bridge-session-headless.png") });
  }

  assert.equal(await invoke(end), "closed", "session closes while permission is pending");
  assert.equal((await api()).session, null);
  if (initial.voice) {
    await page.evaluate(() => window.allowLateMic());
    await page.waitForFunction(() => window.lateTrackStopped);
  }
  assert.equal(await invoke(end), "closed", "repeat end is safe");

  // Exercise the shutdown race while the session start is still posting.
  const statuses = await page.evaluate(`Promise.all([${expression(start)}, ${expression(end)}])`);
  assert.deepEqual(statuses, ["active", "closed"]);
  assert.equal((await api()).session, null);
  const messages = await page.evaluate(() => window.shellMessages);
  assert.equal(messages[0], false);
  assert.ok(messages.includes(true));
  assert.equal(messages.at(-1), false);
  await action("configure_connection",{source:"Local folders",options:{paths:[documents]}});
  await page.reload();
  await page.locator('#account option').filter({hasText:"Harbor Equipment"}).waitFor({state:"attached"});
  const accounts = (await api()).accounts;
  const harbor = Object.keys(accounts).find(id => accounts[id].org === "Harbor Equipment");
  await account.selectOption(harbor);
  await page.getByRole("button",{name:"Start session",exact:true}).click();
  await page.getByRole("button",{name:"End session",exact:true}).waitFor();
  const savedSession = (await api()).session;
  assert.equal((await api()).session_account,harbor);
  const composer = page.locator("#composer");
  await composer.fill("Keep a copy of the inspection checklist.");
  await page.getByRole("button",{name:"Save as note"}).click();
  await page.locator("#notebook").getByText("Keep a copy of the inspection checklist.").waitFor();
  await composer.fill("Draft an internal brief about the receiving checklist.");
  await gotoTab("Vault");
  assert.equal(await page.locator("#source-scope").inputValue(),"all");
  await page.locator("#hits").getByText("Workshop",{exact:true}).waitFor();
  await gotoTab("Home");
  await page.getByRole("link",{name:"Resume session",exact:true}).click();
  assert.equal(await account.inputValue(),harbor);
  assert.equal(await composer.inputValue(),"Draft an internal brief about the receiving checklist.");
  await page.getByRole("button",{name:"Run request",exact:true}).click();
  const brief = page.locator('#recent-drafts [data-action="detail"]').first();
  await brief.waitFor();
  await page.locator("#recent-drafts").getByText(/^(?:Ready to review|Review findings)$/).waitFor({timeout:45000});
  const ready = (await api()).jobs[0];
  assert.equal(ready.stage,"ready");
  assert.ok(ready.pack.length);
  assert.equal((await api()).online,false);
  for (const route of ["#desk", "#gtm-agent", "#sales"]) {
    await page.goto(base + route);
    await page.reload();
    await page.getByRole("button",{name:"End session",exact:true}).waitFor();
    assert.equal(await nav.locator('[aria-current="page"]').getAttribute("href"), "#sales");
    assert.equal((await api()).session,savedSession);
    assert.equal(await account.inputValue(),harbor);
    await page.locator("#notebook").getByText("Keep a copy of the inspection checklist.").waitFor();
  }
  await gotoTab("Review queue");
  await page.getByRole("button",{name:ready.title,exact:true}).click();
  const dialog = page.getByRole("dialog");
  await dialog.locator('[data-action="jump-evidence"]').click();
  await dialog.locator('#review-evidence [data-action="source"]').first().click();
  await dialog.getByRole("button",{name:"Back to draft",exact:true}).click();
  const approve = dialog.locator('[data-action="approve"]');
  await approve.waitFor();
  assert.equal(await approve.isEnabled(),false);
  await page.keyboard.press("Escape");
  await writeFile(localNote,inspectionNote("on Thursday"));
  await writeFile(network,"");
  await page.getByRole("button",{name:ready.title,exact:true}).click();
  await dialog.getByText("Sources changed",{exact:true}).waitFor({timeout:30000});
  assert.equal(await approve.isEnabled(),false);
  assert.deepEqual((await api()).outbox,[]);
  await page.keyboard.press("Escape");
  await gotoTab("Sales & Market");
  await composer.fill("Draft an internal brief about the receiving checklist.");
  await page.getByRole("button",{name:"Run request",exact:true}).click();
  const freshRow = page.locator("#recent-drafts tbody tr").filter({
    has: page.locator(`[data-action="detail"]:not([data-id="${ready.id}"])`),
  }).first();
  await freshRow.getByText(/^(?:Ready to review|Review findings)$/).waitFor({timeout:45000});
  const fresh = (await api()).jobs[0];
  assert.notEqual(fresh.id,ready.id);
  assert.equal(fresh.stage,"ready");
  await freshRow.locator('[data-action="detail"]').click();
  const ack = dialog.locator("#ack");
  await approve.waitFor();
  if (await ack.isVisible()) await ack.check();
  await approve.click();
  await dialog.locator("#modal-toast").getByText("Approval recorded. Check the delivery log for status.").waitFor();
  await page.keyboard.press("Escape");
  await gotoTab("Activity");
  await page.getByText("Waiting for connection",{exact:true}).first().waitFor({timeout:15000});
  const delivered = (await api()).outbox;
  assert.ok(delivered.some(row => row.job === fresh.id && row.status === "awaiting_connection"));

  await gotoTab("Sales & Market");
  const matchingDraft = current => ({
    ...current, response: { kind: "show", job_id: fresh.id, text: "Matching draft found." },
  });
  const runLookup = async () => {
    await composer.fill("Show my latest draft");
    const lookup = await holdAction(page, "request", matchingDraft);
    await page.getByRole("button", { name: "Run request", exact: true }).click();
    await lookup.started;
    return lookup;
  };
  const staying = await runLookup();
  await staying.finish();
  await dialog.getByRole("heading", { name: fresh.title, exact: true }).waitFor();
  await page.keyboard.press("Escape");
  const lookup = await runLookup();
  await gotoTab("Vault");
  const search = page.getByRole("searchbox", { name: "Search vault" });
  await search.focus();
  await lookup.finish();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  assert.equal(await dialog.isVisible(), false);
  assert.ok(await search.evaluate(el => el === document.activeElement));
  await gotoTab("Sales & Market");
  await page.getByRole("button", { name: "Open draft", exact: true }).waitFor();
  console.log("Held draft lookup opens in place and remains available without interrupting Vault activity");

  await gotoTab("Settings");
  await page.getByRole("checkbox", { name: "Send email on approval", exact: true }).click();
  const setting = await holdAction(page, "settings");
  await dialog.getByRole("button", { name: "Enable send on approval", exact: true }).click();
  await setting.started;
  await dialog.getByRole("button", { name: "Close", exact: true }).click();
  await gotoTab("Sales & Market");
  await page.getByRole("button", { name: "Add account", exact: true }).first().click();
  const accountName = dialog.getByRole("textbox", { name: "Organization name", exact: true });
  await accountName.fill("Preserve this input");
  const heading = await page.locator("main h1").elementHandle();
  await setting.finish();
  await page.waitForFunction(oldHeading => !oldHeading.isConnected, heading);
  assert.equal(await accountName.inputValue(), "Preserve this input");
  assert.ok(await accountName.evaluate(el => el === document.activeElement));
  await page.keyboard.press("Escape");
  console.log("Held settings save preserved the newer Add account dialog, input and focus");

  const stateWithGmail = await api();
  stateWithGmail.online = true;
  stateWithGmail.connections = stateWithGmail.connections.map(connection => connection.key === "gmail"
    ? { ...connection, oauth: true, client_id: "fictional-local-test", status: "setup required" }
    : connection);
  await page.route("**/api/state?view=desktop", route => route.fulfill({ json: stateWithGmail }), { times: 1 });
  await gotoTab("Connections");
  await page.reload();
  const authorize = page.getByRole("button", { name: "Authorize · Gmail", exact: true });
  const authorizeState = { ...stateWithGmail, response: { oauth_url: "https://accounts.google.com/fieldwork-fixture" } };
  const authorization = await holdAction(page, "connect_source", authorizeState);
  await authorize.click();
  await authorization.started;
  await gotoTab("Settings");
  await authorization.finish();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  assert.equal(await dialog.isVisible(), false);
  assert.ok(await page.locator("#main").evaluate(el => el === document.activeElement));
  await gotoTab("Connections");
  const retryAuthorization = await holdAction(page, "connect_source", authorizeState);
  await authorize.click();
  await retryAuthorization.started;
  await retryAuthorization.finish();
  await dialog.getByRole("heading", { name: "Authorize Gmail", exact: true }).waitFor();
  await page.keyboard.press("Escape");
  console.log("Fixture OAuth response respects newer navigation and opens when retried in place");

  assert.deepEqual(errors, []);
  assert.deepEqual(outside, []);
  console.log(`Native bridge, Home and shared navigation, offline draft and citation, persisted session, reconnect source checks, and approval with a waiting delivery passed. Pending microphone cleanup exercised: ${initial.voice}.`);
} finally {
  if (browser) await browser.close();
  if (server && server.exitCode === null && server.signalCode === null) {
    const didExit = once(server, "exit");
    server.kill("SIGTERM");
    const [code, signal] = await didExit;
    assert.equal(signal, null);
    assert.equal(code, 0);
  }
  await rm(scratch, { recursive: true, force: true });
}
