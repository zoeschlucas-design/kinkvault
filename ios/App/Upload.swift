import SwiftUI
import PhotosUI
import UniformTypeIdentifiers
import CryptoKit

struct UploadView: View {
    @EnvironmentObject var vault: Vault
    @State private var choosing = false
    @State private var title = ""
    @State private var tags = ""
    @State private var scheduled = false
    @State private var publish = Date().addingTimeInterval(3600)
    @State private var photoItem: PhotosPickerItem?
    @State private var libraryFile: LibrarySelection?
    @State private var document: URL?
    @State private var preparing = false
    private var selected: URL? { libraryFile?.url ?? document }
    private var ready: Bool {
        !preparing && selected != nil && !title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
    }
    @State private var progress = 0.0
    @State private var transfer: Task<Void, Never>?
    @State private var status = ""
    @State private var confirming = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Text("Upload media").font(KV.body(31, .heavy)).tracking(-1)
                Text("Share with the community").font(KV.body(14)).foregroundStyle(KV.secondary).padding(.top,-9)
                sources
                if let selected {
                    HStack(spacing: 12) {
                        Image(systemName: ["mov", "mp4"].contains(selected.pathExtension.lowercased()) ? "film" : "photo")
                            .foregroundStyle(KV.accent)
                        Text(selected.lastPathComponent).lineLimit(1).truncationMode(.middle)
                        Spacer()
                        Button { clearSelection() } label: {
                            Image(systemName: "xmark.circle.fill").frame(width: 44, height: 44)
                        }.accessibilityLabel("Remove selection")
                    }.padding(.leading, 14).panel(14)
                }
                Text("Post details").font(KV.body(17,.bold)).padding(.top, 5)
                TextField("Title", text: $title).field()
                TextField("Tags, separated by commas", text: $tags).field()
                if vault.enhanced {
                    Toggle(isOn: $scheduled) { Label("Schedule publication", systemImage: "calendar.badge.clock") }
                        .tint(KV.accent).padding(14).panel(14)
                }
                if scheduled { DatePicker("Publish", selection: $publish, in: Date()...) }
            }.padding(.vertical).disabled(transfer != nil)
            VStack(spacing: 14) {
                if transfer != nil {
                    HStack {
                        Text("Upload progress").font(KV.body(15,.semibold))
                        Spacer()
                        Text(progress, format: .percent.precision(.fractionLength(0))).monospacedDigit()
                    }
                    ProgressView(value: progress).tint(KV.accent)
                    Button("Pause") { transfer?.cancel() }
                } else {
                    Button { confirming = true } label: { Label(progress > 0 ? "Resume upload" : (scheduled ? "Schedule post" : "Upload media"), systemImage: "arrow.up.circle").primary() }
                        .disabled(!ready)
                        .opacity(ready ? 1 : 0.52)
                }
                if !status.isEmpty { Text(status).font(.callout).accessibilityAddTraits(.updatesFrequently) }

                Text("Only share files you own or have permission to publish. Posts are public on the web when published. To resume within six hours, choose the same file and details. Keep the app open during transfer.").font(KV.body(13)).foregroundStyle(KV.secondary)
            }
            if vault.enhanced {
                NavigationLink { Library(mode: "scheduled", heading: "Scheduled") } label: {
                    Shortcut("Scheduled posts", "calendar").padding(12).panel(14)
                }.padding(.vertical)
            }
        }.padding(.horizontal).background(KV.bg.ignoresSafeArea()).foregroundStyle(KV.text).navigationTitle("Uploads")
        .fileImporter(isPresented: $choosing, allowedContentTypes: [.jpeg, .png, .mpeg4Movie, .quickTimeMovie]) { result in
            do {
                let file = try result.get()
                clearSelection()
                document = file
            }
            catch { status = error.localizedDescription }
        }
        .task(id: photoItem) {
            guard let item = photoItem else { return }
            document = nil
            libraryFile = nil
            status = ""
            progress = 0
            preparing = true
            defer {
                if photoItem == item { preparing = false; photoItem = nil }
            }
            do {
                guard let file = try await item.loadTransferable(type: LibrarySelection.self) else {
                    throw Problem("Choose a supported photo or video from Photos.")
                }
                try Task.checkCancellation()
                libraryFile = file
            } catch {
                if !Task.isCancelled { status = "Couldn’t prepare the selection. " + error.localizedDescription }
            }
        }
        .confirmationDialog(scheduled ? "Schedule this public post?" : "Publish to the web now?",
                            isPresented: $confirming, titleVisibility: .visible) {
            Button(scheduled ? "Schedule" : "Publish") {
                if ready, let file = selected {
                    let owned = libraryFile
                    transfer = Task {
                        defer { transfer = nil }
                        do { try await upload(file, owned: owned) }
                        catch { status = Task.isCancelled ? "Paused" : error.localizedDescription }
                    }
                }
            }
        }.onDisappear { transfer?.cancel() }
    }

    private var sources: some View {
        VStack(spacing: 12) {
            PhotosPicker(selection: $photoItem, matching: .any(of: [.images, .videos]),
                         preferredItemEncoding: .current) {
                VStack(spacing: 10) {
                    if preparing {
                        ProgressView().tint(.white).frame(height: 54)
                    } else {
                        Image(systemName: "photo.on.rectangle.angled").font(.title2)
                            .frame(width: 54, height: 54).background(KV.primary, in: Circle())
                    }
                    Text(preparing ? "Preparing media…" : "Photo Library").font(KV.body(21, .bold))
                    Text(preparing ? "iCloud downloads can take a moment" : "Choose a photo or video")
                        .font(KV.body(14)).foregroundStyle(KV.secondary)
                }.frame(maxWidth: .infinity, minHeight: 166)
                    .background { Image("ArchiveKnot").resizable().scaledToFill().opacity(0.36).accessibilityHidden(true) }
                    .clipped().panel(20)
                    .overlay(RoundedRectangle(cornerRadius: 20).stroke(KV.accent.opacity(0.6), style: StrokeStyle(lineWidth: 1, dash: [6,5])))
            }.buttonStyle(.plain).disabled(preparing)
            if preparing {
                Button("Cancel import") { clearSelection() }
            } else {
                HStack(spacing: 10) {
                    Button { choosing = true } label: {
                        Label("Browse Files", systemImage: "folder").frame(maxWidth: .infinity, minHeight: 48).panel(15)
                    }
                    NavigationLink { LinkImport() } label: {
                        Label("Import Link", systemImage: "link").frame(maxWidth: .infinity, minHeight: 48).panel(15)
                    }
                }.buttonStyle(.plain).font(KV.body(14, .semibold))
            }
        }
    }

    private func clearSelection() {
        photoItem = nil
        preparing = false
        libraryFile = nil
        document = nil
        progress = 0
        status = ""
    }

    nonisolated static func fingerprint(_ url: URL, metadata: Data) throws -> String {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        var hash = SHA256()
        hash.update(data: metadata)
        while let part = try handle.read(upToCount: 1024 * 1024), !part.isEmpty {
            try Task.checkCancellation()
            hash.update(data: part)
        }
        return hash.finalize().map { String(format: "%02x", $0) }.joined()
    }

    @MainActor func upload(_ url: URL, owned: LibrarySelection?) async throws {
        let scoped = owned == nil && url.startAccessingSecurityScopedResource()
        defer {
            if scoped { url.stopAccessingSecurityScopedResource() }
            withExtendedLifetime(owned) {}
        }
        let values = try url.resourceValues(forKeys: [.fileSizeKey, .contentTypeKey])
        guard let size = values.fileSize, size > 0, let mime = values.contentType?.preferredMIMEType else {
            throw Problem("Choose a supported, nonempty file.")
        }
        var body: JSON = ["title": title, "filename": url.lastPathComponent, "size": size,
                          "tags": tags, "content_type": mime]
        if scheduled { body["publish_at"] = ISO8601DateFormatter().string(from: publish) }
        status = "Checking for earlier progress…"
        let metadata = try JSONSerialization.data(withJSONObject: body, options: .sortedKeys)
        let hash = try await Task.detached { try Self.fingerprint(url, metadata: metadata) }.value
        try Task.checkCancellation()
        let key = "upload."+vault.account.id+"."+hash
        let defaults = UserDefaults.standard
        let old = defaults.dictionary(forKey: key)
        var index = 0
        let session: String
        if let existing = old?["session"] as? String, let started = old?["started"] as? Date,
           Date().timeIntervalSince(started) < 21000 {
            session = existing
            index = old?["index"] as? Int ?? 0
        } else {
            let result = try await vault.call("upload/init", "POST", body)
            session = result.text("upload_id")
            defaults.set(["session": session, "started": Date(), "index": 0], forKey: key)
        }
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        let chunk = 2 * 1024 * 1024
        try handle.seek(toOffset: UInt64(index * chunk))
        while let part = try handle.read(upToCount: chunk), !part.isEmpty {
            try Task.checkCancellation()
            status = "Uploading…"
            _ = try await vault.data("upload/chunk/"+session, "POST", query: ["index": String(index)], bytes: part)
            index += 1
            progress = min(1, Double(index * chunk) / Double(size))
            var state = defaults.dictionary(forKey: key) ?? [:]
            state["index"] = index
            defaults.set(state, forKey: key)
        }
        try Task.checkCancellation()
        status = "Finishing…"
        try await vault.call("upload/complete/"+session)
        defaults.removeObject(forKey: key)
        status = scheduled ? "Scheduled." : "Published on the web. Pending iPhone review."
        libraryFile = nil
        document = nil
        title = ""
        tags = ""
        progress = 0
    }
}

struct LinkImport: View {
    @EnvironmentObject var vault: Vault
    @State private var source = ""
    @State private var tags = ""
    @State private var consent = false
    @State private var busy = false
    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("Import link").font(KV.body(28, .bold))
            TextField("https://", text: $source).keyboardType(.URL).field()
            TextField("Tags", text: $tags).field()
            Toggle("I have permission to import this file.", isOn: $consent)
            Button {
                guard let url = URL(string: source), url.scheme == "https", url.host != nil,
                      url.user == nil, url.password == nil else {
                    vault.message = "Enter a public HTTPS file address."
                    return
                }
                busy = true
                vault.perform {
                    defer { busy = false }
                    try await vault.call("scrape/import-urls", "POST", ["urls": [source], "tags": tags, "private": true])
                    source = ""
                    consent = false
                    vault.message = "Private import queued."
                }
            } label: { Text("Import privately").primary() }.disabled(busy || !consent || source.isEmpty)
            Spacer()
        }.padding().background(KV.bg).foregroundStyle(KV.text)
    }
}
