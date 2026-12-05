const fields = {
  vendor: "Vendor", date: "Receipt date", currency: "Currency", amount: "Total amount",
  tax: "Tax", purpose: "Expense purpose",
};

export function createPaperwork({ esc, top, stamp, active, repaint, navigate }) {
  let path, packet, draft, error = "", notice = "", query = "", pending = false, sequence = 0;
  let dirty = false;
  const href = (id, revision) => "#paperwork/" + id + (revision ? "/" + revision : "");
  const $ = id => document.getElementById(id);
  const historical = () => packet?.versions && packet.revision !== packet.versions[0].revision;

  async function fetchJSON(url, options) {
    const response = await fetch(url, options);
    const result = await response.json();
    if (!response.ok) throw Error(result.error || "Could not open the reimbursement packet.");
    return result;
  }

  async function enter(next = "all", force = false) {
    if (path === next && !force) return;
    const ticket = ++sequence;
    path = next;
    packet = draft = undefined;
    pending = dirty = false;
    notice = error = "";
    if (path === "new") {
      draft = { title: "", template: "reimbursement-v1", claimant: "", lines: [], mixed_reviewed: false };
      return;
    }
    const [id, revision] = path.split("/");
    const params = path === "all" ? { query } : revision ? { id, revision } : { id };
    try {
      const result = await fetchJSON("/api/paperwork?" + new URLSearchParams(params), { cache: "no-store" });
      if (ticket !== sequence) return;
      packet = result;
      if (id !== "all") draft = {
        title: result.title, template: result.template, claimant: result.claimant,
        mixed_reviewed: result.mixed_reviewed,
        lines: result.lines.map(row => ({
          id: row.id, included: row.included, keep_duplicate: row.keep_duplicate,
          fields: Object.fromEntries(Object.entries(row.fields).map(([key, field]) => [key, field.value])),
        })),
      };
    } catch (failure) {
      if (ticket === sequence) error = failure.message;
    }
    if (active() && ticket === sequence) repaint();
  }

  function listing() {
    return `<section class="panel paperwork-panel"><h2>Saved packets</h2>
      <a href="#paperwork/new" class="action primary">New reimbursement packet</a>
      <form id="paperwork-search" class="settings-form">
        <label for="paperwork-query">Find a packet by name</label>
        <input id="paperwork-query" name="query" type="search" maxlength="160" value="${esc(query)}">
        <button class="secondary" type="submit">Find packets</button>
      </form>
      ${packet.records.map(row => `<article class="box-row"><h3><a href="${href(row.id)}">${esc(row.title)}</a></h3>
        <p class="meta">Saved ${esc(stamp(row.updated))}</p></article>`).join("") || '<p class="hint">No saved packets match.</p>'}
      ${packet.more ? '<p class="hint">Use a packet name to narrow these results.</p>' : ""}
    </section>`;
  }

  function exportURL(attachment) {
    const params = { id: packet.id, revision: packet.revision };
    if (attachment) params.attachment = attachment;
    return "/api/paperwork-export?" + new URLSearchParams(params);
  }

  function citation(field) {
    if (field.origin === "user") return '<p class="meta">User entry</p>';
    if (field.origin === "receipt") return '<p class="meta">Proposed from this receipt</p>';
    return field.candidates.length ? '<p class="hint">Competing receipt values. Choose the correct value.</p>'
      : '<p class="meta">Value unresolved</p>';
  }

  function evidence(row) {
    return `<div class="paperwork-evidence">
      <p><a class="action quiet small" download href="${esc(exportURL(row.id))}">Download original receipt</a></p>
      ${row.extraction_issue ? `<p class="hint">${esc(row.extraction_issue)}</p>` : ""}
      ${Object.entries(row.fields).filter(([, field]) => field.candidates.length).map(([key, field]) => `<div class="box-row">
        <p><strong>${esc(fields[key])}</strong>${field.origin === "user" ? " · Earlier receipt reading" : ""}</p>
        ${field.candidates.map(item => `<blockquote>${esc(item.excerpt)}</blockquote>
          <p class="meta">${esc(item.location)}</p>`).join("")}
      </div>`).join("")}
      ${row.extracted ? `<details><summary>Extracted receipt text</summary><p class="preserve">${esc(row.extracted)}</p></details>` : ""}
    </div>`;
  }

  function receipts() {
    if (!packet?.lines.length) return "";
    return `<section class="paperwork-panel"><h2>Expenses and receipts</h2>
      ${packet.lines.map((row, index) => {
        const status = packet.checks.expenses[index];
        const editing = draft.lines[index];
        return `<article class="panel paperwork-panel">
          <h3>${esc(row.name)}</h3>
          <p class="meta">${status.counted ? "Included in saved currency total" : "Excluded from saved currency totals"}</p>
          ${status.duplicate ? `<p class="hint">Potential duplicate of ${esc(packet.lines.find(item => item.id === status.duplicate)?.name)}.</p>` : ""}
          <div class="paperwork-receipt">
            <fieldset class="settings-form" ${historical() ? "disabled" : ""}>
              <legend>Expense fields</legend>
              ${Object.entries(fields).map(([key, label]) => `<label for="expense-${index}-${key}">${label}${key === "tax" ? " (optional)" : ""}</label>
                <input id="expense-${index}-${key}" data-paperwork-row="${index}" data-paperwork-field="${key}"
                  value="${esc(editing.fields[key])}" ${key === "date" ? 'type="date"' : key === "tax" || key === "amount" ? 'inputmode="decimal"' : 'type="text"'}
                  maxlength="${key === "currency" ? 3 : 400}">${citation(row.fields[key])}`).join("")}
              <label class="check-row"><input type="checkbox" data-paperwork-row="${index}" data-paperwork-field="included"
                ${editing.included ? "checked" : ""}> Include this expense</label>
              ${status.duplicate ? `<label class="check-row"><input type="checkbox" data-paperwork-row="${index}" data-paperwork-field="keep_duplicate"
                ${editing.keep_duplicate ? "checked" : ""}> Keep both verified receipts</label>` : ""}
              ${historical() ? "" : `<button type="button" class="small quiet" data-paperwork-action="remove"
                data-id="${esc(row.id)}" aria-label="Remove attachment ${index + 1}">Remove attachment</button>`}
            </fieldset>
            ${evidence(row)}
          </div>
        </article>`;
      }).join("")}
    </section>`;
  }

  function checks() {
    if (!packet) return "";
    const values = Object.entries(packet.checks.totals);
    return `<section class="panel paperwork-panel"><h2>Checked totals</h2>
      <p>${esc(packet.checks.status)} · Revision ${packet.revision}</p>
      ${values.length ? `<ul>${values.map(([currency, value]) => `<li><strong>${esc(currency)} ${esc(value)}</strong></li>`).join("")}</ul>`
      : '<p class="hint">No currency total available.</p>'}
      ${packet.checks.blockers.length ? `<h3>Unresolved checks</h3><ul>
        ${packet.checks.blockers.map(blocker => `<li>${esc(blocker)}</li>`).join("")}</ul>` : ""}
      ${values.length > 1 && !historical() ? `<label class="check-row">
        <input type="checkbox" id="paperwork-mixed" ${draft.mixed_reviewed ? "checked" : ""}>
        I reviewed the separate currency totals</label>` : ""}
      <p id="paperwork-export-hint" class="hint" ${dirty ? "" : "hidden"}>Save changes to update this packet and its totals.</p>
      <a class="action secondary" download href="${esc(exportURL())}">${packet.checks.status === "Reviewed packet" ? "Download reviewed ZIP" : "Download draft ZIP"}</a>
    </section>`;
  }

  function editor() {
    return `${packet ? `<form class="settings-form paperwork-panel">
      <label for="paperwork-history">Saved packet revision</label>
      <select id="paperwork-history">${packet.versions.map(item =>
        `<option value="${item.revision}" ${item.revision === packet.revision ? "selected" : ""}>Revision ${item.revision}</option>`).join("")}</select>
      </form><p class="meta">Saved ${esc(stamp(packet.saved))}</p>` : ""}
      ${historical() ? '<p class="hint">This saved revision is read-only. Open the latest revision to make changes.</p>' : ""}
      <form id="paperwork-edit">
        <section class="panel paperwork-panel"><h2>Reimbursement template</h2>
          <fieldset class="settings-form" ${historical() ? "disabled" : ""}>
            <legend>Packet details</legend>
            <label for="paperwork-template">Template</label>
            <select id="paperwork-template"><option value="reimbursement-v1">Reimbursement v1</option></select>
            <label for="paperwork-title">Packet name</label>
            <input id="paperwork-title" maxlength="160" value="${esc(draft.title)}" required>
            <label for="paperwork-claimant">Claimant</label>
            <input id="paperwork-claimant" maxlength="160" value="${esc(draft.claimant)}">
            ${draft.claimant ? '<p class="meta">User entry</p>' : ""}
          </fieldset>
          <p class="sub">Required fields are claimant and each included expense’s vendor, date, currency, total, and purpose.</p>
        </section>
        ${receipts()}${checks()}
        ${historical() ? "" : `<p class="wrap">
          <button class="primary" type="submit" value="save_paperwork">Save draft</button>
          ${packet ? '<button class="secondary" type="submit" value="review_paperwork">Mark packet reviewed</button>' : ""}
        </p>`}
      </form>
      ${packet && !historical() ? `<section class="panel paperwork-panel"><h2>Add receipts</h2>
        <form id="paperwork-upload" class="settings-form">
          <label for="paperwork-files">Receipt files</label>
          <input id="paperwork-files" type="file" multiple required>
          <p class="sub">Field proposals use UTF-8 text or the first 12 pages of a PDF. Other formats stay attached for manual entry.</p>
          <button class="secondary" type="submit">Attach receipts</button>
        </form>
      </section>` : ""}`;
  }

  function render() {
    return top(packet?.title || "Paperwork", "Prepare a reimbursement packet with receipt evidence and checked currency totals.")
      + `${path !== "all" ? '<p><a href="#paperwork">All packets</a></p>' : ""}
      <p id="paperwork-notice" role="status">${esc(notice)}</p>
      <p id="paperwork-error" class="request-error" role="alert">${esc(error)}</p>
      ${draft ? editor() : packet ? listing() : error ? "" : '<p>Loading packets…</p>'}`;
  }

  const announce = (id, text) => $(id)?.replaceChildren(text);

  async function run(work, message) {
    if (pending) return;
    const ticket = sequence;
    pending = true;
    announce("paperwork-notice", "Working…");
    announce("paperwork-error", "");
    try {
      const updated = await work();
      if (!active() || ticket !== sequence) return;
      if (path === "new") navigate(href(updated.id));
      else {
        await enter(updated.id, true);
        if (!active() || path !== updated.id) return;
        notice = message;
        announce("paperwork-notice", notice);
      }
    } catch (failure) {
      if (active() && ticket === sequence) {
        error = failure.message;
        announce("paperwork-notice", "");
        announce("paperwork-error", error);
      }
    } finally {
      if (ticket === sequence) pending = false;
    }
  }

  function mutate(action, extra = {}) {
    const args = { action, id: packet?.id, revision: packet?.revision, data: draft, ...extra };
    const message = action === "review_paperwork" ? "Packet marked reviewed." : "Draft saved.";
    return run(() => fetchJSON("/api/action", {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(args),
    }), message);
  }

  async function upload(files) {
    if (dirty) {
      announce("paperwork-error", "Save draft changes before adding receipts.");
      return;
    }
    const id = packet.id;
    let revision = packet.revision;
    return run(async () => {
      for (const file of files) {
        const query = new URLSearchParams({ id, revision, name: file.name });
        try {
          const result = await fetchJSON("/api/paperwork-attachment?" + query, {
            method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file,
          });
          revision = result.revision;
        } catch (failure) {
          if (active() && packet?.id === id && revision !== packet.revision) {
            await enter(id, true);
            error = failure.message;
            announce("paperwork-error", error);
            return;
          }
          throw failure;
        }
      }
      return { id };
    }, files.length === 1 ? "Receipt attached." : `${files.length} receipts attached.`);
  }

  function submit(event) {
    const form = event.target;
    if (!["paperwork-search", "paperwork-edit", "paperwork-upload"].includes(form.id)) return false;
    event.preventDefault();
    if (form.id === "paperwork-search") {
      query = new FormData(form).get("query");
      void enter("all", true);
    } else if (form.id === "paperwork-edit") void mutate(event.submitter?.value || "save_paperwork");
    else void upload([...$("paperwork-files").files]);
    return true;
  }

  function editInput(element) {
    if (element.id === "paperwork-title") draft.title = element.value;
    else if (element.id === "paperwork-claimant") draft.claimant = element.value;
    else if (element.id === "paperwork-mixed") draft.mixed_reviewed = element.checked;
    else if (element.dataset.paperworkRow !== undefined) {
      const row = draft.lines[Number(element.dataset.paperworkRow)];
      const key = element.dataset.paperworkField;
      if (Object.hasOwn(fields, key)) row.fields[key] = element.value;
      else row[key] = element.checked;
      if (key === "currency") {
        draft.mixed_reviewed = false;
        if ($("paperwork-mixed")) $("paperwork-mixed").checked = false;
      }
    } else return;
    dirty = true;
    if ($("paperwork-export-hint")) $("paperwork-export-hint").hidden = false;
  }

  function click(button) {
    if (dirty) announce("paperwork-error", "Save draft changes before removing an attachment.");
    else void mutate("remove_paperwork_attachment", { attachment: button.dataset.id });
  }

  function change(element) {
    if (element.id !== "paperwork-history") return;
    const revision = Number(element.value);
    navigate(href(packet.id, revision === packet.versions[0].revision ? "" : revision));
  }

  return { render, enter, submit, input: editInput, change, click };
}
