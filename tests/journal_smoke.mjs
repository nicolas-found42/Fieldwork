import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const scratch = await mkdtemp(join(tmpdir(), "fieldwork-journal-"));
const setup = `
import sys
from pathlib import Path
import app
sys.path.insert(0, 'tests')
from test_journal import load, records
from desk import Desk
class FixtureDesk(Desk):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        load(self, records())
app.Desk = FixtureDesk
app.network_route_available = lambda: False
app.serve(Path(sys.argv[1]), 0, 'recorded', {'label': 'Fictional Journal workspace'})
`;
const server = spawn(process.env.PYTHON || "python3", ["-c", setup, scratch], { stdio: ["ignore", "pipe", "inherit"] });
const exited = once(server, "exit");
const lines = createInterface({ input: server.stdout });
let browser;
try {
  let base;
  const timeout = setTimeout(() => lines.close(), 15000);
  for await (const line of lines) {
    base = line.match(/^Fieldwork is ready at (http:\/\/127\.0\.0\.1:\d+\/$)/)?.[1];
    if (base) break;
  }
  clearTimeout(timeout);
  assert.ok(base);
  browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({
    viewport: { width: 320, height: 844 }, reducedMotion: "reduce", colorScheme: "dark",
    bypassCSP: !!process.env.AXE_PATH, timezoneId: "America/New_York",
  });
  page.setDefaultTimeout(12000);
  const errors = [];
  page.on("pageerror", error => errors.push(String(error)));
  const button = name => page.getByRole("button", { name, exact: true });
  const field = name => page.getByLabel(name, { exact: true });
  const exact = label => page.getByText(label, { exact: true });
  const text = "I want to clarify ownership before the next handoff.";
  await page.goto(base + "#journal");
  await page.getByRole("link", { name: "New entry", exact: true }).click();
  await field("Entry name").fill("Fictional Saturday reflection");
  await field("Reflection").fill(text);
  await field("Start date").fill("2026-12-05");
  for (const source of ["Google Calendar", "Asana", "Gmail", "Google Drive"]) await field(source).check();
  await button("Load local timeline").click();
  await exact("Local timeline loaded.").waitFor();
  assert.equal(await page.getByText(/Scheduled event · Google Calendar/).count(), 3);
  await exact("Metadata available. Document text unavailable.").waitFor();
  await field("Include Supply review").check();
  await field("Include Supply review").uncheck();
  await field("Include Prepare the handoff check").check();
  await field("Include A handoff exchange").check();
  await page.getByRole("article").filter({
    has: page.getByRole("heading", { name: "A handoff exchange", exact: true }),
  }).getByLabel("Your annotation", { exact: true }).fill("Ask who owns the checklist.");
  await button("Save entry").click();
  await page.getByRole("heading", { name: "Fictional Saturday reflection", exact: true }).waitFor();
  await exact("Private reflection. Chat access is off.").waitFor();
  await button("Suggest themes from included evidence").click();
  await exact("Proposed · Based on A handoff exchange").waitFor();
  assert.equal(await page.getByText(/Accepted labels/).count(), 0);
  await button("Accept theme").click();
  await exact("Accepted labels · Handoff friction").waitFor();
  await button("Refresh included evidence").click();
  await exact("Included evidence refreshed.").waitFor();
  assert.equal(await field("Reflection").inputValue(), text);
  await button("Allow reflection in Chat").click();
  await exact("Saved reflection available in Chat.").waitFor();
  await button("Withdraw Chat access").click();
  await exact("Chat access withdrawn.").waitFor();

  await field("Include selected evidence and your annotations in the export").check();
  await button("Review local export").click();
  await exact("Local export reviewed.").waitFor();
  const saving = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download reviewed entry", exact: true }).click();
  const exported = await readFile(await (await saving).path(), "utf8");
  assert.match(exported, /I want to clarify ownership before the next handoff/);
  assert.match(exported, /The handoff was difficult when the owner was unclear/);
  assert.match(exported, /Ask who owns the checklist/);
  assert.doesNotMatch(exported, /Supply review|Unselected agenda workshop|Unselected coordination meeting/);
  await page.reload();
  await exact("Private reflection. Chat access is off.").waitFor();
  assert.equal(await field("Reflection").inputValue(), text);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 320);
  if (process.env.AXE_PATH) {
    await page.addScriptTag({ path: process.env.AXE_PATH });
    const violations = await page.evaluate(async () => (await axe.run({
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
    })).violations.map(({ id, nodes }) => ({ id, nodes: nodes.map(node => node.target) })));
    assert.deepEqual(violations, []);
  }
  if (process.argv[2]) {
    await mkdir(process.argv[2], { recursive: true });
    await page.screenshot({ path: join(process.argv[2], "journal-320.png") });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.screenshot({ path: join(process.argv[2], "journal-1440.png") });
  }
  const state = await (await page.request.get(base + "api/state")).json();
  assert.equal(state.online, false);
  assert.deepEqual(state.accounts, {});
  assert.deepEqual(state.outbox, []);
  assert.ok(state.records.every(row => !row.body?.includes(text)));
  assert.deepEqual(errors, []);
  console.log("Journal verified offline author text, three scheduled records, metadata-only evidence, explicit omission and theme approval, permission toggles, reviewed export, reload, 320 px and axe.");
} finally {
  await browser?.close();
  lines.close();
  if (server.exitCode === null) server.kill("SIGTERM");
  await exited;
  await rm(scratch, { recursive: true, force: true });
}
