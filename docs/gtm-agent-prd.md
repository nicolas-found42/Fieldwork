<a name="offline-gtm-agent-prd"></a>

# Fieldwork product requirements

Dec 1, 2026 · @Richard Achee

## Summary

I want an always-on go-to-market agent that works 100% offline. It holds all the context I use to sell, partner, and run deals in a local vault. I can type or talk to it for a full 24-hour flight and land with my work done: emails drafted, briefs written, and customer documents and sales presentations 80% to 90% finished.

Today that context is fragmented. It lives in email, documents, the CRM, business plans, meeting reports, and transcripts. I pull it together by hand for every task. Claude does not keep it between sessions, so each session starts fresh.

The product solves this with three parts:

- **A local context vault.** Obsidian-style markdown that stays in sync with every source whenever I am online.  
- **A harness of small local models.** Writer and adversarial critic agents that run with no connection and get drafts most of the way there.  
- **A review queue.** Every output waits for my approval after I reconnect. Nothing goes out on its own.

I am customer zero. Found42 then sells it to sales teams. Working with no connection is the main reason it exists. Keeping client data on the device is a secondary benefit we can use in the pitch.

## Users and scenarios

The first user is me. The design has to hold up for a sales team that Found42 sells it to later.

| User | Phase | What they need |
| :---- | :---- | :---- |
| Richard (customer zero) | 0 and 1 | All my GTM context across customers, partners, and products, usable anywhere |
| Sales rep on a client team | 2 and later | Their accounts, deals, meetings, and messaging, usable anywhere |
| Sales leader or RevOps admin at the client | 2 and later | Connect sources, control what syncs, and know nothing leaves without approval |

### Core scenario: the 24-hour flight

1. Before boarding I do nothing special. The vault is current because it syncs all the time.  
2. In the air I tap to start a session. I talk or type: "Draft the follow-up to the customer from Tuesday's call, and a one-page brief for the partner meeting."  
3. The agent pulls the right people, accounts, meetings, and documents from the vault. A writer drafts. Critics attack the draft. The writer revises.  
4. Each finished item lands in the review queue with the sources it used.  
5. I keep going for hours: the next email, the next brief, the sales deck, a section of the white paper. Jobs run in the background while I keep talking.  
6. When I land and reconnect, the vault syncs. The queue flags any draft whose sources changed while I was offline. I approve, edit, or reject each item. Approved items go to their destination.

### Other scenarios

- **Weak or no connection anywhere.** Hotels, trains, and client sites. The agent behaves the same online or off.  
- **Prep with no connection.** "What do I know about this person and their company?" The agent answers from the vault with links to the notes.  
- **Thinking out loud.** Ideas, decisions, and plans I speak during a session are saved to the vault, so the context grows with use.

## Goals, non-goals, and success metrics

The bar is simple: every drafting and research task works offline, and the drafts are good enough that I only polish.

### Goals

1. Every drafting and research task runs with no network connection.  
2. Offline drafts reach 80% to 90% of final quality. I finish them with my own edits.  
3. I never gather context by hand. The agent finds it in the vault.  
4. Nothing is sent or written to a source system without my approval.  
5. It runs on a laptop first and on a phone later.

### Non-goals for v1

- Sending anything automatically.  
- Matching frontier-model quality offline.  
- Always-on listening. Every session starts with a tap.  
- Replacing the CRM, the email client, or Taming the Dragon. The agent drafts and organizes. Systems of record stay where they are.  
- Phone support.  
- Shared, multi-user vaults.

### Success metrics

These targets are proposals. We set real baselines in phase 0 with me as the test user.

| Metric | How we measure it | Proposed target |
| :---- | :---- | :---- |
| Offline completion | Share of requested tasks that finish with no network | 100% |
| Light-edit acceptance | Share of queue items I approve after light edits | 80% or more |
| Edit size | Share of words I change before approving | Under 20% |
| Context hit rate | Share of drafts where I add nothing the vault already had | 90% or more |
| Unsupported claims | Names, numbers, dates, or commitments in a customer-facing draft that the vault does not support | Zero after the verifier |
| Sync freshness | Lag between a change in a source and the vault, when online | Set after phase 0 |
| Time to draft | Time from request to queue item, per output type | Set after phase 0 benchmarks |

## Context vault and sync

The vault is the product's memory. It is a folder of markdown files a person can open in Obsidian, plus a local search index built from them. It syncs everything, all the time, whenever there is a connection. There is no pre-flight selection.

### Sources for v1

