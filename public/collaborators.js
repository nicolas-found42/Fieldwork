const roles = {
  authored: "Attributed author", owned: "Document owner", reviewed: "Attributed reviewer",
  assigned: "Task assignee", spoken: "Transcript speaker", stated: "Explicitly stated responsibility",
  mentioned: "Mentioned", scheduled: "Scheduled participant", sent: "Email sender",
  posted: "Slack author", identity: "Contact identity",
};

export function createCollaborators({ esc, top, stamp, button, externalURL, active, repaint, navigate }) {
  let path, data, draft, results, seed, splitLink, suggestedNameSource, sequence = 0;
  let query = "", searchText = "", selectedProviders, shared = [], pending = false, dirty = false, error = "", notice = "";
  const revoked = new Set();
  const $ = id => document.getElementById(id);
  const route = (id, revision) => "#collaborators/" + id + (revision ? "/" + revision : "");
  const historical = () => data?.versions && data.revision !== data.versions[0].revision;
  const editable = () => !historical() && !data?.merged_into;

  async function request(body, params) {
    const response = await fetch(params ? "/api/collaborators?" + new URLSearchParams(params) : "/api/action", body
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
      : { cache: "no-store" });
    const json = await response.json();
    if (!response.ok) throw Error(json.error || "Could not open Collaborators.");
    return json;
  }

  async function enter(next = "all", force = false) {
    if (path === next && !force) return;
    const ticket = ++sequence;
    path = next;
    revoked.clear();
    data = draft = results = splitLink = suggestedNameSource = undefined;
    pending = dirty = false;
    notice = error = "";
    const [id, revision] = path.split("/");
    try {
      const response = await request(null, ["all", "new"].includes(id) ? { query } : revision ? { id, revision } : { id });
      if (ticket !== sequence) return;
      data = response;
      selectedProviders ||= response.sources.filter(row => row !== "HubSpot");
      shared = shared.filter(key => response.shared.some(row => row.id === key));
      if (id !== "all") {
        draft = {
          title: response.title || seed?.name || "", notes: response.notes || "",
          contributions: [...(response.contributions || [])],
        };
        if (id === "new" && seed) {
          if (seed.source === "Shared journal") suggestedNameSource = seed.source_id;
          draft.contributions.push(seed);
          dirty = true;
        }
      }
      seed = undefined;
      redactReflections();
    } catch (failure) {
      if (ticket === sequence) error = failure.message;
    }
    if (active() && ticket === sequence) repaint();
  }

  function leave() {
    if (path === undefined) return;
    sequence++;
    path = data = draft = results = seed = suggestedNameSource = undefined;
    shared = [];
  }

  function redactReflections() {
    if (!revoked.size) return false;
    if (seed && revoked.has(seed.source_id)) seed = undefined;
    if (!data) return false;
    let changed = false;
    const remainsAvailable = row => {
      if (!revoked.has(row.source_id)) return true;
      changed = true;
      return false;
    };
    data.shared = data.shared.filter(row => {
      if (!revoked.has(row.id)) return true;
      changed = true;
      return false;
    });
    shared = shared.filter(id => !revoked.has(id));
    if (results) results.contributions = results.contributions.filter(remainsAvailable);
    if (data.contributions) data.contributions = data.contributions.map(row => {
      if (remainsAvailable(row)) return row;
      const { id, source, relation, captured } = row;
      return { id, source, relation, captured, availability: "unavailable" };
    });
    if (draft) draft.contributions = draft.contributions.flatMap(row => {
      if (remainsAvailable(row)) return [row];
      const saved = data.contributions?.find(item => item.id === row.id);
      return saved ? [saved] : [];
    });
    if (revoked.has(suggestedNameSource)) {
      draft.title = "";
      suggestedNameSource = undefined;
      changed = true;
    }
    return changed;
  }

  function revokeReflection(id) {
    revoked.add(id);
    const form = $("collaborator-search");
    if (form) {
      const values = new FormData(form);
      searchText = values.get("query");
      selectedProviders = values.getAll("provider");
      shared = values.getAll("shared");
    }
    if (redactReflections()) repaint();
  }

  function coverage(rows) {
    return rows?.length ? `<details class="box-row"><summary>Local source coverage</summary>
      ${rows.map(row => `<p>${esc(row.name)} · ${esc(row.status)} · ${row.last_sync ? "Last synced " + esc(stamp(row.last_sync)) : "No cached sync time"}
        ${row.catching_up ? " · Sync in progress" : ""}${row.name === "Taming the Dragon" ? " · Bounded recent or exported records" : ""}</p>`).join("")}
    </details>` : "";
  }

  function contribution(row, controls = "") {
    const current = row.availability !== "unavailable";
    const recorded = current && row.source === "Shared journal" ? `<a class="action quiet small" href="#journal/${esc(row.source_id.slice(8))}">Open shared reflection</a>`
      : current && row.source !== "HubSpot" ? button("Open cached record", "source", "small quiet", `data-id="${esc(row.source_id)}"`) : "";
    const original = current ? externalURL(row.url) : "";
    return `<details class="box-row"><summary>${esc(roles[row.relation])} · ${esc(row.title || row.source)}</summary>
      <p class="meta">${esc(row.source)} · ${esc(row.name || "Identity unavailable")}${row.identity_basis ? " · " + esc(row.identity_basis) : ""}</p>
      ${row.email ? `<p class="meta">${esc(row.email)}</p>` : ""}
      ${row.date ? `<p class="meta">${esc(row.date_basis)} · ${esc(row.date)}</p>` : '<p class="meta">Source date unavailable</p>'}
      ${row.captured ? `<p class="meta">Captured ${esc(stamp(row.captured))}${row.observed ? " · Last observed " + esc(stamp(row.observed)) : ""}</p>` : ""}
      ${row.availability === "updated" ? '<p class="hint">The Vault has a newer copy. This profile keeps the original contribution.</p>' : ""}
      ${row.availability === "unavailable" ? '<p class="hint">Evidence unavailable under current source access.</p>' : ""}
      ${row.metadata_only ? '<p class="hint">Metadata available. Document text unavailable.</p>' : ""}
      ${row.quote ? `<blockquote class="preserve">${esc(row.quote)}</blockquote>` : ""}
      ${row.context ? `<blockquote class="preserve">${esc(row.context)}</blockquote>` : ""}
      ${row.responsibility ? `<p><strong>Stated responsibility</strong> · ${esc(row.responsibility)}</p>` : ""}
      ${row.matched?.length ? `<p class="meta">Matched words · ${esc(row.matched.join(", "))}</p>` : ""}
      ${row.location ? `<p class="meta">${esc(row.location)}</p>` : ""}
      <div class="wrap">${recorded}${original ? `<a class="action quiet small" href="${esc(original)}" target="_blank" rel="noopener noreferrer">Open original source</a>` : ""}
        ${controls}</div></details>`;
  }

  function findPanel() {
    const grouped = new Map();
    for (const row of results?.contributions || []) {
      if (!grouped.has(row.identity)) grouped.set(row.identity, []);
      grouped.get(row.identity).push(row);
    }
    return `<section class="panel collaborators-panel"><h2>Find relevant contributions</h2>
      <form id="collaborator-search" class="settings-form">
        <label for="collaborator-topic">Problem or topic</label>
        <input id="collaborator-topic" name="query" type="search" maxlength="400" value="${esc(searchText)}">
        <details><summary>Search sources</summary>
          <fieldset><legend>Cached connectors</legend>${data.sources.map(name =>
            `<label class="check-row"><input type="checkbox" name="provider" value="${esc(name)}"
              ${selectedProviders.includes(name) ? "checked" : ""}> ${esc(name === "HubSpot" ? "HubSpot contact identity" : name)}</label>`).join("")}
          </fieldset>
          ${data.shared.length ? `<fieldset><legend>Shared reflections to include explicitly</legend>${data.shared.map(row =>
            `<label class="check-row"><input type="checkbox" name="shared" value="${esc(row.id)}"
              ${shared.includes(row.id) ? "checked" : ""}> ${esc(row.title)}</label>`).join("")}</fieldset>` : ""}
        </details>
        <button class="secondary" type="submit">Find contributions</button>
      </form>
      ${results ? coverage(results.coverage) : ""}
      ${[...grouped.values()].map(items => `<article class="box-row">
        <h3>${esc(items[0].name)}</h3><p class="meta">${esc(items[0].identity_basis)} · ${esc(items[0].email || items[0].source)}</p>
        ${items.map(row => contribution(row, `<button type="button" class="secondary small" data-collaborator-action="use"
          data-id="${esc(row.id)}">Use this contribution</button>`)).join("")}
      </article>`).join("") || (results ? '<p>No cached contributions match this selection.</p>' : "")}
      ${results?.more ? '<p class="hint">Showing the first 100 reported contributions. Narrow the topic or source scope.</p>' : ""}
    </section>`;
  }

  function archive() {
    return `<section class="panel collaborators-panel"><h2>Saved profiles</h2>
      <a class="action primary" href="#collaborators/new">New profile</a>
      <form id="collaborator-list" class="settings-form">
        <label for="collaborator-query">Find a profile by name</label>
        <input type="search" id="collaborator-query" name="query" maxlength="160" value="${esc(query)}">
        <button type="submit" class="secondary">Find profiles</button>
      </form>
      ${data.records.map(row => `<article class="box-row"><h3><a href="${route(row.id)}">${esc(row.title)}</a></h3>
        <p class="meta">${row.merged_into ? "Merged profile · " : ""}Saved ${esc(stamp(row.updated))}</p></article>`).join("") || '<p class="hint">No saved profiles match.</p>'}
      ${data.more ? '<p class="hint">Use a name to narrow these results.</p>' : ""}
    </section>`;
  }

  function profile() {
    return `
      ${data.id ? `<form class="settings-form collaborators-panel">
        <label for="collaborator-revision">Saved profile revision</label>
        <select id="collaborator-revision">${data.versions.map(row => `<option value="${row.revision}"
          ${row.revision === data.revision ? "selected" : ""}>Revision ${row.revision}</option>`).join("")}</select>
      </form>` : ""}
      ${data.merged_into ? `<p><a href="${route(data.merged_into)}">Open the active merged profile</a></p>` : ""}
      <section class="panel collaborators-panel"><h2>Profile details</h2>
        <form class="settings-form" id="collaborator-profile">
          <label for="collaborator-name">Profile name</label>
          <input id="collaborator-name" maxlength="160" value="${esc(draft.title)}" required ${editable() ? "" : "disabled"}>
          <label for="collaborator-notes">Your identity and role notes</label>
          <textarea id="collaborator-notes" maxlength="3000" rows="4" ${editable() ? "" : "disabled"}>${esc(draft.notes)}</textarea>
          ${editable() ? '<button class="primary" type="submit">Save profile</button>' : ""}
        </form>
      </section>
      <section class="panel collaborators-panel"><h2>Selected contributions</h2>
        ${draft.contributions.map((row, index) => contribution(row, editable() ?
          `<button type="button" class="small quiet" data-collaborator-action="remove" data-id="${esc(row.id)}"
            aria-label="Remove contribution ${index + 1}">Remove contribution</button>` : "")).join("") || '<p class="hint">No contributions linked.</p>'}
        ${coverage(data.coverage)}
        ${data.related?.length ? `<div class="box-row"><h3>Related profiles</h3><ul>${data.related.map(id =>
          `<li><a href="${route(id)}">${esc(data.profiles.find(row => row.id === id)?.title || "Open related profile")}</a></li>`).join("")}</ul></div>` : ""}
        ${splitLink ? `<p><a href="${route(splitLink)}">Open the split profile</a></p>` : ""}
      </section>${editable() && data.id ? operations() : ""}`;
  }

  function operations() {
    const choices = data.profiles.filter(row => row.id !== data.id && !row.merged_into);
    return `<section class="panel collaborators-panel"><h2>Identity review</h2>
      ${choices.length ? `<details class="box-row"><summary>Merge two profiles</summary>
        <form class="settings-form" id="collaborator-merge">
          <label for="collaborator-merge-source">Merge this profile into the open profile</label>
          <select id="collaborator-merge-source" name="source" required><option value="">Choose an active profile</option>
            ${choices.map(row => `<option value="${esc(row.id)}">${esc(row.title)}</option>`).join("")}</select>
          <label class="check-row"><input type="checkbox" name="confirmed" required> I reviewed these profiles as the same person</label>
          <button class="secondary" type="submit">Merge profiles</button>
        </form>
      </details>` : ""}
      ${data.contributions.length ? `<details class="box-row"><summary>Split contributions into a new profile</summary>
        <form class="settings-form" id="collaborator-split">
          <label for="collaborator-split-name">New profile name</label>
          <input id="collaborator-split-name" name="title" maxlength="160" required>
          <fieldset><legend>Contributions to move</legend>${data.contributions.map(row => `<label class="check-row">
            <input type="checkbox" name="contribution" value="${esc(row.id)}"> ${esc((row.title || row.source) + " · " + roles[row.relation])}</label>`).join("")}</fieldset>
          <button class="secondary" type="submit">Split profile</button>
        </form>
      </details>` : ""}
    </section>`;
  }

  function render() {
    return top(data?.title || "Collaborators", "Find people through attributed work, and review how their sources connect.")
      + `${path !== "all" ? '<p><a href="#collaborators">All profiles</a></p>' : ""}
      <p id="collaborator-status" role="status">${esc(notice)}</p>
      <p id="collaborator-error" class="request-error" role="alert">${esc(error)}</p>
      ${draft ? profile() + (editable() ? findPanel() : "") : data ? archive() + findPanel() : error ? "" : '<p>Loading Collaborators…</p>'}`;
  }

  const announce = (key, text) => $(key)?.replaceChildren(text);

  async function mutate(action, fields, complete) {
    if (pending) return;
    if (dirty && !["save_collaborator", "find_collaborators"].includes(action)) {
      announce("collaborator-error", "Save the current profile before changing identity links.");
      return;
    }
    const ticket = sequence;
    pending = true;
    error = notice = "";
    announce("collaborator-error", "");
    announce("collaborator-status", "Working…");
    try {
      const response = await request({ action, id: data?.id, revision: data?.revision, data: fields });
      if (!active() || ticket !== sequence) return;
      if (action === "find_collaborators") {
        results = response;
        redactReflections();
        notice = complete;
        repaint();
      } else if (path === "new") navigate(route(response.id));
      else {
        await enter(response.id, true);
        if (active() && path === response.id) {
          splitLink = response.split;
          notice = complete;
          repaint();
        }
      }
    } catch (failure) {
      if (active() && ticket === sequence) {
        error = failure.message;
        announce("collaborator-error", error);
        announce("collaborator-status", "");
      }
    } finally {
      if (ticket === sequence) pending = false;
    }
  }

  function submit(event) {
    const form = event.target;
    if (!["collaborator-search", "collaborator-list", "collaborator-profile", "collaborator-merge", "collaborator-split"].includes(form.id)) return false;
    event.preventDefault();
    const values = new FormData(form);
    if (form.id === "collaborator-list") {
      query = values.get("query");
      void enter("all", true);
    } else if (form.id === "collaborator-search") {
      searchText = values.get("query");
      selectedProviders = values.getAll("provider");
      shared = values.getAll("shared");
      void mutate("find_collaborators", {
        query: searchText, providers: [...selectedProviders, ...(shared.length ? ["Shared journal"] : [])], shared,
      }, "Cached contributions loaded.");
    } else if (form.id === "collaborator-profile") {
      const rows = draft.contributions;
      void mutate("save_collaborator", {
        title: draft.title, notes: draft.notes, contributions: rows.map(row => row.id),
        contexts: Object.fromEntries(rows.filter(row => row.context).map(row => [row.id, row.context])),
        scope: {
          providers: [...new Set(rows.map(row => row.source))], shared: rows.filter(row => row.source === "Shared journal").map(row => row.source_id).filter(Boolean),
        },
      }, "Profile saved.");
    } else if (form.id === "collaborator-merge") {
      const source = data.profiles.find(row => row.id === values.get("source"));
      void mutate("merge_collaborators", { source: source.id, revision: source.revision, confirmed: values.has("confirmed") }, "Profiles merged. Original contributions preserved.");
    } else void mutate("split_collaborator", {
      title: values.get("title"), contributions: values.getAll("contribution"),
    }, "Selected contributions moved to a new profile.");
    return true;
  }

  function input(element) {
    if (element.id === "collaborator-name") {
      draft.title = element.value;
      suggestedNameSource = undefined;
    }
    else if (element.id === "collaborator-notes") draft.notes = element.value;
    else return;
    dirty = true;
  }

  function change(element) {
    if (element.id !== "collaborator-revision") return;
    const revision = Number(element.value);
    navigate(route(data.id, revision === data.versions[0].revision ? "" : revision));
  }

  function click(element) {
    if (element.dataset.collaboratorAction === "use") {
      const row = results.contributions.find(item => item.id === element.dataset.id);
      if (path === "all") {
        seed = row;
        navigate(route("new"));
        return;
      }
      if (!draft.contributions.some(item => item.id === row.id)) {
        draft.contributions.push(row);
        if (!draft.title) {
          draft.title = row.name;
          if (row.source === "Shared journal") suggestedNameSource = row.source_id;
        }
      }
    } else draft.contributions = draft.contributions.filter(row => row.id !== element.dataset.id);
    dirty = true;
    repaint();
  }

  return { enter, leave, render, submit, input, change, click, revokeReflection };
}
