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
  const context = await browser.newContext({
    viewport: { width: 320, height: 844 }, reducedMotion: "reduce", colorScheme: "dark",
    bypassCSP: !!process.env.AXE_PATH,
  });
  const page = await context.newPage();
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
  const mentioned = "Mentioned: Aster Finch";
  const action = async data => {
    const response = await page.request.post(base + "api/action", { data });
    const result = await response.json();
    assert.ok(response.ok(), result.error);
    return result;
  };

  await page.goto(base + "#chat");
  const journal = await action({
    action: "save_journal",
    data: { title: "Handoff reflection", period: "day", start: "2026-12-05", zone: "UTC", prose: uniquePrivate + "\n\n" + mentioned },
  });
  const reflection = "journal-" + journal.id;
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
  const navigation = page.getByRole("navigation", { name: "Main navigation" });
  const chatEntry = navigation.getByRole("link", { name: "Chat", exact: true });
  const visitChat = async () => {
    await navigation.locator("#workflow-nav > summary").click();
    await chatEntry.click();
  };
  await navigation.getByRole("link", { name: "Vault", exact: true }).click();
  await page.locator("#main[data-view=vault]").waitFor();
  await visitChat();
  assert.equal(new URL(page.url()).hash, chatHash);
  await page.getByRole("heading", { name: "Understanding the handoff", exact: true }).waitFor();
  assert.equal(await navigation.locator(`a[href="${chatHash}"]`).getAttribute("aria-current"), "page");
  await page.getByRole("link", { name: "All conversations", exact: true }).click();
  await page.getByRole("heading", { name: "Saved conversations", exact: true }).waitFor();
  await navigation.getByRole("link", { name: "Review queue", exact: true }).click();
  await visitChat();
  assert.equal(new URL(page.url()).hash, "#chat");
  await page.getByRole("link", { name: "Understanding the handoff", exact: true }).click();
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
  const journalPage = await context.newPage();
  await journalPage.goto(base + "#journal/" + journal.id);
  await journalPage.getByRole("button", { name: "Allow reflection in Ideas", exact: true }).click();
  await journalPage.getByText("Saved reflection available in Ideas.", { exact: true }).waitFor();
  await journalPage.getByRole("button", { name: "Allow reflection in Collaborators", exact: true }).click();
  await journalPage.getByText("Saved reflection available in Collaborators.", { exact: true }).waitFor();
  const idea = await action({ action: "save_idea", data: {
    title: "Handoff options", problem: "How should the handoff go?",
    evidence: [{ id: reflection, role: "constraint", confirmed: true }],
  } });
  await action({ action: "propose_idea_options", id: idea.id, revision: 1 });
  const collaboratorScope = { providers: ["Shared journal"], shared: [reflection] };
  const { contributions: [contribution] } = await action({ action: "find_collaborators", data: { ...collaboratorScope, query: "Aster Finch" } });
  const profile = await action({ action: "save_collaborator", data: {
    title: "Handoff reviewer", contributions: [contribution.id], scope: collaboratorScope,
  } });
  const ideasPage = await context.newPage();
  const collaboratorsPage = await context.newPage();
  await ideasPage.goto(base + "#ideas/" + idea.id);
  await ideasPage.locator("#idea-edit").getByText("Handoff reflection · Constraint", { exact: true }).click();
  await ideasPage.getByText(uniquePrivate, { exact: false }).first().waitFor();
  await collaboratorsPage.goto(base + "#collaborators/" + profile.id);
  await collaboratorsPage.getByText("Mentioned · Handoff reflection", { exact: true }).click();
  await collaboratorsPage.getByText(mentioned, { exact: true }).waitFor();
  await field("Your message").fill("Keep this unsent question.");
  await ideasPage.getByLabel("Your observations", { exact: true }).fill("Keep this unsaved observation.");
  await collaboratorsPage.getByLabel("Your identity and role notes", { exact: true }).fill("Keep these unsaved notes.");
  await journalPage.getByRole("button", { name: "Withdraw Chat access", exact: true }).click();
  await journalPage.getByText("Chat access withdrawn.", { exact: true }).waitFor();
  await turn(2).getByText("Some original passages are unavailable under current source permissions.", { exact: true }).waitFor();
  assert.ok(!(await page.locator("body").textContent()).includes(uniquePrivate));
  assert.equal(await field("Your message").inputValue(), "Keep this unsent question.");
  assert.ok((await ideasPage.locator("body").textContent()).includes(uniquePrivate));
  assert.ok((await collaboratorsPage.locator("body").textContent()).includes(mentioned));
  await journalPage.getByLabel("Reflection", { exact: true }).fill("Replace the previous wording.");
  await journalPage.getByRole("button", { name: "Save entry", exact: true }).click();
  await journalPage.getByText("Entry saved.", { exact: true }).waitFor();
  await ideasPage.getByText("Proposal unavailable", { exact: true }).first().waitFor();
  await collaboratorsPage.getByText("Mentioned · Shared journal", { exact: true }).click();
  await collaboratorsPage.getByText("Evidence unavailable under current source access.", { exact: true }).waitFor();
  assert.ok(!(await ideasPage.locator("body").textContent()).includes(uniquePrivate));
  assert.ok(!(await collaboratorsPage.locator("body").textContent()).includes(mentioned));
  assert.equal(await ideasPage.getByLabel("Your observations", { exact: true }).inputValue(), "Keep this unsaved observation.");
  assert.equal(await collaboratorsPage.getByLabel("Your identity and role notes", { exact: true }).inputValue(), "Keep these unsaved notes.");
  await Promise.all([journalPage.close(), ideasPage.close(), collaboratorsPage.close()]);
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
  console.log("Chat verified saved conversation return from Vault, explicit list return from Review, conflicting offline quotes, scheduled and metadata-only context, pins, and redacted export. Cross-tab Journal withdrawal and edits cleared scoped Chat, Ideas and Collaborators passages while preserving unsaved text. History, 320 px and axe passed.");
} finally {
  await browser?.close();
  lines.close();
  if (server.exitCode === null) server.kill("SIGTERM");
  await exited;
  await rm(scratch, { recursive: true, force: true });
}
