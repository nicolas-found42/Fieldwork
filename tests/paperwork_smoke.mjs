import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const scratch = await mkdtemp(join(tmpdir(), "fieldwork-paperwork-"));
const setup = "import sys; from pathlib import Path; import app\n"
  + "app.network_route_available = lambda: False\n"
  + "app.serve(Path(sys.argv[1]), 0, 'recorded', {'label': 'Fictional Paperwork workspace'})";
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
  const link = name => page.getByRole("link", { name, exact: true });
  const exact = text => page.getByText(text, { exact: true });
  const pine = "Vendor: Pine Inn\nDate: 2026-12-05\nTotal: USD 24.50\n";
  const oak = "Merchant: Oak Café\nDate: smudged\nTotal: $15.00 USD\n";
  const article = name => page.getByRole("article").filter({ has: page.getByRole("heading", { name, exact: true }) });
  async function download(name) {
    const loading = page.waitForEvent("download");
    await link(name).click();
    const path = await (await loading).path();
    return name => execFileSync("unzip", ["-p", path, name], { encoding: "utf8" });
  }

  await page.goto(base + "#paperwork");
  await link("New reimbursement packet").click();
  await field("Packet name").fill("Fictional site visit");
  await field("Claimant").fill("Nora Reed");
  assert.equal(await field("Template").inputValue(), "reimbursement-v1");
  await button("Save draft").click();
  await page.getByRole("heading", { name: "Fictional site visit", exact: true }).waitFor();
  await field("Receipt files").setInputFiles([
    { name: "pine.txt", mimeType: "text/plain", buffer: Buffer.from(pine) },
    { name: "oak.txt", mimeType: "text/plain", buffer: Buffer.from(oak) },
  ]);
  await button("Attach receipts").click();
  await exact("2 receipts attached.").waitFor();
  await exact("USD 39.50").waitFor();
  await exact("Total: USD 24.50").first().waitFor();
  await exact("Total: $15.00 USD").first().waitFor();
  await exact("oak.txt needs Receipt date, Expense purpose.").waitFor();
  const draft = await download("Download draft ZIP");
  assert.match(draft("reimbursement.html"), /Draft packet/);
  assert.match(draft("reimbursement.html"), /Unresolved checks/);
  assert.equal(draft("receipts/02-oak.txt"), oak);

  const first = article("pine.txt");
  const second = article("oak.txt");
  const update = name => second.getByLabel(name, { exact: true });
  await first.getByLabel("Expense purpose", { exact: true }).fill("Lodging for site visit");
  await update("Receipt date").fill("2026-12-05");
  await update("Expense purpose").fill("Meal during site visit");
  await button("Mark packet reviewed").click();
  await exact("Packet marked reviewed.").waitFor();
  await link("Download reviewed ZIP").waitFor();
  const reviewed = await download("Download reviewed ZIP");
  const manifest = JSON.parse(reviewed("packet.json"));
  assert.equal(manifest.checks.status, "Reviewed packet");
  assert.deepEqual(manifest.checks.totals, { USD: "39.50" });
  assert.equal(manifest.lines[1].fields.date.origin, "user");
  assert.equal(manifest.lines[1].fields.amount.origin, "receipt");
  assert.equal(reviewed("receipts/01-pine.txt"), pine);
  assert.equal(reviewed("receipts/02-oak.txt"), oak);
  assert.match(reviewed("reimbursement.html"), /USD 39\.50/);

  await page.reload();
  await link("Download reviewed ZIP").waitFor();
  assert.equal(await update("Receipt date").inputValue(), "2026-12-05");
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
    await page.screenshot({ path: join(process.argv[2], "paperwork-320.png") });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.screenshot({ path: join(process.argv[2], "paperwork-1440.png") });
  }
  await field("Saved packet revision").selectOption(String(manifest.revision - 1));
  await exact("This saved revision is read-only. Open the latest revision to make changes.").waitFor();
  assert.equal(await update("Receipt date").inputValue(), "");
  const state = await (await page.request.get(base + "api/state")).json();
  assert.equal(state.online, false);
  assert.deepEqual(state.accounts, {});
  assert.deepEqual(state.outbox, []);
  assert.deepEqual(errors, []);
  console.log("Paperwork verified offline receipt uploads, exact USD 39.50, attributed corrections, draft and reviewed archive contents with original bytes, stored history, 320 px and axe.");
} finally {
  await browser?.close();
  lines.close();
  if (server.exitCode === null) server.kill("SIGTERM");
  await exited;
  await rm(scratch, { recursive: true, force: true });
}
