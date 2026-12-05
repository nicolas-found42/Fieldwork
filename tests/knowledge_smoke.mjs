import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const scratch = await mkdtemp(join(tmpdir(), "fieldwork-knowledge-"));
const setup = String.raw`
import sys
from pathlib import Path
from unittest.mock import patch
import app
from desk import Desk
from golden_eval import import_snapshot

root = Path(sys.argv[1])
desk = Desk(root, mode="workspace")
records = [
  {"source": "Google Drive", "title": "Contractor onboarding policy", "modified_at": "2026-11-14T12:00:00Z",
   "body": "Contractors must submit the background check form before onboarding."},
  {"source": "Slack", "title": "Contractor onboarding exception", "modified_at": "2026-12-03T14:30:00Z",
   "body": "The contractor onboarding exception allows seasonal staff to submit the alternate checklist after approval."},
  {"source": "Gmail", "title": "Contractor onboarding reply", "modified_at": "2026-12-05T13:00:00Z",
   "body": "Contractors must not submit the background check form during onboarding."},
  {"source": "Slack", "title": "Test terminal access",
   "body": "To provision a test terminal, open the sandbox console and select Reset."},
]
import_snapshot(desk, records, "Fictional team", "Operator Lee", "operator@example.test")
with patch.object(app, "Desk", return_value=desk), patch.object(app, "network_route_available", return_value=False):
    app.serve(root, 0, "recorded", {"label": "Fictional Knowledge workspace"})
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
    viewport: { width: 320, height: 844 }, colorScheme: "dark", reducedMotion: "reduce",
    bypassCSP: !!process.env.AXE_PATH,
  });
  page.setDefaultTimeout(12000);
  const errors = [];
  page.on("pageerror", error => errors.push(String(error)));
  const button = name => page.getByRole("button", { name, exact: true });
  const heading = name => page.getByRole("heading", { name, exact: true });
  const question = page.getByLabel("Question", { exact: true });
  const search = async value => {
    await question.fill(value);
    await button("Search for an answer").click();
    await page.locator(".knowledge-panel").filter({ has: heading("Answer") })
      .getByText(value, { exact: true }).waitFor();
  };
  await page.goto(base + "#knowledge");
  await search("How do we onboard a contractor?");
  const firstAnswer = page.url();
  await heading("Possible conflicts").waitFor();
  await page.getByText("Exception excerpt", { exact: true }).waitFor();
  assert.equal(await page.getByText("Governing policy", { exact: true }).count(), 0);
  await page.getByText("Identify governing policy", { exact: true }).click();
  await page.getByRole("checkbox", { name: "Contractor onboarding policy", exact: true }).check();
  await button("Save policy selection").click();
  await page.getByText("Governing policy", { exact: true }).waitFor();
  await page.getByText(/Nov 14, 2026/).first().waitFor();
  await button("Contractor onboarding policy").first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByText(/submit the background check form/).waitFor();
  await page.keyboard.press("Escape");
  await page.reload();
  await page.getByText("Governing policy", { exact: true }).waitFor();
  assert.equal(page.url(), firstAnswer);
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
    await page.screenshot({ path: join(process.argv[2], "knowledge-320.png"), fullPage: true });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.screenshot({ path: join(process.argv[2], "knowledge-1440.png"), fullPage: true });
  }
  await search("How long is the flight reimbursement window?");
  await page.getByText("The available passages do not settle this question.", { exact: true }).waitFor();
  await search("How do we provision a test terminal?");
  await button("Prepare handbook draft").click();
  await page.getByText("Handbook draft added to the Review queue.", { exact: true }).waitFor();
  await page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "Review queue", exact: true }).click();
  const handbook = page.getByRole("row").filter({ hasText: "Handbook draft · How do we provision a test terminal?" });
  await handbook.getByText(/^(Ready to review|Review findings)$/).waitFor();
  await handbook.getByRole("button", { name: /Handbook draft/ }).click();
  await dialog.getByText(/open the sandbox console/).first().waitFor();
  assert.equal(await dialog.locator('[data-action="approve"]').isEnabled(), false);
  const state = await (await page.request.get(base + "api/state")).json();
  assert.equal(state.online, false);
  assert.equal(state.session, null);
  assert.deepEqual(state.outbox, []);
  assert.deepEqual(errors, []);
  console.log("Knowledge verified cited policy and exception, conflicting and missing guidance, explicit policy persistence, offline handbook review, 320 px and axe.");
} finally {
  await browser?.close();
  lines.close();
  if (server.exitCode === null) server.kill("SIGTERM");
  await exited;
  await rm(scratch, { recursive: true, force: true });
}
