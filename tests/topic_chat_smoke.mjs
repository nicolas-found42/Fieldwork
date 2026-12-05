import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const scratch = await mkdtemp(join(tmpdir(), "fieldwork-topic-chat-"));
const setup = `
import sys
from pathlib import Path
import app
sys.path.insert(0, 'tests')
from test_journal import load
from test_topic_chat import fixtures
from desk import Desk
class FixtureDesk(Desk):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        load(self, fixtures())
app.Desk = FixtureDesk
app.network_route_available = lambda: False
app.serve(Path(sys.argv[1]), 0, 'recorded', {'label': 'Fictional Chat workspace'})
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
  const turn = number => page.getByRole("article").filter({
    has: page.getByRole("heading", { name: `Message ${number}`, exact: true }),
  });
  const send = async message => {
    await field("Your message").fill(message);
    await button("Send message").click();
    await exact("Message and evidence saved.").waitFor();
  };
  const add = async label => {
    await field("Record to add").selectOption({ label });
    await button("Add to packet").click();
  };
  const uniquePrivate = "The handoff note mentions a private cedar archive.";

  await page.goto(base + "#chat");
  const journal = await (await page.request.post(base + "api/action", {
    data: {
      action: "save_journal",
      data: { title: "Handoff reflection", period: "day", start: "2026-12-05", zone: "UTC", prose: uniquePrivate },
    },
  })).json();
  await page.getByRole("link", { name: "New conversation", exact: true }).click();
  await field("Conversation name").fill("Understanding the handoff");
  await add("Prepare the handoff check · Asana");
  await add("Handoff discussion · Slack");
  await add("Handoff review · Google Calendar");
  await add("Handoff plan · Google Drive");
  assert.equal(await field("Record to add").getByRole("option", { name: "Handoff reflection · Shared journal", exact: true }).count(), 0);
  await button("Save conversation").click();
  await page.getByRole("heading", { name: "Understanding the handoff", exact: true }).waitFor();
  const chatHash = new URL(page.url()).hash;
  await field("User statement to pin").fill("I think ownership changed.");
  await button("Pin statement").click();
  await exact("Pinned statement saved.").waitFor();
  await send("What is the handoff status?");
  await turn(1).getByText("The records describe different statuses. Compare their dates and subjects.", { exact: true }).waitFor();
  await turn(1).locator("blockquote").getByText("Status: Complete", { exact: true }).waitFor();
  await turn(1).locator("blockquote").getByText("The handoff is blocked on sign-off.", { exact: true }).waitFor();
  await turn(1).getByText("Scheduled event", { exact: true }).waitFor();
  await turn(1).getByRole("button", { name: "Open provenance for Handoff discussion", exact: true }).click();
  const provenance = page.locator("#topic-turn-1");
  await provenance.getByText("Handoff plan", { exact: true }).click();
  await provenance.getByText("Metadata available. Document text unavailable.", { exact: true }).waitFor();

  await page.evaluate(id => { location.hash = "#journal/" + id; }, journal.id);
  await button("Allow reflection in Chat").click();
  await exact("Saved reflection available in Chat.").waitFor();
  await page.evaluate(hash => { location.hash = hash; }, chatHash);
  await add("Handoff reflection · Shared journal");
  await button("Save packet and name").click();
  await exact("Conversation packet saved.").waitFor();
  await send("What does the handoff reflection mention?");
  await turn(2).locator("blockquote").getByText(uniquePrivate, { exact: true }).waitFor();
  await page.evaluate(id => { location.hash = "#journal/" + id; }, journal.id);
  await button("Withdraw Chat access").click();
  await exact("Chat access withdrawn.").waitFor();
  await page.evaluate(hash => { location.hash = hash; }, chatHash);
  await turn(2).getByText("Some original passages are unavailable under current source permissions.", { exact: true }).waitFor();
  assert.ok(!(await page.locator("body").textContent()).includes(uniquePrivate));
  await button("Refresh selected packet").click();
  await exact("Selected packet refreshed against local sources.").waitFor();
  await turn(1).locator("blockquote").getByText("Status: Complete", { exact: true }).waitFor();
  await button("Review transcript export").click();
  await exact("Transcript reviewed for local export.").waitFor();
  const saving = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download reviewed transcript", exact: true }).click();
  const exported = await readFile(await (await saving).path(), "utf8");
  assert.match(exported, /Status: Complete/);
  assert.match(exported, /Pinned user statements/);
  assert.doesNotMatch(exported, /private cedar archive/);

  await page.reload();
  await turn(2).getByText("Some original passages are unavailable under current source permissions.", { exact: true }).waitFor();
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
    await page.screenshot({ path: join(process.argv[2], "chat-320.png") });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.screenshot({ path: join(process.argv[2], "chat-1440.png") });
  }
  const state = await (await page.request.get(base + "api/state")).json();
  assert.equal(state.online, false);
  assert.deepEqual(state.accounts, {});
  assert.deepEqual(state.outbox, []);
  assert.deepEqual(errors, []);
  console.log("Chat verified conflicting offline quotes, scheduled and metadata-only context, visible pins, real Journal grant and revocation in the app, redacted reviewed export, maintained history, 320 px and axe.");
} finally {
  await browser?.close();
  lines.close();
  if (server.exitCode === null) server.kill("SIGTERM");
  await exited;
  await rm(scratch, { recursive: true, force: true });
}