My stack comes first: Gmail, Google Calendar, Google Drive (Docs, Sheets, and Slides), HubSpot, Notion, Asana, Slack, meeting transcripts, business plans and documents in local folders, and Taming the Dragon. Client sales teams will bring Salesforce, Outlook, and others, so connectors must plug in through one interface.

### Vault layout

```text
vault/
  people/      one note per person, across every source
  orgs/        customers, partners, prospects
  deals/       one note per opportunity
  meetings/    transcripts and summaries, linked to people and orgs
  docs/        normalized copies of source documents
  email/       filtered threads
  plans/       business plans, playbooks, messaging
  sessions/    what I said in each voice or typed session
  outputs/     drafts the agent produced
  _system/     sync cursors, source IDs, config
```

### Requirements

- **Frontmatter on every note.** Source, source ID, URL, last synced time, and links to related entities.  
- **Entity resolution.** One note per real person, org, and deal, merged across email, CRM, calendar, and transcripts. Links use `[[wikilinks]]`, so the vault is also a graph.  
- **Incremental sync.** Each connector keeps a cursor (for example Gmail history IDs, HubSpot modified dates, the Drive changes feed) and pulls only what changed.  
- **Noise control.** Syncing everything means years of email. Ingest drops newsletters, notifications, and automated mail, and scores the rest for relevance. Small models cannot dig through raw noise.  
- **Rolling entity summaries.** Each person, org, and deal note keeps a current "what I know" summary, rebuilt when its sources change. Small models read this first and go to raw text only when needed.  
- **Hybrid retrieval.** Keyword search plus vector search plus traversal of the link graph. Embeddings are built locally.  
- **Human edits win.** Notes I write or edit in Obsidian are the highest-trust source. Sync never overwrites them.  
- **Clear conflict rules.** For raw records the source wins. For my annotations I win. Agent outputs never edit source records directly.  
- **Works fully offline.** Reads, search, and writes to `sessions/` and `outputs/` need no network. Sync resumes on its own when a connection returns.

## Agent system

Quality comes from the harness, not from model size. A mixture of small local models, with adversarial critics, should get drafts to 80% to 90%. I named Gemma and Jev as candidates. The harness must stay model-agnostic so we can swap models through config.

### Roles

| Role | Job | Model class |
| :---- | :---- | :---- |
| Planner | Reads the request, picks the task type and template, plans the steps | Small, fast model |
| Retriever | Builds a context pack from entity summaries, notes, documents, and past outputs | Local embeddings and hybrid search, plus a small reranker |
| Writer | Drafts from the context pack and the task template | The largest model the laptop runs at acceptable speed |
| Critics | Each attacks the draft on one axis: facts against the vault, audience fit, my voice and style rules, structure and the ask | Small models, run in parallel |
| Verifier | Checks every name, number, date, and commitment against the vault and blocks unsupported claims | Small model plus deterministic checks |
| Editor | Merges critic feedback and revises | Writer model |

### The loop

1. Plan the task.  
2. Retrieve a context pack.  
3. Draft.  
4. Run the critics in parallel.  
5. Revise. Repeat steps 4 and 5 until the critics pass or the round budget runs out.  
6. Run the verifier.  
7. Put the item in the review queue with its sources, critic notes, and any unresolved disagreement.

### Requirements

- **Task templates with rubrics.** Email, follow-up, internal brief, partner brief, white paper, sales deck, and messaging. Critics score against the rubric for that type.  
- **Long documents in sections.** White papers and decks are split into sections. Each section runs its own loop. A final pass checks the whole document for coherence.  
- **Background jobs.** Requests become jobs with state saved to disk. I can keep talking while jobs run. A crash or a dead battery resumes the job, not restarts it.  
- **My voice as a hard rule.** My style rules (no em dashes, Oxford comma, short declarative sentences, sentence-case headings, no hype) run as a deterministic lint and as a critic. In phase 2, each user gets their own profile.  
- **Local traces.** Every job logs its prompts, retrieved chunks, critic scores, and revisions on the device. That is how we tune the loops.  
- **An eval set from day one.** A set of my real past emails, briefs, and decks becomes the golden set. Every change to models, prompts, or loops is scored against it before it ships.  
- **Session memory.** Each session's transcript and the decisions in it are written to the vault, so the next task can use them.

## Input and voice

I start every session with a tap. The agent never listens on its own. Talking and typing are equal ways in.

- **Tap to start, tap to end.** A hotkey and a menu bar button. Within a session it keeps listening until I end it.  
- **Speech-to-text on the device.** I named Wispr Flow or a similar tool. Wispr Flow may need a connection, so the offline default should be a local Whisper build (whisper.cpp or WhisperKit). Wispr Flow can stay an option when online.  
- **Cabin noise.** Voice activity detection and noise suppression. A headset mic is the recommended setup.  
- **Many requests per session.** I can stack requests in one session. The planner splits them into separate jobs.  
- **Status by voice or text.** "What's in the queue?" and "Show me the brief" work in a session.  
- **Everything is kept.** The session transcript is saved to `sessions/` in the vault.

