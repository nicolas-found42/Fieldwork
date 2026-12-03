"use strict";

import { VoiceSession } from "./voice-session.js";

const inBrowserDemo = document.documentElement.dataset.runtime === "browser";
const browserDesk = inBrowserDemo ? import("./browser-client.js") : null;
const $ = (selector) => document.querySelector(selector);
const escapeCharacters = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => escapeCharacters[char]);
const attr = (name, value) => `data-${name}="${esc(value)}"`;
const archive = ["approved", "rejected"];
const reviewable = ["ready", "blocked", "snoozed"];
const priorities = { high: 0, normal: 1, low: 2 };
const titleCase = (value) => String(value ?? "").replace(/(^|[ _-])(\w)/g, (_, prefix, letter) => `${prefix === "_" ? " " : prefix}${letter.toUpperCase()}`);
const labels = {
  queued: "Queued",
  planning: "Planning",
  retrieving: "Finding sources",
  drafting: "Drafting",
  critiquing: "Critiquing",
  revising: "Revising",
  verifying: "Verifying",
  ready: "Ready to review",
  blocked: "Approval blocked",
  approved: "Approved",
  rejected: "Rejected",
  snoozed: "Snoozed",
};
const draftExamples = {
  "Partner brief": "Draft a partner brief.",
  "White paper": "Draft a customer white paper.",
  "Sales presentation": "Draft a sales presentation.",
  "Messaging": "Draft messaging and positioning.",
  "Tasks": "Draft follow-up tasks.",
  "CRM note": "Draft a CRM note.",
};

let state;
let selected = "fenwick";
let promptText;
let view = "";
let queueFilter = "All";
let searchText = "";
let searchScope = "all";
let searchResults;
let sourceLimit = 12;
let sessionResponse;
let openJob;
let openRevision;
let modalType;
let modalTrigger;
let modalReturn;
let bulkSelection;
let pendingAccount;
let pollTimer;
let toastTimer;
let mutationCount = 0;
let writeQueue = Promise.resolve();
let voice;
let voiceStatus = "idle";
let sessionTransition;

const stamp = (date) => {
  const value = new Date(date);
  if (!date || Number.isNaN(value.valueOf())) return "";
  return value.toLocaleString([], {
    month: "short", day: "numeric", hour: "numeric", minute: "2-digit",
  });
};
const account = (key) => state.accounts[key] || { org: "Local workspace" };
const changes = (job) => job.changes || [];
const warnings = (job) => job.warnings || [];
const records = () => state.records || [];
const entities = () => state.entities || [];
const currentJob = () => state.jobs.find((job) => job.id === openJob);
const isRunning = (job) => !reviewable.includes(job.stage) && !archive.includes(job.stage);
const needsAttention = (job) => !archive.includes(job.stage)
  && (changes(job).length || job.stage === "blocked" || warnings(job).length);
const canApprove = (job) => job.stage === "ready" && state.online && !changes(job).length && !job.output?.delivery_issue;

function groupBy(values, pickKey) {
  const groups = new Map();
  for (const value of values) {
    const key = pickKey(value);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(value);
  }
  return groups;
}

function btn(label, action, cls = "", extra = "", disabled = false) {
  return `<button type="button" class="${cls}" data-action="${action}" ${extra} ${disabled ? "disabled" : ""}>${esc(label)}</button>`;
}

function badge(label, cls = "") {
  return `<span class="badge ${cls}">${esc(label)}</span>`;
}

function toast(message) {
  clearTimeout(toastTimer);
  $("#toast").textContent = message;
  $("#toast").classList.add("show");
  toastTimer = setTimeout(() => $("#toast").classList.remove("show"), 5000);
}

function status(job) {
  if (changes(job).length) return badge("Sources changed", "warn");
  if (job.stage === "ready" && warnings(job).length) return badge("Review findings", "warn");
  const cls = job.stage === "blocked" ? "warn" : job.stage === "ready" ? "" : "neutral";
  return badge(labels[job.stage] || titleCase(job.stage), cls);
}

function accountSelector(id) {
  return `<select id="${id}" aria-label="Account">${Object.entries(state.accounts).map(([key, item]) =>
    `<option value="${esc(key)}" ${key === selected ? "selected" : ""}>${esc(item.org)}</option>`,
  ).join("")}</select>`;
}

function connection() {
  return `${badge(state.online ? "Simulated connection" : "Offline", state.online ? "" : "neutral")}${btn(
    state.online ? "Go offline" : "Reconnect & sync", "connection", "small",
  )}`;
}

function top(title, description) {
  return `<div class="top"><div><h1>${esc(title)}</h1><p>${esc(description)}</p></div><div class="wrap" id="connection">${connection()}</div></div>`;
}

function jobSummary(job) {
  const text = (job.task_prompt || job.prompt || job.body || "").replace(/\s+/g, " ").trim();
  const excerpt = text.length > 112 ? `${text.slice(0, 109)}…` : text;
  return [stamp(job.created), excerpt].filter(Boolean).join(" · ");
}

function table(jobs, message = "Your requests will appear here as soon as they are queued.", showDestination = true) {
  if (!jobs.length) {
    return `<div class="listbox empty"><span class="icon" aria-hidden="true">▤</span><div><strong>No drafts here yet</strong><p>${esc(message)}</p></div></div>`;
  }
  const titles = groupBy(jobs, (job) => job.title);
  return `<div class="listbox"><table class="table">
    <thead><tr><th scope="col">Draft</th><th scope="col">Account</th>${showDestination ? '<th scope="col">Destination</th>' : ""}<th scope="col">Status</th></tr></thead>
    <tbody>${jobs.map((job) => `<tr>
      <td class="draft-cell">${btn(job.title, "detail", "linkbtn", attr("id", job.id))}
      ${titles.get(job.title).length > 1 ? `<div class="meta draft-summary">${esc(jobSummary(job))}</div>` : ""}
      ${job.priority && job.priority !== "normal" ? `<div class="meta">${esc(titleCase(job.priority))} priority</div>` : ""}
      <span class="mobile-cell">${esc(account(job.account).org)}${showDestination ? ` · ${esc(job.destination)}` : ""}</span></td>
      <td class="desktop-cell">${esc(account(job.account).org)}</td>
      ${showDestination ? `<td class="desktop-cell">${esc(job.destination)}</td>` : ""}
      <td>${status(job)}${job.stage === "snoozed" && job.snoozed_until ? `<div class="meta">Until ${esc(stamp(job.snoozed_until))}</div>` : ""}</td>
    </tr>`).join("")}</tbody></table></div>`;
}

function voiceAvailable() {
  return state.voice && VoiceSession.available();
}

function sessionControls() {
  const active = !!state.session;
  if (!active) {
    return btn("Start session", "session", "primary")
      + (voiceAvailable() ? btn("Start voice session", "voice-session", "quiet") : "");
  }
  const voiceLabel = {
    idle: "Dictate", listening: "Stop dictation", starting: "Starting microphone…",
    processing: "Stop dictation", stopping: "Finishing dictation…",
  }[voiceStatus] || "Stop dictation";
  return btn("Run request", "run", "primary")
    + btn("Save as note", "note")
    + (voiceAvailable() ? btn(voiceLabel, "dictate", "quiet", "", ["starting", "stopping"].includes(voiceStatus)) : "")
    + btn("End session", "session", "quiet", "", !!sessionTransition);
}

function voiceMessage() {
  if (!voiceAvailable()) return inBrowserDemo
    ? "Voice is available in the laptop app."
    : "Local dictation is unavailable on this device.";
  return {
    listening: "Listening on this device. Speak a request or keep typing.",
    processing: "Transcribing on this device. The microphone is still listening.",
    starting: "Waiting for the microphone.",
    stopping: "Saving the last recording before closing.",
  }[voiceStatus] || "";
}

