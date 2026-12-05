const providers = ["Google Drive", "Notion", "Local folders", "Slack", "Gmail", "Meeting transcripts"];

export function createKnowledge({ esc, top, stamp, button, active, repaint, navigate, refresh }) {
  let selected = "all", path, list, answer, filters = providers;
  let query = "", error = "", status = "", pending = false, ticket = 0;
  const href = id => "#knowledge/" + encodeURIComponent(id);
  const source = id => answer.sources.find(row => row.id === id);
  const citation = (id, label) => button(label, "source", "linkbtn", `data-id="${esc(id)}"`);
  const dateFormat = new Intl.DateTimeFormat([], { month: "short", day: "numeric", year: "numeric" });
  const sourceDate = value => {
    if (!value || Number.isNaN(new Date(value).valueOf())) return "";
    return value.length === 10 ? value : dateFormat.format(new Date(value));
  };

  async function request(body, params) {
    const response = await fetch(params ? "/api/knowledge?" + new URLSearchParams(params) : "/api/action", body
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
      : { cache: "no-store" });
    const data = await response.json();
    if (!response.ok) throw Error(data.error || "Could not open Knowledge.");
    return data;
  }

  async function enter(next = selected, force = false) {
    if (path === next && !force) return;
    const reading = ++ticket;
    selected = path = next;
    list = answer = undefined;
    error = status = "";
    pending = false;
    try {
      const result = await request(null, next === "all" ? { query } : { id: next });
      if (reading !== ticket) return;
      if (next === "all") list = result;
      else {
        answer = result;
        filters = result.providers;
      }
    } catch (failure) {
      if (reading === ticket) error = failure.message;
    }
    if (active() && reading === ticket) repaint();
  }

  function questions() {
    return `<section class="panel knowledge-panel"><h2>Ask a question</h2>
      <form id="knowledge-question" class="settings-form">
        <label for="knowledge-query">Question</label>
        <input id="knowledge-query" name="question" required maxlength="400" placeholder="How do we onboard a contractor?"
          value="${esc(answer?.question)}">
        <details><summary>Search these sources</summary><fieldset><legend>Source types</legend>
          ${providers.map(provider => `<label class="check-row"><input type="checkbox" name="provider" value="${esc(provider)}"
            ${filters.includes(provider) ? "checked" : ""}> ${esc(provider)}</label>`).join("")}
        </fieldset></details>
        <button class="primary" type="submit">Search for an answer</button>
      </form></section>`;
  }

  function archive() {
    if (!list) return error ? "" : '<p role="status">Opening Knowledge…</p>';
    return `<section class="panel knowledge-panel"><h2>Saved questions</h2>
      <form class="search-bar" id="knowledge-search">
        <label class="visually-hidden" for="knowledge-archive-query">Find a saved question</label>
        <input id="knowledge-archive-query" name="query" type="search" maxlength="160" value="${esc(query)}" placeholder="Find a saved question">
        <button class="quiet" type="submit">Search</button>
      </form>
      ${list.records.length ? `<ul class="listbox">${list.records.map(row => `<li class="box-row"><a class="home-link" href="${href(row.id)}">
        ${esc(row.title)}</a><span class="meta"> · ${esc(stamp(row.updated))}</span></li>`).join("")}</ul>` : '<p class="sub">No saved questions found.</p>'}
      ${list.more ? '<p class="hint">Showing the 100 newest matches. Search by question to narrow the list.</p>' : ""}
      </section>`;
  }

  const kind = (clause) => clause.exception ? "Exception excerpt" : clause.governing ? "Governing policy" : clause.type;
  function excerpt(clause) {
    const note = source(clause.source);
    return `<li class="box-row">
      <p class="meta">${kind(clause)}</p><blockquote class="preserve">${esc(clause.text)}</blockquote>
      <p class="sub">${citation(note.id, note.title)} · ${esc(sourceDate(note.modified) || "Source date unknown")}</p></li>`;
  }

  function support(note) {
    const date = sourceDate(note.modified);
    const synced = note.observed ? stamp(note.observed) : "";
    return `<details class="box-row"><summary>${esc(note.title || note.source)} · ${esc(note.governing ? "Governing policy" : note.type)}</summary>
      <p class="meta">${esc(note.source)} · ${date ? "Source date " + esc(date) : "Source date unknown"}
      · ${synced ? "Synced " + esc(synced) : "Sync date unknown"}</p>
      ${note.availability === "unavailable" ? '<p class="sub">Source unavailable with the current connections.</p>'
        : `${note.availability === "updated" ? '<p class="hint">Newer copy available in Vault.</p>' : ""}
          ${note.content_available === false ? '<p class="hint">Source contents are unavailable.</p>' : ""}
          ${note.passages.map(passage => `<blockquote class="preserve">${esc(passage.text)}</blockquote>`).join("")}
          ${citation(note.id, "Open vault note")}`}</details>`;
  }

  function policy() {
    const readable = answer.sources.filter(note => note.type === "Document" && note.content_available && note.availability === "cached");
    if (!readable.length) return "";
    return `<details class="panel knowledge-panel"><summary>Identify governing policy</summary>
      <form id="knowledge-policy" class="settings-form">
        <p class="sub">Select the written records you recognize as the governing policy for this question.</p>
        ${readable.map(note => `<label class="check-row"><input type="checkbox" name="policy" value="${esc(note.id)}"
          ${note.governing ? "checked" : ""}> ${esc(note.title)}</label>`).join("")}
        <button class="quiet" type="submit">Save policy selection</button></form></details>`;
  }

  function response() {
    if (!answer) return error ? "" : '<p role="status">Opening saved answer…</p>';
    return `<section class="panel knowledge-panel"><h2>Answer</h2>
      <p class="sub">${esc(answer.question)}</p>
      ${answer.gaps.length ? `<ul class="listbox">${answer.gaps.map(gap => `<li class="box-row">${esc(gap)}</li>`).join("")}</ul>` : ""}
      ${answer.clauses.length ? `<ul class="listbox">${answer.clauses.map(excerpt).join("")}</ul>` : ""}
      ${answer.conflicts.length ? `<h3>Possible conflicts</h3>${answer.conflicts.map(pair => `<ul class="listbox">
        ${[pair.first, pair.second].map(item => `<li class="box-row"><blockquote class="preserve">${esc(item.text)}</blockquote>
          ${citation(item.source, source(item.source).title)}</li>`).join("")}</ul>`).join("")}` : ""}
      ${answer.can_draft ? '<button class="quiet" type="button" data-knowledge-action="draft_handbook">Prepare handbook draft</button>' : ""}
    </section>${policy()}
      <section class="panel knowledge-panel"><h2>Evidence found</h2>
        ${answer.sources.length ? answer.sources.map(support).join("") : '<p class="sub">No matching records in the selected sources.</p>'}
      </section>`;
  }

  function coverage(items) {
    return items ? `<details class="panel knowledge-panel"><summary>Source coverage</summary><ul class="listbox">
      ${items.map(item => `<li class="box-row"><strong>${esc(item.name)}</strong>
        <p class="sub">${esc(item.status)} · ${item.count} cached · ${item.last_sync ? "Synced " + esc(stamp(item.last_sync)) : "Never synced"}</p></li>`).join("")}
      </ul><a class="home-link" href="#connections">Open Connections</a></details>` : "";
  }

  function render() {
    return top("Knowledge", "Check internal guidance against the documents and conversations in your vault.")
      + `${path === "all" ? "" : '<a class="action quiet" href="#knowledge/all">Saved questions</a>'}
        <p id="knowledge-status" role="status">${esc(status)}</p><p id="knowledge-error" class="request-error" role="alert">${esc(error)}</p>
        ${questions()}${path === "all" ? archive() : response()}${coverage(answer?.coverage || list?.coverage)}`;
  }

  function announce(id, message) {
    if (active()) document.getElementById(id)?.replaceChildren(message);
  }

  async function mutate(action, args = {}) {
    if (pending) return;
    const requestTicket = ticket;
    pending = true;
    announce("knowledge-error", "");
    announce("knowledge-status", action === "ask_knowledge" ? "Searching the local vault…" : "Working…");
    try {
      const data = await request({ action, id: answer?.id, revision: answer?.revision, ...args });
      if (!active() || requestTicket !== ticket) return;
      if (action === "draft_handbook") {
        refresh();
        status = "Handbook draft added to the Review queue.";
        announce("knowledge-status", status);
      } else if (data.id !== path) {
        navigate(href(data.id));
      } else {
        await enter(data.id, true);
        if (active() && path === data.id) {
          status = action === "ask_knowledge" ? "Answer refreshed." : "Policy selection saved.";
          announce("knowledge-status", status);
        }
      }
    } catch (failure) {
      if (active() && requestTicket === ticket) {
        announce("knowledge-status", "");
        announce("knowledge-error", failure.message);
      }
    } finally {
      if (requestTicket === ticket) pending = false;
    }
  }

  function submit(event) {
    const form = event.target;
    if (!["knowledge-question", "knowledge-policy", "knowledge-search"].includes(form.id)) return false;
    event.preventDefault();
    const values = new FormData(form);
    if (form.id === "knowledge-question") {
      filters = values.getAll("provider");
      void mutate("ask_knowledge", { question: values.get("question"), providers: filters });
    } else if (form.id === "knowledge-policy") {
      void mutate("designate_knowledge_policy", { governing: values.getAll("policy") });
    } else {
      query = values.get("query");
      void enter("all", true);
    }
    return true;
  }

  return { enter, render, submit, draft: () => mutate("draft_handbook") };
}
