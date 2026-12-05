import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const scratch = await mkdtemp(join(tmpdir(), "fieldwork-data-lab-"));
const offline = "import sys; from pathlib import Path; import app\n"
  + "app.network_route_available = lambda: False\n"
  + "app.serve(Path(sys.argv[1]), 0, 'recorded', {'label': 'Fictional Data Lab workspace'})";
const server = spawn(process.env.PYTHON || "python3", [
  "-c", offline, scratch,
], { stdio: ["ignore", "pipe", "inherit"] });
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
  assert.ok(base, "The local workspace starts");
  browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({
    viewport: { width: 320, height: 844 }, reducedMotion: "reduce", colorScheme: "dark",
    bypassCSP: !!process.env.AXE_PATH,
  });
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on("pageerror", error => errors.push(String(error)));
  const button = name => page.getByRole("button", { name, exact: true });
  const link = name => page.getByRole("link", { name, exact: true });
  const input = name => page.getByLabel(name, { exact: true });
  const purchase = "ID,Vendor,Amount\n1,A,10.00\n1,A,15.00\n3,B,15.00\n";
  const shipments = "Delivery,Status\n1,Shipped\n1,Pending\n2,Queued\n";
  const upload = async (i, name, text) => {
    await page.locator("#lab-file-" + i).setInputFiles({ name, mimeType: "text/csv", buffer: Buffer.from(text) });
    await page.getByText(name, { exact: true }).first().waitFor();
  };
  const result = page.getByRole("region", { name: "Analysis result", exact: true });
  await page.goto(base + "#data-lab");
  await link("New analysis").click();
  await upload(0, "purchases.csv", purchase);
  await input("Analysis name").fill("Purchasing checks");
  await button("Read inputs").click();
  await input("Describe an operation").fill("sum Amount by Vendor");
  await button("Apply request").click();
  await result.getByText("25.00", { exact: true }).waitFor();
  await result.getByText("15.00", { exact: true }).waitFor();
  await result.getByText("2 lines", { exact: true }).click();
  await result.getByText(/Line 3 · 1 · A · 15.00/).waitFor();
  await page.getByRole("meter", { name: "A", exact: true }).waitFor();
  await button("Save analysis").click();
  await link("Download CSV").waitFor();
  const saved = page.url();

  const csvPending = page.waitForEvent("download");
  await link("Download CSV").click();
  const csv = await csvPending;
  assert.equal(await readFile(await csv.path(), "utf8"), "Vendor,Sum of Amount\r\nA,25.00\r\nB,15.00\r\n");
  const receiptPending = page.waitForEvent("download");
  await link("Download transformation record").click();
  const receipt = JSON.parse(await readFile(await (await receiptPending).path(), "utf8"));
  assert.equal(receipt.entry.sources[0].text, purchase);
  assert.equal(receipt.entry.settings.operation, "sum");
  assert.deepEqual(receipt.rows.map(row => row.left), [[2, 3], [4]]);

  await page.reload();
  await result.getByText("25.00", { exact: true }).waitFor();
  assert.equal(page.url(), saved);
  const nav = page.getByRole("navigation", { name: "Main navigation" });
  await nav.getByRole("link", { name: "Vault", exact: true }).click();
  await nav.locator("#workflow-nav > summary").click();
  await nav.getByRole("link", { name: "Data Lab", exact: true }).click();
  await result.getByText("25.00", { exact: true }).waitFor();
  await upload(1, "shipments.csv", shipments);
  await button("Read inputs").click();
  await input("Describe an operation").fill("reconcile ID with Delivery");
  await button("Apply request").click();
  await result.getByText("Duplicate key", { exact: true }).waitFor();
  await result.getByText("First input only", { exact: true }).waitFor();
  await result.getByText("Second input only", { exact: true }).waitFor();
  await result.getByText("4 lines", { exact: true }).click();
  await result.getByText(/Line 3 · 1 · Pending/).waitFor();
  console.log("CSV totals 25.00 and 15.00 matched the download and retained all source rows. Reconciliation kept 2×2 duplicate keys and both unmatched sides visible.");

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
    await page.screenshot({ path: join(process.argv[2], "data-lab-320.png"), fullPage: true });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.screenshot({ path: join(process.argv[2], "data-lab-1440.png"), fullPage: true });
  }
  await input("Describe an operation").fill("forecast tomorrow");
  await button("Apply request").click();
  await page.locator("#lab-error").filter({ hasText: "Try" }).waitFor();
  const state = await (await page.request.get(base + "api/state")).json();
  assert.equal(state.online, false);
  assert.deepEqual(state.accounts, {});
  assert.deepEqual(state.outbox, []);
  assert.deepEqual(errors, []);
  console.log("Data Lab import, save, reopen, downloads, 320 px, axe and unsupported-command errors passed in the isolated browser workspace.");
} finally {
  await browser?.close();
  lines.close();
  if (server.exitCode === null) server.kill("SIGTERM");
  await exited;
  await rm(scratch, { recursive: true, force: true });
}
