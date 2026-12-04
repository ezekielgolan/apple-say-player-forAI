// ReadAloudBar - a menu bar control for the Read Aloud player.
//
// The player (readaloud.py) owns the voice and runs on its own; this is only a remote
// control for it, the same one the web page is. Nothing here keeps state: it asks the
// player what is happening and shows that.
//
// Build:  swiftc -O ReadAloudBar.swift Icon.swift -o ReadAloudBar
// Run:    ./ReadAloudBar            (add READALOUD_PORT=8766 to point at another player)
// Check:  ./ReadAloudBar --selftest (one request, prints what it found, no menu bar)

import AppKit
import Foundation

let PORT = ProcessInfo.processInfo.environment["READALOUD_PORT"] ?? "8765"
let BASE = "http://127.0.0.1:\(PORT)"

/// What to do with an answer that arrives while a document is being read. These are the
/// player's four modes, in the page's order and in the page's words, so that the menu and
/// the page cannot disagree about what the setting is called. Holding is the fourth of
/// them, not a switch beside them: that is how the player itself stores it.
let MODES: [(value: String, label: String)] = [
    ("interrupt", "Interrupt at once"),
    ("polite",    "Finish the sentence first"),
    ("queue",     "Wait until the reading stops"),
    ("hold",      "Hold until I ask for them"),
]

// MARK: - talking to the player

enum Player {
    /// No cache at all: a cached /state would show a position the player has left.
    static let session: URLSession = {
        let c = URLSessionConfiguration.ephemeral
        c.requestCachePolicy = .reloadIgnoringLocalCacheData
        c.urlCache = nil
        c.timeoutIntervalForRequest = 2
        return URLSession(configuration: c)
    }()

    static func get(_ path: String, _ done: @escaping ([String: Any]?) -> Void) {
        guard let url = URL(string: BASE + path) else { return done(nil) }
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData,
                             timeoutInterval: 2)
        req.setValue("1", forHTTPHeaderField: "X-ReadAloud")
        session.dataTask(with: req) { data, _, _ in
            guard let d = data,
                  let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any]
            else { return done(nil) }
            done(o)
        }.resume()
    }

    static func post(_ path: String, body: [String: Any]? = nil,
                     _ done: @escaping ([String: Any]?) -> Void = { _ in }) {
        guard let url = URL(string: BASE + path) else { return done(nil) }
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData,
                             timeoutInterval: 2)
        req.httpMethod = "POST"
        req.setValue("1", forHTTPHeaderField: "X-ReadAloud")
        if let b = body {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try? JSONSerialization.data(withJSONObject: b)
        }
        session.dataTask(with: req) { data, _, _ in
            guard let d = data,
                  let o = try? JSONSerialization.jsonObject(with: d) as? [String: Any]
            else { return done(nil) }
            done(o)
        }.resume()
    }
}

// MARK: - the menu bar item

final class Bar: NSObject, NSApplicationDelegate, NSMenuDelegate {
    let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    let menu = NSMenu()
    var st: [String: Any] = [:]
    var up = false
    var timer: Timer?

    func applicationDidFinishLaunching(_ n: Notification) {
        NSApp.setActivationPolicy(.accessory)        // menu bar only, no Dock icon
        menu.delegate = self
        item.menu = menu
        item.button?.toolTip = "Read Aloud"
        draw()
        timer = Timer.scheduledTimer(withTimeInterval: 1.0, repeats: true) { _ in self.poll() }
        poll()
    }

    // ---- state ----
    func poll() {
        Player.get("/state") { o in
            DispatchQueue.main.async {
                self.up = (o != nil)
                if let o = o { self.st = o }
                self.draw()
                if self.menu.numberOfItems > 0, self.menuOpen { self.build() }
            }
        }
    }

    var menuOpen = false
    func menuWillOpen(_ m: NSMenu) { menuOpen = true; build() }
    func menuDidClose(_ m: NSMenu) { menuOpen = false }

