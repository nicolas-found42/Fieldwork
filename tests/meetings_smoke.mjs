import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const scratch = await mkdtemp(join(tmpdir(), "fieldwork-meetings-"));
const seed = String.raw`
import sys
from pathlib import Path
from unittest.mock import patch
import app
from desk import Desk
from golden_eval import import_snapshot

root = Path(sys.argv[1])
desk = Desk(root, mode="workspace")
date = "2026-12-05T14:00:00Z"
records = [
    {"source": "Google Calendar", "source_id": "depot", "title": "Depot planning",
     "body": f"Starts: {date}\nEnds: 2026-12-05T14:30:00Z",
     "modified_at": date, "participants": [{"name": "Nora Reed", "email": "nora@example.test"}]},
    {"source": "Google Calendar", "source_id": "onboarding", "title": "Onboarding review",
     "body": "Starts: 2026-12-06T14:00:00Z", "modified_at": date},
    {"source": "Meeting transcripts", "source_id": "talk", "title": "Depot planning",
     "body": "Nora Reed: I will send the depot map.\nOmar Vale: We could invite another carrier.",
     "modified_at": date},
    {"source": "Meeting transcripts", "source_id": "other", "title": "Depot planning",
     "body": "Rae Cole: I will check the other address.", "modified_at": "2026-12-05T18:00:00Z"},
    {"source": "Local folders", "source_id": "plan", "title": "Depot planning pre-read",
     "body": "The group decided to use the east depot.\nCould we check the access hours?", "modified_at": date},
]
import_snapshot(desk, records, "Fictional team", "Operator Lee", "operator@example.test")
with patch.object(app, "Desk", return_value=desk), patch.object(app, "network_route_available", return_value=False):
    app.serve(root, 0, "recorded", {"label": "Fictional Meetings workspace"})
`;
const server = spawn(process.env.PYTHON || "python3", ["-c", seed, scratch], { stdio: ["ignore", "pipe", "inherit"] });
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
  assert.ok(base, "The fictional workspace starts");
  browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({
    viewport: { width: 320, height: 844 }, reducedMotion: "reduce", colorScheme: "dark",
    bypassCSP: !!process.env.AXE_PATH,
  });
  page.setDefaultTimeout(12000);
  const errors = [];
  page.on("pageerror", error => errors.push(String(error)));
  const heading = name => page.getByRole("heading", { name, exact: true });
  const button = name => page.getByRole("button", { name, exact: true });
  const link = name => page.getByRole("link", { name, exact: true });
  const read = async () => (await page.request.get(base + "api/state")).json();
  await page.goto(base + "#meetings");
  await link("Onboarding review").click();
  await heading("Onboarding review").waitFor();
  await page.getByText("Link a transcript to prepare a recap.", { exact: true }).waitFor();
  await page.getByLabel("Meeting notes", { exact: true }).fill("Bring the onboarding checklist.");
  await button("Save meeting").click();
  await page.getByText("Meeting saved.", { exact: true }).waitFor();
  await page.reload();
  await heading("Onboarding review").waitFor();
  assert.equal(await page.getByLabel("Meeting notes", { exact: true }).inputValue(), "Bring the onboarding checklist.");
  assert.equal(await button("Prepare recap draft").count(), 0);

  await link("All meetings").click();
  await link("Depot planning").click();
  await heading("Depot planning").waitFor();
  await page.getByText(/Several transcripts could match/).waitFor();
  const transcript = page.getByLabel("Meeting transcript", { exact: true });
  assert.equal(await transcript.inputValue(), "");
  await button("Open transcript").first().click();
  const dialog = page.getByRole("dialog");
  await dialog.getByText(/I will send the depot map/).waitFor();
  await page.keyboard.press("Escape");
  await button("Select transcript").first().click();
  await page.getByText("Suggested preparation sources", { exact: true }).click();
  await page.getByRole("listitem").filter({ hasText: "Depot planning pre-read" })
    .getByRole("button", { name: "Add source", exact: true }).click();
  await button("Save meeting").click();
  await page.getByText("Meeting saved.", { exact: true }).waitFor();
  await page.getByText("The group decided to use the east depot.", { exact: true }).waitFor();
  await page.getByText("Owner · Nora Reed · Due · Unknown", { exact: true }).waitFor();
  await page.getByText("We could invite another carrier.", { exact: true }).waitFor();
  assert.equal((await read()).session, null);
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
    await page.screenshot({ path: join(process.argv[2], "meetings-320.png"), fullPage: true });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.screenshot({ path: join(process.argv[2], "meetings-1440.png"), fullPage: true });
  }
  for (const action of ["Prepare brief draft", "Prepare recap draft", "Prepare task drafts"]) {
    await button(action).click();
    await page.getByText("Draft added to the Review queue.", { exact: true }).waitFor();
  }
  await page.getByLabel("Gmail draft recipient", { exact: true }).selectOption("nora@example.test");
  await button("Prepare Gmail draft").click();
  await page.getByText("Draft added to the Review queue.", { exact: true }).waitFor();
  const nav = page.getByRole("navigation", { name: "Main navigation" });
  await nav.getByRole("link", { name: "Review queue", exact: true }).click();
  const email = page.getByRole("row").filter({ hasText: "Depot planning follow-up" });
  await email.getByText(/^(Ready to review|Review findings)$/).waitFor();
  await email.getByRole("button", { name: "Depot planning follow-up", exact: true }).click();
  await dialog.getByText(/you would send the depot map/i).first().waitFor();
  const approval = dialog.locator('[data-action="approve"]');
  assert.equal(await approval.isEnabled(), false);
  const state = await read();
  assert.equal(state.online, false);
  assert.equal(state.jobs.length, 4);
  assert.equal(state.jobs.filter(row => row.kind === "email")[0].destination, "Gmail drafts");
  assert.deepEqual(state.outbox, []);
  assert.deepEqual(errors, []);
  console.log("Meetings verified prep without a transcript, ambiguous selection, cited follow-through and unknown due dates. Four offline drafts entered shared review, Gmail remained draft-only, and no external delivery was recorded.");
} finally {
  await browser?.close();
  lines.close();
  if (server.exitCode === null) server.kill("SIGTERM");
  await exited;
  await rm(scratch, { recursive: true, force: true });
}