function accountContext() {
  const item = account(selected);
  const summaries = entities().filter((entry) => entry.org === item.org
    || (entry.kind === "org" && entry.title === item.org));
  const sourceNotes = records().filter((entry) => entry.org === item.org && !entry.kind && entry.source !== "Fieldwork");
  const list = summaries.length ? summaries : sourceNotes;
  return `<div class="between"><h2>Account context</h2></div>
    <div class="account">${esc(item.org)}</div><p class="muted">${[item.person, item.deal].filter(Boolean).map(esc).join(" · ")}</p>
    <div class="source-list">${list.slice(0, 5).map((entry) => `<div class="source-row">
      ${btn(entry.title, "source", "linkbtn", attr("id", entry.id))}
      <span class="meta">${esc(entry.kind ? titleCase(entry.kind) : entry.source)}</span>
    </div>`).join("")}</div>
    <div class="wrap actions">${btn("Prepare for this account", "research-account", "small")}
    <a class="quiet-link" href="#vault">Browse vault</a></div>`;
}

function sourceList(list, returnJob) {
  return `<ul class="evidence-list">${list.map((entry) => `<li>
    ${btn(entry.title || entry.id, "source", "linkbtn", attr("id", entry.id) + (returnJob ? ` ${attr("return-job", returnJob)}` : ""))}
    <div class="meta">${esc([entry.source, entry.version ? `v${entry.version}` : "", entry.note_path || entry.id].filter(Boolean).join(" · "))}</div>
    <p>${esc(entry.body)}</p></li>`).join("")}</ul>`;
}

function responseMarkup() {
  if (!sessionResponse) return "";
  const { kind, text, sources, job_id: jobId } = sessionResponse;
  const heading = { queue: "Queue status", show: "Draft found", research: "Account research", notice: "Session update" }[kind] || "Session update";
  if (kind !== "research") return `<div class="session-feedback wrap">
    <strong>${heading}</strong><span>${esc(text)}</span>
    ${jobId ? btn("Open draft", "detail", "small", attr("id", jobId)) : ""}
  </div>`;
  return `<section class="panel response-card">
    <h2>${heading}</h2>${markdown(text, { pack: sources, resolveVault: true })}
    ${sources?.length ? `<details><summary>Sources · ${sources.length}</summary>${sourceList(sources)}</details>` : ""}
  </section>`;
}

function notebookEntry(note) {
  const text = note.body;
  if (note.input === "agent" && text.length > 240) return `<details class="notebook-response">
    <summary>${esc(text.split(/\n/, 1)[0].slice(0, 76))}…</summary>${markdown(text, { resolveVault: true })}
  </details>`;
  return `<p class="preserve">${esc(text)}</p>`;
}

function notebook() {
  if (!state.notes?.length) return '<p class="sub">Requests and notes are saved to the local vault.</p>';
  const groups = groupBy(state.notes, (note) => note.session);
  return `<div class="panel notebook">${[...groups].map(([sessionId, notes], index) => `<details ${index === 0 ? "open" : ""}>
      <summary>${sessionId === state.session ? "Current session" : `Session · ${esc(stamp(notes.at(-1).stamp))}`} <span class="meta">· ${notes.length} entries</span></summary>
      ${notes.slice().reverse().map((note) => `<div class="box-row"><div class="meta">${esc([
        stamp(note.stamp), account(note.account).org, note.input ? titleCase(note.input) : "",
      ].filter(Boolean).join(" · "))}</div>${notebookEntry(note)}</div>`).join("")}
    </details>`).join("")}</div>`;
}

function desk() {
  const requestLabels = ["Follow-up", "Account brief", "Both drafts", "Queue status"];
  return top("Flight desk", inBrowserDemo
    ? "Work offline with fictional customer records. Drafts wait in your review queue."
    : "Draft from your local vault. Review the work when you reconnect.")
    + `<div class="grid"><section class="panel"><div class="between"><h2>Work session</h2>
      <span id="session-state">${badge(state.session ? "Session active" : "Session closed", state.session ? "" : "neutral")}</span></div>
      <div class="form-row"><label for="account">Account</label>${accountSelector("account")}</div>
      <label class="label" for="composer">Request</label>
      <textarea class="composer" id="composer" maxlength="8000" placeholder="Draft a follow-up or ask about this account" spellcheck="true">${esc(promptText)}</textarea>
      <div class="wrap">${requestLabels.map((label, index) => btn(label, "preset", "small quiet", attr("preset", index))).join("")}</div>
      <details class="draft-examples"><summary>Other draft types</summary>
        <div class="wrap actions">${Object.keys(draftExamples).map((label) => btn(label, "example", "small quiet", attr("example", label))).join("")}</div>
      </details>
      <div id="session-controls" class="wrap actions">${sessionControls()}</div>
      <p class="hint" id="voice-message" aria-live="polite">${esc(voiceMessage())}</p>
    </section><section class="panel right" id="account-context">${accountContext()}</section></div>
    <div id="session-response" aria-live="polite">${responseMarkup()}</div>
    <div class="section-title"><h2>Recent drafts</h2><a href="#queue">Review queue →</a></div>
    <div id="recent-drafts">${table(state.jobs.slice(0, 5))}</div>
    <div class="section-title"><h2>Session notebook</h2></div><div id="notebook">${notebook()}</div>`;
}

function queueOrder(a, b) {
  const stageOrder = (job) => archive.includes(job.stage) ? 2 : job.stage === "snoozed" ? 1 : 0;
  return stageOrder(a) - stageOrder(b)
    || (priorities[a.priority] ?? 1) - (priorities[b.priority] ?? 1)
    || Number(!!needsAttention(b)) - Number(!!needsAttention(a));
}

function queueContent() {
  const jobs = state.jobs.filter((job) => (
    queueFilter === "All"
    || (queueFilter === "Needs attention" ? needsAttention(job) : job.stage === queueFilter.toLowerCase())
  )).sort(queueOrder);
  if (!jobs.length) return table([], "No drafts match this view.");
  return [...groupBy(jobs, (job) => job.destination)].map(([destination, rows]) => {
    const ready = rows.filter((job) => canApprove(job) && !warnings(job).length);
    return `<div class="section-title"><h2>${esc(destination)}</h2>
      ${btn(`Approve ready (${ready.length})`, "bulk-form", "small", attr("ids", ready.map((job) => job.id).join(",")), !ready.length)}</div>
      ${table(rows, undefined, false)}`;
  }).join("");
}

function queue() {
  return top("Review queue", "Check sources and approve each draft before it reaches a simulated destination.")
    + `<div class="bar queue-tools">
      <label>Show <select id="filter">${["All", "Ready", "Needs attention", "Snoozed", "Approved", "Rejected"].map((filter) =>
        `<option ${filter === queueFilter ? "selected" : ""}>${filter}</option>`,
      ).join("")}</select></label>
      ${state.settings ? `<label class="check"><input type="checkbox" id="send-on-approve" ${state.settings.send_on_approve ? "checked" : ""}> Simulate sending email on approval</label>` : ""}
    </div>
    <p class="hint" id="approval-mode">${state.settings?.send_on_approve
      ? "Approving an email records a simulated send."
      : "Approving an email creates a simulated Gmail draft."}</p>
    <div id="queue-content">${queueContent()}</div>`;
}

