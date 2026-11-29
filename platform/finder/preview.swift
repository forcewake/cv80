import AppKit
import UniformTypeIdentifiers

struct PreviewFiles: Equatable {
    let jpeg: URL
    var recipe: URL { jpeg.deletingPathExtension().appendingPathExtension("json") }
    var printArguments: [String] { ["print", "--prepared", jpeg.path, "--recipe", recipe.path] }

    func remove() {
        for url in [jpeg, recipe] { try? FileManager.default.removeItem(at: url) }
    }
}

struct RenderRecipe: Decodable {
    struct Pack: Decodable { let name: String }
    let preset: String
    let profile: Pack?
}

struct Selection {
    let images: [URL]
    let preset: String
    let profile: String?
    let fit: String?
    let x: Double
    let y: Double

    func arguments(for output: PreviewFiles) -> [String]? {
        var args: [String]
        switch images.count {
        case 1: args = ["prepare", images[0].path, output.jpeg.path]
        case 2: args = ["sheet", "diptych", output.jpeg.path, images[0].path, images[1].path]
        default: return nil
        }
        args += ["--recipe", output.recipe.path, "--preset", preset]
        if let profile = profile { args.append("--profile=" + profile) }
        if let fit = fit {
            args += ["--fit", fit]
            if fit == "fill" { args += ["--focus", "\(x),\(y)"] }
        }
        return args
    }
}

// All transitions run on the main thread. Only the visible generation can print.
struct PreviewState {
    private(set) var generation = 0
    private(set) var visible: PreviewFiles?
    private(set) var printing = false
    private(set) var sent = false

    mutating func invalidate() {
        precondition(!printing)
        generation += 1
        visible = nil
        sent = false
    }

    mutating func accept(_ files: PreviewFiles, generation finished: Int) -> Bool {
        guard generation == finished, !printing else { return false }
        visible = files
        return true
    }

    mutating func beginPrint(allowCopy: Bool) -> PreviewFiles? {
        guard let files = visible, !printing, !sent || allowCopy else { return nil }
        printing = true
        sent = true
        return files
    }

    mutating func finishPrint() { printing = false }
}

struct CommandResult {
    let ok: Bool
    let output: String
    let diagnostics: String
    var message: String { diagnostics.isEmpty ? output : diagnostics }
}

struct CLI {
    let path: URL
    let python: URL
    let scratch: URL

    func run(_ arguments: [String]) -> CommandResult {
        let process = Process()
        process.executableURL = python
        process.arguments = [path.path] + arguments
        let pipe = Pipe()
        process.standardOutput = pipe
        // The two streams can fill independently; only stdout must contain structured data.
        let errors = scratch.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: errors) }
        do {
            try Data().write(to: errors)
            let log = try FileHandle(forWritingTo: errors)
            defer { try? log.close() }
            process.standardError = log
            try process.run()
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            process.waitUntilExit()
            let diagnostics = (try? String(contentsOf: errors, encoding: .utf8)) ?? ""
            return CommandResult(ok: process.terminationStatus == 0,
                                 output: String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines),
                                 diagnostics: diagnostics.trimmingCharacters(in: .whitespacesAndNewlines))
        } catch {
            return CommandResult(ok: false, output: "", diagnostics: error.localizedDescription)
        }
    }
}

