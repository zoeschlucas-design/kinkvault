import SwiftUI
import PhotosUI
import UniformTypeIdentifiers
import QuickLook

struct ChatFile {
    let name: String
    let data: Data
    static let limit = 25 * 1024 * 1024
    static let extensions = ["jpg","jpeg","png","gif","webp","mp4","mov","m4v","txt","pdf","zip"]
    static let allowed = extensions.compactMap { UTType(filenameExtension: $0) }

    static func load(_ url: URL) async throws -> ChatFile {
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        guard extensions.contains(url.pathExtension.lowercased()) else {
            throw Problem("Choose a JPEG, PNG, GIF, WebP, MP4, MOV, PDF, TXT or ZIP.")
        }
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        guard let bytes = try handle.read(upToCount: limit + 1), !bytes.isEmpty, bytes.count <= limit else {
            throw Problem("Choose a nonempty file up to 25 MB.")
        }
        let clean = url.lastPathComponent.components(separatedBy: CharacterSet.controlCharacters
            .union(CharacterSet(charactersIn: "\"\\;/"))).joined(separator: "_")
        return ChatFile(name: clean, data: bytes)
    }

    func upload(_ path: String, caption: String, vault: Vault) async throws -> Entry {
        let boundary = UUID().uuidString
        var body = Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"text\"\r\n\r\n\(caption)\r\n".utf8)
        body.append(Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"\(name)\"\r\nContent-Type: application/octet-stream\r\n\r\n".utf8))
        body.append(data)
        body.append(Data("\r\n--\(boundary)--\r\n".utf8))
        let response = try await vault.data(path + "/attachment", "POST", bytes: body,
                                            contentType: "multipart/form-data; boundary=" + boundary)
        return Entry(try JSONSerialization.jsonObject(with: response) as? JSON ?? [:])
    }
}

private struct DownloadFile: FileDocument {
    static var readableContentTypes: [UTType] { [.data] }
    let bytes: Data
    init(_ bytes: Data) { self.bytes = bytes }
    init(configuration: ReadConfiguration) throws { bytes = configuration.file.regularFileContents ?? Data() }
    func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper { FileWrapper(regularFileWithContents: bytes) }
}

struct ChatAttachment: View {
    @EnvironmentObject var vault: Vault
    let item: Entry
    @State private var fetching = false
    @State private var preview: URL?
    @State private var export: DownloadFile?
    @State private var saving = false
    var mime: String { item.text("mime") }
    var media: Bool { mime.hasPrefix("image/") || mime.hasPrefix("video/") }
    var type: UTType { UTType(mimeType: mime) ?? .data }

    var body: some View {
        Group {
            if item.text("attachment_state") == "approved" {
                Button {
                    fetching = true
                    vault.perform {
                        defer { fetching = false }
                        let bytes = try await vault.data("mobile/attachment/" + item.id)
                        if media {
                            let file = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
                                .appendingPathExtension(type.preferredFilenameExtension ?? "bin")
                            try bytes.write(to: file, options: [.atomic, .completeFileProtection])
                            preview = file
                        } else {
                            export = DownloadFile(bytes)
                            saving = true
                        }
                    }
                } label: {
                    if fetching { ProgressView().tint(.white) }
                    else {
                        Label(item.text("filename"), systemImage: media ? "play.rectangle" : "arrow.down.doc")
                            .lineLimit(2).frame(minHeight: 38)
                    }
                }.disabled(fetching)
                .fileExporter(isPresented: $saving, document: export, contentType: type,
                              defaultFilename: (item.text("filename") as NSString).lastPathComponent) { result in
                    export = nil
                    if case .failure(let error) = result { vault.message = error.localizedDescription }
                }
                .quickLookPreview(Binding(get: { preview }, set: { value in
                    if value == nil, let preview { try? FileManager.default.removeItem(at: preview) }
                    preview = value
                }))
                .onDisappear { if let preview { try? FileManager.default.removeItem(at: preview) } }
            } else if item.text("attachment_state") == "restricted" {
                RopeCard()
            } else { Label("Attachment awaiting review", systemImage: "clock").font(.caption) }
        }
    }
}
