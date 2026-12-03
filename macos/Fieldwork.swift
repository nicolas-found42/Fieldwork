import AppKit
import Carbon.HIToolbox
import WebKit

private let hotKeyID = EventHotKeyID(signature: 0x46574B31, id: 1)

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
private final class FieldworkShell: NSObject, NSApplicationDelegate, NSWindowDelegate,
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
    private var hotKey: EventHotKeyRef?
    private var hotKeyHandler: EventHandlerRef?
    private var active = false
    private var loaded = false
    private var shouldOpen = false
    private var shouldToggle = false
    private var toggling = false
    private var quitting = false
    private var quitReply: NSApplication?
    private var downloads: [ObjectIdentifier: (temporary: URL, target: URL, replace: Bool)] = [:]

    func applicationDidFinishLaunching(_ notification: Notification) {
        let bar = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem = bar
        bar.button?.title = "Fieldwork"
        bar.button?.toolTip = "Fieldwork offline work sessions"

        let menu = NSMenu()
        let openItem = NSMenuItem(title: "Open flight desk", action: #selector(openDesk), keyEquivalent: "")
        let sessionItem = NSMenuItem(title: "Start session", action: #selector(toggleSession), keyEquivalent: "")
        self.sessionItem = sessionItem
        openItem.target = self
        sessionItem.target = self
        menu.addItem(openItem)
        menu.addItem(sessionItem)
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit Fieldwork", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        bar.menu = menu
        if !installHotKey() {
            let unavailable = NSMenuItem(title: "Ctrl+Option+Space unavailable", action: nil, keyEquivalent: "")
            menu.insertItem(unavailable, at: 2)
        }
        startServer()
    }

    private func installHotKey() -> Bool {
        var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyReleased))
        let context = Unmanaged.passUnretained(self).toOpaque()
        let target = GetApplicationEventTarget()
        guard InstallEventHandler(target, handleHotKey, 1, &spec, context, &hotKeyHandler) == noErr else { return false }
        return RegisterEventHotKey(UInt32(kVK_Space), UInt32(controlKey | optionKey), hotKeyID, target, 0, &hotKey) == noErr
    }

    private func startServer() {
        guard server == nil, let resources = Bundle.main.resourceURL else { return }
        let process = Process()
        let env = ProcessInfo.processInfo.environment
        guard let python = env["FIELDWORK_PYTHON"] ?? Bundle.main.object(forInfoDictionaryKey: "FieldworkPython") as? String else {
            report("Fieldwork needs Python 3.11 or later. Rebuild it with a local Python installation.")
            return
        }
        process.executableURL = URL(fileURLWithPath: python)
        process.currentDirectoryURL = resources
        var arguments = [resources.appendingPathComponent("app.py").path, "--port", "0"]
        if let workspace = env["FIELDWORK_DATA"] {
            arguments += ["--data", workspace]
        } else if let image = env["FIELDWORK_ENCRYPTED_IMAGE"] {
            arguments += ["--encrypted-image", image]
        }
        if let writer = env["FIELDWORK_WRITER"] {
            arguments += ["--writer", writer]
        }
        if let lab = env["FIELDWORK_MANAGED_LAB"], let device = env["FIELDWORK_DEVICE"] {
            arguments += ["--managed-lab", lab, "--device", device]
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

    private func receive(_ bytes: Data) {
        if home != nil { return }
        serverOutput.append(bytes)
        while let end = serverOutput.firstIndex(of: 10) {
            let line = String(decoding: serverOutput[..<end], as: UTF8.self)
            serverOutput.removeSubrange(...end)
            if let url = deskURL(from: line) {
                home = url
                statusItem?.button?.toolTip = "Fieldwork offline work sessions"
                if quitting {
                    stopService()
                } else if shouldOpen || shouldToggle {
                    openDesk()
                }
                return
            }
            // Startup errors can contain instructions to unlock the local vault.
            if !line.isEmpty { NSLog("%@", line) }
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
        statusItem?.button?.title = "Fieldwork"
        window?.orderOut(nil)
        window = nil
        webView?.configuration.userContentController.removeScriptMessageHandler(forName: "fieldworkSession")
        webView = nil
        if quitting {
            finishQuit()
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
                self.report("Fieldwork could not change the session. Open the flight desk and try again.")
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
        statusItem?.button?.title = session ? "Fieldwork ●" : "Fieldwork"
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
        guard localURL(action.request.url) else { return decisionHandler(.cancel) }
        decisionHandler(action.shouldPerformDownload ? .download : .allow)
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
        guard ProcessInfo.processInfo.environment["FIELDWORK_DATA"] != nil else { return false }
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
        if let hotKey { UnregisterEventHotKey(hotKey) }
        if let hotKeyHandler { RemoveEventHandler(hotKeyHandler) }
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
            statusItem?.button?.toolTip = text
        }
    }
}

@main
struct FieldworkApp {
    @MainActor static func main() {
        if CommandLine.arguments.contains("--self-test") {
            let valid = deskURL(from: "Fieldwork is ready at http://127.0.0.1:8741/")?.absoluteString == "http://localhost:8741/"
            let foreign = deskURL(from: "Fieldwork is ready at https://example.com:8741/") == nil
            guard valid && foreign else { exit(1) }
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
