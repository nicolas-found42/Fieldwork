import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const scratch = await mkdtemp(join(tmpdir(), "fieldwork-collaborators-"));
const setup = `
import sys
from pathlib import Path
import app
sys.path.insert(0, 'tests')
from test_journal import load
from test_collaborators import fixtures
from desk import Desk
class FixtureDesk(Desk):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        load(self, fixtures())
app.Desk = FixtureDesk
app.network_route_available = lambda: False
app.serve(Path(sys.argv[1]), 0, 'recorded', {'label': 'Fictional Collaborators workspace'})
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
  const heading = name => page.getByRole("heading", { name, exact: true });
  const link = name => page.getByRole("link", { name, exact: true });
  const role = title => page.locator("details.box-row").filter({
    has: page.getByText(title, { exact: true }),
  }).first();

  async function search() {
    await field("Problem or topic").fill("Who worked on the legacy database import?");
    await button("Find contributions").click();
    await exact("Cached contributions loaded.").waitFor();
  }

  await page.goto(base);
  await page.locator("#workflow-nav > summary").click();
  await link("Collaborators").click();
  await search();
  assert.equal(await heading("Alex Chen").count(), 2);
  assert.equal(await heading("Irving Example").count(), 0);
  await exact("Scheduled participant · Legacy database import review").waitFor();
  await exact("Document owner · Legacy database import plan").click();
  await exact("Metadata available. Document text unavailable.").waitFor();

  const authorRole = "Attributed author · Migration notes";
  const assignment = "Task assignee · Legacy database import rollout";
  await exact(authorRole).click();
  await role(authorRole).getByText("Page 1 (text) · line 2", { exact: true }).waitFor();
  assert.equal(await role(authorRole).getByRole("link", { name: "Open original source" }).getAttribute("href"), "https://example.test/author");
  await role(authorRole).getByRole("button", { name: "Use this contribution" }).click();
  await field("Profile name").fill("Alex Chen from the playbook");
  await field("Your identity and role notes").fill("Review the byline before bringing the contributor into the project.");
  await button("Save profile").click();
  await heading("Alex Chen from the playbook").waitFor();
  const authorPage = new URL(page.url()).hash;
  await exact(authorRole).click();
  await role(authorRole).getByText("Legacy database import validation requires a schema mapping.", { exact: true }).waitFor();
  await role(authorRole).getByRole("button", { name: "Open cached record" }).click();
  await page.getByRole("dialog").getByText(/Legacy database import validation/).waitFor();
  await page.keyboard.press("Escape");
  await link("All profiles").click();
  await search();
  await exact(assignment).click();
  await role(assignment).getByRole("button", { name: "Use this contribution" }).click();
  await field("Profile name").fill("Alex Chen from the tracker");
  await button("Save profile").click();
  await heading("Alex Chen from the tracker").waitFor();

  await page.evaluate(hash => { location.hash = hash; }, authorPage);
  await exact("Merge two profiles").click();
  await field("Merge this profile into the open profile").selectOption({ label: "Alex Chen from the tracker" });
  await field("I reviewed these profiles as the same person").check();
  await button("Merge profiles").click();
  await exact("Profiles merged. Original contributions preserved.").waitFor();
  await exact(authorRole).waitFor();
  await exact(assignment).waitFor();
  await exact("Split contributions into a new profile").click();
  await field("New profile name").fill("Alex Chen · separate assignment");
  await field("Legacy database import rollout · Task assignee").check();
  await button("Split profile").click();
  await exact("Selected contributions moved to a new profile.").waitFor();
  await link("Open the split profile").click();
  await heading("Alex Chen · separate assignment").waitFor();
  await page.reload();
  await exact(assignment).click();
  await role(assignment).getByText("Task assignment fields", { exact: true }).waitFor();
  assert.equal(await exact(authorRole).count(), 0);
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
    await page.screenshot({ path: join(process.argv[2], "collaborators-320.png") });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.screenshot({ path: join(process.argv[2], "collaborators-1440.png") });
  }
  const state = await (await page.request.get(base + "api/state")).json();
  assert.equal(state.online, false);
  assert.equal(state.session, null);
  assert.deepEqual(state.outbox, []);
  assert.deepEqual(errors, []);
  console.log("Collaborators verified two same-name candidates, distinct byline and assignment evidence, original source link, review-based merge, split with preserved provenance, offline reload, 320 px and axe.");
} finally {
  await browser?.close();
  lines.close();
  if (server.exitCode === null) server.kill("SIGTERM");
  await exited;
  await rm(scratch, { recursive: true, force: true });
}
