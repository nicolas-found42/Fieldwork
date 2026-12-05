import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const scratch = await mkdtemp(join(tmpdir(), "fieldwork-projects-"));
const setup = `
import sys
from pathlib import Path
import app
sys.path.insert(0, 'tests')
from test_projects import load, sources
from desk import Desk
class FixtureDesk(Desk):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        load(self, sources())
app.Desk = FixtureDesk
app.network_route_available = lambda: False
app.serve(Path(sys.argv[1]), 0, 'recorded', {'label': 'Fictional Projects workspace'})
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
  const text = label => page.getByText(label, { exact: true });

  await page.goto(base + "#projects");
  await page.getByRole("link", { name: "Depot relaunch", exact: true }).click();
  await text("Depot launch · Blocked").waitFor();
  await text("Owner Nora Reed · Due 2026-12-11").waitFor();
  await text("Dependency status unavailable for external.").waitFor();
  for (const name of ["Release thread", "Release plan"]) {
    await field("Filter conversations, transcripts, and plans").fill(name);
    await field("Source to add").selectOption({ label: name + " · " + (name.endsWith("thread") ? "Slack" : "Local folders") });
    await button("Add source").click();
  }
  await field("Local project notes").fill("Ask for the key.");
  await button("Save evidence and notes").click();
  await text("Project evidence and notes saved.").waitFor();
  await text("Blocked · Conflicting milestone dates").waitFor();
  await text("Tracker · 2026-12-11").waitFor();
  await text("Plan · 2026-12-15").waitFor();
  await text("Depot launch is blocked until the carrier key arrives.").waitFor();
  assert.ok(await page.getByText(/Slack · Observed/).count());
  await button("Release thread").click();
  await page.getByRole("dialog").getByText("Depot launch is blocked until the carrier key arrives.", { exact: true }).waitFor();
  await page.keyboard.press("Escape");

  await button("Prepare weekly update").click();
  await text("Weekly update is in Review.").waitFor();
  await text("No changes observed in the available cached records.").waitFor();
  await page.reload();
  await text("Plan · 2026-12-15").waitFor();
  assert.equal(await field("Local project notes").inputValue(), "Ask for the key.");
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
    await page.screenshot({ path: join(process.argv[2], "projects-320.png") });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.screenshot({ path: join(process.argv[2], "projects-1440.png") });
  }
  await button("Open update draft").click();
  const review = page.getByRole("dialog");
  await review.getByRole("heading", { name: "Weekly project update · Depot relaunch" }).waitFor();
  await review.getByRole("button", { name: "View 4 evidence sources" }).waitFor();
  await button("Edit").click();
  const draft = field("Draft text");
  const edited = (await draft.inputValue()).split("\n\n")
    .filter(line => !line.includes("The recorded owner for")).join("\n\n");
  await draft.fill(edited);
  await button("Save edit").click();
  const updated = review.locator(".review-document .draft-body");
  await updated.getByText("The tracker date for Depot launch is 2026-12-11.", { exact: false }).waitFor();
  await updated.getByText("The plan date for Depot launch is 2026-12-15.", { exact: false }).waitFor();
  assert.equal(await updated.getByText("The recorded owner for", { exact: false }).count(), 0);
  const state = await (await page.request.get(base + "api/state")).json();
  assert.equal(state.online, false);
  assert.deepEqual(state.accounts, {});
  assert.deepEqual(state.outbox, []);
  assert.deepEqual(errors, []);
  console.log("Projects verified an offline tracker, source freshness, a blocked dependency, both milestone dates, saved associations, an edited four-source Review draft, 320 px and axe.");
} finally {
  await browser?.close();
  lines.close();
  if (server.exitCode === null) server.kill("SIGTERM");
  await exited;
  await rm(scratch, { recursive: true, force: true });
}
