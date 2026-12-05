const localZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
function localDay() {
  const stamp = new Date();
  return [stamp.getFullYear(), stamp.getMonth() + 1, stamp.getDate()]
    .map((value, index) => String(value).padStart(index ? 2 : 4, "0")).join("-");
}

export function createJournal({ esc, top, stamp, button, active, repaint, navigate, revoke }) {
  let path, loaded, draft, candidate, proposals, sequence = 0;
  let pending = false, dirty = false, error = "", notice = "", query = "", includeEvidence = false;
  const $ = key => document.getElementById(key);
  const route = id => "#journal/" + id;

  async function request(data, params) {
    const response = await fetch(params ? "/api/journal?" + new URLSearchParams(params) : "/api/action", data
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }
      : { cache: "no-store" });
    const json = await response.json();
    if (!response.ok) throw Error(json.error || "Could not open Journal.");
    return json;
  }

  async function enter(next = "all", force = false) {
    if (path === next && !force) return;
    const ticket = ++sequence;
    path = next;
    loaded = draft = candidate = proposals = undefined;
    pending = dirty = includeEvidence = false;
    notice = error = "";
    try {
      const data = await request(null, next === "all" || next === "new" ? { query } : { id: next });
      if (ticket !== sequence) return;
      loaded = data;
      if (next === "new") draft = { title: "", prose: "", period: "day", start: localDay(), zone: localZone(), providers: [], included: [] };
      else if (next !== "all") {
        draft = {
          title: data.title, prose: data.prose, period: data.period, start: data.start, zone: data.zone,
          providers: data.providers, included: data.included.map(row => ({ id: row.id, annotation: row.annotation })),
        };
        candidate = { ...data.candidate_evidence, coverage: data.coverage };
        includeEvidence = !!data.review?.include_evidence;
      }
    } catch (failure) {
      if (ticket === sequence) error = failure.message;
    }
    if (active() && ticket === sequence) repaint();
  }

  function list() {
    return `<section class="panel journal-panel"><h2>Saved reflections</h2>
      <a class="action primary" href="#journal/new">New entry</a>
      <form id="journal-search" class="settings-form">
        <label for="journal-query">Find an entry by name</label>
        <input id="journal-query" name="query" type="search" maxlength="160" value="${esc(query)}">
        <button class="secondary" type="submit">Find entries</button>
      </form>
      ${loaded.records.map(row => `<article class="box-row"><h3><a href="${route(row.id)}">${esc(row.title)}</a></h3>
        <p class="meta">Saved ${esc(stamp(row.updated))}</p></article>`).join("") || '<p class="hint">No entries match.</p>'}
      ${loaded.more ? '<p class="hint">Use an entry name to narrow these results.</p>' : ""}
    </section>`;
  }

  function authorship() {
    return `<section class="panel journal-panel"><h2>Your reflection</h2>
      <div class="settings-form">
        <label for="journal-title">Entry name</label>
        <input id="journal-title" maxlength="160" required value="${esc(draft.title)}">
        <label for="journal-prose">Reflection</label>
        <textarea id="journal-prose" maxlength="16000" rows="8">${esc(draft.prose)}</textarea>
      </div>
    </section>`;
  }

  function period() {
    return `<section class="panel journal-panel"><h2>Timeline scope</h2>
      <div class="settings-form">
        <label for="journal-period">Entry period</label>
        <select id="journal-period">
          <option value="day" ${draft.period === "day" ? "selected" : ""}>Day</option>
          <option value="week" ${draft.period === "week" ? "selected" : ""}>Week from start date</option>
        </select>
        <label for="journal-start">Start date</label>
        <input id="journal-start" type="date" required value="${esc(draft.start)}">
        <label for="journal-zone">Local time zone</label>
        <input id="journal-zone" maxlength="80" required value="${esc(draft.zone)}">
        <fieldset><legend>Sources to inspect</legend>
          ${loaded.sources.map(source => `<label class="check-row"><input type="checkbox" name="provider" value="${esc(source)}"
            ${draft.providers.includes(source) ? "checked" : ""}> ${esc(source)}</label>`).join("")}
        </fieldset>
        <button type="button" class="secondary" data-journal-action="timeline">Load local timeline</button>
      </div>
    </section>`;
  }

  function showEvidence(row, selected) {
    const picked = draft.included.find(item => item.id === row.id);
    const missing = row.availability === "unavailable";
    return `<article class="box-row"><h3>${esc(row.title || row.source)}</h3>
      <p class="meta">${esc(row.label || "Unavailable evidence")} · ${esc(row.source)} · ${esc(row.timestamp)}
        ${row.time_basis ? " · " + esc(row.time_basis) : ""}</p>
      ${row.observed ? `<p class="meta">Last observed ${esc(stamp(row.observed))}</p>` : '<p class="meta">Local observation time unavailable</p>'}
      ${row.availability === "updated" ? '<p class="hint">The Vault has a newer copy. Refresh included evidence to capture it.</p>' : ""}
      ${missing ? '<p class="hint">This evidence is unavailable under the current Vault settings.</p>' : ""}
      ${row.conflicts?.length ? `<p class="hint">Competing scheduled times · ${esc(row.conflicts.join(" / "))}</p>` : ""}
      ${row.excerpt ? `<blockquote class="preserve">${esc(row.excerpt)}</blockquote>`
        : !missing && row.content_available === false ? '<p class="hint">Metadata available. Document text unavailable.</p>' : ""}
      ${missing ? "" : button("Open vault record", "source", "small quiet", `data-id="${esc(row.id)}"`)}
      <label class="check-row"><input type="checkbox" name="journal-evidence" value="${esc(row.id)}"
        ${selected ? "checked" : ""}> Include ${esc(row.title || row.source)}</label>
      ${picked ? `<label class="label" for="journal-annotation-${esc(row.id)}">Your annotation</label>
        <textarea id="journal-annotation-${esc(row.id)}" data-journal-note="${esc(row.id)}" maxlength="900" rows="2">${esc(picked.annotation)}</textarea>` : ""}
      </article>`;
  }

  function timeline() {
    const included = new Map((loaded.included || []).map(item => [item.id, item]));
    const rows = candidate?.timeline || [];
    const listed = new Set(rows.map(row => row.id));
    const selected = new Set(draft.included.map(row => row.id));
    const missing = [...included.values()].filter(row => selected.has(row.id) && !listed.has(row.id));
    return `<section class="panel journal-panel"><h2>Evidence timeline</h2>
      ${candidate ? `<p class="hint">These are records available locally for the selected period. Calendar records describe scheduled events.</p>
        <details class="box-row"><summary>Source coverage</summary>
          ${(candidate.coverage || []).map(row => `<p>${esc(row.name)} · ${esc(row.status)}
            · ${row.last_sync ? "Last synced " + esc(stamp(row.last_sync)) : "No cached sync time"}
            ${row.catching_up ? " · Sync in progress" : ""}</p>`).join("") || "<p>No connectors selected.</p>"}
          ${Object.entries(candidate.undated).map(([source, count]) => `<p>${esc(source)} · ${count} cached records with unavailable dates</p>`).join("")}
        </details>` : '<p class="hint">Choose sources and load their local records to add evidence.</p>'}
      ${rows.map(row => showEvidence(selected.has(row.id) ? included.get(row.id) || row : row, selected.has(row.id))).join("")}
      ${missing.map(row => showEvidence(row, true)).join("")}
      ${candidate && !rows.length && !missing.length ? '<p>No dated records were found in this selection.</p>' : ""}
      ${candidate?.more ? '<p class="hint">Showing the first 100 dated records. Narrow the date range or source selection.</p>' : ""}
      ${loaded.id ? '<button type="button" class="quiet" data-journal-action="refresh">Refresh included evidence</button>' : ""}
    </section>`;
  }

  function themes() {
    const names = new Map((loaded.included || []).map(row => [row.id, row.title || row.source]));
    return `<section class="panel journal-panel"><h2>Theme suggestions</h2>
      ${loaded.approved_themes.length ? `<p>Accepted labels · ${esc(loaded.approved_themes.map(item => item.label).join(", "))}</p>` : ""}
      <button type="button" class="secondary" data-journal-action="suggest">Suggest themes from included evidence</button>
      ${proposals ? proposals.map(row => `<article class="box-row"><h3>${esc(row.label)}</h3>
        <p class="meta">Proposed · Based on ${esc(row.basis.map(id => names.get(id)).join(", "))}</p>
        <p>${esc(row.prompt)}</p>
        ${loaded.approved_themes.some(tag => tag.label === row.label) ? '<p class="meta">Accepted label</p>'
          : `<button type="button" class="small quiet" data-journal-action="approve" data-label="${esc(row.label)}">Accept theme</button>`}
      </article>`).join("") || "<p>No theme was supported by the included evidence.</p>" : ""}
    </section>`;
  }

  function sharingAndExport() {
    return `<section class="panel journal-panel"><h2>Local access and export</h2>
      <p>${loaded.shared ? "The saved reflection is available for deliberate selection in Chat." : "Private reflection. Chat access is off."}</p>
      <p class="meta">Access applies to the saved reflection text. Selected timeline evidence stays in Journal.</p>
      <button type="button" class="secondary" data-journal-action="share">${loaded.shared ? "Withdraw Chat access" : "Allow reflection in Chat"}</button>
      <button type="button" class="secondary" data-journal-action="share-ideas">${loaded.additional_access.includes("ideas") ? "Withdraw Ideas access" : "Allow reflection in Ideas"}</button>
      <button type="button" class="secondary" data-journal-action="share-collaborators">${loaded.additional_access.includes("collaborators") ? "Withdraw Collaborators access" : "Allow reflection in Collaborators"}</button>
      <details class="box-row"><summary>Reading preview</summary>
        <p class="preserve">${esc(draft.prose || "No reflection text yet.")}</p>
      </details>
      <form class="settings-form" id="journal-export">
        <label class="check-row"><input id="journal-include-export" type="checkbox" ${includeEvidence ? "checked" : ""}>
          Include selected evidence and your annotations in the export</label>
        <button class="secondary" type="submit">Review local export</button>
      </form>
      ${loaded.review ? `<p class="meta">Reviewed ${esc(stamp(loaded.review.checked))} · ${loaded.review.include_evidence ? "With evidence" : "Reflection and accepted labels"}</p>
        <a class="action quiet" download href="/api/journal-export?${esc(new URLSearchParams({ id: loaded.id, revision: loaded.revision }))}">Download reviewed entry</a>` : ""}
    </section>`;
  }

  function render() {
    return top(loaded?.title || "Journal", "Write a private reflection and choose the local records that belong with it.")
      + `${path !== "all" ? '<p><a href="#journal">All entries</a></p>' : ""}
      <p id="journal-status" role="status">${esc(notice)}</p><p id="journal-error" role="alert" class="request-error">${esc(error)}</p>
      ${draft ? `<form id="journal-entry">${authorship()}${period()}${timeline()}
        <button class="primary" type="submit">Save entry</button></form>${loaded.id ? themes() + sharingAndExport() : ""}`
        : loaded ? list() : error ? "" : '<p>Loading Journal…</p>'}`;
  }

  const announce = (id, text) => $(id)?.replaceChildren(text);

  async function mutate(action, fields, message) {
    if (pending) return;
    if (dirty && !["save_journal", "preview_journal"].includes(action)) {
      announce("journal-error", "Save the entry before continuing.");
      return;
    }
    const ticket = sequence;
    pending = true;
    notice = error = "";
    announce("journal-error", "");
    announce("journal-status", "Working…");
    try {
      const data = await request({ action, id: loaded?.id, revision: loaded?.revision, ...fields });
      if (data.revoked?.length) revoke(data.id, data.revoked);
      if (!active() || ticket !== sequence) return;
      if (action === "preview_journal" || action === "suggest_journal_themes") {
        if (action === "preview_journal") candidate = data;
        else proposals = data.proposals;
        notice = message;
        repaint();
      } else if (path === "new") navigate(route(data.id));
      else {
        await enter(data.id, true);
        if (!active() || path !== data.id) return;
        notice = message;
        announce("journal-status", notice);
      }
    } catch (failure) {
      if (active() && ticket === sequence) {
        error = failure.message;
        announce("journal-error", error);
        announce("journal-status", "");
      }
    } finally {
      if (ticket === sequence) pending = false;
    }
  }

  function input(element) {
    if (element.id === "journal-include-export") {
      includeEvidence = element.checked;
      return;
    }
    if (element.name === "provider") draft.providers = new FormData(element.form).getAll("provider");
    else if (element.name === "journal-evidence") {
      if (element.checked && !draft.included.some(row => row.id === element.value)) {
        if (draft.included.length === 20) {
          element.checked = false;
          return announce("journal-error", "Choose up to 20 timeline items.");
        }
        draft.included.push({ id: element.value, annotation: "" });
      } else if (!element.checked) draft.included = draft.included.filter(row => row.id !== element.value);
      repaint();
    } else if (element.dataset.journalNote) {
      const item = draft.included.find(row => row.id === element.dataset.journalNote);
      if (item) item.annotation = element.value;
    } else if (["journal-title", "journal-prose", "journal-start", "journal-period", "journal-zone"].includes(element.id)) {
      draft[element.id.slice("journal-".length)] = element.value;
    } else return;
    dirty = true;
  }

  function submit(event) {
    const form = event.target;
    if (!["journal-search", "journal-entry", "journal-export"].includes(form.id)) return false;
    event.preventDefault();
    if (form.id === "journal-search") {
      query = new FormData(form).get("query");
      void enter("all", true);
    } else if (form.id === "journal-entry") void mutate("save_journal", { data: draft }, "Entry saved.");
    else void mutate("review_journal", { include_evidence: includeEvidence }, "Local export reviewed.");
    return true;
  }

  function click(element) {
    switch (element.dataset.journalAction) {
      case "timeline": return void mutate("preview_journal", { data: draft }, "Local timeline loaded.");
      case "refresh": return void mutate("refresh_journal", {}, "Included evidence refreshed.");
      case "suggest": return void mutate("suggest_journal_themes", {}, "Theme proposals ready.");
      case "approve": return void mutate("approve_journal_theme", { label: element.dataset.label }, "Theme label accepted.");
      case "share": return void mutate("share_journal", { allowed: !loaded.shared }, loaded.shared ? "Chat access withdrawn." : "Saved reflection available in Chat.");
      case "share-ideas": {
        const allowed = !loaded.additional_access.includes("ideas");
        return void mutate("share_journal", { allowed, scope: "ideas" }, allowed ? "Saved reflection available in Ideas." : "Ideas access withdrawn.");
      }
      case "share-collaborators": {
        const allowed = !loaded.additional_access.includes("collaborators");
        return void mutate("share_journal", { allowed, scope: "collaborators" }, allowed ? "Saved reflection available in Collaborators." : "Collaborators access withdrawn.");
      }
      default: return;
    }
  }

  return { render, enter, input, submit, click };
}
