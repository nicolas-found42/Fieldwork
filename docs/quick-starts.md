# Quick starts

Open Fieldwork on your own computer. Choose the [Mac download](#macos-menu-bar) for Apple silicon or [run Fieldwork from source](#laptop) on macOS or Linux.

<a name="macos-menu-bar"></a>
<a name="quick-start--macos-menu-bar"></a>

## Install Fieldwork on your Mac

You can install Fieldwork in Finder. It includes Python and runs on Mac computers with an Apple M-series chip and macOS 12 or later. To check your Mac, choose **Apple menu → About This Mac**.

1. [Download the Fieldwork preview for Apple silicon](https://github.com/nicolas-found42/Fieldwork/releases/download/v0.1.0-preview.1/Fieldwork-macOS-arm64.dmg).
2. In Finder, open **Downloads** and double-click **Fieldwork-macOS-arm64.dmg**. In the window that opens, drag **Fieldwork** onto the **Applications** folder.
3. In Finder, open **Applications** and double-click **Fieldwork**. If your Mac asks you to confirm, click **Open**. If it says Apple can’t check the app or verify its developer, follow [Allow the preview to open](#allow-the-preview-to-open). Fieldwork opens a window and adds a **Fieldwork** menu at the top of your screen.
4. On **Home**, choose **Open Sales & Market**, then **Start session**. Type a request and choose [**Save as note**](reference.md#session-note). Look for your note in the **Session notebook**.

Choose **Quit Fieldwork** from the Fieldwork menu when you’re done. For model-assisted drafting, follow [Set up the local model](guides.md#use-the-selected-local-model).

### Allow the preview to open

The preview is awaiting Apple notarization. Use these steps for the copy downloaded from the Fieldwork release above.

1. Close the alert after trying to open Fieldwork from **Applications**.
2. On macOS 13 or later, choose **Apple menu → System Settings → Privacy & Security**. On macOS 12, choose **Apple menu → System Preferences → Security & Privacy → General**.
3. Find Fieldwork and click **Open Anyway**. Click **Open** when macOS asks you to confirm.

After this, open Fieldwork from **Applications** as usual. [Apple’s first-launch instructions](https://support.apple.com/en-us/102445)

<a name="laptop"></a>
<a name="open-the-flight-desk"></a>
<a name="run-the-python-server-on-a-laptop"></a>
<a name="quick-start--laptop"></a>
<a name="browser-demo"></a>
<a name="quick-start--browser"></a>

## Open Fieldwork on your laptop

You’ll open your [local workspace](learn.md#workspace) and save your first note. You can do this with Python alone.

### 1. Download and unpack Fieldwork

1. [Download Fieldwork as a ZIP](https://github.com/nicolas-found42/Fieldwork/archive/refs/heads/main.zip). The download normally appears in **Downloads**.
2. Double-click the ZIP to unpack it. Open the new **Fieldwork-main** folder and check that it contains [**app.py**](reference.md#app).
3. Move the **Fieldwork-main** folder into your home folder. On macOS, open Finder and choose **Go → Home** to find it. On Linux, choose **Home** in your file manager. Keep the folder name **Fieldwork-main** so the commands below work as written.

### 2. Open Terminal and check Python

**Terminal** is where you paste the setup commands. On macOS, press **Command–Space**, type **Terminal**, and press **Return**. On Linux, open **Terminal** from your applications menu.

Copy the line below into Terminal. Press **Return** to run it. When the guide shows several lines, run each line in order and wait for it to finish.

```sh
python3 --version
```

If Terminal prints a version of **3.11 or newer**, continue. If Python is missing or older, run the [macOS Python installer](https://www.python.org/downloads/macos/) or install Python 3.11 or newer through your Linux distribution. Close and reopen Terminal after installing it, then run the version check again.

### 3. Start Fieldwork

Enter the folder you moved in step 1.

```sh
cd "$HOME/Fieldwork-main"
```

Terminal usually prints nothing when you change folders successfully. If it says **No such file or directory**, check the folder name and location in Finder or your file manager before continuing.

The next command starts the [local Fieldwork service](reference.md#app) with the [built-in writer](reference.md#app-writer).

**On macOS**, run this command. The default workspace uses an encrypted disk image. macOS may ask you to unlock your login keychain.

```sh
python3 app.py --writer recorded
```

**On Linux**, run this command to use a folder under your home directory. This option stores ordinary local files. See [workspace storage](reference.md#app-data).

```sh
python3 app.py --data "$HOME/fieldwork-workspace" --writer recorded
```

Wait for a line beginning **Fieldwork is ready at**. Open the address it prints in your browser. It normally looks like [http://127.0.0.1:8741/](http://127.0.0.1:8741/). That address opens the workspace on your own computer.

Keep the Terminal window open while you use Fieldwork. When you’re done, click the Terminal window and press **Control–C**. To start again, repeat the same launch command. Your [workspace](learn.md#workspace) keeps its records and settings.

If you see **Address already in use**, open [http://127.0.0.1:8741/](http://127.0.0.1:8741/) to check if Fieldwork is already running. If you see something else there, add [`--port 0`](reference.md#app-port) to the end of your launch command and open the new address Fieldwork prints.

### 4. Save your first note

1. From **Home**, choose **Open Sales & Market**, then **Start session**.
2. In **Request**, type a line such as **Send the updated checklist after review**.
3. Choose [**Save as note**](reference.md#session-note). The note appears in the **Session notebook** on the same page.

You can now [add your own files](guides.md#connect-your-sources) or [set up the local model](guides.md#use-the-selected-local-model) for model-assisted drafts. The [recorded writer](reference.md#app-writer) in the launch commands lets you start without Ollama.

For a computer enrolled by your administrator, follow the [managed workspace installation](managed-pilot.md#install-on-a-mac).

## Build the macOS menu bar app

Use this route on macOS 12 or newer. Complete the laptop steps through the Python version check first. If Fieldwork is running in Terminal, press **Control–C** before opening the menu bar app. Both use the same default workspace.

### 1. Install Apple’s Command Line Tools

Open Terminal and run this line. If macOS opens an installer, follow its prompts and wait for it to finish. If it says the tools are already installed, continue.

```sh
xcode-select --install
```

### 2. Build Fieldwork.app

Run these lines one at a time. The [build command](reference.md#macos-build) prints **Built** and the application path when it finishes.

```sh
cd "$HOME/Fieldwork-main"
macos/build.sh "$HOME/Applications/Fieldwork.app"
```

### 3. Open Fieldwork from the menu bar

1. In Finder choose **Go → Go to Folder**. Paste `~/Applications` and press **Return**. Double-click [**Fieldwork.app**](reference.md#desktop). If Finder shows a confirmation, choose **Open**.
2. Find **Fieldwork** in the menu bar at the top of the screen. Choose **Open Fieldwork** to see **Home**. Use **Quit Fieldwork** in that menu when you’re done.

If the build says **Choose a new bundle path**, choose another app filename in the build command or move the old app aside in Finder. To start drafting with the menu bar app’s default writer, follow [Set up the local model](guides.md#use-the-selected-local-model).
