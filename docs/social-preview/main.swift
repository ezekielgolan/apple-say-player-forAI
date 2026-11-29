// Builds docs/social-preview.png, the picture GitHub shows when the repository is
// shared. Run it from the top of the repository:
//
//   swiftc menubar/Icon.swift docs/social-preview/main.swift -o /tmp/preview
//   /tmp/preview docs/social-preview.png
//
// The bell is drawn by the app's own BellIcon and the rows are the strings the menu
// builds, so the picture cannot quietly drift away from the program.
import AppKit

let W: CGFloat = 1280, H: CGFloat = 640, SCALE: CGFloat = 2

enum Row {
    case head(String)            // dimmed, not clickable
    case item(String, String)    // title, key equivalent
    case check(String, String)
    case sep
}

let rows: [Row] = [
    .head("The Odyssey, book nine"),
    .head("Sentence 53 of 216, about 24 min left"),
    .head("So we sailed on, glad to have escaped death,"),
    .sep,
    .item("Play the answers waiting", "P"),
    .item("Stop", ""),
    .item("Back one sentence", "["),
    .item("Skip one sentence", "]"),
    .sep,
    .item("Bookmark this sentence", "B"),
    .item("Unsettled here: wound", "U"),
    .sep,
    .item("2 answers waiting", ""),
    .sep,
    .check("Holding answers", "H"),
    .head("When one arrives: hold until asked"),
    .sep,
    .item("Reload pronunciation rules", "R"),
    .item("Open the full page", "O"),
    .sep,
    .item("Quit this menu bar item", "Q"),
]

let rowH: CGFloat = 23, sepH: CGFloat = 11
let menuW: CGFloat = 340
let menuX: CGFloat = 790, menuY: CGFloat = 38
var menuH: CGFloat = 12
for r in rows { if case .sep = r { menuH += sepH } else { menuH += rowH } }

