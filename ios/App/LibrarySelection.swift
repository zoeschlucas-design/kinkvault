import CoreTransferable
import Foundation
import ImageIO
import UniformTypeIdentifiers

// Photos owns the received URL only for the duration of the import callback.
// Keep the copy alive through hashing, pauses, retries and the final upload.
final class LibrarySelection: Transferable, Sendable {
    let url: URL
    private let directory: URL

    static var transferRepresentation: some TransferRepresentation {
        FileRepresentation(importedContentType: .movie) { received in
            try LibrarySelection(source: received.file, video: true)
        }
        FileRepresentation(importedContentType: .image) { received in
            try LibrarySelection(source: received.file, video: false)
        }
    }

    private init(source: URL, video: Bool) throws {
        let manager = FileManager.default
        let folder = manager.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try manager.createDirectory(at: folder, withIntermediateDirectories: false,
                                    attributes: [.protectionKey: FileProtectionType.complete])
        do {
            try Task.checkCancellation()
            // Stable names keep the existing resumable upload fingerprint reproducible.
            let destination: URL
            if video {
                let ext = source.pathExtension.lowercased()
                guard ["mov", "mp4", "m4v"].contains(ext) else {
                    throw Problem("Choose a MOV or MP4 video.")
                }
                destination = folder.appendingPathComponent(ext == "mov" ? "Video.mov" : "Video.mp4")
                try manager.copyItem(at: source, to: destination)
            } else {
                guard let image = CGImageSourceCreateWithURL(source as CFURL, nil),
                      let format = CGImageSourceGetType(image) else {
                    throw Problem("This photo couldn’t be opened.")
                }
                let type = UTType(format as String)
                destination = folder.appendingPathComponent(type == .png ? "Photo.png" : "Photo.jpg")
                if type == .jpeg || type == .png {
                    try manager.copyItem(at: source, to: destination)
                } else {
                    // Normalize HEIC/HEIF to an upright JPEG for the upload and scan pipeline.
                    let options: [CFString: Any] = [
                        kCGImageSourceCreateThumbnailFromImageAlways: true,
                        kCGImageSourceCreateThumbnailWithTransform: true,
                        kCGImageSourceThumbnailMaxPixelSize: 8192
                    ]
                    guard let frame = CGImageSourceCreateThumbnailAtIndex(image, CGImageSourceGetPrimaryImageIndex(image), options as CFDictionary),
                          let output = CGImageDestinationCreateWithURL(destination as CFURL, UTType.jpeg.identifier as CFString, 1, nil) else {
                        throw Problem("This photo couldn’t be converted to JPEG.")
                    }
                    CGImageDestinationAddImage(output, frame, [kCGImageDestinationLossyCompressionQuality: 0.94] as CFDictionary)
                    guard CGImageDestinationFinalize(output) else { throw Problem("Couldn’t save the converted photo.") }
                }
            }
            try manager.setAttributes([.protectionKey: FileProtectionType.complete], ofItemAtPath: destination.path)
            try Task.checkCancellation()
            directory = folder
            url = destination
        } catch {
            try? manager.removeItem(at: folder)
            throw error
        }
    }

    deinit { try? FileManager.default.removeItem(at: directory) }
}
