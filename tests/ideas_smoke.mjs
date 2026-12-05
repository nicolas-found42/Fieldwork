import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const scratch = await mkdtemp(join(tmpdir(), "fieldwork-ideas-"));
const setup = `
import sys
from pathlib import Path
import app
sys.path.insert(0, 'tests')
from test_journal import load
from test_ideas import fixtures
from desk import Desk
class FixtureDesk(Desk):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        load(self, fixtures())
app.Desk = FixtureDesk
app.network_route_available = lambda: False
app.serve(Path(sys.argv[1]), 0, 'recorded', {'label': 'Fictional Ideas workspace'})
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
    bypassCSP: !!process.env.AXE_PATH,
  });
  page.setDefaultTimeout(12000);
  const errors = [];
  page.on("pageerror", error => errors.push(String(error)));
  const button = name => page.getByRole("button", { name, exact: true });
  const field = name => page.getByLabel(name, { exact: true });
  const exact = label => page.getByText(label, { exact: true });
  const command = name => page.getByRole("link", { name, exact: true });
  const scope = name => page.locator("section").filter({
    has: page.getByRole("heading", { name, exact: true }),
  });
  await page.goto(base + "#ideas");
  await command("New idea").click();
  await field("Topic name").fill("Repeating developer setup");
  await field("Problem or question").fill("The same manual setup step repeats across developer environments.");
  await field("Your observations").fill("The checker is a proposal I want to test.");
  for (const [title, connector, role] of [
    ["Repeated developer setup", "Slack", "observation"],
    ["Developer setup review", "Meeting transcripts", "observation"],
    ["Setup checklist", "Google Drive", "constraint"],
    ["Existing setup task", "Asana", "related"],
  ]) {
    await field("Record to add").selectOption({ label: title + " · " + connector });
    await button("Add source").click();
    const material = scope("Selected evidence").locator("details").filter({
      has: page.getByText(title + " · Observation", { exact: true }),
    });
    await material.locator("summary").click();
    await material.getByLabel("Confirm this source is relevant", { exact: true }).check();
    await material.getByLabel("Source relationship", { exact: true }).selectOption(role);
  }
  await button("Save idea").click();
  await page.getByRole("heading", { name: "Repeating developer setup", exact: true }).waitFor();
  assert.ok(await page.getByText(/^Proposed relationship/).count());
  assert.equal(await page.getByText(/^Author-confirmed relationship/).count(), 0);
  await exact("Connect two selected records").click();
  await field("Your relationship description").fill("These records describe the same repeated setup step.");
  await button("Save new association").click();
  await exact("Association choice saved.").waitFor();
  assert.ok(await page.getByText(/^Author-confirmed relationship/).count());
  await button("Suggest starter concepts").click();
  await exact("Starter concepts saved as proposals.").waitFor();
  await exact("Clearer setup checklist").waitFor();
  await exact("Reusable setup package").waitFor();
  await exact("Local preflight checker").click();
  await button("Edit Local preflight checker").click();
  await field("Open questions").fill("Which operating systems must we support?");
  await button("Save concept revision").click();
  await exact("Concept saved.").waitFor();
  await exact("Local preflight checker").click();
  await button("Select Local preflight checker").click();
  await exact("Concept selected for review.").waitFor();
  const selected = scope("Concept alternatives").locator("details.box-row[open]").filter({
    has: page.getByText("Local preflight checker · Selected", { exact: true }),
  }).first();
  await selected.getByText("Original motivating evidence", { exact: true }).click();
  await selected.getByText("The manual setup step is repeated in each environment.", { exact: true }).waitFor();
  await selected.getByText("Update the manual setup checklist.", { exact: true }).waitFor();
  await button("Prepare brief in Review queue").click();
  await exact("Selected concept brief added to Review.").waitFor();
  await button("Open queued concept brief").click();
  const review = page.getByRole("dialog");
  await review.getByRole("heading", { name: "Idea brief · Local preflight checker" }).waitFor();
  await review.getByRole("button", { name: "View 4 evidence sources" }).waitFor();
  await page.keyboard.press("Escape");
  await button("Review local concept export").click();
  await exact("Selected concept reviewed for local export.").waitFor();
  const saving = page.waitForEvent("download");
  await command("Download reviewed concept").click();
  const exported = await readFile(await (await saving).path(), "utf8");
  assert.match(exported, /# Local preflight checker/);
  assert.match(exported, /Which operating systems must we support/);
  assert.match(exported, /I want to test/);
  assert.match(exported, /Related work · Asana/);
  assert.doesNotMatch(exported, /# Reusable setup package/);
  await page.reload();
  await command("Download reviewed concept").waitFor();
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
    await page.screenshot({ path: join(process.argv[2], "ideas-320.png") });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.screenshot({ path: join(process.argv[2], "ideas-1440.png") });
  }
  const state = await (await page.request.get(base + "api/state")).json();
  assert.equal(state.online, false);
  assert.deepEqual(state.accounts, {});
  assert.deepEqual(state.outbox, []);
  assert.deepEqual(errors, []);
  console.log("Ideas verified explicit evidence and association, three alternatives, an edited checker concept with original citations, shared Review and local export, offline reload, 320 px and axe.");
} finally {
  await browser?.close();
  lines.close();
  if (server.exitCode === null) server.kill("SIGTERM");
  await exited;
  await rm(scratch, { recursive: true, force: true });
}
