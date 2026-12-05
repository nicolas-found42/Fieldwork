const planText = {
  hypothesis: ["Hypothesis", 2000],
  method: ["Method", 2000],
  baseline_strategy: ["Baseline strategy", 1600],
  planned_observations: ["Planned observations", 1600],
};
const outcomes = { met: "Met", "not met": "Not met", inconclusive: "Inconclusive" };
const groups = { baseline: "Baseline", intervention: "Intervention" };

export function createExperiments({ esc, top, stamp, button, records, active, repaint, navigate }) {
  let selected = "all", view, list, record, edit, query = "";
  let ticket = 0, pending = false, error = "", status = "";
  const url = (id, revision) => "#experiments/" + id + (revision ? "/" + revision : "");
  const historical = () => view?.includes("/") && record?.revision !== record?.versions[0]?.revision;

  async function request(body, params) {
    const response = await fetch(params ? "/api/experiments?" + new URLSearchParams(params) : "/api/action", body
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
      : { cache: "no-store" });
    const result = await response.json();
    if (!response.ok) throw Error(result.error || "Could not open Experiments.");
    return result;
  }

  async function enter(next = selected, force = false) {
    if (next === view && !force) return;
    const reading = ++ticket;
    selected = view = next;
    list = record = edit = undefined;
    pending = false;
    status = error = "";
    if (next === "new") return;
    try {
      const [id, revision] = next.split("/");
      const params = next === "all" ? { query } : revision ? { id, revision } : { id };
      const result = await request(null, params);
      if (reading !== ticket) return;
      if (next === "all") list = result;
      else record = result;
    } catch (failure) {
      if (reading === ticket) error = failure.message;
    }
    if (active() && reading === ticket) repaint();
  }

  function input(id, label, value, attrs) {
    return `<label for="experiment-${id}">${label}</label>
      <input id="experiment-${id}" name="${id}" value="${esc(value)}" ${attrs}>`;
  }

  function area(id, label, value, limit) {
    return `<label for="experiment-${id}">${label}</label>
      <textarea id="experiment-${id}" name="${id}" maxlength="${limit}" rows="3"
        placeholder="Unspecified">${esc(value)}</textarea>`;
  }

  function select(id, label, value, options) {
    return `<label for="experiment-${id}">${label}</label><select id="experiment-${id}" name="${id}">
      ${options.map(([key, label]) => `<option value="${esc(key)}"${String(value ?? "") === String(key) ? " selected" : ""}>${esc(label)}</option>`).join("")}</select>`;
  }

  function options(identity, search = "") {
    const match = search.trim().toLocaleLowerCase();
    const available = records().filter(note => ["human", "provider"].includes(note.authority)
      && note.folder !== "outputs" && note.folder !== "sessions");
    const found = available.filter(note => `${note.title} ${note.source}`.toLocaleLowerCase().includes(match)).slice(0, 80);
    const selected = available.find(note => note.id === identity);
    if (selected && !found.includes(selected)) found.unshift(selected);
    return [["", "No source selected"], ...(identity && !selected ? [[identity, "Previously selected source · unavailable"]] : []),
      ...found.map(row => [row.id, `${row.title} · ${row.source}`])];
  }

  function chooser(id, title, source) {
    return `<label for="experiment-filter-${id}">Filter ${title.toLowerCase()}</label>
      <input type="search" id="experiment-filter-${id}" data-experiment-filter="${id}" placeholder="Title or connector">
      ${select(id, title, source?.id, options(source?.id))}`;
  }

  function evidence(note, label) {
    if (!note) return "";
    return `<details class="box-row"><summary>${esc(label)} · ${esc(note.title || note.source)}</summary>
      <p class="meta">${esc(note.source)} · ${note.observed ? "Synced " + esc(stamp(note.observed)) : "Sync date unknown"}
        · ${esc({ cached: "Cached snapshot", unavailable: "Source unavailable", updated: "Newer copy in Vault" }[note.availability])}</p>
      ${note.content_available === false ? '<p class="hint">Source contents are unavailable.</p>' : ""}
      ${note.coverage ? `<p class="hint">${esc(note.coverage)}</p>` : ""}
      ${note.body ? `<p class="preserve">${esc(note.body)}</p>` : ""}
      ${note.availability !== "unavailable" ? button("Open vault note", "source", "small quiet", `data-id="${esc(note.id)}"`) : ""}
      </details>`;
  }

  function planEditor() {
    const plan = record?.plans.at(-1).plan || {};
    return `<section class="panel experiment-panel"><h2>${record ? "Edit plan" : "New experiment"}</h2>
      <form id="experiment-plan" class="settings-form">
        ${input("title", "Experiment name", record?.title, "maxlength=160 required")}
        ${Object.entries(planText).map(([key, [label, max]]) => area(key, label, plan[key], max)).join("")}
        ${input("planned_start", "Planned start date", plan.planned_start, "type=date")}
        ${input("planned_end", "Planned end date", plan.planned_end, "type=date")}
        ${input("measure", "Measure", plan.measure, "maxlength=160")}
        ${input("units", "Units", plan.units, "maxlength=40")}
        ${select("direction", "Direction of improvement", plan.direction, [["", "Unspecified"], ["decrease", "Decrease"], ["increase", "Increase"]])}
        ${input("minimum_change", "Minimum change", plan.minimum_change, "inputmode=decimal maxlength=32")}
        ${input("baseline_count", "Required baseline observations", plan.baseline_count, "inputmode=numeric maxlength=3")}
        ${input("intervention_count", "Required intervention observations", plan.intervention_count, "inputmode=numeric maxlength=3")}
        ${chooser("plan_source", "Planning source", plan.source)}
        ${record ? '<label class="check-row"><input type="checkbox" name="refresh"> Capture the current planning source</label>' : ""}
        <button class="primary" type="submit">Save plan</button>
      </form></section>`;
  }

  function plans() {
    return `<section class="panel experiment-panel"><h2>Plan versions</h2>
      ${[...record.plans].reverse().map(version => `<details class="box-row"${version.version === record.assessment_plan ? " open" : ""}>
        <summary>Plan ${version.version} · ${esc(stamp(version.saved))}</summary>
        <p class="sub">${version.observations_on_file ? "Saved after observations had been recorded." : "Saved before any observation was recorded."}</p>
        <dl class="decision-fields">${Object.entries(planText).map(([key, [label]]) =>
          `<dt class="label">${label}</dt><dd class="preserve">${esc(version.plan[key] || "Unspecified")}</dd>`).join("")}</dl>
        <p class="sub">Measure · ${esc(version.plan.measure || "Unspecified")}${version.plan.units ? " (" + esc(version.plan.units) + ")" : ""}</p>
        <p class="sub">Criterion · ${esc(version.plan.direction && version.plan.minimum_change
          ? version.plan.direction + " by at least " + version.plan.minimum_change : "Unspecified")}</p>
        <p class="sub">Required observations · ${esc(version.plan.baseline_count || "Unspecified")} baseline
          · ${esc(version.plan.intervention_count || "Unspecified")} intervention</p>
        <p class="sub">Planned window · ${esc(version.plan.planned_start || "Unknown")} to ${esc(version.plan.planned_end || "Unknown")}</p>
        ${evidence(version.plan.source, "Planning source")}
      </details>`).join("")}</section>`;
  }

  function observationEditor() {
    const row = edit || {};
    return `<section class="panel experiment-panel"><h2>${edit ? "Edit observation" : "Add an observation"}</h2>
      <form id="experiment-observation" class="settings-form">
        ${select("group", "Group", row.group || "baseline", Object.entries(groups))}
        ${input("value", "Observed value", row.value, "inputmode=decimal maxlength=100")}
        ${input("observation_units", "Observation units", row.units, "maxlength=40")}
        ${input("date", "Observation date", row.date, "type=date")}
        ${area("notes", "Observation notes", row.notes, 1000)}
        ${chooser("observation_source", "Observation source", row.source)}
        <label class="check-row"><input type="checkbox" name="confirmed"${row.confirmed ? " checked" : ""}> Confirm this observation occurred</label>
        ${row.source ? '<label class="check-row"><input type="checkbox" name="refresh"> Capture the current observation source</label>' : ""}
        <div class="wrap actions"><button class="primary" type="submit">Save observation</button>
          ${edit ? '<button class="quiet" type="button" data-experiment-action="remove_experiment_observation">Remove observation</button>' : ""}</div>
      </form></section>`;
  }

  function observations() {
    const rows = record.observations;
    return `<section class="panel experiment-panel"><h2>Observations</h2>
      ${Object.entries(groups).map(([id, name]) => {
        const group = rows.filter(item => item.group === id);
        return `<section><h3>${name}</h3>${group.length ? `<ul class="listbox">
          ${group.map((row, index) => `<li class="box-row"><strong>${esc(row.value || "Value missing")}${row.units ? " " + esc(row.units) : ""}</strong>
            <p class="meta">${esc(row.date || "Date unknown")} · ${row.confirmed ? "Confirmed" : "Unconfirmed"}</p>
            ${row.notes ? `<p class="preserve">${esc(row.notes)}</p>` : ""}
            ${evidence(row.source, "Observation source")}
            ${historical() ? "" : `<button class="small quiet" type="button" data-experiment-action="edit" data-id="${esc(row.id)}"
              aria-label="Edit observation · ${name} ${index + 1}">Edit observation</button>`}</li>`).join("")}</ul>`
          : '<p class="sub">No observations recorded.</p>'}</section>`;
      }).join("")}</section>`;
  }

  function assessment() {
    const result = record.assessment;
    const download = record.reviewed ? "/api/experiment-export?" + new URLSearchParams({ id: record.id, revision: record.revision }) : "";
    function metric(value) {
      if (!value) return "Unavailable";
      return esc(value.display) + (result.units ? " " + esc(result.units) : "");
    }
    return `<section class="panel experiment-panel"><h2>Assessment</h2>
      <p><strong>${outcomes[result.outcome]}</strong> · Plan ${result.plan_version}</p>
      <p class="sub">${record.activity_confirmed ? "Activity confirmed by the user." : "Activity remains planned."}</p>
      ${result.observations_on_file ? '<p class="hint">This plan was saved after observations were recorded.</p>' : ""}
      <p>${esc(result.formula)}</p>
      <dl class="decision-fields">
        <dt class="label">Baseline mean · ${result.used.baseline.length} included</dt><dd>${metric(result.means.baseline)}</dd>
        <dt class="label">Intervention mean · ${result.used.intervention.length} included</dt><dd>${metric(result.means.intervention)}</dd>
        <dt class="label">Change</dt><dd>${metric(result.change)}</dd>
      </dl>
      ${result.limits.length ? `<ul class="listbox">${result.limits.map(limit => `<li class="box-row">${esc(limit)}</li>`).join("")}</ul>` : ""}
      ${result.excluded.length ? `<details><summary>Excluded observations · ${result.excluded.length}</summary>
        <ul class="listbox">${result.excluded.map(row => `<li class="box-row">${groups[row.group]} · ${esc(row.reason)}</li>`).join("")}</ul></details>` : ""}
      <p class="hint">This comparison describes the selected observations. Causality remains untested.</p>
      ${historical() ? (record.conclusion ? `<p class="preserve">${esc(record.conclusion)}</p>` : "") : `
        <form id="experiment-assessment" class="settings-form">
          ${select("assessment_plan", "Plan used for assessment", record.assessment_plan, record.plans.map(row => [row.version, "Plan " + row.version]))}
          <label class="check-row"><input type="checkbox" name="activity_confirmed"${record.activity_confirmed ? " checked" : ""}>
            Confirm the intervention occurred</label>
          ${area("conclusion", "Your conclusion", record.conclusion, 2200)}
          <button class="quiet" type="submit">Save assessment settings</button>
        </form>`}
      <div class="wrap actions">
        ${historical() ? "" : '<button class="quiet" type="button" data-experiment-action="review_experiment">Save reviewed assessment</button>'}
        ${download ? `<a class="action quiet" href="${esc(download)}">Download reviewed assessment</a>` : ""}</div>
      ${record.reviewed ? `<p class="meta">Reviewed ${esc(stamp(record.reviewed.at))} · ${outcomes[record.reviewed.outcome]} · Plan ${record.reviewed.plan_version}</p>` : ""}
    </section>`;
  }

  function archive() {
    if (!list) return error ? "" : '<p role="status">Opening Experiments…</p>';
    return `<form class="search-bar" id="experiment-search">
      <label class="visually-hidden" for="experiment-query">Find an experiment</label>
      <input id="experiment-query" name="query" type="search" maxlength="160" value="${esc(query)}" placeholder="Find an experiment">
      <button type="submit" class="quiet">Search</button></form>
      ${list.records.length ? `<ul class="listbox">${list.records.map(row => `<li class="box-row"><a class="home-link" href="${url(row.id)}">
        ${esc(row.title)}</a><span class="meta"> · ${esc(stamp(row.updated))}</span></li>`).join("")}</ul>` : '<p class="sub">No saved experiments found.</p>'}`;
  }

  function render() {
    return top("Experiments", "Record a trial plan and compare baseline and intervention observations.")
      + `<div class="wrap actions">${view === "all" ? '<a class="action primary" href="#experiments/new">New experiment</a>'
        : '<a class="action quiet" href="#experiments/all">All experiments</a>'}</div>
      <p id="experiment-status" role="status">${esc(status)}</p><p id="experiment-error" class="request-error" role="alert">${esc(error)}</p>
      ${view === "all" ? archive() : view === "new" ? planEditor() : record ? `
        <div class="section-title"><h2>${esc(record.title)}</h2>${historical() ? `<a class="home-link" href="${url(record.id)}">Return to latest revision</a>` : ""}</div>
        <p class="meta">Experiment revision ${record.revision} · ${esc(stamp(record.saved))}</p>
        <div class="grid settings-grid">${assessment()}${plans()}</div>
        <div class="grid settings-grid">${observations()}${historical() ? "" : observationEditor()}</div>
        ${historical() ? "" : planEditor()}
        ${record.versions.length > 1 ? `<details class="panel experiment-panel"><summary>Experiment revision history</summary><ul class="listbox">
          ${record.versions.map(row => `<li class="box-row"><a class="home-link" href="${url(record.id, row.revision)}">
            Revision ${row.revision}</a><span class="meta"> · ${esc(stamp(row.saved))}</span></li>`).join("")}</ul></details>` : ""}`
        : error ? "" : '<p role="status">Opening experiment…</p>'}`;
  }

  function announce(id, message) {
    if (active()) document.getElementById(id)?.replaceChildren(message);
  }

  async function mutate(action, data = {}) {
    if (pending || historical()) return;
    const writing = ticket;
    pending = true;
    announce("experiment-error", "");
    announce("experiment-status", "Saving…");
    try {
      const reply = await request({ action, id: record?.id, revision: record?.revision, data });
      if (!active() || writing !== ticket) return;
      if (reply.id !== view) return navigate(url(reply.id));
      await enter(reply.id, true);
      if (active() && view === reply.id) {
        status = "Experiment saved.";
        announce("experiment-status", status);
      }
    } catch (failure) {
      if (active() && writing === ticket) {
        announce("experiment-status", "");
        announce("experiment-error", failure.message);
      }
    } finally {
      if (writing === ticket) pending = false;
    }
  }

  function submit(event) {
    const form = event.target;
    if (!["experiment-search", "experiment-plan", "experiment-observation", "experiment-assessment"].includes(form.id)) return false;
    event.preventDefault();
    const values = Object.fromEntries(new FormData(form));
    if (form.id === "experiment-search") {
      query = values.query;
      void enter("all", true);
    } else if (form.id === "experiment-plan") {
      const { title, plan_source, refresh, ...plan } = values;
      void mutate("save_experiment_plan", { title, plan: { ...plan, source: plan_source, refresh: refresh === "on" } });
    } else if (form.id === "experiment-observation") {
      const { observation_source, observation_units, confirmed, refresh, ...other } = values;
      void mutate("save_experiment_observation", {
        ...other, id: edit?.id || "", source: observation_source, units: observation_units,
        confirmed: confirmed === "on", refresh: refresh === "on",
      });
    } else {
      void mutate("save_experiment_assessment", {
        activity_confirmed: values.activity_confirmed === "on",
        assessment_plan: Number(values.assessment_plan), conclusion: values.conclusion,
      });
    }
    return true;
  }

  function click(target) {
    const action = target.dataset.experimentAction;
    if (action === "edit") {
      edit = record.observations.find(row => row.id === target.dataset.id);
      repaint();
      document.getElementById("experiment-value")?.focus();
    } else if (action === "remove_experiment_observation") {
      void mutate(action, { id: edit.id });
    } else {
      void mutate(action);
    }
  }

  function filter(target) {
    if (!target.dataset.experimentFilter) return;
    const field = document.getElementById("experiment-" + target.dataset.experimentFilter);
    const choice = field.value;
    field.innerHTML = options(choice, target.value).map(([value, label]) =>
      `<option value="${esc(value)}"${choice === value ? " selected" : ""}>${esc(label)}</option>`).join("");
  }

  return { enter, render, submit, click, filter };
}