    // ---- the icon ----
    func draw() {
        guard let b = item.button else { return }
        let img: NSImage?
        if !up { img = symbol("speaker.slash") }
        else if st["lane"] as? String == "answer" { img = symbol("quote.bubble.fill") }
        else if st["playing"] as? Bool == true { img = symbol("speaker.wave.2.fill") }
        else if (st["pending"] as? Int ?? 0) > 0 {
            // The one state the system has no symbol for: a bell says something is
            // waiting, and the burst inside it says who it is waiting from.
            img = BellIcon.image(size: 18)
        }
        else { img = symbol("speaker") }
        img?.isTemplate = true
        b.image = img
        b.toolTip = up ? tooltip() : "Read Aloud - the player is not running"
    }

    func symbol(_ name: String) -> NSImage? {
        NSImage(systemSymbolName: name, accessibilityDescription: "Read Aloud")
    }

    func tooltip() -> String {
        let title = st["title"] as? String ?? ""
        let i = (st["idx"] as? Int ?? 0) + 1, n = st["total"] as? Int ?? 0
        if st["lane"] as? String == "answer" {
            return "Answer from \(st["source"] as? String ?? "") - sentence \(i) of \(n)"
        }
        return n > 0 ? "\(title) - sentence \(i) of \(n)" : "Nothing loaded"
    }

