import AppKit
import Carbon.HIToolbox
import ServiceManagement
import WebKit

private let hotKeyID = EventHotKeyID(signature: 0x46574B31, id: 1)
// VoiceOver uses Control–Option–Space to activate the focused item.
private let sessionShortcutModifiers = UInt32(controlKey | shiftKey)
private let sessionShortcutPreference = "globalSessionShortcutEnabled"
private let shortcutUnavailable = "Control–Shift–Space is unavailable. Use Start session or End session in the Fieldwork menu."

private let handleHotKey: EventHandlerUPP = { _, event, context in
    guard let event, let context else { return OSStatus(eventNotHandledErr) }
    var received = EventHotKeyID()
    let status = GetEventParameter(
        event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID),
        nil, MemoryLayout<EventHotKeyID>.size, nil, &received
    )
    guard status == noErr, received.signature == hotKeyID.signature, received.id == hotKeyID.id else {
        return OSStatus(eventNotHandledErr)
    }
    let app = Unmanaged<FieldworkShell>.fromOpaque(context).takeUnretainedValue()
    DispatchQueue.main.async { app.toggleSession() }
    return noErr
}

private func deskURL(from line: String) -> URL? {
    let prefix = "Fieldwork is ready at "
    guard line.hasPrefix(prefix),
          let address = URL(string: String(line.dropFirst(prefix.count))),
          address.scheme == "http", address.host == "127.0.0.1",
          let port = address.port, (1...65535).contains(port),
          address.path == "/" else { return nil }
    var local = URLComponents()
    local.scheme = "http"
    local.host = "localhost"
    local.port = port
    local.path = "/"
    return local.url
}

private struct SessionCommand: Encodable {
    let script = "return await window.fieldworkToggleSession(active)"
    let arguments: [String: Bool]

    init(active: Bool) {
        arguments = ["active": active]
    }
}

