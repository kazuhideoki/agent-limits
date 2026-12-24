import AppKit

struct Meter: Decodable {
    let remaining, period: CGFloat?
    let color: String?
    let note: String
}
struct Row: Decodable {
    let name, status: String
    let short, week: Meter?
    let busy: Bool?
}
struct Snapshot: Decodable {
    let rows: [Row]
    let stamp, tickets: String
    let pending, total: Int
    let ticketsBusy: Bool
}

let snapshot = try JSONDecoder().decode(Snapshot.self, from: FileHandle.standardInput.readDataToEndOfFile())
let dark = CommandLine.arguments[1] == "dark"
let assets = URL(fileURLWithPath: CommandLine.arguments[0]).deletingLastPathComponent()
let ink = dark ? NSColor.white : .black
let muted = ink.withAlphaComponent(0.69)
let periodColor = dark ? NSColor(red: 0.65, green: 0.76, blue: 0.9, alpha: 1) :
    NSColor(red: 0.73, green: 0.8, blue: 0.88, alpha: 1)
let green = dark ? NSColor(red: 0.25, green: 0.9, blue: 0.55, alpha: 1) : NSColor(red: 0, green: 0.49, blue: 0.32, alpha: 1)
let width = 680, height = 310
let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: width * 3, pixelsHigh: height * 3,
    bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
    bytesPerRow: 0, bitsPerPixel: 0)!
let context = NSGraphicsContext(bitmapImageRep: bitmap)!
NSGraphicsContext.current = NSGraphicsContext(cgContext: context.cgContext, flipped: true)
context.cgContext.translateBy(x: 0, y: CGFloat(height * 3))
context.cgContext.scaleBy(x: 3, y: -3)

func text(_ value: String, _ x: CGFloat, _ y: CGFloat, _ size: CGFloat, _ color: NSColor,
          bold: Bool = false, right: Bool = false) {
    let attrs: [NSAttributedString.Key: Any] = [.font: NSFont.systemFont(ofSize: size, weight: bold ? .semibold : .regular),
                                               .foregroundColor: color]
    let offset = right ? value.size(withAttributes: attrs).width : 0
    value.draw(at: NSPoint(x: x - offset, y: y), withAttributes: attrs)
}

func bar(_ x: CGFloat, _ y: CGFloat, _ width: CGFloat, _ height: CGFloat, _ color: NSColor) {
    guard width > 0 else { return }
    color.setFill()
    let radius = min(width, height) / 2
    NSBezierPath(roundedRect: NSRect(x: x, y: y, width: width, height: height),
                 xRadius: radius, yRadius: radius).fill()
}

let accent = dark ? NSColor(red: 0.49, green: 0.82, blue: 1, alpha: 1) :
    NSColor(red: 0.02, green: 0.35, blue: 0.63, alpha: 1)

// Match the web dashboard’s reduced-motion treatment without redrawing on a timer.
func loadingBackground(_ rect: NSRect) {
    NSGraphicsContext.saveGraphicsState()
    let shape = NSBezierPath(roundedRect: rect, xRadius: 6, yRadius: 6)
    accent.withAlphaComponent(0.08).setFill()
    shape.fill()
    shape.addClip()
    let stripes = NSBezierPath()
    for x in stride(from: rect.minX - rect.height, to: rect.maxX, by: 10) {
        stripes.move(to: NSPoint(x: x, y: rect.maxY))
        stripes.line(to: NSPoint(x: x + rect.height, y: rect.minY))
    }
    accent.withAlphaComponent(0.10).setStroke()
    stripes.stroke()
    NSGraphicsContext.restoreGraphicsState()
}

let icons = ["Codex": dark ? "openai" : "openai-light", "Antigravity": "antigravity-color", "Gemini App": "gemini-color"]
func cell(_ row: Row, _ meter: Meter?, _ x: CGFloat, _ y: CGFloat) {
    guard meter != nil || (row.short == nil && row.week == nil) else { return }
    let busy = row.busy == true
    if busy { loadingBackground(NSRect(x: x - 4, y: y - 2, width: 326, height: 48)) }
    let icon = icons[row.name] ?? "claude-color"
    NSImage(contentsOf: assets.appendingPathComponent(icon + ".png"))?.draw(
        in: NSRect(x: x, y: y, width: 18, height: 18), from: .zero, operation: .sourceOver,
        fraction: 1, respectFlipped: true, hints: nil)
    text(row.name, x + 25, y, 15, ink, bold: true)
    let span: CGFloat = 318
    guard let m = meter, let quota = m.remaining else {
        text(busy ? "更新中…" : (meter?.note ?? row.status), x + span, y + 2, 12, busy ? accent : muted, right: true)
        return
    }
    let color: NSColor = m.color == "critical" ? .systemRed : m.color == "low" ? .systemOrange : green
    text(String(format: "%g%%", quota), x + span - 54, y - 1, 16, ink, bold: true, right: true)
    text(m.period.map { String(format: "%.0f%%", $0) } ?? "—", x + span, y + 1, 14, muted, right: true)
    bar(x, y + 20, span, 9, ink.withAlphaComponent(0.14))
    if let period = m.period { bar(x, y + 20, span * period / 100, 9, periodColor) }
    bar(x, y + 22.5, span * quota / 100, 4, color)
    text(m.note, x, y + 29, 11.5, muted)
    text(busy ? "更新中…" : row.status, x + span, y + 29, 11.5, busy ? accent : muted, bold: busy, right: true)
}

text("5時間枠", 4, 0, 16, ink, bold: true)
text("週間枠", 358, 0, 16, ink, bold: true)
if snapshot.pending > 0 {
    let done = snapshot.total - snapshot.pending
    text("更新中  \(done) / \(snapshot.total)", 591, 1, 13, accent, bold: true, right: true)
    for i in 0..<snapshot.total {
        bar(603 + CGFloat(i) * 15, 7, 12, 5, i < done ? accent : ink.withAlphaComponent(0.18))
    }
}
bar(339.5, 2, 1, 275, ink.withAlphaComponent(0.14))
let strideY = 255 / CGFloat(max(5, snapshot.rows.count))
for (index, row) in snapshot.rows.enumerated() {
    let y = 26 + CGFloat(max(index, ["Antigravity": 3, "Gemini App": 4][row.name] ?? index)) * strideY
    cell(row, row.short, 4, y)
    cell(row, row.week, 358, y)
}
bar(4, 282, 672, 1, ink.withAlphaComponent(0.14))
bar(4, 297, 20, 4, green)
text("利用枠残り", 30, 290, 12, muted)
bar(107, 295, 20, 8, periodColor)
text("期間残り", 133, 290, 12, muted)
if snapshot.ticketsBusy { loadingBackground(NSRect(x: 227, y: 286, width: 267, height: 24)) }
text(snapshot.tickets, 232, 290, 12, snapshot.ticketsBusy ? accent : ink)
if !snapshot.stamp.isEmpty {
    text(snapshot.stamp + " JST 取得", 676, 290, 12, muted, right: true)
}
FileHandle.standardOutput.write(bitmap.representation(using: .png, properties: [:])!)
