// Icon.swift - the one icon the system has no symbol for.
//
// Every other state in the menu bar is an SF Symbol. The waiting state is not: a bell
// saying "something is waiting" is only half the sentence, and the other half is who it
// is waiting from. So the bell is drawn here with the burst cut out of it.
//
// Drawn, not an image file: a template image has to be sharp at 18 points and in both
// the light and the dark menu bar, which a bitmap of this size never is.

import AppKit

enum BellIcon {
    enum Style { case solid, outline }

    struct Shape {
        var dome: CGFloat = 24      // half width at the shoulders
        var lip: CGFloat = 33       // half width at the mouth: the flare is lip - dome
        var rays: Int = 11
        var burst: CGFloat = 0.42   // as a fraction of half the icon
        var clapper = true
        var nub = true
        var style: Style = .outline // matches the other outline symbols in the menu
    }

    /// A template image: the system tints it for the light or the dark menu bar, so the
    /// colour drawn here is thrown away and only the shape matters. Pass an `ink` only
    /// to render a coloured copy for a screenshot or a README.
    static func image(size: CGFloat = 18, _ f: Shape = Shape(), ink: NSColor? = nil) -> NSImage {
        let img = NSImage(size: NSSize(width: size, height: size), flipped: false) { rect in
            draw(in: rect, f, ink: ink ?? .black)
            return true
        }
        img.isTemplate = (ink == nil)
        return img
    }

    /// Everything is laid out in a 100 x 100 square and scaled, so the numbers in Shape
    /// are readable as proportions and only one of them has to change to retune this.
    ///
    /// The context must be transparent where the burst falls: the rays are cut out of
    /// the bell rather than painted over it, so that the menu bar shows through them.
    static func draw(in rect: NSRect, _ f: Shape = Shape(), ink: NSColor = .black) {
        let s = min(rect.width, rect.height) / 100
        func pt(_ x: CGFloat, _ y: CGFloat) -> NSPoint {
            NSPoint(x: rect.minX + x * s, y: rect.minY + y * s)
        }

        let top: CGFloat = f.nub ? 86 : 90          // the crown of the bowl
        let d = f.dome, l = f.lip
        let bell = NSBezierPath()
        bell.move(to: pt(50, top))
        bell.curve(to: pt(50 - d, 46), controlPoint1: pt(50 - d * 0.6, top - 1),
                                        controlPoint2: pt(50 - d, 66))
        bell.curve(to: pt(50 - l, 32), controlPoint1: pt(50 - d, 38),
                                        controlPoint2: pt(50 - l + 4, 33))
        bell.line(to: pt(50 + l, 32))
        bell.curve(to: pt(50 + d, 46), controlPoint1: pt(50 + l - 4, 33),
                                        controlPoint2: pt(50 + d, 38))
        bell.curve(to: pt(50, top), controlPoint1: pt(50 + d, 66),
                                     controlPoint2: pt(50 + d * 0.6, top - 1))
        bell.close()

        let extras = NSBezierPath()
        if f.nub {
            extras.appendOval(in: NSRect(x: pt(44, top - 3).x, y: pt(44, top - 3).y,
                                         width: 12 * s, height: 11 * s))
        }
        if f.clapper {
            extras.appendOval(in: NSRect(x: pt(42, 18).x, y: pt(42, 18).y,
                                         width: 16 * s, height: 13 * s))
        }

        // The burst sits in the middle of the bowl, not the middle of the bell: the
        // mouth and the clapper pull the shape's visual centre downward.
        let c = pt(50, 58)
        let r = f.burst * 50 * s
        let spokes = NSBezierPath()
        for i in 0..<f.rays {
            let a = CGFloat.pi / 2 - CGFloat(i) * 2 * .pi / CGFloat(f.rays)
            let dir = NSPoint(x: cos(a), y: sin(a))
            let per = NSPoint(x: -dir.y, y: dir.x)
            let w = r * 0.085                       // half width where the ray is widest
            let b = r * 0.30                        // how far out that happens
            spokes.move(to: c)
            spokes.line(to: NSPoint(x: c.x + dir.x * b - per.x * w,
                                    y: c.y + dir.y * b - per.y * w))
            spokes.line(to: NSPoint(x: c.x + dir.x * r, y: c.y + dir.y * r))
            spokes.line(to: NSPoint(x: c.x + dir.x * b + per.x * w,
                                    y: c.y + dir.y * b + per.y * w))
            spokes.close()
        }

        ink.set()
        switch f.style {
        case .solid:
            bell.fill()
            extras.fill()
            // Cut the rays back out, so they read as negative space. At 18 points a hole
            // stays crisp where a drawn ray turns to porridge.
            NSGraphicsContext.current?.compositingOperation = .destinationOut
            NSColor.black.set()
            spokes.fill()
            NSGraphicsContext.current?.compositingOperation = .sourceOver
        case .outline:
            bell.lineWidth = 7 * s
            bell.lineJoinStyle = .round
            bell.stroke()
            extras.fill()
            spokes.fill()
        }
    }
}
