import SwiftUI
import LocalAuthentication
import UniformTypeIdentifiers

typealias JSON = [String: Any]

struct Entry: Identifiable {
    let raw: JSON
    init(_ data: JSON) { raw = data }
    var id: String { text("id") }
    var title: String { text("title") }
    var detail: String { text("detail") }
    func text(_ key: String) -> String { raw[key] as? String ?? "" }
    func count(_ key: String) -> Int { raw[key] as? Int ?? 0 }
    func flag(_ key: String) -> Bool { raw[key] as? Bool ?? false }
    var date: Date? {
        let rawDate = text("created_at")
        let parser = ISO8601DateFormatter()
        parser.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return parser.date(from: rawDate) ?? ISO8601DateFormatter().date(from: rawDate)
    }
    var day: String {
        guard let date else { return "" }
        if Calendar.current.isDateInToday(date) { return "Today" }
        if Calendar.current.isDateInYesterday(date) { return "Yesterday" }
        return date.formatted(date: .abbreviated, time: .omitted)
    }
    func groups(with next: Entry?) -> Bool {
        guard let next, let start = date, let end = next.date else { return false }
        return text("author") == next.text("author") && Calendar.current.isDate(start, inSameDayAs: end)
            && abs(end.timeIntervalSince(start)) < 300
    }
    var timestamp: String {
        guard let date else { return String(text("created_at").prefix(10)) }
        return date.formatted(date: .abbreviated, time: .shortened)
    }
    var url: URL? {
        guard text("ios_state") == "approved" else { return nil }
        let path = text("path")
        guard path.hasPrefix("/api/files/"), !path.contains(".."),
              !path.contains("%"), !path.contains("?"), !path.contains("#") else { return nil }
        return URL(string: "https://kinkvault.online" + path)
    }
}

struct Problem: LocalizedError {
    let errorDescription: String?
    init(_ message: String) { errorDescription = message }
}

