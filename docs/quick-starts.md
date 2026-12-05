# Quick starts

Choose the browser demo, the Python server on a laptop, or the macOS menu bar app.

<a name="quick-start--browser"></a>

## Browser demo

Use fictional records to draft offline and download an editable [PowerPoint deck](reference.md#export-pptx). The first visit needs a connection to load and cache the demo.

1. Open the [Fieldwork demo](https://nicolas-found42.github.io/Fieldwork/). From **Home**, open **gtm-agent**, select **Fenwick Supply**, and choose **Start session**.
2. Visit **Connections** to see the fictional sources. Open **Home** and choose **Resume session** to return to Fenwick Supply. Use **Go offline** if the demo is online.
3. Enter “Create a sales deck for the partner meeting.” in **Request**, then choose **Run request**. [Sales presentations](reference.md#output-deck)
4. Open **Review queue** and select **Fenwick Supply sales presentation** when the draft is ready. Open a numbered citation to inspect its source. Under **Download**, choose **PowerPoint** to save the deck with its speaker notes. [Downloads](reference.md#downloads)
5. Open **Vault** to search across the fictional records, then return to **gtm-agent**. Choose **Reconnect & sync** to check the draft for changed sources. **Activity** shows simulated delivery when you approve a draft. [Delivery](learn.md#delivery)

Reopen the cached demo offline in the same browser profile. [How browser workspaces differ from laptop workspaces](learn.md#workspace)

<a name="laptop"></a>
<a name="open-the-flight-desk"></a>
<a name="quick-start--laptop"></a>

## Run the Python server on a laptop

Open the laptop workspace and start work from a local source. Install Git and Python 3.11 or newer. Install and start Ollama, then clone Fieldwork and download the models. The downloads need a connection the first time. [Install Ollama](https://ollama.com/download) · [Python launch reference](reference.md#app)

```sh
git clone https://github.com/nicolas-found42/Fieldwork.git
cd Fieldwork
ollama pull gemma4:26b
ollama pull all-minilm:22m
```

On macOS, start the server with its default workspace. [Local writer modes](reference.md#app-writer)

```sh
python3 app.py
```

On Linux, start the server with an explicit plaintext workspace directory. [Choose a workspace directory](reference.md#app-data)

```sh
python3 app.py --data "$HOME/fieldwork-workspace"
```

1. Open the loopback URL printed in the terminal.
2. Open **Connections** and choose [**Local folders**](reference.md#connector-folders) to add a folder of working documents. If you prefer to use a provider, follow the [account connection guide](connect-account-sources.md).
3. Open **gtm-agent**, select an account, and choose **Start session**. If the account is new, choose **Add account** first. Enter a brief request under **Request**, then choose **Run request**. Open **Review queue** when the draft is ready. [Review queue](learn.md#review-queue)

To try the Python server with fictional data, use [demo mode](reference.md#app-demo) in a [separate folder](reference.md#app-data) with the [recorded writer](reference.md#app-writer).

```sh
python3 app.py --demo --data "$(mktemp -d)" --writer recorded
```

For an administrator-enrolled laptop, use the [managed workspace installation](managed-pilot.md#install-on-a-mac).

<a name="macos-menu-bar"></a>
<a name="quick-start--macos-menu-bar"></a>

## Build the macOS menu bar app

Open the same laptop workspace from the **Fieldwork** menu bar item. Use macOS 12 or later with Apple Command Line Tools and Python 3.11 or newer. Provision the models as in the [laptop quick start](#laptop). From a source checkout, build to an unused `.app` path. [Native build reference](reference.md#macos-build)

```sh
macos/build.sh "$HOME/Applications/Fieldwork.app"
```

1. Open **Fieldwork.app** in Finder.
2. Choose **Open Fieldwork** from the Fieldwork menu bar item. Choose **Start session** or **End session** from the same menu. To enable **Control–Shift–Space**, select **Global session shortcut** in the menu. [Desktop controls](reference.md#desktop)
3. Use **Connections** to add sources and **gtm-agent** to start your first session. The native app uses your local Python installation and starts the server for you. [Encrypted workspace options](reference.md#app-encrypted-image) · [Connect your sources](guides.md#connect-your-sources)
