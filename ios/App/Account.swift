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

struct SettingsView: View {
    @EnvironmentObject var vault: Vault
    @AppStorage("lock") var lock = false
    @AppStorage("theme") var theme = "Night"
    @AppStorage("first") var first = "Home"
    @AppStorage("reverse") var reverse = false
    @State private var document: ArchiveExport?
    @State private var exporting = false
    var body: some View {
        Surface("Settings") {
            NavigationLink { AccountView() } label: {
                HStack(spacing: 14) {
                    MemberPhoto(member: vault.account.id, name: vault.account.text("username"), size: 56)
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Signed in as").font(KV.body(12)).foregroundStyle(KV.secondary)
                        Text("@"+vault.account.text("username")).font(KV.body(17,.bold)).lineLimit(1)
                    }
                    Spacer()
                    Image(systemName: "chevron.right").foregroundStyle(KV.accent)
                }.padding(15).panel(18, glow: true)
            }.buttonStyle(.plain)
            GroupCard("Account and privacy") {
                NavigationLink { PreferencesView() } label: { Shortcut("Edit profile and privacy", "person.crop.circle") }
                if vault.enhanced {
                    ForEach(["blocked", "requests", "sessions"], id: \.self) { name in
                        NavigationLink { Directory(section: name, heading: name.capitalized) } label: {
                            Shortcut(name.capitalized, name == "sessions" ? "iphone" : "person.2")
                        }
                    }
                }
                if vault.admin {
                    NavigationLink { AdminHub() } label: { Shortcut("Admin", "shield.fill") }
                }
            }
            GroupCard("This iPhone") {
                if vault.enhanced { NotificationSettings() }
                Toggle("Lock when leaving the app", isOn: Binding(get: { lock }, set: { newValue in
                    vault.perform {
                        if try await LAContext().evaluatePolicy(.deviceOwnerAuthentication,
                                localizedReason: "Change the KinkVault lock setting") { lock = newValue }
                    }
                }))
                Picker("Opening tab", selection: $first) {
                    ForEach(["Home","Explore","Archive","AI Search","Uploads","Messages","Profile"], id: \.self) { Text($0).tag($0) }
                }
                Toggle("Reverse tab order", isOn: $reverse)
                Picker("Appearance", selection: $theme) {
                    ForEach(["Night", "Midnight", "Ocean"], id: \.self) { Text($0) }
                }
            }
            GroupCard("Data and sign-in") {
                if vault.enhanced {
                    Button("Export personal data as JSON") {
                    vault.perform {
                        document = ArchiveExport(data: try await vault.data("mobile/export"))
                        exporting = true
                    }
                }
                }
                Button { vault.signOut() } label: { Shortcut("Sign out", "rectangle.portrait.and.arrow.right") }
                if vault.enhanced {
                    NavigationLink { DeleteAccount() } label: { Label("Delete my account", systemImage: "trash").foregroundStyle(.red).frame(minHeight: 44) }
                } else {
                    Text("Compatibility mode").font(.headline)
                    Text("The mobile API was unavailable at sign-in. Account deletion, export and media review require that connection.").font(.footnote)
                    Button("Retry mobile connection") { vault.perform {
                        try await vault.checkMobile()
                        vault.message = "Connected. Refresh your library to load reviewed media."
                    } }
                }
            }
        }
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
        Surface("Preferences") {
            TextField("Display name", text: $display).field()
            TextField("Bio", text: $bio, axis: .vertical).field()
            GroupCard("Privacy") {
                ForEach(vault.enhanced ? Array(fields.indices) : [1], id: \.self) { i in
                    Toggle(labels[i], isOn: Binding(get: { preferences[fields[i]] ?? false },
                        set: { preferences[fields[i]] = $0 }))
                        .disabled(i == 1 && preferences["incognito"] == true)
                }
            }
            if vault.enhanced {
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
        Surface("Delete account") {
            GroupCard("Permanent action") {
                Text("This immediately disables @\(expected) and signs out every device. Account details, uploaded posts, stories, comments, sent messages and saved lists are queued for permanent removal. This cannot be undone. Audit and legally required records may remain.")
                TextField("Type \(expected) to confirm", text: $username)
                    .field()
                SecureField("Your password", text: $password).field()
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
