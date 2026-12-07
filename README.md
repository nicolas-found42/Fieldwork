# Fieldwork

Fieldwork runs on your computer. Use it to turn meeting notes and account records into follow-ups, briefs, and sales decks. Review the draft and its sources before approving delivery.

[Download the Mac preview for Apple silicon](https://github.com/nicolas-found42/Fieldwork/releases/download/v0.1.0-preview.1/Fieldwork-macOS-arm64.dmg) · [Mac installation guide](https://nicolas-found42.github.io/Fieldwork/docs/quick-starts/#macos-menu-bar) · [Fieldwork manual](https://nicolas-found42.github.io/Fieldwork/docs/)

## Quick starts

### Quick start — macOS menu bar

The preview installs from Finder. The [Mac installation guide](https://nicolas-found42.github.io/Fieldwork/docs/quick-starts/#macos-menu-bar) shows how to move Fieldwork to Applications, open it for the first time, and save a note.

<a name="browser-demo"></a>
<a name="quick-start--browser"></a>
<a name="open-the-flight-desk"></a>

### Quick start — laptop

1. [Download the Fieldwork ZIP](https://github.com/nicolas-found42/Fieldwork/archive/refs/heads/main.zip). Unzip it and move **Fieldwork-main** into your home folder. On a Mac, open Finder and choose **Go → Home**.
2. Open **Terminal**. On a Mac, press **Command–Space**, type **Terminal**, then press **Return**. Paste the line below and press **Return**. Look for Python 3.11 or newer.

   ```sh
   python3 --version
   ```

   If you need Python or want help finding the folder, use the [step-by-step setup guide](https://nicolas-found42.github.io/Fieldwork/docs/quick-starts/#laptop).

3. Paste and run the two lines for your system, one at a time.

   **On macOS**

   ```sh
   cd "$HOME/Fieldwork-main"
   python3 app.py --writer recorded
   ```

   **On Linux**

   ```sh
   cd "$HOME/Fieldwork-main"
   python3 app.py --data "$HOME/fieldwork-workspace" --writer recorded
   ```

4. Open the address that appears after **Fieldwork is ready at**. Leave Terminal open while you work. To stop Fieldwork, click Terminal and press **Control–C**.

## Screenshots

**Home** opens the work session, review queue, and vault.

![Fieldwork Home with navigation to the account workspace, Review queue, and Vault](docs/screenshots/fieldwork-home.png)

**Draft review** shows draft copy beside its evidence and review controls. The account and records in this capture are fictional.

![Fieldwork draft review with a sales presentation and its evidence panel open](docs/screenshots/fieldwork-review.png)

## Learn

[Learn Fieldwork](https://nicolas-found42.github.io/Fieldwork/docs/learn/) follows a request from the workspace through review and delivery.

- <a name="vault"></a>[Vault](https://nicolas-found42.github.io/Fieldwork/docs/learn/#vault) holds the source records and notes available to Fieldwork.
- <a name="session"></a>[Session](https://nicolas-found42.github.io/Fieldwork/docs/learn/#session) keeps an account’s requests and notes together.
- <a name="review-queue"></a>[Review queue](https://nicolas-found42.github.io/Fieldwork/docs/learn/#review-queue) is where you check drafts against their sources before approval.

<a name="take-a-simulated-flight"></a>
<a name="try-the-managed-device-emulator"></a>

## Guides

- [Connect your files and accounts](https://nicolas-found42.github.io/Fieldwork/docs/guides/#connect-your-sources).
- <a name="review-a-draft-after-reconnecting"></a>[Review a draft after reconnecting](https://nicolas-found42.github.io/Fieldwork/docs/guides/#review-a-draft-after-reconnecting).
- <a name="use-the-selected-local-model"></a>[Set up and check the local model](https://nicolas-found42.github.io/Fieldwork/docs/guides/#use-the-selected-local-model).
- <a name="dictate-a-request-on-apple-silicon"></a>[Dictate a request on Apple Silicon](https://nicolas-found42.github.io/Fieldwork/docs/guides/#dictate-a-request-on-apple-silicon).
- <a name="install-a-managed-workspace"></a>[Install an administrator-managed workspace](https://nicolas-found42.github.io/Fieldwork/docs/managed-pilot/#install-on-a-mac).
- <a name="evaluate-an-installation"></a>[Evaluate an installation](https://nicolas-found42.github.io/Fieldwork/docs/guides/#evaluate-an-installation).

<a name="vault-models-and-adapters"></a>

## Reference

- <a name="workspace-storage"></a>[Workspace storage](https://nicolas-found42.github.io/Fieldwork/docs/reference/#app) and <a name="writer-settings"></a>[writer settings](https://nicolas-found42.github.io/Fieldwork/docs/reference/#app-writer).
- <a name="downloads-and-destinations"></a>[Download formats and delivery destinations](https://nicolas-found42.github.io/Fieldwork/docs/reference/#downloads).
- <a name="browser-build-and-deployment"></a>[Build and check the documentation site](https://nicolas-found42.github.io/Fieldwork/docs/guides/#build-the-documentation).
- [Measured draft quality](https://nicolas-found42.github.io/Fieldwork/docs/workspace-review/offline-acceptance/) and [screenshot gallery](https://nicolas-found42.github.io/Fieldwork/docs/workspace-review/).