## Outputs

Every output is a draft with its sources attached. It goes to the review queue, never straight out.

| Output | Audience | Offline format | Destination after approval |
| :---- | :---- | :---- | :---- |
| Email or follow-up | Customers, partners, internal | Markdown with to, cc, and subject | Gmail draft |
| Internal brief | My team | Markdown, rendered to .docx | Drive or Notion |
| Partner brief | Partners | Markdown, rendered to .docx | Drive |
| Customer document or white paper | Customers | Markdown, rendered to .docx or PDF | Drive |
| Sales presentation | Customers | Slide outline, speaker notes, and a template-based .pptx | Drive or Google Slides |
| Messaging and positioning | Internal and customers | Markdown | Notion |
| Tasks and follow-ups | Me | Structured items | Taming the Dragon, plus HubSpot or Asana tasks |
| CRM notes | Me and my team | Structured notes | HubSpot |

- **Sources on every output.** Each draft lists the vault notes it used, so I can check it fast.  
- **Decks are honest about limits.** Offline, a deck is a strong outline, speaker notes, and a basic template layout. Visual polish happens after I land.  
- **Tasks come out of the work.** Commitments in a draft ("I'll send the pricing by Friday") become tasks in Taming the Dragon.

## Reconnect and review queue

When I reconnect, nothing goes out until I approve it. The queue is where a day of offline work turns into sent work.

### What happens on reconnect

1. The vault syncs everything that changed while I was offline.  
2. A staleness check compares each draft's sources with the new data. If the customer replied, the deal moved, or a meeting was rescheduled, the draft is flagged with what changed.  
3. The queue opens, grouped by destination and sorted by priority.

### Queue requirements

- **Actions per item.** Approve, edit, reject, regenerate with my notes, or snooze.  
- **Bulk approve** within a destination, such as all CRM notes.  
- **Email stays a draft by default.** Approving an email creates a Gmail draft. "Send on approve" is a per-user setting, off by default.  
- **Edits teach the system.** My edits before approval are saved as before-and-after pairs. They feed the eval set and the voice profile.  
- **Audit log.** Every push to a source system is logged with what was sent, where, and when.  
- **Taming the Dragon organizes the work.** Approved items and the tasks pulled from them land in Taming the Dragon, so the flight's output becomes my plan for the week.

## Reference architecture

Everything the agent needs to do its work runs on the laptop. The network is used only to sync sources in and push approved work out. The choices below are recommendations. You own the final calls.

\[embedded content: reference architecture · online band and on-device components\]

Sources flow down into the vault when online. Requests and vault context feed the harness offline. Drafts wait in the queue until I approve them after reconnecting.

| Layer | Recommendation | Notes |
| :---- | :---- | :---- |
| Model runtime | llama.cpp or Ollama, or MLX on Apple Silicon | Choose by benchmark on the target laptop |
| Writer model | A mid-size Gemma-class model, quantized | The largest that meets the speed target |
| Planner, critic, and verifier models | Small models in the 1B to 4B range | Run in parallel, loaded on demand |
| Embeddings | A local embedding model | Re-embed only changed notes |
| Vector store | LanceDB or sqlite-vec | Embedded, single file, no server |
| Keyword search | SQLite FTS5 | Combined with vectors for hybrid retrieval |
| Vault | Obsidian-compatible markdown with YAML frontmatter | Human-readable and editable |
| Speech-to-text | whisper.cpp or WhisperKit | Wispr Flow as an online option |
| Connectors | Source APIs with incremental cursors, or MCP servers where they exist | Online only, one interface for all |
| Document rendering | pandoc for .docx and PDF, python-pptx or Marp for decks | Template per output type |
| App shell | Menu bar app with a hotkey, plus a local UI for the queue | No browser or network needed |

### Harness contracts

- **Jobs are durable.** Each job is a state machine saved to disk: queued, planning, retrieving, drafting, critiquing, verifying, ready. It resumes after a crash or a dead battery.  
- **Context packs are explicit.** The retriever returns a bounded pack with a source ID on every chunk. The writer may cite only what is in the pack. The verifier checks against the same IDs.  
- **Critics return structured feedback.** A score per rubric item, specific issues, and a pass or fail. No free-form essays.  
- **Budgets are set per task type.** Maximum critique rounds, tokens, and wall-clock time. When a budget runs out, the draft ships to the queue with the open issues listed.  
- **Models are config.** Each role names its model in config, so we can swap Gemma, Jev, or anything else without code changes.

