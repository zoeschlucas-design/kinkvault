import SwiftUI
import UniformTypeIdentifiers
import CryptoKit

struct UploadView: View {
    @EnvironmentObject var vault: Vault
    @State private var choosing = false
    @State private var title = ""
    @State private var tags = ""
    @State private var scheduled = false
    @State private var publish = Date().addingTimeInterval(3600)
    @State private var selected: URL?
    @State private var progress = 0.0
    @State private var transfer: Task<Void, Never>?
    @State private var status = ""
    @State private var confirming = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 16) {
                Text("Upload media").font(KV.body(33, .heavy)).tracking(-1)
                NavigationLink { LinkImport() } label: { Label("Import link", systemImage: "link").pill() }
                Button { choosing = true } label: {
                    VStack(spacing: 12) {
                        KV.icon("UploadCloud", 32).foregroundStyle(.white).frame(width: 62, height: 62).background(KV.primary, in: Circle())
                        Text(selected?.lastPathComponent ?? "Choose a photo or video").font(KV.body(16, .bold))
                        Text("JPG · PNG · MP4 · MOV").font(.caption.monospaced()).foregroundStyle(KV.muted)
                    }.frame(maxWidth: .infinity, minHeight: 210)
                        .background { Image("ArchiveKnot").resizable().scaledToFill().opacity(0.29).accessibilityHidden(true) }
                        .clipped().panel(22)
                }.buttonStyle(.plain)
                TextField("Title", text: $title).field()
                TextField("Tags, separated by commas", text: $tags).field()
                if vault.enhanced { Toggle("Schedule publication", isOn: $scheduled) }
                if scheduled { DatePicker("Publish", selection: $publish, in: Date()...) }
            }.padding().disabled(transfer != nil)
            VStack(spacing: 14) {
                if transfer != nil {
                    ProgressView(value: progress)
                    Button("Pause") { transfer?.cancel() }
                } else {
                    Button { confirming = true } label: { Text("Upload or resume").primary() }
                        .disabled(selected == nil || title.trimmingCharacters(in: .whitespaces).isEmpty)
                        .opacity(selected == nil || title.isEmpty ? 0.52 : 1)
                }
                Text(status).font(.callout)

                Text("Only share files you own or have permission to publish. Posts are public on the web when published. To resume within six hours, choose the same file and details. Keep the app open during transfer.")
            }
            if vault.enhanced { NavigationLink("Scheduled posts") { Library(mode: "scheduled", heading: "Scheduled") } }
        }.padding(.horizontal).background(KV.bg.ignoresSafeArea()).foregroundStyle(KV.text).navigationTitle("Uploads")
        .fileImporter(isPresented: $choosing, allowedContentTypes: [.jpeg, .png, .mpeg4Movie, .quickTimeMovie]) { result in
            do { selected = try result.get(); progress = 0; status = "" }
            catch { status = error.localizedDescription }
        }
        .confirmationDialog(scheduled ? "Schedule this public post?" : "Publish to the web now?",
                            isPresented: $confirming, titleVisibility: .visible) {
            Button(scheduled ? "Schedule" : "Publish") {
                if let file = selected {
                    transfer = Task {
                        defer { transfer = nil }
                        do { try await upload(file) }
                        catch { status = Task.isCancelled ? "Paused" : error.localizedDescription }
                    }
                }
            }
        }.onDisappear { transfer?.cancel() }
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

    @MainActor func upload(_ url: URL) async throws {
        guard url.startAccessingSecurityScopedResource() else { throw Problem("Choose the file again.") }
        defer { url.stopAccessingSecurityScopedResource() }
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
        selected = nil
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
