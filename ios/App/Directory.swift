import SwiftUI

struct Directory: View {
    @EnvironmentObject var vault: Vault
    let section: String
    let heading: String
    var target = ""
    var staff = false
    @State private var items: [Entry] = []
    @State private var query = ""
    @State private var draft = ""
    @State private var working = false
    @State private var loading = false

    var body: some View {
        ScrollViewReader { reader in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 12) {
                    if ["people", "inbox", "notifications"].contains(section) {
                        Text(heading).font(KV.body(26, .bold))
                    }
                    if section == "inbox" {
                        NavigationLink("Notifications") { Directory(section: "notifications", heading: "Notifications") }
                        if vault.enhanced { NavigationLink("Requests") { Directory(section: "requests", heading: "Requests") } }
                        TextField("Search chats", text: $query).field()
                        NavigationLink("New conversation") { Directory(section: "people", heading: "Members") }
                    }
                    if section == "notifications" {
                        Button("Mark all as read") { run {
                            try await vault.call("notifications/read-all")
                            vault.unread = 0
                        } }
                    }
                    if ["users", "people", "media", "stories"].contains(section) {
                        HStack {
                            TextField(section == "users" || section == "people" ? "Username" : "Title or item ID",
                                      text: $query).field().onSubmit { Task { await load() } }
                            Button("Search") { Task { await load() } }
                        }
                    }
                    if loading { ProgressView() }
                    if items.isEmpty && !loading { Text(section == "messages" ? "Start the conversation" : "Nothing here yet").foregroundStyle(.secondary) }
                    ForEach(items.filter { section != "inbox" || query.isEmpty || $0.title.localizedCaseInsensitiveContains(query) }) { entry in
                        if section == "messages" {
                            MessageBubble(item: entry).id(entry.id)
                        } else {
                            VStack(alignment: .leading) {
                                if staff { StaffRow(section: section, item: entry) { await load() } }
                                else { cell(entry) }
                            }.frame(maxWidth: .infinity, alignment: .leading).padding(14).panel(16)
                        }
                    }
                    if section == "profile", let person = items.first {
                        NavigationLink("Public posts") { Library(mode: "author", heading: person.title, author: person.id) }
                    }
                }.padding(16).frame(maxWidth: 600)
            }
            .onChange(of: items.last?.id) { id in
                if section == "messages", let id { reader.scrollTo(id, anchor: .bottom) }
            }
        }
        .background(KV.bg.ignoresSafeArea())
        .navigationBarTitleDisplayMode(.inline)
        .toolbarBackground(KV.base, for: .navigationBar)
        .scrollDismissesKeyboard(.interactively)
        .preferredColorScheme(.dark)
        .disabled(working && section != "messages")
        .navigationTitle(heading)
        .task {
            if staff && !target.isEmpty { query = target }
            await load()
            while section == "messages" && !Task.isCancelled {
                do { try await Task.sleep(nanoseconds: 12_000_000_000) } catch { break }
                if !working && !loading && !vault.locked { await load(quiet: true) }
            }
        }
        .refreshable { await load() }
        .safeAreaInset(edge: .bottom) {
            if section == "messages" || section == "comments" { composer }
        }
    }

    var composer: some View {
        HStack {
            TextField(section == "messages" ? "Message" : "Comment", text: $draft, axis: .vertical)
                .lineLimit(1...5).field()
            Button("Send") {
                let text = draft
                run {
                    let path = section == "messages" ? "conversations/\(target)/messages" : "media/\(target)/comments"
                    try await vault.call(path, "POST", ["text": text])
                    if draft == text { draft = "" }
                }
            }.disabled(working || draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        }.padding(12).background(KV.base)
    }

    @ViewBuilder func cell(_ item: Entry) -> some View {
        switch section {
        case "people", "followers", "following":
            if vault.enhanced { NavigationLink { Directory(section: "profile", heading: "Profile", target: item.id) } label: { Label(item.title, systemImage: "person.crop.circle") } }
            else { Text(item.title) }
        case "profile":
            VStack(alignment: .leading, spacing: 12) {
                Text("@"+item.title).font(.title2.bold())
                if !item.text("badge").isEmpty { Label("Contributor", systemImage: "medal.fill").foregroundStyle(.orange) }
                Text(item.detail)
                if item.id != vault.account.id {
                    Button(item.flag("following") ? "Unfollow" : "Follow") { run {
                        let result = try await vault.call("users/\(item.id)/follow")
                        if result.flag("pending") { vault.message = "Follow request sent." }
                    } }
                    Button("Message") { run {
                        let result = try await vault.call("conversations", "POST", ["member_ids": [item.id]])
                        vault.message = result.flag("pending") ? "Message request sent." : "Conversation ready in Inbox."
                    } }
                    Button("Block", role: .destructive) { run { try await vault.call("users/\(item.id)/block") } }
                    ReportLink(kind: "user", target: item.id)
                }
            }.buttonStyle(.borderless)
        case "inbox":
            NavigationLink { Directory(section: "messages", heading: item.title, target: item.id) } label: {
                HStack(spacing: 12) {
                    Initial(name: item.title, size: 44)
                    VStack(alignment: .leading) {
                        Text(item.title).font(KV.body(15, .bold))
                        Text(String(item.detail.prefix(10))).font(KV.body(12)).foregroundStyle(KV.muted)
                    }
                }
            }
        case "smart":
            NavigationLink("#"+item.title) { Library(mode: "smart", heading: "#"+item.title, collection: item.id) }
        case "collections":
            NavigationLink(item.title) { Library(mode: "collection", heading: item.title, collection: item.id) }
        case "searches":
            NavigationLink(item.title) { Library(mode: "explore", heading: item.title, search: item.title) }
                .contextMenu {
                    Button("Remove", role: .destructive) { run {
                        try await vault.call("mobile/action/search", "POST", ["target": item.id])
                    } }
                }
        case "blocked":
            Button("Unblock @"+item.title) { run { try await vault.call("users/\(item.id)/block") } }
        case "requests":
            VStack(alignment: .leading) {
                Text("@\(item.title) · \(item.detail) request")
                HStack(spacing: 30) {
                    ForEach(["Accept", "Decline"], id: \.self) { choice in
                        Button(choice) { run {
                            try await vault.call("mobile/action/respond", "POST",
                                                 ["target": item.id, "value": choice == "Accept"])
                        } }
                    }
                }.buttonStyle(.borderless)
            }
        case "sessions":
            VStack(alignment: .leading, spacing: 8) {
                Text(item.title)
                Text(item.detail).font(.caption)
                if item.flag("current") { Text("This device").foregroundStyle(.secondary) }
                else { Button("Revoke", role: .destructive) { run {
                    try await vault.call("mobile/action/revoke", "POST", ["target": item.id])
                } } }
            }
        default:
            VStack(alignment: .leading, spacing: 8) {
                Text(item.title).font(.headline)
                if item.flag("restricted") { RopeCard() }
                Text(item.detail)
                if section == "notifications" && item.flag("current") { Text("Unread").foregroundStyle(.blue) }
                if section == "comments" || section == "messages" {
                    HStack {
                        if section == "comments" {
                            Button("Like") { run { try await vault.call("comments/\(item.id)/like") } }
                            if item.text("author") == vault.account.id || vault.admin {
                                Button("Delete", role: .destructive) { run { try await vault.call("comments/\(item.id)", "DELETE") } }
                            }
                        }
                        ReportLink(kind: section == "comments" ? "comment" : "message", target: item.id)
                    }.buttonStyle(.borderless)
                }
            }
        }
    }

    func run(_ action: @escaping @MainActor () async throws -> Void) {
        working = true
        vault.perform {
            defer { working = false }
            try await action()
            await load()
        }
    }

    @MainActor func load(quiet: Bool = false) async {
        loading = !quiet
        defer { loading = false }
        do {
            let prefix = staff ? "mobile/admin/" : "mobile/list/"
            let updated = try await vault.rows(prefix + section, ["q": query, "target": target])
            try Task.checkCancellation()
            let changed = updated.last?.id != items.last?.id
            items = updated
            if section == "messages" && (changed || !quiet) { try await vault.call("conversations/\(target)/read") }
        } catch { if !quiet && !Task.isCancelled { vault.message = error.localizedDescription } }
    }
}

