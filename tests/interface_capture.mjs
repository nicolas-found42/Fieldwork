// Headless review of the laptop app using empty and populated disposable workspaces.
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { on, once } from "node:events";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { createInterface } from "node:readline";

const { chromium, webkit } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
assert.ok(process.argv[2], "Usage: node tests/interface_capture.mjs <screenshots>");
const output = resolve(process.argv[2]);
const baseline = process.argv.includes("--baseline");
const fresh = process.argv.includes("--fresh");
const challenge = process.argv.includes("--challenge");
const axePath = process.env.AXE_PATH;
const accessibility = process.argv.includes("--accessibility");
assert.ok(!accessibility || axePath, "Point AXE_PATH to axe-core/axe.min.js for the accessibility check.");
const data = await mkdtemp(join(tmpdir(), "fieldwork-visual-"));
const python = process.env.PYTHON || "python3";
const children = [];

async function openWorkspace(directory) {
  const child = spawn(python, ["app.py", "--data", directory, "--writer", "recorded", "--port", "0"],
    { stdio: ["ignore", "pipe", "inherit"] });
  children.push({ child, exited: once(child, "exit") });
  const lines = createInterface({ input: child.stdout });
  const start = new AbortController();
  const deadline = setTimeout(() => start.abort(), 15000);
  try {
    for await (const [line] of on(lines, "line", { signal: start.signal, close: ["close"] })) {
      const url = line.match(/^Fieldwork is ready at (http:\/\/127\.0\.0\.1:\d+\/$)/)?.[1];
      if (url) return url;
    }
    throw Error("The laptop workspace did not start.");
  } finally {
    clearTimeout(deadline);
    lines.close();
  }
}

