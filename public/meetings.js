const transcriptSource = "Meeting transcripts";
const relatedSources = new Set(["Gmail", "Slack", "Google Drive", "Notion", "Local folders", "HubSpot", transcriptSource]);

export function createMeetings({ esc, top, stamp, button, records, repaint, active, refresh }) {
  let selected = "all", path, index, meeting, query = "";
  let ticket = 0, pending = false, error = "", status = "";
  const route = id => "#meetings/" + encodeURIComponent(id);
  const sourceButton = (id, title) => button(title, "source", "small quiet", `data-id="${esc(id)}"`);

  async function request(body, params) {
    const response = await fetch(params ? "/api/meetings?" + new URLSearchParams(params) : "/api/action", body
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
      : { cache: "no-store" });
    const reply = await response.json();
    if (!response.ok) throw Error(reply.error || "Could not open Meetings.");
    return reply;
  }

  async function enter(next = selected, force = false) {
    if (next === path && !force) return;
    selected = path = next;
    const operation = ++ticket;
    index = meeting = undefined;
    pending = false;
    error = status = "";
    try {
      const reply = await request(null, next === "all" ? { query } : { id: next });
      if (operation !== ticket) return;
      if (next === "all") index = reply;
      else meeting = reply;
    } catch (failure) {
      if (operation === ticket) error = failure.message;
    }
    if (active() && operation === ticket) repaint();
  }

  const seen = value => value ? "Synced " + stamp(value) : "Sync date unknown";
  const scheduled = value => !value ? "Time unknown" : value.length === 10 ? value : stamp(value);

  function coverage(items) {
    return `<details class="panel box-row"><summary>Source coverage</summary><ul class="listbox">
      ${items.map(item => `<li class="box-row"><strong>${esc(item.name)}</strong>
        <p class="sub">${esc(item.status)} · ${esc(item.count)} cached · ${esc(seen(item.last_sync))}</p></li>`).join("")}</ul>
        <a href="#connections" class="home-link">Open Connections</a>
      </details>`;
  }

  function list() {
    if (!index) return error ? "" : '<p role="status">Opening meetings…</p>';
    return `<form id="meeting-search" class="search-bar">
      <label for="meeting-query" class="visually-hidden">Find a meeting</label>
      <input id="meeting-query" name="query" type="search" placeholder="Find a meeting" maxlength="160" value="${esc(query)}">
      <button class="quiet" type="submit">Search</button></form>
      ${index.meetings.length ? `<ul class="listbox">${index.meetings.map(event => `<li class="box-row">
        <a class="home-link" href="${route(event.id)}">${esc(event.title)}</a>
        <span class="meta"> · ${esc(scheduled(event.starts))}${event.availability === "unavailable" ? " · Calendar record unavailable" : ""}</span>
      </li>`).join("")}</ul>` : '<p class="sub">No meetings in the available calendar records.</p>'}
      ${index.more ? '<p class="hint">Showing 100 meetings. Search by title to narrow the list.</p>' : ""}
      ${coverage(index.coverage)}`;
  }

  function sourceOptions(role, selectedIDs, filter = "") {
    const isTranscript = role === "transcript";
    const valid = records().filter(note => isTranscript ? note.source === transcriptSource
      : relatedSources.has(note.source) && ["human", "provider"].includes(note.authority));
    const term = filter.trim().toLocaleLowerCase();
    const found = valid.filter(note => `${note.title} ${note.source}`.toLocaleLowerCase().includes(term)).slice(0, 80);
    for (const note of valid) {
      if (selectedIDs.includes(note.id) && !found.includes(note)) found.unshift(note);
    }
    const missing = selectedIDs.filter(id => id && !valid.some(note => note.id === id));
    return (isTranscript ? '<option value="">No transcript selected</option>' : "")
      + missing.map(id => `<option value="${esc(id)}" selected>Previously selected source · unavailable</option>`).join("")
      + found.map(note => {
        const label = [note.title, note.source, note.modified_at && scheduled(note.modified_at)].filter(Boolean).join(" · ");
        const selected = selectedIDs.includes(note.id) ? " selected" : "";
        return `<option value="${esc(note.id)}"${selected}>${esc(label)}</option>`;
      }).join("");
  }

  function sourceSnapshot(note, label) {
    if (!note) return "";
    const available = note.availability !== "unavailable";
    return `<details class="box-row"><summary>${esc(label)} · ${esc(note.title || note.source)}</summary>
      <p class="meta">${esc(note.source)} · ${available ? esc(seen(note.observed)) : "Source unavailable"}${note.availability === "updated" ? " · Newer copy in Vault" : ""}</p>
      ${note.content_available === false ? '<p class="hint">Source contents are unavailable.</p>' : ""}
      ${note.body ? `<p class="preserve">${esc(note.body)}</p>` : ""}
      ${available ? sourceButton(note.id, "Open current vault note") : ""}
      </details>`;
  }

  function candidates(data) {
    return data.candidates.length ? `<div>
      <h3>Transcript matches</h3>
      ${data.candidates.length > 1 ? '<p class="hint">Several transcripts could match. Inspect them before choosing one.</p>' : ""}
      <ul class="listbox">${data.candidates.map(record => `<li class="box-row">
        <strong>${esc(record.title)}</strong>
        <p class="sub">${esc(record.reason)} · ${esc(scheduled(record.date))} · ${esc(seen(record.observed))}</p>
        ${sourceButton(record.id, "Open transcript")}
        <button type="button" class="small quiet" data-meeting-choice="transcript" data-id="${esc(record.id)}">Select transcript</button>
      </li>`).join("")}</ul></div>` : '<p class="hint">No matching transcript in the available records. You can still prepare and save notes.</p>';
  }

  function editor(data) {
    const transcript = data.transcript?.id || (!data.revision ? data.suggested_transcript : "");
    const unavailable = data.event.availability === "unavailable";
    if (unavailable) return `<section class="panel meeting-panel"><h2>Saved notes</h2>
      <p class="sub">This calendar event is unavailable.</p><p class="preserve">${esc(data.notes || "No notes saved.")}</p></section>`;
    return `<section class="panel meeting-panel"><h2>Prepare for the meeting</h2>
      <form id="meeting-editor" class="settings-form">
        <label for="meeting-notes">Meeting notes</label>
        <textarea id="meeting-notes" name="notes" maxlength="8000" rows="4">${esc(data.notes)}</textarea>
        <label for="meeting-source-filter">Filter available sources</label>
        <input id="meeting-source-filter" type="search" placeholder="Title or source">
        <label for="meeting-related">Preparation sources (up to 10)</label>
        <select id="meeting-related" name="related" multiple size="5">${sourceOptions("related", data.related.map(note => note.id))}</select>
        ${data.suggested_related.length ? `<details><summary>Suggested preparation sources</summary><ul class="listbox">
          ${data.suggested_related.map(note => `<li class="box-row">${esc(note.title)} · ${esc(note.reason)}
            <div class="wrap actions">${sourceButton(note.id, "Inspect source")}
            <button type="button" class="small quiet" data-meeting-choice="related" data-id="${esc(note.id)}">Add source</button></div></li>`).join("")}</ul></details>` : ""}
        <label for="meeting-transcript">Meeting transcript</label>
        <select id="meeting-transcript" name="transcript">${sourceOptions("transcript", [transcript])}</select>
        ${candidates(data)}
        ${data.revision ? '<label class="check-row"><input name="refresh" type="checkbox"> Capture current versions of selected sources</label>' : ""}
        <div class="wrap actions"><button type="submit" class="primary">Save meeting</button></div>
      </form></section>`;
  }

  function facts(rows, name) {
    if (!rows.length) return `<section><h3>${name}</h3><p class="sub">None found in the selected sources.</p></section>`;
    return `<section><h3>${name}</h3><ul class="listbox">
      ${rows.map(fact => `<li class="box-row">
        <p>${fact.speaker ? `<strong>${esc(fact.speaker)}</strong> · ` : ""}<span>${esc(fact.text)}</span></p>
        <div>${sourceButton(fact.source, "Open supporting note")}</div>
        </li>`).join("")}</ul></section>`;
  }

  function prep(data) {
    const view = data.prep;
    return `<section class="panel meeting-panel"><h2>Preparation brief</h2>
      ${data.related.length ? data.related.map(note => sourceSnapshot(note, "Preparation source")).join("")
        : '<p class="hint">Choose and save supporting records to see their excerpts here.</p>'}
      ${facts(view.decisions, "Prior decision excerpts")}${facts(view.questions, "Open questions")}${facts(view.context, "Background")}
      ${data.related.some(note => note.availability === "cached" && note.content_available) ? '<button class="quiet" type="button" data-meeting-action="draft_meeting_prep">Prepare brief draft</button>' : ""}
      </section>`;
  }

  function recap(data) {
    const view = data.recap;
    const attendeeField = data.event.attendees.length ? `<label for="meeting-recipient">Gmail draft recipient</label>
      <select id="meeting-recipient"><option value="">Choose a scheduled attendee</option>
      ${data.event.attendees.map(row => `<option value="${esc(row.email)}">${esc(row.name ? row.name + " · " + row.email : row.email)}</option>`).join("")}</select>
      <button type="button" class="quiet" data-meeting-action="draft_meeting_email">Prepare Gmail draft</button>` : "";
    if (!view) return `<section class="panel meeting-panel"><h2>Recap and follow-through</h2>
      ${sourceSnapshot(data.transcript, "Selected transcript")}
      <p class="sub">${data.transcript ? "Inspect and recapture the transcript before preparing a recap." : "Link a transcript to prepare a recap."}</p></section>`;
    const conflicts = view.commitments.some(task => task.owner_conflict || task.due_conflict);
    return `<section class="panel meeting-panel"><h2>Recap and follow-through</h2>
      ${sourceSnapshot(data.transcript, "Selected transcript")}
      ${facts(view.decisions, "Decision excerpts")}${facts(view.questions, "Suggestions and unresolved discussion")}
      <h3>Confirmed commitments</h3>
      ${view.commitments.length ? `<ul class="listbox">${view.commitments.map(task => `<li class="box-row"><strong>${esc(task.title)}</strong>
        <p class="sub">Owner · ${esc(task.owner || "Unknown")} · Due · ${esc(task.due || "Unknown")}</p>
        ${task.owner_conflict || task.due_conflict
          ? `<p class="callout">${task.owner_conflict ? "Owner unresolved. " : ""}${task.due_conflict ? "Due date unresolved. " : ""}Compare the transcript excerpts.</p>` : ""}
        <p class="preserve">${esc(task.text)}</p>
        ${sourceButton(task.source, "Open supporting transcript")}</li>`).join("")}</ul>` : '<p class="sub">No confirmed commitments with known owners found.</p>'}
      ${facts(view.context, "Other discussion")}
      ${data.event.availability === "cached" ? `<div class="wrap actions"><button type="button" class="quiet" data-meeting-action="draft_meeting_recap">Prepare recap draft</button>
        ${view.commitments.length && !conflicts ? '<button type="button" class="quiet" data-meeting-action="draft_meeting_tasks">Prepare task drafts</button>' : ""}</div>
        ${conflicts ? '<p class="hint">Resolve conflicting owners or dates before preparing task drafts.</p>' : ""}
        <div class="settings-form">${attendeeField}</div>` : ""}
      </section>`;
  }

  function render() {
    const event = meeting?.event;
    return top("Meetings", "Prepare from cached calendar and project records, then review follow-ups against the transcript.")
      + `<div class="wrap actions">${path === "all" ? "" : '<a class="action quiet" href="#meetings/all">All meetings</a>'}
        <button type="button" class="quiet" data-meeting-action="refresh">Refresh from Vault</button></div>
      <p id="meeting-status" role="status">${esc(status)}</p>
      <p id="meeting-error" class="request-error" role="alert">${esc(error)}</p>
      ${path === "all" ? list() : event ? `
        <div class="section-title"><h2>${esc(event.title)}</h2>
          ${event.availability === "cached" ? sourceButton(event.id, "Open calendar record") : ""}</div>
        <p class="meta">Scheduled · ${esc(scheduled(event.starts))}
          ${event.ends ? " to " + esc(scheduled(event.ends)) : ""} · ${esc(seen(event.observed))}</p>
        ${event.location ? `<p class="sub">${esc(event.location)}</p>` : ""}
        ${event.organizer ? `<p class="sub">Organizer · ${esc(event.organizer)}</p>` : ""}
        <div class="grid settings-grid">${editor(meeting)}${prep(meeting)}</div>
        ${recap(meeting)}${coverage(meeting.coverage)}`
        : error ? "" : '<p role="status">Opening meeting…</p>'}`;
  }

  function announce(id, message) {
    if (active()) document.getElementById(id)?.replaceChildren(message);
  }

  async function mutate(action, data) {
    if (pending || !meeting) return;
    const operation = ticket, current = path;
    pending = true;
    announce("meeting-error", "");
    announce("meeting-status", action === "save_meeting" ? "Saving…" : "Preparing a draft…");
    try {
      await request({ action, id: meeting.event.id, revision: meeting.revision, ...data });
      if (!active() || operation !== ticket) return;
      if (action === "save_meeting") {
        await enter(current, true);
        if (active() && path === current) {
          status = "Meeting saved.";
          announce("meeting-status", status);
        }
      } else {
        refresh();
        status = "Draft added to the Review queue.";
        announce("meeting-status", status);
      }
    } catch (failure) {
      if (active() && operation === ticket) {
        announce("meeting-status", "");
        announce("meeting-error", failure.message);
      }
    } finally {
      if (operation === ticket) pending = false;
    }
  }

  function submit(event) {
    const form = event.target;
    if (form.id === "meeting-search") {
      event.preventDefault();
      query = new FormData(form).get("query");
      void enter("all", true);
      return true;
    }
    if (form.id !== "meeting-editor") return false;
    event.preventDefault();
    const values = new FormData(form);
    void mutate("save_meeting", { data: {
      notes: values.get("notes"), transcript: values.get("transcript"),
      related: values.getAll("related"), refresh: values.has("refresh"),
    } });
    return true;
  }

  function click(target) {
    if (target.dataset.meetingAction === "refresh") return void enter(path, true);
    if (target.dataset.meetingChoice) {
      const choice = target.dataset.meetingChoice, id = target.dataset.id;
      const control = document.getElementById("meeting-" + choice);
      const selected = choice === "related" ? [...control.selectedOptions].map(option => option.value) : [];
      if (!selected.includes(id)) selected.push(id);
      control.innerHTML = sourceOptions(choice, selected, document.getElementById("meeting-source-filter").value);
      control.focus();
      return;
    }
    const recipient = document.getElementById("meeting-recipient")?.value;
    void mutate(target.dataset.meetingAction, { recipient });
  }

  function filter(target) {
    if (target.id !== "meeting-source-filter") return;
    for (const choice of ["related", "transcript"]) {
      const control = document.getElementById("meeting-" + choice);
      const selected = [...control.selectedOptions].map(option => option.value);
      control.innerHTML = sourceOptions(choice, selected, target.value);
    }
  }

  return { enter, render, submit, filter, click };
}
