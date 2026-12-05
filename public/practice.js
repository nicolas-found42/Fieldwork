import { VoiceSession } from "./voice-session.js";

const labels = {
  supported: "Supported",
  missing: "Missing",
  inaccurate: "Inaccurate",
  unresolved: "Unresolved",
};
const availability = {
  cached: "Captured material",
  updated: "Newer copy in the Vault",
  unavailable: "Document unavailable",
};

export function createPractice({ esc, top, stamp, active, repaint, navigate, canDictate, microphoneBusy }) {
  let path, result, version, editor, proposal, voice, retry;
  let answer = "", method = "typed", search = "", pending = false, reviewed = false;
  let sequence = 0, error = "", notice = "", voiceStatus = "idle", voiceError = "";
  const href = id => "#practice/" + id;
  const $ = id => document.getElementById(id);

  async function request(data, params) {
    const response = await fetch(params ? "/api/practice?" + new URLSearchParams(params) : "/api/action", data
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }
      : { cache: "no-store" });
    const json = await response.json();
    if (!response.ok) throw Error(json.error || "Could not open Practice.");
    return json;
  }

  function clearAnswer() {
    leave();
    answer = "";
    method = "typed";
    reviewed = false;
    retry = undefined;
  }

  function choose(revision) {
    version = result?.versions?.find(item => item.revision === revision) || result?.versions?.[0];
  }

  async function enter(next = "all", force = false, revision) {
    if (path === next && !force) return;
    const ticket = ++sequence;
    path = next;
    editor = proposal = result = version = undefined;
    pending = false;
    error = notice = voiceError = "";
    clearAnswer();
    try {
      const data = await request(null, ["all", "new"].includes(next) ? { query: search } : { id: next });
      if (ticket !== sequence) return;
      result = data;
      choose(revision);
      if (next === "new") edit();
    } catch (failure) {
      if (ticket === sequence) error = failure.message;
    }
    if (active() && ticket === sequence) repaint();
  }

  function edit() {
    const latest = result.versions?.[0];
    editor = {
      title: latest?.title || "", question: latest?.question || "",
      sources: latest?.packet.map(row => row.id) || [],
      filter: "", include: [], reviewed: false,
    };
    proposal = undefined;
  }

  function materialNote(row) {
    const state = availability[row.availability] || "Material to review";
    return `<details class="box-row"><summary>${esc(row.title || row.source)}</summary>
      <p class="meta">${esc(row.source)} · ${esc(state)}${row.observed ? " · Observed " + esc(stamp(row.observed)) : ""}</p>
      ${row.truncated ? '<p class="hint">The packet captured the first 4,000 characters.</p>' : ""}
      ${row.body ? `<p class="preserve">${esc(row.body)}</p>` : ""}
    </details>`;
  }

  function sources() {
    const filter = editor.filter.trim().toLocaleLowerCase();
    return '<option value="">Choose a document</option>' + result.choices.filter(row =>
      !editor.sources.includes(row.id) && `${row.title} ${row.source}`.toLocaleLowerCase().includes(filter)
    ).slice(0, 60).map(row => `<option value="${esc(row.id)}">${esc(row.title)} · ${esc(row.source)}</option>`).join("");
  }

  function design() {
    return `<section class="panel practice-panel"><h2>${result.id ? "Revise the question and rubric" : "New exercise"}</h2>
      <form class="settings-form" id="practice-plan">
        <label for="practice-title">Exercise name</label>
        <input id="practice-title" maxlength="160" required value="${esc(editor.title)}">
        <label for="practice-question">Question</label>
        <textarea id="practice-question" maxlength="400" rows="2"
          placeholder="Leave blank to ask for the required steps and checks.">${esc(editor.question)}</textarea>
        <label for="practice-filter">Filter local documents</label>
        <input id="practice-filter" type="search" value="${esc(editor.filter)}" placeholder="Title or source">
        <label for="practice-material">Document to add</label>
        <select id="practice-material">${sources()}</select>
        <button class="secondary" type="button" data-practice-action="add">Add document</button>
        ${editor.sources.map((id, index) => {
          const row = result.choices.find(item => item.id === id);
          return `<div class="box-row"><p>${esc(row?.title || "Previously selected document unavailable")}</p>
            <button class="small quiet" type="button" data-practice-action="remove" data-id="${esc(id)}"
              aria-label="Remove document ${index + 1}">Remove</button></div>`;
        }).join("")}
        <button class="secondary" type="submit">Prepare rubric</button>
        ${result.id ? '<button type="button" class="quiet" data-practice-action="cancel-edit">Cancel changes</button>' : ""}
      </form>${proposal ? proposedRubric() : ""}
    </section>`;
  }

  function proposedRubric() {
    return `<div class="box-row"><h3>Review captured passages</h3>
      <p>${esc(proposal.question)}</p>
      ${proposal.packet.map(materialNote).join("")}
      ${proposal.issue ? `<p class="callout">${esc(proposal.issue)}</p>` :
      `<form id="practice-save" class="settings-form">
        <fieldset><legend>Criteria to use</legend>
          ${proposal.rubric.map((row, index) => `<label class="check-row">
            <input type="checkbox" name="criterion" value="${index}" ${editor.include.includes(index) ? "checked" : ""}>
            <span>${esc(row.passage)}<small class="meta"> · ${esc(proposal.packet.find(note => note.id === row.source).title)}</small></span>
          </label>`).join("")}
        </fieldset>
        <label class="check-row"><input type="checkbox" id="practice-rubric-reviewed" ${editor.reviewed ? "checked" : ""} required>
          I reviewed the question and the selected criteria</label>
        <button class="primary" type="submit">Save exercise</button>
      </form>`}</div>`;
  }

  function exercises() {
    return `<section class="panel practice-panel"><h2>Saved exercises</h2><a class="action primary" href="#practice/new">New exercise</a>
      <form id="practice-search" class="settings-form">
        <label for="practice-search-field">Find an exercise by name</label>
        <input id="practice-search-field" name="query" type="search" maxlength="160" value="${esc(search)}">
        <button class="secondary" type="submit">Find exercises</button>
      </form>
      ${result.records.map(row => `<div class="box-row"><h3><a href="${href(row.id)}">${esc(row.title)}</a></h3>
        <p class="meta">Updated ${esc(stamp(row.updated))}</p></div>`).join("") || '<p class="hint">No saved exercises match.</p>'}
      ${result.more ? '<p class="hint">Use an exercise name to narrow these results.</p>' : ""}
    </section>`;
  }

  function sourceLabel(row) {
    return version.packet.find(note => note.id === row.source)?.title || "Document unavailable";
  }

  function participatingText(row) {
    if (row.unavailable) return '<p class="hint">The supporting passage is unavailable under the current Vault settings.</p>';
    return `<blockquote>${esc(row.passage)}</blockquote><p class="meta">${esc(sourceLabel(row))}</p>`;
  }

  function feedback(attempt) {
    return `<article class="box-row"><h3>Attempt ${attempt.position}</h3>
      <p class="meta">${esc(stamp(attempt.saved))} · ${attempt.method === "dictated" ? "Reviewed dictation" : "Typed"}
        ${attempt.retry ? ` · Retry of attempt ${attempt.retry}` : ""}</p>
      <p class="preserve">${esc(attempt.answer)}</p>
      ${attempt.findings.map(item => `<div class="box-row">
        <p><strong>${labels[item.status]}</strong> · Criterion ${item.criterion + 1}</p>
        ${participatingText(version.rubric[item.criterion])}
        ${item.answer_passages.length ? `<p class="sub">In your answer</p><ul>
          ${item.answer_passages.map(line => `<li>${esc(line)}</li>`).join("")}</ul>` : ""}
        ${item.status !== "supported" && version.can_attempt ? `<button class="small quiet" type="button" data-practice-action="retry"
          data-attempt="${attempt.position}" data-target="${item.criterion}">Retry criterion ${item.criterion + 1}</button>` : ""}
      </div>`).join("")}
      ${attempt.unresolved_answer_passages.length ? `<p>Unresolved statements outside the selected criteria</p><ul>
        ${attempt.unresolved_answer_passages.map(line => `<li>${esc(line)}</li>`).join("")}</ul>` : ""}
    </article>`;
  }

  function answerForm() {
    const recording = ["starting", "listening", "processing"].includes(voiceStatus);
    return `<form id="practice-answer-form" class="settings-form">
      <label for="practice-answer">${method === "dictated" ? "Answer or transcript" : "Your answer"}</label>
      <textarea id="practice-answer" maxlength="8000" rows="5" required>${esc(answer)}</textarea>
      ${canDictate() && VoiceSession.available() ? `<button class="secondary" type="button" id="practice-voice" data-practice-action="dictate"
        ${voiceStatus === "stopping" ? "disabled" : ""}>${recording ? "Stop microphone" : "Dictate answer"}</button>`
      : '<p class="hint">Type your answer. Local dictation is unavailable on this installation.</p>'}
      <p class="hint" id="practice-voice-status" role="status">${esc(voiceMessage())}</p>
      <p class="request-error" id="practice-voice-error" role="alert">${esc(voiceError)}</p>
      <label class="check-row"><input id="practice-answer-reviewed" type="checkbox" required ${reviewed ? "checked" : ""}> I reviewed this answer before evaluation</label>
      <button class="primary" type="submit" id="practice-assess" ${voiceStatus !== "idle" ? "disabled" : ""}>Evaluate answer</button>
      ${retry ? '<button class="quiet" type="button" data-practice-action="cancel-retry">Return to the full question</button>' : ""}
    </form>`;
  }

  function exercise() {
    return `<section class="panel practice-panel"><h2>Question</h2>
      <form class="settings-form">
        <label for="practice-version">Question, rubric and materials version</label>
        <select id="practice-version">${result.versions.map(row =>
          `<option value="${row.revision}" ${version.revision === row.revision ? "selected" : ""}>
            Version ${row.revision} · ${row.attempts.length} ${row.attempts.length === 1 ? "attempt" : "attempts"}
          </option>`).join("")}</select>
        <button type="button" class="quiet" data-practice-action="edit">Revise question or materials</button>
      </form>
      <p class="meta">Version saved ${esc(stamp(version.saved))}</p>
      ${result.versions.length > 1 ? '<p class="hint">Each version has its own materials and criteria. Compare attempts within the same version.</p>' : ""}
      <p>${esc(version.question)}</p>
      ${retry ? `<p>Retry of attempt ${retry.attempt} · Criterion ${retry.target + 1}</p>
        ${participatingText(version.rubric[retry.target])}` : ""}
      ${version.can_attempt ? answerForm() : '<p class="hint">Revise the materials to continue. A document for this version is unavailable.</p>'}
      <details class="box-row"><summary>Exercise materials and rubric</summary>
        ${version.packet.map(materialNote).join("")}
        <ol>${version.rubric.map(row => `<li>${participatingText(row)}</li>`).join("")}</ol>
      </details>
    </section>
    <section class="panel practice-panel"><h2>Attempts for version ${version.revision}</h2>
      <p class="hint">Feedback compares your answer with the reviewed passages and shows uncertain wording as unresolved.</p>
      ${version.attempts.map(feedback).join("") || '<p class="hint">No attempts for this version yet.</p>'}
    </section>`;
  }

  function render() {
    return top(version?.title || "Practice", "Rehearse an explanation using a question and documents from the local Vault.")
      + `${path !== "all" ? '<p><a href="#practice">All exercises</a></p>' : ""}
      <p id="practice-notice" role="status">${esc(notice)}</p>
      <p id="practice-error" class="request-error" role="alert">${esc(error)}</p>
      ${result ? editor ? design() : version ? exercise() : exercises() : error ? "" : "<p>Loading Practice…</p>"}`;
  }

  function announce(id, text) {
    $(id)?.replaceChildren(text);
  }

  function voiceMessage() {
    return {
      starting: "Requesting microphone access…",
      listening: "Microphone on. Stop recording when you finish.",
      stopping: "Finishing dictation…",
      processing: "Transcribing on this device…",
    }[voiceStatus] || (method === "dictated" ? "Check and correct the transcript before evaluation." : "");
  }

  function voiceChanged({ state }) {
    voiceStatus = state;
    if (!active()) return;
    announce("practice-voice-status", voiceMessage());
    const button = $("practice-voice");
    if (button) {
      button.textContent = state === "idle" ? "Dictate answer" : "Stop microphone";
      button.disabled = state === "stopping";
    }
    if ($("practice-assess")) $("practice-assess").disabled = state !== "idle";
  }

  async function dictate() {
    if (voiceStatus !== "idle") return voice?.stop({ reportEmpty: true });
    if (microphoneBusy()) {
      announce("practice-voice-error", "Stop the active Sales & Market dictation first.");
      return;
    }
    voiceError = "";
    announce("practice-voice-error", "");
    voice ||= new VoiceSession({
      endpoint: context => "/api/transcribe?" + new URLSearchParams(context),
      onText: (text) => {
        if (!active()) return;
        method = "dictated";
        answer = [answer.trimEnd(), text.trim()].filter(Boolean).join(" ").slice(0, 8000);
        reviewed = false;
        repaint();
      },
      onStatus: voiceChanged,
      onError: message => {
        voiceError = message.replaceAll("type your request", "type your answer");
        if (active()) announce("practice-voice-error", voiceError);
      },
    });
    await voice.start({ exercise: result.id, revision: version.revision });
  }

  function leave() {
    if (voiceStatus !== "idle") voice?.cancel();
  }

  function invalidate() {
    if (proposal) {
      proposal = undefined;
      repaint();
    }
  }

  function input(element) {
    if (element.id === "practice-filter") {
      editor.filter = element.value;
      $("practice-material").innerHTML = sources();
    } else if (element.id === "practice-title") editor.title = element.value;
    else if (element.id === "practice-question") {
      editor.question = element.value;
      invalidate();
    } else if (element.id === "practice-answer") {
      answer = element.value;
      reviewed = false;
      $("practice-answer-reviewed").checked = false;
    } else if (element.id === "practice-answer-reviewed") reviewed = element.checked;
    else if (element.id === "practice-rubric-reviewed") editor.reviewed = element.checked;
    else if (element.name === "criterion") {
      editor.include = new FormData(element.form).getAll("criterion").map(Number);
      editor.reviewed = false;
      $("practice-rubric-reviewed").checked = false;
    }
  }

  function change(element) {
    if (element.id !== "practice-version") return;
    clearAnswer();
    choose(Number(element.value));
    repaint();
  }

  async function mutate(action, data) {
    if (pending) return;
    const ticket = sequence;
    const currentEditor = editor;
    pending = true;
    notice = error = "";
    announce("practice-notice", "Working…");
    announce("practice-error", "");
    try {
      const revision = action === "assess_practice" ? version.revision : result.versions?.[0].revision;
      const updated = await request({ action, id: result.id, revision, data });
      if (!active() || ticket !== sequence) return;
      if (action === "preview_practice") {
        if (editor === currentEditor && editor.question === data.question && editor.sources.join(",") === data.sources.join(",")) {
          proposal = updated;
          editor.include = updated.rubric.map((_, index) => index);
          editor.reviewed = false;
          repaint();
        }
        announce("practice-notice", "");
      } else if (path !== updated.id) navigate(href(updated.id));
      else {
        await enter(updated.id, true, action === "assess_practice" ? revision : undefined);
        if (active() && path === updated.id) {
          notice = action === "assess_practice" ? `Attempt ${updated.attempt} saved.` : "Exercise revision saved.";
          announce("practice-notice", notice);
        }
      }
    } catch (failure) {
      if (active() && ticket === sequence) {
        error = failure.message;
        announce("practice-notice", "");
        announce("practice-error", error);
      }
    } finally {
      if (ticket === sequence) pending = false;
    }
  }

  function submit(event) {
    const form = event.target;
    if (!["practice-search", "practice-plan", "practice-save", "practice-answer-form"].includes(form.id)) return false;
    event.preventDefault();
    if (form.id === "practice-search") {
      search = new FormData(form).get("query");
      void enter("all", true);
    } else if (form.id === "practice-plan") {
      void mutate("preview_practice", { question: editor.question, sources: editor.sources });
    } else if (form.id === "practice-save") {
      void mutate("save_practice", {
        title: editor.title, question: editor.question, sources: editor.sources,
        reviewed: editor.reviewed, criteria: editor.include, digests: proposal.packet.map(row => row.digest),
      });
    } else if (voiceStatus === "idle") {
      void mutate("assess_practice", { answer, method, reviewed, retry: retry?.attempt, target: retry?.target });
    }
    return true;
  }

  function click(element) {
    switch (element.dataset.practiceAction) {
      case "dictate": return void dictate();
      case "edit":
        clearAnswer();
        edit();
        break;
      case "cancel-edit":
        editor = proposal = undefined;
        break;
      case "add": {
        const id = $("practice-material").value;
        if (!id) return;
        if (editor.sources.length === 4) return announce("practice-error", "Choose up to four documents.");
        editor.sources = [...editor.sources, id];
        proposal = undefined;
        break;
      }
      case "remove":
        editor.sources = editor.sources.filter(id => id !== element.dataset.id);
        proposal = undefined;
        break;
      case "retry":
        clearAnswer();
        retry = { attempt: Number(element.dataset.attempt), target: Number(element.dataset.target) };
        repaint();
        $("practice-answer")?.focus();
        return;
      case "cancel-retry":
        clearAnswer();
        break;
      default: return;
    }
    repaint();
  }

  return { render, enter, leave, input, change, submit, click };
}
