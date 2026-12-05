"use strict";

import { VoiceSession } from "./voice-session.js";
import { drawSurvey } from "./survey.js";
import { createDecisions } from "./decisions.js";
import { createToday } from "./today.js";
import { createDataLab } from "./data-lab.js";
import { createMeetings } from "./meetings.js";
import { createKnowledge } from "./knowledge.js";
import { createExperiments } from "./experiments.js";
import { createProjects } from "./projects.js";
import { createPractice } from "./practice.js";
import { createPaperwork } from "./paperwork.js";
import { createTravel } from "./travel.js";
import { createStudio } from "./studio.js";
import { createJournal } from "./journal.js";
import { createTopicChat } from "./topic-chat.js";
import { createIdeas } from "./ideas.js";
import { createCollaborators } from "./collaborators.js";

const $ = (selector) => document.querySelector(selector);
const escapeCharacters = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => escapeCharacters[char]);
const attr = (name, value) => `data-${name}="${esc(value)}"`;
const archive = ["approved", "rejected"];
const reviewable = ["ready", "blocked", "snoozed"];
const salesRoute = "sales";
const views = { home, [salesRoute]: sales, today: () => todayView.render(), decisions: () => decisionView.render(),
  meetings: () => meetingsView.render(), knowledge: () => knowledgeView.render(),
  experiments: () => experimentsView.render(),
  projects: () => projectsView.render(),
  practice: () => practiceView.render(),
  paperwork: () => paperworkView.render(),
  travel: () => travelView.render(),
  studio: () => studioView.render(),
  journal: () => journalView.render(),
  chat: () => topicChatView.render(),
  ideas: () => ideasView.render(),
  collaborators: () => collaboratorsView.render(),
  "data-lab": () => dataLabView.render(), vault, connections, queue, activity, settings };
const wideNavigation = matchMedia("(min-width: 1030px)");
const routeAliases = { desk: salesRoute, "gtm-agent": salesRoute };
const dialogActions = new Set(["detail", "source", "edit-form", "edit-headers-form", "connection-form",
  "clear-drive-form", "disconnect-form", "add-account-form", "resolve-delivery-form", "bulk-form", "merge-form",
  "authorize-source", "reject-form"]);
const destinationConnections = {
  "Gmail drafts": "gmail", "Gmail sent": "gmail", "Drive documents": "drive", "Drive presentations": "drive",
  "Google Slides": "drive", "HubSpot notes": "hubspot", "HubSpot tasks": "hubspot", "Asana tasks": "asana",
  Notion: "notion", "Taming the Dragon": "dragon",
};
const workspacePresets = [
  "Draft a follow-up to the latest customer meeting.",
  "Draft an internal brief on this account.",
  "Draft a customer follow-up and a partner brief.",
  "What's in the queue?",
];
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
let selected;
let promptText;
let view = "";
let queueFilter = "All";
const chosenDestinations = new Map();
let reviewReconnect = false;
let searchText = "";
let searchScope = "all";
let searchResults;
let sourceLimit = 12;
let sessionResponse;
let openJob;
let openRevision;
let loadedJob;
let loadedTrace;
let editSources = [];
let jobRequest;
let inspectionSequence = 0;
let modalType;
let modalTrigger;
let modalReturn;
let modalVersion = 0;
let draftReturn;
let bulkSelection;
let pollTimer;
let toastTimer;
let mutationCount = 0;
let writeQueue = Promise.resolve();
let voice;
let voiceStatus = "idle";
let microphoneActive = false;
let voiceTarget = "";
let voiceError = "";
let sessionTransition;
let localModels;
let checkingModels = false;
let pendingRequest = null;
let requestError = "";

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
const changeCount = (job) => job.change_count ?? changes(job).length;
const warningCount = (job) => job.warning_count ?? warnings(job).length;
const records = () => state.records || [];
const decisionView = createDecisions({
  esc, top, stamp, button: btn, externalURL, records, navigate, repaint: render,
  active: () => view === "decisions", refresh: () => schedule(0),
});
const todayView = createToday({
  esc, top, stamp, button: btn, update: updateRegion, active: () => view === "today",
});
const dataLabView = createDataLab({
  esc, top, stamp, navigate, repaint: render, active: () => view === "data-lab",
});
const meetingsView = createMeetings({
  esc, top, stamp, button: btn, records, repaint: render,
  active: () => view === "meetings", refresh: () => schedule(0),
});
const knowledgeView = createKnowledge({
  esc, top, stamp, button: btn, active: () => view === "knowledge",
  repaint: render, navigate, refresh: () => schedule(0),
});
const experimentsView = createExperiments({
  esc, top, stamp, button: btn, records, active: () => view === "experiments", repaint: render, navigate,
});
const projectsView = createProjects({
  esc, top, stamp, button: btn, active: () => view === "projects",
  repaint: render, refresh: () => schedule(0),
});
const practiceView = createPractice({
  esc, top, stamp, active: () => view === "practice", repaint: render, navigate,
  canDictate: voiceAvailable, microphoneBusy: () => voiceStatus !== "idle",
});
const paperworkView = createPaperwork({
  esc, top, stamp, active: () => view === "paperwork", repaint: render, navigate,
});
const travelView = createTravel({
  esc, top, stamp, button: btn, active: () => view === "travel", repaint: render, navigate,
});
const studioView = createStudio({
  esc, top, stamp, active: () => view === "studio", repaint: render, navigate,
  canDictate: voiceAvailable, microphoneBusy: () => voiceStatus !== "idle",
});
const journalAccess = typeof BroadcastChannel === "function"
  ? new BroadcastChannel("fieldwork-journal-access") : null;
const journalView = createJournal({
  esc, top, stamp, button: btn, active: () => view === "journal", repaint: render, navigate,
  revoke: (id, scopes) => {
    applyJournalRevocation({ id, scopes });
    journalAccess?.postMessage({ id, scopes });
  },
});
const topicChatView = createTopicChat({
  esc, top, stamp, button: btn, active: () => view === "chat", repaint: render, navigate,
});
const ideasView = createIdeas({
  esc, top, stamp, button: btn, active: () => view === "ideas", repaint: render, navigate,
  refresh: () => schedule(0),
});
const collaboratorsView = createCollaborators({
  esc, top, stamp, button: btn, externalURL, active: () => view === "collaborators", repaint: render, navigate,
});
journalAccess?.addEventListener("message", event => applyJournalRevocation(event.data));

function applyJournalRevocation(message) {
  if (typeof message?.id !== "string" || !/^[0-9a-f]{32}$/.test(message.id) || !Array.isArray(message.scopes)) return;
  const source = "journal-" + message.id;
  if (view === "chat" && message.scopes.includes("chat")) topicChatView.revokeReflection(source);
  if (view === "ideas" && message.scopes.includes("ideas")) ideasView.revokeReflection(source);
  if (view === "collaborators" && message.scopes.includes("collaborators")) collaboratorsView.revokeReflection(source);
}
const todayRevision = () => JSON.stringify([state.online, state.last_synced, state.sync_error,
  (state.sources || []).map(({ name, status, count }) => [name, status, count]),
  new Date().toDateString(), new Date().getHours(), new Date().getMinutes()]);
const entities = () => state.entities || [];
const listedJob = (id) => state.jobs.find((job) => job.id === id);
const currentJob = () => loadedJob?.id === openJob ? loadedJob : listedJob(openJob);
const isRunning = (job) => !reviewable.includes(job.stage) && !archive.includes(job.stage);
const needsAttention = (job) => !archive.includes(job.stage)
  && (changeCount(job) || job.stage === "blocked" || warningCount(job) || sourceBlock(job));

function approvalDestination(job) {
  return chosenDestinations.get(job.id) || job.destination;
}

function deliveryOptions(job) {
  const options = (job.output?.delivery_options || job.output?.destination_options || []).map((option) => (
    typeof option === "string" ? { name: option } : { ...option, name: option.destination || option.name }
  ));
  if (options.length && !options.some(({ name }) => name === job.destination)) options.unshift({ name: job.destination });
  return options;
}

function deliveryConnection(destination) {
  return sourceByKey(destinationConnections[destination]);
}

function providerReady(connection, destination) {
  return !connection || (connection.status === "connected" && connection.allow_write
    && (destination !== "Gmail sent" || connection.allow_send));
}

function waitingForProvider(job) {
  const destination = approvalDestination(job);
  const option = deliveryOptions(job).find(({ name }) => name === destination);
  const connection = deliveryConnection(destination);
  if (option?.issue) return option.issue;
  if (option?.ready === false || !providerReady(connection, destination)) {
    return `Approval will be saved. Configure ${connection?.name || destination} in Connections, then continue delivery in Activity.`;
  }
  return "";
}

function deliveryReceipts(job) {
  return (state.outbox || []).filter((entry) => entry.job === job.id || entry.job_id === job.id);
}

function isDeliveryIssue(receipt) {
  return ["failed", "error", "awaiting_connection", "uncertain", "needs_review"].includes(receipt.status);
}

function externalURL(raw) {
  try {
    const url = new URL(raw);
    return url.protocol === "https:" && !url.username && !url.password ? url.href : "";
  } catch {
    return "";
  }
}

const canApprove = (job) => job.stage === "ready" && state.online && !state.syncing
  && !state.sync_error && !changeCount(job) && !job.output?.delivery_issue && !sourceBlock(job);

function sourceBlock(job) {
  const cited = new Set(job.source_names || job.pack?.map((record) => record.source) || []);
  const importing = state.sources?.find((source) => source.catching_up);
  if (importing) return `${importing.name} is still importing. Wait for sync before approving.`;
  const failed = state.sources?.find((source) => source.status === "error" && cited.has(source.name));
  return failed ? `Retry ${failed.name} in Connections before approving.` : "";
}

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

function glyph(name) {
  return `<span class="glyph i-${name}" aria-hidden="true"></span>`;
}

function toast(message) {
  clearTimeout(toastTimer);
  const global = $("#toast");
  const local = $("#modal-toast");
  const notification = $("#modal").open ? local : global;
  global.classList.toggle("visually-hidden", notification !== global);
  if (notification !== local) setText(local, "");
  else setText(global, "");
  setText(notification, message);
  toastTimer = setTimeout(() => {
    if (notification.id === "toast") notification.classList.add("visually-hidden");
    notification.textContent = "";
  }, 5000);
}

function setText(element, text) {
  if (element && element.textContent !== text) element.textContent = text;
}

function status(job) {
  if (changeCount(job)) return badge("Sources changed", "warn");
  if (job.stage === "ready" && sourceBlock(job)) return badge("Waiting for source sync", "warn");
  if (job.stage === "approved") {
    const receipts = deliveryReceipts(job);
    if (receipts.some((entry) => ["uncertain", "needs_review"].includes(entry.status))) return badge("Delivery needs review", "warn");
    if (receipts.some((entry) => ["error", "failed"].includes(entry.status))) return badge("Delivery failed", "warn");
    if (receipts.some((entry) => ["queued", "pending", "delivering", "awaiting_connection"].includes(entry.status))) return badge("Approved · delivery pending");
    if (receipts.length && receipts.every((entry) => ["delivered", "sent", "succeeded"].includes(entry.status))) return badge("Delivered");
  }
  if (job.stage === "ready" && warningCount(job)) return badge("Review findings", "warn");
  const cls = isRunning(job) ? "running" : job.stage === "blocked" ? "warn" : job.stage === "ready" ? "" : "neutral";
  return badge(labels[job.stage] || titleCase(job.stage), cls);
}

function accountSelector(id, value = selected) {
  const accounts = Object.entries(state.accounts);
  const labels = groupBy(accounts, ([, item]) => item.org?.toLocaleLowerCase());
  return `<select id="${id}" aria-label="Account"><option value="">No account selected</option>${accounts.map(([key, item]) =>
    `<option value="${esc(key)}" ${key === value ? "selected" : ""}>${esc(labels.get(item.org?.toLocaleLowerCase()).length > 1 ? identityLabel(item, key, item.org) : item.org)}</option>`,
  ).join("")}</select>`;
}

function deskAccountControls() {
  return `<label for="account">Account</label>${accountSelector("account")}
    ${selected ? btn("Add account", "add-account-form", "small quiet") : ""}`;
}

function identityLabel(item, id, title) {
  return [title, item.email || item.domain || item.person || item.deal || id.slice(-8)].filter(Boolean).join(" · ");
}

function belongsToAccount(entry, key) {
  return !!key && (entry.account === key || !!entry.accounts?.includes(key));
}

function connectionLabel() {
  return state.syncing ? "Syncing sources" : state.sync_enabled === false ? "Sync paused" : state.online ? "Online" : "Offline";
}

function connection() {
  const indicator = badge(connectionLabel(), state.online ? "" : "neutral");
  return `<span class="connection-indicator">${indicator}</span>`;
}

function top(title, description) {
  return `<div class="top"><div><h1>${esc(title)}</h1><p>${esc(description)}</p></div><div class="wrap connection-actions" id="connection">${connection()}</div></div>`;
}

function emptyState(title, message, controls = "", icon = "file") {
  return `<div class="listbox empty"><span class="empty-icon">${glyph(icon)}</span>
    <div><strong>${esc(title)}</strong><p>${esc(message)}</p>${controls}</div></div>`;
}

function jobSummary(job) {
  const text = (job.preview || job.task_prompt || job.prompt || job.body || "").replace(/\s+/g, " ").trim();
  const excerpt = text.length > 112 ? `${text.slice(0, 109)}…` : text;
  return [stamp(job.created), excerpt].filter(Boolean).join(" · ");
}

function table(jobs, destination = "") {
  const showDestination = !destination;
  if (!jobs.length) {
    return emptyState("No drafts here yet", "Your requests will appear here as soon as they are queued.");
  }
  const titles = groupBy(jobs, (job) => job.title);
  return `<div class="listbox"><table class="table" aria-label="${esc(destination ? `${destination} drafts` : "Recent drafts")}">
    <thead><tr><th scope="col">Draft</th><th scope="col">Account</th>${showDestination ? '<th scope="col">Destination</th>' : ""}<th scope="col">Status</th></tr></thead>
    <tbody>${jobs.map((job) => `<tr>
      <td class="draft-cell">${btn(job.title, "detail", "linkbtn", attr("id", job.id) + (titles.get(job.title).length > 1
        ? ` aria-describedby="draft-context-${esc(job.id)}"` : ""))}
      ${titles.get(job.title).length > 1 ? `<div class="meta draft-summary" id="draft-context-${esc(job.id)}">${esc(jobSummary(job))}</div>` : ""}
      ${job.priority && job.priority !== "normal" ? `<div class="meta">${esc(titleCase(job.priority))} priority</div>` : ""}
      <span class="mobile-cell"><span class="visually-hidden">Account: </span>${esc(account(job.account).org)}${showDestination ? ` · <span class="visually-hidden">Destination: </span>${esc(job.destination)}` : ""}</span></td>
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
    idle: "Dictate", listening: "Stop dictation", starting: "Cancel microphone request",
    processing: microphoneActive ? "Stop dictation" : "Finishing dictation…", stopping: "Finishing dictation…",
  }[voiceStatus] || "Stop dictation";
  const finishingVoice = voiceStatus === "stopping" || (voiceStatus === "processing" && !microphoneActive);
  const disabled = !!pendingRequest || !promptText?.trim();
  return btn("Run request", "run", "primary", `aria-disabled="${disabled}"`)
    + btn("Save as note", "note", "", `aria-disabled="${disabled}"`)
    + (voiceAvailable() ? btn(voiceLabel, "dictate", "quiet", `aria-disabled="${finishingVoice}" aria-describedby="voice-message voice-error"`) : "")
    + btn("End session", "session", "quiet", `aria-disabled="${!!sessionTransition}"`);
}