@MainActor
private final class FieldworkShell: NSObject, NSApplicationDelegate, NSMenuDelegate, NSWindowDelegate,
    WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler, WKDownloadDelegate
{
    private var server: Process?
    private var stdout: Pipe?
    private var serverOutput = Data()
    private var home: URL?
    private var webView: WKWebView?
    private var window: NSWindow?
    private var statusItem: NSStatusItem?
    private var sessionItem: NSMenuItem?
    private var shortcutItem: NSMenuItem?
    private var statusMessageItem: NSMenuItem?
    private var statusMessage: String?
    private var workspaceProblem: String?
    private var startupIsSlow = false
    private var loginItem: NSMenuItem?
    private var hotKey: EventHotKeyRef?
    private var hotKeyHandler: EventHandlerRef?
    private var active = false
    private var loaded = false
    private var shouldOpen = false
    private var shouldToggle = false
    private var sessionTarget: Bool?
    private var quitting = false
    private var managingWorkspace = false
    private var workspaceRevoked = false
    private var quitReply: NSApplication?
    private var quitPreparationCheck: DispatchWorkItem?
    private var downloads: [ObjectIdentifier: (temporary: URL, target: URL, replace: Bool)] = [:]
    private let cancelledDownloads = NSHashTable<WKDownload>.weakObjects()
    private let bundlesPython = Bundle.main.object(forInfoDictionaryKey: "FieldworkBundledPython") as? Bool == true

    func applicationDidFinishLaunching(_ notification: Notification) {
        let bar = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem = bar
        bar.button?.title = "Fieldwork"
        bar.button?.imagePosition = .imageTrailing

        let menu = NSMenu()
        menu.autoenablesItems = false
        let openItem = NSMenuItem(title: "Open Fieldwork", action: #selector(openDesk), keyEquivalent: "")
        let sessionItem = NSMenuItem(title: "Start session", action: #selector(toggleSession), keyEquivalent: "")
        self.sessionItem = sessionItem
        openItem.target = self
        sessionItem.target = self
        menu.addItem(openItem)
        menu.addItem(sessionItem)
        let status = NSMenuItem(title: "Show Fieldwork status…", action: #selector(showStatus), keyEquivalent: "")
        status.target = self
        status.isHidden = true
        statusMessageItem = status
        menu.addItem(status)
        menu.addItem(.separator())
        let shortcut = NSMenuItem(title: "Global session shortcut (Control–Shift–Space)",
            action: #selector(toggleSessionShortcut), keyEquivalent: "")
        shortcut.target = self
        shortcutItem = shortcut
        menu.addItem(shortcut)
        if UserDefaults.standard.bool(forKey: sessionShortcutPreference) {
            if installHotKey() {
                shortcut.state = .on
            } else {
                statusMessage = shortcutUnavailable
            }
        }
        if #available(macOS 13.0, *) {
            let item = NSMenuItem(title: "Open at login", action: #selector(toggleLoginItem), keyEquivalent: "")
            item.target = self
            loginItem = item
            menu.addItem(item)
        }
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit Fieldwork", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        menu.delegate = self
        bar.menu = menu
        startServer()
        if bundlesPython { openDesk() }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if bundlesPython { openDesk() }
        return true
    }

    @objc private func toggleSessionShortcut() {
        if statusMessage == shortcutUnavailable { statusMessage = nil }
        if hotKey != nil {
            removeHotKey()
        } else if !installHotKey() {
            report(shortcutUnavailable)
        }
        let enabled = hotKey != nil
        UserDefaults.standard.set(enabled, forKey: sessionShortcutPreference)
        shortcutItem?.state = enabled ? .on : .off
        updateStatusItem()
    }

    func menuWillOpen(_ menu: NSMenu) {
        if #available(macOS 13.0, *) {
            let status = SMAppService.mainApp.status
            loginItem?.state = status == .enabled ? .on : status == .requiresApproval ? .mixed : .off
        }
    }

    @objc private func toggleLoginItem() {
        guard #available(macOS 13.0, *) else { return }
        let service = SMAppService.mainApp
        do {
            switch service.status {
            case .enabled:
                try service.unregister()
            case .requiresApproval:
                SMAppService.openSystemSettingsLoginItems()
            default:
                try service.register()
                if service.status == .requiresApproval { SMAppService.openSystemSettingsLoginItems() }
            }
        } catch {
            report("Fieldwork could not change its login setting. Check Login Items in System Settings.")
        }
    }

    private func installHotKey() -> Bool {
        var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyReleased))
        let context = Unmanaged.passUnretained(self).toOpaque()
        let target = GetApplicationEventTarget()
        guard InstallEventHandler(target, handleHotKey, 1, &spec, context, &hotKeyHandler) == noErr else { return false }
        guard RegisterEventHotKey(UInt32(kVK_Space), sessionShortcutModifiers, hotKeyID, target, 0, &hotKey) == noErr else {
            removeHotKey()
            return false
        }
        return true
    }

    private func removeHotKey() {
        if let hotKey { UnregisterEventHotKey(hotKey) }
        if let hotKeyHandler { RemoveEventHandler(hotKeyHandler) }
        hotKey = nil
        hotKeyHandler = nil
    }

    private func startServer() {
        guard server == nil else { return }
        workspaceProblem = nil
        startupIsSlow = false
        guard let resources = Bundle.main.resourceURL else {
            workspaceFailed("The app’s workspace files are missing. Rebuild Fieldwork and try again.")
            return
        }
        serverOutput.removeAll()
        let process = Process()
        let env = ProcessInfo.processInfo.environment
        managingWorkspace = false
        workspaceRevoked = false
        guard let python = pythonExecutable(env) else {
            workspaceFailed(bundlesPython
                ? "Fieldwork can’t find its bundled runtime. Download and reinstall Fieldwork."
                : "Fieldwork needs Python 3.11 or later. Rebuild it with a local Python installation.")
            return
        }
        process.executableURL = URL(fileURLWithPath: python)
        process.currentDirectoryURL = resources
        let usingBundledPython = bundlesPython && env["FIELDWORK_PYTHON"] == nil
        let entryPoint = usingBundledPython ? "bundled_service.py" : "app.py"
        var arguments = [resources.appendingPathComponent(entryPoint).path, "--port", "0"]
        if let profile = env["FIELDWORK_MANAGED_PROFILE"] {
            arguments += ["--managed-profile", NSString(string: profile).expandingTildeInPath]
            managingWorkspace = true
        } else if let workspace = env["FIELDWORK_DATA"] {
            arguments += ["--data", workspace]
        } else if let image = env["FIELDWORK_ENCRYPTED_IMAGE"] {
            arguments += ["--encrypted-image", image]
        } else if let profile = Bundle.main.object(forInfoDictionaryKey: "FieldworkManagedProfile") as? String {
            arguments += ["--managed-profile", NSString(string: profile).expandingTildeInPath]
            managingWorkspace = true
        }
        if let writer = env["FIELDWORK_WRITER"] {
            arguments += ["--writer", writer]
        }
        process.arguments = arguments
        var runtimeEnvironment = env
        runtimeEnvironment["PATH"] = [URL(fileURLWithPath: python).deletingLastPathComponent().path,
            env["PATH"] ?? "", "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"].joined(separator: ":")
        runtimeEnvironment["PYTHONDONTWRITEBYTECODE"] = "1"
        if usingBundledPython {
            runtimeEnvironment["PYTHONHOME"] = resources.appendingPathComponent("python").path
            runtimeEnvironment["PYTHONPATH"] = nil
            runtimeEnvironment["PYTHONNOUSERSITE"] = "1"
        }
        if runtimeEnvironment["FIELDWORK_VOICE_CLI"] == nil,
           let cli = Bundle.main.object(forInfoDictionaryKey: "FieldworkVoiceCLI") as? String {
            runtimeEnvironment["FIELDWORK_VOICE_CLI"] = cli
        }
        process.environment = runtimeEnvironment
        process.standardInput = FileHandle.nullDevice
        let output = Pipe()
        process.standardOutput = output
        process.standardError = output
        stdout = output
        output.fileHandleForReading.readabilityHandler = { [weak self, weak process] handle in
            let bytes = handle.availableData
            if bytes.isEmpty { handle.readabilityHandler = nil }
            DispatchQueue.main.async { [weak self, weak process] in
                guard let self, let process, self.server === process else { return }
                self.receive(bytes)
            }
        }
        process.terminationHandler = { [weak self] process in
            DispatchQueue.main.async { self?.serverStopped(process) }
        }
        do {
            try process.run()
            server = process
            showWorkspacePlaceholder()
            updateStatusItem()
            DispatchQueue.main.asyncAfter(deadline: .now() + .seconds(12)) { [weak self, weak process] in
                guard let self, let process, self.server === process, self.home == nil else { return }
                self.startupIsSlow = true
                self.showWorkspacePlaceholder()
                self.updateStatusItem()
            }
        } catch {
            stdout?.fileHandleForReading.readabilityHandler = nil
            stdout = nil
            workspaceFailed(bundlesPython
                ? "Fieldwork couldn’t start. Download and reinstall Fieldwork."
                : "Fieldwork could not start. Rebuild it with a working local Python installation.")
        }
    }

    private func pythonExecutable(_ environment: [String: String]) -> String? {
        if let explicit = environment["FIELDWORK_PYTHON"] {
            return FileManager.default.isExecutableFile(atPath: explicit) ? explicit : nil
        }
        if bundlesPython {
            guard let bundled = Bundle.main.url(forAuxiliaryExecutable: "FieldworkPython"),
                  FileManager.default.isExecutableFile(atPath: bundled.path) else { return nil }
            return bundled.path
        }
        let configured = Bundle.main.object(forInfoDictionaryKey: "FieldworkPython") as? String
        let candidates = [configured, "/opt/homebrew/bin/python3", "/usr/local/bin/python3"].compactMap { $0 }
        return candidates.first { FileManager.default.isExecutableFile(atPath: $0) }
    }

    private func receive(_ bytes: Data) {
        serverOutput.append(bytes)
        while let end = serverOutput.firstIndex(of: 10) {
            let line = String(decoding: serverOutput[..<end], as: UTF8.self)
            serverOutput.removeSubrange(...end)
            if line.contains("This managed workspace has been revoked.") {
                workspaceRevoked = true
            }
            if home == nil, let url = deskURL(from: line) {
                home = url
                if quitting {
                    stopService()
                } else if shouldOpen || shouldToggle {
                    loadWorkspace(at: url)
                }
                updateStatusItem()
                return
            }
            // Startup errors can contain instructions to unlock the local vault.
            if home == nil && !line.isEmpty { NSLog("%@", line) }
        }
    }

    private func serverStopped(_ process: Process) {
        guard server === process else { return }
        stdout?.fileHandleForReading.readabilityHandler = nil
        stdout = nil
        server = nil
        home = nil
        detachWorkspace()
        if quitting {
            finishQuit()
        } else if workspaceRevoked {
            workspaceFailed("Your administrator revoked this workspace. Contact them to restore access.")
        } else if managingWorkspace {
            workspaceFailed("Fieldwork lost access to your managed workspace. Try again, or contact your administrator if the problem continues.")
        } else {
            workspaceFailed("Fieldwork couldn’t open your local workspace. If your login keychain is locked, unlock it and try again. Details are available in Console.")
        }
    }

    @objc private func openDesk() {
        if quitting { return }
        if window == nil {
            let style: NSWindow.StyleMask = [.titled, .closable, .miniaturizable, .resizable]
            let visible = NSScreen.main?.visibleFrame
            let available = visible.map { NSWindow.contentRect(forFrameRect: $0.insetBy(dx: 12, dy: 12), styleMask: style) }
            let frame = NSRect(x: 0, y: 0, width: min(1200, available?.width ?? 1200),
                height: min(830, available?.height ?? 830))
            let desk = NSWindow(contentRect: frame, styleMask: style, backing: .buffered, defer: false)
            desk.title = "Fieldwork"
            desk.contentMinSize = NSSize(width: min(390, frame.width), height: min(500, frame.height))
            desk.isReleasedWhenClosed = false
            desk.autorecalculatesKeyViewLoop = true
            desk.delegate = self
            if let visible {
                desk.setFrameOrigin(NSPoint(x: visible.midX - desk.frame.width / 2, y: visible.midY - desk.frame.height / 2))
            } else {
                desk.center()
            }
            self.window = desk
        }
        shouldOpen = true
        if let home, webView == nil, workspaceProblem == nil {
            loadWorkspace(at: home)
        } else if webView == nil {
            showWorkspacePlaceholder()
        }
        updateStatusItem()
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc private func retryWorkspace() {
        guard !quitting else { return }
        workspaceProblem = nil
        if let home {
            loadWorkspace(at: home)
        } else {
            startServer()
        }
        updateStatusItem()
    }

    private func loadWorkspace(at url: URL) {
        guard let window, webView == nil else { return }
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.userContentController.add(self, name: "fieldworkSession")
        let web = WKWebView(frame: window.contentLayoutRect, configuration: config)
        web.navigationDelegate = self
        web.uiDelegate = self
        window.contentView = web
        webView = web
        web.load(URLRequest(url: url))
    }

    private func detachWorkspace() {
        loaded = false
        active = false
        sessionTarget = nil
        shouldToggle = false
        let previous = webView
        webView = nil
        previous?.configuration.userContentController.removeScriptMessageHandler(forName: "fieldworkSession")
        previous?.stopLoading()
    }

    private func workspaceFailed(_ text: String) {
        NSLog("%@", text)
        workspaceProblem = text
        shouldToggle = false
        showWorkspacePlaceholder()
        updateStatusItem()
    }

    private func showWorkspacePlaceholder() {
        guard let window, webView == nil else { return }
        let content = NSView(frame: window.contentLayoutRect)
        let title = NSTextField(labelWithString: workspaceProblem != nil ? "Workspace unavailable" : "Opening your workspace…")
        title.font = .systemFont(ofSize: 21, weight: .semibold)
        let detail = NSTextField(wrappingLabelWithString: workspaceProblem ?? (startupIsSlow
            ? "This is taking longer than usual. If macOS asks to unlock your login keychain, follow the prompt."
            : "Fieldwork is opening the workspace on this Mac."))
        detail.font = .systemFont(ofSize: NSFont.systemFontSize)
        let stack = NSStackView(views: [title, detail])
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 10
        stack.translatesAutoresizingMaskIntoConstraints = false
        if workspaceProblem != nil {
            let retry = NSButton(title: "Try Again", target: self, action: #selector(retryWorkspace))
            retry.keyEquivalent = "\r"
            stack.addArrangedSubview(retry)
        }
        content.addSubview(stack)
        let preferredWidth = stack.widthAnchor.constraint(equalTo: content.widthAnchor, constant: -48)
        preferredWidth.priority = .defaultHigh
        NSLayoutConstraint.activate([
            stack.centerXAnchor.constraint(equalTo: content.centerXAnchor),
            stack.centerYAnchor.constraint(equalTo: content.centerYAnchor),
            stack.widthAnchor.constraint(lessThanOrEqualToConstant: 370),
            preferredWidth,
            stack.leadingAnchor.constraint(greaterThanOrEqualTo: content.leadingAnchor, constant: 24),
            stack.trailingAnchor.constraint(lessThanOrEqualTo: content.trailingAnchor, constant: -24),
            detail.widthAnchor.constraint(equalTo: stack.widthAnchor),
        ])
        window.contentView = content
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        shouldOpen = false
        shouldToggle = false
        updateStatusItem()
        sender.orderOut(nil)
        return false
    }

    @objc func toggleSession() {
        if sessionTarget != nil || quitting { return }
        if workspaceProblem != nil {
            openDesk()
            return
        }
        if !loaded {
            shouldToggle.toggle()
            if shouldToggle { openDesk() }
            updateStatusItem()
            return
        }
        if !active { openDesk() }
        setSession(!active)
    }

    private func setSession(_ requested: Bool) {
        guard let webView, sessionTarget == nil else { return }
        let command = SessionCommand(active: requested)
        sessionTarget = requested
        updateStatusItem()
        webView.callAsyncJavaScript(command.script,
            arguments: command.arguments, in: nil, in: .page) { [weak self, weak webView] result in
            guard let self, let webView, self.webView === webView else { return }
            self.sessionTarget = nil
            if case .success(let state) = result, let label = state as? String, label == "active" || label == "closed" {
                self.active = label == "active"
                if self.active != requested && !self.quitting && self.window?.isVisible != true {
                    self.report(requested
                        ? "Fieldwork couldn’t start the session. Open Fieldwork and try again."
                        : "Fieldwork couldn’t end the session. Open Fieldwork to check it and try again.")
                }
            } else if !self.quitting {
                self.report("Fieldwork could not change the session. Open Fieldwork and try again.")
            }
            self.updateStatusItem()
            if self.quitting {
                if requested && self.active {
                    self.setSession(false)
                } else {
                    self.stopService()
                }
            }
        }
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == "fieldworkSession", message.frameInfo.isMainFrame,
              webView?.configuration.userContentController === userContentController,
              localURL(message.frameInfo.request.url), let session = message.body as? Bool else { return }
        loaded = true
        active = session
        if shouldToggle {
            shouldToggle = false
            if !session { setSession(true) }
        }
        updateStatusItem()
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        workspaceViewFailed(webView, error: error)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        workspaceViewFailed(webView, error: error)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        workspaceViewFailed(webView)
    }

    private func workspaceViewFailed(_ webView: WKWebView, error: Error? = nil) {
        guard self.webView === webView else { return }
        if let failure = error as NSError?,
           (failure.domain == NSURLErrorDomain && failure.code == NSURLErrorCancelled)
               || (failure.domain == "WebKitErrorDomain" && failure.code == 102) {
            // WebKit cancels ordinary navigations when it hands off a link or download.
            return
        }
        detachWorkspace()
        if quitting {
            stopService()
        } else {
            workspaceFailed("The workspace view closed unexpectedly. Reopen it to check your session.")
        }
    }

    private func localURL(_ url: URL?) -> Bool {
        guard let home, let url else { return false }
        return url.scheme == home.scheme && url.host == home.host && url.port == home.port
    }

    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin,
        initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType,
        decisionHandler: @escaping (WKPermissionDecision) -> Void)
    {
        let local = localURL(frame.request.url) && origin.host == home?.host && origin.port == home?.port
        decisionHandler(local && frame.isMainFrame && type == .microphone ? .prompt : .deny)
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void)
    {
        if action.targetFrame == nil {
            // The UI delegate handles new windows. It requires a click in the desk.
            return decisionHandler(.allow)
        }
        if openExternalLink(action) { return decisionHandler(.cancel) }
        guard localURL(action.request.url) else { return decisionHandler(.cancel) }
        decisionHandler(action.shouldPerformDownload ? .download : .allow)
    }

    private func openExternalLink(_ action: WKNavigationAction) -> Bool {
        guard action.navigationType == .linkActivated, action.sourceFrame.isMainFrame,
              localURL(action.sourceFrame.request.url), let url = action.request.url,
              url.scheme == "https", url.host != nil, url.user == nil, url.password == nil else { return false }
        return NSWorkspace.shared.open(url)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
        for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView?
    {
        if action.navigationType == .linkActivated, localURL(action.request.url) {
            webView.load(action.request)
        } else {
            _ = openExternalLink(action)
        }
        return nil
    }

    func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
        decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void)
    {
        guard localURL(response.response.url) else { return decisionHandler(.cancel) }
        let http = response.response as? HTTPURLResponse
        let disposition = http?.value(forHTTPHeaderField: "Content-Disposition")?.lowercased()
        decisionHandler(disposition?.hasPrefix("attachment") == true ? .download : .allow)
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String,
        completionHandler: @escaping (URL?) -> Void)
    {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = suggestedFilename
        let finish: (NSApplication.ModalResponse) -> Void = { result in
            guard result == .OK, let target = panel.url else {
                self.cancelledDownloads.add(download)
                completionHandler(nil)
                return
            }
            let temporary = target.deletingLastPathComponent().appendingPathComponent(".fieldwork-\(UUID().uuidString).tmp")
            self.downloads[ObjectIdentifier(download)] = (temporary, target, FileManager.default.fileExists(atPath: target.path))
            completionHandler(temporary)
        }
        if let window, window.isVisible {
            panel.beginSheetModal(for: window, completionHandler: finish)
        } else {
            panel.begin(completionHandler: finish)
        }
    }

    func downloadDidFinish(_ download: WKDownload) {
        guard let destination = downloads.removeValue(forKey: ObjectIdentifier(download)) else { return }
        defer { try? FileManager.default.removeItem(at: destination.temporary) }
        do {
            if destination.replace {
                _ = try FileManager.default.replaceItemAt(destination.target, withItemAt: destination.temporary)
            } else {
                try FileManager.default.moveItem(at: destination.temporary, to: destination.target)
            }
        } catch {
            report("Fieldwork could not save the export. Choose another destination.")
        }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        if cancelledDownloads.contains(download) {
            cancelledDownloads.remove(download)
            return
        }
        if let destination = downloads.removeValue(forKey: ObjectIdentifier(download)) {
            try? FileManager.default.removeItem(at: destination.temporary)
        }
        report("The draft export didn’t finish. Try downloading it again.")
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard server != nil else { return .terminateNow }
        if quitting { return .terminateLater }
        quitting = true
        quitReply = sender
        shouldToggle = false
        updateStatusItem()
        // Give a pending workspace attachment or session change time to finish safely.
        let check = DispatchWorkItem { [weak self] in
            guard let self, let reply = self.quitReply else { return }
            self.quitPreparationCheck = nil
            self.quitReply = nil
            self.quitting = false
            reply.reply(toApplicationShouldTerminate: false)
            self.report(self.home == nil
                ? "Fieldwork is still opening your workspace. Complete any macOS prompts, then try quitting again."
                : "Fieldwork is still changing your session. Wait for it to finish, then try quitting again.")
            self.updateStatusItem()
        }
        quitPreparationCheck = check
        DispatchQueue.main.asyncAfter(deadline: .now() + .seconds(15), execute: check)
        if sessionTarget == nil {
            if active && webView != nil {
                setSession(false)
            } else {
                stopService()
            }
        }
        return .terminateLater
    }

    private func stopService() {
        guard let server else {
            finishQuit()
            return
        }
        // Wait for workspace attachment and the service's shutdown handler.
        if home != nil {
            quitPreparationCheck?.cancel()
            quitPreparationCheck = nil
            if server.isRunning { server.terminate() }
        }
    }

    private func finishQuit() {
        quitPreparationCheck?.cancel()
        quitPreparationCheck = nil
        let reply = quitReply
        quitReply = nil
        reply?.reply(toApplicationShouldTerminate: true)
    }

    func probeImmediateQuit() -> Bool {
        // A caller must explicitly select disposable data for this terminal-only probe.
        let environment = ProcessInfo.processInfo.environment
        guard environment["FIELDWORK_DATA"] != nil,
              environment["FIELDWORK_MANAGED_PROFILE"] == nil else { return false }
        startServer()
        guard let process = server else { return false }
        quitting = true
        stopService()
        let deadline = Date().addingTimeInterval(20)
        while server != nil && Date() < deadline {
            RunLoop.main.run(until: Date().addingTimeInterval(0.05))
        }
        guard server == nil else {
            if process.isRunning { process.terminate() }
            return false
        }
        return process.terminationReason == .exit && process.terminationStatus == 0
    }

    func applicationWillTerminate(_ notification: Notification) {
        removeHotKey()
        stdout?.fileHandleForReading.readabilityHandler = nil
        if let server, server.isRunning { server.terminate() }
    }

    private func report(_ text: String) {
        NSLog("%@", text)
        if let window, window.isVisible {
            let alert = NSAlert()
            alert.messageText = text
            alert.beginSheetModal(for: window)
        } else {
            statusMessage = text
            updateStatusItem()
        }
    }

    private func updateStatusItem() {
        let problem = workspaceProblem ?? statusMessage
        statusMessageItem?.isHidden = problem == nil
        let session: String
        let symbol: String?
        if quitting {
            sessionItem?.title = "Quitting Fieldwork…"
            session = "quitting"
            symbol = "ellipsis.circle"
        } else if let sessionTarget {
            sessionItem?.title = sessionTarget ? "Starting session…" : "Ending session…"
            session = sessionTarget ? "starting session" : "ending session"
            symbol = "ellipsis.circle"
        } else if shouldToggle {
            sessionItem?.title = "Cancel session start"
            session = "waiting to start session"
            symbol = "ellipsis.circle"
        } else if problem == nil && !loaded && (server != nil && home == nil || webView != nil) {
            sessionItem?.title = "Start session"
            session = startupIsSlow && home == nil ? "workspace is taking longer to open" : "opening workspace"
            symbol = "ellipsis.circle"
        } else {
            sessionItem?.title = active ? "End session" : "Start session"
            session = active ? "session active" : "session closed"
            symbol = active ? "circle.fill" : nil
        }
        sessionItem?.isEnabled = !quitting && sessionTarget == nil && workspaceProblem == nil
        let button = statusItem?.button
        button?.image = (problem == nil || active ? symbol : "exclamationmark.circle").flatMap {
            NSImage(systemSymbolName: $0, accessibilityDescription: nil)
        }
        button?.toolTip = problem ?? "Fieldwork, \(session)"
        let attention = problem == nil ? "" : ", attention needed"
        button?.setAccessibilityLabel("Fieldwork, \(session)\(attention)")
    }

    @objc private func showStatus() {
        guard let statusMessage = workspaceProblem ?? statusMessage else { return }
        let alert = NSAlert()
        alert.messageText = "Fieldwork status"
        alert.informativeText = statusMessage
        if let window, window.isVisible {
            alert.beginSheetModal(for: window)
        } else {
            NSApp.activate(ignoringOtherApps: true)
            alert.runModal()
        }
    }
}

@main
struct FieldworkApp {
    @MainActor static func main() {
        if CommandLine.arguments.contains("--self-test") {
            let valid = deskURL(from: "Fieldwork is ready at http://127.0.0.1:8741/")?.absoluteString == "http://localhost:8741/"
            let foreign = deskURL(from: "Fieldwork is ready at https://example.com:8741/") == nil
            let voiceOverModifiers = UInt32(controlKey | optionKey)
            guard valid && foreign && sessionShortcutModifiers != voiceOverModifiers else { exit(1) }
            print("Fieldwork native shell preflight passed.")
            return
        }
        if CommandLine.arguments.contains("--session-commands") {
            let commands = [SessionCommand(active: true), SessionCommand(active: false)]
            do {
                let manifest = try JSONEncoder().encode(commands)
                print(String(decoding: manifest, as: UTF8.self))
            } catch {
                exit(1)
            }
            return
        }
        if CommandLine.arguments.contains("--probe-immediate-quit") {
            let shell = FieldworkShell()
            guard withExtendedLifetime(shell, { shell.probeImmediateQuit() }) else { exit(1) }
            print("Fieldwork local service started and exited cleanly after immediate Quit.")
            return
        }
        let app = NSApplication.shared
        let shell = FieldworkShell()
        app.setActivationPolicy(.accessory)
        app.delegate = shell
        withExtendedLifetime(shell) { app.run() }
    }
}