function sourceCard(entry) {
  const sourceLabel = entry.kind ? titleCase(entry.kind) : entry.source;
  const snippet = (entry.body || "")
    .replace(/\[\[[^\]\n]+\]\]/g, "")
    .replace(/^\s*[-*+]\s+/gm, "")
    .replace(/\s+/g, " ").trim();
  return `<article class="panel source-card">
    <span class="meta">${esc([sourceLabel, entry.version ? `v${entry.version}` : ""].filter(Boolean).join(" · "))}</span>
    <h3>${btn(entry.title || entry.id, "source", "linkbtn", attr("id", entry.id))}</h3>
    ${entry.org && entry.org !== entry.title ? `<div class="muted">${esc(entry.org)}</div>` : ""}
    <p>${esc(snippet.length > 205 ? `${snippet.slice(0, 202)}…` : snippet)}</p>
    ${entry.note_path ? `<div class="meta note-path">${esc(entry.note_path)}</div>` : ""}
  </article>`;
}

function sourceResults() {
  const all = new Map([...entities(), ...records()].map((entry) => [entry.id, entry]));
  const results = searchResults || [...all.values()];
  const scoped = results.filter((entry) => (
    searchScope === "all"
    || (searchScope === "account" ? entry.org === account(selected).org : entry.kind === searchScope)
  ));
  const visible = scoped.slice(0, sourceLimit);
  return scoped.length
    ? `<p class="meta result-count">${visible.length < scoped.length ? `${visible.length} of ` : ""}${scoped.length} ${scoped.length === 1 ? "note" : "notes"}</p>
        <div class="cards">${visible.map(sourceCard).join("")}</div>
        ${visible.length < scoped.length ? `<div class="actions">${btn("Show more notes", "show-more-notes", "small")}</div>` : ""}`
    : '<p class="sub">No matching vault notes.</p>';
}

function vault() {
  return top("Context vault", "Search people, accounts, deals, and source notes on this device.")
    + `<div class="vault-tools"><form id="vault-search" class="search-bar" role="search">
      <label class="label" for="search">Search vault</label>
      <input type="search" id="search" placeholder="Try a name, company, or topic" value="${esc(searchText)}">
      <label class="visually-hidden" for="source-scope">Filter notes</label>
      <select id="source-scope">${Object.entries({ all: "All notes", account: "Selected account", person: "People", org: "Organizations", deal: "Deals" }).map(([value, label]) =>
        `<option value="${value}" ${searchScope === value ? "selected" : ""}>${label}</option>`,
      ).join("")}</select>
      <button type="submit">Search</button>
    </form>${btn("Manage sources", "jump-source-maintenance", "linkbtn")}</div>
    <section id="hits" aria-label="Vault results">${sourceResults()}</section>
    <div class="section-title"><h2 id="maintenance-heading" tabindex="-1">Source maintenance</h2></div>
    <section class="panel stack" id="source-maintenance">${sourceMaintenance()}</section>`;
}

function cursorStatus(item) {
  if (item.status === "paused") return "Paused";
  if (item.cursor && typeof item.cursor === "object") {
    return `${Object.keys(item.cursor).length} tracked`;
  }
  return item.cursor == null ? "Pending first sync" : `Cursor ${item.cursor}`;
}

function sourceMaintenance() {
  const connectors = Array.isArray(state.sources) ? state.sources : [];
  const hasPreparedReply = Object.hasOwn(state.remote || {}, selected);
  return `${connectors.length ? `<details>
    <summary>Simulated connectors · ${connectors.length}</summary>
    <div class="connector-list">${connectors.map((item) => `<div class="box-row">
      <strong>${esc(item.name)}</strong>
      <div class="meta">${esc(item.count ?? 0)} records · ${esc(cursorStatus(item))}</div>
      ${Number.isFinite(item.freshness_seconds) ? `<div class="meta">Last staged change indexed in ${esc(item.freshness_seconds)} s</div>` : ""}
    </div>`).join("")}</div>
  </details>${state.sync_policy ? syncPolicy(connectors) : ""}` : ""}
  ${entities().length ? `<details><summary>Merge duplicate entities</summary><div id="merge-controls">${mergeForm()}</div></details>` : ""}
  <details open>
    <summary>Simulate a customer reply</summary>
    <p class="hint">Stage a customer update to check how it changes drafts already in review.</p>
    <div class="wrap">${accountSelector("simulate-account")}${btn(
      state.remote?.[selected] ? "Update staged" : "Stage reply", "simulate", "", "",
      !hasPreparedReply || !!state.remote?.[selected],
    )}</div>
    ${hasPreparedReply ? "" : '<p class="hint">Use a simulated source record to add a reply for this account.</p>'}
  </details>${connectors.length ? sourceIntake(connectors) : ""}`;
}

function sourceIntake(connectors) {
  return `<details><summary>Add a simulated source record</summary>
    <form id="source-intake" class="source-intake">
      <div><label for="intake-source">Source</label><select id="intake-source" name="source">${connectors.map((item) =>
        `<option value="${esc(item.name)}">${esc(item.name)}${item.status === "paused" ? " (paused)" : ""}</option>`,
      ).join("")}</select></div>
      <div><label for="intake-org">Organization</label><input id="intake-org" name="org" required maxlength="160"></div>
      <div><label for="intake-person">Contact name</label><input id="intake-person" name="person" maxlength="160"></div>
      <div><label for="intake-email">Contact email</label><input id="intake-email" name="email" type="email" maxlength="254"></div>
      <div><label for="intake-deal">Opportunity</label><input id="intake-deal" name="deal" maxlength="160"></div>
      <div><label for="intake-title">Record title</label><input id="intake-title" name="title" required maxlength="240"></div>
      <div><label for="intake-record-id">Source record ID</label><input id="intake-record-id" name="source_id" maxlength="240"
        placeholder="Optional. Reuse an ID to update a record."></div>
      <div class="full-width"><label for="intake-body">Source content</label><textarea id="intake-body" name="body" required maxlength="8000"></textarea></div>
      <div class="full-width"><button type="submit">Add simulated record</button>
        <p class="hint">${state.online ? "This record joins the vault on sync." : "Reconnect to bring staged records into the vault."}</p>
      </div>
    </form>
  </details>`;
}

function syncPolicy(connectors) {
  const { enabled_sources: enabled, retention_days: days } = state.sync_policy;
  return `<details><summary>Source sync settings</summary>
    <form id="sync-policy">
      <fieldset><legend>Sources to sync</legend>
        <div class="connector-list">${connectors.map((item) => `<label class="check">
          <input name="source" type="checkbox" value="${esc(item.name)}" ${enabled.includes(item.name) ? "checked" : ""}>${esc(item.name)}</label>`).join("")}</div>
      </fieldset>
      <div class="form-row"><label for="retention-days">Keep source records for</label>
        <input type="number" id="retention-days" name="retention_days" min="1" placeholder="Unlimited" value="${esc(days)}">
        <span>days</span><button type="submit">Save sync settings</button>
      </div>
    </form>
  </details>`;
}

function mergeForm(kind = "person", primary = "") {
  const options = entities().filter((entry) => entry.kind === kind);
  const candidate = primary || options[0]?.id;
  const option = (entry, chosen) => `<option value="${esc(entry.id)}" ${entry.id === chosen ? "selected" : ""}>${esc(entry.title)}</option>`;
  return `<div class="merge-fields">
    <div><label for="merge-kind">Entity type</label><select id="merge-kind">${["person", "org", "deal"].map((value) =>
      `<option value="${value}" ${kind === value ? "selected" : ""}>${{ person: "Person", org: "Organization", deal: "Deal" }[value]}</option>`,
    ).join("")}</select></div>
    <div><label for="merge-primary">Keep</label><select id="merge-primary">${options.map((entry) => option(entry, candidate)).join("")}</select></div>
    <div><label for="merge-duplicate">Merge into it</label><select id="merge-duplicate">${options.filter((entry) => entry.id !== candidate).map((entry) => option(entry)).join("")}</select></div>
    ${btn("Merge entities", "merge-form", "", "", options.length < 2)}
  </div>`;
}