final class PreviewController: NSObject, NSApplicationDelegate, NSWindowDelegate {
    let cli: CLI
    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 864, height: 658),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable],
                          backing: .buffered, defer: false)
    let imageView = NSImageView()
    let filesLabel = NSTextField(wrappingLabelWithString: "")
    let feedback = NSTextField(wrappingLabelWithString: "")
    let printerLabel = NSTextField(wrappingLabelWithString: "")
    let picker = NSButton(title: "Choose Photos…", target: nil, action: nil)
    let add = NSButton(title: "Add Second…", target: nil, action: nil)
    let swap = NSButton(title: "Swap Order", target: nil, action: nil)
    let preset = NSPopUpButton()
    let profile = NSPopUpButton()
    let fit = NSPopUpButton()
    let horizontal = NSSlider(value: 0.5, minValue: 0, maxValue: 1, target: nil, action: nil)
    let vertical = NSSlider(value: 0.5, minValue: 0, maxValue: 1, target: nil, action: nil)
    let printButton = NSButton(title: "Print One Copy", target: nil, action: nil)
    let statusButton = NSButton(title: "Printer Status", target: nil, action: nil)
    var state = PreviewState()
    var images: [URL]
    let renderQueue = OperationQueue()
    var debounce: DispatchWorkItem?
    var rendering = false
    var checkingStatus = false
    var closeAfterWork = false

    init(cli: CLI, images: [URL]) {
        self.cli = cli
        self.images = images
        super.init()
        renderQueue.maxConcurrentOperationCount = 1
        renderQueue.qualityOfService = .userInitiated
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        window.title = "Preview on CV80"
        window.minSize = NSSize(width: 680, height: 625)
        window.delegate = self
        window.isReleasedWhenClosed = false
        let menu = NSMenu()
        let appItem = NSMenuItem()
        menu.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "Quit Preview on CV80", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu
        let fileItem = NSMenuItem()
        menu.addItem(fileItem)
        let fileMenu = NSMenu(title: "File")
        let open = fileMenu.addItem(withTitle: "Choose Photos…", action: #selector(choose(_:)), keyEquivalent: "o")
        open.target = self
        fileMenu.addItem(withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        fileItem.submenu = fileMenu
        NSApp.mainMenu = menu

        let content = NSView()
        window.contentView = content
        let box = NSBox()
        box.boxType = .custom
        box.titlePosition = .noTitle
        box.fillColor = .underPageBackgroundColor
        box.borderColor = .separatorColor
        box.cornerRadius = 6
        box.contentViewMargins = NSSize(width: 10, height: 10)
        imageView.imageScaling = .scaleProportionallyUpOrDown
        imageView.setAccessibilityLabel("Prepared print preview")
        box.contentView = imageView
        content.addSubview(box)

        let sidebar = NSStackView()
        sidebar.orientation = .vertical
        sidebar.alignment = .leading
        sidebar.spacing = 8
        content.addSubview(sidebar)
        for view in [box, sidebar] { view.translatesAutoresizingMaskIntoConstraints = false }
        NSLayoutConstraint.activate([
            box.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 16),
            box.topAnchor.constraint(equalTo: content.topAnchor, constant: 16),
            box.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -16),
            box.trailingAnchor.constraint(equalTo: sidebar.leadingAnchor, constant: -18),
            sidebar.widthAnchor.constraint(equalToConstant: 252),
            sidebar.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -16),
            sidebar.topAnchor.constraint(equalTo: content.topAnchor, constant: 16),
            sidebar.bottomAnchor.constraint(lessThanOrEqualTo: content.bottomAnchor, constant: -12),
        ])
        func row(_ view: NSView, full: Bool = false) {
            sidebar.addArrangedSubview(view)
            if full { view.widthAnchor.constraint(equalTo: sidebar.widthAnchor).isActive = true }
        }
        func label(_ text: String) {
            let title = NSTextField(labelWithString: text)
            title.font = .systemFont(ofSize: 12, weight: .semibold)
            row(title)
        }
        func pair(_ a: NSView, _ b: NSView) {
            row(NSStackView(views: [a, b]))
        }
        picker.target = self; picker.action = #selector(choose(_:))
        add.target = self; add.action = #selector(addPhoto(_:))
        swap.target = self; swap.action = #selector(swapPhotos(_:))
        row(picker)
        filesLabel.maximumNumberOfLines = 2
        filesLabel.lineBreakMode = .byTruncatingMiddle
        row(filesLabel, full: true)
        pair(add, swap)
        preset.addItems(withTitles: ["Photo", "Black & White", "Standard"])
        profile.addItems(withTitles: ["Active paper pack", "No paper pack"])
        fit.addItems(withTitles: ["Default (centered fill)", "Fill", "Contain"])
        for (name, control) in [("Preset", preset), ("Paper pack", profile), ("Framing", fit)] {
            label(name); row(control, full: true)
            control.setAccessibilityLabel(name)
            control.target = self; control.action = #selector(changed(_:))
        }
        for (name, control) in [("Left to right", horizontal), ("Top to bottom", vertical)] {
            label(name); row(control, full: true)
            control.setAccessibilityLabel(name + " crop position")
            control.isContinuous = true
            control.target = self; control.action = #selector(changed(_:))
        }
        printButton.target = self; printButton.action = #selector(printOne(_:))
        statusButton.target = self; statusButton.action = #selector(status(_:))
        pair(printButton, statusButton)
        for field in [feedback, printerLabel] {
            field.font = .systemFont(ofSize: 12)
            field.maximumNumberOfLines = 4
            field.isSelectable = true
            field.lineBreakMode = .byTruncatingTail
            row(field, full: true)
        }

        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        renderSelection()
        loadProfiles()
    }

    func run(_ arguments: [String], then: @escaping (CommandResult) -> Void) {
        let runner = cli
        DispatchQueue.global(qos: .userInitiated).async {
            let result = runner.run(arguments)
            DispatchQueue.main.async { then(result) }
        }
    }

    func loadProfiles() {
        run(["profile", "list"]) { [weak self] result in
            guard let self = self else { return }
            guard result.ok, let data = result.output.data(using: .utf8),
                  let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let packs = object["packs"] as? [String] else { return }
            let active = object["active"] as? String
            if self.state.visible == nil {
                self.profile.item(at: 0)?.title = "Active: " + (active ?? "None")
            }
            for pack in packs {
                let item = NSMenuItem(title: pack, action: nil, keyEquivalent: "")
                item.representedObject = pack
                self.profile.menu?.addItem(item)
            }
        }
    }

    func updateControls() {
        let editable = !state.printing && !closeAfterWork
        picker.isEnabled = editable
        add.isEnabled = editable && images.count == 1
        swap.isEnabled = editable && images.count == 2
        for control in [preset, profile, fit] { control.isEnabled = editable }
        let focusable = editable && fit.indexOfSelectedItem == 1
        horizontal.isEnabled = focusable
        vertical.isEnabled = focusable
        printButton.isEnabled = editable && state.visible != nil && !checkingStatus
        printButton.title = state.sent && !state.printing ? "Print Another…" : "Print One Copy"
        statusButton.isEnabled = editable && !checkingStatus
        filesLabel.stringValue = images.map { $0.lastPathComponent }.joined(separator: "\n")
    }

    func renderSelection() {
        guard !state.printing, !closeAfterWork else { return }
        state.visible?.remove()
        state.invalidate()
        debounce?.cancel()
        renderQueue.cancelAllOperations()
        imageView.image = nil
        let generation = state.generation
        let output = PreviewFiles(jpeg: cli.scratch.appendingPathComponent(UUID().uuidString + ".jpg"))
        let idx = profile.indexOfSelectedItem
        let pack: String? = idx == 1 ? "none" : profile.selectedItem?.representedObject as? String
        let selection = Selection(images: images, preset: ["photo", "bw", "standard"][preset.indexOfSelectedItem],
                                  profile: pack, fit: [nil, "fill", "contain"][fit.indexOfSelectedItem],
                                  x: horizontal.doubleValue, y: vertical.doubleValue)
        guard let arguments = selection.arguments(for: output) else {
            rendering = false
            feedback.stringValue = "Choose one photo, or two for a diptych."
            updateControls()
            return
        }
        rendering = true
        feedback.stringValue = "Preparing preview…"
        updateControls()
        let runner = cli
        let work = DispatchWorkItem { [weak self] in
            self?.renderQueue.addOperation {
                let result = runner.run(arguments)
                DispatchQueue.main.async { [weak self] in
                    guard let self = self, self.state.generation == generation else { output.remove(); return }
                    self.rendering = false
                    if result.ok, let metadata = try? Data(contentsOf: output.recipe),
                       let recipe = try? JSONDecoder().decode(RenderRecipe.self, from: metadata), recipe.preset == selection.preset,
                       let data = try? Data(contentsOf: output.jpeg), let image = NSImage(data: data),
                       self.state.accept(output, generation: generation) {
                        self.imageView.image = image
                        if self.profile.indexOfSelectedItem == 0 {
                            self.profile.item(at: 0)?.title = "Active: " + (recipe.profile?.name ?? "None")
                        }
                        self.feedback.stringValue = ""
                    } else {
                        output.remove()
                        self.feedback.stringValue = result.ok ? "The prepared preview could not be read." : result.message
                    }
                    self.updateControls()
                    self.finishPendingClose()
                }
            }
        }
        debounce = work
        DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(180), execute: work)
    }

    @objc func changed(_ sender: Any) { renderSelection() }

    func pick(adding: Bool) {
        guard !state.printing, !closeAfterWork else { return }
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.image]
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = !adding
        panel.prompt = adding ? "Add Photo" : "Choose"
        panel.message = adding ? "Choose the second photo." : "Choose one photo, or two for a diptych."
        panel.beginSheetModal(for: window) { [weak self] result in
            guard let self = self, result == .OK else { return }
            let selected = adding ? self.images + panel.urls : panel.urls
            guard (1...2).contains(selected.count) else {
                self.feedback.stringValue = "Choose up to two photos."
                return
            }
            self.images = selected
            self.renderSelection()
        }
    }

    @objc func choose(_ sender: Any) { pick(adding: false) }
    @objc func addPhoto(_ sender: Any) { if images.count == 1 { pick(adding: true) } }
    @objc func swapPhotos(_ sender: Any) {
        guard !state.printing, !closeAfterWork, images.count == 2 else { return }
        images.swapAt(0, 1)
        renderSelection()
    }

    @objc func printOne(_ sender: Any) {
        guard !checkingStatus, !closeAfterWork, printButton.isEnabled else { return }
        let repeatCopy = state.sent
        if repeatCopy {
            let alert = NSAlert()
            alert.messageText = "Print another copy?"
            alert.informativeText = "Check the previous sheet first. Continuing sends this same preview to the printer again."
            alert.addButton(withTitle: "Cancel")
            alert.addButton(withTitle: "Print One Copy")
            guard alert.runModal() == .alertSecondButtonReturn else { return }
        }
        guard let files = state.beginPrint(allowCopy: repeatCopy) else { return }
        updateControls()
        feedback.stringValue = "Sending one copy…"
        run(files.printArguments) { [weak self] result in
            guard let self = self else { return }
            self.state.finishPrint()
            self.feedback.stringValue = result.ok ? "CV80 confirmed the print." : result.message
            if !result.ok {
                let alert = NSAlert()
                alert.messageText = "Print did not complete normally"
                alert.informativeText = String(result.message.suffix(1200))
                alert.addButton(withTitle: "OK")
                alert.runModal()
            }
            self.updateControls()
            self.finishPendingClose()
        }
    }

    @objc func status(_ sender: Any) {
        guard statusButton.isEnabled else { return }
        checkingStatus = true
        updateControls()
        printerLabel.stringValue = "Checking printer…"
        run(["status", "--details"]) { [weak self] result in
            guard let self = self else { return }
            if result.ok, let data = result.output.data(using: .utf8),
               let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                var lines: [String] = []
                if let value = obj["device"] { lines.append("Device state \(value)") }
                if let value = obj["battery"] { lines.append("Battery level \(value)") }
                if let value = obj["temperature_c"] as? Int { lines.append("\(value) °C") }
                if let value = obj["total_printed"] as? Int { lines.append("\(value) lifetime prints") }
                self.printerLabel.stringValue = lines.joined(separator: " · ")
            } else {
                self.printerLabel.stringValue = result.message
            }
            self.checkingStatus = false
            self.updateControls()
            self.finishPendingClose()
        }
    }

    var busy: Bool { state.printing || rendering || checkingStatus }

    func confirmClose() -> Bool {
        guard busy else { return true }
        if !closeAfterWork {
            let alert = NSAlert()
            alert.messageText = state.printing ? "A print is in progress" : "Work is in progress"
            alert.informativeText = "Keep the preview open or close it automatically when the current operation finishes."
            alert.addButton(withTitle: "Keep Open")
            alert.addButton(withTitle: "Close When Finished")
            if alert.runModal() == .alertSecondButtonReturn {
                closeAfterWork = true
                updateControls()
            }
        }
        return !busy && closeAfterWork
    }

    func finishPendingClose() {
        if closeAfterWork && !busy { window.close() }
    }
    func windowShouldClose(_ sender: NSWindow) -> Bool { confirmClose() }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        confirmClose() ? .terminateNow : .terminateCancel
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationWillTerminate(_ notification: Notification) {
        try? FileManager.default.removeItem(at: cli.scratch)
    }
}

#if !CV80_FINDER_TEST
let inputs = CommandLine.arguments.dropFirst()
guard let path = inputs.first, inputs.count <= 3 else {
    FileHandle.standardError.write(Data("Usage: preview CLI_PATH [PHOTO [PHOTO]]\n".utf8))
    exit(2)
}
do {
    let scratch = FileManager.default.temporaryDirectory.appendingPathComponent("cv80-preview-" + UUID().uuidString)
    try FileManager.default.createDirectory(at: scratch, withIntermediateDirectories: false,
                                            attributes: [.posixPermissions: 0o700])
    let python = ProcessInfo.processInfo.environment["CV80_FINDER_PYTHON"] ?? "/usr/bin/python3"
    let runner = CLI(path: URL(fileURLWithPath: path), python: URL(fileURLWithPath: python), scratch: scratch)
    let images = inputs.dropFirst().map { URL(fileURLWithPath: $0) }
    let app = NSApplication.shared
    app.setActivationPolicy(.regular)
    let controller = PreviewController(cli: runner, images: images)
    app.delegate = controller
    withExtendedLifetime(controller) { app.run() }
} catch {
    FileHandle.standardError.write(Data((error.localizedDescription + "\n").utf8))
    exit(1)
}
#endif
