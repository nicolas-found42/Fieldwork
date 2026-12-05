import AppKit
import Carbon.HIToolbox
import ServiceManagement
import WebKit

private let hotKeyID = EventHotKeyID(signature: 0x46574B31, id: 1)
// VoiceOver uses Control–Option–Space to activate the focused item.
private let sessionShortcutModifiers = UInt32(controlKey | shiftKey)
private let sessionShortcutPreference = "globalSessionShortcutEnabled"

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
    private var loginItem: NSMenuItem?
    private var hotKey: EventHotKeyRef?
    private var hotKeyHandler: EventHandlerRef?
    private var active = false
    private var loaded = false
    private var shouldOpen = false
    private var shouldToggle = false
    private var toggling = false
    private var quitting = false
    private var managingWorkspace = false
    private var workspaceRevoked = false
    private var quitReply: NSApplication?
    private var downloads: [ObjectIdentifier: (temporary: URL, target: URL, replace: Bool)] = [:]

    func applicationDidFinishLaunching(_ notification: Notification) {
        let bar = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem = bar
        bar.button?.title = "Fieldwork"
        bar.button?.toolTip = "Fieldwork offline work sessions"
        bar.button?.setAccessibilityLabel("Fieldwork, session closed")

        let menu = NSMenu()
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
        let shortcut = NSMenuItem(title: "Global session shortcut (Control–Shift–Space)",
            action: #selector(toggleSessionShortcut), keyEquivalent: "")
        shortcut.target = self
        shortcutItem = shortcut
        menu.addItem(shortcut)
        if UserDefaults.standard.bool(forKey: sessionShortcutPreference), installHotKey() {
            shortcut.state = .on
        }
        menu.addItem(.separator())
        if #available(macOS 13.0, *) {
            let item = NSMenuItem(title: "Open at login", action: #selector(toggleLoginItem), keyEquivalent: "")
            item.target = self
            loginItem = item
            menu.addItem(item)
        }
        menu.addItem(withTitle: "Quit Fieldwork", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        menu.delegate = self
        bar.menu = menu
        startServer()
    }

    @objc private func toggleSessionShortcut() {
        if hotKey != nil {
            removeHotKey()
        } else if !installHotKey() {
            report("Control–Shift–Space is unavailable. Use Start session or End session in the Fieldwork menu.")
        }
        let enabled = hotKey != nil
        UserDefaults.standard.set(enabled, forKey: sessionShortcutPreference)
        shortcutItem?.state = enabled ? .on : .off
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
        guard server == nil, let resources = Bundle.main.resourceURL else { return }
        serverOutput.removeAll()
        let process = Process()
        let env = ProcessInfo.processInfo.environment
        managingWorkspace = false
        workspaceRevoked = false
        guard let python = pythonExecutable(env) else {
            report("Fieldwork needs Python 3.11 or later. Rebuild it with a local Python installation.")
            return
        }
        process.executableURL = URL(fileURLWithPath: python)
        process.currentDirectoryURL = resources
        var arguments = [resources.appendingPathComponent("app.py").path, "--port", "0"]
        if let profile = env["FIELDWORK_MANAGED_PROFILE"] {
            arguments += ["--managed-profile", NSString(string: profile).expandingTildeInPath]
            managingWorkspace = true
        } else if let lab = env["FIELDWORK_MANAGED_LAB"], let device = env["FIELDWORK_DEVICE"] {
            arguments += ["--managed-lab", lab, "--device", device]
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
        output.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let bytes = handle.availableData
            if bytes.isEmpty { handle.readabilityHandler = nil }
            DispatchQueue.main.async { self?.receive(bytes) }
        }
        process.terminationHandler = { [weak self] process in
            DispatchQueue.main.async { self?.serverStopped(process) }
        }
        do {
            try process.run()
            server = process
        } catch {
            stdout?.fileHandleForReading.readabilityHandler = nil
            stdout = nil
            report("The local Fieldwork service could not start. Check the Python executable in the app bundle.")
        }
    }

    private func pythonExecutable(_ environment: [String: String]) -> String? {
        if let explicit = environment["FIELDWORK_PYTHON"] {
            return FileManager.default.isExecutableFile(atPath: explicit) ? explicit : nil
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
                statusMessage = nil
                updateStatusItem()
                if quitting {
                    stopService()
                } else if shouldOpen || shouldToggle {
                    openDesk()
                }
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
        loaded = false
        active = false
        toggling = false
        shouldToggle = false
        sessionItem?.title = "Start session"
        updateStatusItem()
        window?.orderOut(nil)
        window = nil
        webView?.configuration.userContentController.removeScriptMessageHandler(forName: "fieldworkSession")
        webView = nil
        if quitting {
            finishQuit()
        } else if workspaceRevoked {
            report("Your administrator revoked this Fieldwork workspace.")
        } else if managingWorkspace {
            report("The managed Fieldwork service stopped. Open Fieldwork to check workspace access.")
        } else {
            report("The local service stopped. Unlock the macOS login Keychain, then open Fieldwork again. The startup details are in Console.")
        }
    }

    @objc private func openDesk() {
        if quitting { return }
        shouldOpen = true
        guard let home else {
            startServer()
            return
        }
        if window == nil {
            let config = WKWebViewConfiguration()
            config.websiteDataStore = .nonPersistent()
            config.userContentController.add(self, name: "fieldworkSession")
            let web = WKWebView(frame: .zero, configuration: config)
            web.navigationDelegate = self
            web.uiDelegate = self
            let frame = NSRect(x: 0, y: 0, width: 1200, height: 830)
            let desk = NSWindow(contentRect: frame, styleMask: [.titled, .closable, .miniaturizable, .resizable],
                backing: .buffered, defer: false)
            desk.title = "Fieldwork"
            desk.contentMinSize = NSSize(width: 390, height: 500)
            desk.isReleasedWhenClosed = false
            desk.delegate = self
            desk.contentView = web
            desk.center()
            self.window = desk
            self.webView = web
            web.load(URLRequest(url: home))
        }
        shouldOpen = false
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        sender.orderOut(nil)
        return false
    }

    @objc func toggleSession() {
        if toggling || quitting { return }
        if !loaded {
            shouldToggle.toggle()
            if shouldToggle { openDesk() }
            return
        }
        if !active { openDesk() }
        setSession(!active)
    }

    private func setSession(_ requested: Bool) {
        guard let webView, !toggling else { return }
        let command = SessionCommand(active: requested)
        toggling = true
        webView.callAsyncJavaScript(command.script,
            arguments: command.arguments, in: nil, in: .page) { [weak self] result in
            guard let self else { return }
            self.toggling = false
            if case .success(let state) = result, let label = state as? String {
                self.active = label == "active"
            } else if !self.quitting {
                self.report("Fieldwork could not change the session. Open Fieldwork and try again.")
            }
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
              localURL(message.frameInfo.request.url), let session = message.body as? Bool else { return }
        loaded = true
        active = session
        sessionItem?.title = session ? "End session" : "Start session"
        updateStatusItem()
        if shouldToggle {
            shouldToggle = false
            setSession(!session)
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
        panel.begin { result in
            guard result == .OK, let target = panel.url else {
                completionHandler(nil)
                return
            }
            let temporary = target.deletingLastPathComponent().appendingPathComponent(".fieldwork-\(UUID().uuidString).tmp")
            self.downloads[ObjectIdentifier(download)] = (temporary, target, FileManager.default.fileExists(atPath: target.path))
            completionHandler(temporary)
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
        if let destination = downloads.removeValue(forKey: ObjectIdentifier(download)) {
            try? FileManager.default.removeItem(at: destination.temporary)
        }
        report("The draft export could not be downloaded.")
    }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard server != nil else { return .terminateNow }
        if quitting { return .terminateLater }
        quitting = true
        quitReply = sender
        shouldToggle = false
        if !toggling {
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
        if home != nil && server.isRunning { server.terminate() }
    }

    private func finishQuit() {
        let reply = quitReply
        quitReply = nil
        reply?.reply(toApplicationShouldTerminate: true)
    }

    func probeImmediateQuit() -> Bool {
        // A caller must explicitly select disposable data for this terminal-only probe.
        let environment = ProcessInfo.processInfo.environment
        guard environment["FIELDWORK_DATA"] != nil, environment["FIELDWORK_MANAGED_PROFILE"] == nil,
              environment["FIELDWORK_MANAGED_LAB"] == nil else { return false }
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
        statusMessageItem?.isHidden = statusMessage == nil
        let button = statusItem?.button
        button?.title = statusMessage != nil ? "Fieldwork !" : (active ? "Fieldwork ●" : "Fieldwork")
        button?.toolTip = statusMessage ?? "Fieldwork offline work sessions"
        let session = active ? "session active" : "session closed"
        let attention = statusMessage == nil ? "" : ", attention needed"
        button?.setAccessibilityLabel("Fieldwork, \(session)\(attention)")
    }

    @objc private func showStatus() {
        guard let statusMessage else { return }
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
