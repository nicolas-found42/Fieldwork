# Fieldwork

Fieldwork lets a seller turn meeting notes and account records into follow-up emails, briefs and sales decks while offline. Open a draft beside its sources, edit it, and decide what to approve when you reconnect. The laptop app syncs your connected sources into a private Markdown vault. The public browser demo uses fictional accounts and simulated destinations.

[Try the live demo](https://nicolas-found42.github.io/gtm-agent/) · [Run on a laptop](#quick-start--laptop) · [See measured draft quality](docs/workspace-review/offline-acceptance.md) · [Browse the laptop screenshots](docs/workspace-review/README.md)

[![Fieldwork’s flight desk showing a Fenwick Supply session, account context, and two recent drafts](docs/flight-desk.png)](https://nicolas-found42.github.io/gtm-agent/)

## Quick starts

<a name="browser-demo"></a>

### Quick start — browser

Download a sales deck with speaker notes from a fictional account. The first visit needs a connection to load the app. Once cached, it can reopen offline in the same browser profile.

1. Open the [Fieldwork demo](https://nicolas-found42.github.io/gtm-agent/). On **Flight desk**, select **Fenwick Supply** and choose **Start session**.
2. Enter “Create a sales deck for the partner meeting.” in **Request** and choose **Run request**.
3. Open **Review queue**. When the deck is ready, select its title and choose **PowerPoint** to download the editable file.

<a name="open-the-flight-desk"></a>

### Quick start — laptop

On a Mac with Python 3.11 or newer and Ollama running, start the encrypted personal workspace. Provision the models once while online. An existing installation of the models can be used immediately.

```sh
ollama pull gemma4:26b
ollama pull all-minilm:22m
python3 app.py
```

Open the loopback address printed in the terminal. In **Connections → Local folders**, add a folder of working documents, or set up one of the nine account connectors. Start a session in **Flight desk**, then ask for a brief or save a decision. **Settings** holds your writing profile and email approval preferences. The writer, search, dictation, and queue run locally. The approval log distinguishes a saved approval from a provider receipt. [Connect account sources](docs/connect-account-sources.md)

Use `--data DIR` for an explicitly selected plaintext workspace, including on Linux. To try the laptop demo in an isolated directory, use `python3 app.py --demo --data "$(mktemp -d)" --writer recorded`. Older prototype workspaces keep their fictional records and simulated deliveries. The personal app creates a separate encrypted image named `Sales workspace.sparsebundle`; use `--encrypted-image` to reopen a previous image.

### Quick start — macOS menu bar

From the cloned repository, with Python 3.11 or newer and the Apple command-line tools installed, build the app at an unused path.

```sh
macos/build.sh "$HOME/Applications/Fieldwork.app"
```

Open **Fieldwork.app** in Finder, then choose **Open flight desk** from its menu bar item. **Control–Option–Space** toggles a session. The build uses the local Python installation. See [workspace storage](#workspace-storage) for the native app’s encryption settings.

## Learn

### Vault

When a customer asks what you agreed on, open **Vault** to find the meeting transcript, email or CRM record behind the answer. On a laptop the vault is a folder of linked Markdown notes you can also open in Obsidian. Records retain their source IDs, so you can trace a draft back to the conversation. Each connected service keeps its own sync cursor. Local folders also refresh while cloud sync is paused. MiniLM embeddings, keyword matches and linked notes contribute to retrieval. PDF import preserves page numbers. Poppler reads text pages, and Tesseract reads English scanned pages locally. Connections reports files that could not be imported and retries them.

### Session

A session groups requests, notes and answers for an account. Use **Save as note** to record a decision, or **Run request** to ask a question or draft work. A request can produce several drafts. You can keep typing while they run, and return to the session notebook later.

### Review queue

Each draft in **Review queue** carries its sources and review findings. Check names, commitments and dates against the linked notes. **Ready** means the draft is available for human review. Independent development reviews have found omissions even in drafts with correct citations. **Rate the first draft** records whether the vault found the needed context and how many claims lacked support. [Offline quality and evidence](docs/workspace-review/offline-acceptance.md)

<a name="take-a-simulated-flight"></a>

## Guides

### Review a draft after reconnecting

1. In **Review queue**, open a draft. Select any numbered citation to inspect its source, then choose **Back to draft**.
2. On reconnect the app refreshes connected sources. If a record has changed, inspect the differences and regenerate the draft. Verification and staleness checks run before approval.
3. Edit, approve, reject, regenerate, or snooze the item. Approval creates a Gmail draft by default. **Activity** shows each approved destination, claimed delivery, provider receipt, or recovery action. If a destination has no connected account, finish its setup and choose **Continue delivery**.

### Use the selected local model

The workspace uses the installed `gemma4:26b` writer through loopback Ollama. **Settings → Check local models** shows each configured model’s installed revision and which roles use it. The job trace records which model or fallback actually produced a draft. The hosted browser demo uses recordings and source-based drafts. [Harness evidence](docs/prototype-research.md)

### Dictate a request on Apple Silicon

On an Apple Silicon Mac with Homebrew, provision the local speech engine and English weights once while online. The model revision below is the one Fieldwork checks by default.

```sh
brew install python@3.12 ffmpeg poppler tesseract
python3.12 -m venv .voice
.voice/bin/python -m pip install 'mlx-whisper==0.4.3'
.voice/bin/python -c 'from huggingface_hub import snapshot_download; snapshot_download("mlx-community/whisper-base.en-mlx", revision="aa0678c3466ed62c5c6114ec600a0e1f96820089", allow_patterns=["config.json", "weights.npz"])'
```

For a custom installation, set `FIELDWORK_WHISPER_MODEL` to the model directory and `FIELDWORK_VOICE_CLI` to the local executable. The menu bar app records the executable path at build time.

Choose **Start voice session** on the laptop. Each utterance is transcribed locally and saved to the [session](#session) until you end it. [Local transcription requirements](voice.py)

### Install a managed workspace

An administrator can enroll a separate encrypted workspace, sign its source and retention settings, and revoke its local key on reconnect. [Managed pilot guide](docs/managed-pilot.md)

### Try the managed-device emulator

From the repository, create a disposable lab and open its fictional laptop.

```sh
lab="$(mktemp -d)/pilot"
python3 managed_devices.py --lab "$lab" init
python3 managed_devices.py --lab "$lab" enroll rep-laptop
python3 app.py --managed-lab "$lab" --device rep-laptop
```

The lab keeps each device in a separate workspace. With the same lab path, `status` lists the replicas. To exercise a reset, `stage-reset rep-laptop` queues it and `reconnect rep-laptop` erases the enrolled copy. Run these subcommands with `python3 managed_devices.py --lab "$lab"`. [Emulator commands](managed_devices.py)

### Evaluate an installation

Open **Activity → Quality measurements** for this installation’s offline completion, edits, approval rates, audited claims, and median time from request to review. The same readout is available through `python3 -m evaluation /path/to/workspace`. For a repeatable follow-up comparison, use the [offline editorial evaluation guide](docs/followup-quality.md#run-an-independent-review).

Choose **Save private review set** in Activity to keep approved copy with the exact evidence used to draft it. The event log shows the file under `vault/_system/evaluations/`. Use it to compare future drafts against the seller’s edits. [Private evaluation guide](docs/golden-evaluation.md)

From the repository root, run the Python tests, the Node.js voice and interface tests, and the bundled fictional cases.

```sh
python3 -m unittest discover -s tests -v
node --test tests/*.test.mjs
python3 -m harness
```

Use `python3 -m harness --eval PATH` for a local corpus in the [fixture format](fixtures/harness-eval.json). For a private historical corpus and blinded seller assessment across all eight output types, use the [golden evaluation guide](docs/golden-evaluation.md). Actual seller acceptance, flight endurance, and commercial pilot acceptance require field observations. [Prototype measurements](docs/prototype-research.md) · [Product requirements](docs/gtm-agent-prd.md)

<a name="vault-models-and-adapters"></a>

## Reference

### Workspace storage

| Mode | Where your work lives |
| --- | --- |
| Browser demo | IndexedDB in the current browser profile. Clearing site data removes the demo workspace. |
| Laptop with `--data DIR` | Plaintext Markdown and SQLite in the specified directory. |
| macOS app or `python3 app.py` on macOS | An AES-256 encrypted sparse bundle in Application Support. The unlock secret is stored in Keychain and the image detaches on shutdown. |

Use `--encrypted-image PATH.sparsebundle` to select another encrypted workspace on macOS. Use `--storage-password-stdin` to supply the passphrase yourself. The mounted workspace’s `vault/` folder holds the [vault](#vault). [Launch options](app.py)

### Writer settings

A workspace’s optional `harness.json` selects role models, per-task limits and voice preferences. The `roles` object accepts local model identifiers such as `ollama:gemma4:26b`. The `budgets` object sets `rounds`, `tokens` and `seconds` by task type. The `voice` object controls the greeting, closing and maximum sentence length. [Harness settings and examples](docs/prototype-research.md#phase-1-harness-and-golden-examples)

### Downloads and destinations

| Draft | Downloads | Default destination |
| --- | --- | --- |
| Follow-up email | Markdown | Gmail drafts |
| Internal or partner brief | Markdown, Word | Drive documents |
| White paper | Markdown, Word, PDF for supported text | Drive documents |
| Sales deck | Markdown, editable PowerPoint with speaker notes | Google Slides |
| Messaging and positioning | Markdown | Notion |
| Tasks and follow-ups | Markdown, JSON | Taming the Dragon |
| CRM notes | Markdown, JSON | HubSpot notes |

Downloads are available from the [review queue](#review-queue). The laptop adapters read the configured services and watch local folders. Internal briefs can also go to Notion, sales decks can upload to Drive as PowerPoint, and approved tasks can go to Asana or HubSpot. The public demo retains its local destination emulator. [Source catalog](vault_sources.py) · [Output formats and destinations](outputs.py)

### Browser build and deployment

Run `python3 pages/build.py` to build the static app. The first build downloads and checks the pinned Pyodide runtime and SQLite package. A later build can reuse that cache with `python3 pages/build.py --offline`. Serve `.pages/` locally and open the `gtm-agent-demo/` subpath. Every push to `main` builds and deploys the public demo. [Pages workflow and deployment history](https://github.com/nicolas-found42/gtm-agent/actions/workflows/pages.yml)