function voiceMessage() {
  if (!voiceAvailable()) return "Local dictation is unavailable on this device. You can type a request instead.";
  const target = voiceTarget ? ` for ${voiceTarget}` : "";
  return {
    listening: `Listening${target}. Speak a request and Fieldwork runs it after transcribing.`,
    processing: microphoneActive ? `Transcribing${target}. The microphone is still listening.` : `Microphone off. Finishing transcription${target}.`,
    starting: "Waiting for the microphone.",
    stopping: microphoneActive ? "Stopping the microphone…" : `Microphone off. Finishing transcription${target}.`,
  }[voiceStatus] || "";
}

function accountContext() {
  if (!selected) {
    return `<h2>Account context</h2><p class="sub">Add an account to group its people, opportunities, and drafts. You can also search across the entire vault.</p>
      <div class="wrap actions">${btn("Add account", "add-account-form", "small")}<a class="quiet-link" href="#connections">Connect a source</a></div>`;
  }
  const item = account(selected);
  const summaries = entities().filter((entry) => belongsToAccount(entry, selected));
  const sourceNotes = records().filter((entry) => belongsToAccount(entry, selected) && !entry.kind && entry.source !== "Fieldwork");
  const list = summaries.length ? summaries : sourceNotes;
  return `<div class="between"><h2>Account context</h2></div>
    <div class="account">${esc(item.org)}</div><p class="muted">${[item.person, item.deal].filter(Boolean).map(esc).join(" · ")}</p>
    ${list.length ? `<div class="source-list">${list.slice(0, 5).map((entry) => `<div class="source-row">
      ${btn(entry.title, "source", "linkbtn", attr("id", entry.id))}
      ${entry.identity_review ? badge("Check identity", "warn") : `<span class="meta">${esc(entry.kind ? titleCase(entry.kind) : entry.source)}</span>`}
    </div>`).join("")}</div>` : '<p class="hint">No notes have been linked to this account.</p>'}
    <div class="wrap actions">${btn("Prepare for this account", "research-account", "small", `aria-disabled="${!!pendingRequest}"`)}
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
    <h2 id="research-heading" tabindex="-1">${heading}</h2>${markdown(text, { pack: sources, resolveVault: true })}
    ${sources?.length ? `<details><summary>Sources · ${sources.length}</summary>${sourceList(sources)}</details>` : ""}
  </section>`;
}

function requestFeedback() {
  if (pendingRequest) return `<div class="session-feedback wrap">${badge("Working", "running")}<span>${
    pendingRequest === "research" ? "Researching this account…" : "Processing your request…"
  }</span></div>`;
  if (requestError) return `<p class="request-error">${esc(requestError)}</p>`;
  return sessionResponse?.kind === "research" ? "" : responseMarkup();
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
  return `<div class="panel notebook">${[...groups].map(([sessionId, notes], index) => `<details ${attr("focus-key", sessionId)} ${index === 0 ? "open" : ""}>
      <summary>${sessionId === state.session ? "Current session" : `Session · ${esc(stamp(notes.at(-1).stamp))}`} <span class="meta">· ${notes.length} ${notes.length === 1 ? "entry" : "entries"}</span></summary>
      ${notes.slice().reverse().map((note) => `<div class="box-row"><div class="meta">${esc([
        stamp(note.stamp), state.accounts[note.account]?.org, note.input ? titleCase(note.input) : "",
      ].filter(Boolean).join(" · "))}</div>${notebookEntry(note)}</div>`).join("")}
    </details>`).join("")}</div>`;
}

function homeWorkflow() {
  const active = !!state.session;
  const detail = active && selected ? `Pick up your session for ${account(selected).org}.`
    : "Turn meeting notes and account records into follow-ups, briefs, and sales decks you can check against the source.";
  return `<p>${esc(detail)}</p>
    <a class="action primary" href="#sales">${active ? "Resume session" : "Open Sales & Market"}${glyph("arrow")}</a>`;
}

function homeReview() {
  const ready = state.jobs.filter(({ stage }) => stage === "ready").length;
  const detail = ready ? `${ready} ${ready === 1 ? "draft is" : "drafts are"} ready to review.`
    : state.jobs.length ? "Check draft progress and delivery."
      : "Drafts will appear here for a source check before approval.";
  return `<span class="empty-icon">${glyph("review")}</span><div><h2>Review queue</h2><p class="sub">${esc(detail)}</p>
    <a class="home-link" href="#queue">Open review queue${glyph("arrow")}</a></div>`;
}

function home() {
  return `<section class="home-hero">
      <div class="hero-copy"><h1>Your local<br class="hero-break"> workspace.</h1><div id="home-workflow">${homeWorkflow()}</div></div>
      <div class="hero-map" aria-hidden="true"><canvas width="576" height="416"></canvas></div>
      <div class="wrap connection-actions" id="connection">${connection()}</div>
    </section>
    <div class="home-grid">
      <section class="panel" id="home-review">${homeReview()}</section>
      <section class="panel"><span class="empty-icon">${glyph("vault")}</span><div>
        <h2>Context vault</h2><p class="sub">Find the people, accounts, and records behind your work.</p>
        <a class="home-link" href="#vault">Browse vault${glyph("arrow")}</a></div></section>
    </div>`;
}

