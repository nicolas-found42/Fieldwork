import { VoiceSession } from "./voice-session.js";

const formats = { fiction: "Fiction", script: "Script", game: "Game narrative" };
const kinds = { character: "Character", location: "Location", timeline: "Timeline" };

export function createStudio({ esc, top, stamp, active, repaint, navigate, canDictate, microphoneBusy }) {
  let path, story, scene, branch, editor, comparing = "", fact = null, sequence = 0;
  let pending = false, dirty = false, query = "", notice = "", error = "", voice, voiceState = "idle";
  const $ = id => document.getElementById(id);
  const url = id => "#studio/" + id;

  async function request(data, params) {
    const response = await fetch(params ? "/api/studio?" + new URLSearchParams(params) : "/api/action", data
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) }
      : { cache: "no-store" });
    const json = await response.json();
    if (!response.ok) throw Error(json.error || "Could not open Studio.");
    return json;
  }

  function select(sceneId, branchId) {
    leave();
    scene = story?.scenes?.find(row => row.id === sceneId) || story?.scenes?.[0];
    branch = scene?.branches.find(row => row.id === (branchId || scene.chosen));
    editor = branch ? { title: branch.title, body: branch.body, references: [...branch.references] } : undefined;
    comparing = "";
    dirty = false;
  }

  async function enter(next = "all", force = false, selection) {
    if (path === next && !force) return;
    const ticket = ++sequence;
    path = next;
    story = scene = branch = editor = undefined;
    comparing = "";
    fact = null;
    error = notice = "";
    leave();
    pending = dirty = false;
    if (next === "new") return;
    try {
      const saved = await request(null, next === "all" ? { query } : { id: next });
      if (ticket !== sequence) return;
      story = saved;
      select(selection?.scene, selection?.branch);
    } catch (failure) {
      if (ticket === sequence) error = failure.message;
    }
    if (active() && ticket === sequence) repaint();
  }

  function listing() {
    return `<section class="panel studio-panel"><h2>Saved stories</h2>
      <a class="action primary" href="#studio/new">New story</a>
      <form id="studio-search" class="settings-form">
        <label for="studio-query">Find a story by name</label>
        <input type="search" id="studio-query" name="query" maxlength="160" value="${esc(query)}">
        <button class="secondary" type="submit">Find stories</button>
      </form>
      ${story.records.map(row => `<article class="box-row"><h3><a href="${url(row.id)}">${esc(row.title)}</a></h3>
        <p class="meta">Updated ${esc(stamp(row.updated))}</p></article>`).join("") || '<p class="hint">No saved stories match.</p>'}
      ${story.more ? '<p class="hint">Use a story name to narrow these results.</p>' : ""}
    </section>`;
  }

  function options(values, selection) {
    return Object.entries(values).map(([key, label]) =>
      `<option value="${esc(key)}" ${key === selection ? "selected" : ""}>${esc(label)}</option>`).join("");
  }

  function storyForm() {
    return `<section class="panel studio-panel"><h2>Story details</h2>
      <form id="studio-story" class="settings-form">
        <label for="studio-title">Story name</label>
        <input id="studio-title" name="title" maxlength="160" value="${esc(story?.title)}" required>
        <label for="studio-format">Writing format</label>
        <select id="studio-format" name="format">${options(formats, story?.format || "fiction")}</select>
        <button type="submit" class="primary">Save story</button>
      </form>
      ${story ? `<p><a class="action secondary" download href="/api/studio-export?${esc(new URLSearchParams({
        id: story.id, revision: story.revision,
      }))}">Download selected scenes</a></p>` : ""}
    </section>`;
  }

  function sceneOutline() {
    return `<section class="panel studio-panel"><h2>Scene order</h2>
      ${story.scenes.length ? `<ol>${story.scenes.map((row, index) => `<li class="box-row">
        <button type="button" class="quiet" data-studio-action="open-scene" data-id="${esc(row.id)}"
          aria-pressed="${scene?.id === row.id}">${esc(row.title)}</button>
        <span class="meta"> · ${esc(row.branches.find(item => item.id === row.chosen)?.title)}</span>
        <div class="wrap">
          ${index > 0 ? `<button type="button" class="small quiet" data-studio-action="move-scene" data-id="${esc(row.id)}"
            data-shift="-1" aria-label="Move ${esc(row.title)} earlier">Move earlier</button>` : ""}
          ${index + 1 < story.scenes.length ? `<button type="button" class="small quiet" data-studio-action="move-scene" data-id="${esc(row.id)}"
            data-shift="1" aria-label="Move ${esc(row.title)} later">Move later</button>` : ""}
        </div></li>`).join("")}</ol>` : '<p class="hint">Add a scene to start the story.</p>'}
      <form id="studio-add-scene" class="settings-form">
        <label for="studio-new-scene">New scene name</label>
        <input id="studio-new-scene" name="title" maxlength="160" required>
        <button type="submit" class="secondary">Add scene</button>
      </form>
    </section>`;
  }

  function refs() {
    if (!story.facts.length) return '<p class="hint">Add a story fact to make it available to this branch.</p>';
    return `<fieldset><legend>References selected for this branch</legend>
      ${story.facts.map(row => `<label class="check-row"><input type="checkbox" name="reference" value="${esc(row.id)}"
        ${editor.references.includes(row.id) ? "checked" : ""}><span>${esc(row.name)} · ${row.approved ? "Approved canon" : "Suggestion"}</span></label>`).join("")}</fieldset>`;
  }

  function review() {
    const report = branch.review;
    if (!report) return "";
    return `<section class="box-row"><h3>Continuity findings</h3>
      <p class="meta">${esc(report.method || "Passage checks")} · ${esc(stamp(report.checked))}</p>
      ${branch.review_current ? "" : '<p class="hint">The text or selected references changed. Review this branch again.</p>'}
      ${report.findings.map(row => `<article class="box-row">
        <p><strong>${row.certainty === "uncertain" ? "Uncertain" : "Potential contradiction"}${branch.dismissed.includes(row.id) ? " · Dismissed" : ""}</strong>
          · ${esc(row.subject)}</p>
        <p>${esc(row.description)}</p>
        <p class="meta">Scene passage</p><blockquote>${esc(row.passage)}</blockquote>
        <p class="meta">Approved story fact</p><blockquote>${esc(row.reference)}</blockquote>
        ${branch.review_current && !branch.dismissed.includes(row.id) ? `<button type="button" class="small quiet" data-studio-action="dismiss"
          data-id="${esc(row.id)}">Dismiss concern</button>` : ""}
      </article>`).join("") || '<p class="hint">No concern was identified in the selected references.</p>'}
    </section>`;
  }

  function sceneEditor() {
    if (!scene || !branch) return "";
    const compare = scene.branches.find(row => row.id === comparing);
    const parent = scene.branches.find(row => row.id === branch.parent);
    return `<section class="panel studio-panel"><h2>${esc(scene.title)}</h2>
      <details class="box-row"><summary>Rename scene</summary>
        <form id="studio-rename-scene" class="settings-form">
          <label for="studio-scene-name">Scene name</label>
          <input id="studio-scene-name" name="title" maxlength="160" value="${esc(scene.title)}" required>
          <button class="secondary" type="submit">Save scene name</button>
        </form>
      </details>
      <div class="settings-form"><label for="studio-branch">Branch to edit</label><select id="studio-branch">
        ${options(Object.fromEntries(scene.branches.map(row => [row.id, row.title])), branch.id)}</select>
      </div>
      <p class="meta">${branch.origin === "local model" ? "Generated locally" + (branch.edited ? " · Author edited" : "") : "Author draft"}
        ${parent ? " · Based on " + esc(parent.title) : ""}</p>
      <p>${scene.chosen === branch.id ? "Selected for export" : '<button type="button" class="secondary" data-studio-action="choose">Use this branch for export</button>'}</p>
      ${scene.branches.length > 1 ? `<div class="settings-form"><label for="studio-compare">Compare with another branch</label>
        <select id="studio-compare">${options(Object.fromEntries([["", "No comparison"],
          ...scene.branches.filter(row => row.id !== branch.id).map(row => [row.id, row.title])]), comparing)}</select></div>` : ""}
      <div class="studio-comparison${compare ? " is-comparing" : ""}">
        <form id="studio-branch-form" class="settings-form">
          <label for="studio-branch-name">Branch name</label>
          <input id="studio-branch-name" maxlength="160" value="${esc(editor.title)}" required>
          <label for="studio-body">Scene text</label>
          <textarea id="studio-body" maxlength="12000" rows="12">${esc(editor.body)}</textarea>
          ${canDictate() && VoiceSession.available() ? `<button type="button" class="secondary" id="studio-voice" data-studio-action="dictate">
            ${voiceState === "idle" ? "Dictate scene" : "Stop microphone"}</button><p class="meta" id="studio-voice-status" role="status"></p>` : ""}
          ${refs()}
          <button type="submit" class="primary" id="studio-save-branch" ${voiceState !== "idle" ? "disabled" : ""}>Save branch</button>
        </form>
        ${compare ? `<section class="box-row"><h3>${esc(compare.title)}</h3><p class="preserve">${esc(compare.body || "This branch is empty.")}</p></section>` : ""}
      </div>
      <details class="box-row"><summary>Create an alternative</summary>
        <form id="studio-fork" class="settings-form">
          <label for="studio-fork-name">Alternative name</label>
          <input id="studio-fork-name" name="title" maxlength="160" required>
          <button type="submit" class="secondary">Copy into alternative</button>
        </form>
      </details>
      <details class="box-row"><summary>Draft an alternative with the local writer</summary>
        <form id="studio-generate" class="settings-form">
          <label for="studio-model-name">Generated branch name</label>
          <input id="studio-model-name" name="title" maxlength="160" required>
          <label for="studio-guidance">Drafting instructions</label>
          <textarea id="studio-guidance" name="guidance" maxlength="1600" rows="3" required></textarea>
          <button type="submit" class="secondary">Generate alternative</button>
        </form>
      </details>
      <div class="wrap">
        <button class="secondary" type="button" data-studio-action="review">Review continuity</button>
        <button class="secondary" type="button" data-studio-action="review-model">Review with local model</button>
      </div>${review()}
    </section>`;
  }

  function references() {
    return `<section class="panel studio-panel"><h2>Story references</h2>
      ${story.facts.map(row => `<details class="box-row"><summary>${esc(row.name)} · ${esc(kinds[row.kind])}
        · ${row.approved ? "Approved canon" : "Suggestion"}</summary>
        <blockquote>${esc(row.claim)}</blockquote>
        <p class="meta">${row.origin.kind === "author" ? "Author entry" : "From " + esc(row.origin.scene_title + " · " + row.origin.branch_title)}</p>
        ${row.origin.quote ? `<blockquote>${esc(row.origin.quote)}</blockquote>` : ""}
        ${row.approved ? `<p class="meta">Approved ${esc(stamp(row.approved))}</p>` : ""}
        <div class="wrap">
          <button class="secondary small" type="button" data-studio-action="canon" data-id="${esc(row.id)}"
            data-approve="${!row.approved}">${row.approved ? "Return to suggestions" : "Approve as canon"}</button>
          <button class="quiet small" type="button" data-studio-action="edit-fact" data-id="${esc(row.id)}">Edit reference</button>
        </div>
      </details>`).join("") || '<p class="hint">No story references saved.</p>'}
      <form id="studio-reference" class="settings-form">
        <label for="studio-ref-kind">Reference type</label>
        <select id="studio-ref-kind" name="kind">${options(kinds, fact?.kind || "character")}</select>
        <label for="studio-ref-name">Reference name</label>
        <input id="studio-ref-name" name="name" maxlength="120" value="${esc(fact?.name)}" required>
        <label for="studio-claim">Story fact</label>
        <textarea id="studio-claim" name="claim" maxlength="600" rows="3" required>${esc(fact?.claim)}</textarea>
        <label for="studio-counterexample">Conflicting phrase (optional)</label>
        <input id="studio-counterexample" name="counterexample" maxlength="240" value="${esc(fact?.counterexample)}">
        ${branch && !fact ? `<label for="studio-origin">Exact passage from the open branch (optional)</label>
          <textarea id="studio-origin" name="quote" maxlength="600" rows="2"></textarea>` : ""}
        <button class="secondary" type="submit">${fact ? "Save revised suggestion" : "Save suggestion"}</button>
        ${fact ? '<button class="quiet" type="button" data-studio-action="cancel-fact">Cancel reference edit</button>' : ""}
      </form>
    </section>`;
  }

  function render() {
    return top(story?.title || "Studio", "Write scenes, compare branches, and review the story facts you choose.")
      + `${path !== "all" ? '<p><a href="#studio">All stories</a></p>' : ""}
      <p id="studio-notice" role="status">${esc(notice)}</p><p id="studio-error" class="request-error" role="alert">${esc(error)}</p>
      ${path === "new" ? storyForm() : story ? (path === "all" ? listing() : storyForm() + sceneOutline() + sceneEditor() + references())
      : error ? "" : '<p>Loading Studio…</p>'}`;
  }

  const announce = (key, contents) => $(key)?.replaceChildren(contents);
  function saved() {
    if (!dirty && voiceState === "idle") return true;
    announce("studio-error", voiceState === "idle" ? "Save the open branch before continuing." : "Finish dictation and save the open branch before continuing.");
    return false;
  }

  function lockEditor(locked) {
    for (const input of $("studio-branch-form")?.elements || []) {
      input.disabled = locked || (input.id === "studio-save-branch" && voiceState !== "idle");
    }
    if ($("studio-branch")) $("studio-branch").disabled = locked;
  }

  async function mutate(action, data, complete) {
    if (pending || (action !== "save_scene_branch" && !saved())) return;
    const ticket = sequence;
    const last = { scene: scene?.id, branch: branch?.id };
    pending = true;
    lockEditor(true);
    notice = error = "";
    announce("studio-error", "");
    announce("studio-notice", action === "generate_scene" || action === "review_scene_model" ? "Working with the local model…" : "Working…");
    try {
      const result = await request({ action, id: story?.id, revision: story?.revision, data });
      if (!active() || ticket !== sequence) return;
      if (path === "new") navigate(url(result.id));
      else {
        await enter(result.id, true, { scene: result.scene || last.scene, branch: result.branch || last.branch });
        if (!active() || path !== result.id) return;
        notice = complete;
        announce("studio-notice", notice);
      }
    } catch (failure) {
      if (active() && ticket === sequence) {
        error = failure.message;
        announce("studio-error", error);
        announce("studio-notice", "");
      }
    } finally {
      if (ticket === sequence) {
        pending = false;
        lockEditor(false);
      }
    }
  }

  function action(action, data, message) {
    return mutate(action, { scene: scene?.id, branch: branch?.id, ...data }, message);
  }

  function submit(event) {
    const form = event.target;
    const actions = {
      "studio-story": ["save_story", "Story saved."],
      "studio-add-scene": ["add_scene", "Scene added."],
      "studio-rename-scene": ["rename_scene", "Scene name saved."],
      "studio-fork": ["fork_scene", "Alternative saved."],
      "studio-generate": ["generate_scene", "Local draft saved as an alternative."],
      "studio-branch-form": ["save_scene_branch", "Branch saved."],
      "studio-reference": ["save_story_fact", "Story suggestion saved."],
    };
    const target = actions[form.id];
    if (form.id !== "studio-search" && !target) return false;
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(form));
    if (form.id === "studio-search") {
      query = fields.query;
      void enter("all", true);
    } else if (form.id === "studio-branch-form") {
      if (voiceState === "idle") void action(target[0], editor, target[1]);
    } else if (form.id === "studio-reference") {
      void action(target[0], { ...fields, fact: fact?.id, branch: fields.quote ? branch?.id : undefined }, target[1]);
    } else {
      void action(target[0], { ...fields, references: editor?.references }, target[1]);
    }
    return true;
  }

  function input(element) {
    if (element.id === "studio-body") editor.body = element.value;
    else if (element.id === "studio-branch-name") editor.title = element.value;
    else if (element.name === "reference") editor.references = new FormData(element.form).getAll("reference");
    else return;
    dirty = true;
  }

  function change(element) {
    if (element.id === "studio-compare") {
      comparing = element.value;
      repaint();
    } else if (element.id === "studio-branch") {
      if (!saved()) {
        element.value = branch.id;
        return;
      }
      select(scene.id, element.value);
      repaint();
    }
  }

  function leave() {
    if (voiceState !== "idle") voice?.cancel();
  }

  async function dictate() {
    if (voiceState !== "idle") return voice?.stop({ reportEmpty: true });
    if (microphoneBusy()) {
      announce("studio-error", "Stop the active Sales & Market dictation first.");
      return;
    }
    announce("studio-error", "");
    voice ||= new VoiceSession({
      endpoint: context => "/api/transcribe?" + new URLSearchParams(context),
      onText: transcript => {
        if (!active() || !editor) return;
        editor.body = [editor.body.trimEnd(), transcript.trim()].filter(Boolean).join("\n").slice(0, 12000);
        dirty = true;
        if ($("studio-body")) $("studio-body").value = editor.body;
      },
      onStatus: ({ state }) => {
        voiceState = state;
        const text = {
          idle: "Review the transcript in Scene text before saving.",
          starting: "Requesting microphone access…",
          listening: "Microphone on.",
          processing: "Transcribing on this device…",
          stopping: "Finishing dictation…",
        }[state];
        if (!active()) return;
        announce("studio-voice-status", text);
        if ($("studio-voice")) $("studio-voice").textContent = state === "idle" ? "Dictate scene" : "Stop microphone";
        if ($("studio-save-branch")) $("studio-save-branch").disabled = state !== "idle";
      },
      onError: message => announce("studio-error", message.replaceAll("type your request", "type the scene")),
    });
    await voice.start({ story: story.id, revision: story.revision });
  }

  function click(element) {
    const key = element.dataset.id;
    switch (element.dataset.studioAction) {
      case "open-scene":
        if (saved()) { select(key); repaint(); }
        break;
      case "move-scene": return void action("move_scene", { scene: key, shift: Number(element.dataset.shift) }, "Scene order saved.");
      case "canon": return void action("set_story_canon", { fact: key, approved: element.dataset.approve === "true" }, "Canon choice saved.");
      case "choose": return void action("choose_scene_branch", {}, "Branch selected for export.");
      case "review": return void action("review_scene", {}, "Continuity review saved.");
      case "review-model": return void action("review_scene_model", {}, "Local continuity review saved.");
      case "dismiss": return void action("dismiss_continuity", { finding: key }, "Continuity concern dismissed.");
      case "dictate": return void dictate();
      case "edit-fact":
        fact = story.facts.find(row => row.id === key);
        repaint();
        $("studio-ref-name")?.focus();
        break;
      case "cancel-fact":
        fact = null;
        repaint();
        break;
      default: break;
    }
  }

  return { enter, leave, render, submit, input, change, click };
}