final class Client: NSObject, URLSessionTaskDelegate {
    private let session = URLSession(configuration: .ephemeral)
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    func send(_ path: String, _ token: String, _ method: String, _ body: JSON,
              _ query: [String: String], bytes: Data? = nil, contentType: String = "application/octet-stream") async throws -> Data {
        var parts = URLComponents(string: "https://kinkvault.online/api/")!
        parts.path = "/api/" + path
        if !query.isEmpty { parts.queryItems = query.map { URLQueryItem(name: $0.key, value: $0.value) } }
        guard let url = parts.url else { throw URLError(.badURL) }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if path.hasPrefix("mobile/visual/") {
            request.setValue("image/*", forHTTPHeaderField: "Accept")
            if query["slot"] == "thumb" { request.setValue("bytes=0-4194303", forHTTPHeaderField: "Range") }
        }
        // Cloudflare checks the archive origin on login and every write.
        if method != "GET" && method != "HEAD" {
            request.setValue("https://kinkvault.online", forHTTPHeaderField: "Origin")
        }
        request.httpShouldHandleCookies = false
        request.cachePolicy = .reloadIgnoringLocalCacheData
        request.setValue("KinkVault for iPhone", forHTTPHeaderField: "User-Agent")
        if !token.isEmpty { request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization") }
        if let bytes {
            request.httpBody = bytes
            request.setValue(contentType, forHTTPHeaderField: "Content-Type")
        } else if !body.isEmpty {
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let (data, response) = try await session.data(for: request, delegate: self)
        let code = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(code) else {
            if code == 401 && !token.isEmpty { throw URLError(.userAuthenticationRequired) }
            if code == 401 { throw Problem("Check your email and password.") }
            if code == 429 { throw Problem("Too many attempts. Please wait a few minutes.") }
            if code >= 500 { throw Problem("KinkVault is temporarily unavailable. Please retry.") }
            if code == 404 && path.hasPrefix("mobile/") { throw Problem("This feature needs the KinkVault server update.") }
            let info = (try? JSONSerialization.jsonObject(with: data)) as? JSON
            throw Problem(info?["detail"] as? String ?? "Request failed (\(code)).")
        }
        if (response as? HTTPURLResponse)?.mimeType == "text/html" {
            throw Problem("KinkVault returned a webpage instead of account data. Please retry later.")
        }
        return data
    }
}

@MainActor final class Vault: ObservableObject {
    @Published var account = Entry([:])
    @Published var message = ""
    @Published var locked = false
    @Published var unread = 0
    @Published var chats = 0
    @Published var enhanced = false
    @Published var artRevision = UUID()
    @Published var tab = "Home"
    @Published var savedIDs = Set<String>()
    @Published var likeChanges: [String: Bool] = [:]
    let posters: NSCache<NSString, UIImage> = {
        let cache = NSCache<NSString, UIImage>()
        cache.totalCostLimit = 32 * 1024 * 1024
        cache.countLimit = 30
        return cache
    }()
    @Published var authenticated = false
    private var token = ""
    private let client = Client()
    var admin: Bool { account.text("role") == "admin" }

    func perform(_ action: @escaping @MainActor () async throws -> Void) {
        Task {
            do { try await action() }
            catch is CancellationError { }
            catch { if !Task.isCancelled { message = error.localizedDescription } }
        }
    }

    func data(_ path: String, _ method: String = "GET", _ body: JSON = [:],
              query: [String: String] = [:], bytes: Data? = nil, contentType: String = "application/octet-stream") async throws -> Data {
        let original = token
        do {
            let result = try await client.send(path, original, method, body, query, bytes: bytes, contentType: contentType)
            guard token == original else { throw CancellationError() }
            return result
        } catch let e as URLError where e.code == .userAuthenticationRequired {
            if original == token { clear() }
            throw Problem("Session ended. Sign in again.")
        }
    }

    @discardableResult func call(_ path: String, _ method: String = "POST", _ body: JSON = [:],
                                 query: [String: String] = [:]) async throws -> Entry {
        let response = try await data(path, method, body, query: query)
        return Entry(try JSONSerialization.jsonObject(with: response) as? JSON ?? [:])
    }

    func rows(_ path: String, _ query: [String: String] = [:]) async throws -> [Entry] {
        if !enhanced, path.hasPrefix("mobile/") {
            return try await compatibleRows(path, query)
        }
        let result = try await data(path, query: query)
        guard let items = try JSONSerialization.jsonObject(with: result) as? [JSON] else {
            throw Problem("Unexpected response. Refresh to retry.")
        }
        return items.map(Entry.init)
    }

    func login(_ email: String, _ password: String, username: String? = nil) async throws {
        var payload = ["email": email.trimmingCharacters(in: .whitespacesAndNewlines), "password": password]
        if let username { payload["username"] = username }
        let result = try await call(username == nil ? "auth/login" : "auth/register", "POST", payload)
        guard let user = result.raw["user"] as? JSON, !result.text("token").isEmpty else {
            throw Problem("The sign-in response was incomplete. Please retry.")
        }
        token = result.text("token")
        account = Entry(user)
        try? await checkMobile()
        guard !token.isEmpty else { throw Problem("Session rejected. Please sign in again.") }
        authenticated = true
    }

    func checkMobile() async throws {
        let info = try await call("mobile/me", "GET")
        guard !info.id.isEmpty, info.id == account.id else {
            throw Problem("Could not confirm your mobile account.")
        }
        account = info
        enhanced = true
    }

    func clear() {
        token = ""
        authenticated = false
        locked = false
        unread = 0
        chats = 0
        enhanced = false
        posters.removeAllObjects()
        likeChanges.removeAll()
        savedIDs.removeAll()
        account = Entry([:])
    }

    func signOut() {
        let old = token
        clear()
        Task { _ = try? await client.send("auth/logout", old, "POST", [:], [:]) }
    }

    func unlock() async throws {
        if try await LAContext().evaluatePolicy(.deviceOwnerAuthentication,
            localizedReason: "Unlock KinkVault") { locked = false }
    }
}

@main
struct KinkVaultApp: App {
    @UIApplicationDelegateAdaptor(NotificationDelegate.self) var notifications
    @StateObject private var vault = Vault()
    @Environment(\.scenePhase) private var phase
    @AppStorage("ageAccepted") var ageAccepted = false
    @AppStorage("lock") var lock = false
    @AppStorage("theme") var theme = "Night"
    var body: some Scene {
        WindowGroup {
            ZStack {
                if !ageAccepted { AgeGate(accepted: $ageAccepted) }
                else if !vault.authenticated { SignIn() }
                else if vault.locked {
                    VStack(spacing: 24) {
                        Image(systemName: "lock.fill").font(.largeTitle)
                        Button("Unlock") { vault.perform { try await vault.unlock() } }.buttonStyle(.borderedProminent)
                        Button("Sign out") { vault.signOut() }
                    }
                } else { MainTabs() }
                if phase != .active { Color.black.ignoresSafeArea() }
            }
            .environmentObject(vault)
            .environmentObject(notifications)
            .onChange(of: notifications.token) { value in
                if !value.isEmpty && vault.authenticated {
                    vault.perform {
                        try await vault.call("mobile/action/push", "POST", ["value": true, "text": value])
                        vault.message = "Alerts enabled for this session."
                    }
                }
            }
            .onChange(of: notifications.problem) { if !$0.isEmpty { vault.message = $0 } }
            .preferredColorScheme(.dark)
            .font(KV.body(14))
            .tint(theme == "Ocean" ? .cyan : KV.accent)
            .onChange(of: phase) { value in
                if value == .background {
                    vault.posters.removeAllObjects()
                    if lock && vault.authenticated { vault.locked = true }
                }
            }
            .alert("KinkVault", isPresented: Binding(get: { !vault.message.isEmpty },
                set: { if !$0 { vault.message = "" } })) { Button("OK") {} } message: { Text(vault.message) }
        }
    }
}