struct MessageBubble: View {
    @EnvironmentObject var vault: Vault
    let item: Entry
    var mine: Bool { item.text("author") == vault.account.id }
    var body: some View {
        HStack(alignment: .bottom, spacing: 8) {
            if mine { Spacer(minLength: 46) }
            else { Initial(name: item.title, size: 30) }
            VStack(alignment: .leading, spacing: 6) {
                if !mine { Text(item.title).font(KV.body(12, .bold)).foregroundStyle(KV.accent) }
                if item.flag("restricted") { Label("Attachment unavailable", systemImage: "paperclip").font(.caption) }
                if !item.detail.isEmpty { Text(item.detail).font(KV.body(16)) }
                Text(item.timestamp)
                    .font(KV.body(10)).foregroundStyle(KV.secondary)
            }.padding(13).background(mine ? KV.color(0x074C9B) : KV.panel, in: RoundedRectangle(cornerRadius: 18))
                .contextMenu {
                    Button("Copy") { UIPasteboard.general.string = item.detail }
                    if !mine { ReportLink(kind: "message", target: item.id, author: item.text("author")) }
                }
            if !mine { Spacer(minLength: 36) }
        }
    }
}

struct StaffRow: View {
    @EnvironmentObject var vault: Vault
    let section: String
    let item: Entry
    let refresh: () async -> Void
    @State private var warning = ""
    @State private var review = false
    @State private var removing = false
    @State private var banning = false

