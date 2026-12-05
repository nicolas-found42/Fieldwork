const roles = { observation: "Observation", constraint: "Constraint", related: "Related work" };
const labels = {
  title: "Concept name", approach: "Proposed approach", benefit: "Intended benefit",
  constraints: "Constraints to test", questions: "Open questions",
};

export function createIdeas({ esc, top, stamp, button, active, repaint, navigate, refresh }) {
  let path, idea, draft, concept, reviewJob, filter = "", query = "", sequence = 0;
  let pending = false, dirty = false, error = "", notice = "";
  const revoked = new Set();
  const $ = key => document.getElementById(key);
  const url = (id, revision) => "#ideas/" + id + (revision ? "/" + revision : "");
  const historical = () => idea?.versions && idea.revision !== idea.versions[0].revision;
  const disabled = () => historical() ? "disabled" : "";

  async function request(data, params) {
    const response = await fetch(params ? "/api/ideas?" + new URLSearchParams(params) : "/api/action", data
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }
      : { cache: "no-store" });
    const body = await response.json();
    if (!response.ok) throw Error(body.error || "Could not open Ideas.");
    return body;
  }

  async function enter(next = "all", force = false) {
    if (path === next && !force) return;
    const ticket = ++sequence;
    path = next;
    revoked.clear();
    idea = draft = concept = reviewJob = undefined;
    pending = dirty = false;
    filter = error = notice = "";
    const [id, revision] = path.split("/");
    try {
      const saved = await request(null, ["all", "new"].includes(id) ? { query } : revision ? { id, revision } : { id });
      if (ticket !== sequence) return;
      idea = saved;
      if (id !== "all") draft = {
        title: saved.title || "", problem: saved.problem || "", notes: saved.notes || "",
        evidence: (saved.evidence || []).map(row => ({
          id: row.id, role: row.role, confirmed: row.confirmed, connection: row.connection,
        })),
      };
      redactReflections();
    } catch (failure) {
      if (ticket === sequence) error = failure.message;
    }
    if (active() && ticket === sequence) repaint();
  }

  function leave() {
    if (path === undefined) return;
    sequence++;
    path = idea = draft = concept = reviewJob = undefined;
  }

  function redactReflections() {
    if (!idea || !revoked.size) return false;
    let changed = false;
    const redactSource = row => {
      if (!revoked.has(row.id) || row.availability === "unavailable") return row;
      changed = true;
      const { id, source, role, confirmed, captured, connection } = row;
      return { id, source, role, confirmed, captured, connection, availability: "unavailable" };
    };
    idea.choices = idea.choices.filter(row => {
      if (!revoked.has(row.id)) return true;
      changed = true;
      return false;
    });
    if (idea.evidence) idea.evidence = idea.evidence.map(redactSource);
    if (draft) draft.evidence = draft.evidence.filter(row => !revoked.has(row.id) || idea.evidence?.some(item => item.id === row.id));
    if (idea.link_candidates) idea.link_candidates = idea.link_candidates.filter(row => !revoked.has(row.left) && !revoked.has(row.right));
    for (const proposal of idea.concepts || []) {
      proposal.basis = proposal.basis.map(redactSource);
      if (proposal.masked || proposal.origin === "author concept" || !proposal.shared_sources.some(id => revoked.has(id))) continue;
      changed = true;
      for (const key of Object.keys(labels)) proposal[key] = "";
      Object.assign(proposal, { title: "Proposal unavailable", masked: true });
      if (concept === proposal) concept = undefined;
    }
    return changed;
  }

  function revokeReflection(id) {
    revoked.add(id);
    const editing = concept;
    const editor = $("idea-concept");
    const wasOpen = $("idea-concept-editor")?.open;
    const values = editor && new FormData(editor);
    if (!redactReflections()) return;
    repaint();
    if (!values || editing !== concept) return;
    if (wasOpen) $("idea-concept-editor").open = true;
    for (const field of $("idea-concept")?.elements || []) {
      if (field.type === "checkbox") field.checked = values.getAll(field.name).includes(field.value);
      else if (values.has(field.name)) field.value = values.get(field.name);
    }
  }

  function options(entries, selected = "") {
    return entries.map(([id, title]) => `<option value="${esc(id)}" ${id === selected ? "selected" : ""}>${esc(title)}</option>`).join("");
  }

  function archive() {
    return `<section class="panel ideas-panel"><h2>Saved ideas</h2>
      <a class="action primary" href="#ideas/new">New idea</a>
      <form id="ideas-search" class="settings-form">
        <label for="ideas-query">Find an idea by name</label>
        <input type="search" id="ideas-query" name="query" maxlength="160" value="${esc(query)}">
        <button class="secondary" type="submit">Find ideas</button>
      </form>
      ${idea.records.map(row => `<article class="box-row"><h3><a href="${url(row.id)}">${esc(row.title)}</a></h3>
        <p class="meta">Saved ${esc(stamp(row.updated))}</p></article>`).join("") || '<p class="hint">No saved ideas match.</p>'}
      ${idea.more ? '<p class="hint">Use a name to narrow these results.</p>' : ""}
    </section>`;
  }

  function choices() {
    const term = filter.trim().toLocaleLowerCase();
    return options([["", "Choose a source"], ...idea.choices.filter(row =>
      !draft.evidence.some(item => item.id === row.id) && `${row.title} ${row.source}`.toLocaleLowerCase().includes(term)
    ).slice(0, 55).map(row => [row.id, `${row.title} · ${row.source}`])]);
  }

  function sourceCaption(row) {
    const state = ({ cached: "Captured source", updated: "Newer copy in Vault", unavailable: "Source unavailable" })[row.availability] || "Selected";
    return `<p class="meta">${esc(row.source)} · ${esc(state)}${row.captured ? " · Captured " + esc(stamp(row.captured)) : ""}
      ${row.observed ? " · Last observed " + esc(stamp(row.observed)) : ""}</p>
      ${row.content_available === false ? '<p class="hint">Metadata available. Document text unavailable.</p>' : ""}
      ${row.truncated ? '<p class="hint">The source snapshot captured the first 4,000 characters.</p>' : ""}
      ${row.excerpt ? `<blockquote>${esc(row.excerpt)}</blockquote>` : ""}
      ${row.captured && row.availability !== "unavailable" ? row.source === "Shared journal"
        ? `<a class="action quiet small" href="#journal/${esc(row.id.slice(8))}">Open shared reflection</a>`
        : button("Open vault record", "source", "small quiet", `data-id="${esc(row.id)}"`) : ""}`;
  }

  function evidence() {
    return `<section class="panel ideas-panel"><h2>Selected evidence</h2>
      ${draft.evidence.map((item, index) => {
        const row = idea.evidence?.find(source => source.id === item.id) || idea.choices.find(source => source.id === item.id);
        return `<details class="box-row"><summary>${esc(row.title || row.source)} · ${esc(roles[item.role])}</summary>
          ${sourceCaption(row)}
          <fieldset class="settings-form" ${disabled()}><legend>Connection to the topic</legend>
            <label for="idea-${index}-role">Source relationship</label>
            <select id="idea-${index}-role" data-idea-index="${index}" data-idea-field="role">${options(Object.entries(roles), item.role)}</select>
            <label class="check-row"><input type="checkbox" data-idea-index="${index}" data-idea-field="confirmed"
              ${item.confirmed ? "checked" : ""}> Confirm this source is relevant</label>
            <label for="idea-${index}-connection">Your connection note</label>
            <textarea id="idea-${index}-connection" maxlength="800" rows="2"
              data-idea-index="${index}" data-idea-field="connection">${esc(item.connection)}</textarea>
            <button class="small quiet" type="button" data-ideas-action="remove" data-id="${esc(item.id)}"
              aria-label="Remove source ${index + 1}">Remove source</button>
          </fieldset>
        </details>`;
      }).join("") || '<p class="hint">Add a source or start with your own notes.</p>'}
      ${historical() ? "" : `<div class="settings-form">
        <label for="idea-source-filter">Filter local records</label>
        <input id="idea-source-filter" type="search" value="${esc(filter)}" placeholder="Title or source">
        <label for="idea-source">Record to add</label>
        <select id="idea-source">${choices()}</select>
        <button type="button" class="secondary" data-ideas-action="add">Add source</button>
      </div>`}
      ${idea.coverage?.length ? `<details class="box-row"><summary>Source coverage</summary>
        ${idea.coverage.map(row => `<p>${esc(row.name)} · ${esc(row.status)} · ${row.last_sync ? esc(stamp(row.last_sync)) : "No cached sync time"}
          ${row.catching_up ? " · Sync in progress" : ""}${row.name === "Taming the Dragon" ? " · Bounded connector coverage" : ""}</p>`).join("")}
      </details>` : ""}
    </section>`;
  }

  function titleFor(id) {
    const row = idea.evidence.find(item => item.id === id);
    return row?.title || row?.source || "Earlier evidence";
  }

  function links() {
    const pairs = idea.evidence.map(row => [row.id, row.title || row.source]);
    return `<section class="panel ideas-panel"><h2>Connections between sources</h2>
      ${idea.link_candidates.map(row => `<form class="settings-form box-row" data-idea-link>
        <p>${esc(titleFor(row.left))} · ${esc(titleFor(row.right))}</p>
        <p class="meta">${row.confirmed ? "Author-confirmed relationship" : "Proposed relationship"}${row.terms.length
          ? " · Shared wording " + esc(row.terms.join(", ")) : ""}</p>
        <input name="left" type="hidden" value="${esc(row.left)}"><input name="right" type="hidden" value="${esc(row.right)}">
        <label>Describe or correct this relationship
          <textarea name="connection" maxlength="800" rows="2" required ${disabled()}>${esc(row.connection)}</textarea></label>
        ${historical() ? "" : '<button class="small secondary" type="submit">Save association</button>'}
        ${row.confirmed && !historical() ? '<button class="small quiet" type="submit" value="withdraw" formnovalidate>Withdraw association</button>' : ""}
      </form>`).join("") || '<p class="hint">No source relationships have been proposed.</p>'}
      ${!historical() && pairs.length >= 2 ? `<details class="box-row"><summary>Connect two selected records</summary>
        <form class="settings-form" data-idea-link>
          <label for="idea-link-first">First source</label><select id="idea-link-first" name="left">${options(pairs)}</select>
          <label for="idea-link-second">Second source</label><select id="idea-link-second" name="right">${options(pairs, pairs[1][0])}</select>
          <label for="idea-link-author">Your relationship description</label>
          <textarea id="idea-link-author" name="connection" maxlength="800" rows="2" required></textarea>
          <button type="submit" class="secondary">Save new association</button>
        </form>
      </details>` : ""}
    </section>`;
  }

  function conceptEditor() {
    const selections = new Map(idea.evidence.filter(row => row.confirmed && row.excerpt && row.availability !== "unavailable")
      .map(row => [row.id, row.title]));
    for (const id of concept?.motivation || []) if (!selections.has(id)) selections.set(id, titleFor(id));
    return `<form class="settings-form" id="idea-concept">
      ${Object.entries(labels).map(([key, label]) => `<label for="idea-concept-${key}">${label}</label>
        ${key === "title" ? `<input id="idea-concept-title" name="title" maxlength="180" required value="${esc(concept?.title)}">`
          : `<textarea id="idea-concept-${key}" name="${key}" maxlength="1800" rows="3" ${key === "approach" ? "required" : ""}>${esc(concept?.[key])}</textarea>`}`).join("")}
      ${selections.size ? `<fieldset><legend>Motivating observations</legend>${[...selections].map(([id, title]) =>
        `<label class="check-row"><input type="checkbox" name="motivation" value="${esc(id)}"
          ${concept?.motivation.includes(id) ? "checked" : ""}> ${esc(title)}</label>`).join("")}</fieldset>` : ""}
      <button class="secondary" type="submit">${concept ? "Save concept revision" : "Save manual concept"}</button>
      ${concept ? '<button class="quiet" type="button" data-ideas-action="cancel-concept">Cancel concept edit</button>' : ""}
    </form>`;
  }

  function concepts() {
    return `<section class="panel ideas-panel"><h2>Concept alternatives</h2>
      ${historical() ? "" : `<div class="wrap">
        <button class="secondary" type="button" data-ideas-action="propose">Suggest starter concepts</button>
        <button class="secondary" type="button" data-ideas-action="generate">Generate with local model</button>
      </div>`}
      ${idea.concepts.map(row => `<details class="box-row" ${row.id === idea.chosen ? "open" : ""}>
        <summary>${esc(row.title)}${row.id === idea.chosen ? " · Selected" : ""}</summary>
        <p class="meta">${esc(row.origin)}${row.edited ? " · Author edited" : ""} · ${esc(stamp(row.saved))}</p>
        ${row.masked ? '<p class="hint">Access to its shared reflection changed.</p>' :
          `<dl>${Object.entries(labels).filter(([key]) => key !== "title").map(([key, label]) =>
            `<dt>${label}</dt><dd class="preserve">${esc(row[key] || "Unresolved")}</dd>`).join("")}</dl>`}
        ${row.basis.length ? `<details><summary>Original motivating evidence</summary>${row.basis.map(item =>
          `<p><strong>${esc(item.title || item.source)}</strong> · ${esc(roles[item.role])}</p>${sourceCaption(item)}`).join("")}</details>` : ""}
        ${!historical() && !row.masked ? `<div class="wrap">
          <button class="small secondary" type="button" data-ideas-action="choose" data-id="${esc(row.id)}">Select ${esc(row.title)}</button>
          <button class="small quiet" type="button" data-ideas-action="edit" data-id="${esc(row.id)}">Edit ${esc(row.title)}</button>
        </div>` : ""}
      </details>`).join("") || '<p class="hint">Add a manual concept or ask for alternatives.</p>'}
      ${historical() ? "" : `<details id="idea-concept-editor" class="box-row" ${concept ? "open" : ""}>
        <summary>${concept ? "Edit this concept" : "Add a manual concept"}</summary>${conceptEditor()}</details>`}
    </section>`;
  }

  function outputs() {
    const chosen = idea.concepts.find(row => row.id === idea.chosen);
    if (!chosen) return "";
    return `<section class="panel ideas-panel"><h2>Selected concept review</h2>
      <p>${esc(chosen.title)}</p>
      ${historical() ? "" : `<div class="wrap">
        <button class="secondary" type="button" data-ideas-action="review">Review local concept export</button>
        ${chosen.basis.length && !chosen.shared_sources.length ?
          '<button class="secondary" type="button" data-ideas-action="queue">Prepare brief in Review queue</button>' : ""}
      </div>`}
      ${idea.review ? `<p class="meta">Reviewed ${esc(stamp(idea.review.checked))}</p>
        <a class="action quiet" download href="/api/idea-export?${esc(new URLSearchParams({
          id: idea.id, revision: idea.revision,
        }))}">Download reviewed concept</a>` : ""}
      ${reviewJob ? button("Open queued concept brief", "detail", "action small quiet", `data-id="${esc(reviewJob)}"`) : ""}
    </section>`;
  }

  function workspace() {
    return `${idea.id ? `<form class="settings-form ideas-panel">
      <label for="idea-revision">Saved idea revision</label>
      <select id="idea-revision">${options(idea.versions.map(row => [String(row.revision), `Revision ${row.revision}`]), String(idea.revision))}</select>
      </form>` : ""}
    <form id="idea-edit">
      <section class="panel ideas-panel"><h2>Topic and author observations</h2>
        <fieldset class="settings-form" ${disabled()}><legend>Idea details</legend>
          <label for="idea-title">Topic name</label><input id="idea-title" maxlength="160" required value="${esc(draft.title)}">
          <label for="idea-problem">Problem or question</label><textarea id="idea-problem" maxlength="2200" rows="3">${esc(draft.problem)}</textarea>
          <label for="idea-notes">Your observations</label><textarea id="idea-notes" maxlength="4000" rows="3">${esc(draft.notes)}</textarea>
        </fieldset>
      </section>
      ${evidence()}
      ${historical() ? "" : `<p class="wrap"><button class="primary" type="submit">Save idea</button>
        ${idea.id ? '<button class="secondary" type="button" data-ideas-action="recapture">Capture current source copies</button>' : ""}</p>`}
    </form>${idea.id ? links() + concepts() + outputs() : ""}`;
  }

  function render() {
    return top(idea?.title || "Ideas", "Develop possible approaches from selected records and your own observations.")
      + `${path !== "all" ? '<p><a href="#ideas">All ideas</a></p>' : ""}
      <p id="idea-status" role="status">${esc(notice)}</p><p id="idea-error" class="request-error" role="alert">${esc(error)}</p>
      ${draft ? workspace() : idea ? archive() : error ? "" : "<p>Loading Ideas…</p>"}`;
  }

  const announce = (key, text) => $(key)?.replaceChildren(text);

  async function mutate(action, extra, message) {
    if (pending) return;
    if (dirty && action !== "save_idea") return announce("idea-error", "Save your idea and evidence choices first.");
    const ticket = sequence;
    pending = true;
    notice = error = "";
    announce("idea-error", "");
    announce("idea-status", action === "generate_idea_options" ? "Working with the local model…" : "Working…");
    try {
      const result = await request({ action, id: idea?.id, revision: idea?.revision, ...extra });
      if (!active() || ticket !== sequence) return;
      if (result.job) {
        reviewJob = result.job;
        notice = message;
        refresh();
        repaint();
      } else if (path === "new") navigate(url(result.id));
      else {
        await enter(result.id, true);
        if (active() && path === result.id) {
          notice = message;
          announce("idea-status", notice);
        }
      }
    } catch (failure) {
      if (active() && ticket === sequence) {
        error = failure.message;
        announce("idea-status", "");
        announce("idea-error", error);
      }
    } finally {
      if (ticket === sequence) pending = false;
    }
  }

  function input(element) {
    if (element.id === "idea-source-filter") {
      filter = element.value;
      $("idea-source").innerHTML = choices();
      return;
    }
    if (["idea-title", "idea-problem", "idea-notes"].includes(element.id)) {
      draft[element.id.slice(5)] = element.value;
    } else if (element.dataset.ideaIndex !== undefined) {
      const row = draft.evidence[Number(element.dataset.ideaIndex)];
      row[element.dataset.ideaField] = element.type === "checkbox" ? element.checked : element.value;
    } else return;
    dirty = true;
  }

  function change(element) {
    if (element.id !== "idea-revision") return;
    const revision = Number(element.value);
    navigate(url(idea.id, revision === idea.versions[0].revision ? "" : revision));
  }

  function submit(event) {
    const form = event.target;
    if (!["ideas-search", "idea-edit", "idea-concept"].includes(form.id) && !form.hasAttribute("data-idea-link")) return false;
    event.preventDefault();
    const values = new FormData(form);
    if (form.id === "ideas-search") {
      query = values.get("query");
      void enter("all", true);
    } else if (form.id === "idea-edit") void mutate("save_idea", { data: draft }, "Idea and evidence saved.");
    else if (form.id === "idea-concept") void mutate("save_idea_concept", { data: {
      ...Object.fromEntries(values), motivation: values.getAll("motivation"), concept: concept?.id,
    } }, "Concept saved.");
    else void mutate("confirm_idea_link", { data: {
      ...Object.fromEntries(values), confirmed: event.submitter?.value !== "withdraw",
    } }, "Association choice saved.");
    return true;
  }

  function click(element) {
    switch (element.dataset.ideasAction) {
      case "add": {
        const id = $("idea-source").value;
        if (!id) return;
        if (draft.evidence.length === 10) return announce("idea-error", "Choose up to ten sources.");
        draft.evidence = [...draft.evidence, { id, role: "observation", confirmed: false, connection: "" }];
        dirty = true;
        break;
      }
      case "remove":
        draft.evidence = draft.evidence.filter(row => row.id !== element.dataset.id);
        dirty = true;
        break;
      case "edit":
        concept = idea.concepts.find(row => row.id === element.dataset.id);
        repaint();
        $("idea-concept-title")?.focus();
        return;
      case "cancel-concept":
        concept = undefined;
        break;
      case "recapture": return void mutate("recapture_idea_sources", {}, "Current sources captured. Existing concepts retain their original evidence.");
      case "propose": return void mutate("propose_idea_options", {}, "Starter concepts saved as proposals.");
      case "generate": return void mutate("generate_idea_options", {}, "Local concepts saved as proposals.");
      case "choose": return void mutate("choose_idea_concept", { concept: element.dataset.id }, "Concept selected for review.");
      case "review": return void mutate("review_idea", {}, "Selected concept reviewed for local export.");
      case "queue": return void mutate("queue_idea_brief", {}, "Selected concept brief added to Review.");
      default: return;
    }
    repaint();
  }

  return { enter, leave, render, input, change, submit, click, revokeReflection };
}
