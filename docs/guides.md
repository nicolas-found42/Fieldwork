# Fieldwork guides

Use the [quick starts](quick-starts.md) to open Fieldwork for the first time.

## Connect your sources

Add local documents or prepare provider connections for later authorization. The files and records you import appear in your [vault](learn.md#vault).

1. Open **Connections** in the laptop workspace. Select [**Local folders**](reference.md#connector-folders) and enter the absolute paths of the folders you want Fieldwork to watch.
2. For a provider, follow the [account connection guide](connect-account-sources.md). You can save its configuration before the account owner authorizes it.
3. Open **Vault** and search for a known document or conversation to confirm that it imported. **Connections** shows sync status and import errors.

## Work on an account offline

Start a [session](learn.md#session), save a decision, and create a [draft](learn.md#draft) from evidence already available on this laptop.

1. Before travel, check **Connections** for source sync and **Settings → Check local models** for model availability. In **Vault**, confirm that the source records you expect to use are present.
2. Open **Flight desk**, select the account, and choose **Start session**. Use **Add account** if the account does not appear yet.
3. Enter a decision and choose [**Save as note**](reference.md#session-note). Then request an [internal brief](reference.md#output-brief) about the evaluation and choose **Run request**.
4. Open the draft in **Review queue**. Review the copy against its sources. Use an available download format if you need a file while disconnected. [Downloads](reference.md#downloads)

## Review a draft after reconnecting

Check the latest evidence and approve a draft from the [Review queue](learn.md#review-queue).

1. Open the draft. Select a numbered citation to inspect the source, then choose **Back to draft**.
2. Reconnect and resume sync in **Connections** if you paused it. Inspect any source changes the review shows. Regenerate or edit the draft when the current evidence changes its substance.
3. Review the findings, choose the destination when the draft offers one, and approve. See the [delivery destinations](reference.md#destinations) for the action the approval requests.
4. Open **Activity** to check the provider result. If the destination is waiting for setup, complete the connection and choose **Continue delivery**. [Delivery](learn.md#delivery)

## Use the selected local model

Check which model is available on your [workspace](learn.md#workspace) before drafting offline.

1. Install and start the local runtime with the [laptop quick start](quick-starts.md#laptop).
2. Open **Settings → Check local models** to see which configured roles are available and which model revision each role uses. See the [writer modes](reference.md#app-writer) for the launch options.
3. Open a completed draft and expand **Local job trace** to inspect the model or fallback used for that draft. [Draft](learn.md#draft)

## Dictate a request on Apple Silicon

Provision local dictation and save a spoken request to a [session](learn.md#session). Use an Apple Silicon Mac with Homebrew and an internet connection for initial downloads. Run these commands from your Fieldwork checkout.

```sh
brew install python@3.12 ffmpeg
python3.12 -m venv .voice
.voice/bin/python -m pip install 'mlx-whisper==0.4.3'
.voice/bin/python -c 'from huggingface_hub import snapshot_download; snapshot_download("mlx-community/whisper-base.en-mlx", revision="aa0678c3466ed62c5c6114ec600a0e1f96820089", allow_patterns=["config.json", "weights.npz"])'
```

1. Start the laptop workspace. If you use a custom installation, see [speech model location](reference.md#fieldwork-whisper-model) and [speech executable](reference.md#fieldwork-voice-cli).
2. Select an account in **Flight desk** and choose **Start voice session**. Grant microphone access when prompted.
3. Speak your request. Fieldwork submits the transcription as a session request. Check the text and any resulting draft. Choose **Stop dictation** to keep typing or **End session** when you finish.

## Install a managed workspace

Follow the [managed pilot guide](managed-pilot.md) to enroll a separate [workspace](learn.md#workspace) and publish its signed source policy. Use its [Mac installation steps](managed-pilot.md#install-on-a-mac) to launch the enrolled copy.

## Try the managed-device emulator

Enroll a fictional laptop in a disposable [workspace](learn.md#workspace). From a source checkout, use the [device emulator](reference.md#managed-devices) to [initialize](reference.md#managed-devices-init) a [lab folder](reference.md#managed-devices-lab) and [enroll](reference.md#managed-devices-enroll) a device. Start the [Python server](reference.md#app) for the [lab](reference.md#app-managed-lab) and [device ID](reference.md#app-device).

```sh
lab="$(mktemp -d)/pilot"
python3 managed_devices.py --lab "$lab" init
python3 managed_devices.py --lab "$lab" enroll rep-laptop
python3 app.py --managed-lab "$lab" --device rep-laptop
```

Open the loopback address the last command prints. Use the lab status command in the shell that defines `lab` to list its devices. See the [managed pilot guide](managed-pilot.md) for real enrollment and revocation. [Lab status command](reference.md#managed-devices-status) · [Open an enrolled emulator device](reference.md#app-managed-lab)

## Evaluate an installation

Open **Activity → Quality measurements** to inspect completion, edits, approval, and audited claims for this [workspace](learn.md#workspace). For an editorial comparison, see the [independent follow-up review procedure](followup-quality.md#run-an-independent-review). [Local metrics command](reference.md#evaluation)

1. After approving a draft, choose **Save private review set** in **Activity** to save the approved copy with its drafting evidence. The event log shows the saved path. [Private evaluation guide](golden-evaluation.md)
2. For a local engineering check, run the test suites and bundled examples from the source checkout. The [offline acceptance report](workspace-review/offline-acceptance.md) explains the distinction between these checks and field acceptance.

```sh
python3 -m unittest discover -s tests -v
node --test tests/*.test.mjs
python3 -m harness
```

See [`harness`](reference.md#harness) to run a different local corpus.

## Build the documentation and browser demo

Build and check both sites from a source checkout. The browser build can download the pinned runtime on its first run. [Browser build reference](reference.md#pages-build)

```sh
python3 -m venv .pages/docs-env
.pages/docs-env/bin/python -m pip install -r pages/docs-requirements.txt
.pages/docs-env/bin/python pages/build.py
.pages/docs-env/bin/python pages/build_docs.py
.pages/docs-env/bin/python pages/check_reference.py
.pages/docs-env/bin/python pages/check_docs.py
python3 -m http.server --bind 127.0.0.1 --directory .pages/gtm-agent-demo 8000
```

Open the [app preview](http://127.0.0.1:8000/) or the [documentation preview](http://127.0.0.1:8000/docs/). Each push to `main` checks, builds, and deploys both through the [Pages workflow](https://github.com/nicolas-found42/gtm-agent/actions/workflows/pages.yml).
