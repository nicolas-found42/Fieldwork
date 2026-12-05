import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const scratch = await mkdtemp(join(tmpdir(), "fieldwork-studio-"));
const setup = "import sys; from pathlib import Path; import app\n"
  + "app.network_route_available = lambda: False\n"
  + "app.serve(Path(sys.argv[1]), 0, 'recorded', {'label': 'Fictional Studio workspace'})";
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
  const saveBranch = async text => {
    await field("Scene text").fill(text);
    await button("Save branch").click();
    await exact("Branch saved.").waitFor();
  };
  const alternate = async name => {
    await exact("Create an alternative").click();
    await field("Alternative name").fill(name);
    await button("Copy into alternative").click();
    await exact("Alternative saved.").waitFor();
  };

  await page.goto(base + "#studio");
  await page.getByRole("link", { name: "New story", exact: true }).click();
  await field("Story name").fill("Harbor lights");
  await field("Writing format").selectOption("script");
  await button("Save story").click();
  await page.getByRole("heading", { name: "Harbor lights", exact: true }).waitFor();
  await field("New scene name").fill("Arrival");
  await button("Add scene").click();
  await exact("Scene added.").waitFor();
  await saveBranch("A boat nudges the quay.");
  await field("Reference name").fill("Mara");
  await field("Story fact").fill("Mara has never left the island.");
  await button("Save suggestion").click();
  await exact("Story suggestion saved.").waitFor();
  await exact("Mara · Character · Suggestion").click();
  await button("Approve as canon").click();
  await exact("Canon choice saved.").waitFor();
  await field("Mara · Approved canon").check();
  await button("Save branch").click();
  await exact("Branch saved.").waitFor();

  await alternate("Unfamiliar visitor");
  await saveBranch("Mara: I visited the mainland years ago.");
  await button("Review continuity").click();
  await exact("Continuity review saved.").waitFor();
  await exact("Potential contradiction").waitFor();
  await page.locator("blockquote").getByText("Mara: I visited the mainland years ago.", { exact: true }).waitFor();
  await page.getByRole("article").locator("blockquote").getByText("Mara has never left the island.", { exact: true }).waitFor();
  await saveBranch("Mara waits on the island quay for the unfamiliar visitor.");

  await field("Branch to edit").selectOption({ label: "Original" });
  assert.equal(await field("Scene text").inputValue(), "A boat nudges the quay.");
  await alternate("Returning friend");
  await saveBranch("Tomas waves from the boat.");
  await field("Compare with another branch").selectOption({ label: "Unfamiliar visitor" });
  await exact("Mara waits on the island quay for the unfamiliar visitor.").waitFor();
  await field("Branch to edit").selectOption({ label: "Unfamiliar visitor" });
  await button("Use this branch for export").click();
  await exact("Branch selected for export.").waitFor();
  await field("New scene name").fill("Storm");
  await button("Add scene").click();
  await exact("Scene added.").waitFor();
  await saveBranch("The rain begins.");
  await button("Move Storm earlier").click();
  await exact("Scene order saved.").waitFor();
  await page.reload();
  await button("Arrival").click();
  assert.equal(await field("Scene text").inputValue(), "Mara waits on the island quay for the unfamiliar visitor.");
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
    await page.screenshot({ path: join(process.argv[2], "studio-320.png") });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.screenshot({ path: join(process.argv[2], "studio-1440.png") });
  }
  const saving = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download selected scenes", exact: true }).click();
  const exported = await readFile(await (await saving).path(), "utf8");
  assert.ok(exported.indexOf("## Storm") < exported.indexOf("## Arrival"));
  assert.match(exported, /Mara waits on the island quay for the unfamiliar visitor/);
  assert.doesNotMatch(exported, /Tomas waves|visited the mainland/);
  const state = await (await page.request.get(base + "api/state")).json();
  assert.equal(state.online, false);
  assert.deepEqual(state.accounts, {});
  assert.deepEqual(state.outbox, []);
  assert.deepEqual(errors, []);
  console.log("Studio verified an offline story, explicit canon, branch ancestry and comparison, cited mainland conflict, selected-scene export in saved order, 320 px and axe.");
} finally {
  await browser?.close();
  lines.close();
  if (server.exitCode === null) server.kill("SIGTERM");
  await exited;
  await rm(scratch, { recursive: true, force: true });
}
