import SwiftUI

private struct Login: Decodable {
    struct User: Decodable { let show_activity: Bool }
    let user: User
    let token: String
}

private struct Card: Decodable, Identifiable {
    let id: String
    let ios_preview: String?

    var preview: URL? {
        guard let path = ios_preview, path.hasPrefix("/api/files/"),
              !path.contains(".."), !path.contains("%"),
              !path.contains("?"), !path.contains("#") else { return nil }
        return URL(string: "https://kinkvault.online" + path)
    }
}

private final class Client: NSObject, URLSessionTaskDelegate {
    private let session = URLSession(configuration: .ephemeral)

    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    func call<T: Decodable>(_ path: String, token: String = "", method: String = "GET",
                            body: [String: Any]? = nil) async throws -> T {
        var request = URLRequest(url: URL(string: "https://kinkvault.online/api/" + path)!)
        request.httpMethod = method
        request.httpShouldHandleCookies = false
        request.cachePolicy = .reloadIgnoringLocalCacheData
        if !token.isEmpty { request.setValue("Bearer " + token, forHTTPHeaderField: "Authorization") }
        if let body {
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let (data, response) = try await session.data(for: request, delegate: self)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
        return try JSONDecoder().decode(T.self, from: data)
    }
}

@main
struct KinkVaultApp: App {
    @Environment(\.scenePhase) private var phase
    var body: some Scene {
        WindowGroup {
            Vault().preferredColorScheme(.dark)
                .overlay { if phase != .active { Color.black.ignoresSafeArea() } }
        }
    }
}

private struct Vault: View {
    @State private var client = Client()
    @State private var email = ""
    @State private var password = ""
    @State private var token = ""
    @State private var visible = false
    @State private var cards: [Card] = []
    @State private var busy = false
    @State private var error = ""

    var body: some View {
        NavigationStack {
            List {
                if !error.isEmpty { Text(error).foregroundStyle(.orange) }
                if busy { ProgressView() }
                if token.isEmpty {
                    Section("Member sign in") {
                        TextField("Email", text: $email).keyboardType(.emailAddress)
                            .textContentType(.username).textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                        SecureField("Password", text: $password).textContentType(.password)
                        Button("Sign in") { Task { await signIn() } }
                            .disabled(email.isEmpty || password.isEmpty)
                    }
                } else {
                    Section("Privacy") {
                        Toggle("Show activity status", isOn: Binding(get: { visible }, set: { value in
                            Task { await changeVisibility(value) }
                        }))
                        Button("Sign out", role: .destructive) {
                            token = ""
                            cards = []
                            email = ""
                            error = ""
                            client = Client()
                        }
                    }
                    Section("Recently saved") {
                        if cards.isEmpty && !busy && error.isEmpty { Text("No saved items yet.") }
                        ForEach(cards) { card in
                            if let url = card.preview {
                                AsyncImage(url: url) { phase in
                                    switch phase {
                                    case .success(let image): image.resizable().scaledToFit()
                                    case .empty: ProgressView()
                                    default: RopeCard()
                                    }
                                }
                            } else { RopeCard() }
                        }.listRowInsets(EdgeInsets())
                    }
                }
            }
            .navigationTitle("KinkVault")
            .disabled(busy)
            .refreshable { if !token.isEmpty && !busy { await refresh() } }
        }
    }

    @MainActor private func signIn() async {
        guard !busy else { return }
        busy = true
        error = ""
        defer { password = ""; busy = false }
        do {
            let login: Login = try await client.call("auth/login", method: "POST",
                                                    body: ["email": email, "password": password])
            token = login.token
            visible = login.user.show_activity
            await refresh()
        } catch { self.error = "Couldn’t sign in. Check your details and connection." }
    }

    @MainActor private func refresh() async {
        busy = true
        error = ""
        defer { busy = false }
        do { cards = try await client.call("saved?ios=true&limit=30", token: token) }
        catch { cards = []; self.error = "Couldn’t load saved items. Pull down to retry." }
    }

    @MainActor private func changeVisibility(_ value: Bool) async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        do {
            let result: [String: Bool] = try await client.call("me/activity-status", token: token,
                                                               method: "PUT", body: ["value": value])
            visible = result["show_activity"] ?? visible
        } catch { self.error = "Couldn’t update activity status." }
    }
}