    func act(_ action: String, _ value: Bool = false, text: String = "") {
        vault.perform {
            try await vault.call("mobile/admin/"+action, "POST", [
                "target": item.id, "value": value, "text": text, "confirm": section])
            await refresh()
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(item.title).font(.headline)
            Text(item.detail).font(.subheadline).textSelection(.enabled)
            if !vault.enhanced {
                if section == "users" && item.detail != "admin" && item.id != vault.account.id {
                    Button(item.flag("banned") ? "Unban member" : "Ban member", role: .destructive) { banning = true }
                } else if section == "reports" {
                    Text(item.text("author")).font(.caption)
                    if item.title == "media" {
                        Button("Emergency takedown", role: .destructive) { removing = true }
                    }
                    Button("Resolve report") { vault.perform {
                        try await vault.call("admin/reports/"+item.id+"/resolve", "POST", ["value": false])
                        await refresh()
                    } }
                }
            } else if section == "users" {
                TextField("Warning to member", text: $warning)
                Button("Send warning") { act("warn", text: warning); warning = "" }.disabled(warning.isEmpty)
                Menu("Suspension") {
                    ForEach(["1", "7", "30", "0"], id: \.self) { days in
                        Button(days == "0" ? "Lift suspension" : "Suspend for \(days) day(s)") {
                            act("suspend", text: days)
                        }
                    }
                }
                NavigationLink("Delete account") { DeleteAccount(target: item) }
            } else if section == "reports" {
                Text(item.text("author")).textSelection(.enabled)
                if ["media", "story"].contains(item.title) {
                    Button("Emergency takedown", role: .destructive) { removing = true }
                }
                Button("Resolve report") { act("resolve") }
            } else if section == "media" || section == "stories" {
                Text(item.flag("current") ? "Approved revision" : (item.flag("web_only") ? "Web only" : "Awaiting review"))
                if !item.flag("web_only") && !item.flag("restricted") { Button("Mark web only") { act("review", false, text: item.text("revision")) } }
                if !item.flag("current") && !item.flag("restricted") { Button("Approve reviewed revision") { review = true } }
                if !item.flag("restricted") { Button("Emergency takedown", role: .destructive) { removing = true } }
            }
        }.buttonStyle(.borderless)
        .confirmationDialog("Change account access for @"+item.title+"?", isPresented: $banning, titleVisibility: .visible) {
            Button(item.flag("banned") ? "Unban member" : "Ban member", role: .destructive) { vault.perform {
                try await vault.call("admin/users/"+item.id+"/ban", "POST", ["value": !item.flag("banned")])
                await refresh()
            } }
        }
        .confirmationDialog("Have you inspected this exact revision on the web and verified it is suitable for iOS?",
                            isPresented: $review, titleVisibility: .visible) {
            Button("Approve for iPhone") { act("review", true, text: item.text("revision")) }
        }
        .confirmationDialog("Hide this item immediately?", isPresented: $removing, titleVisibility: .visible) {
            Button("Take down", role: .destructive) {
                let report = section == "reports"
                vault.perform {
                    if !vault.enhanced {
                        try await vault.call("admin/media/"+item.text("author")+"/hide", "POST", ["value": true])
                        await refresh()
                        return
                    }
                    try await vault.call("mobile/admin/hide", "POST", [
                        "target": report ? item.text("author") : item.id, "value": true,
                        "confirm": report ? (item.title == "story" ? "stories" : "media") : section])
                    await refresh()
                }
            }
        }
    }
}
