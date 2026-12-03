import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const source = readFileSync(new URL("../public/app.js", import.meta.url), "utf8");
const code = source.slice(source.indexOf("function traceText("), source.indexOf("function jobTrace("));
const context = vm.createContext({
  esc: (value) => String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;"),
  titleCase: (value) => String(value ?? "").replace(/\b\w/g, (letter) => letter.toUpperCase()),
  labels: {},
  stamp: (value) => value || "",
  inspectionAttrs: (kind, job, call) => `data-inspection="${kind}" data-id="${job}" data-destination="${call}"`,
});
vm.runInContext(code, context);

test("renders array critics and historic object scores without object coercion", () => {
  const rows = [
    { stage: "critics", model: "ollama:gemma4:26b", scores: [
      { criterion: "Evidence", section: "Scope", passed: false, score: 0, issues: ["Use the approved note."] },
      { criterion: "Structure", passed: true, score: 1 },
    ] },
    { stage: "writer fallback", detail: "Model timed out.", scores: { grounded: 0.95 }, revision_of: "Earlier copy" },
  ];
  const display = context.traceBody(rows, "job-a");
  assert.match(display, /Evidence<\/strong> · Scope · 0\.00 · Needs review/);
  assert.match(display, /Structure<\/strong> · 1\.00 · Pass/);
  assert.match(display, /Use the approved note/);
  assert.match(display, /ollama:gemma4:26b/);
  assert.match(display, /Grounded<\/strong> · 0\.95/);
  assert.match(display, /Model timed out/);
  assert.match(display, /Earlier copy/);
  assert.doesNotMatch(display, /\[object Object\]/);
});

test("shows model details before lazily disclosing escaped prompt and response", () => {
  const summary = context.traceBody([], "job-a", [{ id: "call-b", role: "writer", model: "gemma4:26b", phase: "drafting", outcome: "resumed", revision: "digest-c", revision_observed: true, seconds: 1.2 }]);
  assert.match(summary, /data-inspection="inference" data-id="job-a" data-destination="call-b"/);
  assert.match(summary, /Writer · gemma4:26b · Resumed · 1\.20 s/);
  assert.match(summary, /Model revision · digest-c/);
  const details = context.inferenceBody({ request: { prompt: "<script>Raw prompt</script>", system: "System directions" }, response: "Model response body" });
  assert.match(details, /&lt;script&gt;Raw prompt&lt;\/script&gt;/);
  assert.doesNotMatch(details, /<script>/);
  assert.match(details, /System instructions/);
  assert.match(details, /Model response body/);
});

test("opens a current vault note without a draft or previously loaded trace", async () => {
  const note = { id: "source-a", title: "Meeting notes", body: "Confirm the trial." };
  let shown;
  const vaultContext = vm.createContext({
    loadedJob: null, loadedTrace: null, inspectionSequence: 0, state: { compact: true },
    records: () => [note], entities: () => [], inspect: async () => note,
    externalURL: () => "", esc: String, markdown: String, $: () => ({}),
    openModal: (type, label, html) => { shown = { type, label, html }; },
  });
  vm.runInContext(source.slice(source.indexOf("async function source("), source.indexOf("function toText(")), vaultContext);
  await vaultContext.source(note.id);
  assert.equal(shown.type, "source");
  assert.match(shown.html, /Meeting notes/);
  assert.match(shown.html, /Confirm the trial/);
});

test("the draft editor preserves literal wiki links while mapping numbered citations to source IDs", () => {
  const draft = "Original [[1]], [[src-a]], and [[src-b]]. Keep [[legacy|Earlier notes]].";
  const editor = vm.createContext({});
  vm.runInContext(source.slice(source.indexOf("function editorSources("), source.indexOf("function editDraft(")), editor);
  const sources = editor.editorSources({ body: draft, pack: [{ id: "src-a" }, { id: "src-b" }] });
  const displayed = editor.mapEditorCitations(draft, sources, false);
  assert.equal(displayed, "Original [[1]], [[#1]], and [[2]]. Keep [[legacy|Earlier notes]].");
  assert.equal(editor.mapEditorCitations(displayed, sources, true), draft);
  assert.equal(editor.mapEditorCitations("Updated [[2]].", sources, true), "Updated [[src-b]].");
});
