# Offline GTM prototype evidence

This page records prototype research and earlier development checks. For current usage and the latest measured build, see the [documentation](index.md), [harness reference](reference.md), and [offline acceptance report](workspace-review/offline-acceptance.md).

## Judgment engine

Three research assignments covered Jev availability, local writing, and speech input. All three returned findings. External probes used public documentation and fictional content. The product brief, vault, human edits, and recorded voice sessions remain outside the fixture-preparation input path.

TypeSafe documents Jev as a typed decision model. OpenRouter provides its Decisions API. A public on-device release of the requested Jev 1.14 weights was unverified in the sources inspected. Ollama documents other local models that implement decision interfaces. Exact replay lets this prototype work on a flight while preserving the identity of the judgment engine. [TypeSafe documentation](https://docs.typesafe.ai/llms.txt) · [OpenRouter Jev guide](https://openrouter.ai/docs/guides/community/jev) · [Ollama decision models](https://docs.ollama.com/capabilities/decision)

The bundled 65 synthetic requests returned revision `typesafe/jev-1.14-20261014` for the pinned `typesafe/jev-1.14` request. They include Noul and Choice answers, totaling 54,851 input and 7,677 output tokens in the retained receipts. These counts exclude development probes. The application checks model identity, answer keys, types, and distributions before applying its policy. [Recorded requests and answers](../fixtures/jev.json) · [Decision definitions](../judgments.py)

## Local generation and speech

Ollama 0.40.19 generated eight first drafts using the installed Q4_K_M Qwen3 0.6B model on this Mac. One Fenwick draft assigned the day-shift trial to the sender. The fixture records preserve those mistakes so critic and verifier behavior is inspectable. A fresh loopback writer run on the original Fenwick follow-up proceeded through revision to the review queue. [Local writer records](../fixtures/local-writer.json) · [Ollama generation API](https://docs.ollama.com/api/generate)

MLX Whisper 0.4.3 accepts a local model directory. With the Base English weights cached and Hugging Face offline mode enabled, a synthetic WAV transcribed exactly as “Draft the follow-up email.” A headless browser recording of the looping test audio yielded “draft the follow up email draft”. The interface lets the user correct the text before starting a job. Cabin noise and a physical microphone were outside this check. [MLX Whisper](https://github.com/ml-explore/mlx-examples/tree/main/whisper) · [Local speech adapter](../voice.py)

## Synthetic evaluation

The standard-length fixture matrix below was exercised offline. Ready means the verifier cleared the draft for human review. A reviewer must acknowledge outstanding critic findings individually. Three cases remained blocked. These observations measure the behavior of the shipped fixture set. Human acceptance and edit distance remain unmeasured.

| Account and source snapshot | Follow-up email | Internal brief |
| --- | --- | --- |
| Fenwick, original | Ready, grounding critic flagged | Ready |
| Fenwick, customer reply | Ready, grounding critic flagged | Blocked on recipient identity |
| Larkspur, original | Blocked on action ownership | Blocked on ownership and recipient identity |
| Larkspur, customer reply | Ready, audience and grounding critics flagged | Ready |

The regression suite prohibits socket connections on the recorded-writer path. It covers crash recovery from a persisted checkpoint, unknown requests, edit invalidation, locally edited files, stale-source rejection, bulk rollback, and idempotent approval. Browser walkthroughs exercised both recorded first drafts and fresh local Ollama generation. Each covered offline drafting, stale-source comparison after reconnect, regeneration, and approval into the two mock destinations. A narrow mobile viewport check found no horizontal document overflow. Real account authorization, delivery, and a 24-hour session remain untested. [Regression tests](../tests/test_desk.py)

Jev checked the anonymized synthetic test results. The full project diff stayed in the local workspace for review.

## Laptop PRD implementation evidence

The writing evaluations distinguish three questions. Did the draft use the relevant part of the conversation? Does each citation support the claim it accompanies? Did the rewrite retain the owner, uncertainty, and conditions a seller needs? QMSum studied selecting relevant meeting passages before summarizing them. ALCE evaluated citation quality alongside answer quality. TofuEval documented factual mistakes in dialogue summaries and limitations of model-based checks. These findings informed Fieldwork’s tests for a changed speaker, a strengthened commitment, and a dropped condition. The seller’s own edits still determine whether the writing meets the product target. [QMSum](https://aclanthology.org/2021.naacl-main.472/) · [ALCE](https://aclanthology.org/2023.emnlp-main.398/) · [TofuEval](https://arxiv.org/abs/2402.13249) · [Knowledge Garden issue 34](https://github.com/nicolas-found42/knowledge-garden/issues/34)

The earlier measurements above describe the original prototype. This review used fictional provider records and disposable workspaces. Native storage, native input, and export formats each had a dedicated research assignment. All three returned implementation evidence.

- macOS supports encrypted read/write disk images. The laptop implementation uses an APFS sparse bundle and stores the generated unlock secret in the local Keychain. A throwaway keychain and encrypted image exercised create, unlock, exclusive access, rejection of an incorrect passphrase, detach, and reopen. [Apple Disk Utility](https://support.apple.com/guide/disk-utility/create-a-disk-image-dskutl11888/mac) · [Apple Keychain Services](https://developer.apple.com/documentation/security/using-the-keychain-to-manage-user-secrets)
- The menu bar shell uses AppKit and an embedded WKWebView. Web Audio processes utterances, and FFmpeg and locally cached Whisper weights provide on-device transcription. A headless Chromium fake microphone drove two utterances across a navigation change. Physical microphone behavior in cabin noise and delivery of the global shortcut by WindowServer still need real-device observation. [Apple NSStatusBar](https://developer.apple.com/documentation/appkit/nsstatusbar) · [Web Audio worklet specification](https://webaudio.github.io/web-audio-api/#AudioWorkletProcessor)
- Offline document rendering uses local ZIP/XML packages. Editable PowerPoint slides include speaker-note parts. Headless LibreOffice opened the generated DOCX and PPTX and retained notes on a presentation round trip. The portable PDF writer uses WinAnsi fonts, with DOCX available for wider character coverage. [WordprocessingML document structure](https://learn.microsoft.com/en-us/office/open-xml/word/structure-of-a-wordprocessingml-document) · [PresentationML structure](https://learn.microsoft.com/en-us/office/open-xml/presentation/structure-of-a-presentationml-document) · [Notes slides](https://learn.microsoft.com/en-us/office/open-xml/presentation/working-with-notes-slides) · [PDF 1.7 reference](https://opensource.adobe.com/dc-acrobat-sdk-docs/pdfstandards/PDF32000_2008.pdf)
- Ollama exposes installed model identities over its local API and accepts schema-constrained responses. Fieldwork restricts inference to loopback. The fixture path continues to work with sockets disabled. [Local model list](https://docs.ollama.com/api/tags) · [Generation API](https://docs.ollama.com/api/generate)

## Phase 1 harness and golden examples

The Phase 1 experiment configured local models separately for planning, reranking, writing, criticism, verification, and editing. This example pins the writer to Qwen for that experiment. Current workspace launch modes and settings are in the [reference](reference.md). The app checks local model metadata, uses a fixed loopback address, rejects redirects, and keeps deterministic source and voice checks in the approval path. The decision adapters use the Ollama schema field and validate the returned role fields. [Generate API](https://docs.ollama.com/api/generate) · [Installed models and digests](https://docs.ollama.com/api/tags) · [Structured outputs](https://docs.ollama.com/capabilities/structured-outputs)

```json
{
  "roles": {
    "planner": "rules-v1",
    "retriever": "hybrid-v1",
    "writer": "ollama:qwen3:0.6b",
    "critics": "rubrics-v1",
    "verifier": "grounded-v1",
    "editor": "extractive-v1"
  },
  "budgets": {
    "deck": {"rounds": 3, "tokens": 5400, "seconds": 24}
  }
}
```

Every listed role can also select `ollama:qwen3:0.6b` or a different compatible model installed on the laptop. Configure optional `model_digests` by exact Ollama tag to pin other models. Desktop critics run independent checks concurrently. The role contract was exercised with a synthetic structured response from the installed Qwen model and mocked response errors. Full multi-model runtime and its memory use during a flight remain unmeasured. [Harness and role dispatch](../harness.py) · [Loopback model adapter](../local_writer.py)

Run `python3 -m harness` for the bundled synthetic golden set. The eight examples exercise every output type, source cues, and holdout edits that add unsupported names, numbers, dates, or commitments. Supply a private fixture with `python3 -m harness --eval /absolute/path/to/examples.json`. Each row accepts `name`, `account`, `kind`, `prompt`, and an optional inline `sources` list of the local vault records. Optional `required`, `reject`, and `reference` fields record content expectations, negative edits, and edited comparison copy. Add `--data /absolute/path/to/workspace` to evaluate that workspace’s model configuration. Keep real customer fixtures on the laptop. [Fictional golden cases](../fixtures/harness-eval.json)

All eight fixture cases met their assertions. The historical CLI reference comparison was 47.2% and included differences in formatting and citations. The [follow-up protocol](followup-quality.md) measures edits to customer-visible copy using blind editorial review. Customer acceptance, draft quality on Richard’s historical examples, and the 24-hour gate still require observed results from the intended user and hardware.

## Personal workspace implementation and Knowledge Garden research

For the December 3 workspace implementation, the research covered Knowledge Garden main `6591f616`, all 37 issue titles, 16 focused issue bodies, and 29 relevant comments. Eleven issues were open and 26 were closed. Its implementation supplied precedents for the following decisions.

- Keep a local embedding index keyed by stable chunk identity, model revision, and content digest. Fieldwork uses an installed Ollama MiniLM model. In a disposable three-note corpus, the keyword-only path found no match for a fire-resistance paraphrase with no shared search tokens. The local embedding path retrieved the construction specification. The unrelated query returned no result. [Garden ADR 0006](https://github.com/nicolas-found42/knowledge-garden/blob/6591f616e521d8ba1235b4022af2954662f85f02/docs/adr/0006-local-meaning-search-runtime-and-index.md) · [Garden issue 19](https://github.com/nicolas-found42/knowledge-garden/issues/19)
- Keep the previous complete source snapshot when a fetch fails. Recheck source generation and authorization scope before publishing fetched records and the next cursor. Fieldwork fetches outside the desk lock. A human-edited projection is preserved separately from provider changes. [Garden ADR 0008](https://github.com/nicolas-found42/knowledge-garden/blob/6591f616e521d8ba1235b4022af2954662f85f02/docs/adr/0008-rebuild-derived-stores-through-a-resumable-stage.md) · [Garden issue 6](https://github.com/nicolas-found42/knowledge-garden/issues/6)
- Freeze expected coverage and forbidden claims before generation. Inspect ownership, dates, and qualifications as well as source IDs. Keep synthetic model checks distinct from seller approvals and installed-device field evidence. [Garden quality issue](https://github.com/nicolas-found42/knowledge-garden/issues/34) · [Garden installed-lifecycle issue](https://github.com/nicolas-found42/knowledge-garden/issues/80) · [Fieldwork evaluation protocol](golden-evaluation.md)

The first browser review used an isolated copy of the original demo. Subsequent captures exercised a new personal workspace with a fictional local folder and a saved decision. The review found that raw Markdown note IDs overwhelmed the draft text. The revised screen renders numbered citations, opens the source note, and restores focus to the citation on return. A Word brief was downloaded from that screen. Approving it with no provider account created separate pending deliveries to Drive and Taming the Dragon. [Browser screenshots](workspace-review/README.md)

A second pass checked the stated purpose in all 37 issue bodies against the complete 56-comment issue inventory. The comparison and navigation issues support keeping a reviewer's place when inspecting a source. The knowledge-gap issue distinguishes missing evidence from an unsupported claim, a distinction Fieldwork also uses in its factual audits. [Comparing source passages](https://github.com/nicolas-found42/knowledge-garden/issues/23) · [Inspecting knowledge gaps](https://github.com/nicolas-found42/knowledge-garden/issues/24) · [Preserving navigation context](https://github.com/nicolas-found42/knowledge-garden/issues/32)

Runtime inference stays on the device. Development checks used the pinned hosted Jev against public material or synthetic fixtures. In a synthetic evidence test it distinguished supported, contradicted, and unrelated claims. A borderline authorization inference split its probability between contradiction and insufficient evidence. Fieldwork keeps action authorization in code. [TypeSafe citation checks](https://docs.typesafe.ai/cookbooks/citation_check.md) · [OpenRouter Jev](https://openrouter.ai/docs/guides/community/jev)

The desktop voice test used synthesized speech, and administrative revocation used a disposable encrypted image. Cloud adapter tests exercised provider-shaped fixtures. Live account authorization, actual delivery, physical cabin dictation, a seller’s light-edit rate, and commercial pilot acceptance require separate evidence. [Source setup and API coverage](connect-account-sources.md) · [Managed workspaces](managed-pilot.md)


### Laptop measurements

Development ran on an Apple M5 Pro with 48 GiB of unified memory. In the third fictional cohort, the application recorded the following time per request for one case of each kind. Each case started with its own four or five source records. These readings include retrieval and the job loop. [Frozen generation receipts and replay instructions](workspace-review/offline-evaluation.zip)

| Follow-up | Internal brief | Partner brief | White paper | Sales deck | Messaging | Tasks | CRM note |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 27.7 s | 14.4 s | 12.1 s | 54.3 s | 46.2 s | 17.0 s | 8.1 s | 10.2 s |

A synthetic local provider supplied 10,000 short records across 100 organizations. Initial import and entity projection took 3.05 seconds, a no-change pass took 0.001 seconds, and a one-record update took 1.66 seconds. A full evidence read took 0.82 seconds. The process peaked at 183 MiB during the import benchmark. A separate 6,000-note, 90-draft desktop check reduced the payload for a changed workspace from 19.2 MB to 3.25 MB by loading source notes and traces on demand. Unchanged polls returned an empty body with a median response time of 11.7 milliseconds. These measurements use synthetic records and exclude real provider latency.

The macOS personal workspace opened from its encrypted image and preserved the nine provider setups without account credentials. The synthetic QA workspace exported editable Word and PowerPoint files that LibreOffice opened successfully. [Workspace screenshots](workspace-review/README.md) · [Synthetic editorial audits](workspace-review/offline-acceptance.md)

The Word brief and PowerPoint slide were rendered and inspected in the in-app browser. An editor could select a named source, insert a numbered citation, save the correction, and open that source from the draft or its edit history. Saving a private evaluation set from Activity preserved the approved brief and its evidence in an owner-only file inside the vault. [Rendered brief](workspace-review/15-word-partner-brief.jpg) · [Rendered slide](workspace-review/16-powerpoint-current-workflow.jpg) · [Citation editor](workspace-review/19-readable-citation-editor.jpg) · [Saved evaluation set](workspace-review/17-private-review-set.jpg)

Activity's word-edit count uses an exact word-level edit distance. A 950-word pair with 106 changes took 131 milliseconds with the operation-by-operation alignment and 1.25 milliseconds with the bit-vector count. Both methods agreed on 14,641 short pairs and 100 longer pairs. The detailed offline evaluation also records substitutions, insertions, and deletions. [Myers’s bit-vector algorithm](https://doi.org/10.1145/316542.316550)

## Jev for development reviews

The development audit uses the linked study’s [citation check](https://github.com/WeBuildDatabases/jev-job-by-job/blob/78738f4c79833fa3bb14fd673268af1fd9fac602/research/typesafe-pages/citation_check.md) and [parallel questions](https://github.com/WeBuildDatabases/jev-job-by-job/blob/78738f4c79833fa3bb14fd673268af1fd9fac602/research/typesafe-pages/parallel_questions.md) cookbooks. We replayed the study’s citation, semantic search, re-ranking, guardrail, and self-consistency cases from its cache. Semantic search supplied the acceptance-report passage and abstained on the battery-runtime question. The citation audit then checked a separate set of claims against their cited paragraphs.

The [locked cases](../tests/development_evidence/citations.json) cover a supported requirement, two contradictory claims, missing battery evidence, and an invented quote. Code checks for each exact paragraph in its named public source. Jev answers one Choice per surviving pair in a single request. Replay checks the request fingerprint, model revision, and each response. A changed paragraph, a wrong verdict, or a top probability below 0.80 fails the check for contributor review. The invented quote is checked locally before any model request. [Recorded model response](../tests/development_evidence/citation-receipt.json)

```sh
python3 tests/development_citations.py
```

This replay requires only Python. To collect a fresh judgment, export the request with `python3 tests/development_citations.py --request`, send that exact JSON to the [OpenRouter Decisions endpoint](https://openrouter.ai/docs/guides/community/jev), and save the response. The request carries only the selected public paragraphs and benchmark statements. Run `python3 tests/development_citations.py --record request.json response.json` to validate and print the candidate receipt. Review the source and verdicts before replacing the checked-in receipt. Use the [private evaluation procedure](golden-evaluation.md) for actual workspace records and [field acceptance measurements](workspace-review/offline-acceptance.md) for release claims about seller outcomes.
