import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const scratch = await mkdtemp(join(tmpdir(), "fieldwork-travel-"));
const setup = `
import sys
from pathlib import Path
import app
sys.path.insert(0, 'tests')
from test_travel import load_mail
from desk import Desk
class FixtureDesk(Desk):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        load_mail(self)
app.Desk = FixtureDesk
app.network_route_available = lambda: False
app.serve(Path(sys.argv[1]), 0, 'recorded', {'label': 'Fictional Travel workspace'})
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
  const exact = text => page.getByText(text, { exact: true });
  const hotel = "Hotel: Harbor Hotel\nAddress: 7 Wharf Road\nConfirmation: HOTEL07\n"
    + "Check-in: 2026-12-07 3:30 PM Asia/Tokyo\nCheck-out: 2026-12-10 10:00 Asia/Tokyo\n"
    + "Check-in instructions: Bring the booking reference to the front desk.\n";

  await page.goto(base + "#travel");
  await page.getByRole("link", { name: "New trip", exact: true }).click();
  await field("Trip name").fill("Fictional Tokyo visit");
  await button("Save trip").click();
  await page.getByRole("heading", { name: "Fictional Tokyo visit", exact: true }).waitFor();
  await field("Source to attach").selectOption({ label: "FW 231 confirmation · Gmail" });
  await button("Attach cached confirmation").click();
  await exact("Cached confirmation attached.").waitFor();
  await field("Saved confirmation file").setInputFiles({
    name: "hotel-booking.txt", mimeType: "text/plain", buffer: Buffer.from(hotel),
  });
  await button("Attach file").click();
  await exact("Confirmation file attached.").waitFor();
  await exact("Departure · 2026-12-05 · 23:45 · America/Los_Angeles").waitFor();
  await exact("Arrival · Unresolved · 05:50 · Asia/Tokyo").waitFor();
  await exact("Check-in · 2026-12-07 · 15:30 · Asia/Tokyo").waitFor();
  await exact("Edit flight details").click();
  const citation = page.locator("#trip-0-arrival_date + details");
  await citation.locator("summary").click();
  await citation.getByText("Arrival: 12/07/2026 05:50 Asia/Tokyo", { exact: true }).waitFor();
  await field("Arrival date").fill("2026-12-07");
  await button("Save trip").click();
  await exact("Trip saved.").waitFor();
  await exact("Arrival · 2026-12-07 · 05:50 · Asia/Tokyo").waitFor();
  await button("Prepare offline pack").click();
  await exact("Offline pack prepared.").waitFor();
  await page.reload();
  await exact("Offline pack ready").waitFor();
  await exact("Departure · 2026-12-05 · 23:45 · America/Los_Angeles").waitFor();
  await exact("Arrival · 2026-12-07 · 05:50 · Asia/Tokyo").waitFor();
  await exact("FW 231 confirmation").click();
  await page.getByRole("link", { name: "Download saved snapshot", exact: true }).waitFor();
  await exact("hotel-booking.txt").click();
  await page.getByRole("link", { name: "Download original document", exact: true }).waitFor();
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
    await page.screenshot({ path: join(process.argv[2], "travel-320.png") });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.screenshot({ path: join(process.argv[2], "travel-1440.png") });
  }
  const loading = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download trip pack", exact: true }).click();
  const archive = await (await loading).path();
  const unpack = name => execFileSync("unzip", ["-p", archive, name], { encoding: "utf8" });
  const itinerary = JSON.parse(unpack("itinerary.json"));
  const [flight, stay] = itinerary.entries;
  assert.ok(itinerary.ready && itinerary.checked);
  assert.equal(flight.fields.departure_date.value, "2026-12-05");
  assert.equal(flight.fields.arrival_date.value, "2026-12-07");
  assert.equal(flight.fields.arrival_date.origin, "user");
  assert.equal(flight.fields.arrival_date.candidates[0].raw, "12/07/2026");
  assert.equal(stay.fields.checkin_zone.value, "Asia/Tokyo");
  assert.match(unpack(itinerary.document_paths[itinerary.sources[0].id]), /12\/07\/2026/);
  assert.equal(unpack(itinerary.document_paths[itinerary.sources[1].id]), hotel);
  assert.match(unpack("arrival-brief.txt"), /Bring the booking reference to the front desk/);
  const state = await (await page.request.get(base + "api/state")).json();
  assert.equal(state.online, false);
  assert.deepEqual(state.accounts, {});
  assert.deepEqual(state.outbox, []);
  assert.deepEqual(errors, []);
  console.log("Travel verified a cached Gmail confirmation and original hotel file, distinct overnight dates and local zones, an attributed arrival-date correction, offline reload and ZIP evidence, 320 px and axe.");
} finally {
  await browser?.close();
  lines.close();
  if (server.exitCode === null) server.kill("SIGTERM");
  await exited;
  await rm(scratch, { recursive: true, force: true });
}
