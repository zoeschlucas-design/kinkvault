import SwiftUI
import ImageIO

struct SectionBanner: View {
    let title: String
    let subtitle: String
    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            Text(title).font(KV.body(31, .heavy)).tracking(-1).minimumScaleFactor(0.8)
            Text(subtitle).font(KV.body(14)).foregroundStyle(KV.secondary)
                .frame(maxWidth: 225, alignment: .leading)
        }.padding(18).frame(maxWidth: .infinity, minHeight: 142, alignment: .bottomLeading)
            .background {
                Image("ProfileHero").resizable().scaledToFill()
                    .overlay(LinearGradient(colors: [KV.bg, KV.bg.opacity(0.65), .clear], startPoint: .leading, endPoint: .trailing))
                    .overlay(LinearGradient(colors: [.clear, KV.bg], startPoint: .center, endPoint: .bottom))
            }.clipped()
    }
}

// The backend can return the original movie when a poster has not been generated.
// Request a bounded range and discard anything that is not a decodable image.
struct ScreenedPoster: View {
    @EnvironmentObject var vault: Vault
    let item: Entry
    var approval = false
    @State private var enlarged = false
    @State private var image: UIImage?
    @State private var failed = false
    var body: some View {
        ZStack {
            KV.color(0x09172D)
            if let image {
                Color.clear.overlay { Image(uiImage: image).resizable().scaledToFill() }.clipped()
            }
            else if !failed { ProgressView().tint(KV.accent) }
            else if approval {
                Image(systemName: "photo.badge.exclamationmark").foregroundStyle(KV.muted)
                    .accessibilityLabel("Preview unavailable")
            }
            else if item.text("kind") != "video" {
                Label("Open photo", systemImage: "photo").font(.caption)
            }
        }
        .overlay {
            if approval, let image {
                Button { enlarged = true } label: {
                    Color.clear.contentShape(Rectangle())
                        .overlay(alignment: .bottomTrailing) {
                            Image(systemName: "arrow.up.left.and.arrow.down.right")
                                .font(.caption.bold()).padding(6).background(.black.opacity(0.65), in: Circle()).padding(5)
                        }
                }.buttonStyle(.plain).accessibilityLabel("Enlarge preview of "+item.title)
                    .sheet(isPresented: $enlarged) {
                        NavigationStack {
                            ZoomPhoto(image: image).background(Color.black)
                                .navigationTitle(item.title).navigationBarTitleDisplayMode(.inline)
                                .toolbar { ToolbarItem(placement: .confirmationAction) {
                                    Button("Done") { enlarged = false }
                                } }
                        }
                    }
            }
        }
        .task(id: item.id) {
            image = nil
            failed = false
            let key: NSString
            if approval {
                // Admin rows carry a revision and approval flags, never a media URL.
                guard vault.admin, vault.enhanced, item.canPreviewApproval else { failed = true; return }
                key = item.text("revision") as NSString
            } else {
                guard let url = item.url else { failed = true; return }
                key = (item.id + "|" + url.absoluteString) as NSString
            }
            if !approval, let cached = vault.posters.object(forKey: key) {
                image = cached
                return
            }
            do {
                let bytes = try await vault.data("mobile/visual/"+item.id, query: ["slot":"thumb"])
                try Task.checkCancellation()
                let decoded = await Task.detached(priority: .utility) { () -> UIImage? in
                    guard let source = CGImageSourceCreateWithData(bytes as CFData, nil) else { return nil }
                    let options: [CFString:Any] = [kCGImageSourceCreateThumbnailFromImageAlways:true,
                        kCGImageSourceThumbnailMaxPixelSize:1024, kCGImageSourceCreateThumbnailWithTransform:true]
                    guard let cg = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else { return nil }
                    return UIImage(cgImage: cg)
                }.value
                try Task.checkCancellation()
                if !approval, let decoded, let bitmap = decoded.cgImage {
                    vault.posters.setObject(decoded, forKey: key, cost: bitmap.bytesPerRow * bitmap.height)
                }
                image = decoded
                failed = decoded == nil
            } catch { if !Task.isCancelled { failed = true } }
        }
    }
}

