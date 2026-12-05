import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const scratch = await mkdtemp(join(tmpdir(), "fieldwork-experiments-"));
const offline = "import sys; from pathlib import Path; import app\n"
  + "app.network_route_available = lambda: False\n"
  + "app.serve(Path(sys.argv[1]), 0, 'recorded', {'label': 'Fictional Experiments workspace'})";
const server = spawn(process.env.PYTHON || "python3", ["-c", offline, scratch], { stdio: ["ignore", "pipe", "inherit"] });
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
  const field = name => page.getByLabel(name, { exact: true });
  const button = name => page.getByRole("button", { name, exact: true });
  const heading = name => page.getByRole("heading", { name, exact: true });
  const assessment = page.locator("section").filter({ has: heading("Assessment") }).last();
  await page.goto(base + "#experiments");
  await page.getByRole("link", { name: "New experiment", exact: true }).click();
  for (const [label, value] of Object.entries({
    "Experiment name": "Checklist trial",
    Hypothesis: "The checklist reduces missing fields.",
    Method: "Count missing fields in comparable cases.",
    "Baseline strategy": "Use two recent comparable cases.",
    "Planned observations": "Two cases in each group.",
    Measure: "Missing fields",
    Units: "fields",
    "Minimum change": "2",
    "Required baseline observations": "2",
    "Required intervention observations": "2",
  })) await field(label).fill(value);
  await field("Direction of improvement").selectOption("decrease");
  await button("Save plan").click();
  await heading("Checklist trial").waitFor();
  await page.getByText("The intervention is still marked as planned.", { exact: true }).waitFor();
  await page.getByText("Saved before any observation was recorded.", { exact: true }).waitFor();
  const saved = page.url();
  for (const [group, values] of [["baseline", ["10", "14"]], ["intervention", ["8", "10"]]]) {
    for (const value of values) {
      await field("Group").selectOption(group);
      await field("Observed value").fill(value);
      await field("Observation units").fill("fields");
      await field("Confirm this observation occurred").check();
      await button("Save observation").click();
      await page.getByText("Experiment saved.", { exact: true }).waitFor();
    }
  }
  await field("Confirm the intervention occurred").check();
  await button("Save assessment settings").click();
  await assessment.getByText("Met", { exact: true }).waitFor();
  await assessment.getByText("-3 fields", { exact: true }).waitFor();
  await button("Save reviewed assessment").click();
  const exportLink = page.getByRole("link", { name: "Download reviewed assessment", exact: true });
  await exportLink.waitFor();
  const download = page.waitForEvent("download");
  await exportLink.click();
  const exported = JSON.parse(await readFile(await (await download).path(), "utf8"));
  assert.equal(exported.reviewed.outcome, "met");
  assert.equal(exported.reviewed.plan_version, 1);
  assert.equal(exported.reviewed.change.exact, "-3");
  assert.equal(exported.reviewed.used.baseline.length, 2);
  assert.equal(exported.reviewed.used.intervention.length, 2);

  await field("Minimum change").fill("4");
  await button("Save plan").click();
  await assessment.getByText("Not met", { exact: true }).waitFor();
  await page.getByText("Saved after observations had been recorded.", { exact: true }).waitFor();
  await field("Plan used for assessment").selectOption("1");
  await button("Save assessment settings").click();
  await assessment.getByText("Met", { exact: true }).waitFor();
  await page.reload();
  await assessment.getByText("Met", { exact: true }).waitFor();
  assert.equal(page.url(), saved);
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
    await page.screenshot({ path: join(process.argv[2], "experiments-320.png") });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({ path: join(process.argv[2], "experiments-1440.png") });
  }

  const state = await (await page.request.get(base + "api/state")).json();
  assert.equal(state.online, false);
  assert.deepEqual(state.accounts, {});
  assert.deepEqual(state.outbox, []);
  assert.deepEqual(errors, []);
  console.log("Experiments verified an offline pre-observation plan, four confirmed measurements, exact change -3, frozen export, amended criteria, restored original outcome, 320 px and axe.");
} finally {
  await browser?.close();
  lines.close();
  if (server.exitCode === null) server.kill("SIGTERM");
  await exited;
  await rm(scratch, { recursive: true, force: true });
}