function payload(row) {
  if (typeof row.payload === "object") return row.payload || {};
  try {
    return JSON.parse(row.payload);
  } catch {
    return { body: row.payload };
  }
}

function activityContent() {
  return `<section class="panel"><h2>Event log</h2>${state.events.map((item) => `<div class="box-row">
    <span class="meta">${esc(stamp(item.stamp))}</span><h3>${esc(item.kind)}</h3><div class="preserve">${esc(item.detail)}</div></div>`).join("")}</section>
    <section class="panel outbox-panel"><h2>Mock outbox</h2>${state.outbox.map((row) => {
      const item = payload(row);
      return `<details><summary>${esc(row.destination)}${item.title ? ` · ${esc(item.title)}` : ""}</summary>
      <span class="meta">${esc(stamp(row.stamp))}${item.mode ? ` · ${esc(titleCase(item.mode))}` : ""}</span>
      ${emailMetadata(item)}${markdown(item.body || item.note || "")}${taskList(item.tasks)}
      ${item.source_ids?.length ? `<p class="meta note-path">Sources · ${item.source_ids.map(esc).join(", ")}</p>` : ""}</details>`;
    }).join("") || '<p class="sub">Approved copies appear here.</p>'}</section>`;
}

function activity() {
  return top("Activity", "Inspect simulated delivery receipts and local workspace events.")
    + `<div class="grid" id="activity-content">${activityContent()}</div>`
    + (state.metrics ? `<div class="section-title"><h2>Quality measurements</h2></div><section class="panel" id="metrics">${metricsMarkup()}</section>` : "")
    + (state.edits?.length ? `<div class="section-title"><h2>Draft edit history</h2></div>
      <section class="panel">${state.edits.map((edit) => `<details>
        <summary>${esc(state.jobs.find((job) => job.id === edit.job)?.title || "Edited draft")} <span class="meta">· ${esc(stamp(edit.stamp))}</span></summary>
        <h3>Before</h3>${markdown(edit.before)}<h3>After</h3>${markdown(edit.after)}
      </details>`).join("")}</section>` : "");
}

function metricsMarkup() {
  const names = { offline_completion: "Offline completion", light_edit_acceptance: "Light-edit acceptance", context_hit_rate: "Context hit rate", followup_words_changed: "Follow-up words changed", followup_light_acceptance: "Follow-ups approved with light edits" };
  return `<dl class="metrics">${Object.entries(names).map(([key, label]) => {
    const metric = state.metrics?.[key];
    const measured = metric?.rate != null && metric.denominator > 0;
    return `<div><dt>${label}</dt><dd>${measured ? `${Math.round(metric.rate * 100)}%` : "Unmeasured"}</dd>
      ${measured ? `<div class="meta">${esc(metric.numerator)} of ${esc(metric.denominator)}</div>` : ""}</div>`;
  }).join("")}</dl>`;
}

function focusWithin(region) {
  const active = document.activeElement;
  if (!region.contains(active)) return null;
  return {
    id: active.id,
    action: active.dataset?.action,
    key: active.dataset?.id || active.dataset?.preset || active.dataset?.ids,
    selection: active.matches("textarea, input[type=search], input[type=text]")
      ? [active.selectionStart, active.selectionEnd] : null,
  };
}

function restoreFocus(region, previous) {
  if (!previous) return;
  const replacement = previous.id ? document.getElementById(previous.id)
    : [...region.querySelectorAll("[data-action]")].find((element) => (
      element.dataset.action === previous.action
      && (element.dataset.id || element.dataset.preset || element.dataset.ids) === previous.key
    ));
  replacement?.focus({ preventScroll: true });
  if (previous.selection && replacement?.setSelectionRange) replacement.setSelectionRange(...previous.selection);
}

function updateRegion(id, markup) {
  const element = document.getElementById(id);
  if (!element || element.fieldworkMarkup === markup) return;
  const focus = focusWithin(element);
  const open = [...element.querySelectorAll("details")].map((section) => section.open);
  element.innerHTML = markup;
  element.fieldworkMarkup = markup;
  if (open.length) [...element.querySelectorAll("details")].forEach((section, index) => {
    if (index < open.length) section.open = open[index];
  });
  restoreFocus(element, focus);
}

function publishShellState() {
  globalThis.webkit?.messageHandlers?.fieldworkSession?.postMessage(!!state.session);
  const label = $("#storage-label");
  if (!inBrowserDemo && label) label.textContent = state.storage?.label || "Local workspace";
  const footer = $("#storage-status");
  if (footer) footer.textContent = state.storage?.description || "";
}

