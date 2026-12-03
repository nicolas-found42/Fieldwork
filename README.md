# Fieldwork

Fieldwork is a single-user, offline GTM workspace for a laptop. Start a session, ask about an account, or draft work from a linked Markdown vault. Background jobs persist as they move through retrieval, writing, criticism and verification. Each output waits in a review queue. The source and destination services in this checkout are local emulators.

## Open the flight desk

Run with Python 3.11 or newer. For a disposable demo on macOS or Linux, choose a new folder. The explicit folder mode stores regular Markdown files and SQLite.

```sh
python3 app.py --data "$(mktemp -d)"
```

Open [the local flight desk](http://127.0.0.1:8741). On macOS, `python3 app.py` opens an AES-256 encrypted sparse bundle in the user's Application Support folder. Fieldwork stores its generated unlock secret in the macOS Keychain and detaches the image after the service shuts down. Use `--data workspace` to reopen a checkout's existing plaintext data. Use `--encrypted-image PATH.sparsebundle` for another encrypted installation. `--storage-password-stdin` reads a manually managed image passphrase from standard input. Each install has its own settings, voice profile, vault and queue.

For a menu bar app with an embedded flight desk, build on the target Mac with Apple command-line tools installed. Choose an unused output path.

```sh
macos/build.sh "$HOME/Applications/Fieldwork.app"
```

Open the app in Finder. Choose **Fieldwork → Open flight desk** or **Start session**. **Control–Option–Space** toggles the session. The build records its local Python runtime. The app uses the encrypted workspace by default.

## Take a simulated flight

1. Select Fenwick Supply, start a session and enter “Draft the follow-up to the customer from Tuesday's call, and a one-page brief for the partner meeting.” Check that both jobs appear. You can continue typing while they run.
2. Save a decision as a note. End the session, start another, then ask what you know about the contact or the decision. Open a source to inspect the underlying note.
3. Open either job in **Review queue**. Inspect its draft, source notes and critic findings. Try a local download. A sales deck includes an editable PowerPoint file and speaker notes. Briefs and customer documents support Word. White papers also offer PDF for supported text. Tasks and CRM notes include structured JSON.
4. Under **Vault**, stage a simulated change to a source used by a draft. Reconnect and compare the previous and current evidence. Regenerate with feedback. A stale snapshot or failed verifier blocks approval.
5. Approve a reviewed item and inspect **Activity** for the exact mock payload, time, destination, and any derived tasks. Gmail creates a draft by default. Changing the send preference changes the simulated action. Nothing is delivered to an external service.

Typed and spoken prompts share the same job pipeline. **Start voice session** starts local capture on supported Macs. Separate utterances are transcribed and saved until you end the session. A headset helps in noisy environments. To prepare another Apple Silicon Mac, install FFmpeg and `mlx-whisper==0.4.3` in a Python 3.12 environment at `.voice`. Set `FIELDWORK_WHISPER_MODEL` to a local MLX Whisper Base English model directory containing `config.json` and `weights.npz`. The optional `FIELDWORK_VOICE_CLI` selects the executable. Fieldwork transcribes in offline mode and cleans up temporary audio inside the workspace.

## Vault, models and adapters

The vault holds Markdown notes with frontmatter, source IDs and wikilinks. Open the mounted workspace's `vault/` folder in Obsidian. Connector cursors and generated copies live in `vault/_system/`. External edits are preserved. Raw provider records, local annotations, entity summaries, and approved work have distinct provenance in retrieval. The simulated catalog covers email, calendar, Drive documents, sheets and slides, CRM, Notion, Asana, Slack, meeting transcripts, local files, and Taming the Dragon.

The laptop starts in `--writer auto` mode. Prepared demo requests use recorded local drafts. For a follow-up about a new conversation, Fieldwork can compose and check the email against its sources using an installed Ollama model on this laptop. To enable this path, run `ollama pull gemma4:26b` while online and keep Ollama running. The download is about 16 GB. The app never downloads models when drafting. If local inference is unavailable, Fieldwork can still assemble a source-based draft. Use `--writer recorded` to run without a model server. The browser demo always uses this model-free mode.

Each job keeps its source pack, review findings, writer and fallback trace, and revisions. Customize the installed writer, budget or voice with a workspace `harness.json`. For example, the following settings select the local writer explicitly.

```json
{
  "roles": {"writer": "ollama:gemma4:26b", "editor": "extractive-v1"},
  "budgets": {"deck": {"rounds": 3, "tokens": 5400, "seconds": 60}},
  "voice": {"greeting": "Hello", "closing": "Thank you,", "max_sentence_words": 24}
}
```

The runtime has no hosted model fallback. `prepare_fixtures.py` is a separate developer utility for refreshing synthetic Jev recordings. It takes no workspace argument. Source adapter and cursor code lives in [vault_sources.py](vault_sources.py) and [vault.py](vault.py). Approval creates local destination payloads through [outputs.py](outputs.py).

## Try the managed-device emulator

Use a **new, disposable lab directory** for fictional pilot installs. Each device gets a separate workspace. The controller can stage a reset while the replica is offline. On simulated reconnect, the replica closes and erases its enrolled copy. The CLI restricts this operation to replicas provisioned in the lab.

```sh
lab="$(mktemp -d)/pilot"
python3 managed_devices.py --lab "$lab" init
python3 managed_devices.py --lab "$lab" enroll rep-laptop
python3 app.py --managed-lab "$lab" --device rep-laptop
```

In another terminal with the same lab path, use `stage-reset rep-laptop`, `reconnect rep-laptop`, and `status` with `python3 managed_devices.py --lab "$lab"`. The pilot simulator uses disposable local storage. The macOS personal installation supports encrypted storage.

## Evaluate an installation

```sh
python3 -m unittest discover -s tests -v
node --test tests/voice_processor.test.mjs
python3 -m harness
python3 -m evaluation /path/to/workspace
```

The harness evaluation uses fictional cases with required evidence and deliberately unsupported statements. Supply `--eval PATH` to score a locally held corpus. [Bundled evaluation cases](fixtures/harness-eval.json)

The follow-up evaluation imports realistic fictional accounts through the app, exports each draft, and scores independent editorial revisions. [Protocol and results](docs/followup-quality.md)

The installation readout reports counts and denominators. Offline completion uses jobs requested offline, light-edit acceptance uses completed approve/reject decisions, and context hit rate uses explicit reviewer ratings. Unrated measurements remain empty. Draft time runs from request to the first ready state. Sync freshness reports the latest observed source-change-to-index time for each emulator with a timestamped change. Actual customer acceptance, 24-hour flight endurance, and pilot willingness to pay require field observations. [Product requirements](docs/gtm-agent-prd.md) · [Research and prototype measurements](docs/prototype-research.md)

## Browser demo

Build the current static app with `python3 pages/build.py`. The first build fetches the pinned Pyodide runtime and verifies its archive and SQLite wheel. Later builds can use `--offline`. Serve `.pages/` locally and open the `gtm-agent-demo/` subpath. After installation, a service worker supports offline reloads and IndexedDB keeps the fictional workspace in the current browser profile. Local Ollama, native dictation, mounted Markdown files, and macOS encrypted storage are laptop features. Browser storage settings determine the lifetime of the demo data.

Every push to `main` builds and deploys the offline browser app. [Open the Fieldwork demo](https://nicolas-found42.github.io/gtm-agent/) · [Deployment history](https://github.com/nicolas-found42/gtm-agent/actions/workflows/pages.yml)
