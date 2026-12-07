# Fieldwork reference

Find launch options, local commands, downloads, and source connectors. Start with [Learn Fieldwork](learn.md#workspace) for the concepts behind these controls.

## Launch

Choose at most one workspace location flag. [Desktop environment variables](#environment-variables) offer equivalent settings for the native app.

<a id="app-managed-lab"></a>
<a id="apppy-managed-lab"></a>
<a id="app-device"></a>
<a id="apppy-device"></a>
<a id="app-demo"></a>
<a id="apppy-demo"></a>

<a id="app"></a>
### app.py

Run the local workspace service with `python3 app.py`. The app uses the personal encrypted workspace when no location is supplied. On systems without macOS image support, pass [--data](#app-data).

[Workspace](learn.md#workspace)

<a id="app-data"></a>
### app.py --data

Open or create the plaintext folder at `DIR`. Use a separate directory for each workspace. This option also opens a legacy checkout workspace as-is.

[Workspace](learn.md#workspace)

<a id="app-encrypted-image"></a>
### app.py --encrypted-image

Open or create the macOS sparse bundle at `PATH`. The default personal image is `~/Library/Application Support/Fieldwork/Sales workspace.sparsebundle`.

[Workspace](learn.md#workspace)

<a id="app-managed-profile"></a>
### app.py --managed-profile

Open the managed workspace enrolled at `DIR`. The profile supplies its device identity, administrator key, and policy endpoint.

[Workspace](learn.md#workspace)

<a id="app-storage-password-stdin"></a>
### app.py --storage-password-stdin

Read the encrypted image passphrase from standard input. Use this for a local encrypted image when the Keychain passphrase is unavailable. Plaintext and managed workspaces reject this option.

[Workspace](learn.md#workspace)

<a id="app-port"></a>
### app.py --port

Listen on the specified loopback port. The default is `8741`. Use `0` for an available port and open the URL printed at startup.

[Workspace](learn.md#workspace)

<a id="app-writer"></a>
### app.py --writer

Choose `auto` (default), `local`, or `recorded`. Auto and local use the configured local Ollama writer. The bundled configuration uses Gemma. Recorded uses the source-based writer and stored judgments without an Ollama connection.

[Draft](learn.md#draft)

<a id="cli-help"></a>
### --help

Print a Python command or subcommand’s accepted arguments and exit. The short form is `-h`.

[Workspace](learn.md#workspace)

<a id="desktop"></a>
### Fieldwork.app

Start the macOS menu bar app. Its local service chooses a free loopback port. When selecting a location from environment variables, it checks [managed profile](#fieldwork-managed-profile), [plaintext folder](#fieldwork-data), then [encrypted image](#fieldwork-encrypted-image). It next checks an embedded managed profile and otherwise opens the personal workspace.

Use **Start session** and **End session** in the Fieldwork menu. Select **Global session shortcut** in that menu to enable or disable **Control–Shift–Space**. The shortcut starts disabled and Fieldwork remembers your selection. VoiceOver’s **Control–Option–Space** is available for activating the selected control.
When the menu bar item reports that Fieldwork needs attention, choose **Show Fieldwork status** for details.

[Workspace](learn.md#workspace)

<a id="desktop-self-test"></a>
### Fieldwork --self-test

Verify the native shell accepts its own loopback service URL and rejects a foreign URL. Exit after printing the result.

[Workspace](learn.md#workspace)

<a id="desktop-session-commands"></a>
### Fieldwork --session-commands

Print the native session start and stop payloads as JSON and exit.

[Session](learn.md#session)

<a id="desktop-probe-immediate-quit"></a>
### Fieldwork --probe-immediate-quit

Start and immediately stop the local service. This diagnostic requires [FIELDWORK_DATA](#fieldwork-data) set to a disposable folder and rejects managed launch settings.

[Workspace](learn.md#workspace)

<a id="macos-build"></a>
### macos/build.sh

Build the signed macOS bundle from the checkout using the Swift compiler. The source build uses Python 3.11 or later from the build Mac. Use [--portable](#macos-build-portable) to bundle Python.

[Workspace](learn.md#workspace)

<a id="macos-build-bundle"></a>
### macos/build.sh BUNDLE

Write the app to a new path ending in `.app`. The build rejects an existing file, directory, or symbolic link.

[Workspace](learn.md#workspace)

<a id="macos-build-portable"></a>
### macos/build.sh --portable

Build on Apple silicon with the bundled Python runtime. The build downloads and checks the pinned runtime archive. It omits the source build’s machine-specific Python, voice, and managed profile paths.

[Workspace](learn.md#workspace)

<a id="macos-package"></a>
### macos/package.sh

Create the downloadable Apple silicon disk image with Fieldwork and an Applications shortcut. Supply a Developer ID Application certificate through [FIELDWORK_SIGNING_IDENTITY](#fieldwork-signing-identity) and the Apple notary profile through [FIELDWORK_NOTARY_PROFILE](#fieldwork-notary-profile). The command validates the stapled notarization ticket before writing the image to the requested path.

[Workspace](learn.md#workspace)

<a id="macos-package-disk-image"></a>
### macos/package.sh DISK_IMAGE

Write the disk image to a new path ending in `.dmg`.

[Workspace](learn.md#workspace)

<a id="macos-package-preview"></a>
### macos/package.sh --preview

Create an ad hoc signed preview disk image for testing without Apple notarization. See [Allow the preview to open](quick-starts.md#allow-the-preview-to-open) for what macOS shows.

[Workspace](learn.md#workspace)

<a id="pages-build"></a>
<a id="pagesbuildpy"></a>
<a id="pages-build-offline"></a>
<a id="pagesbuildpy-offline"></a>

<a id="pages-docs"></a>
### pages/build_docs.py

Build the documentation site at `.pages/fieldwork/`. The site root opens the manual at `docs/`. See [Build the documentation](guides.md#build-the-documentation).

[Workspace](learn.md#workspace)

## Environment variables

<a id="fieldwork-device"></a>
<a id="fieldwork_device"></a>
<a id="fieldwork-managed-lab"></a>
<a id="fieldwork_managed_lab"></a>

<a id="fieldwork-data"></a>
### FIELDWORK_DATA

Set the desktop plaintext workspace path. See [--data](#app-data).

[Workspace](learn.md#workspace)

<a id="fieldwork-encrypted-image"></a>
### FIELDWORK_ENCRYPTED_IMAGE

Set the desktop encrypted workspace path. See [--encrypted-image](#app-encrypted-image).

[Workspace](learn.md#workspace)

<a id="fieldwork-managed-profile"></a>
### FIELDWORK_MANAGED_PROFILE

Set the managed desktop profile directory. [The macOS build](#macos-build) also accepts this variable to embed a profile path in the bundle.

[Workspace](learn.md#workspace)

<a id="fieldwork-python"></a>
### FIELDWORK_PYTHON

Choose the Python executable. The source build resolves the command and stores its path. At desktop launch, an explicit value must be an executable path and takes precedence over the bundled runtime.

[Workspace](learn.md#workspace)

<a id="fieldwork-signing-identity"></a>
### FIELDWORK_SIGNING_IDENTITY

Choose the code-signing identity for [the macOS build](#macos-build). The default is ad hoc signing.

[Workspace](learn.md#workspace)

<a id="fieldwork-notary-profile"></a>
### FIELDWORK_NOTARY_PROFILE

Select the local `notarytool` Keychain profile for [macOS release packaging](#macos-package).

[Workspace](learn.md#workspace)

<a id="fieldwork-voice-cli"></a>
### FIELDWORK_VOICE_CLI

Set the local `mlx_whisper` executable path. The build records the supplied executable if present. The checkout default is `.voice/bin/mlx_whisper`.

[Session](learn.md#session)

<a id="fieldwork-whisper-model"></a>
### FIELDWORK_WHISPER_MODEL

Set the local directory for the speech model. This changes transcription, while [--writer](#app-writer) controls drafting.

[Session](learn.md#session)

<a id="fieldwork-writer"></a>
### FIELDWORK_WRITER

Set the desktop service writer. Uses the same values as [--writer](#app-writer).

[Draft](learn.md#draft)

## Session commands

<a id="session-note"></a>
### Save a note

A request such as “Remember that the buyer asked for two samples” saves the text to the session notebook without queuing a draft.

[Session](learn.md#session)

<a id="session-queue"></a>
### Show queue status

Ask for the queue to see how many items need review and how many jobs are in progress.

[Review queue](learn.md#review-queue)

<a id="session-research"></a>
### Look up account evidence

Ask a factual question to search available account records. The response can include source citations.

[Vault](learn.md#vault)

<a id="session-show"></a>
### Open existing work

Ask to find an existing draft by type or content in the selected account. This command looks up work already saved.

[Draft](learn.md#draft)

## Managed workspace commands

<a id="managed-devices"></a>
### managed_devices.py

Run the disposable managed-device lab. Each command prints the enrolled replicas and current reset status as JSON.

[Workspace](learn.md#workspace)

<a id="managed-devices-lab"></a>
### managed_devices.py --lab

Supply the required disposable lab directory. Place this option before the subcommand.

[Workspace](learn.md#workspace)

<a id="managed-devices-init"></a>
### managed_devices.py init

Initialize a new lab.

[Workspace](learn.md#workspace)

<a id="managed-devices-status"></a>
### managed_devices.py status

List enrolled replicas and reset status.

[Workspace](learn.md#workspace)

<a id="managed-devices-enroll"></a>
### managed_devices.py enroll

Create an offline fictional replica.

[Workspace](learn.md#workspace)

<a id="managed-devices-enroll-device"></a>
### managed_devices.py enroll DEVICE

Name the new replica.

[Workspace](learn.md#workspace)

<a id="managed-devices-disconnect"></a>
### managed_devices.py disconnect

Simulate the named replica going offline.

[Workspace](learn.md#workspace)

<a id="managed-devices-disconnect-device"></a>
### managed_devices.py disconnect DEVICE

Name the replica to disconnect.

[Workspace](learn.md#workspace)

<a id="managed-devices-stage-reset"></a>
### managed_devices.py stage-reset

Queue a reset for the named replica. A disconnected replica applies it when [reconnect](#managed-devices-reconnect) runs.

[Workspace](learn.md#workspace)

<a id="managed-devices-stage-reset-device"></a>
### managed_devices.py stage-reset DEVICE

Name the disposable replica to reset.

[Workspace](learn.md#workspace)

<a id="managed-devices-reconnect"></a>
### managed_devices.py reconnect

Reconnect the named replica and apply queued operations. A previously staged reset can erase the replica’s local data.

[Workspace](learn.md#workspace)

<a id="managed-devices-reconnect-device"></a>
### managed_devices.py reconnect DEVICE

Name the replica to reconnect.

[Workspace](learn.md#workspace)

<a id="managed-workspace"></a>
### managed_workspace.py

Create managed profiles or sign administrator policy packets. See the [managed pilot guide](managed-pilot.md) for enrollment and deployment steps.

[Workspace](learn.md#workspace)

<a id="managed-workspace-enroll"></a>
### managed_workspace.py enroll

Create the managed workspace profile and print its path.

[Workspace](learn.md#workspace)

<a id="managed-workspace-enroll-profile"></a>
### managed_workspace.py enroll PROFILE

Specify the new directory for the enrolled workspace profile.

[Workspace](learn.md#workspace)

<a id="managed-workspace-enroll-device"></a>
### managed_workspace.py enroll DEVICE

Set the device ID that identifies this profile to the administrator.

[Workspace](learn.md#workspace)

<a id="managed-workspace-enroll-endpoint"></a>
### managed_workspace.py enroll ENDPOINT

Set the administrator’s HTTPS policy endpoint.

[Workspace](learn.md#workspace)

<a id="managed-workspace-enroll-public-key"></a>
### managed_workspace.py enroll PUBLIC_KEY

Supply the administrator’s PEM public-key file.

[Workspace](learn.md#workspace)

<a id="managed-workspace-sign"></a>
### managed_workspace.py sign

Print a signed policy or permanent revocation packet as JSON. Supply exactly one of [--policy](#managed-workspace-sign-policy) and [--revoke](#managed-workspace-sign-revoke).

[Workspace](learn.md#workspace)

<a id="managed-workspace-sign-device"></a>
### managed_workspace.py sign DEVICE

Name the device the packet targets.

[Workspace](learn.md#workspace)

<a id="managed-workspace-sign-revision"></a>
### managed_workspace.py sign REVISION

Set the integer policy revision. Use a higher revision than the last previously applied command.

[Workspace](learn.md#workspace)

<a id="managed-workspace-sign-private-key"></a>
### managed_workspace.py sign PRIVATE_KEY

Supply the local administrator PEM private-key file used to sign the packet.

[Workspace](learn.md#workspace)

<a id="managed-workspace-sign-policy"></a>
### managed_workspace.py sign --policy

Read the policy document from the given JSON file and sign a policy update.

[Workspace](learn.md#workspace)

<a id="managed-workspace-sign-revoke"></a>
### managed_workspace.py sign --revoke

Sign a permanent device revocation. The enrolled workspace applies the revocation after receiving the valid packet.

[Workspace](learn.md#workspace)

## Evaluation commands

### evaluation

Run `python3 -m evaluation WORKSPACE` to print local quality measurements as JSON. It opens the workspace database read-only.

[Review queue](learn.md#review-queue)

### evaluation WORKSPACE

Supply the local folder containing `desk.sqlite3`. Mount the image first for an encrypted workspace.

[Workspace](learn.md#workspace)

### harness

Run `python3 -m harness` for a local source-backed drafting evaluation. It prints per-case JSON and exits nonzero if an evaluated case fails or the corpus is empty.

[Draft](learn.md#draft)

### harness data

Use `--data` to read drafting configuration from the supplied directory. Defaults to `workspace/` in the checkout.

[Workspace](learn.md#workspace)

### harness eval

Use `--eval` to read the evaluation fixtures from the given JSON file. Defaults to the bundled `fixtures/harness-eval.json`.

[Draft](learn.md#draft)

### harness writer

Use `--writer` to choose `recorded` (default) or `auto` for this evaluation.

[Draft](learn.md#draft)

<a id="golden-eval"></a>
### golden_eval

Run `python3 -m golden_eval` with a subcommand to capture, generate, blind, or score a full-output evaluation. See the [golden evaluation guide](golden-evaluation.md).

[Review queue](learn.md#review-queue)

<a id="golden-eval-capture"></a>
### golden_eval capture

Print a local snapshot of approved drafts and their saved evidence. The command reads the selected workspace without modifying it.

[Review queue](learn.md#review-queue)

<a id="golden-eval-capture-workspace"></a>
### golden_eval capture --workspace

Supply the mounted workspace directory containing the database and vault.

[Workspace](learn.md#workspace)

<a id="golden-eval-generate"></a>
### golden_eval generate

Draft each case using the supplied evidence in disposable offline workspaces. Write a run receipt even if one or more drafts fail.

[Draft](learn.md#draft)

<a id="golden-eval-generate-cohort"></a>
### golden_eval generate COHORT

Supply the frozen cohort JSON for generation.

[Draft](learn.md#draft)

<a id="golden-eval-generate-config"></a>
### golden_eval generate --config

Read optional harness settings from the specified JSON file.

[Draft](learn.md#draft)

<a id="golden-eval-generate-run"></a>
### golden_eval generate --run

Write the generation receipt to the specified local file.

[Draft](learn.md#draft)

<a id="golden-eval-generate-scratch"></a>
### golden_eval generate --scratch

Supply a private existing directory for disposable evaluation workspaces.

[Workspace](learn.md#workspace)

<a id="golden-eval-generate-writer"></a>
### golden_eval generate --writer

Choose `auto` (default) for the local model or `recorded` for the deterministic baseline.

[Draft](learn.md#draft)

<a id="golden-eval-packet"></a>
### golden_eval packet

Write a shuffled packet of drafts and source records for independent review. It leaves reference drafts out of the packet.

[Review queue](learn.md#review-queue)

<a id="golden-eval-packet-cohort"></a>
### golden_eval packet COHORT

Supply the same frozen cohort used to [generate the run](#golden-eval-generate).

[Review queue](learn.md#review-queue)

<a id="golden-eval-packet-run"></a>
### golden_eval packet --run

Read the [generation receipt](#golden-eval-generate-run).

[Review queue](learn.md#review-queue)

<a id="golden-eval-packet-out"></a>
### golden_eval packet --out

Write the blinded reviewer packet to the specified JSON file.

[Review queue](learn.md#review-queue)

<a id="golden-eval-packet-seed"></a>
### golden_eval packet --seed

Set the shuffle seed for reproducible review order. Defaults to `42`.

[Review queue](learn.md#review-queue)

<a id="golden-eval-score"></a>
### golden_eval score

Bind independent receipts to a generated run and compute evaluation metrics. The JSON distinguishes passing, failing, and unmeasured gates.

[Review queue](learn.md#review-queue)

<a id="golden-eval-score-cohort"></a>
### golden_eval score COHORT

Supply the same frozen cohort used to [generate the run](#golden-eval-generate).

[Review queue](learn.md#review-queue)

<a id="golden-eval-score-run"></a>
### golden_eval score --run

Read the [generation receipt](#golden-eval-generate-run).

[Review queue](learn.md#review-queue)

<a id="golden-eval-score-out"></a>
### golden_eval score --out

Write the scored report to the specified local JSON file.

[Review queue](learn.md#review-queue)

<a id="golden-eval-score-audit"></a>
### golden_eval score --audit

Read the independent factual audit bound to this cohort and run.

[Review queue](learn.md#review-queue)

<a id="golden-eval-score-review"></a>
### golden_eval score --review

Read an independent reviewer’s approval and edit receipt bound to this run.

[Review queue](learn.md#review-queue)

<a id="golden-eval-score-require-all-outputs"></a>
### golden_eval score --require-all-outputs

Require a passing, audited customer cohort that covers all output kinds for a successful exit.

[Review queue](learn.md#review-queue)

<a id="followup-eval"></a>
### followup_eval

Run `python3 -m followup_eval` with a subcommand for a focused follow-up email evaluation. See the [follow-up evaluation guide](followup-quality.md).

[Review queue](learn.md#review-queue)

<a id="followup-eval-generate"></a>
### followup_eval generate

Draft the email cohort through the offline workspace workflow and write a run receipt.

[Draft](learn.md#draft)

<a id="followup-eval-generate-cases"></a>
### followup_eval generate --cases

Read the frozen email cases from the supplied JSON file.

[Draft](learn.md#draft)

<a id="followup-eval-generate-run"></a>
### followup_eval generate --run

Write the email generation receipt to the specified local file.

[Draft](learn.md#draft)

<a id="followup-eval-generate-writer"></a>
### followup_eval generate --writer

Choose `recorded` (default), `auto`, or `local`. Use `local` to enable the local model connection. In `auto`, [--allow-loopback](#followup-eval-generate-allow-loopback) or [--model](#followup-eval-generate-model) enables it.

[Draft](learn.md#draft)

<a id="followup-eval-generate-model"></a>
### followup_eval generate --model

Select an installed Ollama writer by its exact model tag for this evaluation.

[Draft](learn.md#draft)

<a id="followup-eval-generate-strategy"></a>
### followup_eval generate --strategy

Choose the local email composition strategy `direct` or `points`.

[Draft](learn.md#draft)

<a id="followup-eval-generate-budget-seconds"></a>
### followup_eval generate --budget-seconds

Set the per-draft evaluation time limit to an integer from `1` to `90` seconds.

[Draft](learn.md#draft)

<a id="followup-eval-generate-allow-loopback"></a>
### followup_eval generate --allow-loopback

Permit access to the installed loopback model. The runner also enables it when you pass [--model](#followup-eval-generate-model) or select `local` with [--writer](#followup-eval-generate-writer).

[Draft](learn.md#draft)

<a id="followup-eval-generate-resume"></a>
### followup_eval generate --resume

Continue an existing compatible generation receipt. The corpus and configuration must match.

[Draft](learn.md#draft)

<a id="followup-eval-packet"></a>
### followup_eval packet

Create a shuffled reviewer packet containing drafts and source evidence without reference drafts.

[Review queue](learn.md#review-queue)

<a id="followup-eval-packet-cases"></a>
### followup_eval packet --cases

Supply the same frozen cases used to [generate the run](#followup-eval-generate).

[Review queue](learn.md#review-queue)

<a id="followup-eval-packet-run"></a>
### followup_eval packet --run

Read the [email generation receipt](#followup-eval-generate-run).

[Review queue](learn.md#review-queue)

<a id="followup-eval-packet-out"></a>
### followup_eval packet --out

Write the reviewer packet to the specified local JSON file.

[Review queue](learn.md#review-queue)

<a id="followup-eval-packet-seed"></a>
### followup_eval packet --seed

Set the shuffle seed. Defaults to `42`.

[Review queue](learn.md#review-queue)

<a id="followup-eval-score"></a>
### followup_eval score

Compute edit metrics and factual coverage for a frozen email run. A qualifying pass requires at least two independently authored edit receipts and a factual audit.

[Review queue](learn.md#review-queue)

<a id="followup-eval-score-cases"></a>
### followup_eval score --cases

Supply the same frozen cases used to [generate the run](#followup-eval-generate).

[Review queue](learn.md#review-queue)

<a id="followup-eval-score-run"></a>
### followup_eval score --run

Read the [email generation receipt](#followup-eval-generate-run).

[Review queue](learn.md#review-queue)

<a id="followup-eval-score-out"></a>
### followup_eval score --out

Write the scored report to the specified local JSON file.

[Review queue](learn.md#review-queue)

<a id="followup-eval-score-edits"></a>
### followup_eval score --edits

Supply one blinded editor’s receipt. Repeat the flag for additional independent editors.

[Review queue](learn.md#review-queue)

<a id="followup-eval-score-audit"></a>
### followup_eval score --audit

Read a separate factual audit bound to the run and case IDs.

[Review queue](learn.md#review-queue)

<a id="followup-eval-score-legacy"></a>
### followup_eval score --legacy

Include the historical raw SequenceMatcher comparison in the report.

[Review queue](learn.md#review-queue)

## Downloads

The eight output entries list their formats and destinations. [Delivery](learn.md#delivery) explains approval and provider receipts.

<a id="output-email"></a>
### Follow-up email

Downloads `md`.
Default delivery `Gmail drafts`.
Alternate delivery `Gmail sent`, when sending is explicitly authorized and chosen.

[Draft](learn.md#draft)

<a id="output-brief"></a>
### Internal brief

Downloads `md`, `docx`.
Default delivery `Drive documents`.
Alternate delivery `Notion`.

[Draft](learn.md#draft)

<a id="output-partner-brief"></a>
### Partner brief

Downloads `md`, `docx`.
Default delivery `Drive documents`.

[Draft](learn.md#draft)

<a id="output-white-paper"></a>
### White paper

Downloads `md`, `docx`, `pdf`.
Default delivery `Drive documents`.

[Draft](learn.md#draft)

<a id="output-deck"></a>
### Sales presentation

Downloads `md`, `pptx`.
Default delivery `Google Slides`.
Alternate delivery `Drive presentations`.

[Draft](learn.md#draft)

<a id="output-messaging"></a>
### Messaging and positioning

Downloads `md`.
Default delivery `Notion`.

[Draft](learn.md#draft)

<a id="output-task"></a>
### Tasks and follow-ups

Downloads `json`, `md`.
Default delivery `Taming the Dragon`.
Alternate delivery `HubSpot tasks`, `Asana tasks`.

[Draft](learn.md#draft)

<a id="output-crm-note"></a>
### CRM notes

Downloads `json`, `md`.
Default delivery `HubSpot notes`.

[Draft](learn.md#draft)

<a id="export-md"></a>
### Markdown

Media type `text/markdown`.
Open the plain-text download in a Markdown editor.

[Draft](learn.md#draft)

<a id="export-json"></a>
### JSON

Media type `application/json`.
Read the structured task or CRM data in a JSON tool.

[Draft](learn.md#draft)

<a id="export-docx"></a>
### Word document

Media type `application/vnd.openxmlformats-officedocument.wordprocessingml.document`.
Open the editable document in a Word-compatible editor.

[Draft](learn.md#draft)

<a id="export-pdf"></a>
### PDF

Media type `application/pdf`.
Open the white paper in a PDF viewer.

[Draft](learn.md#draft)

<a id="export-pptx"></a>
### PowerPoint presentation

Media type `application/vnd.openxmlformats-officedocument.presentationml.presentation`.
Open the slide deck in a PowerPoint-compatible editor.

[Draft](learn.md#draft)

## Destinations

The [output entries](#downloads) list default and alternate destinations. The laptop keeps delivery queued locally until the selected provider is available and permitted to write. An email approval uses [Gmail drafts](#output-email) unless you explicitly choose to send. [Delivery](learn.md#delivery)

## Connectors

Access describes the adapter’s capabilities. Actual reads and approved writes depend on provider permission and workspace settings. See [Connect account sources](connect-account-sources.md) for setup.

<a id="connector-gmail"></a>
### Gmail

Source name `Gmail`.
Access `read`, `write`.
Google OAuth `available`.
Sync email threads. Approved delivery can create a Gmail draft or send the selected email when sending is separately enabled.

[Vault](learn.md#vault)

<a id="connector-calendar"></a>
### Google Calendar

Source name `Google Calendar`.
Access `read`.
Google OAuth `available`.
Sync events from accessible calendars. The connection can limit reads to selected calendar IDs.

[Vault](learn.md#vault)

<a id="connector-drive"></a>
### Google Drive

Source name `Google Drive`.
Access `read`, `write`.
Google OAuth `available`.
Sync readable files and folder content. Approved delivery can create Drive documents or presentations. Google Slides delivery uses this connection.

[Vault](learn.md#vault)

<a id="connector-hubspot"></a>
### HubSpot

Source name `HubSpot`.
Access `read`, `write`.
Sync CRM records and activity. Approved delivery can create tasks and notes with the required write access.

[Vault](learn.md#vault)

<a id="connector-notion"></a>
### Notion

Source name `Notion`.
Access `read`, `write`.
Sync pages shared with the integration. Approved page creation requires a destination page ID.

[Vault](learn.md#vault)

<a id="connector-asana"></a>
### Asana

Source name `Asana`.
Access `read`, `write`.
Sync tasks from accessible workspaces and projects. Approved delivery can create tasks.

[Vault](learn.md#vault)

<a id="connector-slack"></a>
### Slack

Source name `Slack`.
Access `read`.
Sync channel messages and their thread replies within the granted access.

[Vault](learn.md#vault)

<a id="connector-transcripts"></a>
### Meeting transcripts

Source name `Meeting transcripts`.
Access `read`.
Sync accessible meeting transcripts through Fireflies. To import an exported transcript file, use [Local folders](#connector-folders).

[Vault](learn.md#vault)

<a id="connector-dragon"></a>
### Taming the Dragon

Source name `Taming the Dragon`.
Access `read`, `write`.
Sync accessible Dragon records. A verified workspace export can supplement the connected source. Approved delivery can create tasks.

[Vault](learn.md#vault)

<a id="connector-folders"></a>
### Local folders

Source name `Local folders`.
Access `read`.
Watch the configured local folders for supported files. This connection needs no provider credentials and remains available while offline when its folders are mounted.

[Vault](learn.md#vault)
