// A small Mac menu bar app for launching and stopping the local studio.
// No terminal, system-wide Python, capture devices or network setup needed.
import AppKit

final class Launcher: NSObject, NSApplicationDelegate {
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    private let service = Process()
    private let home = Bundle.main.bundleURL.deletingLastPathComponent()
    private var quitting = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        item.button?.image = NSImage(systemSymbolName: "waveform", accessibilityDescription: "Voice Lab")
        item.button?.toolTip = "HoyoVoice Lab"
        let menu = NSMenu()
        let show = menu.addItem(withTitle: "Open Voice Lab", action: #selector(openStudio), keyEquivalent: "o")
        show.target = self
        menu.addItem(.separator())
        let quit = menu.addItem(withTitle: "Quit Voice Lab", action: #selector(stop), keyEquivalent: "q")
        quit.target = self
        item.menu = menu

        let lab = home.appendingPathComponent(".voice-lab")
        let python = lab.appendingPathComponent("venv/bin/python")
        guard FileManager.default.isExecutableFile(atPath: python.path) else {
            fail("Open SetupVoiceLab.command beside this app first, then try again.")
            return
        }
        service.executableURL = python
        service.currentDirectoryURL = home
        service.arguments = ["-u", "-m", "voice_lab"]
        var env = ProcessInfo.processInfo.environment
        env["HOYOVOICE_LAB_LAUNCHER"] = String(ProcessInfo.processInfo.processIdentifier)
        env["HF_HOME"] = lab.appendingPathComponent("huggingface").path
        env["HF_HUB_OFFLINE"] = "1"
        env["HF_HUB_DISABLE_TELEMETRY"] = "1"
        env["TOKENIZERS_PARALLELISM"] = "false"
        service.environment = env
        let log = lab.appendingPathComponent("studio.log")
        do {
            FileManager.default.createFile(atPath: log.path, contents: nil)
            let output = try FileHandle(forWritingTo: log)
            service.standardOutput = output
            service.standardError = output
            service.terminationHandler = { [weak self] task in
                DispatchQueue.main.async {
                    guard let owner = self, !owner.quitting else { return }
                    if task.terminationStatus == 0 { owner.stop() }
                    else { owner.fail("Check .voice-lab/studio.log. If VoiceLab.command is already running, close it before opening the app.") }
                }
            }
            try service.run()
        } catch { fail(error.localizedDescription) }
    }

    func fail(_ message: String) {
        let alert = NSAlert()
        alert.messageText = "Voice Lab could not start"
        alert.informativeText = message
        alert.runModal()
        stop()
    }
    @objc func openStudio() {
        NSWorkspace.shared.open(URL(string: "http://127.0.0.1:8471/")!)
    }
    func applicationShouldHandleReopen(_ app: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if service.isRunning { openStudio() }
        return true
    }
    @objc func stop() {
        quitting = true
        NSApplication.shared.terminate(nil)
    }
    func applicationWillTerminate(_ notification: Notification) {
        if service.isRunning { service.terminate() }
    }
}
let application = NSApplication.shared
let launcher = Launcher()
application.delegate = launcher
application.run()
