# Fieldwork guides

Use the [quick starts](quick-starts.md) to open Fieldwork for the first time.

## Connect your sources

Add local documents or prepare provider connections for later authorization. The files and records you import appear in your [vault](learn.md#vault).

1. Choose a folder on this computer that contains the files you want to import. On macOS, select the folder in Finder and press **Option–Command–C** to copy its full path. On Linux, copy the full path from your file manager.
2. In Fieldwork open **Connections** and find [**Local folders**](reference.md#connector-folders). Choose **Set up**, paste the full path into **Folder paths**, and choose **Save setup**. Use one path per line.
3. Open **Vault** and search for a file you know is in that folder. If it does not appear, return to **Connections** to check the import status.
4. If your records are in an online service, use the [account connection guide](connect-account-sources.md).

## Work on an account offline

Start a [session](learn.md#session), save a decision, and create a [draft](learn.md#draft) from evidence already available on this laptop.

1. Before travel, check **Connections** for source sync and **Settings → Check local models** for model availability. In **Vault**, confirm that the source records you expect to use are present.
2. Open **Sales & Market**, select the account, and choose **Start session**. Use **Add account** if the account does not appear yet.
3. Enter a decision and choose [**Save as note**](reference.md#session-note). Then request an [internal brief](reference.md#output-brief) about the evaluation and choose **Run request**.
4. Open the draft in **Review queue**. Review the copy against its sources. Use an available download format if you need a file while disconnected. [Downloads](reference.md#downloads)

## Review a draft after reconnecting

Check the latest evidence and approve a draft from the [Review queue](learn.md#review-queue).

1. Open the draft. Select a numbered citation to inspect the source, then choose **Back to draft**.
2. Reconnect and resume sync in **Connections** if you paused it. Inspect any source changes the review shows. Regenerate or edit the draft when the current evidence changes its substance.
3. Review the findings, choose the destination when the draft offers one, and approve. See the [delivery destinations](reference.md#destinations) for the action the approval requests.
4. Open **Activity** to check the provider result. If the destination is waiting for setup, complete the connection and choose **Continue delivery**. [Delivery](learn.md#delivery)

<a name="use-the-selected-local-model"></a>

## Set up the local model

Install the models while you have an internet connection. Once they are downloaded, Fieldwork can use them on this computer when you are offline.

1. Install [Ollama](https://ollama.com/download). Open Ollama on macOS or start its local service using the instructions for your system.
2. Open Terminal and run these commands one at a time. Wait for each download to finish.

   ```sh
   ollama pull gemma4:26b
   ollama pull all-minilm:22m
   ```

3. If you started Fieldwork from Terminal, stop it with **Control–C**. Start it the same way again and omit the [recorded writer option](reference.md#app-writer). The menu bar app uses the model writer by default.
4. In Fieldwork, open **Settings** and choose **Check local models**. If a model is missing, check that Ollama is running and that the download completed.
5. Open a completed [draft](learn.md#draft) and expand **Local job trace** to see which model or fallback it used.

## Dictate a request on Apple Silicon

Provision local dictation and save a spoken request to a [session](learn.md#session). Use an Apple Silicon Mac with Homebrew and an internet connection for initial downloads. Run these commands from your Fieldwork checkout.

```sh
brew install python@3.12 ffmpeg
python3.12 -m venv .voice
.voice/bin/python -m pip install 'mlx-whisper==0.4.3'
.voice/bin/python -c 'from huggingface_hub import snapshot_download; snapshot_download("mlx-community/whisper-base.en-mlx", revision="aa0678c3466ed62c5c6114ec600a0e1f96820089", allow_patterns=["config.json", "weights.npz"])'
```

1. Start the laptop workspace. If you use a custom installation, see [speech model location](reference.md#fieldwork-whisper-model) and [speech executable](reference.md#fieldwork-voice-cli).
2. Select an account in **Sales & Market** and choose **Start voice session**. Grant microphone access when prompted.
3. Speak your request. Fieldwork submits the transcription as a session request. Check the text and any resulting draft. Choose **Stop dictation** to keep typing or **End session** when you finish.

## Install a managed workspace

Follow the [managed pilot guide](managed-pilot.md) to enroll a separate [workspace](learn.md#workspace) and publish its signed source policy. Use its [Mac installation steps](managed-pilot.md#install-on-a-mac) to launch the enrolled copy.

<a name="try-the-managed-device-emulator"></a>

## Evaluate an installation

Open **Activity → Quality measurements** to inspect completion, edits, approval, and audited claims for this [workspace](learn.md#workspace). For an editorial comparison, see the [independent follow-up review procedure](followup-quality.md#run-an-independent-review). [Local metrics command](reference.md#evaluation)

1. After approving a draft, choose **Save private review set** in **Activity** to save the approved copy with its drafting evidence. The event log shows the saved path. [Private evaluation guide](golden-evaluation.md)
2. From a source checkout with Python and Node.js installed, run the same engineering checks as Pages CI.

```sh
sh tests/check_development.sh
```

The script runs the Python and JavaScript suites, the eight fictional drafting examples with a temporary configuration directory, and the recorded [development citation audit](prototype-research.md#jev-for-development-reviews). Use [`harness --data`](reference.md#harness-data) to evaluate a specific workspace configuration. See the [offline acceptance report](workspace-review/offline-acceptance.md) for the measured field-acceptance criteria.

Run `python3 tests/practice_walkthrough.py` from the checkout for a fictional troubleshooting exercise. Open the loopback URL from the terminal and choose **Practice**. The walkthrough uses typed answers and discards its temporary workspace when the server exits.

<a name="build-the-documentation-and-browser-demo"></a>

## Build the documentation

Build and check the manual from the Fieldwork source folder. GitHub Pages publishes this static documentation site. [Documentation build command](reference.md#pages-docs)

```sh
python3 -m venv .pages/docs-env
.pages/docs-env/bin/python -m pip install -r pages/docs-requirements.txt
.pages/docs-env/bin/python pages/build_docs.py
.pages/docs-env/bin/python pages/check_reference.py
.pages/docs-env/bin/python pages/check_docs.py
python3 -m http.server --bind 127.0.0.1 --directory .pages/fieldwork 8000
```

Open the [documentation preview](http://127.0.0.1:8000/docs/). Press **Control–C** in Terminal to stop it. The [Pages workflow](https://github.com/nicolas-found42/Fieldwork/actions/workflows/pages.yml) checks the manual on pull requests and deploys it from the main branch.
