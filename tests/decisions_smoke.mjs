import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const scratch = await mkdtemp(join(tmpdir(), "fieldwork-decisions-"));
const output = process.argv[2];
const seed = String.raw`
import sys
from pathlib import Path

import app
from desk import Desk

root = Path(sys.argv[1])
workspace = root / "workspace"
workspace.mkdir()
notes = root / "notes"
notes.mkdir()
(notes / "Purchasing approval.md").write_text(
    "# Purchasing approval\n\nProceed with the order after Finance signs off.\n"
)
(notes / "Finance policy.md").write_text(
    "# Finance policy\n\nFinance sign-off is required before placing the order.\n"
)
desk = Desk(workspace, mode="workspace")
desk.action("configure_connection", {"source": "Local folders", "options": {"paths": [str(notes)]}})
desk.sync_workspace(False)
app.network_route_available = lambda: False
app.serve(workspace, 0, "recorded", {"label": "Fictional Decisions workspace"})
`;
const server = spawn(process.env.PYTHON || "python3", ["-c", seed, scratch], { stdio: ["ignore", "pipe", "inherit"] });
const exited = once(server, "exit");
const lines = createInterface({ input: server.stdout });
let browser;
try {
  let base;
  const timer = setTimeout(() => lines.close(), 15000);
  for await (const line of lines) {
    base = line.match(/^Fieldwork is ready at (http:\/\/127\.0\.0\.1:\d+\/$)/)?.[1];
    if (base) break;
  }
  clearTimeout(timer);
  assert.ok(base, "The fictional decision workspace starts");

  browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({
    viewport: { width: 320, height: 844 }, reducedMotion: "reduce", colorScheme: "dark",
    bypassCSP: !!process.env.AXE_PATH,
  });
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on("pageerror", error => errors.push(String(error)));
  const nav = page.getByRole("navigation", { name: "Main navigation" });
  const heading = name => page.getByRole("heading", { name, exact: true });
  await page.goto(base + "#decisions");
  await heading("Decisions").waitFor();
  assert.equal((await (await page.request.get(base + "api/state")).json()).session, null);
  await page.getByRole("link", { name: "New decision", exact: true }).click();
  await page.getByLabel("Title", { exact: true }).fill("Purchase approval");
  await page.getByLabel("Outcome", { exact: true }).fill("Proceed with the order after Finance signs off.");
  const save = page.getByRole("button", { name: "Save decision", exact: true });
  await save.focus();
  await page.keyboard.press("Enter");
  await heading("Purchase approval").waitFor();
  await page.getByText(/Pending · Saved/).waitFor();
  const recordURL = page.url();
  await page.getByLabel("Status", { exact: true }).selectOption("recorded");
  await page.getByLabel("Prerequisites", { exact: true }).fill("Finance sign-off is required before placing the order.");
  await save.click();
  await page.getByRole("alert").getByText(/cite the approval/).waitFor();
  await page.getByLabel("Approval evidence", { exact: true }).selectOption({ label: "Purchasing approval · Local folders" });
  await page.getByLabel("Prerequisite evidence", { exact: true }).selectOption({ label: "Finance policy · Local folders" });
  await save.click();
  await page.getByText(/Approval recorded · Saved/).waitFor();
  await page.getByText(/Revision 1 · Purchase approval/).click();
  await page.getByText(/Pending · Saved/).waitFor();
  console.log("Pending proposal and separately sourced conditional approval survived in two revisions");

  const approval = page.getByText("Approval · Purchasing approval", { exact: true }).locator("xpath=..");
  await approval.locator("summary").click();
  await approval.getByRole("button", { name: "Open current vault note", exact: true }).click();
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("heading", { name: "Purchasing approval", exact: true }).waitFor();
  await page.keyboard.press("Escape");
  await nav.getByRole("link", { name: "Vault", exact: true }).click();
  await page.goBack();
  await heading("Purchase approval").waitFor();
  await page.reload();
  await heading("Purchase approval").waitFor();
  assert.equal(page.url(), recordURL);
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), 320);
  if (process.env.AXE_PATH) {
    await page.addScriptTag({ path: process.env.AXE_PATH });
    const violations = await page.evaluate(async () => (await axe.run({
      runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
    })).violations.map(({ id, nodes }) => ({ id, nodes: nodes.map(node => node.target) })));
    assert.deepEqual(violations, []);
  }
  if (output) {
    await mkdir(output, { recursive: true });
    await page.screenshot({ path: join(output, "decisions-320.png"), fullPage: true });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.screenshot({ path: join(output, "decisions-1440.png") });
  }

  await page.getByRole("button", { name: "Prepare decision brief", exact: true }).click();
  await page.getByText("Decision brief added to the Review queue.").waitFor();
  await nav.getByRole("link", { name: "Review queue", exact: true }).click();
  const draft = page.getByRole("row").filter({ hasText: /Decision brief · Purchase approval/ });
  await draft.getByText(/^(Ready to review|Review findings)$/).waitFor();
  await draft.getByRole("button", { name: /Decision brief · Purchase approval/ }).click();
  await dialog.getByText(/Finance sign-off is required/).first().waitFor();
  const state = await (await page.request.get(base + "api/state")).json();
  assert.equal(state.online, false);
  assert.equal(state.jobs[0].stage, "ready");
  assert.deepEqual(state.outbox, []);
  assert.deepEqual(errors, []);
  console.log("Decision deep link, 320 px, reduced motion, citation inspection and offline review queue passed");
} finally {
  await browser?.close();
  lines.close();
  if (server.exitCode === null) server.kill("SIGTERM");
  await exited;
  await rm(scratch, { recursive: true, force: true });
}
