export function createProjects({ esc, top, stamp, button, active, repaint, refresh }) {
  let selected, result, query = "", sequence = 0, pending = false;
  let picked = [], notes = "", filter = "", recapture = false, error = "", notice = "";
  const link = id => "#projects/" + encodeURIComponent(id);
  const sourceLink = (item, label = item.title) => button(label, "source", "action small quiet",
    `data-id="${esc(item.id)}"`);
  const observed = row => row.observed ? "Observed " + stamp(row.observed) : "Observation time unknown";
  const visibility = { cached: "Cached", updated: "Changed in the Vault", unavailable: "Unavailable" };

  async function request(params, data) {
    const response = await fetch(data ? "/api/action" : "/api/projects?" + new URLSearchParams(params), data
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }
      : { cache: "no-store" });
    const json = await response.json();
    if (!response.ok) throw Error(json.error || "Could not open Projects.");
    return json;
  }

  async function enter(path = "", force = false) {
    if (selected === path && !force) return;
    const ticket = ++sequence;
    selected = path;
    result = undefined;
    picked = [];
    notes = filter = error = notice = "";
    recapture = pending = false;
    try {
      const data = await request(path ? { id: decodeURIComponent(path) } : { query });
      if (ticket !== sequence) return;
      result = data;
      picked = (data.related || []).map(row => row.id);
      notes = data.notes || "";
    } catch (failure) {
      if (ticket === sequence) error = failure.message;
    }
    if (active() && ticket === sequence) repaint();
  }

  function coverage() {
    return `<details class="panel"><summary>Source coverage</summary>
      <p class="sub">${result.online ? "Status reflects the cached tracker and source copies." : "Offline. The view uses the cached copies and their recorded sync dates."}</p>
      ${result.coverage.map(row => `<p>${esc(row.name)} <span class="meta">· ${esc(row.status)}${row.catching_up ? " · Sync in progress" : ""} ·
        ${row.last_sync ? esc(stamp(row.last_sync)) : "No cached sync time"}</span></p>`).join("")}
      </details>`;
  }

  function listing() {
    return `<section class="panel"><h2>Project list</h2>
      <form id="project-search" class="settings-form">
        <label for="project-query">Find a project by name</label>
        <input id="project-query" name="query" type="search" maxlength="160" value="${esc(query)}">
        <button class="secondary" type="submit">Find projects</button>
      </form>
      ${result.records.map(row => `<article class="box-row">
        <h3><a href="${link(row.id)}">${esc(row.title)}</a></h3>
        <p class="meta">${esc(row.source || "Tracker unavailable")}${row.saved ? " · Saved workspace" : ""}</p>
      </article>`).join("") || '<p class="hint">No matching Asana or Taming the Dragon projects are available in the local cache.</p>'}
      ${result.more ? '<p class="hint">Use a project name to narrow these results.</p>' : ""}
      </section>`;
  }

  function changes(rows) {
    return rows.map(row => `<li>${esc(row.title)} · ${esc(row.kind)}${row.fields?.length
      ? " · " + esc(row.fields.map(field => field.replaceAll("_", " ")).join(", ")) : ""}</li>`).join("");
  }

  function milestones() {
    const sorted = [...result.milestones].sort((a, b) =>
      (a.sources[0].entry_date || "9999").localeCompare(b.sources[0].entry_date || "9999"));
    return `<section class="panel"><h2>Milestones</h2>
      ${sorted.map(item => `<article class="box-row">
        <h3>${esc(item.title)}</h3>
        <p>${esc(item.status)}${item.conflict ? " · Conflicting milestone dates" : ""}</p>
        <ul>${item.sources.map(row => `<li><strong>${esc(row.role)} · ${esc(row.entry_date || "Date unknown")}</strong>
          <p class="meta">${esc(row.source)} · ${esc(observed(row))}</p>
          ${row.excerpt ? `<blockquote>${esc(row.excerpt)}</blockquote>` : ""}
          ${sourceLink(row)}
        </li>`).join("")}</ul>
      </article>`).join("") || '<p class="hint">No milestone was identified in this cached project.</p>'}
      </section>`;
  }

  function tasks() {
    return `<section class="panel"><h2>Tracked work</h2>
      ${result.tasks.map(item => `<details class="box-row" ${item.status === "Blocked" ? "open" : ""}>
        <summary>${esc(item.title)} · ${esc(item.status)}</summary>
        <p>${item.owner ? "Owner " + esc(item.owner) : "Owner unknown"} · ${item.due ? "Due " + esc(item.due) : "Due date unknown"}</p>
        <p class="meta">${esc(item.source)} · ${esc(observed(item))}${item.recorded_status ? " · Tracker status " + esc(item.recorded_status) : ""}</p>
        ${sourceLink(item, "Open tracker record")}
        ${item.waiting ? `<p>Waiting on ${esc(item.waiting)}</p>` : ""}
        ${item.dependencies.length ? `<h4>Dependencies</h4><ul>${item.dependencies.map(dep =>
          `<li>${sourceLink(dep)} · ${esc(dep.status || "Status unknown")} · ${esc(observed(dep))}</li>`).join("")}</ul>` : ""}
        ${item.missing_dependencies.length ? `<p>Dependency status unavailable for ${esc(item.missing_dependencies.join(", "))}.</p>` : ""}
        ${(item.explanations || []).map(row => `<blockquote>${esc(row.excerpt)}</blockquote>
          <p class="meta">${esc(row.source)} · ${esc(observed(row))}</p>${sourceLink(row)}`).join("")}
      </details>`).join("") || '<p class="hint">No tracked work is available for this project in the cache.</p>'}
      </section>`;
  }

  function options() {
    const match = filter.trim().toLocaleLowerCase();
    return '<option value="">Choose a source</option>' + result.choices.filter(row =>
      !picked.includes(row.id) && `${row.title} ${row.source}`.toLocaleLowerCase().includes(match)
    ).slice(0, 50).map(row =>
      `<option value="${esc(row.id)}">${esc(row.title)} · ${esc(row.source)}</option>`).join("");
  }

  function associations() {
    return `<section class="panel"><h2>Associated evidence</h2>
      ${picked.map((id, index) => {
        const row = result.related.find(item => item.id === id) || result.choices.find(item => item.id === id);
        return `<article class="box-row"><h3>${esc(row.title || row.source)}</h3>
          <p class="meta">${esc(visibility[row.availability] || "Selected")} · ${esc(observed(row))}</p>
          ${row.availability !== "unavailable" ? sourceLink(row, "Open vault note") : ""}
          ${result.available ? `<button type="button" class="small quiet" data-project-action="remove"
            data-id="${esc(id)}" aria-label="Remove source ${index + 1}">Remove</button>` : ""}
        </article>`;
      }).join("")}
      ${result.available ? `<form class="settings-form" id="project-associations">
        <label for="project-filter">Filter conversations, transcripts, and plans</label>
        <input id="project-filter" type="search" placeholder="Title or connector" value="${esc(filter)}">
        <label for="project-evidence">Source to add</label>
        <select id="project-evidence">${options()}</select>
        <button class="secondary" type="button" data-project-action="add">Add source</button>
        <label for="project-notes">Local project notes</label>
        <textarea id="project-notes" maxlength="8000" rows="3">${esc(notes)}</textarea>
        ${picked.length ? `<label class="check-row"><input type="checkbox" id="project-recapture"
          ${recapture ? "checked" : ""}> Recapture currently selected sources from the Vault</label>` : ""}
        <button class="primary" type="submit">Save evidence and notes</button>
      </form>` : notes ? `<p class="preserve">${esc(notes)}</p>` : ""}
      </section>`;
  }

  function updates() {
    const latest = result.last_draft;
    const allowDraft = result.available && !result.issue && result.revision;
    return `<section class="panel"><h2>Weekly updates</h2>
      ${allowDraft ? '<button class="primary" type="button" data-project-action="draft">Prepare weekly update</button>' : ""}
      ${latest?.changes.length ? `<details class="box-row"><summary>Changes captured in the last update</summary>
        <ul>${changes(latest.changes)}</ul></details>` : ""}
      ${result.drafts.map(draft => `<article class="box-row">
        <p class="meta">${esc(stamp(draft.created))} · ${esc(draft.stage)}</p>
        ${button("Open update draft", "detail", "action small quiet", `data-id="${esc(draft.id)}"`)}
      </article>`).join("") || '<p class="hint">No saved update drafts yet.</p>'}
      </section>`;
  }

  function details() {
    return `<p><a href="#projects">All projects</a> · <button class="small quiet" type="button" data-project-action="reload">Refresh cached view</button></p>
      ${result.issue ? `<p class="hint">${esc(result.issue)}</p>` : ""}
      ${result.available ? `<section class="panel"><h2>Changes since the last update</h2>
        ${result.baseline_at ? `<p class="meta">Compared with the tracker snapshot from ${esc(stamp(result.baseline_at))}.</p>
          ${result.changes.length ? `<ul>${changes(result.changes)}</ul>` : '<p>No changes observed in the available cached records.</p>'}`
        : '<p>Prepare the first update to save a comparison point.</p>'}
        </section>${milestones()}${tasks()}` : ""}
      ${associations()}${updates()}`;
  }

  function render() {
    const title = result?.project?.title || "Projects";
    return top(title, "Track milestones, dependencies, and updates with evidence from the local Vault.")
      + `<p id="project-notice" role="status">${esc(notice)}</p>
        <p id="project-error" class="request-error" role="alert">${esc(error)}</p>
        ${result ? (selected ? details() : listing()) + coverage() : error ? '<a href="#projects">All projects</a>' : '<p>Loading projects…</p>'}`;
  }

  function announce(id, text) {
    document.getElementById(id)?.replaceChildren(text);
  }

  async function mutate(action, data) {
    if (pending) return;
    const ticket = sequence;
    const path = selected;
    pending = true;
    announce("project-error", "");
    announce("project-notice", "Working…");
    try {
      await request(null, { action, id: result.project.id, revision: result.revision, data });
      if (!active() || ticket !== sequence) return;
      refresh();
      await enter(path, true);
      if (!active() || selected !== path) return;
      notice = action === "save_project" ? "Project evidence and notes saved." : "Weekly update is in Review.";
      announce("project-notice", notice);
    } catch (failure) {
      if (active() && ticket === sequence) {
        announce("project-notice", "");
        announce("project-error", failure.message);
      }
    } finally {
      if (ticket === sequence) pending = false;
    }
  }

  function submit(event) {
    const form = event.target;
    if (form.id === "project-search") {
      event.preventDefault();
      query = new FormData(form).get("query");
      void enter("", true);
    } else if (form.id === "project-associations") {
      event.preventDefault();
      void mutate("save_project", { related: picked, notes, refresh: recapture });
    } else return false;
    return true;
  }

  function input(element) {
    if (element.id === "project-filter") {
      filter = element.value;
      document.getElementById("project-evidence").innerHTML = options();
    } else if (element.id === "project-notes") notes = element.value;
    else if (element.id === "project-recapture") recapture = element.checked;
  }

  function click(element) {
    switch (element.dataset.projectAction) {
      case "reload": return void enter(selected, true);
      case "draft": return void mutate("draft_project_update");
      case "remove":
        picked = picked.filter(id => id !== element.dataset.id);
        break;
      case "add": {
        const id = document.getElementById("project-evidence").value;
        if (!id) return;
        if (picked.length === 12) return announce("project-error", "Choose up to 12 sources.");
        picked = [...picked, id];
        break;
      }
      default: return;
    }
    repaint();
  }

  return { render, enter, submit, input, click };
}
