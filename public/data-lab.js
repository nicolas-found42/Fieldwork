const fileLimit = 128000;
const operations = { select: "Select columns", count: "Count by group", sum: "Sum by group", reconcile: "Reconcile two files" };
const delimiters = { ",": "Comma", ";": "Semicolon", "\t": "Tab" };

export function createDataLab({ esc, top, stamp, navigate, repaint, active }) {
  const empty = () => ({ title: "", sources: [null, null], settings: { operation: "select" } });
  let path, entry, result, index, tables = [];
  let selected = "all";
  let draft = empty();
  let command = "", query = "", error = "", status = "";
  let limit = 25;
  let sequence = 0, busy = false;
  const fileReads = [0, 0];
  const url = id => "#data-lab/" + id;

  async function request(body, params) {
    const target = "/api/data-lab" + (params ? "?" + new URLSearchParams(params) : "");
    const response = await fetch(target, body ? {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    } : { cache: "no-store" });
    const value = await response.json();
    if (!response.ok) throw Error(value.error || "Could not open the analysis.");
    return value;
  }

  function receive(value) {
    result = entry = value;
    tables = value.tables;
    draft = { ...value.entry, sources: [value.entry.sources[0], value.entry.sources[1] || null] };
  }

  async function enter(next = selected, reload = false) {
    if (path === next && !reload) return;
    const reading = ++sequence;
    path = next;
    selected = next;
    entry = result = index = undefined;
    draft = empty();
    tables = [];
    command = error = status = "";
    limit = 25;
    busy = false;
    if (next === "new") return;
    try {
      const value = await request(null, next === "all" ? { query } : { id: next });
      if (reading !== sequence) return;
      if (next === "all") index = value;
      else receive(value);
    } catch (failure) {
      if (reading === sequence) error = failure.message;
    }
    if (active() && reading === sequence) repaint();
  }

  function field(label, name, value, options, multiple = false) {
    const chosen = multiple ? value || [] : [value];
    return `<label for="lab-${name}">${label}</label>
      <select id="lab-${name}" name="${name}" ${multiple ? 'multiple size="5"' : ""}>
      ${Object.entries(options).map(([key, text]) => `<option value="${esc(key)}"${chosen.includes(key) ? " selected" : ""}>${esc(text)}</option>`).join("")}</select>`;
  }

  const columnOptions = (table) => Object.fromEntries((table?.columns || []).map(key => [key, key]));
  const textField = (label, name, value, maximum, required = false) =>
    `<label for="lab-${name}">${label}</label><input id="lab-${name}" name="${name}" value="${esc(value)}" maxlength="${maximum}"${required ? " required" : ""}>`;

  function inputPane(i) {
    const file = draft.sources[i];
    return `<fieldset><legend>${i ? "Second CSV (optional)" : "First CSV"}</legend>
      <label for="lab-file-${i}">${file ? "Replace file" : "Choose a file"}</label>
      <input id="lab-file-${i}" type="file" data-lab-file="${i}" accept=".csv,.tsv,text/csv,text/tab-separated-values">
      ${file ? `<p class="sub">${esc(file.name)}</p>` : ""}
      ${i && file ? '<button type="button" class="quiet small" data-lab-action="remove-second">Remove second CSV</button>' : ""}
      ${field("Delimiter", "delimiter-" + i, file?.delimiter || ",", delimiters)}
      <label class="check-row"><input type="checkbox" name="header-${i}"${file?.header ?? true ? " checked" : ""}> First row contains column names</label>
    </fieldset>`;
  }

  function sourcePreview(table, i) {
    const file = draft.sources[i];
    const checked = file?.header ? "First row used as headers" : "Generated column names";
    return `<section class="panel lab-result"><h2>${esc(table.name)}</h2>
      <p class="sub">${esc(delimiters[file?.delimiter])} · ${checked} · ${table.rows.length} data rows</p>
      ${tableView(["Line", ...table.columns], table.rows.slice(0, 12).map(row => [
        String(row.line), ...table.columns.map((_, column) => row.values[column] ?? ""),
      ]), "Input preview")}
      ${table.rows.length > 12 ? '<p class="hint">Showing the first 12 rows. Result rows link to their contributing input lines.</p>' : ""}
      ${issues(table.issues, "Import findings")}
    </section>`;
  }

  function settings() {
    const plan = draft.settings;
    const first = columnOptions(tables[0]);
    const second = columnOptions(tables[1]);
    const select = (label, name, options = first) => field(label, name, plan[name], options);
    const byGroup = plan.operation === "count" || plan.operation === "sum";
    return `<h3>Transform</h3>
      ${textField("Describe an operation", "command", command, 400)}
      <p class="hint">Try “sum Amount by Vendor” or “reconcile ID with ID”.</p>
      <button type="submit" name="action" value="command" class="quiet">Apply request</button>
      ${field("Operation", "operation", plan.operation, operations)}
      ${plan.operation === "select" ? field("Output columns", "columns", plan.columns || Object.keys(first), first, true) : ""}
      ${byGroup ? select("Group by", "group") : ""}
      ${plan.operation === "sum" ? select("Measure (decimal)", "measure") + textField("Units", "units", plan.units, 40) : ""}
      ${plan.operation === "reconcile" ? select("First input key", "left_key") + select("Second input key", "right_key", second) : ""}
      ${field("Filter first input by column", "filter_column", plan.filter_column || "", { "": "No filter", ...first })}
      ${plan.filter_column ? textField("Exact value", "filter_value", plan.filter_value, 500) : ""}
      <p class="hint">Columns are read as text. A sum parses its selected measure as a decimal.</p>
      <div class="wrap actions"><button type="submit" name="action" value="run" class="primary">Run analysis</button></div>`;
  }

  function issues(rows, label) {
    return rows.length ? `<details><summary>${label} · ${rows.length}</summary>
      <ul class="listbox">${rows.slice(0, limit).map(row =>
        `<li class="box-row">Line ${row.line} · ${esc(row.message)}</li>`).join("")}</ul>
      ${rows.length > limit ? '<button type="button" class="small quiet" data-lab-action="more">Show more</button>' : ""}</details>` : "";
  }

  function tableView(columns, rows, label, lineage = null) {
    if (!rows.length) return '<p class="sub">No matching rows.</p>';
    return `<div class="lab-table-scroll" role="region" aria-label="${esc(label)}" tabindex="0">
      <table class="table lab-table"><thead><tr>${columns.map(name => `<th scope="col">${esc(name)}</th>`).join("")}
      ${lineage ? '<th scope="col">Source rows</th>' : ""}</tr></thead>
      <tbody>${rows.map((values, i) => `<tr>${values.map(value => `<td>${esc(value)}</td>`).join("")}
        ${lineage ? `<td>${lineage[i]}</td>` : ""}</tr>`).join("")}</tbody></table></div>`;
  }

  function planText(plan) {
    const filter = plan.filter_column ? ` · Filter ${plan.filter_column} = ${JSON.stringify(plan.filter_value)}` : " · No filter";
    const grouping = plan.operation === "reconcile" ? ` · ${plan.left_key} ↔ ${plan.right_key}`
      : plan.group ? ` · By ${plan.group}` : "";
    return operations[plan.operation] + grouping + filter;
  }

  function chart(analysis) {
    if (!["count", "sum"].includes(analysis.entry.settings.operation) || !analysis.rows.length) return "";
    const visible = analysis.rows.slice(0, 20);
    const values = visible.map(row => Number(row.values[1]));
    const low = Math.min(0, ...values), high = Math.max(0, ...values) || 1;
    return `<figure class="lab-chart"><figcaption><strong>${esc(analysis.columns[1])}</strong>
      <p class="sub">${esc(planText(analysis.entry.settings))}</p></figcaption>
      ${visible.map((row, index) => `<div class="lab-bar"><strong>${esc(row.values[0])}</strong>
        <meter min="${low}" max="${high}" value="${values[index]}" aria-label="${esc(row.values[0])}"></meter>
        <span>${esc(row.values[1])}</span></div>`).join("")}
      ${analysis.rows.length > visible.length ? '<p class="hint">Showing the first 20 groups.</p>' : ""}</figure>`;
  }

  function resultSection() {
    if (!result) return "";
    const indices = result.tables.map(table => new Map(table.rows.map(row => [row.line, row.values])));
    const output = result.rows.slice(0, limit);
    const lineage = output.map(row => {
      const sections = [row.left || [], row.right || []];
      const count = sections.flat().length;
      return `<details><summary>${count} ${count === 1 ? "line" : "lines"}</summary>
        ${sections.map((lines, i) => lines.length ? `<p><strong>${esc(result.tables[i].name)}</strong></p><ul>
          ${lines.map(line => `<li>Line ${line} · ${esc(indices[i].get(line).join(" · "))}</li>`).join("")}</ul>` : "").join("")}
        </details>`;
    });
    const downloads = entry === result ? ["csv", "json"].map(format => `<a class="action quiet"
      href="/api/data-lab-export?${esc(new URLSearchParams({ id: entry.id, revision: entry.revision, format }).toString())}">
        ${format === "csv" ? "Download CSV" : "Download transformation record"}</a>`).join("") : "";
    return `<section class="panel lab-result"><h2>Result</h2>
      <p>${esc(planText(result.entry.settings))}</p>
      <p class="sub">${result.rows.length} result rows · ${result.filtered_out} input rows excluded by filter</p>
      ${tableView(result.columns, output.map(row => row.values), "Analysis result", lineage)}
      ${result.rows.length > output.length ? '<button type="button" class="small quiet" data-lab-action="more">Show more rows</button>' : ""}
      ${issues(result.issues, "Transformation findings")}
      ${chart(result)}
      <div class="wrap actions">${downloads || '<button type="button" class="primary" data-lab-action="save">Save analysis</button>'}</div>
      ${downloads ? '<p class="hint">CSV preserves numeric results. Formula-like text is exported as text. The transformation record contains the original values and input rows.</p>' : ""}
    </section>`;
  }

  function listView() {
    if (!index) return error ? "" : '<p role="status">Opening Data Lab…</p>';
    return `<form id="lab-search" class="search-bar">
      <label class="visually-hidden" for="lab-query">Find an analysis</label>
      <input id="lab-query" name="query" type="search" maxlength="160" placeholder="Find an analysis" value="${esc(query)}">
      <button type="submit" class="quiet">Search</button></form>
      ${index.records.length ? `<ul class="listbox">${index.records.map(row =>
        `<li class="box-row"><a class="home-link" href="${url(row.id)}">${esc(row.title)}</a>
        <span class="meta"> · ${esc(stamp(row.updated))}</span></li>`).join("")}</ul>` : '<p class="sub">No saved analyses found.</p>'}
      ${index.more ? '<p class="hint">Showing the 100 newest matches. Search by title to narrow this list.</p>' : ""}`;
  }

  function render() {
    return top("Data Lab", "Inspect and compare CSV files using repeatable calculations.")
      + `<div class="wrap actions">${path === "all"
        ? '<a href="#data-lab/new" class="action primary">New analysis</a>'
        : '<a href="#data-lab/all" class="action quiet">All analyses</a>'}
      </div><p id="lab-status" role="status">${esc(status)}</p>
      <p id="lab-error" class="request-error" role="alert">${esc(error)}</p>
      ${path === "all" ? listView() : (path !== "new" && !entry)
        ? (error ? "" : '<p role="status">Opening analysis…</p>')
        : `<section class="panel lab-result">
          <h2>${entry ? esc(entry.entry.title) : "New analysis"}</h2>
          <form id="lab-editor" class="settings-form">${textField("Analysis name", "title", draft.title, 160, true)}
            <h3>Inputs</h3>${inputPane(0) + inputPane(1)}
            <button type="submit" name="action" value="preview" formnovalidate class="quiet">Read inputs</button>
            ${tables.length ? settings() : ""}</form></section>
          ${tables.map(sourcePreview).join("")}
          ${resultSection()}`}`;
  }

  function capture(form) {
    const values = new FormData(form);
    const raw = Object.fromEntries(values);
    command = raw.command || "";
    const keys = ["operation", "group", "measure", "units", "left_key", "right_key", "filter_column", "filter_value"];
    const controls = Object.fromEntries(keys.filter(key => values.has(key)).map(key => [key, raw[key]]));
    draft = {
      title: raw.title,
      sources: draft.sources.map((source, i) => source && ({
        ...source, delimiter: raw["delimiter-" + i], header: raw["header-" + i] === "on",
      })),
      settings: {
        ...draft.settings,
        ...controls,
        ...(values.has("columns") ? { columns: values.getAll("columns") } : {}),
      },
    };
    return { ...draft, sources: draft.sources.filter(Boolean) };
  }

  function announce(name, message) {
    if (active()) document.getElementById(name)?.replaceChildren(message);
  }

  async function perform(action, data) {
    if (busy) return;
    const current = sequence;
    busy = true;
    error = "";
    announce("lab-error", "");
    announce("lab-status", action === "save" ? "Saving…" : "Reading CSV…");
    try {
      const reply = await request({ action, data, id: entry?.id, revision: entry?.revision });
      if (current !== sequence || !active()) return;
      if (action === "preview") {
        tables = reply.tables;
        result = undefined;
        status = "Inputs are ready to transform.";
      } else if (action === "save") {
        if (path === "new") return navigate(url(reply.id));
        receive(reply);
        status = "Analysis saved.";
      } else {
        result = reply;
        tables = reply.tables;
        draft.settings = reply.entry.settings;
        status = "Analysis calculated.";
      }
      repaint();
    } catch (failure) {
      if (active() && current === sequence) {
        status = result ? "Showing the last successful result." : "";
        error = failure.message;
        announce("lab-status", status);
        announce("lab-error", error);
      }
    } finally {
      if (current === sequence) busy = false;
    }
  }

  async function change(event) {
    const target = event.target;
    if (target.form?.id !== "lab-editor") return;
    const values = capture(target.form);
    if (target.matches("[data-lab-file]")) {
      const file = target.files[0];
      if (!file) return;
      const current = sequence;
      const i = Number(target.dataset.labFile);
      const reading = ++fileReads[i];
      const input = new FormData(target.form);
      try {
        if (file.size > fileLimit) throw Error("The CSV exceeds the 128,000-byte import limit.");
        const decoder = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true });
        const text = decoder.decode(await file.arrayBuffer());
        if (current !== sequence || reading !== fileReads[i] || !active()) return;
        draft.sources[i] = { name: file.name, text, delimiter: input.get("delimiter-" + i), header: input.has("header-" + i) };
        tables = [];
        result = undefined;
        announce("lab-error", "");
        error = "";
        repaint();
      } catch (failure) {
        if (active() && current === sequence && reading === fileReads[i]) {
          error = failure instanceof TypeError ? "The CSV must be encoded as UTF-8." : failure.message;
          announce("lab-error", error);
        }
      }
    } else if (["operation", "filter_column"].includes(target.name)) {
      draft.settings = values.settings;
      repaint();
    }
  }

  function submit(event) {
    const form = event.target;
    if (form.id === "lab-search") {
      event.preventDefault();
      query = new FormData(form).get("query");
      void enter("all", true);
      return true;
    }
    if (form.id !== "lab-editor") return false;
    event.preventDefault();
    const action = event.submitter?.value || "run";
    let data = capture(form);
    if (!draft.sources[0]) {
      error = "Choose a file for the first CSV input.";
      announce("lab-error", error);
      return true;
    }
    if (action === "command") data = { ...data, command };
    void perform(action === "preview" ? "preview" : "run", data);
    return true;
  }

  function click(action) {
    if (action === "save" && result) void perform("save", result.entry);
    if (action === "remove-second") {
      fileReads[1] += 1;
      draft.sources[1] = null;
      tables = [];
      result = undefined;
      repaint();
    }
    if (action === "more") {
      limit += 25;
      repaint();
    }
  }

  return { enter, render, change, submit, click };
}
