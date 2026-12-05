const clocks = {
  flight: [["departure", "Departure"], ["arrival", "Arrival"]],
  hotel: [["checkin", "Check-in"], ["checkout", "Check-out"]],
};
const availability = {
  cached: "Available offline", updated: "Newer source in Vault · captured copy available",
  unavailable: "Confirmation unavailable",
};

export function createTravel({ esc, top, stamp, button, active, repaint, navigate }) {
  let path, trip, draft, pending = false, dirty = false, sequence = 0;
  let query = "", sourceFilter = "", error = "", notice = "";
  const $ = key => document.getElementById(key);
  const route = (id, revision) => "#travel/" + id + (revision ? "/" + revision : "");
  const historical = () => trip?.versions && trip.revision !== trip.versions[0].revision;

  async function request(url, options) {
    const response = await fetch(url, options);
    const data = await response.json();
    if (!response.ok) throw Error(data.error || "Could not open the trip.");
    return data;
  }

  async function enter(next = "all", force = false) {
    if (path === next && !force) return;
    const ticket = ++sequence;
    path = next;
    trip = draft = undefined;
    pending = dirty = false;
    sourceFilter = error = notice = "";
    if (next === "new") {
      draft = { title: "", entries: [] };
      return;
    }
    const [id, revision] = next.split("/");
    const params = next === "all" ? { query } : revision ? { id, revision } : { id };
    try {
      const data = await request("/api/travel?" + new URLSearchParams(params), { cache: "no-store" });
      if (ticket !== sequence) return;
      trip = data;
      if (id !== "all") draft = {
        title: data.title,
        entries: data.entries.map(row => ({
          id: row.id, fields: Object.fromEntries(Object.entries(row.fields).map(([key, field]) => [key, field.value])),
        })),
      };
    } catch (failure) {
      if (ticket === sequence) error = failure.message;
    }
    if (active() && ticket === sequence) repaint();
  }

  function listing() {
    return `<section class="panel travel-panel"><h2>Saved trips</h2>
      <a class="action primary" href="#travel/new">New trip</a>
      <form class="settings-form" id="trip-search">
        <label for="trip-query">Find a trip by name</label>
        <input type="search" id="trip-query" name="query" maxlength="160" value="${esc(query)}">
        <button class="secondary" type="submit">Find trips</button>
      </form>
      ${trip.records.map(row => `<article class="box-row"><h3><a href="${route(row.id)}">${esc(row.title)}</a></h3>
        <p class="meta">Saved ${esc(stamp(row.updated))}</p></article>`).join("") || '<p class="hint">No saved trips match.</p>'}
      ${trip.more ? '<p class="hint">Use a trip name to narrow these results.</p>' : ""}
    </section>`;
  }

  function download(id) {
    const params = { id: trip.id, revision: trip.revision };
    if (id) params.attachment = id;
    return esc("/api/travel-export?" + new URLSearchParams(params));
  }

  function readiness() {
    return `<section class="panel travel-panel"><h2>Offline pack</h2>
      <p>${trip.ready ? "Offline pack ready" : "Trip draft"}</p>
      <p class="meta">${trip.checked ? "Last checked against local copies " + esc(stamp(trip.checked)) : "Confirmations have not been checked for this revision."}</p>
      ${trip.issues.map(message => `<p class="callout">${esc(message)}</p>`).join("")}
      <p id="trip-dirty" class="hint" ${dirty ? "" : "hidden"}>Save changes to update the pack and arrival brief.</p>
      <div class="wrap">${historical() ? "" :
        '<button type="button" class="secondary" data-travel-action="check">Check cached confirmations</button>'
        + '<button type="button" class="primary" data-travel-action="prepare">Prepare offline pack</button>'}
        <a class="action secondary" download href="${download()}">${trip.ready ? "Download trip pack" : "Download trip draft"}</a>
      </div>
    </section>`;
  }

  function bookedTime(row, key, title) {
    const shown = suffix => row.fields[key + "_" + suffix].value || "Unresolved";
    return `<div class="box-row"><p><strong>${title}</strong> · ${esc(shown("date"))} · ${esc(shown("time"))} · ${esc(shown("zone"))}</p>
      ${row.warnings[key] ? `<p class="hint">${esc(row.warnings[key])}</p>` : ""}</div>`;
  }

  function evidence(field, source) {
    const shown = field.origin === "user" ? "User entry"
      : field.origin === "source" ? "From the saved confirmation" : "Unresolved";
    if (!field.candidates.length) return `<p class="meta">${shown}</p>`;
    return `<details class="travel-field-evidence">
      <summary>${shown}${field.origin === "user" ? " · Original confirmation" : ""}</summary>
      ${field.candidates.map(item => `<blockquote>${esc(item.excerpt)}</blockquote>
        <p class="meta">${esc(item.location)} · ${esc(item.raw)}</p>`).join("")}
      <button type="button" class="small quiet" data-travel-action="document" data-id="${esc(source)}">Find the saved confirmation</button>
    </details>`;
  }

  function itinerary() {
    return `<section class="travel-panel"><h2>Itinerary</h2>${trip.entries.map((row, index) => {
      const value = key => row.fields[key].value;
      const name = row.kind === "flight" ? value("flight") || "Flight" : value("hotel") || "Hotel stay";
      const details = row.kind === "flight" ? [value("origin"), value("destination")].filter(Boolean).join(" to ") : value("address");
      return `<article class="panel travel-panel">
        <h3>${esc(name)}</h3>${details ? `<p>${esc(details)}</p>` : ""}
        ${clocks[row.kind].map(([key, title]) => bookedTime(row, key, title)).join("")}
        ${value("confirmation") ? `<p>Confirmation ${esc(value("confirmation"))}</p>` : ""}
        <details class="box-row"><summary>${historical() ? "Inspect" : "Edit"} ${row.kind === "flight" ? "flight details" : "hotel details"}</summary>
          <fieldset class="settings-form" ${historical() ? "disabled" : ""}>
            <legend>Booking fields</legend>
            ${Object.entries(trip.field_labels[row.kind]).map(([key, label]) => `<label for="trip-${index}-${key}">${esc(label)}</label>
              <input id="trip-${index}-${key}" data-trip-index="${index}" data-trip-field="${key}"
                maxlength="400" value="${esc(draft.entries[index].fields[key])}" ${key.endsWith("_date") ? 'type="date"' : 'type="text"'}
                ${key.endsWith("_zone") ? 'placeholder="City zone or explicit UTC offset"' : key.endsWith("_time") ? 'placeholder="HH:MM local time"' : ""}>
              ${evidence(row.fields[key], row.source)}`).join("")}
          </fieldset>
        </details>
      </article>`;
    }).join("") || '<p class="hint">Attach a supported confirmation or add an itinerary entry manually.</p>'}</section>`;
  }

  function choices() {
    const match = sourceFilter.trim().toLocaleLowerCase();
    const selected = new Set(trip.sources.map(row => row.id));
    return '<option value="">Choose a cached document</option>' + trip.choices.filter(row =>
      !selected.has(row.id) && `${row.title} ${row.source}`.toLocaleLowerCase().includes(match)
    ).slice(0, 60).map(row => `<option value="${esc(row.id)}">${esc(row.title)} · ${esc(row.source)}</option>`).join("");
  }

  function confirmations() {
    return `<section class="panel travel-panel"><h2>Confirmations</h2>
      ${trip.sources.map((item, index) => `<details class="box-row" id="trip-document-${esc(item.id)}">
        <summary>${esc(item.title || item.source)}</summary>
        <p class="meta">${esc(item.source)} · ${esc(availability[item.availability])}</p>
        <p class="meta">Captured ${esc(stamp(item.captured))}${item.observed ? " · Last source sync " + esc(stamp(item.observed)) : ""}</p>
        ${item.truncated ? '<p class="hint">The snapshot captures the first 4,000 characters.</p>' : ""}
        ${item.extraction_issue ? `<p class="hint">${esc(item.extraction_issue)}</p>` : ""}
        ${item.availability !== "unavailable" ? `<p class="wrap">
          <a class="action quiet small" download href="${download(item.id)}">${item.kind === "file" ? "Download original document" : "Download saved snapshot"}</a>
          ${item.kind === "vault" ? button("Open vault record", "source", "small quiet", `data-id="${esc(item.id)}"`) : ""}
        </p>` : ""}
        ${item.body ? `<div class="preserve">${esc(item.body)}</div>` : ""}
        ${historical() ? "" : `<button type="button" class="small quiet" data-travel-action="remove" data-id="${esc(item.id)}"
          aria-label="Remove confirmation ${index + 1} and its entries">Remove confirmation and its entries</button>`}
      </details>`).join("") || '<p class="hint">No confirmations attached.</p>'}
      ${historical() ? "" : `<form id="trip-vault-source" class="settings-form">
        <label for="trip-filter">Filter cached confirmations</label>
        <input type="search" id="trip-filter" value="${esc(sourceFilter)}" placeholder="Title or source">
        <label for="trip-source">Source to attach</label>
        <select id="trip-source" required>${choices()}</select>
        <button class="secondary" type="submit">Attach cached confirmation</button>
      </form>
      <form id="trip-upload" class="settings-form">
        <label for="trip-file">Saved confirmation file</label>
        <input id="trip-file" type="file" required>
        <p class="sub">Labeled flight or hotel details can be read from UTF-8 text and PDF files. Other formats stay attached for reference.</p>
        <button class="secondary" type="submit">Attach file</button>
      </form>`}
    </section>`;
  }

  function workspace() {
    return `${trip ? `<form class="settings-form travel-panel">
      <label for="trip-history">Saved trip revision</label><select id="trip-history">
        ${trip.versions.map(row => `<option value="${row.revision}" ${row.revision === trip.revision ? "selected" : ""}>Revision ${row.revision}</option>`).join("")}
      </select></form>
      ${historical() ? '<p class="hint">Open the latest revision to edit this trip.</p>' : ""}` : ""}
      ${trip ? readiness() : ""}
      <form id="trip-edit">
        <section class="panel travel-panel"><h2>Trip details</h2>
          <div class="settings-form"><label for="trip-title">Trip name</label>
          <input id="trip-title" maxlength="160" value="${esc(draft.title)}" required ${historical() ? "disabled" : ""}></div>
        </section>
        ${trip ? itinerary() : ""}
        ${historical() ? "" : `<p class="wrap"><button class="primary" type="submit">Save trip</button>
          ${trip ? '<button class="secondary" type="button" data-travel-action="flight">Add flight manually</button>'
            + '<button class="secondary" type="button" data-travel-action="hotel">Add hotel manually</button>' : ""}
        </p>`}
      </form>
      ${trip ? `<section class="panel travel-panel"><h2>Arrival brief</h2>
        <p class="preserve">${esc(trip.arrival.split("\n").slice(2).join("\n"))}</p></section>${confirmations()}` : ""}`;
  }

  function render() {
    return top(trip?.title || "Travel", "Keep itinerary details, confirmations, and arrival instructions available offline.")
      + `${path !== "all" ? '<p><a href="#travel">All trips</a></p>' : ""}
      <p id="trip-notice" role="status">${esc(notice)}</p>
      <p id="trip-error" class="request-error" role="alert">${esc(error)}</p>
      ${draft ? workspace() : trip ? listing() : error ? "" : "<p>Loading trips…</p>"}`;
  }

  const announce = (key, contents) => $(key)?.replaceChildren(contents);

  async function run(work, complete) {
    if (pending) return;
    const ticket = sequence;
    pending = true;
    announce("trip-error", "");
    announce("trip-notice", "Working…");
    try {
      const updated = await work();
      if (!active() || ticket !== sequence) return;
      if (path === "new") navigate(route(updated.id));
      else {
        await enter(updated.id, true);
        if (!active() || path !== updated.id) return;
        notice = complete;
        announce("trip-notice", notice);
      }
    } catch (failure) {
      if (active() && ticket === sequence) {
        error = failure.message;
        announce("trip-error", error);
        announce("trip-notice", "");
      }
    } finally {
      if (ticket === sequence) pending = false;
    }
  }

  function saved() {
    if (!dirty) return true;
    announce("trip-error", "Save the trip before changing its confirmations or preparing the pack.");
    return false;
  }

  function mutate(action, complete, fields = {}) {
    if (action !== "save_trip" && !saved()) return;
    return run(() => request("/api/action", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action, id: trip?.id, revision: trip?.revision, ...fields }),
    }), complete);
  }

  function submit(event) {
    const form = event.target;
    if (!["trip-search", "trip-edit", "trip-vault-source", "trip-upload"].includes(form.id)) return false;
    event.preventDefault();
    if (form.id === "trip-search") {
      query = new FormData(form).get("query");
      void enter("all", true);
    } else if (form.id === "trip-edit") void mutate("save_trip", "Trip saved.", { data: draft });
    else if (form.id === "trip-vault-source") {
      void mutate("attach_trip_source", "Cached confirmation attached.", { source: $("trip-source").value });
    } else if (saved()) {
      const file = $("trip-file").files[0];
      if (file) {
        const target = "/api/travel-attachment?" + new URLSearchParams({ id: trip.id, revision: trip.revision, name: file.name });
        void run(() => request(target, {
          method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file,
        }), "Confirmation file attached.");
      }
    }
    return true;
  }

  function input(element) {
    if (element.id === "trip-filter") {
      sourceFilter = element.value;
      $("trip-source").innerHTML = choices();
      return;
    }
    if (element.id === "trip-title") draft.title = element.value;
    else if (element.dataset.tripIndex !== undefined) {
      draft.entries[Number(element.dataset.tripIndex)].fields[element.dataset.tripField] = element.value;
    } else return;
    dirty = true;
    if ($("trip-dirty")) $("trip-dirty").hidden = false;
  }

  function change(element) {
    if (element.id === "trip-history") {
      const revision = Number(element.value);
      navigate(route(trip.id, revision === trip.versions[0].revision ? "" : revision));
    }
  }

  function click(element) {
    switch (element.dataset.travelAction) {
      case "flight":
      case "hotel": return void mutate("add_trip_entry", "Manual entry added.", { kind: element.dataset.travelAction });
      case "remove": return void mutate("remove_trip_source", "Confirmation removed.", { source: element.dataset.id });
      case "check": return void mutate("check_trip", "Cached confirmations checked.");
      case "prepare": return void mutate("prepare_trip", "Offline pack prepared.");
      case "document": {
        const details = $("trip-document-" + element.dataset.id);
        if (!details) return;
        details.open = true;
        details.querySelector("summary").focus();
        break;
      }
      default: break;
    }
  }

  return { enter, render, change, input, submit, click };
}
