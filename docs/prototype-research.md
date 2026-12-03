# Offline GTM prototype evidence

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

The earlier measurements above describe the original prototype. This review used fictional provider records and disposable workspaces. Native storage, native input, and export formats each had a dedicated research assignment. All three returned implementation evidence.

- macOS supports encrypted read/write disk images. The laptop implementation uses an APFS sparse bundle and stores the generated unlock secret in the local Keychain. A throwaway keychain and encrypted image exercised create, unlock, exclusive access, rejection of an incorrect passphrase, detach, and reopen. [Apple Disk Utility](https://support.apple.com/guide/disk-utility/create-a-disk-image-dskutl11888/mac) · [Apple Keychain Services](https://developer.apple.com/documentation/security/using-the-keychain-to-manage-user-secrets)
- The menu bar shell uses AppKit and an embedded WKWebView. Web Audio processes utterances, and FFmpeg and locally cached Whisper weights provide on-device transcription. A headless Chromium fake microphone drove two utterances across a navigation change. Physical microphone behavior in cabin noise and delivery of the global shortcut by WindowServer still need real-device observation. [Apple NSStatusBar](https://developer.apple.com/documentation/appkit/nsstatusbar) · [Web Audio worklet specification](https://webaudio.github.io/web-audio-api/#AudioWorkletProcessor)
- Offline document rendering uses local ZIP/XML packages. Editable PowerPoint slides include speaker-note parts. Headless LibreOffice opened the generated DOCX and PPTX and retained notes on a presentation round trip. The portable PDF writer uses WinAnsi fonts, with DOCX available for wider character coverage. [WordprocessingML document structure](https://learn.microsoft.com/en-us/office/open-xml/word/structure-of-a-wordprocessingml-document) · [PresentationML structure](https://learn.microsoft.com/en-us/office/open-xml/presentation/structure-of-a-presentationml-document) · [Notes slides](https://learn.microsoft.com/en-us/office/open-xml/presentation/working-with-notes-slides) · [PDF 1.7 reference](https://opensource.adobe.com/dc-acrobat-sdk-docs/pdfstandards/PDF32000_2008.pdf)
- Ollama exposes installed model identities over its local API and accepts schema-constrained responses. Fieldwork restricts inference to loopback. The fixture path continues to work with sockets disabled. [Local model list](https://docs.ollama.com/api/tags) · [Generation API](https://docs.ollama.com/api/generate)

## Phase 1 harness and golden examples

The desktop harness can select a local model independently for planning, reranking, writing, criticism, verification, and editing. Place a JSON configuration named `harness.json` directly in the selected app data directory. An empty or absent file uses the offline built-in roles and retains the recorded demonstration cases. Explicit roles use installed Ollama model names with tags. The app checks local model metadata, uses a fixed loopback address, rejects redirects, and keeps deterministic source and voice checks in the approval path. The decision adapters use the Ollama schema field and validate the returned role fields. [Generate API](https://docs.ollama.com/api/generate) · [Installed models and digests](https://docs.ollama.com/api/tags) · [Structured outputs](https://docs.ollama.com/capabilities/structured-outputs)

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

Every listed role can also select `ollama:qwen3:0.6b` or a different compatible model installed on the laptop. Configure optional `model_digests` by exact Ollama tag to pin other models. Desktop critics run independent checks concurrently. The browser demo evaluates the same deterministic checks sequentially. The role contract was exercised with a synthetic structured response from the installed Qwen model and mocked response errors. Full multi-model runtime and its memory use during a flight remain unmeasured. [Harness and role dispatch](../harness.py) · [Loopback model adapter](../local_writer.py)

Run `python3 -m harness` for the bundled synthetic golden set. The eight examples exercise every output type, source cues, and holdout edits that add unsupported names, numbers, dates, or commitments. Supply a private fixture with `python3 -m harness --eval /absolute/path/to/examples.json`. Each row accepts `name`, `account`, `kind`, `prompt`, and an optional inline `sources` list of the local vault records. Optional `required`, `reject`, and `reference` fields record content expectations, negative edits, and edited comparison copy. Add `--data /absolute/path/to/workspace` to evaluate that workspace’s model configuration. Keep real customer fixtures on the laptop. [Fictional golden cases](../fixtures/harness-eval.json)

All eight fixture cases met their assertions. The fictional reference comparison was 47.2% on the CLI’s word-sequence edit measure, above the PRD’s proposed 20% maximum. The comparison includes differences in formatting and citations. A separate follow-up evaluation measures customer-visible word changes using blind editorial review. [Follow-up evaluation](followup-quality.md) Customer acceptance, draft quality on Richard’s historical examples, and the 24-hour gate still require observed results from the intended user and hardware.
