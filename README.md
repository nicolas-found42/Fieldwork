# Fieldwork

Fieldwork lets a seller turn meeting notes and account records into follow-up emails, briefs and sales decks while offline. Open a draft beside its sources, edit it, and decide what to approve when you reconnect. This single-user prototype emulates its external services locally, including Gmail and HubSpot.

[Try the live demo](https://nicolas-found42.github.io/gtm-agent/) · [Run on a laptop](#quick-start--laptop) · [See measured draft quality](docs/followup-quality.md#held-out-results-for-the-first-candidate)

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

With Git and Python 3.11 or newer on macOS or Linux, run the following in a terminal. This creates a disposable plaintext workspace and runs without a model server.

```sh
git clone https://github.com/nicolas-found42/gtm-agent.git
cd gtm-agent
python3 app.py --data "$(mktemp -d)" --writer recorded
```

Open the address printed in the terminal (normally [the local flight desk](http://127.0.0.1:8741)). Select **Fenwick Supply**, choose **Start session**, then **Follow-up** and **Run request**. Open the email in **Review queue** to read its sources or download the Markdown. Press Ctrl-C in the terminal to stop the server. To keep working in the same workspace across launches, pass the same directory to `--data`.

### Quick start — macOS menu bar

From the cloned repository, with Python 3.11 or newer and the Apple command-line tools installed, build the app at an unused path.

```sh
macos/build.sh "$HOME/Applications/Fieldwork.app"
```

Open **Fieldwork.app** in Finder, then choose **Open flight desk** from its menu bar item. **Control–Option–Space** toggles a session. The build uses the local Python installation. See [workspace storage](#workspace-storage) for the native app’s encryption settings.

## Learn

### Vault

When a customer asks what you agreed on, open **Vault** to find the meeting transcript, email or CRM record behind the answer. On a laptop the vault is a folder of linked Markdown notes you can also open in Obsidian. Records retain their source IDs, so you can trace a draft back to the conversation. Simulated source changes enter the vault on sync.

### Session

A session groups requests, notes and answers for an account. Use **Save as note** to record a decision, or **Run request** to ask a question or draft work. A request can produce several drafts. You can keep typing while they run, and return to the session notebook later.

### Review queue

Each draft in **Review queue** carries its sources and review findings. Check names, commitments and dates against the linked notes. **Ready** means the draft is available for human review. In the first held-out follow-up trial, two independent editors changed 67.6% and 73.4% of the delivered words. Both exceeded the PRD’s under-20% target. The evaluation used fictional accounts and AI editors. [Trial results and evidence](docs/followup-quality.md#held-out-results-for-the-first-candidate)

<a name="take-a-simulated-flight"></a>

## Guides

### Review a draft after reconnecting

1. Open a draft in the [review queue](#review-queue) and inspect a linked source. To try a change, stage an update to that record in **Vault** while the desk is offline.
2. Choose **Reconnect & sync**. If the source changed, compare the previous and current versions and regenerate the draft. A stale source or failed verification blocks approval.
3. Review any outstanding findings, then approve the item. **Activity** shows the destination, payload and any derived tasks. With the default Gmail preference, approval creates a simulated Gmail draft.

### Enable a local model for new follow-ups

On the laptop, install Ollama and run `ollama pull gemma4:26b` while online. Keep Ollama running and start Fieldwork with its default `--writer auto` setting. For a new conversation, the app can draft and check the email locally. If inference is unavailable, it can assemble a draft from source passages. Prepared examples use recordings. The browser demo always uses the model-free writer. [Local model configuration](#writer-settings)

### Dictate a request on Apple Silicon

Install FFmpeg on the Mac. Install `mlx-whisper==0.4.3` in a Python 3.12 virtual environment named `.voice` in the repository root. Set `FIELDWORK_WHISPER_MODEL` to a local MLX Whisper Base English model folder containing `config.json` and `weights.npz`. If the executable is elsewhere, set `FIELDWORK_VOICE_CLI` to its path.

Choose **Start voice session** on the laptop. Each utterance is transcribed locally and saved to the [session](#session) until you end it. [Local transcription requirements](voice.py)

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

Open **Activity → Quality measurements** for the installation’s offline completion, edit and approval rates. The same readout is available through `python3 -m evaluation /path/to/workspace`. For a repeatable follow-up comparison, use the [offline editorial evaluation guide](docs/followup-quality.md#run-an-independent-review).

From the repository root, run the Python tests, the Node.js voice tests and the bundled fictional cases.

```sh
python3 -m unittest discover -s tests -v
node --test tests/voice_processor.test.mjs
python3 -m harness
```

Use `python3 -m harness --eval PATH` for a local corpus in the [fixture format](fixtures/harness-eval.json). Actual seller acceptance and 24-hour flight endurance still require field observations. [Prototype measurements](docs/prototype-research.md) · [Product requirements](docs/gtm-agent-prd.md)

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

| Draft | Downloads | Default simulated destination |
| --- | --- | --- |
| Follow-up email | Markdown | Gmail drafts |
| Internal or partner brief | Markdown, Word | Drive documents |
| White paper | Markdown, Word, PDF for supported text | Drive documents |
| Sales deck | Markdown, editable PowerPoint with speaker notes | Google Slides |
| Messaging and positioning | Markdown | Notion |
| Tasks and follow-ups | Markdown, JSON | Taming the Dragon |
| CRM notes | Markdown, JSON | HubSpot notes |

Downloads are available from the [review queue](#review-queue). Source adapters emulate email, calendar, Drive, CRM, Notion, Asana, Slack, meeting transcripts and local files. Approved work goes to a local destination emulator. [Source catalog](vault_sources.py) · [Output formats and destinations](outputs.py)

### Browser build and deployment

Run `python3 pages/build.py` to build the static app. The first build downloads and checks the pinned Pyodide runtime and SQLite package. A later build can reuse that cache with `python3 pages/build.py --offline`. Serve `.pages/` locally and open the `gtm-agent-demo/` subpath. Every push to `main` builds and deploys the public demo. [Pages workflow and deployment history](https://github.com/nicolas-found42/gtm-agent/actions/workflows/pages.yml)
