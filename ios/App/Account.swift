import SwiftUI
import UniformTypeIdentifiers
import LocalAuthentication

struct ArchiveExport: FileDocument {
    static var readableContentTypes: [UTType] { [.json] }
    var data: Data
    init(data: Data) { self.data = data }
    init(configuration: ReadConfiguration) throws { data = configuration.file.regularFileContents ?? Data() }
    func fileWrapper(configuration: WriteConfiguration) throws -> FileWrapper {
        FileWrapper(regularFileWithContents: data)
    }
}

struct AccountView: View {
    @EnvironmentObject var vault: Vault
    @AppStorage("lock") var lock = false
    @AppStorage("theme") var theme = "Night"
    @AppStorage("first") var first = "Home"
    @AppStorage("reverse") var reverse = false
    @State private var document: ArchiveExport?
    @State private var exporting = false
    let links = ["followers", "following", "blocked", "sessions", "requests"]
    var body: some View {
        List {
            VStack(alignment: .leading, spacing: 12) {
                LinearGradient(colors: [KV.accent.opacity(0.4), KV.panel, KV.bg],
                    startPoint: .topLeading, endPoint: .bottomTrailing).frame(height: 150)
                Initial(name: vault.account.text("username"), size: 100).padding(.top, -64)
                Text(vault.account.text("display_name")).font(KV.body(25, .bold))
                Text("@"+vault.account.text("username")).foregroundStyle(KV.secondary)
                Text(vault.account.text("bio"))
            }.listRowBackground(Color.clear)
            Section("Account & Settings") {
                NavigationLink("Edit profile and privacy") { PreferencesView() }
                ForEach(vault.enhanced ? links : ["followers", "following"], id: \.self) { name in
                    NavigationLink(name.capitalized) { Directory(section: name, heading: name.capitalized) }
                }
            }
            Section("My library") {
                ForEach(vault.enhanced ? ["saved", "liked", "history", "scheduled"] : ["saved"], id: \.self) { name in
                    NavigationLink(name.capitalized) { Library(mode: name, heading: name.capitalized) }
                }
                if vault.enhanced {
                    NavigationLink("Private collections") { Directory(section: "collections", heading: "Collections") }
                    NavigationLink("Saved searches") { Directory(section: "searches", heading: "Search alerts") }
                    NavigationLink("Smart collections") { Directory(section: "smart", heading: "Smart collections") }
                }
            }
            Section("This iPhone") {
                if vault.enhanced { NotificationSettings() }
                Toggle("Lock when leaving the app", isOn: Binding(get: { lock }, set: { newValue in
                    vault.perform {
                        if try await LAContext().evaluatePolicy(.deviceOwnerAuthentication,
                                localizedReason: "Change the KinkVault lock setting") { lock = newValue }
                    }
                }))
                Picker("Appearance", selection: $theme) {
                    ForEach(["Night", "Midnight", "Ocean"], id: \.self) { Text($0) }
                }
                Picker("Opening tab", selection: $first) {
                    ForEach(["Home", "Explore", "Archive", "AI Search", "Uploads", "Messages", "Profile"], id: \.self) { Text($0) }
                }
                Toggle("Reverse tab order", isOn: $reverse)
            }
            if vault.admin && vault.enhanced {
                Section("Moderation") {
                    ForEach(["reports", "users", "media", "stories", "audit"], id: \.self) { name in
                        NavigationLink(name.capitalized) {
                            Directory(section: name, heading: name.capitalized, staff: true)
                        }
                    }
                }
            }
            Section("Account") {
                if vault.enhanced {
                    Button("Export personal data as JSON") {
                    vault.perform {
                        document = ArchiveExport(data: try await vault.data("mobile/export"))
                        exporting = true
                    }
                }
                }
                Button("Sign out") { vault.signOut() }
                if vault.enhanced {
                    NavigationLink("Delete my account") { DeleteAccount() }.foregroundStyle(.red)
                } else {
                    Text("Server update pending. Web-only placeholders are active. Session controls, export and account deletion require the updated API.").font(.footnote)
                }
            }
        }.scrollContentBackground(.hidden).background(KV.bg).preferredColorScheme(.dark).navigationTitle("Profile")
        .fileExporter(isPresented: $exporting, document: document, contentType: .json, defaultFilename: "My archive") { result in
            document = nil
            if case .failure(let error) = result { vault.message = error.localizedDescription }
        }
    }
}