function sales() {
  const requestLabels = ["Follow-up", "Account brief", "Both drafts", "Queue status"];
  return top("Sales & Market", "Draft from your local vault. Review the work when you reconnect.")
    + `<div class="grid desk-grid"><section class="panel writing-panel"><div class="between"><h2>Work session</h2>
      <span id="session-state" role="status">${badge(state.session ? "Session active" : "Session closed", state.session ? "" : "neutral")}</span></div>
      <div class="form-row" id="desk-accounts">${deskAccountControls()}</div>
      <div class="between composer-label"><label class="label" for="composer">Request</label>
        ${state.session ? `<span class="shortcut" id="request-shortcut">Run <kbd>${/Mac/.test(navigator.platform) ? "Command" : "Ctrl"}</kbd>+<kbd>Enter</kbd></span>` : ""}</div>
      <textarea class="composer" id="composer" ${state.session ? 'aria-describedby="request-shortcut"' : ""} maxlength="8000" placeholder="Draft a follow-up or ask about this account" spellcheck="true">${esc(promptText)}</textarea>
      <div class="wrap presets" role="group" aria-label="Example requests">${requestLabels.map((label, index) => btn(label, "preset", "small quiet", attr("preset", index))).join("")}</div>
      <div id="session-controls" class="wrap actions" aria-busy="${!!pendingRequest}">${sessionControls()}</div>
      <p class="hint" id="voice-message" role="status">${esc(voiceMessage())}</p>
      <p class="request-error" id="voice-error" role="alert">${esc(voiceError)}</p>
      <div id="request-feedback" class="request-feedback" role="status" tabindex="-1">${requestFeedback()}</div>
      <details class="draft-examples"><summary>Other draft types</summary>
        <div class="wrap actions">${Object.keys(draftExamples).map((label) => btn(label, "example", "small quiet", attr("example", label))).join("")}</div>
      </details>
    </section><section class="panel right" id="account-context">${accountContext()}</section></div>
    <div id="session-response" aria-live="polite">${sessionResponse?.kind === "research" ? responseMarkup() : ""}</div>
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

function filteredJobs() {
  return state.jobs.filter((job) => (
    queueFilter === "All"
    || (queueFilter === "Needs attention" ? needsAttention(job) || deliveryReceipts(job).some(isDeliveryIssue) : job.stage === queueFilter.toLowerCase())
  )).sort(queueOrder);
}

function queueContent(jobs = filteredJobs()) {
  if (!jobs.length) {
    if (!state.jobs.length) return emptyState("No drafts here yet", "Start a work session to create your first draft.",
      '<a class="home-link" href="#sales">Open Sales & Market</a>', "review");
    return emptyState("No matching drafts", "Show all drafts or choose another status.",
      btn("Show all drafts", "clear-filter", "small"), "review");
  }
  return [...groupBy(jobs, (job) => job.destination)].map(([destination, rows]) => {
    const ready = rows.filter((job) => canApprove(job) && !warningCount(job));
    const label = `Approve ready (${ready.length})`;
    return `<div class="section-title"><h2>${esc(destination)}</h2>
      ${btn(label, "bulk-form", "small", `${attr("ids", ready.map((job) => job.id).join(","))} aria-label="${esc(`${label} for ${destination}`)}"`, !ready.length)}</div>
      ${table(rows, destination)}`;
  }).join("");
}

function refreshQueue() {
  const jobs = filteredJobs();
  updateRegion("queue-content", queueContent(jobs));
  const ready = jobs.filter((job) => job.stage === "ready").length;
  setText($("#queue-status"), `${jobs.length} ${jobs.length === 1 ? "draft" : "drafts"}. ${ready} ready to review.`);
}

function queue() {
  return top("Review queue", "Check each draft against its sources, then approve delivery to its destination.")
    + `<div class="bar queue-tools">
      <label>Show <select id="filter">${["All", "Ready", "Needs attention", "Snoozed", "Approved", "Rejected"].map((filter) =>
        `<option ${filter === queueFilter ? "selected" : ""}>${filter}</option>`,
      ).join("")}</select></label>
    </div>
    <p class="hint" id="approval-mode">${approvalMode()}</p>
    <p class="visually-hidden" id="queue-status" role="status"></p>
    <div id="queue-content">${queueContent()}</div>`;
}

function approvalMode() {
  return state.settings?.send_on_approve ? "Approving an email sends it through Gmail." : "Approving an email creates a Gmail draft.";
}

function sourceCard(entry) {
  const sourceLabel = entry.kind ? titleCase(entry.kind) : entry.source;
  const snippet = (entry.body || "")
    .replace(/\[\[[^\]\n]+\]\]/g, "")
    .replace(/^\s*[-*+]\s+/gm, "")
    .replace(/\s+/g, " ").trim();
  return `<article class="panel source-card">
    <div class="wrap"><span class="meta">${esc([sourceLabel, entry.version ? `v${entry.version}` : ""].filter(Boolean).join(" · "))}</span>
      ${entry.identity_review ? badge("Check identity", "warn") : ""}</div>
    <h3>${btn(entry.title || entry.id, "source", "linkbtn", attr("id", entry.id))}</h3>
    ${entry.org && entry.org !== entry.title ? `<div class="muted">${esc(entry.org)}</div>` : ""}
    <p>${esc(snippet.length > 205 ? `${snippet.slice(0, 202)}…` : snippet)}</p>
    ${entry.note_path ? `<div class="meta note-path">${esc(entry.note_path)}</div>` : ""}
  </article>`;
}

function scopedSources() {
  const all = new Map([...entities(), ...records()].map((entry) => [entry.id, entry]));
  const results = searchResults || [...all.values()];
  return results.filter((entry) => (
    searchScope === "all"
    || (searchScope === "account" ? belongsToAccount(entry, selected) : entry.kind === searchScope)
  ));
}

function sourceResults(scoped = scopedSources()) {
  const visible = scoped.slice(0, sourceLimit);
  return scoped.length
    ? `<p class="meta result-count">${visible.length < scoped.length ? `${visible.length} of ` : ""}${scoped.length} ${scoped.length === 1 ? "note" : "notes"}</p>
        <div class="cards">${visible.map(sourceCard).join("")}</div>
        ${visible.length < scoped.length ? `<div class="actions">${btn("Show more notes", "show-more-notes", "small")}</div>` : ""}`
    : searchText.trim() || searchScope !== "all"
      ? emptyState("No matching vault notes.", "Try a different phrase or search all notes.",
        btn("Clear search and filters", "clear-search", "small"), "search")
      : emptyState("Your vault is empty", "Connect a source to import records into this workspace.",
        '<a class="home-link" href="#connections">Manage connections</a>', "vault");
}

function refreshVault(announce = true) {
  const notes = scopedSources();
  updateRegion("hits", sourceResults(notes));
  if (announce) setText($("#vault-status"), $(".result-count")?.textContent || "No matching notes.");
}

function searchAccount() {
  return searchScope === "account" ? selected : undefined;
}

function vault() {
  return top("Context vault", "Search people, accounts, deals, and source notes on this device.")
    + `<div class="vault-tools"><form id="vault-search" class="search-bar" role="search" aria-label="Vault">
      <label class="label" for="search">Search vault</label>
      <input type="search" id="search" placeholder="Try a name, company, or topic" value="${esc(searchText)}">
      <label class="visually-hidden" for="source-scope">Filter notes</label>
      <select id="source-scope">${Object.entries({ all: "All notes", ...(selected ? { account: "Selected account" } : {}), person: "People", org: "Organizations", deal: "Deals" }).map(([value, label]) =>
        `<option value="${value}" ${searchScope === value ? "selected" : ""}>${label}</option>`,
      ).join("")}</select>
      <button type="submit">Search</button>
    </form>${btn("Manage sources", "jump-source-maintenance", "linkbtn")}</div>
    <section aria-labelledby="vault-results-heading">
      <h2 class="visually-hidden" id="vault-results-heading">Vault results</h2>
      <p class="visually-hidden" id="vault-status" role="status"></p>
      <div id="hits">${sourceResults()}</div>
    </section>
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

function sourceMaintenance(kind = "person", primary = "", duplicate = "") {
  const merge = entities().length ? `<details><summary>Merge duplicate entities</summary><div id="merge-controls">${mergeForm(kind, primary, duplicate)}</div></details>` : "";
  const connectionsLink = '<div class="wrap"><a class="action small" href="#connections">Manage connections</a></div>';
  return connectionsLink
    + (merge || '<p class="sub">People, companies, and deals appear here as the vault imports sources.</p>');
}

function syncPolicy(connectors) {
  const { enabled_sources: enabled, retention_days: days } = state.sync_policy;
  return `<details open><summary>Source sync settings</summary>
    <form id="sync-policy">
      <fieldset><legend>Sources to sync</legend>
        <div class="connector-list">${connectors.map((item) => `<label class="check">
          <input name="source" type="checkbox" value="${esc(item.name)}" ${(enabled || []).includes(item.name) ? "checked" : ""}>${esc(item.name)}</label>`).join("")}</div>
      </fieldset>
      <div class="form-row"><label for="retention-days">Keep source records for</label>
        <input type="number" id="retention-days" name="retention_days" min="1" placeholder="Unlimited" value="${esc(days)}">
        <span>days</span><button type="submit">Save sync settings</button>
      </div>
    </form>
  </details>`;
}

function connectionStatus(item) {
  if (item.status === "paused") return ["Sync paused", "neutral"];
  if (item.status === "connected") return ["Connected", ""];
  if (item.configured || item.status === "setup required") return ["Setup saved", "neutral"];
  return ["Not connected", "neutral"];
}

function syncAge(date) {
  const seconds = Math.max(0, Math.floor((Date.now() - Date.parse(date)) / 1000));
  if (seconds < 5) return "just now";
  if (seconds < 60) return `${seconds}s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
}

function syncTime(date) {
  return `<time data-sync-age datetime="${esc(date)}" title="${esc(stamp(date))}">${syncAge(date)}</time>`;
}

function connectorProgress(name, progress, saved) {
  if (!progress && !saved) return "";
  const { phase, started_at: started, records_checked: records, requests_completed: requests } = progress || {};
  const overall = progress?.backfill || saved;
  const age = started ? ` · Started ${syncTime(started)}` : "";
  const saving = phase === "saving" ? " · Waiting to save" : "";
  if (overall) {
    const { checked, total, unit, estimated, known_remaining: knownRemaining } = overall;
    const checkedText = checked.toLocaleString();
    if (total == null) {
      const remaining = knownRemaining ? `At least ${knownRemaining.toLocaleString()} left` : "Total still unknown";
      return `<p class="meta">${checkedText} ${esc(unit)} checked · ${remaining}${saving}</p>`;
    }
    const left = Math.max(0, total - checked);
    const percent = total ? Math.min(100, Math.floor(checked / total * 100)) : 100;
    const estimate = estimated ? "~" : "";
    const remaining = estimated && !left ? "Estimate reached · checking for more" : `${estimate}${left.toLocaleString()} left`;
    return `<div class="connector-progress">
      <p class="meta">${checkedText} / ${estimate}${total.toLocaleString()} ${esc(unit)} overall · ${remaining} · ${estimate}${percent}%${saving}</p>
      <progress max="${Math.max(1, total)}" value="${total ? Math.min(checked, total) : 1}" aria-label="${esc(`${name} overall sync progress`)}"></progress>
    </div>`;
  }
  if (phase === "saving") return `<p class="meta">Check finished · Waiting to save</p>`;
  const status = records ? `${records} ${records === 1 ? "record" : "records"} checked`
    : requests ? `${requests} provider ${requests === 1 ? "request" : "requests"} completed` : "Checking source…";
  return `<p class="meta">${status}${age}</p>`;
}

function connectionCards() {
  const items = state.connections || [];
  if (!items.length) return '<p class="sub">No source connections are available.</p>';
  return items.map((item) => {
    const sync = state.sources?.find(({ name }) => name === item.name);
    const progress = state.sync_progress?.[item.name];
    const isFolder = item.name === "Local folders";
    const needsDriveFolders = item.key === "drive" && item.status === "connected" && !item.source_folder_ids;
    let [label, color] = connectionStatus(sync?.status === "paused" ? { status: "paused" } : item);
    if (needsDriveFolders) [label, color] = ["Choose folders", "neutral"];
    else if (progress) [label, color] = [progress.phase === "saving" ? "Saving" : "Syncing", "neutral"];
    else if (sync?.status === "error") [label, color] = ["Sync needs attention", "warn"];
    else if (sync?.catching_up && sync.status !== "paused") {
      label = !isFolder && state.sync_enabled === false ? "Sync paused"
        : state.online || isFolder || state.syncing ? "Import in progress" : "Waiting to reconnect";
      color = "neutral";
    }
    const configured = item.configured || item.status === "connected";
    const oauthReady = item.oauth && item.client_id && state.online;
    const credentials = (item.setup_links || []).find(([, url]) => externalURL(url));
    const action = (label, name, css = "small", disabled = false) => btn(label, name, css,
      `${attr("id", item.key || item.name)} aria-label="${esc(`${label} · ${item.name}`)}"`, disabled);
    return `<article class="panel connection-card">
      <div class="between"><h2>${esc(item.name)}</h2>${badge(label, color)}</div>
      ${item.account_label ? `<p class="muted">${esc(item.account_label)}</p>` : ""}
      ${isFolder && item.paths?.length ? `<p class="meta">${item.paths.length} ${item.paths.length === 1 ? "folder" : "folders"}</p>` : ""}
      ${sync && item.status === "connected" ? `<p class="meta">${Number(sync.count ?? 0).toLocaleString()} vault records${sync.last_sync ? ` · Synced ${syncTime(sync.last_sync)}` : ` · ${esc(cursorStatus(sync))}`}</p>` : ""}
      ${needsDriveFolders ? '<p class="meta">Drive sync needs at least one selected folder.</p>' : connectorProgress(item.name, progress, sync?.backfill_progress)}
      ${!progress && (item.error || sync?.detail) ? `<p class="callout">${esc(item.error || sync.detail)}</p>` : ""}
      ${!progress && Date.parse(sync?.retry_at) > Date.now() ? `<p class="hint">Next automatic retry · ${esc(stamp(sync.retry_at))}</p>` : ""}
      ${isFolder && Number(sync?.skipped_count) > 0 ? `<details class="folder-skips">
        <summary>${esc(sync.skipped_count)} ${Number(sync.skipped_count) === 1 ? "file skipped" : "files skipped"}</summary>
        ${Array.isArray(sync.skipped_detail) ? `<ul>${sync.skipped_detail.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>`
          : `<p class="hint preserve">${esc(sync.skipped_detail || "Some files could not be imported.")}</p>`}</details>` : ""}
      <div class="wrap actions">${action(configured ? "Configure" : "Set up", "connection-form")}
        ${!configured && credentials ? `<a class="quiet-link" href="${esc(externalURL(credentials[1]))}" target="_blank" rel="noopener noreferrer">${esc(credentials[0])}</a>` : ""}
        ${oauthReady ? action(item.status === "connected" ? "Authorize again" : "Authorize", "authorize-source", "small quiet") : ""}
        ${item.key === "drive" && sync?.cached_count ? action("Clear local records", "clear-drive-form", "small quiet", state.sync_enabled || state.syncing) : ""}
        ${configured ? action("Disconnect", "disconnect-form", "small quiet") : ""}</div>
    </article>`;
  }).join("");
}

function syncSummary() {
  const lastSync = state.last_synced;
  const active = Object.entries(state.sync_progress || {}).find(([, progress]) => progress.phase === "checking");
  const activity = active ? `Syncing ${esc(active[0])}…` : "Checking connected sources…";
  return `<div class="between sync-bar">
    <div><h2>Vault sync</h2><p class="hint">${state.sync_enabled === false
      ? "Source sync is paused. Local drafting is available." : state.syncing ? activity : state.online
        ? lastSync ? `Last synced ${syncTime(lastSync)}` : "Connected sources sync automatically."
        : "Waiting for a network connection. Local drafting is available."}</p></div>
    <div class="wrap">${btn("Sync now", "sync-now", "small", "", !state.online || state.syncing)}
      ${btn(state.sync_enabled === false ? "Resume sync" : "Pause sync", "connection", "small quiet")}</div></div>
    ${state.sync_error ? `<p class="callout" role="status">${esc(state.sync_error)}</p>` : ""}`;
}

function connections() {
  return top("Connections", "Keep the vault current with your accounts and local folders.")
    + `<section class="panel" id="sync-summary">${syncSummary()}</section>
      <div class="section-title"><h2>Sources</h2></div>
      <section class="cards connection-cards" id="connection-cards" aria-label="Source connections">${connectionCards()}</section>`;
}

function managedSettings() {
  const policy = state.managed_policy;
  if (!policy) return "";
  const names = policy.enabled_sources || policy.allowed_sources;
  const days = policy.retention_days;
  return `<section class="panel settings-panel"><h2>Managed workspace</h2>
    <p>${esc(policy.organization || policy.org || "Your organization")} controls source access and retention.</p>
    ${names ? `<p class="hint">Sources · ${esc(names.join(", ") || "None")}</p>` : ""}
    ${days != null ? `<p class="hint">Retention · ${esc(days)} days</p>` : ""}</section>`;
}

function modelCheck() {
  if (!localModels) return "";
  if (!localModels.available) return '<p class="hint">Ollama is unavailable on this device. Start Ollama and check again.</p>';
  const labels = { installed: "Installed", missing: "Missing locally", revision_mismatch: "Different revision installed" };
  return `<dl class="local-models">${localModels.models.map((model) =>
    `<dt>${esc(model.name)}</dt><dd>${esc(labels[model.status])} · ${esc(model.roles.map(titleCase).join(", "))}
    ${model.revision ? `<span class="meta" title="${esc(model.revision)}">Revision ${esc(model.revision.slice(0, 12))}</span>` : ""}</dd>`
  ).join("")}</dl>`;
}

async function checkModels() {
  if (checkingModels) return;
  checkingModels = true;
  const button = $('[data-action="check-models"]');
  button?.setAttribute("aria-disabled", "true");
  setText($("#local-model-status"), "Checking local models…");
  try {
    localModels = await inspect("models", {});
    updateRegion("local-model-check", modelCheck());
    setText($("#local-model-status"), localModels.available
      ? "Local model check complete." : "Ollama is unavailable on this device. Start Ollama and check again.");
  } catch (error) {
    reportError(error);
  } finally {
    checkingModels = false;
    $('[data-action="check-models"]')?.removeAttribute("aria-disabled");
    if ($("#local-model-status")?.textContent === "Checking local models…") setText($("#local-model-status"), "");
  }
}

function settings() {
  const profile = state.voice_profile || {};
  const connectors = state.sources || [];
  const managed = managedSettings();
  const options = (values, selected) => values.map((value) => `<option value="${esc(value)}" ${value === selected ? "selected" : ""}>${esc(value || "None")}</option>`).join("");
  return top("Settings", "Set your email delivery preference, writing profile, and vault policy.")
    + `<div class="settings-grid">
      <section class="panel settings-panel"><h2>Email delivery</h2>
        <label class="check"><input type="checkbox" id="send-on-approve" ${state.settings?.send_on_approve ? "checked" : ""}> Send email on approval</label>
        <p class="hint" id="approval-mode">${approvalMode()}</p></section>
      <section class="panel settings-panel"><h2>Local workspace</h2>
        <p>${esc(state.storage?.label || "Vault and drafts on this device")}</p>
        ${state.storage?.path ? `<p class="meta note-path">${esc(state.storage.path)}</p>` : ""}
        <p class="hint">${esc(voiceAvailable() ? "On-device dictation is available." : "On-device dictation is unavailable.")}</p>
        <p class="hint">${esc(state.storage?.description)}</p>
        ${btn("Check local models", "check-models", "small", `aria-disabled="${checkingModels}"`)}
        <p class="visually-hidden" id="local-model-status" role="status"></p>
        <div id="local-model-check">${modelCheck()}</div></section>
      <section class="panel settings-panel"><h2>Writing profile</h2>
        <p class="hint">Set the greeting, closing, and signature for new email drafts.</p>
        <form id="voice-profile" class="settings-form">
          <label for="voice-greeting">Greeting</label><select id="voice-greeting" name="greeting">${options(["Hi", "Hello", "Dear"], profile.greeting)}</select>
          <label for="voice-closing">Closing</label><select id="voice-closing" name="closing">${options(["Thanks,", "Thank you,", "Best,", "Regards,", "Best regards,", "All the best,", ""], profile.closing)}</select>
          <label for="voice-signature">Signature</label><input type="text" id="voice-signature" name="signature" value="${esc(profile.signature)}" maxlength="80">
          <label for="voice-sentence-length">Maximum words per sentence</label><input type="number" id="voice-sentence-length" name="max_sentence_words" value="${esc(profile.max_sentence_words ?? 24)}" min="5" max="55" required>
          <button type="submit">Save writing profile</button></form></section>
      ${managed || (state.sync_policy && connectors.length ? `<section class="panel settings-panel"><h2>Vault policy</h2>${syncPolicy(connectors)}</section>` : "")}
    </div>`;
}

function mergeForm(kind = "person", primary = "", duplicate = "") {
  const options = entities().filter((entry) => entry.kind === kind);
  const candidate = options.some((entry) => entry.id === primary) ? primary : options[0]?.id;
  const option = (entry, chosen) => `<option value="${esc(entry.id)}" ${entry.id === chosen ? "selected" : ""}>${esc(entry.identity_review ? identityLabel(entry, entry.id, entry.title) : entry.title)}</option>`;
  return `<div class="merge-fields">
    <div><label for="merge-kind">Entity type</label><select id="merge-kind">${["person", "org", "deal"].map((value) =>
      `<option value="${value}" ${kind === value ? "selected" : ""}>${{ person: "Person", org: "Organization", deal: "Deal" }[value]}</option>`,
    ).join("")}</select></div>
    <div><label for="merge-primary">Keep</label><select id="merge-primary">${options.map((entry) => option(entry, candidate)).join("")}</select></div>
    <div><label for="merge-duplicate">Merge into it</label><select id="merge-duplicate">${options.filter((entry) => entry.id !== candidate).map((entry) => option(entry, duplicate)).join("")}</select></div>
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

function inspectionAttrs(kind, id, destination = "", revision = "") {
  return [attr("inspection", kind), attr("id", id), attr("destination", destination), attr("revision", revision)].join(" ");
}

function inspectionKey(element) {
  const { inspection, id, destination, revision } = element.dataset;
  return JSON.stringify([inspection, id, destination, revision]);
}

async function inspect(kind, data) {
  const response = await fetch(`/api/${kind}?${new URLSearchParams(data)}`, { cache: "no-store" });
  const result = await response.json();
  if (!response.ok) throw Error(result.error || "Could not open this item.");
  return result;
}

async function inspectDisclosure(element) {
  if (!element.open || element.dataset.loaded || element.dataset.loading) return;
  const content = element.querySelector("[data-inspection-content]");
  const { inspection, id, destination, revision } = element.dataset;
  element.dataset.loading = "true";
  content.setAttribute("aria-busy", "true");
  content.textContent = "Loading from the local workspace…";
  try {
    let result;
    if (inspection === "trace" && loadedTrace?.job === id && loadedTrace.revision === revision) {
      result = { trace: loadedTrace.rows, inferences: loadedTrace.inferences, revision };
    } else if (inspection === "inference") {
      result = await inspect(inspection, { id, call: destination });
    } else result = await inspect(inspection, destination ? { id, destination } : { id });
    if (!element.isConnected) return;
    if (inspection === "trace") {
      if (result.revision !== revision) throw Error("The draft changed. Reopen it to inspect the new trace.");
      loadedTrace = { job: id, revision, rows: result.trace || [], inferences: result.inferences || [] };
      content.innerHTML = traceBody(loadedTrace.rows, id, loadedTrace.inferences);
    } else if (inspection === "delivery") content.innerHTML = deliveryBody(payload(result));
    else if (inspection === "inference") content.innerHTML = inferenceBody(result);
    else content.innerHTML = editBody(result);
    element.dataset.loaded = "true";
  } catch (error) {
    if (element.isConnected) content.textContent = error.message;
  } finally {
    content.removeAttribute("aria-busy");
    delete element.dataset.loading;
  }
}

function deliveryLabel(receipt) {
  return {
    pending: "Awaiting delivery", delivering: "Delivering", awaiting_connection: "Waiting for connection",
    failed: "Delivery failed", uncertain: "Delivery needs review", delivered: "Delivered",
  }[receipt.status] || titleCase(receipt.status);
}

function deliveries(receipts) {
  return receipts.map((row) => {
    const item = payload(row);
    const pending = ["pending", "delivering", "awaiting_connection"].includes(row.status);
    const remote = externalURL(row.remote_url || row.url);
    const id = row.job || row.job_id;
    const waiting = row.status === "awaiting_connection";
    const inspect = state.compact && row.has_content ? inspectionAttrs("delivery", id, row.destination) : "";
    return `<details class="delivery-receipt" ${attr("focus-key", JSON.stringify([id, row.destination]))} ${inspect}><summary>${esc(row.destination)}${item.title ? ` · ${esc(item.title)}` : ""}
      ${row.status ? badge(deliveryLabel(row), isDeliveryIssue(row) ? "warn" : pending ? "neutral" : "") : ""}</summary>
      <span class="meta">${esc(stamp(row.stamp))}${item.mode ? ` · ${esc(titleCase(item.mode))}` : ""}</span>
      ${row.detail ? `<p class="preserve">${esc(row.detail)}</p>` : ""}
      ${remote ? `<p><a class="quiet-link" href="${esc(remote)}" target="_blank" rel="noopener noreferrer">Open delivered item</a></p>` : ""}
      ${Array.isArray(row.receipts) && row.receipts.length ? `<ul>${row.receipts.map((entry) => {
        const link = externalURL(entry.url || entry.remote_url);
        const name = entry.destination || entry.provider || entry.id || "Delivery record";
        return `<li>${link ? `<a class="quiet-link" href="${esc(link)}" target="_blank" rel="noopener noreferrer">${esc(name)}</a>` : esc(name)}${entry.id ? ` · ${esc(entry.id)}` : ""}</li>`;
      }).join("")}</ul>` : ""}
      ${waiting ? '<p class="hint">Configure the destination in <a class="quiet-link" href="#connections">Connections</a>, then continue delivery.</p>' : ""}
      ${id && (waiting || row.status === "failed") ? btn(waiting ? "Continue delivery" : "Retry delivery", "retry-delivery", "small", `${attr("id", id)} ${attr("destination", row.destination)}`, !state.online || (waiting && !providerReady(deliveryConnection(row.destination), row.destination))) : ""}
      ${id && row.status === "uncertain" ? btn("Record provider receipt", "resolve-delivery-form", "small", `${attr("id", id)} ${attr("destination", row.destination)}`) : ""}
      ${inspect ? '<div data-inspection-content></div>' : deliveryBody(item)}</details>`;
  }).join("");
}

function deliveryBody(item) {
  return `${emailMetadata(item)}${markdown(item.body || item.note || "")}${taskList(item.tasks)}
    ${item.source_ids?.length ? `<p class="meta note-path">Sources · ${item.source_ids.map(esc).join(", ")}</p>` : ""}`;
}

function editBody(edit) {
  const currentVault = { resolveVault: true, pack: [] };
  return `<h3>Before</h3>${markdown(edit.before, currentVault)}<h3>After</h3>${markdown(edit.after, currentVault)}`;
}

function activityContent() {
  return `<section class="panel"><h2>Event log</h2>${state.events.map((item) => `<div class="box-row">
    <span class="meta">${esc(stamp(item.stamp))}</span><h3>${esc(item.kind)}</h3><div class="preserve">${esc(item.detail)}</div></div>`).join("")}</section>
    <section class="panel outbox-panel"><h2>Delivery log</h2>${deliveries(state.outbox || []) || '<p class="sub">Approved copies appear here.</p>'}</section>`;
}

function activity() {
  return top("Activity", "Review delivery receipts, session events, and draft quality measurements.")
    + `<div class="grid" id="activity-content">${activityContent()}</div>`
    + (state.metrics ? `<div class="section-title"><h2>Quality measurements</h2></div><section class="panel" id="metrics">${metricsMarkup()}</section>` : "")
    + (state.edits?.length ? `<div class="section-title"><h2>Draft edit history</h2></div>
      <section class="panel">${state.edits.map((edit) => `<details ${state.compact ? inspectionAttrs("edit", edit.id) : ""}>
        <summary>${esc(state.jobs.find((job) => job.id === edit.job)?.title || "Edited draft")} <span class="meta">· ${esc(stamp(edit.stamp))}</span></summary>
        ${state.compact ? '<div data-inspection-content></div>' : editBody(edit)}
      </details>`).join("")}</section>` : "");
}

function metricsMarkup() {
  const names = { offline_completion: "Offline completion", light_edit_acceptance: "Light-edit acceptance", edit_size: "Words changed", context_hit_rate: "Context hit rate", followup_words_changed: "Follow-up words changed", followup_light_acceptance: "Follow-ups approved with light edits" };
  const audits = state.metrics.unsupported_claims;
  const timings = Object.entries(state.metrics.time_to_ready || {});
  const timingLabels = { email: "Follow-up email", brief: "Internal brief", partner_brief: "Partner brief", white_paper: "White paper", deck: "Sales presentation", messaging: "Messaging", task: "Tasks", crm_note: "CRM note" };
  const medians = timings.map(([kind, measurement]) => `<tr><td>${esc(timingLabels[kind] || titleCase(kind))}</td><td>${esc(Math.round(measurement.median_seconds))} s</td><td>${esc(measurement.count)}</td></tr>`).join("");
  const hasApprovals = state.jobs.some((job) => job.stage === "approved");
  const reviewSet = `<div class="wrap actions">
    ${btn("Save private review set", "save-evaluation", "small", "", !hasApprovals)}
    <span class="hint">${hasApprovals ? "Keep approved drafts and their original evidence together in your vault for comparison." : "Approve a draft to start a review set in your vault."}</span></div>`;
  return `<dl class="metrics">${Object.entries(names).map(([key, label]) => {
    const metric = state.metrics?.[key];
    const measured = metric?.rate != null && metric.denominator > 0;
    return `<div><dt>${label}</dt><dd${measured ? "" : ' class="unmeasured"'}>${measured ? `${Math.round(metric.rate * 100)}%` : "Unmeasured"}
      ${measured ? `<span class="meta">${esc(metric.numerator)} of ${esc(metric.denominator)}</span>` : ""}</dd></div>`;
  }).join("")}${audits ? `<div><dt>Unsupported claims</dt><dd${audits.audited_drafts ? "" : ' class="unmeasured"'}>${audits.audited_drafts ? esc(audits.count) : "Unmeasured"}<span class="meta">${esc(audits.audited_drafts)} customer-facing ${audits.audited_drafts === 1 ? "draft" : "drafts"} audited</span></dd></div>` : ""}</dl>
    ${medians ? `<details><summary>Time from request to review</summary><table class="timings"><thead><tr><th>Draft type</th><th>Median</th><th>Drafts</th></tr></thead><tbody>${medians}</tbody></table></details>` : ""}${reviewSet}`;
}

const focusable = "a[href], button, textarea, select, input, summary, [tabindex]";

function focusWithin(region) {
  const active = document.activeElement;
  if (active === region || !region.contains(active)) return null;
  const key = focusKey(active);
  return {
    key,
    position: matchingControls(region, key).indexOf(active),
    selection: active.matches("textarea, input[type=search], input[type=text]")
      ? [active.selectionStart, active.selectionEnd] : null,
  };
}

function focusKey(element) {
  if (element.id) return element.id;
  const { action, id, preset, ids, example, destination, current } = element.dataset;
  const group = element.closest("[data-focus-key]")?.dataset.focusKey || element.closest("form")?.id;
  const label = element.getAttribute("aria-label") || element.textContent.trim();
  return JSON.stringify([element.localName, group,
    action ? [action, id, preset, ids, example, destination, current]
      : element.getAttribute("href") || element.name || (element.matches("summary") && element.parentElement.hasAttribute("data-focus-key") ? null : label)]);
}

function matchingControls(region, key) {
  return [...region.querySelectorAll(focusable)].filter((element) => focusKey(element) === key);
}

function restoreFocus(region, previous, fallback) {
  if (!previous) return false;
  const replacement = matchingControls(region, previous.key)[Math.max(0, previous.position)];
  replacement?.focus({ preventScroll: true });
  if (replacement && document.activeElement === replacement) {
    if (previous.selection && replacement.setSelectionRange) replacement.setSelectionRange(...previous.selection);
    return true;
  }
  fallback?.focus({ preventScroll: true });
  return false;
}

function updateRegion(id, markup) {
  const element = document.getElementById(id);
  if (!element || element.fieldworkMarkup === markup) return;
  const focus = focusWithin(element);
  const parts = [...element.querySelectorAll("details")];
  const open = new Map(parts.map((section, index) => [section.dataset.focusKey || index, section.open]));
  const inspected = new Map(parts.filter((section) => section.dataset.inspection)
    .map((section) => [inspectionKey(section), section]));
  element.innerHTML = markup;
  element.fieldworkMarkup = markup;
  if (open.size) [...element.querySelectorAll("details")].forEach((section, index) => {
    const previous = inspected.get(inspectionKey(section));
    if (previous?.dataset.loaded) {
      section.querySelector("[data-inspection-content]").replaceWith(previous.querySelector("[data-inspection-content]"));
      section.dataset.loaded = "true";
    }
    if (section.dataset.inspection) section.open = !!previous?.open;
    else if (open.has(section.dataset.focusKey || index)) section.open = open.get(section.dataset.focusKey || index);
  });
  if (focus && !restoreFocus(element, focus)) {
    // Keep Tab near a control that went away, even if this region no longer has controls.
    element.tabIndex = -1;
    element.focus({ preventScroll: true });
  }
}

function publishShellState() {
  globalThis.webkit?.messageHandlers?.fieldworkSession?.postMessage(!!state.session);
  const label = $("#storage-label");
  if (label) label.textContent = state.storage?.label || "Local workspace";
  const footer = $("#storage-status");
  if (footer) footer.textContent = state.storage?.description || "";
  setText($("#sync-status"), connectionLabel());
  updateMicIndicator();
}

function render() {
  if (!state) return;
  view = routeFromHash();
  if (selected === undefined) selected = state.session_account;
  if (!Object.hasOwn(state.accounts, selected)) selected = "";
  const [, workflowRecord] = location.hash.split("/");
  for (const link of document.querySelectorAll("nav a")) {
    if (routeFromHash(link.hash) !== view) {
      link.removeAttribute("aria-current");
      continue;
    }
    link.setAttribute("aria-current", "page");
    if (link.closest("#workflow-nav")) {
      link.setAttribute("href", workflowRecord && workflowRecord !== "new" ? location.hash : "#" + view);
    }
  }
  const currentTab = document.querySelector('nav a[aria-current="page"]');
  if (currentTab) document.title = `Fieldwork · ${currentTab.getAttribute("aria-label") || currentTab.textContent}`;
  const main = $("#main");
  const changedView = main.dataset.view && view !== main.dataset.view;
  const focus = !changedView && focusWithin(main);
  main.dataset.view = view;
  main.removeAttribute("aria-busy");
  main.innerHTML = views[view]();
  if (view === "home") drawSurvey(main.querySelector("canvas"));
  restoreFocus(main, focus, main);
  if (changedView && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
    main.animate([{ opacity: 0.68, transform: "translateY(4px)" }, { opacity: 1, transform: "none" }],
      { duration: 180, easing: "cubic-bezier(.22,.7,.25,1)" });
  }
  publishShellState();
}

function refreshLiveRegions() {
  updateRegion("connection", connection());
  setText($("#sync-status"), connectionLabel());
  if (selected && !Object.hasOwn(state.accounts, selected)) selected = "";
  if (view === "home") {
    updateRegion("home-workflow", homeWorkflow());
    updateRegion("home-review", homeReview());
  } else if (view === salesRoute) {
    updateRegion("desk-accounts", deskAccountControls());
    updateRegion("recent-drafts", table(state.jobs.slice(0, 5)));
    updateRegion("notebook", notebook());
    updateRegion("account-context", accountContext());
  } else if (view === "queue") refreshQueue();
  else if (view === "vault") {
    if (!searchResults) refreshVault(false);
    updateRegion("source-maintenance", sourceMaintenance(
      $("#merge-kind")?.value, $("#merge-primary")?.value, $("#merge-duplicate")?.value,
    ));
  } else if (view === "connections") {
    updateRegion("sync-summary", syncSummary());
    updateRegion("connection-cards", connectionCards());
  } else if (view === "today") {
    void todayView.load(todayRevision());
  } else if (view === "activity") {
    updateRegion("activity-content", activityContent());
    updateRegion("metrics", metricsMarkup());
  }
  refreshOpenDraft();
}

function refreshOpenDraft() {
  if (modalType !== "job") return;
  const job = listedJob(openJob);
  if (job && !detailInteraction() && jobDetailKey(job) !== $("#details").fieldworkKey) void detail(job.id, true);
  else updateApproval();
}

function detailInteraction() {
  const focused = document.activeElement;
  return focused.id !== "modal-title" && $("#details").contains(focused);
}

function openModal(type, label, html) {
  inspectionSequence += 1;
  const dialog = $("#modal");
  const details = $("#details");
  const newPanel = !dialog.open || modalType !== type || type === "source";
  if (!dialog.open) {
    modalTrigger = document.activeElement;
    modalReturn = { view, focus: focusWithin($("#main")) };
  }
  modalType = type;
  dialog.dataset.kind = type;
  $("#modal-label").textContent = label;
  const focus = newPanel ? null : focusWithin(details);
  details.innerHTML = html;
  const title = details.querySelector("h2");
  title.id = "modal-title";
  title.tabIndex = -1;
  dialog.setAttribute("aria-labelledby", "modal-label modal-title");
  if (!dialog.open) dialog.showModal();
  if (newPanel) {
    modalVersion += 1;
    setText($("#modal-toast"), "");
    title.focus({ preventScroll: true });
    dialog.scrollTop = 0;
  } else restoreFocus(details, focus, title);
}

const formattedText = (value) => esc(value).replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");

function recordForPointer(pointer, candidates) {
  const normalize = (value) => value?.trim().replace(/\.md$/i, "");
  const clean = normalize(pointer);
  return candidates.find((record) => normalize(record.id) === clean
    || normalize(record.note_path) === clean
    || (record.folder && normalize(`${record.folder}/${record.id}`) === clean));
}

function inline(value, job) {
  return value.split(/(\[\[[^\[\]\n]+\]\])/).map((segment) => {
    if (!segment.startsWith("[[")) return formattedText(segment);
    const [pointer, display] = segment.slice(2, -2).split("|", 2);
    const candidates = job?.resolveVault ? [...(job.pack || []), ...records(), ...entities()] : job?.pack || [];
    const entry = recordForPointer(pointer, candidates);
    const name = entry?.title || display || "Vault note";
    const index = job?.pack?.findIndex(({ id }) => id === entry?.id) ?? -1;
    if (!entry) return !job?.pack ? formattedText(segment)
      : `<span class="unresolved-source" title="${esc(pointer)}">[Source unavailable]</span>`;
    const number = index + 1;
    const label = number ? `Source ${number}: ${name}` : name;
    return btn(number ? `[${number}]` : name, "source", "linkbtn inline-source",
      `${attr("id", entry.id)} ${job?.id ? attr("return-job", job.id) : ""} aria-label="${esc(label)}" title="${esc(name)}"`);
  }).join("");
}

function markdown(text, job) {
  if (!text) return "";
  const blocks = String(text).trim().split(/\n\s*\n/);
  return `<div class="draft-body">${blocks.map((block) => {
    const output = [];
    let list = null;
    let prose = [];
    const flush = () => {
      if (prose.length) output.push(`<div>${prose.join("")}</div>`);
      prose = [];
    };
    for (const line of block.split("\n")) {
      const heading = line.match(/^(#{1,6})\s+(.+)$/);
      const item = line.match(/^\s*(?:[-*+]\s+|\d+\.\s+)(.+)$/);
      if (item) {
        flush();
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
          flush();
          const level = Math.min(6, heading[1].length + 2);
          output.push(`<h${level}>${inline(heading[2], job)}</h${level}>`);
        } else {
          const hardBreak = / {2}$|\\$/.test(line);
          const emailLine = job?.kind === "email" && !line.includes("[[");
          prose.push(inline(line.replace(/\\$/, "").trimEnd(), job), hardBreak || emailLine ? "<br>" : " ");
        }
      }
    }
    flush();
    if (list) output.push(`</${list}>`);
    return `<div class="draft-block">${output.join("")}</div>`;
  }).join("")}</div>`;
}

async function source(id, returnJob, useCurrent = false) {
  const job = returnJob ? (loadedJob?.id === returnJob ? loadedJob : listedJob(returnJob)) : null;
  const latest = [...records(), ...entities()].find((item) => item.id === id);
  const traced = returnJob && loadedTrace?.job === returnJob ? loadedTrace.rows.flatMap((step) => step.chunks || []) : [];
  const captured = [...(job?.pack || []), ...traced].find((item) => item.id === id);
  const ticket = ++inspectionSequence;
  const wasOpen = $("#modal").open;
  let entry;
  try {
    if (!useCurrent && captured) entry = captured;
    else if (state.compact) entry = await inspect("note", { id });
    else entry = latest || [...(searchResults || []), ...(sessionResponse?.sources || [])].find((item) => item.id === id);
  } catch (error) {
    if (ticket === inspectionSequence) reportError(error);
    return;
  }
  if (ticket !== inspectionSequence || (wasOpen && !$("#modal").open)) return;
  if (!entry) {
    toast("This source is no longer in the vault.");
    return;
  }
  if (job && modalType === "job") rememberDraft(job);
  const links = Array.isArray(entry.links) ? entry.links : [];
  const url = externalURL(entry.url);
  const context = { resolveVault: true, id: returnJob };
  openModal("source", "Vault note", `<h2>${esc(entry.title || entry.id)}</h2>
    ${returnJob ? btn("Back to draft", "detail", "back-action", `${attr("id", returnJob)} aria-label="Back to draft"`) : ""}
    <p class="meta note-path">${esc([entry.source, entry.version ? `v${entry.version}` : "", entry.note_path || entry.id].filter(Boolean).join(" · "))}</p>
    ${entry.source_id && entry.source_id !== entry.id ? `<p class="meta note-path">Source record ID · ${esc(entry.source_id)}</p>` : ""}
    ${url || entry.synced_at || entry.last_synced ? `<p class="wrap">${url ? `<a class="quiet-link" href="${esc(url)}" target="_blank" rel="noopener noreferrer">Open original source</a>` : ""}
      ${entry.synced_at || entry.last_synced ? `<span class="meta">Synced ${esc(stamp(entry.synced_at || entry.last_synced))}</span>` : ""}</p>` : ""}
    <p class="muted">${[entry.org, entry.person].filter(Boolean).map(esc).join(" · ")}</p>
    ${entry.identity_review ? `<p class="callout"><strong>Check identity</strong> · ${esc(entry.identity_review)} ${entry.email ? esc(entry.email) : ""}</p>` : ""}
    ${entry === captured ? `<p class="hint">Evidence captured when this draft was generated.
      ${latest && latest.body !== entry.body ? btn("Open current vault note", "source", "linkbtn", `${attr("id", id)} ${attr("return-job", returnJob)} data-current="true"`) : ""}</p>` : ""}
    ${markdown(entry.body, context)}
    ${links.length ? `<p class="meta note-path">Related notes · ${links.map((link) => inline(link, context)).join(" · ")}</p>` : ""}`);
}

function rememberDraft(job) {
  const panel = $("#details");
  draftReturn = {
    id: job.id, revision: openRevision, focus: focusWithin(panel), scroll: $("#modal").scrollTop,
    fields: [...panel.querySelectorAll("input[id], textarea[id], select[id]")]
      .map((field) => [field.id, field.value, field.checked]),
    open: [...panel.querySelectorAll("details")].map((section) => section.open),
  };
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

function taskList(tasks, job, primary = false) {
  if (!tasks?.length) return "";
  const rows = tasks.map((item) => {
    const owner = item.owner === "self" ? "You" : item.owner || "Unassigned";
    const citations = primary ? (item.source_ids || []).map((id) => inline(`[[${id}]]`, job)).join(" ") : "";
    return `<tr><td>${esc(item.title || item.body || item)} ${citations}</td>
      <td>${esc(owner)}</td><td>${esc(item.due || "No date recorded")}</td></tr>`;
  });
  const table = `<table class="task-preview" aria-label="Follow-up tasks"><thead><tr>
      <th scope="col">Task</th><th scope="col">Owner</th><th scope="col">Due</th>
    </tr></thead><tbody>${rows.join("")}</tbody></table>`;
  return primary ? `<div class="draft-body"><strong>Confirmed actions</strong>${table}</div>`
    : `<details><summary>Follow-up tasks · ${tasks.length}</summary>${table}</details>`;
}

function fileLinks(job) {
  if (!job.body || isRunning(job)) return "";
  const formats = job.output?.formats || [];
  if (!formats.length) return "";
  const known = { md: "Markdown", docx: "Word", pdf: "PDF", pptx: "PowerPoint", json: "JSON" };
  const unavailable = Object.values(job.output?.unavailable_formats || {});
  return `<div class="wrap exports"><span class="meta">Download</span>${formats.map((format) =>
    `<a class="action small" href="/api/export?id=${encodeURIComponent(job.id)}&amp;format=${encodeURIComponent(format)}" download>${esc(known[format] || format.toUpperCase())}</a>`,
  ).join("")}</div>${unavailable.map((reason) => `<p class="hint">${esc(reason)}</p>`).join("")}`;
}

function reviewControls(job) {
  if (!reviewable.includes(job.stage)) return "";
  const routes = deliveryOptions(job);
  return `<section class="review-actions" aria-labelledby="review-controls-title">
    <h3 class="review-controls-title" id="review-controls-title" tabindex="-1">Review actions</h3>
    ${job.stage === "ready" && routes.length ? `<div class="form-row"><label for="delivery-destination">Destination</label>
      <select id="delivery-destination">${routes.map((option) => `<option value="${esc(option.name)}" ${option.name === approvalDestination(job) ? "selected" : ""}>${esc(option.name)}</option>`).join("")}</select></div>` : ""}
    ${job.body ? `<details><summary>Rate the first draft</summary><div class="form-row"><label for="context-complete">Did the agent find the context already in your vault?</label>
      <select id="context-complete"><option value="">Unrated</option><option value="yes">Yes</option><option value="no">No</option></select></div>
      ${job.external_audience ? '<div class="form-row"><label for="claim-count">How many claims lacked source support?</label><input id="claim-count" type="number" min="0" max="10000" step="1" placeholder="Unrated"></div>' : ""}</details>` : ""}
    <div class="wrap actions">
      ${btn(approvalLabel(job),
        "approve", "primary", `aria-disabled="${!canApprove(job) || !!warnings(job).length}"`)}
      ${btn("Edit", "edit-form", "", "", !job.body)}
      ${btn("Reject", "reject-form", "quiet")}
    </div>
    <div id="review-status" class="hint" role="status">${esc(reviewAvailability(job))}</div>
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
        <select id="snooze-time"><option value="">Until I wake it</option><option value="1">In one hour</option><option value="24">In 24 hours</option></select>${btn("Snooze", "snooze", "small")}</div>`}
    </details>
  </section>`;
}

function approvalLabel(job) {
  const destination = approvalDestination(job);
  if (destination === "Gmail sent") return "Approve and send email";
  return `Approve to ${destination}`;
}

function traceText(value) {
  if (value == null) return "";
  if (typeof value !== "object") return String(value);
  return JSON.stringify(value, null, 2);
}

function traceIssues(values) {
  if (!values) return "";
  const items = Array.isArray(values) ? values : [values];
  return items.length ? `<ul class="trace-issues">${items.map((issue) =>
    `<li>${esc(traceText(issue?.message || issue?.issue || issue))}</li>`).join("")}</ul>` : "";
}

function traceScores(scores) {
  if (!scores || typeof scores !== "object") return "";
  const rows = Array.isArray(scores)
    ? scores.map((item, index) => [typeof item === "object" && item?.criterion ? item.criterion : `Score ${index + 1}`, item])
    : Object.entries(scores);
  if (!rows.length) return "";
  return `<ul class="trace-scores">${rows.map(([name, entry]) => {
    const object = entry && typeof entry === "object" ? entry : null;
    const value = object ? object.score ?? object.probability : entry;
    const number = typeof value === "number" && Number.isFinite(value) ? value.toFixed(2) : traceText(value);
    const result = object?.passed === true ? "Pass" : object?.passed === false ? "Needs review" : "";
    return `<li><strong>${esc(titleCase(name))}</strong>${object?.section ? ` · ${esc(object.section)}` : ""}${number ? ` · ${esc(number)}` : ""}${result ? ` · ${esc(result)}` : ""}${traceIssues(object?.issues)}${object && !object.issues && value == null ? `<pre class="trace-code">${esc(traceText(object))}</pre>` : ""}</li>`;
  }).join("")}</ul>`;
}

function traceEvidence(title, value) {
  if (value == null || value === "" || (Array.isArray(value) && !value.length)) return "";
  return `<details><summary>${esc(title)}</summary><pre class="trace-code">${esc(traceText(value))}</pre></details>`;
}

function inferenceBody({ request = {}, response }) {
  return `${request.system ? `<strong>System instructions</strong><pre class="trace-code">${esc(request.system)}</pre>` : ""}
    ${request.prompt ? `<strong>Prompt</strong><pre class="trace-code">${esc(request.prompt)}</pre>` : ""}
    ${response ? `<strong>Model response</strong><pre class="trace-code">${esc(response)}</pre>` : ""}
    ${traceEvidence("Generation settings", request.options)}${traceEvidence("Response schema", request.format)}`;
}

function traceCalls(calls, id) {
  if (!calls.length) return "";
  return `<div class="box-row"><strong>Local model calls</strong>${calls.map((call) => {
    const seconds = typeof call.seconds === "number" ? ` · ${call.seconds.toFixed(2)} s` : "";
    return `<details ${inspectionAttrs("inference", id, call.id)}><summary>${esc(titleCase(call.role))} · ${esc(call.model)} · ${esc(titleCase(call.outcome))}${esc(seconds)}</summary>
      <p class="meta">${esc(titleCase(call.phase))} · ${esc(stamp(call.stamp))}</p>
      ${call.revision ? `<p class="meta note-path">${call.revision_observed ? "Model revision" : "Configured revision"} · ${esc(call.revision)}</p>` : ""}
      ${call.redacted ? '<p class="hint">Credential-like strings were omitted from this record.</p>' : ""}
      ${call.detail ? `<p class="preserve">${esc(call.detail)}</p>` : ""}<div data-inspection-content></div></details>`;
  }).join("")}</div>`;
}

function traceBody(entries, id, calls = []) {
  return traceCalls(calls, id) + entries.map((entry) => `<div class="box-row">
    <strong>${esc(labels[entry.stage] || titleCase(entry.stage))}</strong> <span class="meta">${esc(stamp(entry.time))}</span>
    ${entry.model || entry.section ? `<p class="meta">${[entry.model, entry.section].filter(Boolean).map(esc).join(" · ")}</p>` : ""}
    ${entry.configured_model && entry.configured_model !== entry.model ? `<p class="meta">Configured model · ${esc(entry.configured_model)}</p>` : ""}
    ${traceScores(entry.scores)}${traceIssues(entry.issues)}
    ${entry.detail || entry.fallback ? `<p class="preserve">${esc(traceText(entry.detail || entry.fallback))}</p>` : ""}
    ${entry.instructions || entry.instruction || entry.question ? `<p class="preserve">${esc(entry.instructions || entry.instruction || entry.question)}</p>` : ""}
    ${entry.query ? `<p class="preserve">${esc(entry.query)}</p>` : ""}
    ${traceEvidence("Request", entry.prompt)}${traceEvidence("Planned tasks", entry.tasks)}${traceEvidence("Decision", entry.local_response || entry.command)}
    ${traceEvidence("Retrieval decision", entry.rerank)}${traceEvidence("Revision details", entry.revisions)}${traceEvidence("Previous copy", entry.revision_of)}
    ${Array.isArray(entry.chunks) && entry.chunks.length ? `<details><summary>Retrieved chunks · ${entry.chunks.length}</summary>${sourceList(entry.chunks, id)}</details>` : ""}
    ${entry.draft ? markdown(entry.draft) : ""}</div>`).join("");
}

function jobTrace(job) {
  return `<details ${state.compact ? inspectionAttrs("trace", job.id, "", job.revision) : ""}>
    <summary>Local job trace</summary>${state.compact ? '<div data-inspection-content></div>' : traceBody(job.trace || [], job.id)}</details>`;
}

function jobDetailKey(job) {
  return JSON.stringify([job.revision, job.stage, state.online, state.syncing, job.review_key ?? changes(job), warningCount(job), job.priority,
    job.snoozed_until, job.output?.delivery_issue, deliveryReceipts(job).map((row) => [row.destination, row.status, row.updated, row.detail])]);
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

function sourceChange(record, jobId) {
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
  const distinctExcerpt = record.before !== record.after || ["added", "deleted"].includes(record.reason);
  const metadata = record.metadata || [];
  return `<div class="box-row"><strong class="note-path">${esc(record.title || record.id)}</strong>
    ${distinctExcerpt ? `<p><strong>Earlier</strong> · ${esc(record.before)}</p><p><strong>Current</strong> · ${esc(record.after)}</p>`
      : record.body_changed ? '<p class="hint">The source text changed beyond the shown excerpt. Open the latest note in the vault to inspect it.</p>'
        : '<p class="hint">Source details changed.</p>'}
    ${records().some((entry) => entry.id === record.id) ? btn("Open current vault note", "source", "linkbtn", `${attr("id", record.id)} ${attr("return-job", jobId)} data-current="true"`) : ""}
    ${metadata.length ? `<ul class="note-path">${metadata.map(({ field, before, after }) =>
      `<li><strong>${esc(fieldNames[field] || titleCase(field))}</strong> · ${esc(value(field, before))} → ${esc(value(field, after))}</li>`,
    ).join("")}</ul>` : ""}</div>`;
}

async function detail(id, background = false) {
  const preview = listedJob(id);
  if (!preview) return;
  const key = jobDetailKey(preview);
  if (!state.compact) return paintDetail(preview, key);
  if (background && jobRequest?.id === id && jobRequest.key === key) return;
  const ticket = ++inspectionSequence;
  const wasOpen = $("#modal").open;
  jobRequest = { id, key, ticket };
  try {
    const job = await inspect("job", { id });
    if (ticket !== inspectionSequence || (wasOpen && !$("#modal").open) || (background && detailInteraction())) return;
    loadedJob = job;
    if (loadedTrace?.revision !== job.revision) loadedTrace = null;
    paintDetail(job, key);
    updateApproval();
  } catch (error) {
    if (ticket === inspectionSequence) reportError(error);
  } finally {
    if (jobRequest?.ticket === ticket) jobRequest = null;
  }
}

function paintDetail(job, key) {
  const id = job.id;
  const previous = draftReturn?.id === id && draftReturn.revision === job.revision ? draftReturn : null;
  draftReturn = null;
  openJob = id;
  openRevision = job.revision;
  const stale = changes(job);
  const exam = criticFindings(job);
  const output = job.output || (job.kind === "email" ? { to: account(job.account).email } : {});
  const pack = job.pack || [];
  const ids = output.source_ids || [];
  const evidence = ids.length ? pack.filter((record) => ids.includes(record.id)) : pack;
  const taskLines = job.kind === "task" && job.body ? job.body.split("\n").filter((line) => line.trim()) : [];
  const actionLines = taskLines.filter((line) => /^\s*[-*] Task: .+ \| Owner: /i.test(line));
  const taskOnly = actionLines.length > 0 && actionLines.length === output.tasks?.length &&
    taskLines.every((line) => /^#{1,2} (?:Tasks|Confirmed actions)$/i.test(line) || actionLines.includes(line));
  openModal("job", "Draft review", `<div class="review-heading"><div class="review-title"><h2>${esc(job.title)}</h2>${status(job)}</div>
    <p class="meta">${esc([job.destination, account(job.account).org].filter(Boolean).join(" · "))}</p>
    <div class="wrap review-tools">
      ${evidence.length ? btn(`View ${evidence.length} evidence ${evidence.length === 1 ? "source" : "sources"}`, "jump-evidence", "small evidence-jump") : ""}
      ${reviewable.includes(job.stage) ? btn("Review actions", "jump-review-actions", "small") : ""}
      ${fileLinks(job)}
    </div>
    <p class="hint review-notice">${reviewable.includes(job.stage) ? esc(reviewNotice(job)) : ""}</p></div>
    <div class="review-layout"><div class="review-document">
    ${stale.length ? `<details class="callout" open><summary>Sources changed since drafting</summary>
      ${stale.map((record) => sourceChange(record, job.id)).join("")}
      ${stale.some((record) => record.id.startsWith("outputs/")) ? btn("Import Markdown edit", "import-edit", "small") : ""}</details>` : ""}
    ${job.issue ? `<p class="callout">${esc(job.issue)}</p>` : ""}
    ${emailMetadata(output)}
    ${output.delivery_issue && !reviewable.includes(job.stage) ? `<p class="hint">${esc(output.delivery_issue)}</p>` : ""}
    ${job.kind === "email" && reviewable.includes(job.stage) && output.recipient_options?.length
      ? btn("Edit email headers", "edit-headers-form", "small") : ""}
    ${taskOnly ? taskList(output.tasks, job, true) : job.body ? markdown(job.body, job) : '<p class="sub">Preparing the draft from local sources.</p>'}
    ${taskOnly ? "" : taskList(output.tasks, job)}</div>
    <aside class="review-rail" aria-label="Evidence and review controls">
    <details class="review-evidence" id="review-evidence"><summary>Evidence · ${evidence.length} ${evidence.length === 1 ? "source" : "sources"}</summary>${sourceList(evidence, job.id)}</details>
    ${pack.length > evidence.length ? `<details><summary>Full context pack · ${pack.length} sources</summary>${sourceList(pack, job.id)}</details>` : ""}
    ${exam.length ? `<div class="callout"><strong>${reviewable.includes(job.stage) ? "Open critic findings" : "Critic findings"}</strong><ul>${exam.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>
      ${reviewable.includes(job.stage) && warnings(job).length ? '<label class="check"><input id="ack" type="checkbox"> I reviewed these findings.</label>' : ""}</div>` : ""}
    ${reviewControls(job)}</aside></div>
    ${deliveryReceipts(job).length ? `<section class="job-deliveries"><h3>Approved deliveries</h3>${deliveries(deliveryReceipts(job))}</section>` : ""}${jobTrace(job)}`);
  $("#details").fieldworkKey = key;
  if (previous) {
    for (const [name, value, checked] of previous.fields) {
      const field = document.getElementById(name);
      if (!field) continue;
      field.value = value;
      if (field.type === "checkbox") field.checked = checked;
    }
    [...$("#details").querySelectorAll("details")].forEach((element, index) => { element.open = !!previous.open[index]; });
    $("#modal").scrollTop = previous.scroll;
    restoreFocus($("#details"), previous.focus, $("#modal-title"));
    updateApproval();
  }
}

function reviewAvailability(job) {
  if (!state.online) return state.sync_enabled === false ? "Resume sync in Connections to approve." : "Reconnect to approve.";
  if (state.syncing) return "Wait for source sync to finish before approving.";
  if (state.sync_error) return "Check Connections and retry source sync before approving.";
  return sourceBlock(job) || job.output?.delivery_issue || waitingForProvider(job);
}

function updateApproval() {
  const job = currentJob();
  const preview = listedJob(openJob);
  const approve = $('#details [data-action="approve"]');
  if (!job || !preview || !approve) return;
  const outdated = openRevision !== preview.revision;
  setText(approve, approvalLabel(job));
  approve.setAttribute("aria-disabled", String(outdated || !canApprove(preview) || (!!warningCount(preview) && !$("#ack")?.checked)));
  const notice = outdated ? "This draft changed. Reopen it before approving." : reviewNotice(job, preview);
  setText($("#review-status"), notice);
  setText($(".review-notice"), notice);
}

function reviewNotice(job, preview = job) {
  return changeCount(preview) ? "Sources changed. Review the update before approving." : reviewAvailability(job);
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

function sourceByKey(id) {
  return state.connections?.find((item) => (item.key || item.name) === id);
}

function connectionForm(id) {
  const item = sourceByKey(id);
  if (!item) return;
  const local = item.name === "Local folders";
  const setup = externalURL(item.setup_url);
  const setupLinks = (item.setup_links || [])
    .map(([label, url]) => externalURL(url) && `<a class="quiet-link" href="${esc(externalURL(url))}" target="_blank" rel="noopener noreferrer">${esc(label)}</a>`)
    .filter(Boolean)
    .join(" · ");
  const setupHint = item.setup_hint || (item.oauth
    ? "Save a desktop OAuth client, then authorize your account when ready."
    : "You can save this setup and add an access token when ready.");
  const fields = (item.fields || []).map((field, index) => {
    const id = `connection-field-${index}`;
    if (field.type === "checkbox") return `<label class="check"><input id="${id}" type="checkbox" name="${esc(field.name)}"> ${esc(field.label)}</label>`;
    if (field.type === "textarea") return `<label for="${id}">${esc(field.label)}</label><textarea id="${id}" name="${esc(field.name)}" rows="3" spellcheck="false" placeholder="${esc(field.placeholder || "")}">${esc(item[field.name])}</textarea><p class="hint">Subfolders are included. Save your choices before resuming sync.</p>`;
    const secret = field.type === "password";
    return `<label for="${id}">${esc(field.label)}</label><input id="${id}" name="${esc(field.name)}"
      type="${field.type === "url" ? "url" : secret ? "password" : "text"}" ${secret ? 'autocomplete="new-password"' : 'spellcheck="false"'}
      value="${esc(secret ? "" : item[field.name])}" placeholder="${esc(field.placeholder || (secret && item.configured ? "Leave blank to keep saved value" : ""))}">`;
  });
  openModal("connection", "Source connection", `<h2>${esc(item.name)}</h2>
    ${local ? '<p class="hint">Enter an absolute folder path on each line. Fieldwork imports supported documents from those folders.</p>'
      : `<p class="hint">${esc(setupHint)}</p>`}
    ${local ? "" : setupLinks ? `<p class="hint">${setupLinks}</p>`
      : setup ? `<p><a class="quiet-link" href="${esc(setup)}" target="_blank" rel="noopener noreferrer">Open ${esc(item.name)} setup</a></p>` : ""}
    <form id="connection-setup" class="settings-form" ${attr("source", id)}>
      ${local ? `<label for="folder-paths">Folder paths</label><textarea id="folder-paths" name="paths" spellcheck="false">${esc((item.paths || []).join("\n"))}</textarea>`
        : `<label for="connection-account">Account label</label><input id="connection-account" name="account_label" value="${esc(item.account_label)}" placeholder="Optional" maxlength="120">${fields.join("")}`}
      ${item.supports_write || item.supports_send ? `<fieldset><legend>Account permissions</legend>
        ${item.supports_write ? `<label class="check"><input type="checkbox" name="allow_write" ${item.allow_write ? "checked" : ""}> Create approved items in ${esc(item.name)}</label>` : ""}
        ${item.supports_send ? `<label class="check"><input type="checkbox" name="allow_send" ${item.allow_send ? "checked" : ""}> Grant permission to send approved email</label>` : ""}</fieldset>` : ""}
      <div class="wrap actions"><button class="primary" type="submit">Save setup</button>${btn("Cancel", "cancel-dialog", "quiet")}</div></form>`);
}

function disconnectForm(id) {
  const item = sourceByKey(id);
  if (!item) return;
  openModal("disconnect", "Source connection", `<h2>Disconnect ${esc(item.name)}?</h2>
    <p>This stops sync and delivery through this connection.</p>
    <div class="wrap actions">${btn("Disconnect", "disconnect-source", "primary", attr("id", id))}${btn("Cancel", "cancel-dialog")}</div>`);
}

function clearDriveForm() {
  const count = state.sources?.find(({ name }) => name === "Google Drive")?.cached_count;
  if (!count || state.sync_enabled || state.syncing) return;
  openModal("clear-drive", "Google Drive", `<h2>Clear ${count.toLocaleString()} local Drive records?</h2>
    <p>This clears Fieldwork’s imported copies and search entries from this Mac. Google Drive files, the saved connection, and manually edited note files are preserved.</p>
    <div class="wrap actions">${btn("Clear local records", "clear-drive-records", "primary")}${btn("Cancel", "cancel-dialog", "quiet")}</div>`);
}

function authorizeSource(id) {
  const item = sourceByKey(id);
  if (!item) return;
  const origin = { view, focus: document.activeElement };
  return post("connect_source", { source: id }).then((updated) => {
    const url = externalURL(updated?.response?.oauth_url || updated?.oauth_url);
    if (!updated || !canOpenResponse(origin)) return;
    if (!url || new URL(url).hostname !== "accounts.google.com") {
      return reportError(Error("Couldn't open Google authorization. Check the desktop OAuth client settings."));
    }
    openModal("authorize", "Account authorization", `<h2>Authorize ${esc(item.name)}</h2>
      <p>Sign in with Google and grant the permissions shown there. Return here after approval.</p>
      <div class="wrap actions"><a class="action small" href="${esc(url)}" target="_blank" rel="noopener noreferrer">Continue to Google</a>${btn("Close", "cancel-dialog", "quiet")}</div>`);
  });
}

function showAccountForm() {
  openModal("account", "Account context", `<h2>Add account</h2>
    <form id="add-account" class="settings-form">
      <label for="account-name">Organization name</label><input id="account-name" name="label" required maxlength="160" autocomplete="organization">
      <div class="wrap actions"><button class="primary" type="submit">Add account</button>${btn("Cancel", "cancel-dialog", "quiet")}</div>
    </form>`);
  $("#account-name").focus();
}

function showResolutionForm(id, destination) {
  openModal("resolve", "Delivery receipt", `<h2>Record provider receipt</h2>
    <p>Find the approved item in ${esc(destination)} and enter its record ID to confirm delivery.</p>
    <form id="resolve-delivery" class="settings-form" ${attr("id", id)} ${attr("destination", destination)}>
      <label for="remote-id">Provider record ID</label><input id="remote-id" name="remote_id" required maxlength="500" spellcheck="false">
      <div class="wrap actions"><button class="primary" type="submit">Record receipt</button>${btn("Cancel", "cancel-dialog")}</div>
    </form>`);
  $("#remote-id").focus();
}

async function exchange(args) {
  const validator = state?.validator;
  const response = args === undefined ? await fetch("/api/state?view=desktop", {
    cache: "no-store", headers: validator ? { "If-None-Match": validator } : undefined,
  })
    : await fetch("/api/action?view=desktop", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(args) });
  if (response.status === 304) return null;
  const reply = await response.json();
  if (!response.ok) throw Error(reply.error || "Could not load the workspace.");
  if (args === undefined) reply.validator = response.headers.get("ETag");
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

function canOpenResponse(origin) {
  return view === origin.view && document.activeElement === origin.focus && !$("#modal").open;
}

function applyMutation(action, previous, args, origin) {
  if (action === "request") {
    const reply = state.response;
    sessionResponse = reply || (state.events[0] ? { kind: "notice", text: state.events[0].detail } : null);
    updateRegion("session-response", sessionResponse?.kind === "research" ? responseMarkup() : "");
    updateRegion("request-feedback", requestFeedback());
    refreshLiveRegions();
    if (reply?.kind === "show" && reply.job_id && canOpenResponse(origin)) detail(reply.job_id);
    return;
  }
  if (action === "search") {
    if (args.query === searchText.trim() && args.account === searchAccount()) {
      searchResults = state.response?.sources || [];
      sourceLimit = 12;
      refreshVault();
    }
    return;
  }
  if (action === "session") {
    const enterComposer = state.session && !previous.session
      && ["session", "voice-session"].includes(document.activeElement?.dataset.action);
    if (state.session !== previous.session) {
      sessionResponse = null;
      requestError = "";
      if (state.session) voiceError = "";
    }
    render();
    if (enterComposer && view === salesRoute && !$("#modal").open) $("#composer").focus();
    return;
  }
  if (action === "select_session_account") return;
  if (action === "connect_source") return;
  if (action === "connection") {
    handleReconnect(previous);
    refreshLiveRegions();
    return;
  }
  if (action === "sync_now") {
    refreshLiveRegions();
    toast("Source sync requested.");
    return;
  }
  const dialog = $("#modal");
  const ownsDialog = dialog.open && origin.modal === modalVersion;
  if (["configure_connection", "disconnect_source", "clear_drive_records", "add_account", "resolve_delivery"].includes(action)) {
    if (action === "add_account" && state.response?.account) selected = state.response.account;
    if (ownsDialog) dialog.close();
    toast({ configure_connection: "Connection setup saved.", disconnect_source: "Source disconnected.", clear_drive_records: "Local Google Drive records cleared.",
      add_account: "Account added.", resolve_delivery: "Delivery receipt saved." }[action]);
  }
  if (action === "save_voice_profile") toast("Writing profile saved.");
  if (action === "save_evaluation") toast("Private review set saved in the vault. See the event log for its path.");
  if (action === "retry_delivery") toast("Delivery retry queued.");
  if (action === "bulk" || action === "merge" || action === "settings" || (action === "sync_policy" && modalType === "retention")) {
    if (ownsDialog) dialog.close();
    if (action === "bulk") toast("Approval recorded. Check the delivery log for status.");
    if (action === "merge") {
      searchResults = undefined;
      searchText = "";
      toast("The notes were merged in the vault.");
    }
  }
  render();
  const redrawDraft = openJob && ownsDialog && dialog.open && (["job", "edit", "reject"].includes(modalType)
    || (action === "edit_email_headers" && modalType === "headers"));
  const draftUpdate = redrawDraft ? detail(openJob) : null;
  if (redrawDraft) {
    if (action === "edit_email_headers" && isRunning(currentJob())) {
      toast("Recipient updated. Refreshing the draft.");
    }
  }
  if (action === "approve") toast("Approval recorded. Check the delivery log for status.");
  if (action === "reject") void Promise.resolve(draftUpdate).then(() => toast("Draft moved to Rejected."));
}

function handleReconnect(previous) {
  if (state.online && !previous.online && state.jobs.length) reviewReconnect = true;
  if (!state.online) reviewReconnect = false;
  if (!reviewReconnect || state.syncing || !state.online) return;
  toast(state.sync_error ? "Connection restored. Some sources need attention." : "Connection restored. Review drafts for source changes.");
  reviewReconnect = false;
}

function post(action, args = {}, onError = reportError) {
  const packet = { action, revision: openRevision, ...args };
  const dialog = $("#modal");
  const origin = { modal: dialog.open ? modalVersion : null, view, focus: document.activeElement };
  mutationCount += 1;
  const operation = writeQueue.then(async () => {
    const previous = state;
    try {
      state = await exchange(packet);
      applyMutation(action, previous, args, origin);
      return state;
    } catch (error) {
      if (onError === reportError && dialog.open && origin.modal !== modalVersion) toast(error.message);
      else onError(error);
      return null;
    } finally {
      mutationCount -= 1;
      schedule();
    }
  });
  writeQueue = operation;
  return operation;
}

function schedule(delay) {
  clearTimeout(pollTimer);
  const waitingForDelivery = state.outbox?.some((row) => ["pending", "delivering"].includes(row.status));
  const wait = state.jobs.some(isRunning) ? 600 : state.syncing || waitingForDelivery || view === "connections" ? 2500 : 8000;
  pollTimer = setTimeout(async () => {
    if (mutationCount) return schedule();
    const before = state;
    try {
      const fetched = await exchange();
      if (fetched && !mutationCount && before === state) {
        state = fetched;
        if (state.session !== before.session) {
          voice?.cancel();
          render();
        }
        else refreshLiveRegions();
        handleReconnect(before);
        publishShellState();
      } else if (!mutationCount) refreshOpenDraft();
    } catch {
      // A local engine restart can interrupt one poll. Explicit actions report errors.
    } finally {
      if (view === "connections") {
        for (const time of document.querySelectorAll("time[data-sync-age]")) {
          const age = syncAge(time.dateTime);
          if (time.textContent !== age) time.textContent = age;
        }
      }
      schedule();
    }
  }, delay ?? wait);
}

function updateMicIndicator() {
  const indicator = $("#mic-indicator");
  const stop = $("#mic-stop");
  const visible = view !== salesRoute && (voiceStatus === "starting" || (microphoneActive && voiceStatus !== "stopping"));
  setText(indicator, microphoneActive ? "Mic on" : "");
  indicator.classList.toggle("visually-hidden", visible);
  if (!visible && document.activeElement === stop) $("#main").focus({ preventScroll: true });
  stop.hidden = !visible;
  const label = microphoneActive ? "Mic on · Stop" : "Cancel microphone request";
  setText(stop, label);
  stop.setAttribute("aria-label", microphoneActive ? `${label} dictation` : label);
}

function updateVoiceStatus(status) {
  voiceStatus = status.state;
  microphoneActive = status.microphoneActive;
  updateMicIndicator();
  updateRegion("session-controls", sessionControls());
  setText($("#voice-message"), voiceMessage());
}

function reportVoiceError(message) {
  voiceError = message;
  setText($("#voice-error"), message);
  if (message && (view !== salesRoute || $("#modal").open)) toast(message);
}

async function toggleVoice() {
  if (!voiceAvailable() || !state.session) return false;
  if (voiceStatus === "stopping" || (voiceStatus === "processing" && !microphoneActive)) return true;
  if (voiceStatus === "starting" || microphoneActive) {
    await voice?.stop({ reportEmpty: true });
    return false;
  }
  try {
    reportVoiceError("");
    const scope = { account: selected, session: state.session };
    voiceTarget = selected ? account(selected).org : "";
    voice ||= new VoiceSession({
      onStatus: updateVoiceStatus,
      onText: (prompt, context) => {
        if (state.session !== context.session) {
          reportVoiceError("The session changed before transcription finished. Start dictation again or type your request.");
          return;
        }
        return post("request", { ...context, prompt, input: "voice" }, (error) => reportVoiceError(error.message));
      },
      onError: reportVoiceError,
    });
    return await voice.start(scope);
  } catch (error) {
    reportVoiceError(error.message);
    return false;
  }
}

function toggleSession(useVoice = false, active = !state.session) {
  if (sessionTransition) return sessionTransition.then(() => toggleSession(useVoice, active));
  if (active === !!state.session) return Promise.resolve(active ? "active" : "closed");
  sessionTransition = (async () => {
    if (!active && voice) await voice.stop();
    const updated = await post("session", { active, account: selected });
    if (updated?.session && active) {
      if (updated.session_account !== selected) {
        await post("select_session_account", { session: updated.session, account: selected });
      }
      if (useVoice) void toggleVoice();
    }
    return state.session ? "active" : "closed";
  })().finally(() => {
    sessionTransition = null;
    updateRegion("session-controls", sessionControls());
  });
  return sessionTransition;
}

window.fieldworkToggleSession = async (active) => {
  if (!state) return "closed";
  if (active ?? !state.session) {
    if (view !== salesRoute) navigate("#" + salesRoute);
  }
  return toggleSession(voiceAvailable(), active);
};
window.addEventListener("fieldwork-toggle-session", () => window.fieldworkToggleSession());

function editorSources(job) {
  const used = new Set(Array.from(job.body.matchAll(/\[\[([^\[\]\n]+)\]\]/g), (match) => match[1]));
  return (job.pack || []).filter((note) => note.id && !/[\[\]\r\n]/.test(note.id)).map((note, index) => {
    let marker = String(index + 1);
    while (used.has(marker)) marker = "#" + marker;
    return { id: note.id, title: note.title || note.source || note.id, marker };
  });
}

function mapEditorCitations(body, sources, toStoredIds) {
  const replacements = new Map(sources.map(({ id, marker }) => toStoredIds ? [marker, id] : [id, marker]));
  return body.replace(/\[\[([^\[\]\n]+)\]\]/g, (original, pointer) =>
    replacements.has(pointer) ? `[[${replacements.get(pointer)}]]` : original);
}

function editDraft() {
  const job = currentJob();
  rememberDraft(job);
  editSources = editorSources(job);
  openModal("edit", "Edit draft", `<h2>${esc(job.title)}</h2>
    <p class="hint">Your wording is saved locally and verified before approval.</p>
    <label class="label" for="editbody">Draft text</label>
    <textarea class="detail-input" id="editbody">${esc(mapEditorCitations(job.body, editSources, false))}</textarea>
    ${editSources.length ? `<label class="label" for="edit-evidence">Evidence source</label>
      <div class="wrap"><select id="edit-evidence">${editSources.map((note) =>
        `<option value="${esc(note.marker)}">[${esc(note.marker)}] ${esc(note.title)}</option>`).join("")}</select>
      ${btn("Insert citation", "insert-citation", "small")}</div>
      <p class="hint">Place the cursor after a claim to insert its source.</p>` : ""}
    <div class="wrap">${btn("Save edit", "edit", "primary")}${btn("Cancel", "detail", "", attr("id", job.id))}</div>`);
}

function editEmailHeaders() {
  const job = currentJob();
  rememberDraft(job);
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
}

function sendSetting(enabled) {
  if (!enabled) return post("settings", { send_on_approve: false });
  openModal("settings", "Email delivery", `<h2>Send email on approval?</h2>
    <p>When you approve an email, Fieldwork will send it through Gmail. Gmail must grant permission to send.</p>
    <div class="wrap actions">${btn("Enable send on approval", "enable-send", "primary")}${btn("Cancel", "cancel-dialog")}</div>`);
}

async function runRequest({ note = false, researchPrompt } = {}) {
  const prompt = researchPrompt || promptText?.trim();
  if (!state.session || !prompt || pendingRequest) return;
  pendingRequest = researchPrompt ? "research" : "request";
  requestError = "";
  if (!researchPrompt) {
    promptText = "";
    $("#composer").value = "";
  }
  updateRequestControls();
  updateRegion("request-feedback", requestFeedback());
  const updated = await post("request", { account: selected, prompt, input: "typed", note }, (error) => {
    requestError = error.message;
    if (view !== salesRoute) toast(error.message);
  });
  pendingRequest = null;
  if (!updated && !promptText && !researchPrompt) {
    promptText = prompt;
    if ($("#composer")) $("#composer").value = prompt;
  }
  updateRequestControls();
  updateRegion("request-feedback", requestFeedback());
  if (researchPrompt && view === salesRoute && document.activeElement?.dataset.action === "research-account") {
    $(updated?.response?.kind === "research" ? "#research-heading" : "#request-feedback")?.focus();
  }
  return updated;
}

function updateRequestControls() {
  $("#session-controls")?.setAttribute("aria-busy", String(!!pendingRequest));
  $('[data-action="research-account"]')?.setAttribute("aria-disabled", String(!!pendingRequest));
  for (const button of document.querySelectorAll('#session-controls [data-action="run"], #session-controls [data-action="note"]')) {
    button.setAttribute("aria-disabled", String(!!pendingRequest || !promptText?.trim()));
  }
}

document.addEventListener("input", (event) => {
  if (view === "decisions") decisionView.filter(event.target);
  if (view === "meetings") meetingsView.filter(event.target);
  if (view === "experiments") experimentsView.filter(event.target);
  if (view === "projects") projectsView.input(event.target);
  if (view === "practice") practiceView.input(event.target);
  if (view === "paperwork") paperworkView.input(event.target);
  if (view === "travel") travelView.input(event.target);
  if (view === "studio") studioView.input(event.target);
  if (view === "journal") journalView.input(event.target);
  if (view === "chat") topicChatView.input(event.target);
  if (view === "ideas") ideasView.input(event.target);
  if (view === "collaborators") collaboratorsView.input(event.target);
  if (event.target.id === "composer") {
    promptText = event.target.value;
    updateRequestControls();
  }
  if (event.target.id === "search") {
    searchText = event.target.value;
    if (!searchText.trim()) {
      searchResults = undefined;
      sourceLimit = 12;
      refreshVault();
    }
  }
});

document.addEventListener("toggle", (event) => {
  if (event.target.dataset?.inspection) void inspectDisclosure(event.target);
}, true);

document.addEventListener("submit", (event) => {
  if (view === "decisions" && decisionView.submit(event)) return;
  if (view === "meetings" && meetingsView.submit(event)) return;
  if (view === "knowledge" && knowledgeView.submit(event)) return;
  if (view === "experiments" && experimentsView.submit(event)) return;
  if (view === "projects" && projectsView.submit(event)) return;
  if (view === "practice" && practiceView.submit(event)) return;
  if (view === "paperwork" && paperworkView.submit(event)) return;
  if (view === "travel" && travelView.submit(event)) return;
  if (view === "studio" && studioView.submit(event)) return;
  if (view === "journal" && journalView.submit(event)) return;
  if (view === "chat" && topicChatView.submit(event)) return;
  if (view === "ideas" && ideasView.submit(event)) return;
  if (view === "collaborators" && collaboratorsView.submit(event)) return;
  if (view === "data-lab" && dataLabView.submit(event)) return;
  const form = event.target;
  if (form.id === "connection-setup") {
    event.preventDefault();
    if (mutationCount) return;
    const source = form.dataset.source;
    const item = sourceByKey(source);
    const options = Object.fromEntries(new FormData(form));
    for (const field of item?.fields || []) {
      if (field.type === "checkbox") options[field.name] = form.elements[field.name].checked;
    }
    if (item?.name === "Local folders") options.paths = options.paths.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
    if (item?.supports_write) options.allow_write = form.elements.allow_write.checked;
    if (item?.supports_send) options.allow_send = form.elements.allow_send.checked;
    post("configure_connection", { source, options });
    return;
  }
  if (form.id === "add-account" || form.id === "voice-profile" || form.id === "resolve-delivery") {
    event.preventDefault();
    if (mutationCount) return;
    const fields = Object.fromEntries(new FormData(form));
    if (form.id === "add-account") post("add_account", fields);
    else if (form.id === "voice-profile") {
      fields.max_sentence_words = Number(fields.max_sentence_words);
      post("save_voice_profile", { profile: fields });
    } else post("resolve_delivery", { ...fields, id: form.dataset.id, destination: form.dataset.destination });
    return;
  }
  if (event.target.id === "edit-email-headers") {
    event.preventDefault();
    if (mutationCount) return;
    const fields = new FormData(event.target);
    post("edit_email_headers", {
      id: openJob, to: fields.get("to"), cc: fields.getAll("cc"), subject: fields.get("subject"),
    });
    return;
  }
  if (event.target.id === "sync-policy") {
    event.preventDefault();
    const data = new FormData(event.target);
    const days = data.get("retention_days");
    const policy = {
      enabled_sources: data.getAll("source"),
      retention_days: days ? Number(days) : null,
    };
    const previous = state.sync_policy.retention_days;
    if (policy.retention_days && (!previous || policy.retention_days < previous)) {
      openModal("retention", "Vault retention", `<h2>Keep ${esc(policy.retention_days)} days of source records?</h2>
        <p>Applying this setting removes locally synced records that fall outside the retention window.</p>
        <div class="wrap actions">${btn("Apply retention policy", "confirm-retention", "primary")}${btn("Cancel", "cancel-dialog")}</div>`);
      $('[data-action="confirm-retention"]').onclick = () => {
        if (mutationCount) return;
        post("sync_policy", policy);
      };
    } else post("sync_policy", policy);
    return;
  }
  if (event.target.id !== "vault-search") return;
  event.preventDefault();
  const query = searchText.trim();
  if (query) post("search", { query, account: searchAccount() });
});

document.addEventListener("change", (event) => {
  if (view === "practice") practiceView.change(event.target);
  if (view === "paperwork") paperworkView.change(event.target);
  if (view === "travel") travelView.change(event.target);
  if (view === "studio") studioView.change(event.target);
  if (view === "ideas") ideasView.change(event.target);
  if (view === "collaborators") collaboratorsView.change(event.target);
  if (view === "data-lab") void dataLabView.change(event);
  const target = event.target;
  if (target.id === "email-to") {
    for (const field of target.form.querySelectorAll('input[name="cc"]')) {
      field.disabled = target.value === field.value;
      if (field.disabled) field.checked = false;
    }
  }
  if (target.id === "ack") updateApproval();
  if (target.id === "delivery-destination" && openJob) {
    chosenDestinations.set(openJob, target.value);
    updateApproval();
  }
  if (target.id === "account") {
    selected = target.value;
    if (searchScope === "account") {
      searchResults = undefined;
      sourceLimit = 12;
      if (!selected) searchScope = "all";
    }
    updateRegion("account-context", accountContext());
    if (state.session) post("select_session_account", { session: state.session, account: selected });
  }
  if (target.id === "filter") {
    queueFilter = target.value;
    refreshQueue();
  }
  if (target.id === "source-scope") {
    const previous = searchAccount();
    searchScope = target.value;
    sourceLimit = 12;
    if (searchText.trim() && previous !== searchAccount()) {
      $("#vault-search").requestSubmit();
    } else {
      refreshVault();
    }
  }
  if (target.id === "merge-kind" || target.id === "merge-primary") {
    updateRegion("merge-controls", mergeForm($("#merge-kind").value, target.id === "merge-primary" ? target.value : ""));
  }
  if (target.id === "send-on-approve") {
    const requested = target.checked;
    target.checked = !!state.settings?.send_on_approve;
    sendSetting(requested);
  }
});

function reviewRatings() {
  const context = $("#context-complete")?.value;
  const count = $("#claim-count")?.value;
  return {
    context_complete: context ? context === "yes" : undefined,
    unsupported_claims: count ? Number(count) : undefined,
  };
}

function rejectDraft() {
  const job = currentJob();
  const ratings = reviewRatings();
  rememberDraft(job);
  openModal("reject", "Draft review", `<h2>Reject this draft?</h2>
    <p><strong>${esc(job.title)}</strong> will move to Rejected. You will no longer be able to edit or approve it.</p>
    <div class="wrap actions">${btn("Reject draft", "confirm-reject", "primary")}${btn("Cancel", "detail", "", attr("id", job.id))}</div>`);
  $('[data-action="confirm-reject"]').onclick = () => {
    if (!mutationCount) post("reject", { id: job.id, ...ratings });
  };
}

const draftActions = {
  "import-edit": () => post("edit", { id: openJob, from_file: true }),
  edit: () => post("edit", { id: openJob, body: mapEditorCitations($("#editbody").value, editSources, true) }),
  wake: () => post("wake", { id: openJob }),
  regenerate: () => post("regenerate", { id: openJob, instruction: $("#regenerate-notes").value, revision_mode: $("#revision").value }),
  prioritize: () => post("prioritize", { id: openJob, priority: $("#priority").value }),
  approve: () => {
    const job = currentJob();
    const selectedOption = deliveryOptions(job).find((option) => option.name === approvalDestination(job));
    return post("approve", {
      id: openJob, acknowledged: !!$("#ack")?.checked,
      ...reviewRatings(),
      delivery_provider: selectedOption?.provider,
    });
  },
  snooze: () => {
    const hours = Number($("#snooze-time").value);
    return post("snooze", { id: openJob, until: hours ? new Date(Date.now() + hours * 3_600_000).toISOString() : undefined });
  },
};

document.addEventListener("click", (event) => {
  const meetingAction = event.target.closest("[data-meeting-action], [data-meeting-choice]");
  if (meetingAction && view === "meetings") return meetingsView.click(meetingAction);
  if (view === "knowledge" && event.target.closest("[data-knowledge-action]")) return void knowledgeView.draft();
  const experimentAction = event.target.closest("[data-experiment-action]");
  if (view === "experiments" && experimentAction) return experimentsView.click(experimentAction);
  const projectAction = event.target.closest("[data-project-action]");
  if (view === "projects" && projectAction) return projectsView.click(projectAction);
  const practiceAction = event.target.closest("[data-practice-action]");
  if (view === "practice" && practiceAction) return practiceView.click(practiceAction);
  const paperworkAction = event.target.closest("[data-paperwork-action]");
  if (view === "paperwork" && paperworkAction) return paperworkView.click(paperworkAction);
  const travelAction = event.target.closest("[data-travel-action]");
  if (view === "travel" && travelAction) return travelView.click(travelAction);
  const studioAction = event.target.closest("[data-studio-action]");
  if (view === "studio" && studioAction) return studioView.click(studioAction);
  const journalAction = event.target.closest("[data-journal-action]");
  if (view === "journal" && journalAction) return journalView.click(journalAction);
  const topicChatAction = event.target.closest("[data-topic-chat]");
  if (view === "chat" && topicChatAction) return topicChatView.click(topicChatAction);
  const ideasAction = event.target.closest("[data-ideas-action]");
  if (view === "ideas" && ideasAction) return ideasView.click(ideasAction);
  const collaboratorAction = event.target.closest("[data-collaborator-action]");
  if (view === "collaborators" && collaboratorAction) return collaboratorsView.click(collaboratorAction);
  const analysisAction = event.target.closest("[data-lab-action]")?.dataset.labAction;
  if (analysisAction && view === "data-lab") return dataLabView.click(analysisAction);
  const decisionAction = event.target.closest('[data-decision-action="draft"]');
  if (decisionAction && view === "decisions") {
    void decisionView.draft(decisionAction);
    return;
  }
  const button = event.target.closest("button[data-action]");
  if (!button || button.disabled || button.getAttribute("aria-disabled") === "true") return;
  const { action, id, returnJob, preset, example, ids, kind, primary, duplicate, destination } = button.dataset;
  if (dialogActions.has(action)) button.focus({ preventScroll: true });
  if (action === "refresh-today") return void todayView.load(todayRevision(), true);
  if (action === "connection-form") return connectionForm(id);
  if (action === "clear-drive-form") return clearDriveForm();
  if (action === "clear-drive-records" && !mutationCount) return post("clear_drive_records", { confirm: true });
  if (action === "disconnect-form") return disconnectForm(id);
  if (action === "add-account-form") return showAccountForm();
  if (action === "resolve-delivery-form") return showResolutionForm(id, destination);
  if (action === "authorize-source" && !mutationCount) return authorizeSource(id);
  if (action === "disconnect-source" && !mutationCount) return post("disconnect_source", { source: id });
  if (action === "sync-now" && !mutationCount) return post("sync_now");
  if (action === "save-evaluation" && !mutationCount) return post("save_evaluation");
  if (action === "check-models") return checkModels();
  if (action === "retry-delivery" && !mutationCount) return post("retry_delivery", { id, destination });
  if (action === "dictate") return toggleVoice();
  if (action === "session" || action === "voice-session") return toggleSession(action === "voice-session");
  if (action === "detail") return detail(id);
  if (action === "source") return source(id, returnJob, button.dataset.current === "true");
  if (action === "jump-source-maintenance") {
    const heading = $("#maintenance-heading");
    heading.focus({ preventScroll: true });
    heading.scrollIntoView({ block: "start" });
    return;
  }
  if (action === "show-more-notes") {
    const firstNew = sourceLimit;
    sourceLimit += 12;
    refreshVault();
    $("#hits").querySelectorAll(".source-card button")[firstNew]?.focus();
    return;
  }
  if (action === "clear-search") {
    searchText = "";
    searchScope = "all";
    searchResults = undefined;
    sourceLimit = 12;
    $("#search").value = "";
    $("#source-scope").value = "all";
    refreshVault();
    $("#search").focus();
    return;
  }
  if (action === "clear-filter") {
    queueFilter = "All";
    $("#filter").value = queueFilter;
    refreshQueue();
    $("#filter").focus();
    return;
  }
  if (action === "jump-evidence") {
    const evidence = $("#review-evidence");
    evidence.open = true;
    focusReviewSection(evidence.querySelector("summary"));
    return;
  }
  if (action === "jump-review-actions") return focusReviewSection($("#review-controls-title"));
  if (action === "preset" || action === "example") {
    promptText = action === "preset" ? workspacePresets[Number(preset)] : draftExamples[example];
    $("#composer").value = promptText;
    $("#composer").focus();
    updateRequestControls();
    return;
  }
  if (action === "run" || action === "note") return runRequest({ note: action === "note" });
  if (action === "edit-form") return editDraft();
  if (action === "reject-form") return rejectDraft();
  if (action === "insert-citation") {
    const field = $("#editbody");
    const position = field.selectionEnd;
    const prefix = position && !/\s/.test(field.value[position - 1]) ? " " : "";
    const suffix = /[\p{L}\p{N}]/u.test(field.value.charAt(position)) ? " " : "";
    field.setRangeText(`${prefix}[[${$("#edit-evidence").value}]]${suffix}`, position, position, "end");
    field.focus();
    return;
  }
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
  if (action === "connection" && !mutationCount) return post("connection", { online: !state.sync_enabled });
  if (action === "research-account") {
    const item = account(selected);
    const prompt = `What do I know about ${item.person || item.org} and ${item.org}?`;
    if (state.session) {
      button.focus({ preventScroll: true });
      return runRequest({ researchPrompt: prompt });
    }
    promptText = prompt;
    $("#composer").value = prompt;
    $("#composer").focus();
    updateRequestControls();
    toast("Start a session to research this account.");
    return;
  }
});

document.addEventListener("keydown", (event) => {
  if (!state || event.defaultPrevented || event.repeat || event.isComposing) return;
  if (event.ctrlKey && event.shiftKey && !event.altKey && !event.metaKey && event.code === "Space"
      && !event.target.closest?.("input, textarea, select, [contenteditable], dialog")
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
$("#mic-stop").onclick = () => toggleVoice();
$("#modal").addEventListener("cancel", (event) => {
  if (!draftReturn || modalType === "job") return;
  event.preventDefault();
  void detail(draftReturn.id);
});
$("#modal").addEventListener("close", () => {
  const dialog = $("#modal");
  if (dialog.open) return;
  inspectionSequence += 1;
  openJob = null;
  openRevision = null;
  loadedJob = null;
  loadedTrace = null;
  modalType = null;
  draftReturn = null;
  const focused = document.activeElement;
  if (modalReturn?.view === view && (focused === document.body || dialog.contains(focused))) {
    if (modalTrigger?.isConnected) modalTrigger.focus({ preventScroll: true });
    if (document.activeElement !== modalTrigger) restoreFocus($("#main"), modalReturn.focus, $("#main"));
  }
  modalReturn = null;
  modalTrigger = null;
});
function routeFromHash(hash = location.hash) {
  const [name] = hash.slice(1).split("/", 1);
  const route = Object.hasOwn(routeAliases, name) ? routeAliases[name] : name;
  return Object.hasOwn(views, route) ? route : "home";
}

function routeChanged() {
  if (location.hash === "#main") return;
  const previous = view;
  inspectionSequence += 1;
  if ($("#modal").open) $("#modal").close();
  openWorkflowRoute();
  render();
  if (view === "vault" && searchText.trim() && !searchResults) $("#vault-search").requestSubmit();
  if (previous !== view) focusMain();
}

function openWorkflowRoute() {
  const route = routeFromHash();
  const [, detail, revision] = location.hash.split("/");
  if (route === "decisions") void decisionView.enter(detail);
  if (route === "today") void todayView.load(todayRevision());
  if (route === "meetings") void meetingsView.enter(detail);
  if (route === "knowledge") void knowledgeView.enter(detail);
  if (route === "experiments") void experimentsView.enter(detail && revision ? detail + "/" + revision : detail);
  if (route === "projects") void projectsView.enter(detail);
  if (route === "practice") void practiceView.enter(detail);
  else practiceView.leave();
  if (route === "paperwork") void paperworkView.enter(detail && revision ? detail + "/" + revision : detail);
  if (route === "travel") void travelView.enter(detail && revision ? detail + "/" + revision : detail);
  if (route === "studio") void studioView.enter(detail);
  else studioView.leave();
  if (route === "journal") void journalView.enter(detail);
  if (route === "chat") void topicChatView.enter(detail);
  else topicChatView.leave();
  if (route === "ideas") void ideasView.enter(detail && revision ? detail + "/" + revision : detail);
  else ideasView.leave();
  if (route === "collaborators") void collaboratorsView.enter(detail && revision ? detail + "/" + revision : detail);
  else collaboratorsView.leave();
  if (route === "data-lab") void dataLabView.enter(detail);
}

function navigate(hash) {
  if (location.hash === hash) return focusMain();
  history.pushState(null, "", hash);
  routeChanged();
}

function focusMain() {
  $("#main").focus({ preventScroll: true });
  window.scrollTo(0, 0);
}

// Commit in-app navigation before a rapid second activation can open a dialog on the old view.
document.addEventListener("click", (event) => {
  const menu = $("#workflow-nav");
  if (!wideNavigation.matches && menu.open && !menu.contains(event.target)) menu.open = false;
  const link = event.target.closest('a[href^="#"]');
  if (!link || event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey
      || event.altKey || event.shiftKey || link.target || link.hasAttribute("download")) return;
  if (link.classList.contains("skip-link")) {
    event.preventDefault();
    $("#main").focus();
    return;
  }
  if (!Object.hasOwn(views, link.hash.slice(1).split("/", 1)[0])) return;
  event.preventDefault();
  if (!wideNavigation.matches && menu.contains(link)) menu.open = false;
  navigate(link.hash);
});
window.addEventListener("hashchange", routeChanged);
wideNavigation.addEventListener("change", (event) => { $("#workflow-nav").open = event.matches; });
document.addEventListener("keydown", (event) => {
  const menu = $("#workflow-nav");
  if (event.key !== "Escape" || wideNavigation.matches || !menu.open || !menu.contains(event.target)) return;
  event.preventDefault();
  menu.open = false;
  menu.querySelector("summary").focus();
});

function focusReviewSection(target) {
  target.focus({ preventScroll: true });
  target.scrollIntoView({ block: "start" });
}

export async function initialize() {
  state = await exchange();
  $("#workflow-nav").open = wideNavigation.matches;
  sessionResponse = state.response;
  promptText = "";
  openWorkflowRoute();
  render();
  schedule();
}