let browser;
const errors = [];
const accessibilityFailures = [];
const audit = async (page, title) => {
  if (!await page.evaluate(() => !!window.axe)) await page.addScriptTag({ path: axePath });
  const issues = await page.evaluate(async () => {
    const axe = window.axe;
    return (await axe.run({ runOnly: { type: "tag",
      values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"] } })).violations
      .map(({ id, nodes }) => [id, nodes.map(({ target, failureSummary }) => [target, failureSummary])]);
  });
  if (issues.length) accessibilityFailures.push([title, issues]);
  await writeFile(join(output, title + ".ax.yml"), await page.locator("body").ariaSnapshot());
  const spacing = await page.addStyleTag({ content: `
    * { line-height: 1.5 !important; letter-spacing: .12em !important; word-spacing: .16em !important; }
    p { margin-block-end: 2em !important; }
  ` });
  const clipped = await page.evaluate(() => {
    const dialog = document.querySelector("dialog[open]");
    const text = [...document.querySelectorAll(".hero-copy h1, .shell nav a, dialog h2")]
      .filter(el => el.clientWidth && el.scrollWidth > el.clientWidth + 2)
      .map(el => el.textContent.trim());
    if (document.documentElement.scrollWidth > innerWidth) text.push("page overflow");
    if (dialog && dialog.scrollWidth > dialog.clientWidth) text.push("dialog overflow");
    return text;
  });
  await spacing.evaluate(el => el.remove());
  if (clipped.length) accessibilityFailures.push([title, { textSpacing: clipped }]);
  console.log("Accessibility scan", title, issues.length, "axe violations,", clipped.length, "spacing issues");
};

const accessibilityStates =
  /^(?:01-|02-|06-home-(?:320|390)$|07-|08-|09-|10-|11-|12-|13-|14-|15-|16-|17-|18-|19-|20-|21-|22-|23-|24-|25-|26-|27-|28-|29-|30-|31-|32-)/;
const screenshot = async (page, title, fullPage = false) => {
  await page.evaluate(async () => {
    await document.fonts.ready;
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    const finite = document.getAnimations().filter(animation => animation.effect?.getTiming().iterations !== Infinity);
    await Promise.race([
      Promise.allSettled(finite.map(animation => animation.finished)),
      new Promise(resolve => setTimeout(resolve, 300)),
    ]);
  });
  await page.screenshot({ path: join(output, title + ".png"), fullPage });
  if (accessibility && accessibilityStates.test(title)) await audit(page, title);
};
const resize = (page, width, height = 900) => page.setViewportSize({ width, height });
const nav = page => page.getByRole("navigation", { name: "Main navigation" });
async function go(page, name) {
  const target = nav(page).getByRole("link", { name, exact: true });
  if (!await target.isVisible() && ["Today", "Meetings", "Decisions", "Data Lab"].includes(name)) {
    await nav(page).locator("#workflow-nav > summary").click();
  }
  await target.click();
}
async function widthCheck(page, label) {
  const size = await page.evaluate(() => [innerWidth, document.documentElement.scrollWidth]);
  console.log(label, "viewport/document", ...size);
  if (!baseline) assert.ok(size[1] <= size[0], label);
}
function listen(page) {
  page.on("pageerror", error => errors.push(String(error)));
  page.setDefaultTimeout(15000);
}
const focused = locator => locator.evaluate(el => el === document.activeElement);
try {
  await mkdir(output, { recursive: true });
  const populated = join(data, "populated");
  await mkdir(populated);
  execFileSync(python, ["-c", String.raw`
import sys
from pathlib import Path

from desk import Desk
from scenarios import CASES, source_records

case = CASES["fenwick"]
workspace = Path(sys.argv[1])
sources = workspace.parent / "source-notes"
sources.mkdir()
for record in source_records(dict.fromkeys(CASES, 0)):
    if record["org"] != case["org"]:
        continue
    metadata = "\n".join(f"{key}: {record[key]}" for key in ("org", "person", "email"))
    note = f"---\n{metadata}\n---\n# {record['title']}\n\n{record['body']}\n"
    (sources / f"{record['id']}.md").write_text(note)
desk = Desk(workspace, mode="workspace")
desk.action("configure_connection", {"source": "Local folders", "options": {"paths": [str(sources)]}})
desk.sync_workspace(False)
`, populated], { stdio: "inherit" });
  const base = await openWorkspace(populated);
  const localURL = await openWorkspace(join(data, "empty"));
  const useWebKit = process.argv.includes("--webkit");
  browser = await (useWebKit ? webkit : chromium).launch({
    headless: true, executablePath: useWebKit ? undefined : process.env.CHROME_BIN,
  });
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, bypassCSP: accessibility });
  const page = await context.newPage();
  listen(page);
  await page.route("**/api/state?view=desktop", async route => {
    await screenshot(page, "01-loading");
    if (accessibility) {
      const motion = await page.locator(".loading-track").evaluate(el => {
        const { animationIterationCount, animationDuration } = getComputedStyle(el, "::before");
        return Number(animationIterationCount) * Number.parseFloat(animationDuration);
      });
      assert.ok(Number.isFinite(motion) && motion <= 5);
    }
    await route.continue();
  }, { times: 1 });
  await page.goto(base);
  const home = page.getByRole("heading", { name: "Your local workspace.", exact: true });
  await home.waitFor({ timeout: 60000 });
  if (accessibility) {
    await page.keyboard.press(useWebKit && process.platform === "darwin" ? "Alt+Tab" : "Tab");
    assert.equal(await focused(page.getByRole("link", { name: "Skip to main content" })), true);
    await page.keyboard.press("Enter");
    assert.equal(await focused(page.locator("#main")), true);
    await go(page, "Vault");
    await page.goBack();
    assert.equal(await focused(page.locator("#main")), true);
    await page.goForward();
    assert.equal(await focused(page.locator("#main")), true);
    await go(page, "Home");
    console.log("Keyboard skip and Back/Forward focus passed");
  }
  await screenshot(page, "02-home-1440");
  if (!baseline) {
    const fonts = await page.evaluate(async () => {
      const samples = [["Newsreader", "Fieldwork"], ["Figtree", "Fieldwork"], ["Fieldwork icons", "\ue0f5"]];
      return Promise.all(samples.map(async ([family, sample]) => {
        const faces = await document.fonts.load('400 15px "' + family + '"', sample);
        return [family, faces.map(face => face.status)];
      }));
    });
    assert.deepEqual(fonts, [["Newsreader", ["loaded"]], ["Figtree", ["loaded"]], ["Fieldwork icons", ["loaded"]]]);
    console.log("Local cover and workspace fonts loaded from the laptop service");
  }
  const open = page.getByRole("link", { name: "Open Sales & Market", exact: true });
  await open.hover();
  await page.waitForTimeout(170);
  await screenshot(page, "03-home-hover");
  await page.mouse.down();
  await page.waitForTimeout(170);
  await screenshot(page, "04-home-pressed");
  if (!baseline) {
    assert.notDeepEqual(await readFile(join(output, "03-home-hover.png")), await readFile(join(output, "04-home-pressed.png")));
  }
  await page.mouse.up();
  await go(page, "Home");
  await page.keyboard.press("Tab");
  await screenshot(page, "05-home-keyboard");
  await page.mouse.move(0, 0);
  for (const width of [1920, 1200, 980, 881, 768, 681, 520, 390, 360, ...(fresh ? [320, 1024, 1030] : [])]) {
    await resize(page, width, width > 520 ? 900 : 844);
    await widthCheck(page, "Home " + width);
    if ([1920, 768, 390, 320].includes(width)) await screenshot(page, "06-home-" + width);
    if (!baseline) {
      const clipped = await nav(page).locator("a:visible").evaluateAll(links =>
        links.filter(link => link.getBoundingClientRect().right > innerWidth).map(link => link.textContent));
      assert.deepEqual(clipped, [], "visible navigation fits");
      if (width === 390) {
        assert.ok((await open.boundingBox()).y < 400, "primary call to action fits near top");
        assert.ok((await nav(page).boundingBox()).height < 100, "narrow nav fits within two rows");
      }
    }
  }
  await resize(page, 1440);
  await go(page, "Review queue");
  await screenshot(page, "07-queue-empty");
  await go(page, "Sales & Market");
  await screenshot(page, "08-session-closed");
  await page.locator("#account").selectOption({ label: "Fenwick Supply" });
  const startSession = page.getByRole("button", { name: "Start session", exact: true });
  // Keep focus off buttons so a native Space activation cannot mask the app shortcut behavior.
  await page.locator("#main").focus();
  await page.keyboard.press("Control+Alt+Space");
  assert.ok(await startSession.isVisible(), "Control+Option+Space is not a global session shortcut");
  await startSession.focus();
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: "End session", exact: true }).waitFor();
  if (accessibility) assert.equal(await focused(page.locator("#composer")), true);
  await screenshot(page, "09-session-active");
  if (accessibility) {
    const contrast = await page.getByRole("button", { name: "Follow-up", exact: true }).evaluate(el => {
      const css = getComputedStyle(el);
      const luminance = color => color.match(/\d+(?:\.\d+)?/g).slice(0, 3)
        .map(channel => Number(channel) / 255)
        .map(value => value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4)
        .reduce((sum, value, i) => sum + value * [0.2126, 0.7152, 0.0722][i], 0);
      if (css.borderTopColor.startsWith("rgba")) return 0;
      return (luminance(css.backgroundColor) + 0.05) / (luminance(css.borderTopColor) + 0.05);
    });
    assert.ok(contrast >= 3, "visible composer preset boundary meets 3:1 contrast");
    console.log("Composer preset boundary contrast", contrast.toFixed(2));
  }
  await resize(page, 390, 844);
  await widthCheck(page, "Active composer 390");
  await screenshot(page, "10-session-mobile");
  if (!baseline) {
    const run = await page.getByRole("button", { name: "Run request", exact: true }).boundingBox();
    assert.ok(run && run.y >= 0 && run.y + run.height <= page.viewportSize().height,
      "Run request fits in the first phone viewport");
  }
  await resize(page, 1440);
  if (challenge) {
    const prepare = page.getByRole("button", { name: "Prepare for this account", exact: true });
    const composer = page.locator("#composer");
    const previousPrompt = await composer.inputValue();
    const pending = await prepare.evaluate(button => {
      button.click();
      button.click();
      return [
        button.getAttribute("aria-disabled"),
        document.querySelector('[data-action="run"]').getAttribute("aria-disabled"),
        document.querySelector("#request-feedback").textContent,
      ];
    });
    assert.deepEqual(pending.slice(0, 2), ["true", "true"]);
    assert.match(pending[2], /Researching this account/);
    await page.locator("#research-heading").waitFor();
    await page.waitForFunction(() => document.activeElement.id === "research-heading");
    assert.equal(await composer.inputValue(), previousPrompt);
    assert.match(await page.locator("#notebook summary").first().innerText(), /2 entries/);
    console.log("Account research processed one request, preserved the composer and focused the result");
  }
  await go(page, "Connections");
  await page.getByRole("button", { name: "Pause sync", exact: true }).click();
  await page.getByRole("button", { name: "Resume sync", exact: true }).waitFor();
  await go(page, "Sales & Market");
  const composer = page.locator("#composer");
  await composer.fill("Create a sales deck for the partner meeting.");
  await composer.press(process.platform === "darwin" ? "Meta+Enter" : "Control+Enter");
  const draft = page.locator("#recent-drafts .draft-cell button").first();
  await draft.waitFor();
  await screenshot(page, "11-session-drafting");
  await page.waitForFunction(async () => {
    const state = await (await fetch("/api/state?view=desktop")).json();
    const job = state.jobs.find(job => job.kind === "deck");
    return ["ready", "blocked"].includes(job?.stage);
  }, null, { polling: 250, timeout: 30000 });
  await go(page, "Review queue");
  await screenshot(page, "12-queue-offline");
  const trigger = page.locator("#queue-content .draft-cell button").first();
  await trigger.click();
  const dialog = page.getByRole("dialog");
  const approve = dialog.locator('[data-action="approve"]');
  await approve.waitFor();
  assert.equal(await approve.isEnabled(), false);
  if (accessibility) {
    assert.equal(await focused(dialog.locator("#modal-title")), true);
    assert.match(await dialog.ariaSnapshot(), /dialog "Draft review .*sales presentation"/);
  }
  await screenshot(page, "13-review-top");
  const jump = dialog.locator('[data-action="jump-evidence"]');
  await jump.focus();
  await page.keyboard.press("Enter");
  if (!baseline) {
    const box = await page.locator("#review-evidence summary").boundingBox();
    const toolbar = await page.locator(".modalbar").boundingBox();
    assert.ok(box.y >= toolbar.y + toolbar.height, "focused evidence is below sticky toolbar");
    assert.equal(await page.locator("#review-evidence summary").evaluate(el => el === document.activeElement), true);
    console.log("Evidence heading visible below toolbar", box.y, toolbar.y + toolbar.height);
  }
  await screenshot(page, "14-review-evidence");
  const citation = dialog.locator('button[data-action="source"][data-return-job]').filter({ visible: true }).first();
  await citation.click();
  await screenshot(page, "15-source-inspection");
  if (accessibility) assert.equal(await focused(dialog.locator("#modal-title")), true);
  await page.getByRole("button", { name: "Back to draft", exact: true }).click();
  await approve.waitFor();
  if (accessibility) assert.equal(await focused(citation), true);
  await page.keyboard.press("Escape");
  await dialog.waitFor({ state: "hidden" });
  await page.waitForFunction(() => document.querySelector("#queue-content .draft-cell button") === document.activeElement);
  await resize(page, 390, 844);
  if (!baseline) {
    const status = page.locator("#queue-content .table tbody td:last-child .badge").first();
    for (const width of [320, 390]) {
      await resize(page, width, 844);
      const box = await status.boundingBox();
      assert.ok(box.width > 85 && box.height <= 55, "phone queue status stays readable");
    }
    await screenshot(page, "16-queue-mobile");
    if (accessibility) {
      const table = await page.getByRole("table", { name: /drafts$/ }).ariaSnapshot();
      assert.match(table, /Account: Fenwick Supply/);
    }
    console.log("Queue status fits at 320 and 390 pixels");
  }
  await trigger.click();
  await widthCheck(page, "Draft review 390");
  if (!baseline) {
    assert.equal(await dialog.evaluate(el => el.scrollTop), 0, "reopened draft starts at title");
    assert.equal(await dialog.evaluate(el => getComputedStyle(el).opacity), "1", "document stays opaque on entry");
    assert.equal(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth), true);
  }
  await screenshot(page, "16-review-mobile");
  if (accessibility) {
    const focusAfterClose = await page.evaluate(async () => {
      const modal = document.querySelector("#modal");
      const closed = new Promise(resolve => modal.addEventListener("close", resolve, { once: true }));
      modal.close();
      document.querySelector("#filter").focus();
      await closed;
      return document.activeElement.id;
    });
    assert.equal(focusAfterClose, "filter", "deferred close leaves newer keyboard focus alone");
    console.log("Deferred dialog close preserved newer keyboard focus");
  } else {
    await page.keyboard.press("Escape");
  }
  if (challenge) {
    await resize(page, 320, 500);
    await page.locator("#filter").selectOption("Rejected");
    const reset = page.getByRole("button", { name: "Show all drafts", exact: true });
    await reset.focus();
    await page.keyboard.press("Enter");
    assert.equal(await page.locator("#filter").inputValue(), "All");
    assert.equal(await page.locator("#filter").evaluate(el => el === document.activeElement), true);
    await trigger.click();
    await dialog.getByRole("button", { name: "Review actions", exact: true }).click();
    const title = dialog.getByRole("heading", { name: "Review actions", exact: true });
    assert.equal(await title.evaluate(el => el === document.activeElement), true);
    await dialog.getByRole("button", { name: "Edit", exact: true }).click();
    await dialog.getByRole("textbox", { name: "Draft text" }).waitFor();
    await screenshot(page, "16-edit-mobile-short");
    await dialog.getByRole("button", { name: "Cancel", exact: true }).click();
    await approve.waitFor();
    if (accessibility) assert.equal(await focused(dialog.getByRole("button", { name: "Edit", exact: true })), true);
    assert.equal(await approve.isEnabled(), false);
    const reject = dialog.getByRole("button", { name: "Reject", exact: true });
    await reject.click();
    await dialog.getByRole("heading", { name: "Reject this draft?" }).waitFor();
    await screenshot(page, "16-reject-mobile-short");
    await page.keyboard.press("Escape");
    await reject.waitFor();
    assert.equal(await focused(reject), true);
    await reject.click();
    await dialog.getByRole("button", { name: "Reject draft", exact: true }).click();
    await dialog.getByText("Rejected", { exact: true }).waitFor();
    assert.equal(await approve.count(), 0);
    await page.keyboard.press("Escape");
    console.log("320×500 challenge: filter reset, review jump, edit/cancel, offline approval and reject confirmation");
  }
  await resize(page, fresh ? 320 : 768, fresh ? 620 : 900);
  await go(page, "Vault");
  await widthCheck(page, "Vault narrow");
  await screenshot(page, "17-vault-narrow");
  await resize(page, 1440);
  await screenshot(page, "18-vault");
  if (accessibility) {
    const sources = page.locator("#hits .source-card button");
    const showMore = page.getByRole("button", { name: "Show more notes" });
    while (await showMore.count()) {
      const next = await sources.count();
      await showMore.focus();
      await page.keyboard.press("Enter");
      assert.equal(await focused(sources.nth(next)), true);
      assert.ok(await sources.nth(next).evaluate(el => el.getBoundingClientRect().height >= 24));
    }
    console.log("Vault pagination focused each first newly revealed note");
  }
  const search = page.locator("#search");
  await search.fill("zzxqvpl9083");
  await search.press("Enter");
  await page.getByText("No matching vault notes.", { exact: false }).first().waitFor();
  await screenshot(page, "19-vault-no-results");
  if (!baseline) {
    await page.getByRole("button", { name: "Clear search and filters" }).click();
    assert.equal(await search.inputValue(), "");
    assert.equal(await search.evaluate(el => el === document.activeElement), true);
    if (accessibility) assert.match(await page.locator("#vault-status").textContent(), /notes?/);
  }
  await go(page, "Connections");
  await screenshot(page, "20-connections");
  await go(page, "Activity");
  await screenshot(page, "21-activity");
  await go(page, "Today");
  await page.getByText("No attention items found in the available sources.", { exact: true }).waitFor();
  await page.getByText("Source coverage", { exact: true }).click();
  await page.getByText("Google Calendar", { exact: true }).waitFor();
  await screenshot(page, "32-today-1440");
  await resize(page, 320, 844);
  await widthCheck(page, "Today 320");
  await screenshot(page, "32-today-320", true);

  const laptop = await browser.newPage({ viewport: { width: 1200, height: 830 }, reducedMotion: "reduce", bypassCSP: accessibility });
  listen(laptop);
  await laptop.goto(localURL);
  await laptop.getByRole("heading", { name: "Your local workspace.", exact: true }).waitFor();
  await screenshot(laptop, "22-laptop-home");
  await go(laptop, "Settings");
  await screenshot(laptop, "23-laptop-settings");
  await resize(laptop, 390, 500);
  await widthCheck(laptop, "Laptop Settings 390");
  await screenshot(laptop, "24-laptop-settings-mobile", true);
  await go(laptop, "Connections");
  await widthCheck(laptop, "Laptop Connections 390");
  await screenshot(laptop, "25-laptop-connections-mobile");
  if (accessibility) {
    const buttons = laptop.getByRole("button", { name: /^Set up · / });
    const names = await buttons.evaluateAll(nodes => nodes.map(node => node.getAttribute("aria-label")));
    assert.ok(names.length > 1);
    assert.equal(new Set(names).size, names.length);
    console.log("Connector setup buttons have distinct accessible names", names.length);
  }
  await go(laptop, "Sales & Market");
  await screenshot(laptop, "26-laptop-empty-session");
  await laptop.getByRole("button", { name: "Start session", exact: true }).click();
  await laptop.getByRole("button", { name: "Run request", exact: true }).waitFor();
  assert.equal(await laptop.getByRole("button", { name: "Run request", exact: true }).isEnabled(), false);
  if (!baseline) {
    assert.equal(await laptop.locator("#main").evaluate(el => el.getAnimations({ subtree: true }).length), 0);
    const composer = laptop.locator("#composer");
    await composer.fill("Capture this private field note.");
    let releaseRequest;
    const release = new Promise(resolve => { releaseRequest = resolve; });
    let requests = 0;
    await laptop.route("**/api/action*", async route => {
      if (route.request().postDataJSON()?.action === "request") {
        requests += 1;
        await release;
      }
      await route.continue();
    });
    const save = laptop.getByRole("button", { name: "Save as note", exact: true });
    await save.focus();
    await laptop.keyboard.press("Enter");
    try {
      await laptop.getByText("Processing your request…").waitFor();
      assert.equal(await save.isEnabled(), false);
      if (accessibility) assert.equal(await focused(save), true);
      await composer.fill("Second keyboard input while saving.");
      await composer.press(process.platform === "darwin" ? "Meta+Enter" : "Control+Enter");
      await screenshot(laptop, "27-laptop-request-pending");
    } finally {
      releaseRequest();
    }
    await laptop.getByText("Processing your request…").waitFor({ state: "hidden" });
    assert.equal(requests, 1, "holding an action does not allow duplicate submission");
    assert.equal(await composer.inputValue(), "Second keyboard input while saving.");
    await screenshot(laptop, "28-laptop-request-complete");
    await laptop.unroute("**/api/action*");
    let failNext = true;
    await laptop.route("**/api/action*", async route => {
      if (failNext && route.request().postDataJSON()?.action === "request") {
        failNext = false;
        return route.fulfill({
          status: 503, json: { error: "The local service is busy. Try again." },
        });
      }
      await route.continue();
    });
    await save.click();
    const feedback = laptop.locator("#request-feedback");
    await feedback.getByText("The local service is busy. Try again.", { exact: true }).waitFor();
    assert.equal(await composer.inputValue(), "Second keyboard input while saving.");
    assert.equal(await feedback.getByText("Saved to the session notebook.").count(), 0);
    await screenshot(laptop, "29-laptop-request-failed");
    await save.click();
    await feedback.getByText("Saved to the session notebook.", { exact: true }).waitFor();
    await screenshot(laptop, "30-laptop-request-retried");
    console.log("Held request deduplicated; simulated service error replaced old success and retry saved the prompt");
    if (fresh) {
      const retry = await browser.newPage({ viewport: { width: 390, height: 600 }, reducedMotion: "reduce", bypassCSP: accessibility });
      listen(retry);
      await retry.route("**/api/state?view=desktop", route => route.fulfill({
        status: 503, json: { error: "Workspace temporarily unavailable." },
      }), { times: 1 });
      await retry.goto(localURL);
      await retry.getByRole("alert").getByText("Workspace temporarily unavailable.").waitFor();
      await screenshot(retry, "31-laptop-startup-error");
      await retry.getByRole("button", { name: "Try again", exact: true }).focus();
      await retry.keyboard.press("Enter");
      await retry.getByRole("heading", { name: "Your local workspace.", exact: true }).waitFor();
      if (accessibility) assert.equal(await focused(retry.locator("#main")), true);
    }
  }
  if (challenge) {
    const linked = await browser.newPage({ viewport: { width: 320, height: 500 }, reducedMotion: "reduce" });
    listen(linked);
    await linked.route("**/api/state?view=desktop", async route => {
      const response = await route.fetch();
      const data = await response.json();
      data.compact = false;
      data.entities.unshift(
        { id: "first-note", title: "First long note", body: "A field note. ".repeat(250) + "\n\n[[second-note]]" },
        { id: "second-note", title: "Second long note", body: "A different field note. ".repeat(250) },
      );
      await route.fulfill({ response, json: data });
    }, { times: 1 });
    await linked.goto(localURL + "#vault");
    await linked.getByRole("button", { name: "First long note", exact: true }).click();
    const note = linked.getByRole("dialog");
    await note.getByRole("button", { name: "Second long note", exact: true }).click();
    const title = note.getByRole("heading", { name: "Second long note", exact: true });
    assert.equal(await focused(title), true);
    assert.equal(await note.evaluate(el => el.scrollTop), 0);
    console.log("Opening a related vault note reset the dialog scroll and focused its title");
    await linked.close();
  }
  assert.deepEqual(errors, []);
  assert.deepEqual(accessibilityFailures, [], JSON.stringify(accessibilityFailures, null, 2));
  console.log("Headless visuals: loading, focus, press, resize, session, draft, review, source return, search and workspace settings.");
} finally {
  await browser?.close();
  for (const { child } of children) child.kill();
  await Promise.all(children.map(({ exited }) => exited));
  await rm(data, { force: true, recursive: true });
}
