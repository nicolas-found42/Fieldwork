"use strict";
const inBrowserDemo = document.documentElement.dataset.runtime === "browser";
const browserDesk = inBrowserDemo ? import("./browser-client.js") : null;
let state,
  selected = "fenwick",
  promptText,
  view = "",
  search = "",
  queueFilter = "All";
let recorder = null,
  micTimer,
  transcribing = false,
  micPending = false;
let busy = false,
  toastTimer,
  pollTimer,
  openJob = null,
  openRevision = null;
const $ = (s) => document.querySelector(s);
const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const attribute = (name, value) => `data-${name}="${esc(value)}"`;
const mark = { Gmail: "✉", HubSpot: "⌘", "Meeting transcripts": "≋" };
const terminal = ["ready", "blocked", "snoozed", "approved", "rejected"];
const stamp = (date) =>
  date
    ? new Date(date).toLocaleTimeString([], {
        hour: "numeric",
        minute: "2-digit",
      })
    : "";
function btn(label, action, cls = "", extra = "", disabled = false) {
  return `<button class="${cls}" data-action="${action}" ${extra} ${disabled ? "disabled" : ""}>${esc(label)}</button>`;
}
function toast(message) {
  clearTimeout(toastTimer);
  $("#toast").textContent = message;
  $("#toast").classList.add("show");
  toastTimer = setTimeout(() => $("#toast").classList.remove("show"), 4700);
}
function badge(label, cls = "") {
  return `<span class="badge ${cls}">${esc(label)}</span>`;
}
function status(j) {
  if (j.changes.length) return badge("Sources changed", "warn");
  let label =
    {
      ready: "Ready to review",
      blocked: "Needs judgment",
      approved: "Approved",
      rejected: "Rejected",
      snoozed: "Snoozed",
    }[j.stage] || j.stage;
  return badge(
    label,
    j.stage === "blocked" ? "warn" : j.stage === "ready" ? "" : "neutral",
  );
}
function accountSelector() {
  return `<select id="account" aria-label="Account">${Object.entries(
    state.accounts,
  )
    .map(
      ([k, c]) =>
        `<option value="${k}" ${k === selected ? "selected" : ""}>${esc(c.org)}</option>`,
    )
    .join("")}</select>`;
}
function connection() {
  return `<div class="wrap">${badge(state.online ? "Simulated connection" : "Offline", state.online ? "" : "neutral")}${btn(state.online ? "Go offline" : "Reconnect & sync", "connection", "small")}</div>`;
}
function top(title, sub) {
  return `<div class="top"><div><h1>${title}</h1><p>${sub}</p></div>${connection()}</div>`;
}
function table(
  jobs,
  emptyMessage = "Drafts will appear here when your first job finishes.",
) {
  if (!jobs.length)
    return `<div class="listbox empty"><span class="icon">▤</span><div><strong>No drafts here yet</strong><p>${esc(emptyMessage)}</p></div></div>`;
  return `<div class="listbox"><table class="table"><thead><tr><th>Draft</th><th>Account</th><th>Destination</th><th>Status</th></tr></thead><tbody>${jobs
    .map(
      (j) =>
        `<tr><td>${btn(j.title, "detail", "linkbtn", attribute("id", j.id))}</td><td>${esc(state.accounts[j.account].org)}</td><td>${esc(j.destination)}</td><td>${status(j)}</td></tr>`,
    )
    .join("")}</tbody></table></div>`;
}
function desk() {
  const c = state.accounts[selected],
    active = !!state.session;
  const notes = state.records.filter((r) => r.org === c.org);
  return (
    top(
      "Flight desk",
      inBrowserDemo
        ? "Try a follow-up with fictional customer records. Start a session, then run the prepared request."
        : "Draft from your local vault. Review the work when you reconnect.",
    ) +
    `<div class="grid"><section class="panel"><div class="between"><h2>Work session</h2>${badge(active ? "Session active" : "Session closed", active ? "" : "neutral")}</div>
  <div class="form-row"><label for="account">Account</label>${accountSelector()}</div>
  <label class="label" for="composer">Request</label>
  <textarea class="composer" id="composer" maxlength="8000" spellcheck="true">${esc(promptText)}</textarea>
  <div class="wrap">${["Follow-up", "Account brief", "Both drafts", "Queue status"].map((s, i) => btn(s, "preset", "small quiet", attribute("preset", i))).join("")}</div>
  <p class="hint">Prepared requests use recorded Jev judgments. You can also save a freeform session note.</p>
  <div class="wrap actions">${active ? btn("Run request", "run", "primary") + btn("Save as note", "note") + (state.voice ? btn(recorder ? "Stop dictation" : transcribing ? "Transcribing…" : "Dictate", "dictate", "quiet", "", transcribing || micPending) : "") + btn("End session", "session", "quiet", "", !!recorder || transcribing || micPending) : btn("Start session", "session", "primary")}</div>
  </section><section class="panel right"><div class="between"><h2>Account context</h2><span class="icon" aria-hidden="true">⌁</span></div>
  <p class="sub">Evidence available on this device</p><div class="account">${esc(c.org)}</div><div class="muted">${esc(c.person)} · ${esc(c.deal)}</div>
  <div class="rule"></div>${notes.map((r) => `<div class="source-row"><span class="icon">${mark[r.source]}</span>${btn(r.source, "source", "linkbtn", attribute("id", r.id))}<span class="meta">v${r.version}</span></div>`).join("")}
  </section></div>
  <div class="section-title"><h2>Recent drafts</h2><a href="#queue">Review queue →</a></div>${table(state.jobs.slice(0, 5))}
  <div class="section-title"><h2>Session notebook</h2></div>${
    state.notes.length
      ? `<div class="panel">${state.notes
          .slice(0, 4)
          .map(
            (n) =>
              `<div class="box-row"><div class="meta">${esc(stamp(n.stamp))} · ${esc(state.accounts[n.account].org)}</div>${esc(n.body)}</div>`,
          )
          .join("")}</div>`
      : '<p class="sub">Requests and notes are saved as Markdown when you start working.</p>'
  }`
  );
}
function queue() {
  const filtered = state.jobs.filter(
    (j) =>
      queueFilter === "All" ||
      (queueFilter === "Needs attention"
        ? j.changes.length || j.stage === "blocked"
        : j.stage === queueFilter.toLowerCase()),
  );
  const groups = ["Gmail drafts", "Drive documents"]
    .map((dest) => {
      const rows = filtered
        .filter((j) => j.destination === dest)
        .sort(
          (a, b) =>
            Number(!!b.changes.length || b.stage === "blocked") -
            Number(!!a.changes.length || a.stage === "blocked"),
        );
      if (!rows.length) return "";
      const ids = rows
        .filter(
          (j) =>
            j.stage === "ready" && !j.changes.length && !j.warnings?.length,
        )
        .map((j) => j.id);
      return `<div class="section-title"><h2>${dest}</h2>${btn("Approve ready (" + ids.length + ")", "bulk", "small", attribute("ids", ids.join(",")), !state.online || !ids.length)}</div>${table(rows)}`;
    })
    .join("");
  return (
    top(
      "Review queue",
      "Inspect evidence, edit a draft, and approve it to a simulated destination.",
    ) +
    `<div class="bar"><label>Show <select id="filter">${["All", "Ready", "Needs attention", "Snoozed", "Approved", "Rejected"].map((x) => `<option ${x === queueFilter ? "selected" : ""}>${x}</option>`).join("")}</select></label></div>` +
    (groups || table([], "No drafts match this view."))
  );
}
function sourceCard(r) {
  return `<article class="panel"><span class="meta">${esc(r.source)} · v${r.version}</span><h3>${btn(r.title, "source", "linkbtn", attribute("id", r.id))}</h3><div>${esc(r.org || "General inbox")}</div><p>${esc(r.body.slice(0, 170))}</p></article>`;
}
function vault() {
  const c = state.accounts[selected];
  return (
    top(
      "Context vault",
      "Search the local copies of your simulated source records.",
    ) +
    `<section class="panel"><div class="between align-start"><div><h2>Simulate a customer reply</h2><p class="hint">Stage a changed email and meeting record. Reconnecting imports them and checks affected drafts.</p></div></div>
    <div class="wrap">${accountSelector()}${btn(state.remote[selected] ? "Update staged" : "Stage reply", "simulate", "", "", !!state.remote[selected])}</div></section>
    <div class="section-title"><h2>Source notes</h2></div><div class="bar"><input type="search" id="search" placeholder="Search local records" aria-label="Search local records" value="${esc(search)}"></div>
    <div class="cards" id="hits"></div>`
  );
}
function hits() {
  const found = state.records.filter((r) =>
    [r.title, r.org, r.body, r.source]
      .join(" ")
      .toLowerCase()
      .includes(search.toLowerCase()),
  );
  $("#hits").innerHTML =
    found.map(sourceCard).join("") || "<p>No matching source notes.</p>";
}
function activity() {
  return (
    top(
      "Activity",
      "Follow the local audit trail and inspect the simulated writes.",
    ) +
    `<div class="grid"><section class="panel"><h2>Event log</h2>${state.events.map((e) => `<div class="box-row"><span class="meta">${esc(stamp(e.stamp))}</span><h3>${esc(e.kind)}</h3><div>${esc(e.detail)}</div></div>`).join("")}</section>
    <section class="panel"><h2>Mock outbox</h2>${state.outbox.map((r) => `<details><summary>${esc(r.destination)}</summary><span class="meta">${esc(r.stamp)}</span><pre class="out">${esc(JSON.parse(r.payload).body)}</pre></details>`).join("") || '<p class="sub">Approved copies appear here.</p>'}</section></div>`
  );
}
function render() {
  view = location.hash.slice(1) || "desk";
  if (!["desk", "queue", "vault", "activity"].includes(view)) view = "desk";
  for (const a of document.querySelectorAll("nav a")) {
    if (a.hash === "#" + view) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  $("#main").innerHTML = { desk, queue, vault, activity }[view]();
  if (view === "vault") hits();
}
function show(label, html) {
  $("#modal-label").textContent = label;
  $("#details").innerHTML = html;
  if (!$("#modal").open) $("#modal").showModal();
}
function source(id) {
  const r = state.records.find((x) => x.id === id);
  show(
    "Vault note",
    `<h2>${esc(r.title)}</h2><p class="meta">${esc(r.source)} · v${r.version} · ${esc(r.id)}</p><p>${esc(r.org)} · ${esc(r.person)}</p><pre class="out">${esc(r.body)}</pre>`,
  );
}
function detail(id) {
  const j = state.jobs.find((x) => x.id === id);
  openJob = id;
  openRevision = j.revision;
  const available = ["ready", "blocked", "snoozed"].includes(j.stage);
  const changes = j.changes
    .map(
      (r) =>
        `<div class="box-row"><strong>${esc(r.id)}</strong><p>Earlier · ${esc(r.before)}</p><p>Current · ${esc(r.after)}</p></div>`,
    )
    .join("");
  const findings = j.warnings?.length
    ? `<p class="callout">Critic findings · ${esc(j.warnings.join(", "))}</p><label><input id="ack" type="checkbox"> I reviewed the open critic findings.</label>`
    : "";
  show(
    "Draft review",
    `<div class="between"><h2>${esc(j.title)}</h2>${status(j)}</div><p class="meta">${esc(j.destination)} · ${esc(j.kind === "email" ? state.accounts[j.account].email : state.accounts[j.account].org)}</p>
    ${changes ? `<details class="callout" open><summary>Sources changed since drafting</summary>${changes}${j.changes.some((r) => r.id.startsWith("outputs/")) ? btn("Import Markdown edit", "import-edit", "small") : ""}</details>` : ""}
    ${j.issue ? `<p class="callout">${esc(j.issue)}</p>` : ""}
    ${j.body ? `<pre class="out">${esc(j.body)}</pre>` : "<p>Preparing the draft from local sources.</p>"}
    ${findings}
    ${
      available
        ? `<div class="wrap actions">${btn("Approve to " + j.destination, "approve", "primary", "", j.stage !== "ready" || !state.online || !!changes || !!j.warnings?.length)}${btn("Edit", "edit-form", "", "", !j.body)}${btn(j.stage === "snoozed" ? "Wake" : "Snooze", j.stage === "snoozed" ? "wake" : "snooze")}${btn("Reject", "reject")}</div>
    ${!state.online ? '<p class="hint">Reconnect on the flight desk to approve.</p>' : ""}
    <div class="form-row"><label for="revision">Revision</label><select id="revision"><option value="standard">Refresh with current sources</option><option value="concise">Make it concise</option></select>${btn("Regenerate", "regenerate", "small")}</div>`
        : ""
    }
    <details><summary>Evidence · ${j.pack?.length || 0} sources</summary>${(j.pack || []).map((r) => `<div class="box-row"><strong>${esc(r.title)}</strong><div class="meta">${esc(r.id)} · v${r.version}</div><p>${esc(r.body)}</p></div>`).join("")}</details>
    <details><summary>Local job trace</summary>${j.trace
      .map(
        (t) =>
          `<div class="box-row"><strong>${esc(t.stage)}</strong> <span class="meta">${esc(stamp(t.time))}</span>${
            t.scores
              ? `<div class="trail">${esc(
                  Object.entries(t.scores)
                    .map(([n, p]) => n + " " + p.toFixed(2))
                    .join(" · "),
                )}</div>`
              : ""
          }${t.draft ? `<pre class="out">${esc(t.draft)}</pre>` : ""}</div>`,
      )
      .join("")}</details>`,
  );
}
async function exchange(args) {
  if (browserDesk) return (await browserDesk).exchange(args);
  const response = args === undefined
    ? await fetch("/api/state")
    : await fetch("/api/action", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(args),
      });
  const reply = await response.json();
  if (!response.ok) throw Error(reply.error || "Could not load the workspace.");
  return reply;
}
async function fetchState() {
  state = await exchange();
  promptText ??= state.requests[0];
}
async function post(action, args = {}) {
  if (busy) return;
  busy = true;
  try {
    state = await exchange({ action, revision: openRevision, ...args });
    render();
    if (openJob && $("#modal").open) detail(openJob);
    if (action === "request") {
      const e = state.events[0];
      toast(e.kind + " · " + e.detail);
    } else if (action === "approve" || action === "bulk")
      toast("Approval recorded in the mock outbox.");
    else if (action === "simulate")
      toast(
        state.online
          ? "Reply synced to the vault."
          : "Reply staged for the next sync.",
      );
  } catch (e) {
    if ($("#modal").open) {
      let msg = $("#modal-error");
      if (!msg) {
        msg = document.createElement("p");
        msg.id = "modal-error";
        msg.className = "callout";
        $("#details").prepend(msg);
      }
      msg.textContent = e.message;
      msg.scrollIntoView();
    } else toast(e.message);
  } finally {
    busy = false;
    schedule();
  }
}
function schedule() {
  clearTimeout(pollTimer);
  if (state?.jobs.some((j) => !terminal.includes(j.stage)))
    pollTimer = setTimeout(async () => {
      try {
        if (!busy) {
          await fetchState();
          render();
          if (openJob && $("#modal").open && !$("#editbody")) detail(openJob);
        }
      } catch (e) {
        toast(e.message);
      } finally {
        schedule();
      }
    }, 600);
}
async function dictate() {
  if (recorder) {
    if (recorder.state === "recording") recorder.stop();
    return;
  }
  if (micPending || transcribing) return;
  micPending = true;
  render();
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true },
    });
    if (view !== "desk" || !state.session) {
      stream.getTracks().forEach((t) => t.stop());
      return;
    }
    const type = ["audio/webm", "audio/mp4", "audio/ogg"].find((t) =>
      MediaRecorder.isTypeSupported(t),
    );
    if (!type) throw Error("This browser has no supported recording format.");
    const active = new MediaRecorder(stream, { mimeType: type }),
      chunks = [];
    recorder = active;
    active.ondataavailable = (e) => {
      if (e.data.size) chunks.push(e.data);
    };
    active.onstop = async () => {
      clearTimeout(micTimer);
      stream.getTracks().forEach((t) => t.stop());
      recorder = null;
      transcribing = true;
      render();
      try {
        const result = await fetch("/api/transcribe", {
          method: "POST",
          headers: { "Content-Type": type },
          body: new Blob(chunks, { type }),
        });
        const data = await result.json();
        if (!result.ok) throw Error(data.error);
        if (data.text) {
          promptText = data.text;
          toast(
            "Transcribed on this device. Review the text before running or saving it.",
          );
        } else toast("No speech was transcribed.");
      } catch (e) {
        toast(e.message);
      } finally {
        transcribing = false;
        render();
      }
    };
    active.start();
    micTimer = setTimeout(() => {
      if (active.state === "recording") active.stop();
    }, 60000);
  } catch (e) {
    stream?.getTracks().forEach((t) => t.stop());
    recorder = null;
    toast(e.message);
  } finally {
    micPending = false;
    render();
  }
}
document.addEventListener("input", (e) => {
  if (e.target.id === "composer") promptText = e.target.value;
  if (e.target.id === "search") {
    search = e.target.value;
    hits();
  }
});
document.addEventListener("change", (e) => {
  if (e.target.id === "ack") {
    const j = state.jobs.find(item => item.id === openJob);
    const approve = $("#details [data-action=approve]");
    if (approve) approve.disabled = !e.target.checked || j.stage !== "ready" || !state.online || !!j.changes.length;
  }
  if (e.target.id === "account") {
    selected = e.target.value;
    render();
  }
  if (e.target.id === "filter") {
    queueFilter = e.target.value;
    render();
  }
});
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-action]");
  if (!b || busy) return;
  const a = b.dataset.action;
  if (a === "dictate") return dictate();
  if (a === "detail") return detail(b.dataset.id);
  if (a === "source") {
    openJob = null;
    return source(b.dataset.id);
  }
  if (a === "preset") {
    promptText = state.requests[Number(b.dataset.preset)];
    render();
    return;
  }
  if (a === "run" || a === "note")
    return post("request", {
      account: selected,
      prompt: promptText,
      note: a === "note",
    });
  if (a === "edit-form") {
    const j = state.jobs.find((x) => x.id === openJob);
    show(
      "Edit draft",
      `<h2>${esc(j.title)}</h2><p class="hint">New wording is saved locally. Approval requires Jev verification of that exact draft.</p><textarea class="detail-input" id="editbody">${esc(j.body)}</textarea><div class="wrap">${btn("Save edit", "edit", "primary")}${btn("Cancel", "detail", "", attribute("id", j.id))}</div>`,
    );
    return;
  }
  if (a === "import-edit")
    return post("edit", { id: openJob, from_file: true });
  if (a === "edit") return post(a, { id: openJob, body: $("#editbody").value });
  if (a === "regenerate")
    return post(a, { id: openJob, instruction: $("#revision").value });
  if (a === "approve")
    return post(a, { id: openJob, acknowledged: !!$("#ack")?.checked });
  if (a === "bulk") {
    const ids = b.dataset.ids.split(",");
    return post(a, {
      ids,
      revisions: Object.fromEntries(
        state.jobs
          .filter((j) => ids.includes(j.id))
          .map((j) => [j.id, j.revision]),
      ),
    });
  }
  if (a === "simulate") return post(a, { account: selected });
  return post(a, { id: openJob });
});
$("#close").onclick = () => $("#modal").close();
$("#modal").addEventListener("close", () => {
  openJob = null;
});
window.addEventListener("hashchange", () => {
  if (recorder?.state === "recording") recorder.stop();
  if ($("#modal").open) $("#modal").close();
  render();
});
fetchState()
  .then(() => {
    render();
    schedule();
  })
  .catch((e) => {
    $("#main").textContent = e.message;
  });