function render() {
  if (!state) return;
  view = location.hash.slice(1) || "desk";
  const views = { desk, queue, vault, activity };
  if (!Object.hasOwn(views, view)) view = "desk";
  selected = Object.hasOwn(state.accounts, selected) ? selected : Object.keys(state.accounts)[0];
  for (const link of document.querySelectorAll("nav a")) {
    if (link.hash === "#" + view) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
  const main = $("#main");
  const focus = focusWithin(main);
  main.innerHTML = views[view]();
  restoreFocus(main, focus);
  publishShellState();
}

function refreshLiveRegions() {
  updateRegion("connection", connection());
  if (view === "desk") {
    updateRegion("recent-drafts", table(state.jobs.slice(0, 5)));
    updateRegion("notebook", notebook());
    updateRegion("account-context", accountContext());
  } else if (view === "queue") updateRegion("queue-content", queueContent());
  else if (view === "vault" && !searchResults) updateRegion("hits", sourceResults());
  else if (view === "activity") {
    updateRegion("activity-content", activityContent());
    updateRegion("metrics", metricsMarkup());
  }
  if (modalType === "job") {
    const job = currentJob();
    if (job && !detailInteraction() && jobDetailKey(job) !== $("#details").fieldworkKey) detail(job.id);
    else updateApproval();
  }
}

function detailInteraction() {
  const focused = document.activeElement;
  return $("#details").contains(focused) && focused.matches("input, select, textarea, button, summary");
}

function openModal(type, label, html) {
  const dialog = $("#modal");
  const details = $("#details");
  if (!dialog.open) {
    modalTrigger = document.activeElement;
    modalReturn = { view, focus: focusWithin($("#main")) };
  }
  modalType = type;
  $("#modal-label").textContent = label;
  const focus = dialog.open ? focusWithin(details) : null;
  details.innerHTML = html;
  if (!dialog.open) dialog.showModal();
  else restoreFocus(details, focus);
}

const formattedText = (value) => esc(value).replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");

function recordForPointer(pointer, candidates) {
  const clean = pointer.replace(/\.md$/, "");
  return candidates.find((record) => record.id === clean
    || record.note_path?.replace(/\.md$/, "") === clean
    || (record.folder && `${record.folder}/${record.id}` === clean));
}

function inline(value, job) {
  return value.split(/(\[\[[^\[\]\n]+\]\])/).map((segment) => {
    if (!segment.startsWith("[[")) return formattedText(segment);
    const pointer = segment.slice(2, -2);
    const candidates = job?.resolveVault ? [...(job.pack || []), ...records(), ...entities()] : job?.pack || [];
    const entry = recordForPointer(pointer, candidates);
    if (!entry) return formattedText(segment);
    return btn(entry.title || entry.id, "source", "linkbtn inline-source",
      job?.id ? `${attr("id", entry.id)} ${attr("return-job", job.id)}` : attr("id", entry.id));
  }).join("");
}

function markdown(text, job) {
  if (!text) return "";
  const blocks = String(text).trim().split(/\n\s*\n/);
  return `<div class="draft-body">${blocks.map((block) => {
    const output = [];
    let list = null;
    for (const line of block.split("\n")) {
      const heading = line.match(/^(#{1,6})\s+(.+)$/);
      const item = line.match(/^\s*(?:[-*+]\s+|\d+\.\s+)(.+)$/);
      if (item) {
        const tag = /^\s*\d/.test(line) ? "ol" : "ul";
        if (list !== tag) {
          if (list) output.push(`</${list}>`);
          output.push(`<${tag}>`);
          list = tag;
        }
        output.push(`<li>${inline(item[1], job)}</li>`);
      } else {
        if (list) output.push(`</${list}>`);
        list = null;
        if (heading) {
          const level = Math.min(6, heading[1].length + 2);
          output.push(`<h${level}>${inline(heading[2], job)}</h${level}>`);
        } else output.push(`<div>${inline(line, job)}</div>`);
      }
    }
    if (list) output.push(`</${list}>`);
    return `<div class="draft-block">${output.join("")}</div>`;
  }).join("")}</div>`;
}

function source(id, returnJob) {
  const job = state.jobs.find((item) => item.id === returnJob);
  const entry = [...(job?.pack || []), ...(searchResults || []), ...(sessionResponse?.sources || []), ...records(), ...entities()].find((item) => item.id === id);
  if (!entry) {
    toast("This source is no longer in the vault.");
    return;
  }
  const links = Array.isArray(entry.links) ? entry.links : [];
  const context = { resolveVault: true, id: returnJob };
  openModal("source", "Vault note", `<h2>${esc(entry.title || entry.id)}</h2>
    ${returnJob ? btn("Back to draft", "detail", "small", attr("id", returnJob)) : ""}
    <p class="meta note-path">${esc([entry.source, entry.version ? `v${entry.version}` : "", entry.note_path || entry.id].filter(Boolean).join(" · "))}</p>
    ${entry.source_id && entry.source_id !== entry.id ? `<p class="meta note-path">Source record ID · ${esc(entry.source_id)}</p>` : ""}
    <p class="muted">${[entry.org, entry.person].filter(Boolean).map(esc).join(" · ")}</p>
    ${markdown(entry.body, context)}
    ${links.length ? `<p class="meta note-path">Related notes · ${links.map((link) => inline(link, context)).join(" · ")}</p>` : ""}`);
}

function toText(value) {
  return Array.isArray(value) ? value.join(", ") : value;
}

function emailMetadata(output) {
  const entries = [["To", toText(output.to)], ["Cc", toText(output.cc)], ["Subject", output.subject]];
  return entries.some(([, value]) => value) ? `<dl class="message-meta">${entries.filter(([, value]) => value).map(([label, value]) =>
    `<dt>${label}</dt><dd>${esc(value)}</dd>`,
  ).join("")}</dl>` : "";
}

function taskList(tasks) {
  return tasks?.length ? `<details><summary>Follow-up tasks · ${tasks.length}</summary>
    <ul>${tasks.map((item) => `<li>${esc(item.title || item.body || item)}${item.due ? ` · ${esc(item.due)}` : ""}</li>`).join("")}</ul></details>` : "";
}

function fileLinks(job) {
  if (!job.body || isRunning(job)) return "";
  const formats = job.output?.formats || [];
  if (!formats.length) return "";
  const known = { md: "Markdown", docx: "Word", pdf: "PDF", pptx: "PowerPoint", json: "JSON" };
  const unavailable = Object.values(job.output?.unavailable_formats || {});
  return `<div class="wrap exports"><span class="meta">Download</span>${formats.map((format) =>
    inBrowserDemo ? btn(known[format] || format.toUpperCase(), "export", "small", `${attr("id", job.id)} ${attr("format", format)}`)
      : `<a class="action small" href="/api/export?id=${encodeURIComponent(job.id)}&amp;format=${encodeURIComponent(format)}" download>${esc(known[format] || format.toUpperCase())}</a>`,
  ).join("")}</div>${unavailable.map((reason) => `<p class="hint">${esc(reason)}</p>`).join("")}`;
}

function reviewControls(job) {
  if (!reviewable.includes(job.stage)) return "";
  return `<div class="review-actions">
    ${job.stage === "ready" ? `<div class="form-row"><label for="context-complete">Did the agent find the context already in your vault?</label>
      <select id="context-complete"><option value="">Unrated</option><option value="yes">Yes</option><option value="no">No</option></select></div>` : ""}
    <div class="wrap actions">
      ${btn(job.destination === "Gmail sent" ? "Approve and simulate send" : "Approve to " + job.destination,
        "approve", "primary", "", !canApprove(job) || !!warnings(job).length)}
      ${btn("Edit", "edit-form", "", "", !job.body)}
      ${btn("Reject", "reject", "quiet")}
    </div>
    ${state.online ? "" : '<p class="hint">Reconnect to approve.</p>'}
    <div id="review-status" class="hint" role="status"></div>
    <details><summary>Regenerate with notes</summary>
      <label for="regenerate-notes" class="label">Revision notes</label>
      <textarea id="regenerate-notes" placeholder="Keep the next step. Shorten the introduction." maxlength="3000"></textarea>
      <div class="form-row"><label for="revision">Revision approach</label><select id="revision">
        <option value="standard">Refresh with current sources</option><option value="concise">Make it concise</option></select>
      ${btn("Regenerate", "regenerate", "small")}</div>
    </details>
    <details><summary>Priority and snooze</summary>
      <div class="form-row"><label for="priority">Priority</label>
      <select id="priority">${Object.keys(priorities).map((level) => `<option value="${level}" ${level === (job.priority || "normal") ? "selected" : ""}>${titleCase(level)}</option>`).join("")}</select>
      ${btn("Save priority", "prioritize", "small")}</div>
      ${job.stage === "snoozed" ? btn("Wake", "wake", "small") : `<div class="form-row"><label for="snooze-time">Snooze until</label>
        <select id="snooze-time"><option value="">I wake it</option><option value="1">In one hour</option><option value="24">Tomorrow</option></select>${btn("Snooze", "snooze", "small")}</div>`}
    </details>
  </div>`;
}

function jobTrace(job) {
  return `<details><summary>Local job trace</summary>${(job.trace || []).map((entry) => `<div class="box-row">
    <strong>${esc(labels[entry.stage] || titleCase(entry.stage))}</strong> <span class="meta">${esc(stamp(entry.time))}</span>
    ${entry.scores ? `<div class="trail">${Object.entries(entry.scores).map(([name, value]) =>
      esc(`${titleCase(name)} ${typeof value === "number" ? value.toFixed(2) : value}`)).join(" · ")}</div>` : ""}
    ${entry.issues?.length ? `<ul>${entry.issues.map((issue) => `<li>${esc(issue.message || issue.issue || issue)}</li>`).join("")}</ul>` : ""}
    ${entry.instructions ? `<p class="preserve">${esc(entry.instructions)}</p>` : ""}
    ${entry.query ? `<p class="preserve">${esc(entry.query)}</p>` : ""}
    ${Array.isArray(entry.chunks) && entry.chunks.length ? `<details><summary>Retrieved chunks · ${entry.chunks.length}</summary>${sourceList(entry.chunks, job.id)}</details>` : ""}
    ${entry.draft ? markdown(entry.draft) : ""}</div>`).join("")}</details>`;
}

function jobDetailKey(job) {
  return JSON.stringify([job.revision, job.stage, state.online, changes(job), warnings(job), job.priority, job.snoozed_until, job.output?.delivery_issue, job.output?.recipient_options]);
}

const criticDimensions = {
  grounded: "Evidence and factual support",
  audience: "Audience fit",
  structure: "Structure and next step",
  voice: "Voice and house style",
};

function criticFindings(job) {
  const current = Array.isArray(job.critics) ? job.critics.filter((item) => item.passed === false) : [];
  if (current.length) return current.map((item) => {
    const name = criticDimensions[item.criterion] || titleCase(item.criterion);
    const issues = Array.isArray(item.issues) ? item.issues : [item.issues].filter(Boolean);
    return [item.section, name, ...issues.map((issue) => issue.message || issue.issue || issue)].filter(Boolean).join(" · ");
  });
  return warnings(job).map((item) => {
    if (typeof item !== "string") return item.message || item.issue || titleCase(item.criterion);
    const [name] = item.split(" ");
    return criticDimensions[name] ? `${criticDimensions[name]} · ${item.slice(name.length).trim()}` : item;
  });
}

function sourceChange(record) {
  const fieldNames = {
    title: "Title", source: "Source", version: "Version", links: "Linked notes",
    note_path: "Vault path", source_id: "Source record ID", url: "Source URL",
    org: "Organization", person: "Contact", email: "Email address", deal: "Opportunity",
  };
  const value = (field, text) => {
    if (field === "links" && Array.isArray(text)) {
      return text.length ? text.map((link) => link.replace(/^\[\[|\]\]$/g, "")).join(", ") : "None";
    }
    return text === null || text === undefined || text === "" ? "None" : text;
  };
  const textChanged = record.before !== record.after || ["added", "deleted"].includes(record.reason);
  const metadata = record.metadata || [];
  return `<div class="box-row"><strong class="note-path">${esc(record.title || record.id)}</strong>
    ${textChanged ? `<p><strong>Earlier</strong> · ${esc(record.before)}</p><p><strong>Current</strong> · ${esc(record.after)}</p>`
      : '<p class="hint">Note text is unchanged. Source details changed.</p>'}
    ${metadata.length ? `<ul class="note-path">${metadata.map(({ field, before, after }) =>
      `<li><strong>${esc(fieldNames[field] || titleCase(field))}</strong> · ${esc(value(field, before))} → ${esc(value(field, after))}</li>`,
    ).join("")}</ul>` : ""}</div>`;
}

function detail(id) {
  const job = state.jobs.find((item) => item.id === id);
  if (!job) return;
  openJob = id;
  openRevision = job.revision;
  const stale = changes(job);
  const exam = criticFindings(job);
  const output = job.output || (job.kind === "email" ? { to: account(job.account).email } : {});
  const pack = job.pack || [];
  const ids = output.source_ids || [];
  const evidence = ids.length ? pack.filter((record) => ids.includes(record.id)) : pack;
  openModal("job", "Draft review", `<div class="review-title"><h2>${esc(job.title)}</h2>${status(job)}</div>
    <p class="meta">${esc([job.destination, account(job.account).org].filter(Boolean).join(" · "))}</p>
    ${evidence.length ? btn(`View ${evidence.length} evidence ${evidence.length === 1 ? "source" : "sources"}`, "jump-evidence", "linkbtn evidence-jump") : ""}
    ${stale.length ? `<details class="callout" open><summary>Sources changed since drafting</summary>
      ${stale.map(sourceChange).join("")}
      ${stale.some((record) => record.id.startsWith("outputs/")) ? btn("Import Markdown edit", "import-edit", "small") : ""}</details>` : ""}
    ${job.issue ? `<p class="callout">${esc(job.issue)}</p>` : ""}
    ${emailMetadata(output)}
    ${output.delivery_issue ? `<p class="hint">${esc(output.delivery_issue)}</p>` : ""}
    ${job.kind === "email" && reviewable.includes(job.stage) && output.recipient_options?.length
      ? btn("Edit email headers", "edit-headers-form", "small") : ""}
    ${job.body ? markdown(job.body, job) : '<p class="sub">Preparing the draft from local sources.</p>'}
    ${fileLinks(job)}${taskList(output.tasks)}
    <details class="review-evidence" id="review-evidence"><summary>Evidence · ${evidence.length} ${evidence.length === 1 ? "source" : "sources"}</summary>${sourceList(evidence, job.id)}</details>
    ${pack.length > evidence.length ? `<details><summary>Full context pack · ${pack.length} sources</summary>${sourceList(pack, job.id)}</details>` : ""}
    ${exam.length ? `<div class="callout"><strong>${reviewable.includes(job.stage) ? "Open critic findings" : "Critic findings"}</strong><ul>${exam.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>
      ${reviewable.includes(job.stage) && warnings(job).length ? '<label class="check"><input id="ack" type="checkbox"> I reviewed these findings.</label>' : ""}</div>` : ""}
    ${reviewControls(job)}${jobTrace(job)}`);
  $("#details").fieldworkKey = jobDetailKey(job);
}

function updateApproval() {
  const job = currentJob();
  const approve = $('#details [data-action="approve"]');
  if (!job || !approve) return;
  const outdated = openRevision !== job.revision;
  approve.disabled = outdated || !canApprove(job) || (!!warnings(job).length && !$("#ack")?.checked);
  $("#review-status").textContent = outdated ? "This draft changed. Reopen it before approving." : changes(job).length
    ? "Sources changed. Review the update before approving." : job.output?.delivery_issue || "";
}

function showBulk(ids) {
  bulkSelection = state.jobs.filter((job) => ids.includes(job.id))
    .map((job) => ({ id: job.id, title: job.title, revision: job.revision, destination: job.destination, summary: jobSummary(job) }));
  if (!bulkSelection.length) return;
  const selection = `${bulkSelection.length} ${bulkSelection.length === 1 ? "draft" : "drafts"}`;
  openModal("bulk", "Bulk approval", `<h2>Approve ${selection}?</h2>
    <p>Destination · ${esc(bulkSelection[0].destination)}</p>
    <ul class="bulk-summary">${bulkSelection.map((job) => `<li>${esc(job.title)}<div class="meta draft-summary">${esc(job.summary)}</div></li>`).join("")}</ul>
    <div class="wrap actions">${btn(`Approve ${selection}`, "bulk-confirm", "primary")}${btn("Cancel", "cancel-dialog")}</div>`);
}

function showMerge() {
  const kind = $("#merge-kind").value;
  const primary = $("#merge-primary");
  const duplicate = $("#merge-duplicate");
  if (!primary.value || !duplicate.value) return;
  const primaryId = primary.value;
  const duplicateId = duplicate.value;
  openModal("merge", "Entity merge", `<h2>Merge these notes?</h2>
    <p>Keep ${esc(primary.selectedOptions[0].text)} and merge ${esc(duplicate.selectedOptions[0].text)} into it.</p>
    <div class="wrap actions">${btn("Confirm merge", "merge", "primary",
      [attr("kind", kind), attr("primary", primaryId), attr("duplicate", duplicateId)].join(" "))}${btn("Cancel", "cancel-dialog")}</div>`);
}

async function exchange(args) {
  if (browserDesk) return (await browserDesk).exchange(args);
  const response = args === undefined ? await fetch("/api/state")
    : await fetch("/api/action", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(args) });
  const reply = await response.json();
  if (!response.ok) throw Error(reply.error || "Could not load the workspace.");
  return reply;
}

function reportError(error) {
  if (!$("#modal").open) {
    toast(error.message);
    return;
  }
  let message = $("#modal-error");
  if (!message) {
    message = document.createElement("p");
    message.id = "modal-error";
    message.className = "callout";
    message.setAttribute("role", "alert");
    $("#details").prepend(message);
  }
  message.textContent = error.message;
  message.scrollIntoView({ block: "nearest" });
}

function applyMutation(action, previous, args) {
  if (action === "request") {
    const reply = state.response;
    sessionResponse = reply || (state.events[0] ? { kind: "notice", text: state.events[0].detail } : null);
    updateRegion("session-response", responseMarkup());
    refreshLiveRegions();
    if (reply?.kind === "show" && reply.job_id) detail(reply.job_id);
    return;
  }
  if (action === "search") {
    if (args.query === searchText.trim()) {
      searchResults = state.response?.sources || [];
      sourceLimit = 12;
      updateRegion("hits", sourceResults());
    }
    return;
  }
  if (action === "session") {
    if (state.session !== previous.session) sessionResponse = null;
    render();
    return;
  }
  if (action === "connection" && state.online && !previous.online) {
    if (pendingAccount && Object.hasOwn(state.accounts, pendingAccount)) {
      selected = pendingAccount;
      pendingAccount = null;
    }
    navigate("#queue");
    toast("Vault synced. Check the review queue for changed sources.");
    return;
  }
  if (action === "add_source") {
    pendingAccount = state.response?.account;
    if (pendingAccount && Object.hasOwn(state.accounts, pendingAccount)) {
      selected = pendingAccount;
      searchText = "";
      searchScope = "account";
      searchResults = undefined;
      sourceLimit = 12;
      pendingAccount = null;
    }
    toast(state.response?.text || (state.online ? "Record added to the vault." : "Record staged for the next sync."));
  }
  if (action === "bulk" || action === "merge" || action === "settings") {
    if ($("#modal").open) $("#modal").close();
    if (action === "bulk") toast("Approval recorded in the mock outbox.");
    if (action === "merge") {
      searchResults = undefined;
      searchText = "";
      toast("The notes were merged in the vault.");
    }
  }
  render();
  if (openJob && $("#modal").open && (["job", "edit"].includes(modalType)
    || (action === "edit_email_headers" && modalType === "headers"))) {
    detail(openJob);
    if (action === "edit_email_headers" && isRunning(currentJob())) {
      toast("Recipient updated. Refreshing the draft.");
    }
  }
  if (action === "approve") toast("Approval recorded in the mock outbox.");
  if (action === "simulate") toast(state.online ? "Reply synced to the vault." : "Reply staged for the next sync.");
}

function post(action, args = {}) {
  const packet = { action, revision: openRevision, ...args };
  mutationCount += 1;
  const operation = writeQueue.then(async () => {
    const previous = state;
    try {
      state = await exchange(packet);
      applyMutation(action, previous, args);
      return state;
    } catch (error) {
      reportError(error);
      return null;
    } finally {
      mutationCount -= 1;
      schedule();
    }
  });
  writeQueue = operation;
  return operation;
}

function schedule() {
  clearTimeout(pollTimer);
  const wait = state.jobs.some(isRunning) ? 600 : 15000;
  pollTimer = setTimeout(async () => {
    if (mutationCount) return schedule();
    const before = state;
    try {
      const fetched = await exchange();
      if (!mutationCount && before === state) {
        state = fetched;
        if (state.session === before.session && state.online === before.online) refreshLiveRegions();
        else render();
        publishShellState();
      }
    } catch {
      // A local engine restart can interrupt one poll. Explicit actions report errors.
    } finally {
      schedule();
    }
  }, wait);
}

function updateVoiceStatus(status) {
  voiceStatus = typeof status === "string" ? status : status.state;
  $("#mic-indicator").textContent = ["listening", "processing"].includes(voiceStatus) ? "Mic on" : "";
  updateRegion("session-controls", sessionControls());
  const message = $("#voice-message");
  if (message) message.textContent = voiceMessage();
}

async function toggleVoice() {
  if (!voiceAvailable() || !state.session) return false;
  if (voiceStatus === "starting" || voiceStatus === "stopping") return true;
  if (voiceStatus === "listening" || voiceStatus === "processing") {
    await voice?.stop();
    return false;
  }
  try {
    voice ||= new VoiceSession({
      onStatus: updateVoiceStatus,
      onText: (text) => post("request", { account: selected, prompt: text, input: "voice" }),
      onError: (error) => toast(error.message || error),
    });
    return await voice.start();
  } catch (error) {
    toast(error.message);
    return false;
  }
}

function toggleSession(useVoice = false, active = !state.session) {
  if (sessionTransition) return sessionTransition.then(() => toggleSession(useVoice, active));
  if (active === !!state.session) return Promise.resolve(active ? "active" : "closed");
  sessionTransition = (async () => {
    if (!active && voice) await voice.stop();
    const updated = await post("session", { active });
    if (updated?.session && active && useVoice) void toggleVoice();
    return state.session ? "active" : "closed";
  })().finally(() => {
    sessionTransition = null;
    updateRegion("session-controls", sessionControls());
  });
  return sessionTransition;
}

window.fieldworkToggleSession = async (active) => {
  if (!state) return "closed";
  return toggleSession(voiceAvailable(), active);
};
window.addEventListener("fieldwork-toggle-session", () => window.fieldworkToggleSession());

function changeConnection(online) {
  if (state && (state.online !== online || mutationCount)) return post("connection", { online });
}
window.addEventListener("online", () => changeConnection(true));
window.addEventListener("offline", () => changeConnection(false));

async function exportArtifact(id, format) {
  try {
    const { filename, bytes } = await (await browserDesk).exportArtifact(id, format);
    const url = URL.createObjectURL(bytes);
    const link = Object.assign(document.createElement("a"), { href: url, download: filename });
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    reportError(error);
  }
}

function editDraft() {
  const job = currentJob();
  openModal("edit", "Edit draft", `<h2>${esc(job.title)}</h2>
    <p class="hint">Your wording is saved locally and verified before approval.</p>
    <label class="label" for="editbody">Draft text</label>
    <textarea class="detail-input" id="editbody">${esc(job.body)}</textarea>
    <div class="wrap">${btn("Save edit", "edit", "primary")}${btn("Cancel", "detail", "", attr("id", job.id))}</div>`);
  $("#editbody").focus();
}

function editEmailHeaders() {
  const job = currentJob();
  const { to, cc, subject, recipient_options: recipients } = job.output;
  const label = ({ person, email }) => person ? `${person} (${email})` : email;
  openModal("headers", "Edit email headers", `<h2>${esc(job.title)}</h2>
    <form id="edit-email-headers">
      <label class="label" for="email-to">To</label>
      <select id="email-to" name="to" required>
        ${recipients.map((recipient) =>
          `<option value="${esc(recipient.email)}" ${recipient.email === to ? "selected" : ""}>${esc(label(recipient))}</option>`).join("")}
      </select>
      <p class="hint">Changing the To recipient refreshes the draft.</p>
      <fieldset><legend>Cc</legend>
        ${recipients.map((recipient) =>
          `<label class="check"><input type="checkbox" name="cc" value="${esc(recipient.email)}"
          ${cc.includes(recipient.email) ? "checked" : ""} ${recipient.email === to ? "disabled" : ""}> ${esc(label(recipient))}</label>`).join("")}
      </fieldset>
      <label class="label" for="email-subject">Subject</label>
      <input id="email-subject" name="subject" value="${esc(subject)}" maxlength="200" required>
      <div class="wrap actions"><button class="primary" type="submit">Save email headers</button>
      <button type="button" data-action="detail" ${attr("id", job.id)}>Cancel</button></div>
    </form>`);
  $("#email-subject").focus();
}

function sendSetting(enabled) {
  if (!enabled) return post("settings", { send_on_approve: false });
  openModal("settings", "Email delivery", `<h2>Simulate send on approval?</h2>
    <p>Approving an email will record a send in the mock Gmail outbox.</p>
    <div class="wrap actions">${btn("Enable simulated sends", "enable-send", "primary")}${btn("Cancel", "cancel-dialog")}</div>`);
}

function runRequest(note = false) {
  return post("request", { account: selected, prompt: promptText, input: "typed", note });
}

document.addEventListener("input", (event) => {
  if (event.target.id === "composer") promptText = event.target.value;
  if (event.target.id === "search") {
    searchText = event.target.value;
    if (!searchText.trim()) {
      searchResults = undefined;
      sourceLimit = 12;
      updateRegion("hits", sourceResults());
    }
  }
});

document.addEventListener("submit", (event) => {
  if (event.target.id === "edit-email-headers") {
    event.preventDefault();
    if (mutationCount) return;
    const fields = new FormData(event.target);
    post("edit_email_headers", {
      id: openJob, to: fields.get("to"), cc: fields.getAll("cc"), subject: fields.get("subject"),
    });
    return;
  }
  if (event.target.id === "source-intake") {
    event.preventDefault();
    post("add_source", Object.fromEntries(new FormData(event.target)));
    return;
  }
  if (event.target.id === "sync-policy") {
    event.preventDefault();
    const data = new FormData(event.target);
    const days = data.get("retention_days");
    post("sync_policy", {
      enabled_sources: data.getAll("source"),
      retention_days: days ? Number(days) : null,
    });
    return;
  }
  if (event.target.id !== "vault-search") return;
  event.preventDefault();
  const query = searchText.trim();
  if (query) post("search", { query, account: searchScope === "account" ? selected : undefined });
});

document.addEventListener("change", (event) => {
  const target = event.target;
  if (target.id === "email-to") {
    for (const field of target.form.querySelectorAll('input[name="cc"]')) {
      field.disabled = target.value === field.value;
      if (field.disabled) field.checked = false;
    }
  }
  if (target.id === "ack") updateApproval();
  if (target.id === "account" || target.id === "simulate-account") {
    selected = target.value;
    if (view === "desk") updateRegion("account-context", accountContext());
    else {
      updateRegion("source-maintenance", sourceMaintenance());
      updateRegion("hits", sourceResults());
    }
  }
  if (target.id === "filter") {
    queueFilter = target.value;
    updateRegion("queue-content", queueContent());
  }
  if (target.id === "source-scope") {
    searchScope = target.value;
    sourceLimit = 12;
    if (searchText.trim()) $("#vault-search").requestSubmit();
    updateRegion("hits", sourceResults());
  }
  if (target.id === "merge-kind" || target.id === "merge-primary") {
    updateRegion("merge-controls", mergeForm($("#merge-kind").value, target.id === "merge-primary" ? target.value : ""));
  }
  if (target.id === "send-on-approve") {
    const requested = target.checked;
    target.checked = !!state.settings.send_on_approve;
    sendSetting(requested);
  }
});

const draftActions = {
  "import-edit": () => post("edit", { id: openJob, from_file: true }),
  edit: () => post("edit", { id: openJob, body: $("#editbody").value }),
  reject: () => post("reject", { id: openJob }),
  wake: () => post("wake", { id: openJob }),
  regenerate: () => post("regenerate", { id: openJob, instruction: $("#regenerate-notes").value, revision_mode: $("#revision").value }),
  prioritize: () => post("prioritize", { id: openJob, priority: $("#priority").value }),
  approve: () => {
    const rating = $("#context-complete")?.value;
    return post("approve", {
      id: openJob, acknowledged: !!$("#ack")?.checked,
      context_complete: rating ? rating === "yes" : undefined,
    });
  },
  snooze: () => {
    const hours = Number($("#snooze-time").value);
    return post("snooze", { id: openJob, until: hours ? new Date(Date.now() + hours * 3_600_000).toISOString() : undefined });
  },
};

document.addEventListener("click", (event) => {
  const button = event.target.closest("button[data-action]");
  if (!button || button.disabled) return;
  const { action, id, returnJob, preset, example, ids, format, kind, primary, duplicate } = button.dataset;
  if (action === "dictate") return toggleVoice();
  if (action === "session" || action === "voice-session") return toggleSession(action === "voice-session");
  if (action === "detail") return detail(id);
  if (action === "source") return source(id, returnJob);
  if (action === "jump-source-maintenance") {
    const heading = $("#maintenance-heading");
    heading.focus({ preventScroll: true });
    heading.scrollIntoView({ block: "start" });
    return;
  }
  if (action === "show-more-notes") {
    sourceLimit += 12;
    updateRegion("hits", sourceResults());
    return;
  }
  if (action === "jump-evidence") {
    const evidence = $("#review-evidence");
    evidence.open = true;
    evidence.querySelector("summary").focus();
    evidence.scrollIntoView({ block: "start" });
    return;
  }
  if (action === "preset" || action === "example") {
    promptText = action === "preset" ? state.requests[Number(preset)] : draftExamples[example];
    $("#composer").value = promptText;
    $("#composer").focus();
    return;
  }
  if (action === "run" || action === "note") return runRequest(action === "note");
  if (action === "edit-form") return editDraft();
  if (action === "edit-headers-form") return editEmailHeaders();
  if (Object.hasOwn(draftActions, action)) {
    if (mutationCount) return;
    return draftActions[action]();
  }
  if (action === "bulk-form") return showBulk(ids.split(","));
  if (action === "bulk-confirm" && !mutationCount) return post("bulk", {
    ids: bulkSelection.map((job) => job.id),
    revisions: Object.fromEntries(bulkSelection.map(({ id, revision }) => [id, revision])),
  });
  if (action === "merge-form") return showMerge();
  if (action === "merge") return post("merge", { kind, primary, duplicate });
  if (action === "enable-send") return post("settings", { send_on_approve: true });
  if (action === "cancel-dialog") return $("#modal").close();
  if (action === "simulate") return post("simulate", { account: selected });
  if (action === "connection" && !mutationCount) return changeConnection(!state.online);
  if (action === "export") return exportArtifact(id, format);
  if (action === "research-account") {
    const item = account(selected);
    const prompt = `What do I know about ${item.person || item.org} and ${item.org}?`;
    if (state.session) return post("request", { account: selected, prompt, input: "typed" });
    promptText = prompt;
    $("#composer").value = prompt;
    $("#composer").focus();
    toast("Start a session to research this account.");
    return;
  }
});

document.addEventListener("keydown", (event) => {
  if (!state || event.repeat || event.isComposing) return;
  if (event.ctrlKey && event.altKey && event.code === "Space"
      && !globalThis.webkit?.messageHandlers?.fieldworkSession) {
    event.preventDefault();
    window.fieldworkToggleSession();
  }
  if ((event.ctrlKey || event.metaKey) && event.key === "Enter" && event.target.id === "composer" && state.session) {
    event.preventDefault();
    runRequest();
  }
});

$("#close").onclick = () => $("#modal").close();
$("#modal").addEventListener("close", () => {
  openJob = null;
  openRevision = null;
  modalType = null;
  if (modalTrigger?.isConnected) modalTrigger.focus({ preventScroll: true });
  else if (modalReturn?.view === view) restoreFocus($("#main"), modalReturn.focus);
  modalReturn = null;
  modalTrigger = null;
});
function routeChanged() {
  if ($("#modal").open) $("#modal").close();
  render();
}

function navigate(hash) {
  if (location.hash === hash) return render();
  history.pushState(null, "", hash);
  routeChanged();
}

// Commit in-app navigation before a rapid second activation can open a dialog on the old view.
document.addEventListener("click", (event) => {
  const link = event.target.closest('a[href^="#"]');
  if (!link || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey
      || event.altKey || event.shiftKey || link.target || link.hasAttribute("download")) return;
  if (!["#desk", "#queue", "#vault", "#activity"].includes(link.hash)) return;
  event.preventDefault();
  navigate(link.hash);
});
window.addEventListener("hashchange", routeChanged);
exchange().then((initial) => {
  state = initial;
  sessionResponse = state.response;
  promptText = state.requests[0];
  render();
  schedule();
}).catch((error) => {
  $("#main").textContent = error.message;
});
