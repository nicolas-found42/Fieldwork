// Execute the compiled shell's menu and hotkey bridge in a headless browser.
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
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
const plist = (key) => execFileSync("plutil", ["-extract", key, "raw", bundleInfo], { encoding: "utf8" }).trim();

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
  const python = plist("FieldworkPython");
  const childEnv = { ...process.env, PYTHONDONTWRITEBYTECODE: "1" };
  try {
    childEnv.FIELDWORK_VOICE_CLI = plist("FieldworkVoiceCLI");
  } catch {
    // Voice is an optional local dependency in a portable bundle.
  }
  server = spawn(python, [join(resources, "app.py"), "--port", "0", "--data", join(scratch, "session")],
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
  const expression = (command) => `(async (active) => { ${command.script} })(${JSON.stringify(command.arguments.active)})`;
  const invoke = (command) => page.evaluate(expression(command));
  await page.goto(base);
  await page.getByRole("button", { name: "Start session", exact: true }).waitFor();
  const initial = await api();
  assert.equal(initial.session, null);

  assert.equal(await invoke(start), "active");
  const firstSession = (await api()).session;
  assert.ok(firstSession);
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
  assert.deepEqual(errors, []);
  assert.deepEqual(outside, []);
  console.log(`Native menu/shortcut bridge passed on bundled state API. Pending microphone cleanup exercised: ${initial.voice}.`);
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
