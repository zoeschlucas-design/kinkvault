import SwiftUI

struct Directory: View {
    @EnvironmentObject var vault: Vault
    let section: String
    let heading: String
    var target = ""
    var staff = false
    @State private var items: [Entry] = []
    @State private var routed = false
    @State private var newThread: Entry?
    @State private var showThread = false
    @State private var query = ""
    @State private var draft = ""
    @State private var working = false
    @State private var loading = false

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 12) {
                    if section == "inbox" {
                        HStack {
                            Text("Messages").font(KV.body(34, .heavy)).tracking(-1.3)
                            Spacer()
                            if vault.enhanced {
                                NavigationLink { Directory(section: "requests", heading: "Requests") } label: {
                                    Image(systemName: "tray").frame(width: 44, height: 44)
                                }.accessibilityLabel("Requests")
                            }
                            NavigationLink { Directory(section: "people", heading: "Members") } label: {
                                Image(systemName: "square.and.pencil").frame(width: 44, height: 44)
                            }.accessibilityLabel("New conversation")
                        }.font(.title2).foregroundStyle(KV.text)
                        HStack {
                            KV.icon("Search", 18).foregroundStyle(KV.secondary)
                            TextField("Search conversations", text: $query)
                            if !query.isEmpty {
                                Button { query = "" } label: { Image(systemName: "xmark.circle.fill") }.accessibilityLabel("Clear")
                            }
                        }.field().padding(.bottom, 6)
                    } else if ["people", "notifications"].contains(section) {
                        Text(heading).font(KV.body(32, .bold)).tracking(-1)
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
                    if items.isEmpty && !loading { Text("Nothing here yet").foregroundStyle(.secondary) }
                    ForEach(items.filter { section != "inbox" || query.isEmpty || $0.title.localizedCaseInsensitiveContains(query) }) { entry in
                        if section == "inbox" {
                            cell(entry)
                            Divider()
                        } else {
                            VStack(alignment: .leading) {
                                if staff { StaffRow(section: section, item: entry) { await load() } }
                                else { cell(entry) }
                            }.frame(maxWidth: .infinity, alignment: .leading).padding(14).panel(16)
                        }
                    }
                }.padding(16).frame(maxWidth: 600)
            }
            .refreshable { await load() }
            if section == "comments" {
                Composer(prompt: "Add a comment", draft: $draft, sending: working) {
                    let text = draft
                    run {
                        try await vault.call("media/"+target+"/comments", "POST", ["text": text])
                        if text == draft { draft = "" }
                    }
                }.fixedSize(horizontal: false, vertical: true).layoutPriority(1)
            }
        }
        .background(KV.bg.ignoresSafeArea())
        .navigationBarTitleDisplayMode(.inline)
        .toolbarBackground(KV.base, for: .navigationBar)
        .scrollDismissesKeyboard(.interactively)
        .preferredColorScheme(.dark)
        .disabled(working && section != "comments")
        .navigationTitle(heading)
        .navigationDestination(isPresented: $showThread) {
            if let newThread { Conversation(thread: newThread) }
        }
        .task {
            if section == "inbox", !target.isEmpty, !routed {
                routed = true
                do {
                    let info = try await vault.call("conversations/"+target, "GET")
                    let people = info.raw["members"] as? [JSON] ?? []
                    let other = people.map(Entry.init).first { $0.id != vault.account.id }
                    let group = info.text("type") == "group"
                    newThread = Entry(["id": target, "title": info.title, "group": group,
                                       "author": group ? "" : (other?.id ?? "")])
                    showThread = true
                } catch { if !Task.isCancelled { vault.message = error.localizedDescription } }
            }
            if staff && !target.isEmpty { query = target }
            await load()
        }
    }

    @ViewBuilder func cell(_ item: Entry) -> some View {
        switch section {
        case "people", "followers", "following":
            if vault.enhanced { NavigationLink { AccountView(target: item.id) } label: { Label(item.title, systemImage: "person.crop.circle") } }
            else { Text(item.title) }
        case "inbox":
            NavigationLink { Conversation(thread: item) } label: {
                HStack(spacing: 14) {
                    MemberPhoto(member: item.text("author"), name: item.title, size: 54)
                    VStack(alignment: .leading, spacing: 5) {
                        HStack {
                            Text(item.title).font(KV.body(17, .bold)).lineLimit(1)
                            Spacer()
                            if let date = item.date {
                                Text(Calendar.current.isDateInToday(date) ? date.formatted(date: .omitted, time: .shortened) : item.day)
                                    .font(.caption).foregroundStyle(KV.muted)
                            }
                        }
                        HStack {
                            Text(item.detail.isEmpty ? "Direct message" : item.detail)
                                .font(KV.body(14)).lineLimit(1).foregroundStyle(KV.secondary)
                            Spacer()
                            if item.count("unread") > 0 {
                                Circle().fill(KV.accent).frame(width: 10, height: 10).accessibilityLabel("Unread")
                            }
                        }
                    }
                }.padding(.vertical, 5).contentShape(Rectangle())
            }.buttonStyle(.plain)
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
                if section == "comments" {
                    HStack {
                        if section == "comments" {
                            Button("Like") { run { try await vault.call("comments/\(item.id)/like") } }
                            if item.text("author") == vault.account.id || vault.admin {
                                Button("Delete", role: .destructive) { run { try await vault.call("comments/\(item.id)", "DELETE") } }
                            }
                        }
                        ReportLink(kind: "comment", target: item.id)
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

    @MainActor func load() async {
        loading = items.isEmpty
        defer { loading = false }
        do {
            let prefix = staff ? "mobile/admin/" : "mobile/list/"
            let updated = try await vault.rows(prefix + section, ["q": query, "target": target])
            if section == "inbox" {
                // Use previews only for conversations the mobile visibility filter returned.
                let chats = (try? await vault.rows("conversations")) ?? []
                let summaries = Dictionary(chats.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
                try Task.checkCancellation()
                items = updated.map { thread in
                    let summary = summaries[thread.id]
                    return Entry(["id": thread.id, "title": thread.title, "author": thread.text("author"),
                                  "created_at": summary?.text("last_message_at") ?? thread.detail,
                                  "detail": summary?.text("last_message_preview") ?? "",
                                  "group": thread.flag("group"), "unread": summary?.count("unread") ?? 0])
                }
            } else { items = updated }
        } catch { if !Task.isCancelled { vault.message = error.localizedDescription } }
    }
}

extension Entry {
    var canPreviewApproval: Bool {
        flag("current") && !flag("restricted") && !flag("web_only") && !flag("explicit")
            && !text("revision").isEmpty && id.count == 24 && id.allSatisfy { $0.isHexDigit }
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

    @ScaledMetric(relativeTo: .body) private var previewWidth: CGFloat = 98

    @ViewBuilder private var thumbnail: some View {
        if item.canPreviewApproval {
            ScreenedPoster(item: item, approval: true)
                .id(item.id + item.text("revision"))
        } else {
            let hidden = item.flag("restricted") || item.flag("web_only") || item.flag("explicit")
            Image(systemName: hidden ? "eye.slash" : "clock")
                .font(.title2).foregroundStyle(KV.accent)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(KV.base).accessibilityLabel(hidden ? "Hidden preview" : "Awaiting review")
        }
    }

    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            details.frame(maxWidth: .infinity, alignment: .leading)
            if section == "media" && vault.admin && vault.enhanced {
                thumbnail.frame(width: min(previewWidth, 104), height: 116)
                    .clipShape(RoundedRectangle(cornerRadius: 13))
                    .overlay(RoundedRectangle(cornerRadius: 13).stroke(KV.accent.opacity(0.35)).allowsHitTesting(false))
            }
        }
    }

    private var details: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(item.title).font(.headline).fixedSize(horizontal: false, vertical: true)
            Text(item.detail).font(section == "media" ? .caption : .subheadline).textSelection(.enabled)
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
                Text(item.flag("restricted") ? "Taken down" : (item.flag("current") ? "Approved revision" : (item.flag("web_only") ? "Web only" : "Awaiting review")))
                if !item.flag("web_only") && !item.flag("restricted") { Button("Mark web only") { act("review", false, text: item.text("revision")) } }
                if !item.flag("current") && !item.flag("restricted") && !item.flag("explicit") { Button("Approve reviewed revision") { review = true } }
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