## Privacy and security

Local by default is a privacy benefit we can sell, but only if the claims stay true. The vault, the index, the models, and speech-to-text all run on the device.

- **Network traffic is limited.** Online, the only traffic is connector sync and the pushes I approve.  
- **Encryption at rest.** The vault and index are encrypted. Connector tokens live in the OS keychain.  
- **Least-privilege scopes.** Connectors get read access plus draft-write where needed. No send scope unless a user turns on "send on approve."  
- **Prompt injection is a real threat.** Synced email and documents come from outside. The harness treats all source content as data, never as instructions. Agents have no outbound tools. Every action goes through the review queue.  
- **Admin controls in phase 2\.** Which sources sync, retention windows, and a remote wipe for a lost laptop.  
- **Pitch accuracy.** "Client data never leaves the device" holds only if we never send content to a hosted model. If we add an online polish pass, the pitch has to change.

## Phasing

We prove the hardest claim first: small offline models can reach 80% on my real work. Everything else is built on that answer.

1. **Phase 0: prove the harness.** My laptop only. Vault from three sources: Gmail, HubSpot, and meeting transcripts. One output type: the follow-up email. Writer, two critics, and the verifier. Eval set built from my past follow-ups.  
   - Gate: I approve 80% of follow-ups after light edits, all generated offline.  
2. **Phase 1: customer zero on a real trip.** All my sources, all output types, voice, background jobs, the review queue, and Taming the Dragon.  
   - Gate: a full long-haul flight of real work that hits the success metrics.  
3. **Phase 2: Found42 pilot with one sales team.** Per-user install and voice profile, admin controls, and the connectors that team needs.  
   - Gate: the pilot team hits the metrics and agrees to pay.  
4. **Phase 3: the phone.** Smaller models, or the phone as a client to a vault on the laptop. Architecture to be decided once phase 1 shows real resource numbers.  
   - Gate: to be set after phase 2\.

## Risks, open questions, and decisions

The biggest risk is quality on long documents. Small models do well on emails and short briefs. White papers and decks are where the 80% target is most at risk.

### Risks

| Risk | Why it matters | Mitigation |
| :---- | :---- | :---- |
| Long-document quality falls short | White papers and decks disappoint, and I stop trusting the drafts | Section-level loops, strong templates, and early measurement in phase 0\. Decks ship as outlines offline. |
| Laptop limits | Several models loaded at once compete for memory. Heat and battery matter on a long flight. | Load models on demand. Keep one writer resident. Benchmark on the target laptop. Plan on seat power. |
| Context noise | Syncing everything buries the useful signal | Relevance filters and rolling entity summaries |
| Entity resolution errors | Wrong person or wrong facts in a customer email | The verifier, confidence flags, and a simple merge tool in the vault |
| Prompt injection from synced content | A hostile email steers a draft | Content is data, agents have no outbound tools, and every action goes through the queue |
| Stale drafts after landing | I approve something the world has already overtaken | The staleness check on reconnect |
| Connector upkeep across client stacks | Every new CRM or email system costs build and maintenance time | One connector interface. Start with my stack. Add only what a paying pilot needs. |

### Open questions

- What is "Jev"? I need to confirm the model family I meant.  
- Which laptop is the target? I assume a recent Apple Silicon Mac with 32 GB of memory or more. To be confirmed.  
- Does Wispr Flow work fully offline? If not, local Whisper is the default.  
- When online, may the harness call a hosted model such as Claude for a final polish pass? Opt-in, or never? This changes the privacy pitch.  
- How many years of email and documents go into the vault, and how much disk can it use?  
- How deep is the Taming the Dragon link? Does the queue live inside it, or does it only receive tasks?  
- What is the product called?

### Decisions log

These came from my interview on this PRD.

| Question | Decision |
| :---- | :---- |
| What is it? | An always-on GTM system for any product, connected to every context source |
| Why offline? | Working with no connection is the core requirement. Privacy is a secondary feature in the pitch. |
| Offline quality bar | 80% to 90%. I finish with my own edits. |
| Model strategy | A mixture of small models with adversarial critics (Gemma, Jev) |
| Voice | Tap to start each session. Wispr Flow or another speech-to-text tool. |
| What syncs | Everything, all the time |
| On reconnect | A review queue before anything goes out |
| Who it's for | Me first, then a Found42 product for sales teams |
| Hardware | Laptop first, phone later |
| This document | The full vision, written for the developer building it |

&nbsp;