    // ---- the menu, rebuilt each time it opens so it is never stale ----
    func build() {
        menu.removeAllItems()
        if !up {
            add("The player is not running", nil)
            menu.addItem(.separator())
            add("Quit this menu bar item", #selector(quitBar))
            return
        }

        let lane = st["lane"] as? String ?? "reading"
        let answering = lane == "answer"
        let playing = st["playing"] as? Bool ?? false
        let i = (st["idx"] as? Int ?? 0) + 1, n = st["total"] as? Int ?? 0
        let pending = st["pending"] as? Int ?? 0

        add(answering ? "Answer from \(st["source"] as? String ?? "")"
                      : (st["title"] as? String ?? "Nothing loaded"), nil)
        if n > 0 {
            let secs = st["seconds_left"] as? Int ?? 0
            let left = secs < 60 ? "about \(secs) sec left"
                                 : "about \(Int((st["minutes_left"] as? Double ?? 0).rounded())) min left"
            // An answer is one utterance, so it has no sentence number to report.
            add(answering ? left : "Sentence \(i) of \(n), \(left)", nil)
        }
        if let s = st["sentence"] as? String, !s.isEmpty {
            add(wrap(s), nil)
        }
        menu.addItem(.separator())

        // With answers held back, Play hears them first and the document is one press
        // further on, so the row has to say which it will do.
        let answersFirst = !answering && !playing && pending > 0 && (st["hold"] as? Bool ?? false)
        add(playing ? "Pause"
                    : (answersFirst ? "Play the answer\(pending == 1 ? "" : "s") waiting" : "Play"),
            #selector(playPause), key: "p")
        add("Stop", #selector(stop))
        if !answering {
            add("Back one sentence", #selector(back), key: "[")
            add("Skip one sentence", #selector(fwd), key: "]")
        }

        if !answering {
            menu.addItem(.separator())
            let marked = st["bookmarked"] as? Bool ?? false
            add(marked ? "Bookmarked - erase it" : "Bookmark this sentence", #selector(bookmark), key: "b")
            let watch = st["watch_total"] as? Int ?? 0
            if watch > 0 {
                let here = (st["watch_here"] as? [String] ?? []).joined(separator: ", ")
                add(here.isEmpty ? "Next of \(watch) unsettled words" : "Unsettled here: \(here)",
                    #selector(nextWatch), key: "u")
            }
        }

        if answering || pending > 0 {
            menu.addItem(.separator())
            if answering { add("Skip this answer", #selector(skipAnswer)) }
            if pending > 0 { add("\(pending) answer\(pending == 1 ? "" : "s") waiting", #selector(releaseAnswers)) }
        }

        // The same one choice the page offers, with the same wording. It was two rows
        // here before — a tick that looked like a switch, and a line of prose — and the
        // tick sent "speak what is waiting", which leaves the holding in place. So the
        // row never appeared to do anything. One list of four, ticked, cannot misread.
        menu.addItem(.separator())
        let hold = st["hold"] as? Bool ?? false
        let settings = st["settings"] as? [String: Any] ?? [:]
        let current = hold ? "hold" : (settings["mode"] as? String ?? "polite")
        let arrival = NSMenuItem(title: "When an answer arrives", action: nil, keyEquivalent: "")
        let sub = NSMenu()
        for m in MODES {
            let it = NSMenuItem(title: m.label, action: #selector(setMode(_:)), keyEquivalent: "")
            it.target = self
            it.representedObject = m.value
            it.state = m.value == current ? .on : .off
            sub.addItem(it)
        }
        arrival.submenu = sub
        menu.addItem(arrival)

        menu.addItem(.separator())
        add("Reload pronunciation rules", #selector(reloadRules), key: "r")
        add("Open the full page", #selector(openPage), key: "o")
        menu.addItem(.separator())
        add("Quit this menu bar item", #selector(quitBar), key: "q")
    }

    /// Menu rows do not wrap, so a long sentence is cut rather than pushed off the screen.
    func wrap(_ s: String) -> String {
        let flat = s.split(whereSeparator: \.isWhitespace).joined(separator: " ")
        return flat.count <= 64 ? flat : String(flat.prefix(63)) + "\u{2026}"
    }

    @discardableResult
    func add(_ title: String, _ sel: Selector?, key: String = "") -> NSMenuItem? {
        let it = NSMenuItem(title: title, action: sel, keyEquivalent: key)
        it.target = sel == nil ? nil : self
        if sel == nil { it.isEnabled = false }
        menu.addItem(it)
        return it
    }

    // ---- actions ----
    func after(_ o: [String: Any]?) {
        DispatchQueue.main.async {
            if let o = o { self.st = o; self.up = true; self.draw(); if self.menuOpen { self.build() } }
        }
    }
    @objc func playPause() {
        Player.post((st["playing"] as? Bool ?? false) ? "/pause" : "/play", body: nil, after)
    }
    @objc func stop()         { Player.post("/stop", body: nil, after) }
    @objc func back()         { Player.post("/seek?i=\(max(0, (st["idx"] as? Int ?? 0) - 1))", body: nil, after) }
    @objc func fwd()          { Player.post("/seek?i=\((st["idx"] as? Int ?? 0) + 1)", body: nil, after) }
    @objc func skipAnswer()   { Player.post("/skipanswer", body: nil, after) }
    @objc func releaseAnswers() { Player.post("/release", body: nil, after) }
    @objc func reloadRules()  { Player.post("/reloadrules", body: nil, after) }
    @objc func nextWatch()    { Player.post("/nextwatch?i=\(st["idx"] as? Int ?? 0)", body: nil, after) }
    /// The page's own call: the mode goes to the player, which turns holding on for
    /// "hold" and off for any of the other three. Hearing what is already waiting is a
    /// separate thing, and it has its own row.
    @objc func setMode(_ sender: NSMenuItem) {
        guard let mode = sender.representedObject as? String else { return }
        Player.post("/settings", body: ["mode": mode], after)
    }
    @objc func bookmark() {
        let marked = st["bookmarked"] as? Bool ?? false
        if marked { Player.post("/unbookmark?i=\(st["idx"] as? Int ?? 0)", body: nil, after) }
        else { Player.post("/bookmark", body: nil, after) }
    }
    @objc func openPage() { NSWorkspace.shared.open(URL(string: BASE)!) }
    @objc func quitBar()  { NSApp.terminate(nil) }
}

// MARK: - start

// The entry point is written out rather than left as loose statements at the bottom of
// the file, because the program is now two files and only a file called main.swift may
// carry loose statements.
@main
struct ReadAloudBarApp {
    /// The delegate is held weakly by NSApplication, so it is kept alive here.
    static let bar = Bar()

    static func main() {
        if CommandLine.arguments.contains("--selftest") { selftest(); exit(0) }
        let app = NSApplication.shared
        app.delegate = bar
        app.run()
    }

    static func selftest() {
        let sem = DispatchSemaphore(value: 0)
        Player.get("/state") { o in
            if let o = o {
                let lane = o["lane"] as? String ?? "?"
                let i = (o["idx"] as? Int ?? 0) + 1, n = o["total"] as? Int ?? 0
                print("player answered: lane=\(lane) sentence \(i) of \(n) "
                      + "playing=\(o["playing"] as? Bool ?? false) rules=\(o["rules"] as? String ?? "none")")
            } else {
                print("no player answered on \(BASE)")
            }
            sem.signal()
        }
        _ = sem.wait(timeout: .now() + 4)
    }
}
