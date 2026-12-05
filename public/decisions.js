const roles = {
  discussion: "Discussion",
  approval: "Approval",
  condition: "Prerequisite",
  support: "Supporting document",
  task: "Follow-through task",
};
const fields = {
  title: "Title",
  outcome: "Outcome",
  rationale: "Rationale",
  condition: "Prerequisites",
  owner: "Owner",
  review_date: "Review date",
};
const limits = { title: 160, outcome: 1000, rationale: 1800, condition: 1200, owner: 160 };
const statuses = { pending: "Pending", recorded: "Approval recorded" };
const taskSources = new Set(["Asana", "Taming the Dragon"]);

export function createDecisions({ esc, top, stamp, button, externalURL, records, navigate, repaint, active, refresh }) {
  let identity;
  let selected = "";
  let entry;
  let list;
  let query = "";
  let ticket = 0;
  let pending = false;
  let message = "";
  let error = "";
  const latest = () => entry?.versions[0];
  const decisionURL = (id) => "#decisions/" + id;
  const formValue = (form) => Object.fromEntries(new FormData(form));

  async function request(path, body) {
    const response = await fetch(path, body ? {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    } : { cache: "no-store" });
    const result = await response.json();
    if (!response.ok) throw Error(result.error || "Could not open Decisions.");
    return result;
  }

  async function enter(path, force = false) {
    const next = path || selected || "all";
    if (!force && identity === next) return;
    identity = next;
    if (next !== "new" && next !== "all") selected = next;
    if (next === "all") selected = "";
    const operation = ++ticket;
    entry = undefined;
    list = undefined;
    message = "";
    error = "";
    pending = false;
    if (next === "new") return;
    try {
      const params = new URLSearchParams(next === "all" ? { query } : { id: next });
      const result = await request("/api/decisions?" + params);
      if (operation !== ticket) return;
      if (next === "all") list = result;
      else entry = result;
    } catch (failure) {
      if (operation === ticket) error = failure.message;
    }
    if (operation === ticket && active()) repaint();
  }

  function citation(role, note) {
    const availability = { cached: "Cached snapshot", updated: "Newer copy in Vault", unavailable: "Source unavailable" };
    const url = externalURL(note.url);
    const current = note.current;
    return `<details class="review-source"><summary>${esc(roles[role])} · ${esc(note.title || note.source)}</summary>
      <p class="meta">${esc([note.source, availability[note.availability], note.observed && "Synced " + stamp(note.observed),
        !note.observed && "Sync date unknown", note.modified && "Modified " + stamp(note.modified)].filter(Boolean).join(" · "))}</p>
      ${note.content_available === false ? '<p class="hint">Source contents are unavailable.</p>' : ""}
      ${note.body ? `<p class="preserve">${esc(note.body)}</p>` : ""}
      ${note.truncated ? '<p class="hint">First 4,000 characters of the captured note.</p>' : ""}
      ${current ? `<h4>Latest task snapshot</h4><p class="preserve">${esc(current.body)}</p>` : ""}
      <div class="wrap actions">
        ${note.availability !== "unavailable" ? button("Open current vault note", "source", "small quiet", `data-id="${esc(note.id)}"`) : ""}
        ${url ? `<a class="quiet-link" href="${esc(url)}" target="_blank" rel="noopener noreferrer">Open original source</a>` : ""}
      </div></details>`;
  }

  function evidenceOptions(role, selectedID = "", filter = "") {
    const options = records().filter(note => ["human", "provider"].includes(note.authority)
      && note.folder !== "outputs" && (note.folder !== "sessions" || note.note_kind === "decision")
      && (role !== "task" || taskSources.has(note.source)));
    const match = filter.trim().toLocaleLowerCase();
    const found = options.filter(note => `${note.title} ${note.source}`.toLocaleLowerCase().includes(match));
    const initial = options.find(note => note.id === selectedID);
    if (initial && !found.slice(0, 80).includes(initial)) found.unshift(initial);
    return `<option value="">No source linked</option>`
      + (selectedID && !initial ? `<option value="${esc(selectedID)}" selected>Previously linked source</option>` : "")
      + found.slice(0, 80).map(note => {
        const label = `${note.title} · ${note.source}`;
        return `<option value="${esc(note.id)}"${note.id === selectedID ? " selected" : ""}>${esc(label)}</option>`;
      }).join("");
  }

  function editor(version = {}) {
    return `<section class="panel"><h2>${entry ? "Edit decision" : "New decision"}</h2>
      <form id="decision-editor" class="settings-form">
        ${Object.entries(fields).map(([key, label]) => {
          const value = esc(version[key]);
          const control = ["outcome", "rationale", "condition"].includes(key)
            ? `<textarea id="decision-${key}" name="${key}" rows="3" maxlength="${limits[key]}" placeholder="Unknown">${value}</textarea>`
            : `<input id="decision-${key}" name="${key}" type="${key === "review_date" ? "date" : "text"}"
              ${limits[key] ? `maxlength="${limits[key]}"` : ""} ${key === "title" ? "required" : ""} value="${value}">`;
          return `<label for="decision-${key}">${label}</label>${control}`;
        }).join("")}
        <label for="decision-status">Status</label><select id="decision-status" name="status">
          ${Object.entries(statuses).map(([id, label]) => `<option value="${id}"${version.status === id ? " selected" : ""}>${label}</option>`).join("")}
        </select>
        <label for="decision-source-filter">Filter source options</label>
        <input id="decision-source-filter" type="search" placeholder="Source title or connector">
        ${Object.entries(roles).map(([role, label]) => `
          <label for="decision-evidence-${role}">${label} evidence</label>
          <select id="decision-evidence-${role}" name="evidence-${role}" data-decision-role="${role}">
            ${evidenceOptions(role, version.evidence?.[role]?.id)}</select>`).join("")}
        ${entry ? '<label class="check-row"><input type="checkbox" name="refresh"> Capture the current versions of linked sources</label>' : ""}
        <div class="wrap actions"><button type="submit" class="primary">Save decision</button></div>
      </form></section>`;
  }

  function snapshot(version) {
    return `<dl class="decision-fields">${Object.entries(fields).filter(([key]) => key !== "title").map(([key, label]) =>
      `<dt class="label">${label}</dt><dd class="preserve">${esc(version[key] || "Unknown")}</dd>`).join("")}</dl>
      <p class="meta">${esc(statuses[version.status])} · Saved ${esc(stamp(version.saved))}</p>
      ${Object.keys(version.evidence).length
        ? Object.entries(version.evidence).map(([role, note]) => citation(role, note)).join("")
        : '<p class="sub">No supporting sources linked.</p>'}`;
  }

  function detail(version) {
    const history = entry.versions.slice(1);
    return `<section class="panel"><h2>${esc(version.title)}</h2>${snapshot(version)}
        <div class="wrap actions"><button class="quiet" type="button" data-decision-action="draft">
          Prepare decision brief</button></div>
        ${history.length ? `<h3>Previous versions</h3>${history.map(old => `
          <details class="box-row"><summary>Revision ${old.revision} · ${esc(old.title)} · ${esc(stamp(old.saved))}</summary>
            ${snapshot(old)}</details>`).join("")}` : ""}
      </section>${editor(version)}`;
  }

  function index() {
    return `<form id="decision-search" class="search-bar">
      <label for="decision-query" class="visually-hidden">Find a decision</label>
      <input type="search" id="decision-query" name="query" maxlength="160" value="${esc(query)}" placeholder="Find a decision">
      <button type="submit" class="quiet">Search</button></form>
      ${list?.records.length ? `<ul class="listbox">${list.records.map(item => `<li class="box-row">
        <a class="home-link" href="${decisionURL(item.id)}">${esc(item.title)}</a>
        <span class="meta"> · ${esc(stamp(item.updated))}</span></li>`).join("")}</ul>`
        : list ? `<p class="sub">${query ? "No matching decisions." : "No saved decisions."}</p>` : ""}
      ${list?.more ? '<p class="hint">Showing the 100 most recent matches. Search by title to narrow the list.</p>' : ""}`;
  }

  function render() {
    return top("Decisions", "Record what was decided, the conditions, and the evidence you used.")
      + `<div class="wrap actions">
        ${identity !== "all" ? '<a class="action quiet" href="#decisions/all">All decisions</a>' : ""}
        ${identity !== "new" ? '<a class="action primary" href="#decisions/new">New decision</a>' : ""}
      </div>
      <p id="decision-message" role="status">${esc(message)}</p>
      <p id="decision-error" class="request-error" role="alert">${esc(error)}</p>
      ${identity === "all" ? index() : identity === "new" ? editor()
        : entry ? `<div class="grid settings-grid">${detail(latest())}</div>`
        : error ? "" : '<p role="status">Opening decision…</p>'}`;
  }

  function showMessage(id, text) {
    if (active()) document.getElementById(id).textContent = text;
  }

  async function mutate(action, data, control) {
    if (pending) return;
    const origin = ticket;
    pending = true;
    control.setAttribute("aria-busy", "true");
    showMessage("decision-error", "");
    showMessage("decision-message", action === "save_decision" ? "Saving…" : "Preparing brief…");
    try {
      const reply = await request("/api/action", { action, id: entry?.id, revision: latest()?.revision, data });
      if (!active() || origin !== ticket) return;
      if (action === "draft_decision") {
        await refresh();
        if (!active() || origin !== ticket) return;
        message = "Decision brief added to the Review queue.";
        showMessage("decision-message", message);
      } else if (identity === "new") {
        navigate(decisionURL(reply.id));
      } else {
        const reopening = enter(identity, true);
        repaint();
        await reopening;
        if (active() && identity === reply.id) {
          message = "Decision saved.";
          showMessage("decision-message", message);
        }
      }
    } catch (failure) {
      if (active() && origin === ticket) {
        showMessage("decision-message", "");
        showMessage("decision-error", failure.message);
      }
    } finally {
      if (origin === ticket) {
        pending = false;
        control.removeAttribute("aria-busy");
      }
    }
  }

  function submit(event) {
    const form = event.target;
    if (form.id === "decision-search") {
      event.preventDefault();
      query = formValue(form).query;
      void enter("all", true);
      return true;
    }
    if (form.id !== "decision-editor") return false;
    event.preventDefault();
    const data = formValue(form);
    data.evidence = Object.fromEntries(Object.keys(roles).map(role => [role, data["evidence-" + role]]));
    data.refresh = data.refresh === "on";
    void mutate("save_decision", data, form);
    return true;
  }

  function filter(target) {
    if (target.id !== "decision-source-filter") return;
    for (const select of target.form.querySelectorAll("[data-decision-role]")) {
      select.innerHTML = evidenceOptions(select.dataset.decisionRole, select.value, target.value);
    }
  }

  return { enter, render, submit, filter, draft: (button) => mutate("draft_decision", undefined, button) };
}
