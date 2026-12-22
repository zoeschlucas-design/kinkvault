import SwiftUI

struct RopeCard: View {
    private let message = "Oops, not enough rope, you can find this on the web"

    var body: some View {
        VStack(spacing: 14) {
            Canvas { context, size in
                let half = size.width / 2
                var rope = Path()
                rope.move(to: CGPoint(x: 0, y: 26))
                rope.addCurve(to: CGPoint(x: half - 14, y: 25),
                              control1: CGPoint(x: half * 0.5, y: -12),
                              control2: CGPoint(x: half * 0.4, y: 61))
                rope.move(to: CGPoint(x: half + 14, y: 25))
                rope.addCurve(to: CGPoint(x: size.width, y: 26),
                              control1: CGPoint(x: half * 1.6, y: -11),
                              control2: CGPoint(x: half * 1.5, y: 62))
                context.stroke(rope, with: .color(.brown), lineWidth: 10)
                context.stroke(rope, with: .color(Color(red: 1, green: 0.81, blue: 0.53)),
                               style: StrokeStyle(lineWidth: 8, dash: [4, 1]))
                for direction: CGFloat in [-1.0, 1.0] {
                    for offset: CGFloat in [-6.0, 0, 6.0] {
                        var strand = Path()
                        strand.move(to: CGPoint(x: half + direction * 15, y: 25))
                        strand.addLine(to: CGPoint(x: half + direction * 7, y: 25 + offset))
                        context.stroke(strand, with: .color(.orange), lineWidth: 2)
                    }
                }
            }.frame(maxWidth: 245, minHeight: 50, maxHeight: 50).accessibilityHidden(true)
            Text(message).font(KV.body(14, .semibold)).multilineTextAlignment(.center)
                .frame(maxWidth: 270).padding(.horizontal)
        }
        .frame(maxWidth: .infinity).padding(.vertical, 22)
        .background(LinearGradient(colors: [Color.indigo.opacity(0.32), Color.blue.opacity(0.12)],
                                   startPoint: .topLeading, endPoint: .bottomTrailing))
        .clipShape(RoundedRectangle(cornerRadius: 20))
    }
}
