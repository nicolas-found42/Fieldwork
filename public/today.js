const groups = {
  meeting: "Scheduled meetings",
  commitment: "Commitments",
  request: "Requests",
  complete: "Completed in the tracker",
};

export function createToday({ esc, top, stamp, button, update, active }) {
  let payload;
  let loading = false;
  let error = "";
  let revision;
  let ticket = 0;

  function citation(note) {
    const meta = [
      note.source,
      note.synced ? "Synced " + stamp(note.synced) : "Sync date unknown",
      note.modified ? "Recorded " + stamp(note.modified) : "",
    ].filter(Boolean).join(" · ");
    const fields = { status: "Tracked status", owner: "Owner", due: "Due" };
    return `<li class="box-row">
      ${button(note.title, "source", "linkbtn", `data-id="${esc(note.id)}"`)}
      <p class="meta">${esc(meta)}</p>
      ${note.author ? `<p class="sub">Slack author · ${esc(note.author)}</p>` : ""}
      ${Object.entries(fields).filter(([key]) => Object.hasOwn(note, key))
        .map(([key, label]) => `<p class="sub"><strong>${label}</strong> · ${esc(note[key] || "Unknown")}</p>`).join("")}
      ${note.passage ? `<p class="preserve">${esc(note.passage)}</p>` : ""}
    </li>`;
  }

  function row(item) {
    const conflicts = [["owner", "Owners differ across sources."], ["due", "Due dates differ across sources."]]
      .filter(([field]) => new Set(item.sources.map(source => source[field]?.trim().toLocaleLowerCase()).filter(Boolean)).size > 1)
      .map(([, warning]) => warning);
    const date = item.date
      ? (item.date.length === 10 ? item.date : stamp(item.date)) : "";
    return `<details class="box-row" data-focus-key="${esc(item.id)}">
      <summary>${esc(item.title)}${date ? ` <span class="meta">· ${esc(date)}</span>` : ""}</summary>
      <p class="sub">${esc(item.reason)}</p>
      ${item.kind === "meeting" ? `<a class="home-link" href="#meetings/${encodeURIComponent(item.id)}">Open meeting workspace</a>` : ""}
      ${item.match?.length ? `<p class="meta">${esc(item.match.join(" · "))}</p>` : ""}
      ${conflicts.length ? `<p class="callout">${esc(conflicts.join(" "))}</p>` : ""}
      <ul class="listbox">${item.sources.map(citation).join("")}</ul>
      ${item.candidates?.length ? `<h3>Possible matches</h3>
        <p class="sub">These records remain separate until the evidence links them.</p>
        <ul class="listbox">${item.candidates.map(citation).join("")}</ul>` : ""}
    </details>`;
  }

  function coverage() {
    return `<details class="panel" data-focus-key="today-coverage"><summary>Source coverage</summary>
      <p class="sub">${payload.online ? "Using records in the local vault." : "Offline. Using cached records."}</p>
      <ul class="listbox">${payload.coverage.map(source => {
        const state = source.status === "connected"
          ? source.catching_up ? "Import in progress" : "Connected"
          : source.status;
        return `<li class="box-row"><strong>${esc(source.name)}</strong>
          <p class="sub">${esc(state)} · ${esc(source.count)} cached
          · ${source.last_sync ? `Synced ${esc(stamp(source.last_sync))}` : "Never synced"}</p></li>`;
      }).join("")}</ul>
      <a class="home-link" href="#connections">Open Connections</a>
    </details>`;
  }

  function content() {
    const status = error ? `<p class="request-error" role="alert">${esc(error)}</p>` : "";
    if (!payload) return status || '<p role="status">Opening Today…</p>';
    const incomplete = payload.coverage.some(source =>
      source.status !== "connected" || !source.last_sync || source.catching_up);
    return status + (payload.items.length ? "" : '<p class="sub">No attention items found in the available sources.</p>')
      + (incomplete ? '<p class="hint">Some sources are unavailable or still importing. Check source coverage below.</p>' : "")
      + Object.entries(groups).map(([kind, label]) => {
        const items = payload.items.filter(item => item.kind === kind);
        return items.length ? `<section class="panel"><h2>${label}</h2>${items.map(row).join("")}</section>` : "";
      }).join("")
      + (payload.total > payload.items.length ? `<p class="hint">Showing the first ${payload.items.length} of ${payload.total} items.</p>` : "")
      + coverage();
  }

  async function load(current, force = false) {
    if (!force && revision === current && (payload || loading)) return;
    revision = current;
    const request = ++ticket;
    loading = true;
    error = "";
    try {
      const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
      const response = await fetch("/api/today?" + new URLSearchParams({ timezone }), { cache: "no-store" });
      const data = await response.json();
      if (!response.ok) throw Error(data.error || "Could not load Today.");
      if (request === ticket) payload = data;
    } catch (failure) {
      if (request === ticket) error = failure.message;
    } finally {
      if (request === ticket) {
        loading = false;
        if (active()) update("today-content", content());
      }
    }
  }

  return {
    load,
    render: () => top("Today", "See what needs attention in your calendar, conversations, and tasks.")
      + `<div class="wrap actions">${button("Refresh from Vault", "refresh-today", "quiet")}</div>
          <div id="today-content" class="today-content">${content()}</div>`,
  };
}