struct MediaTile: View {
    @EnvironmentObject var vault: Vault
    let item: Entry
    var compact = false
    private var likes: Int {
        let active = vault.likeChanges[item.id] ?? item.flag("liked")
        return max(0, item.count("likes") + (active ? 1 : 0) - (item.flag("liked") ? 1 : 0))
    }
    var body: some View {
        if item.url != nil {
            Color.clear.aspectRatio(compact ? 0.82 : 1.12, contentMode: .fit)
                .overlay { ScreenedPoster(item: item) }.clipped()
                .overlay {
                    if item.text("kind") == "video" {
                        Image(systemName: "play.fill").foregroundStyle(.white).font(.title3)
                            .frame(width: 48, height: 48).background(.black.opacity(0.55), in: Circle())
                            .overlay(Circle().stroke(.white.opacity(0.55)))
                    }
                }
                .overlay(alignment: .bottomLeading) {
                    if compact {
                        VStack(alignment: .leading, spacing: 4) {
                            Text("@"+item.detail).font(KV.body(13, .bold)).lineLimit(1)
                            HStack {
                                Label(likes.formatted(), systemImage: "heart")
                                Label(item.count("comments").formatted(), systemImage: "bubble.left")
                            }.font(.caption2)
                        }.padding(10).frame(maxWidth: .infinity, alignment: .leading).padding(.top, 32)
                            .background(LinearGradient(colors: [.clear,.black.opacity(0.93)], startPoint: .top, endPoint: .bottom))
                    }
                }.clipShape(RoundedRectangle(cornerRadius: compact ? 14 : 0))
                .accessibilityLabel(item.text("kind")+" by "+item.detail+" "+item.title)
        } else {
            Preview(item: item, playing: false)
        }
    }
}

struct FeaturedShelf: View {
    let picks: [Entry]
    let open: (Entry) -> Void
    var body: some View {
        TabView {
            ForEach(picks) { post in
                Button { open(post) } label: {
                    Color.clear.overlay { ScreenedPoster(item: post) }.clipped()
                        .overlay(LinearGradient(colors: [.clear,.black.opacity(0.9)], startPoint: .top, endPoint: .bottom))
                        .overlay(alignment: .bottomLeading) {
                            VStack(alignment: .leading, spacing: 5) {
                                Label("FOR YOU", systemImage: "sparkles").font(KV.body(11,.bold)).tracking(1.5).foregroundStyle(KV.accent)
                                Text(post.title.isEmpty ? "@"+post.detail : post.title).font(KV.body(24,.heavy)).lineLimit(2)
                                if !post.title.isEmpty { Text("@"+post.detail).font(KV.body(13)) }
                            }.padding(18).padding(.bottom, 20)
                        }
                }.buttonStyle(.plain)
            }
        }.tabViewStyle(.page(indexDisplayMode: picks.count > 1 ? .always : .never))
            .frame(height: 225).clipShape(RoundedRectangle(cornerRadius: 18))
    }
}

// UIKit coordinates pinch, pan and double tap without competing with the page swipe at 1x.
struct ZoomPhoto: UIViewRepresentable {
    let image: UIImage
    func makeUIView(context: Context) -> ZoomCanvas { ZoomCanvas(image: image) }
    func updateUIView(_ scroll: ZoomCanvas, context: Context) {
        if scroll.picture.image !== image {
            scroll.setZoomScale(1, animated: false)
            scroll.picture.image = image
        }
    }
}

final class ZoomCanvas: UIScrollView, UIScrollViewDelegate {
    let picture = UIImageView()
    private var previousSize = CGSize.zero
    init(image: UIImage) {
        super.init(frame: .zero)
        delegate = self
        maximumZoomScale = 5
        showsHorizontalScrollIndicator = false
        showsVerticalScrollIndicator = false
        picture.image = image
        picture.contentMode = .scaleAspectFit
        addSubview(picture)
        let tap = UITapGestureRecognizer(target: self, action: #selector(toggleZoom(_:)))
        tap.numberOfTapsRequired = 2
        addGestureRecognizer(tap)
    }
    required init?(coder: NSCoder) { fatalError("Programmatic view") }
    override func layoutSubviews() {
        super.layoutSubviews()
        if bounds.size != previousSize {
            previousSize = bounds.size
            zoomScale = 1
            picture.frame = CGRect(origin: .zero, size: bounds.size)
            contentSize = bounds.size
        }
    }
    func viewForZooming(in scrollView: UIScrollView) -> UIView? { picture }
    @objc private func toggleZoom(_ tap: UITapGestureRecognizer) {
        if zoomScale > 1 { setZoomScale(1, animated: true); return }
        let point = tap.location(in: picture)
        let size = CGSize(width: bounds.width / 2.5, height: bounds.height / 2.5)
        zoom(to: CGRect(x: point.x-size.width/2, y: point.y-size.height/2, width: size.width, height: size.height), animated: true)
    }
}

struct FullPhoto: View {
    @EnvironmentObject var vault: Vault
    let item: Entry
    @State private var image: UIImage?
    @State private var retry = 0
    @State private var failed = false
    var body: some View {
        Group {
            if let image { ZoomPhoto(image: image) }
            else if failed { Button("Retry photo") { retry += 1 }.pill() }
            else { ProgressView().tint(.white) }
        }.frame(maxWidth: .infinity).frame(height: min(620, UIScreen.main.bounds.height * 0.60))
            .background(.black)
            .task(id: retry) {
                failed = false
                do {
                    guard item.url != nil else { return }
                    let data = try await vault.data("mobile/visual/" + item.id)
                    guard let photo = UIImage(data: data) else { throw URLError(.cannotDecodeContentData) }
                    try Task.checkCancellation()
                    image = photo
                } catch { if !Task.isCancelled { failed = true } }
            }
    }
}