struct PreferencesView: View {
    @EnvironmentObject var vault: Vault
    @Environment(\.dismiss) var dismiss
    @State private var display = ""
    @State private var bio = ""
    @State private var preferences: [String: Bool] = [:]
    let fields = ["incognito", "show_activity", "discreet", "approve_followers", "approve_messages"]
    let labels = ["Incognito browsing", "Show activity status", "Discreet alerts",
                  "Approve new followers", "Request permission for new DMs"]
    var body: some View {
        Form {
            TextField("Display name", text: $display)
            TextField("Bio", text: $bio, axis: .vertical)
            Section {
                ForEach(vault.enhanced ? Array(fields.indices) : [1], id: \.self) { i in
                    Toggle(labels[i], isOn: Binding(get: { preferences[fields[i]] ?? false },
                        set: { preferences[fields[i]] = $0 }))
                        .disabled(i == 1 && preferences["incognito"] == true)
                }
            } footer: {
                Text("Incognito pauses new viewing history and hides activity. Likes, saves and messages still count. DM requests apply to new conversations with people you don’t follow.")
            }
            Button("Save changes") { vault.perform {
                try await vault.call("auth/profile", "PUT", ["display_name": display, "bio": bio])
                if vault.enhanced {
                    try await vault.call("mobile/me", "PUT", preferences)
                    vault.account = try await vault.call("mobile/me", "GET")
                } else {
                    try await vault.call("me/activity-status", "PUT", ["value": preferences["show_activity"] ?? false])
                    let info = try await vault.call("auth/me", "GET")
                    if let user = info.raw["user"] as? JSON { vault.account = Entry(user) }
                }
                dismiss()
            } }
        }.navigationTitle("Preferences").onAppear {
            display = vault.account.text("display_name")
            bio = vault.account.text("bio")
            for key in fields { preferences[key] = vault.account.flag(key) }
        }
    }
}

struct DeleteAccount: View {
    @EnvironmentObject var vault: Vault
    @Environment(\.dismiss) var dismiss
    var target: Entry? = nil
    @State private var username = ""
    @State private var password = ""
    @State private var confirming = false
    @State private var busy = false
    var expected: String { target?.title ?? vault.account.text("username") }
    var body: some View {
        Form {
            Section {
                Text("This immediately disables @\(expected) and signs out every device. Account details, uploaded posts, stories, comments, sent messages and saved lists are queued for permanent removal. This cannot be undone. Audit and legally required records may remain.")
                TextField("Type \(expected) to confirm", text: $username)
                    .textInputAutocapitalization(.never).autocorrectionDisabled()
                SecureField("Your password", text: $password)
            }
            Button("Delete permanently", role: .destructive) { confirming = true }
                .disabled(busy || password.isEmpty || username != expected || expected.isEmpty)
        }.navigationTitle("Delete account")
        .confirmationDialog("Permanently delete @\(expected)?", isPresented: $confirming, titleVisibility: .visible) {
            Button("Delete account", role: .destructive) {
                busy = true
                vault.perform {
                    defer { password = ""; busy = false }
                    let path = target == nil ? "mobile/action/delete" : "mobile/admin/delete"
                    try await vault.call(path, "POST", ["target": target?.id ?? "", "confirm": username, "password": password])
                    if target == nil { vault.clear() }
                    else { dismiss(); vault.message = "Account disabled. Removal queued." }
                }
            }
        }
    }
}
