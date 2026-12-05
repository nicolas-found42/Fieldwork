const states = { cached: "Captured copy", updated: "Newer copy in Vault", unavailable: "Unavailable under current source access" };

export function createTopicChat({ esc, top, stamp, button, active, repaint, navigate }) {
  let path, conversation, draft, pin, pending = false, sequence = 0;
  let query = "", filter = "", question = "", localSuggestions = false, dirty = false, error = "", notice = "";
  const revoked = new Set();
  const $ = id => document.getElementById(id);
  const href = id => "#chat/" + id;

  async function request(data, params) {
    const response = await fetch(params ? "/api/topic-chat?" + new URLSearchParams(params) : "/api/action", data
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }
      : { cache: "no-store" });
    const body = await response.json();
    if (!response.ok) throw Error(body.error || "Could not open Chat.");
    return body;
  }

  async function enter(next = "all", force = false, keep = {}) {
    if (path === next && !force) return;
    const ticket = ++sequence;
    path = next;
    revoked.clear();
    conversation = draft = pin = undefined;
    pending = dirty = false;
    question = keep.question || "";
    localSuggestions = !!keep.localSuggestions;
    error = notice = filter = "";
    try {
      const data = await request(null, next === "all" || next === "new" ? { query } : { id: next });
      if (ticket !== sequence) return;
      conversation = data;
      if (next !== "all") draft = {
        title: data.title || "", sources: (data.packet || []).map(row => row.id),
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
    path = conversation = draft = pin = undefined;
    question = "";
  }

  function redactReflections() {
    if (!conversation || !revoked.size) return false;
    let changed = false;
    const redactSource = row => {
      if (!revoked.has(row.id) || row.availability === "unavailable") return row;
      changed = true;
      const { id, source, captured } = row;
      return { id, source, captured, availability: "unavailable" };
    };
    conversation.choices = conversation.choices.filter(row => {
      if (!revoked.has(row.id)) return true;
      changed = true;
      return false;
    });
    if (conversation.packet) conversation.packet = conversation.packet.map(redactSource);
    if (draft) draft.sources = draft.sources.filter(id => !revoked.has(id) || conversation.packet?.some(row => row.id === id));
    for (const turn of conversation.turns || []) {
      turn.packet = turn.packet.map(redactSource);
      const observations = turn.observations.filter(row => !revoked.has(row.source));
      if (turn.observations.length === observations.length) continue;
      changed = true;
      turn.observations = observations;
      turn.suggestion = "";
      turn.suggestion_issue = "Some original passages are unavailable under current source permissions.";
    }
    return changed;
  }

  function revokeReflection(id) {
    revoked.add(id);
    if (redactReflections()) repaint();
  }

  function listing() {
    return `<section class="panel topic-chat-panel"><h2>Saved conversations</h2>
      <a class="action primary" href="#chat/new">New conversation</a>
      <form id="topic-chat-search" class="settings-form">
        <label for="topic-chat-query">Find a conversation by name</label>
        <input id="topic-chat-query" name="query" type="search" maxlength="160" value="${esc(query)}">
        <button class="secondary" type="submit">Find conversations</button>
      </form>
      ${conversation.records.map(row => `<article class="box-row"><h3><a href="${href(row.id)}">${esc(row.title)}</a></h3>
        <p class="meta">Updated ${esc(stamp(row.updated))}</p></article>`).join("") || '<p class="hint">No conversations match.</p>'}
      ${conversation.more ? '<p class="hint">Use a conversation name to narrow these results.</p>' : ""}
    </section>`;
  }

  function options() {
    const term = filter.trim().toLocaleLowerCase();
    return '<option value="">Choose an available source</option>' + conversation.choices.filter(row =>
      !draft.sources.includes(row.id) && `${row.title} ${row.source}`.toLocaleLowerCase().includes(term)
    ).slice(0, 60).map(row => `<option value="${esc(row.id)}">${esc(row.title)} · ${esc(row.source)}</option>`).join("");
  }

  function sourceDetails(source, current = false) {
    const sourceState = states[source.availability] || "Selected for capture";
    return `<details class="box-row"><summary>${esc(source.title || source.source)}</summary>
      <p class="meta">${esc(source.source)} · ${esc(sourceState)}</p>
      ${source.captured ? `<p class="meta">Captured ${esc(stamp(source.captured))}${source.observed ? " · Last source observation " + esc(stamp(source.observed)) : ""}</p>` : ""}
      ${source.content_available === false ? '<p class="hint">Metadata available. Document text unavailable.</p>' : ""}
      ${source.truncated ? '<p class="hint">This packet captured the first 4,000 characters.</p>' : ""}
      ${source.body ? `<p class="preserve">${esc(source.body)}</p>` : ""}
      ${source.availability !== "unavailable" && source.captured ?
        source.source === "Shared journal" ? `<a class="action quiet small" href="#journal/${esc(source.id.slice(8))}">Open shared reflection</a>`
          : button("Open current vault record", "source", "small quiet", `data-id="${esc(source.id)}"`) : ""}
      ${current ? `<button class="small quiet" type="button" data-topic-chat="remove-source" data-id="${esc(source.id)}"
        aria-label="Remove ${esc(source.title || source.source)} from packet">Remove from packet</button>` : ""}
    </details>`;
  }

  function coverage(rows) {
    if (!rows?.length) return "";
    return `<details class="box-row"><summary>Source coverage at this capture</summary>
      ${rows.map(row => `<p>${esc(row.name)} · ${esc(row.status)} · ${row.last_sync ? esc(stamp(row.last_sync)) : "No cached sync time"}
        ${row.catching_up ? " · Sync in progress" : ""}
        ${row.name === "Taming the Dragon" ? " · Bounded connector coverage" : ""}</p>`).join("")}
    </details>`;
  }

  function packet() {
    return `<section class="panel topic-chat-panel"><h2>Evidence packet</h2>
      ${conversation.id ? `<p class="meta">Packet ${conversation.packet_version} · Selected local snapshots</p>` : ""}
      ${draft.sources.map(id => sourceDetails(
        conversation.packet?.find(row => row.id === id) || conversation.choices.find(row => row.id === id), true,
      )).join("") || '<p class="hint">No sources selected. Add context when you need it.</p>'}
      ${conversation.changes?.length ? `<ul>${conversation.changes.map(row => `<li>${esc(
        conversation.packet.find(source => source.id === row.id)?.title || row.source,
      )} · ${esc(row.change)}</li>`).join("")}</ul>` : ""}
      ${coverage(conversation.coverage)}
      <form class="settings-form" id="topic-chat-packet">
        <label for="topic-chat-title">Conversation name</label>
        <input id="topic-chat-title" maxlength="160" required value="${esc(draft.title)}">
        <label for="topic-chat-filter">Filter local records</label>
        <input id="topic-chat-filter" type="search" placeholder="Title or source" value="${esc(filter)}">
        <label for="topic-chat-source">Record to add</label>
        <select id="topic-chat-source">${options()}</select>
        <button class="secondary" type="button" data-topic-chat="add-source">Add to packet</button>
        <button class="primary" type="submit">${conversation.id ? "Save packet and name" : "Save conversation"}</button>
        ${conversation.id ? '<button type="button" class="secondary" data-topic-chat="refresh">Refresh selected packet</button>' : ""}
      </form>
    </section>`;
  }

  function memory() {
    return `<section class="panel topic-chat-panel"><h2>Pinned memory</h2>
      ${conversation.pins.map((row, index) => `<article class="box-row">
        <p class="meta">Pinned user statement · ${esc(stamp(row.saved))}</p><p class="preserve">${esc(row.body)}</p>
        <div class="wrap">
          <button class="small quiet" type="button" data-topic-chat="edit-pin" data-id="${esc(row.id)}"
            aria-label="Edit pin ${index + 1}">Edit pin</button>
          <button class="small quiet" type="button" data-topic-chat="remove-pin" data-id="${esc(row.id)}"
            aria-label="Remove pin ${index + 1}">Remove pin</button>
        </div>
      </article>`).join("") || '<p class="hint">No pinned statements in this conversation.</p>'}
      <form class="settings-form" id="topic-chat-memory">
        <label for="topic-chat-pin">User statement to pin</label>
        <textarea id="topic-chat-pin" name="body" maxlength="1500" rows="3" required>${esc(pin?.body)}</textarea>
        <button class="secondary" type="submit">${pin?.id ? "Save pin edit" : "Pin statement"}</button>
        ${pin?.id ? '<button class="quiet" type="button" data-topic-chat="cancel-pin">Cancel pin edit</button>' : ""}
      </form>
    </section>`;
  }

  function turn(row) {
    const sources = new Map(row.packet.map(source => [source.id, source]));
    return `<article class="box-row">
      <h3>Message ${row.position}</h3>
      <p class="meta">User message · ${esc(stamp(row.saved))}</p>
      <p class="preserve">${esc(row.question)}</p>
      <button class="small quiet" type="button" data-topic-chat="pin-message" data-turn="${row.position}">Pin this user message</button>
      <h4>Selected evidence</h4>
      ${row.status_conflict ? '<p class="callout">The records describe different statuses. Compare their dates and subjects.</p>' : ""}
      ${row.observations.map(item => `<div class="box-row">
        <p><strong>${esc(item.kind)}</strong> · ${esc(sources.get(item.source).title)}</p>
        ${item.passages.map(quote => `<blockquote>${esc(quote)}</blockquote>`).join("")}
        <button type="button" class="small quiet" data-topic-chat="provenance" data-turn="${row.position}"
          aria-label="Open provenance for ${esc(sources.get(item.source).title)}">Open provenance</button>
      </div>`).join("") || '<p>The available packet did not support an answer.</p>'}
      ${row.pins.length ? `<details class="box-row"><summary>Pinned user statements used in this turn</summary>
        <ul>${row.pins.map(item => `<li>${esc(item.body)}</li>`).join("")}</ul></details>` : ""}
      ${row.suggestion ? `<div class="box-row"><h4>Local model suggestions</h4><p class="preserve">${esc(row.suggestion)}</p></div>` : ""}
      ${row.suggestion_issue ? `<p class="hint">${esc(row.suggestion_issue)}</p>` : ""}
      <details class="box-row" id="topic-turn-${row.position}"><summary>Provenance · Evidence packet ${row.packet_version}</summary>
        ${row.packet.map(source => sourceDetails(source)).join("") || "<p>No evidence was selected.</p>"}
        ${coverage(row.coverage)}
      </details>
    </article>`;
  }

  function conversationPane() {
    return `<section class="panel topic-chat-panel"><h2>Conversation</h2>
      ${conversation.turns.map(turn).join("") || '<p class="hint">No messages yet.</p>'}
      <form class="settings-form" id="topic-chat-message">
        <label for="topic-chat-question">Your message</label>
        <textarea id="topic-chat-question" maxlength="4000" rows="4" required ${pending ? "disabled" : ""}>${esc(question)}</textarea>
        <label class="check-row"><input type="checkbox" id="topic-chat-model" ${localSuggestions ? "checked" : ""}>
          Include suggestions from the local model</label>
        <button type="submit" class="primary" ${pending ? "disabled" : ""}>Send message</button>
      </form>
    </section>
    <section class="panel topic-chat-panel"><h2>Local transcript</h2>
      <button class="secondary" type="button" data-topic-chat="review">Review transcript export</button>
      ${conversation.review ? `<p class="meta">Reviewed ${esc(stamp(conversation.review.saved))} · ${conversation.review.turns} messages</p>
        <a class="action quiet" download href="/api/topic-chat-export?${esc(new URLSearchParams({
          id: conversation.id, revision: conversation.revision,
        }))}">Download reviewed transcript</a>` : ""}
    </section>`;
  }

  function render() {
    return top(conversation?.title || "Chat", "Explore a topic using selected local evidence and pinned statements.")
      + `${path !== "all" ? '<p><a href="#chat">All conversations</a></p>' : ""}
      <p id="topic-chat-status" role="status">${esc(notice)}</p><p id="topic-chat-error" class="request-error" role="alert">${esc(error)}</p>
      ${draft ? packet() + (conversation.id ? memory() + conversationPane() : "") : conversation ? listing() : error ? "" : '<p>Loading Chat…</p>'}`;
  }

  const announce = (key, contents) => $(key)?.replaceChildren(contents);

  async function mutate(action, extra, complete) {
    if (pending) return;
    if (dirty && action !== "save_topic_chat") {
      announce("topic-chat-error", "Save the current packet and name before continuing.");
      return;
    }
    const ticket = sequence;
    pending = true;
    error = "";
    notice = "Working…";
    announce("topic-chat-error", "");
    if (action === "send_topic_chat") repaint();
    else announce("topic-chat-status", notice);
    try {
      const result = await request({ action, id: conversation?.id, revision: conversation?.revision, ...extra });
      if (!active() || ticket !== sequence) return;
      if (path === "new") navigate(href(result.id));
      else {
        await enter(result.id, true, {
          question: action === "send_topic_chat" ? "" : question, localSuggestions,
        });
        if (!active() || path !== result.id) return;
        notice = complete;
        announce("topic-chat-status", notice);
      }
    } catch (failure) {
      if (active() && ticket === sequence) {
        error = failure.message;
        notice = "";
      }
    } finally {
      if (ticket === sequence) {
        pending = false;
        if (active()) repaint();
      }
    }
  }

  function input(element) {
    if (element.id === "topic-chat-title") {
      draft.title = element.value;
      dirty = true;
    } else if (element.id === "topic-chat-filter") {
      filter = element.value;
      $("topic-chat-source").innerHTML = options();
    } else if (element.id === "topic-chat-question") question = element.value;
    else if (element.id === "topic-chat-model") localSuggestions = element.checked;
    else if (element.id === "topic-chat-pin") pin = { ...pin, body: element.value };
  }

  function submit(event) {
    const form = event.target;
    if (!["topic-chat-search", "topic-chat-packet", "topic-chat-memory", "topic-chat-message"].includes(form.id)) return false;
    event.preventDefault();
    if (form.id === "topic-chat-search") {
      query = new FormData(form).get("query");
      void enter("all", true);
    } else if (form.id === "topic-chat-packet") void mutate("save_topic_chat", { data: draft }, "Conversation packet saved.");
    else if (form.id === "topic-chat-memory") {
      void mutate("pin_topic_chat", { data: { pin: pin?.id, body: pin?.body } }, "Pinned statement saved.");
    } else void mutate("send_topic_chat", { message: question, local_suggestions: localSuggestions }, "Message and evidence saved.");
    return true;
  }

  function click(element) {
    switch (element.dataset.topicChat) {
      case "add-source": {
        const id = $("topic-chat-source").value;
        if (!id) return;
        if (draft.sources.length === 12) return announce("topic-chat-error", "Choose up to 12 records.");
        draft.sources = [...draft.sources, id];
        dirty = true;
        break;
      }
      case "remove-source":
        draft.sources = draft.sources.filter(key => key !== element.dataset.id);
        dirty = true;
        break;
      case "refresh": return void mutate("refresh_topic_chat", {}, "Selected packet refreshed against local sources.");
      case "review": return void mutate("review_topic_chat", {}, "Transcript reviewed for local export.");
      case "remove-pin": return void mutate("remove_topic_chat_pin", { data: { pin: element.dataset.id } }, "Pinned statement removed.");
      case "edit-pin":
        pin = { ...conversation.pins.find(row => row.id === element.dataset.id) };
        repaint();
        $("topic-chat-pin")?.focus();
        return;
      case "cancel-pin":
        pin = undefined;
        break;
      case "pin-message": {
        const body = conversation.turns.find(row => row.position === Number(element.dataset.turn)).question.slice(0, 1500);
        pin = { body };
        repaint();
        $("topic-chat-pin")?.focus();
        return;
      }
      case "provenance": {
        const drawer = $("topic-turn-" + element.dataset.turn);
        drawer.open = true;
        drawer.querySelector("summary").focus();
        return;
      }
      default: return;
    }
    repaint();
  }

  return { enter, render, leave, input, submit, click, revokeReflection };
}
