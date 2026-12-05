import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";

const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const scratch = await mkdtemp(join(tmpdir(), "fieldwork-practice-browser-"));
const microphone = join(scratch, "tone.wav");
const rate = 48000;
const wav = Buffer.alloc(44 + rate * 2);
wav.write("RIFF");
wav.writeUInt32LE(wav.length - 8, 4);
wav.write("WAVEfmt ", 8);
wav.writeUInt32LE(16, 16);
wav.writeUInt16LE(1, 20);
wav.writeUInt16LE(1, 22);
wav.writeUInt32LE(rate, 24);
wav.writeUInt32LE(rate * 2, 28);
wav.writeUInt16LE(2, 32);
wav.writeUInt16LE(16, 34);
wav.write("data", 36);
wav.writeUInt32LE(rate * 2, 40);
for (let sample = 0; sample < rate; sample++) {
  wav.writeInt16LE(Math.round(6500 * Math.sin(2 * Math.PI * 960 * sample / rate)), 44 + sample * 2);
}
await writeFile(microphone, wav);
const server = spawn(process.env.PYTHON || "python3", ["tests/practice_walkthrough.py", "--simulate-dictation"], {
  stdio: ["ignore", "pipe", "inherit"],
});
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
  browser = await chromium.launch({
    headless: true,
    args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream", `--use-file-for-fake-audio-capture=${microphone}`],
  });
  const page = await browser.newPage({
    viewport: { width: 320, height: 844 }, reducedMotion: "reduce", colorScheme: "dark",
    bypassCSP: !!process.env.AXE_PATH, permissions: ["microphone"],
  });
  page.setDefaultTimeout(12000);
  const errors = [];
  page.on("pageerror", error => errors.push(String(error)));
  const button = name => page.getByRole("button", { name, exact: true });
  const field = name => page.getByLabel(name, { exact: true });
  const exact = label => page.getByText(label, { exact: true });
  const attempt = number => page.getByRole("article").filter({
    has: page.getByRole("heading", { name: `Attempt ${number}`, exact: true }),
  });
  await page.goto(base + "#practice");
  await exact("Fictional documents. Dictation uses a simulated transcript.").waitFor();
  await page.getByRole("link", { name: "New exercise", exact: true }).click();
  await field("Exercise name").fill("Restart and verify");
  await field("Document to add").selectOption({ label: "Fictional equipment troubleshooting · Local folders" });
  await button("Add document").click();
  await field("Question").fill("How long does the spare battery run?");
  await button("Prepare rubric").click();
  await exact("The captured materials do not establish an answer to this question. Replace the question or add a document.").waitFor();
  await field("Question").fill("");
  await button("Prepare rubric").click();
  await field("I reviewed the question and the selected criteria").check();
  await button("Save exercise").click();
  await page.getByRole("heading", { name: "Restart and verify", exact: true }).waitFor();
  const url = page.url();

  await field("Your answer").fill("I would reboot the equipment.");
  await field("I reviewed this answer before evaluation").check();
  await button("Evaluate answer").click();
  await attempt(1).getByText("Supported", { exact: true }).waitFor();
  await attempt(1).getByText("Missing", { exact: true }).waitFor();
  await attempt(1).getByText("Verify that the status light turns green.", { exact: true }).waitFor();
  await attempt(1).getByRole("button", { name: "Retry criterion 2", exact: true }).click();
  await button("Dictate answer").click();
  await exact("Microphone on. Stop recording when you finish.").waitFor();
  await page.waitForTimeout(600);
  await button("Stop microphone").click();
  await exact("Check and correct the transcript before evaluation.").waitFor();
  const transcript = field("Answer or transcript");
  assert.equal(await transcript.inputValue(), "I would reboot the generator.");
  assert.equal(await attempt(2).count(), 0);
  await transcript.fill("Check that the status light is green.");
  await field("I reviewed this answer before evaluation").check();
  await button("Evaluate answer").click();
  await attempt(2).getByText("Supported", { exact: true }).waitFor();
  await attempt(2).getByText(/Reviewed dictation\s+· Retry of attempt 1/).waitFor();
  await attempt(2).getByText("Check that the status light is green.", { exact: true }).first().waitFor();
  await page.reload();
  await attempt(1).getByText("Missing", { exact: true }).waitFor();
  await attempt(2).getByText("Supported", { exact: true }).waitFor();
  assert.equal(page.url(), url);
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
    await page.screenshot({ path: join(process.argv[2], "practice-320.png") });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.screenshot({ path: join(process.argv[2], "practice-1440.png") });
  }

  await button("Revise question or materials").click();
  await button("Prepare rubric").click();
  await page.getByRole("checkbox", { name: /Restart the equipment/ }).uncheck();
  await field("I reviewed the question and the selected criteria").check();
  await button("Save exercise").click();
  await exact("No attempts for this version yet.").waitFor();
  await field("Question, rubric and materials version").selectOption("1");
  await attempt(1).getByText("Missing", { exact: true }).waitFor();
  await attempt(2).getByText("Supported", { exact: true }).waitFor();
  const state = await (await page.request.get(base + "api/state")).json();
  assert.equal(state.online, false);
  assert.equal(state.session, null);
  assert.deepEqual(state.accounts, {});
  assert.deepEqual(state.outbox, []);
  assert.deepEqual(errors, []);
  console.log("Practice verified the offline typed exercise and cited omission, a focused retry using corrected simulated dictation, reload, separate rubric versions, 320 px and axe.");
} finally {
  await browser?.close();
  lines.close();
  if (server.exitCode === null) server.kill("SIGTERM");
  await exited;
  await rm(scratch, { recursive: true, force: true });
}