let img = NSImage(size: NSSize(width: W * SCALE, height: H * SCALE), flipped: true) { _ in
    let ctx = NSGraphicsContext.current!
    ctx.cgContext.scaleBy(x: SCALE, y: SCALE)
    ctx.imageInterpolation = .high

    func text(_ s: String, _ p: NSPoint, size: CGFloat, weight: NSFont.Weight = .regular,
              color: NSColor, mono: Bool = false, align: NSTextAlignment = .left,
              width: CGFloat = 0) {
        let font = mono ? NSFont.monospacedSystemFont(ofSize: size, weight: weight)
                        : NSFont.systemFont(ofSize: size, weight: weight)
        let para = NSMutableParagraphStyle()
        para.alignment = align
        para.lineSpacing = size * 0.35
        let a: [NSAttributedString.Key: Any] = [.font: font, .foregroundColor: color,
                                                .paragraphStyle: para]
        if width > 0 {
            NSAttributedString(string: s, attributes: a)
                .draw(in: NSRect(x: p.x, y: p.y, width: width, height: 400))
        } else {
            NSAttributedString(string: s, attributes: a).draw(at: p)
        }
    }

    // ---- the ground: a desk-dark gradient, so the menu reads as a menu ----
    NSGradient(colors: [NSColor(srgbRed: 0.08, green: 0.09, blue: 0.11, alpha: 1),
                        NSColor(srgbRed: 0.15, green: 0.16, blue: 0.19, alpha: 1)])!
        .draw(in: NSRect(x: 0, y: 0, width: W, height: H), angle: -70)

    // ---- the menu bar strip ----
    let barH: CGFloat = 30
    NSColor(white: 0, alpha: 0.38).setFill()
    NSRect(x: 0, y: 0, width: W, height: barH).fill()
    NSColor(white: 1, alpha: 0.09).setFill()
    NSRect(x: 0, y: barH, width: W, height: 1).fill()

    // the item itself, highlighted the way macOS highlights an open one
    let iconBox = NSRect(x: menuX + 18, y: 3, width: 26, height: 24)
    let hl = NSBezierPath(roundedRect: iconBox, xRadius: 5, yRadius: 5)
    NSColor(white: 1, alpha: 0.20).setFill()
    hl.fill()
    BellIcon.image(size: 19, BellIcon.Shape(), ink: .white)
        .draw(in: NSRect(x: iconBox.midX - 9.5, y: iconBox.midY - 9.5, width: 19, height: 19))

    // a little company for it, so the strip looks like a menu bar
    for (i, n) in ["wifi", "battery.75percent"].enumerated() {
        let cfg = NSImage.SymbolConfiguration(pointSize: 15, weight: .regular)
        if let s = NSImage(systemSymbolName: n, accessibilityDescription: nil)?
            .withSymbolConfiguration(cfg) {
            let tinted = NSImage(size: s.size, flipped: false) { r in
                s.draw(in: r); NSColor(white: 1, alpha: 0.75).set()
                r.fill(using: .sourceAtop); return true
            }
            tinted.draw(in: NSRect(x: menuX + 62 + CGFloat(i) * 34,
                                   y: 15 - tinted.size.height / 2,
                                   width: tinted.size.width, height: tinted.size.height))
        }
    }
    text("9:41", NSPoint(x: menuX + 146, y: 7), size: 13, color: NSColor(white: 1, alpha: 0.75))

    // ---- the open menu ----
    let menu = NSRect(x: menuX, y: menuY, width: menuW, height: menuH)
    let panel = NSBezierPath(roundedRect: menu, xRadius: 11, yRadius: 11)
    NSColor(white: 0, alpha: 0.33).setFill()
    NSBezierPath(roundedRect: menu.offsetBy(dx: 0, dy: 6), xRadius: 11, yRadius: 11).fill()
    NSColor(srgbRed: 0.17, green: 0.18, blue: 0.20, alpha: 0.98).setFill()
    panel.fill()
    NSColor(white: 1, alpha: 0.12).setStroke()
    panel.lineWidth = 1
    panel.stroke()

    var y = menuY + 6
    for r in rows {
        switch r {
        case .sep:
            NSColor(white: 1, alpha: 0.10).setFill()
            NSRect(x: menuX + 12, y: y + sepH / 2, width: menuW - 24, height: 1).fill()
            y += sepH
        case .head(let t):
            text(t, NSPoint(x: menuX + 22, y: y + 3), size: 12.5,
                 color: NSColor(white: 1, alpha: 0.38))
            y += rowH
        case .item(let t, let k), .check(let t, let k):
            var checked = false
            if case .check = r { checked = true }
            if checked {
                text("✓", NSPoint(x: menuX + 9, y: y + 2), size: 13,
                     color: NSColor(white: 1, alpha: 0.9))
            }
            text(t, NSPoint(x: menuX + 22, y: y + 2), size: 13,
                 color: NSColor(white: 1, alpha: 0.93))
            if !k.isEmpty {
                text("⌘" + k, NSPoint(x: menuX + menuW - 60, y: y + 2), size: 13,
                     color: NSColor(white: 1, alpha: 0.38), align: .right, width: 42)
            }
            y += rowH
        }
    }

    // ---- what it is ----
    // The icon again, at a size where it can be seen: in the bar it is 18 points, which
    // is right there and useless here.
    BellIcon.image(size: 108, BellIcon.Shape(), ink: NSColor(white: 1, alpha: 0.93))
        .draw(in: NSRect(x: 76, y: 176, width: 108, height: 108))

    text("apple-say-player", NSPoint(x: 78, y: 318), size: 46, weight: .semibold,
         color: NSColor(white: 1, alpha: 0.96))
    text("Read aloud on your Mac. The player owns the voice, so one reading never\n"
         + "talks over another, and an answer waits its turn instead of barging in.",
         NSPoint(x: 80, y: 390), size: 18, color: NSColor(white: 1, alpha: 0.62), width: 620)
    text("python3 readaloud.py notes.txt", NSPoint(x: 80, y: 488), size: 15,
         color: NSColor(srgbRed: 0.65, green: 0.80, blue: 0.95, alpha: 0.9), mono: true)
    text("Play, pause, bookmark, and your own pronunciation rules.",
         NSPoint(x: 80, y: 526), size: 14, color: NSColor(white: 1, alpha: 0.40))

    return true
}

let rep = NSBitmapImageRep(data: img.tiffRepresentation!)!
let out = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: Int(W), pixelsHigh: Int(H),
                           bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
                           isPlanar: false, colorSpaceName: .deviceRGB,
                           bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: out)
NSGraphicsContext.current?.imageInterpolation = .high
rep.draw(in: NSRect(x: 0, y: 0, width: W, height: H))
NSGraphicsContext.restoreGraphicsState()
try out.representation(using: .png, properties: [:])!
    .write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
print("wrote \(CommandLine.arguments[1])  \(Int(W))x\(Int(H))")
