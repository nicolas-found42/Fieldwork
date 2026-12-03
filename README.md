# Fieldwork

Fieldwork is a laptop prototype of the offline GTM agent. It takes a spoken or typed request, assembles evidence from a Markdown vault, drafts a follow-up email or internal brief, and holds it for review. A simulated customer reply lets you see how an approval changes when the evidence changes.

## Open the flight desk

Run from this directory with Python 3.11 or newer. The default demo runs from the checked-in fixtures with the Python standard library.

```sh
python3 app.py
```

Open [the local flight desk](http://127.0.0.1:8741). For fresh on-device generation on the prepared Mac, run `python3 app.py --writer local`. It uses the installed Ollama model and surfaces any new draft that needs a Jev judgment. The default mode replays the first drafts captured from the same writer. Both modes run the review workflow locally.

1. Leave **Fenwick Supply** selected. Choose **Start session**, then **Run request**. You can add more work while the job runs.
2. Open **Inventory handoff follow-up**. Inspect its evidence, initial draft, revision, and critic findings. Approval becomes available after reconnection.
3. In **Vault**, choose **Stage reply**, then **Reconnect & sync**. Return to the draft to compare the night-shift plan with the new day-shift request.
4. Choose **Regenerate**, review the revised draft and its findings, then approve it. **Activity** shows the exact copies written to the simulated Gmail drafts destination and Taming the Dragon.

**Both drafts** queues an email and a brief independently. Freeform text can be saved as a session note. A request outside the prepared vocabulary is preserved in the notebook. Unverified edits stay in review. The Larkspur account includes examples where the verifier withholds approval.

## How Jev works offline

Jev supplies the planner, relevance, critic, and evidence judgments. The fixture builder asked the pinned Jev model typed questions about fictional records and saved the exact requests and responses. During a flight, the app matches each request, including the draft and source pack where applicable, against its recording. Unseen inputs get an explicit missing-judgment result. The app has no hosted inference route. The optional local writer can produce new text, which requires its own matching judgments.

The worker checkpoints each stage in SQLite. A bounded editor composes a revision from the scenario’s sourced paragraphs when critics or verification flag a draft. After one revision, unresolved critic findings are visible to the reviewer. Failed verification blocks approval. Approval rechecks the source snapshot, reviewed revision, connectivity setting, and verifier result inside the transaction that creates the mock outbox entries.

## Files and adapters

- `workspace/vault/` contains source records, linked person and organization notes, sessions, and draft outputs. Incremental sync preserves edited Markdown. Local changes to output notes can be imported in draft review.
- `workspace/desk.sqlite3` holds job checkpoints, edit pairs, approval history, and mock destination payloads. Choose a separate directory with `--data PATH` for a clean demo. The prototype stores plaintext local files.
- `vault.py` contains the simulated Gmail, HubSpot, and meeting readers and their cursors. The approval transaction in `desk.py` stages Gmail drafts, Drive briefs, and Taming the Dragon copies in the mock outbox. Connecting real accounts requires implementing the provider adapters and outbox delivery.
- `judgments.py` defines the questions and thresholds. `fixtures/jev.json` contains the recorded provider answers. `capture_writer.py` regenerates the fictional first drafts on the device. `prepare_fixtures.py` is a separate developer command for preparing synthetic Jev judgments with an authorized OpenRouter account. It reads the shipped scenarios and writer fixtures. It has no workspace or vault argument.

## Dictation

On the prepared Apple Silicon Mac, start a session and choose **Dictate**. Choose **Stop dictation** to transcribe the recording locally. Review the text before running it or saving it as a note. A clip ends after 60 seconds. Microphone permission is requested when recording begins.

For another Apple Silicon Mac, install FFmpeg, create a Python 3.12 environment in `.voice`, and install `mlx-whisper==0.4.3` there. Point `FIELDWORK_WHISPER_MODEL` to an existing MLX Whisper Base English model directory containing `config.json` and `weights.npz`. The transcription process uses offline mode and removes its temporary audio files. The typed interface works independently.

## Verification and scope

```sh
python3 -m unittest discover -s tests -v
```

This implements the PRD’s phase-zero follow-up workflow plus internal briefs, short dictation, and reconnect review. General-purpose offline Jev inference, sales decks, long documents, vault encryption, and production connectors remain outside this prototype. Real-customer draft quality and flight endurance require evaluation on representative work. The recorded results and integration sources are in [the prototype research note](docs/prototype-research.md).

## Browser demo

[Open Fieldwork on GitHub Pages](https://nicolas-found42.github.io/gtm-agent-demo/). Start with Fenwick Supply and run the prepared follow-up request. The demo runs the same Python workflow and SQLite review queue in a browser worker, using fictional records, recorded first drafts, and recorded Jev judgments. Once the header says **available offline**, the page can be reopened without a connection in the same browser. Drafts and approvals persist in that browser’s storage. Fresh Ollama generation and microphone dictation are available in the laptop app.

Build the static site with `python3 pages/build.py`. Serve `.pages/` with a local HTTP server and open the `gtm-agent-demo/` subpath. The builder packages an explicit list of engine files and fixtures with the pinned Pyodide runtime. The public deployment repository contains the resulting files. [Public demo repository](https://github.com/nicolas-found42/gtm-agent-demo)
