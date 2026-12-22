import SwiftUI
import AVKit
import Combine

struct Library: View {
    @EnvironmentObject var vault: Vault
    let mode: String
    let heading: String
    var author = ""
    var collection = ""
    var search = ""
    var profileHeader: AnyView?
    @State private var items: [Entry] = []
    @State private var query = ""
    @State private var tag = ""
    @State private var kind = ""
    @State private var sort = "new"
    @State private var selected: Entry?
    @State private var loading = false
    @State private var more = false
    @State private var generation = UUID()
    @AppStorage("theme") var theme = "Night"

    @State private var following = false
    @State private var month = ""
    @State private var months: [Entry] = []
    @State private var grid = true
    @State private var refine = false
    @State private var error = ""

    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 16) {
                if let profileHeader { profileHeader.padding(.horizontal, -14) } else { controls }
                if !error.isEmpty {
                    Text(error).foregroundStyle(KV.secondary)
                    Button("Try again") { Task { await load() } }.pill()
                } else if loading { ProgressView().frame(maxWidth: .infinity) }
                else if items.isEmpty && (mode != "ai" || !query.isEmpty) {
                    Text("No matching items").foregroundStyle(KV.muted)
                }
                if grid && (profileHeader != nil || ["archive", "explore", "ai"].contains(mode)) {
                    LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 12) {
                        ForEach(items) { item in
                            Button { selected = item } label: {
                                MediaTile(item: item, compact: true)
                            }.buttonStyle(.plain)
                        }
                    }
                } else {
                    ForEach(items) { item in
                        VStack(spacing: 10) {
                            HStack(spacing: 12) {
                                authorPhoto(item)
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(item.detail).font(KV.body(15, .bold))
                                    if let date = item.date { Text(date, style: .relative).foregroundStyle(KV.muted).font(KV.body(12)) }
                                }.lineLimit(1)
                                Spacer()
                                if item.text("kind") != "story" {
                                    Button { save(item) } label: {
                                        KV.icon("Bookmark", 19).foregroundStyle(vault.savedIDs.contains(item.id) ? KV.accent : KV.muted)
                                    }.accessibilityLabel("Save")
                                }
                            }
                            Button { selected = item } label: {
                                MediaTile(item: item).padding(.horizontal, -12)
                            }.buttonStyle(.plain)
                            if item.url != nil && !item.title.isEmpty {
                                Text(item.title).font(KV.body(16,.bold)).lineLimit(2)
                                    .frame(maxWidth: .infinity, alignment: .leading)
                            }
                            Divider()
                            if mode == "scheduled" { Text(item.text("scheduled")).font(.caption) }
                            PostActions(item: item, collection: mode == "collection" ? collection : "", scheduled: mode == "scheduled", inGallery: false) {
                                await load()
                            }
                        }.padding(.horizontal, 12).padding(.top, 13).padding(.bottom, 4).panel(17, glow: true)
                    }
                }
                if more { Button("Load more") { Task { await load(append: true) } }.pill().disabled(loading) }
            }.frame(maxWidth: 580).padding(.horizontal, 14).padding(.top, mode == "home" ? 0 : 12).padding(.bottom, 16).frame(maxWidth: .infinity)
        }
        .foregroundStyle(KV.text)
        .background((theme == "Midnight" ? Color.black : KV.bg).ignoresSafeArea())
        .navigationTitle(heading)
        .task {
            query = search
            if mode == "stories" { kind = "story" }
            if mode == "archive" { months = (try? await vault.rows("archive/months")) ?? [] }
            await load()
        }
        .refreshable { vault.posters.removeAllObjects(); await load() }
        .fullScreenCover(item: $selected, onDismiss: {
            if mode == "saved" { items.removeAll { !vault.savedIDs.contains($0.id) } }
        }) { item in
            Gallery(items: items, initial: item.id)
        }
    }

    @ViewBuilder func authorPhoto(_ item: Entry) -> some View {
        let photo = MemberPhoto(member: item.text("author"), name: item.detail, size: 42)
        if vault.enhanced && !item.text("author").isEmpty {
            NavigationLink { AccountView(target: item.text("author")) } label: { photo }
                .accessibilityLabel("Profile of "+item.detail)
        } else { photo }
    }

    func save(_ item: Entry) {
        vault.perform {
            let result = try await vault.call("media/"+item.id+"/save")
            if result.flag("saved") { vault.savedIDs.insert(item.id) }
            else { vault.savedIDs.remove(item.id) }
            UIImpactFeedbackGenerator(style: .light).impactOccurred()
        }
    }

    @ViewBuilder var controls: some View {
        if mode == "home" {
            let picks = Array(items.lazy.filter { $0.url != nil && $0.text("kind") == "image" }.prefix(5))
            if !following && !picks.isEmpty {
                FeaturedShelf(picks: picks) { selected = $0 }
            }
            HStack(spacing: 0) {
                ForEach(["For you", "Following", "Saved", "AI Search"], id: \.self) { page in
                    let current = page == (following ? "Following" : "For you")
                    Button {
                        if page == "Saved" || page == "AI Search" { vault.tab = page }
                        else if !current { following = page == "Following"; Task { await load() } }
                    } label: {
                        Text(page).font(KV.body(14, current ? .bold : .medium)).lineLimit(1).minimumScaleFactor(0.75)
                            .foregroundStyle(current ? KV.text : KV.secondary)
                            .frame(maxWidth: .infinity, minHeight: 44)
                            .overlay(alignment: .bottom) {
                                if current { Capsule().fill(KV.accent).frame(height: 3).padding(.horizontal, 5) }
                            }
                    }.buttonStyle(.plain)
                }
            }.background(alignment: .bottom) { Divider() }
            HStack(spacing: 10) {
                Button { vault.tab = "Uploads" } label: { Label("Upload media", systemImage: "photo.badge.plus").pill(true) }
                NavigationLink { LinkImport() } label: { Label("Import URL", systemImage: "link").pill() }
            }.frame(maxWidth: .infinity).minimumScaleFactor(0.7).lineLimit(1)
        } else if mode == "archive" {
            SectionBanner(title: month.isEmpty ? "Archive" : monthLabel(month),
                          subtitle: months.isEmpty ? "Browse by date" : periodCount.formatted()+" items")
                .padding(.horizontal, -14)
            searchBar
            ScrollView(.horizontal, showsIndicators: false) {
                LazyHStack(spacing: 8) {
                    Button { month = ""; Task { await load() } } label: { Text("All time").pill(month.isEmpty) }
                    ForEach(months.indices, id: \.self) { index in
                        let key = monthKey(months[index])
                        Button { month = key; Task { await load() } } label: {
                            Text(monthLabel(key)).pill(month == key)
                        }
                    }
                }
            }.frame(height: 46)
            HStack {
                Menu {
                    Button("Newest first") { sort = "new"; Task { await load() } }
                    Button("Oldest first") { sort = "asc"; Task { await load() } }
                    Button("Most liked") { sort = "popular"; Task { await load() } }
                } label: { Label(sort == "popular" ? "Most liked" : (sort == "asc" ? "Oldest first" : "Newest first"), systemImage: "arrow.up.arrow.down") }
                Spacer()
                Button { grid.toggle() } label: { KV.icon(grid ? "List" : "LayoutGrid").frame(width: 44,height: 44) }
                    .accessibilityLabel(grid ? "List view" : "Grid view")
            }
        } else if mode == "explore" || mode == "ai" {
            SectionBanner(title: heading, subtitle: mode == "ai" ? "Describe the scene, gear or vibe you’re after." : "Discover new content, creators, and collections.")
                .padding(.horizontal, -14)
            searchBar
            if mode == "explore" {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack {
                        Button { sort = "popular"; Task { await load() } } label: { Text("Popular").pill(sort == "popular") }
                        Button { sort = "new"; Task { await load() } } label: { Text("Recent").pill(sort == "new") }
                        Button { vault.tab = "Members" } label: { Text("Members").pill() }
                        if vault.enhanced {
                            NavigationLink { Directory(section: "collections", heading: "Collections") } label: { Text("Collections").pill() }
                        }
                    }
                }
                DisclosureGroup("Refine your search", isExpanded: $refine) { filters.padding(.top, 8) }
            }
        } else { Text(heading).font(KV.body(26, .bold)) }
    }

    func monthKey(_ row: Entry) -> String {
        String(format: "%04d-%02d", row.count("year"), row.count("month"))
    }
    func monthLabel(_ key: String) -> String {
        guard let year = Int(key.prefix(4)), let number = Int(key.suffix(2)),
              let date = Calendar(identifier: .gregorian).date(from: DateComponents(year: year, month: number, day: 15)) else { return key }
        return date.formatted(.dateTime.month(.abbreviated).year())
    }
    var periodCount: Int {
        months.filter { month.isEmpty || monthKey($0) == month }.reduce(0) { $0 + $1.count("count") }
    }
    var searchBar: some View {
        HStack {
            TextField(mode == "ai" ? "Describe what you’re looking for" : "Search the archive", text: $query).field().submitLabel(.search).onSubmit { Task { await load() } }
            Button { Task { await load() } } label: { KV.icon("Search").frame(width: 44, height: 44).panel(14) }
                .accessibilityLabel("Search")
        }
    }
    var filters: some View {
        VStack(spacing: 14) {
            TextField("Exact tag", text: $tag).textInputAutocapitalization(.never)
            Picker("Format", selection: $kind) {
                Text("All media").tag("")
                Text("Photos").tag("image")
                Text("Videos").tag("video")
                Text("Stories").tag("story")
            }.pickerStyle(.segmented)
            Picker("Sort", selection: $sort) {
                Text("Newest").tag("new")
                Text("Most liked").tag("popular")
            }
            Button("Apply filters") { Task { await load() } }
            if vault.enhanced && !query.isEmpty {
                Button("Alert me to new title matches") {
                    vault.perform {
                        try await vault.call("mobile/action/search", "POST", ["text": query, "value": true])
                        vault.message = "Saved. Matches will appear in Notifications."
                    }
                }
            }
        }
    }

    @MainActor func load(append: Bool = false) async {
        if mode == "ai" && query.isEmpty { generation = UUID(); items = []; more = false; loading = false; error = ""; return }
        if !append { items = []; more = false }
        error = ""
        let id = UUID()
        generation = id
        loading = true
        defer { if generation == id { loading = false } }
        do {
            let result = try await vault.rows("mobile/library", ["mode": following ? "following" : mode, "kind": kind,
                "year": String(month.prefix(4)), "month": String(month.suffix(2)),
                "q": query, "sort": sort, "tag": collection.isEmpty ? tag : collection,
                "author": author, "skip": String(append ? items.count : 0)])
            guard id == generation else { return }
            let existing = Set(items.map(\.id))
            let incoming = append ? result.filter { !existing.contains($0.id) } : result
            items = append ? items + incoming : incoming
            var saved = vault.savedIDs
            var changes = vault.likeChanges
            for item in result {
                if item.flag("saved") { saved.insert(item.id) }
                else { saved.remove(item.id) }
                changes.removeValue(forKey: item.id)
            }
            vault.savedIDs = saved
            vault.likeChanges = changes
            more = !incoming.isEmpty && result.count == 30 && (mode != "home" || following) && mode != "ai"
        } catch { if !Task.isCancelled && generation == id { self.error = error.localizedDescription } }
    }
}

struct Preview: View {
    let item: Entry
    let playing: Bool
    @EnvironmentObject var vault: Vault
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if item.text("ios_state") == "approved" && !item.text("body").isEmpty {
                Text(item.title).font(.title2.bold())
                Text(item.text("body")).lineLimit(playing ? nil : 4)
            } else if let url = item.url {
                if !playing { Color.black.frame(height: 300) }
                else if item.text("kind") == "video" { Movie(url: url).frame(height: 360) }
                else { FullPhoto(item: item) }
                if playing && !item.title.isEmpty {
                    Text(item.title).font(KV.body(18,.bold)).padding(.horizontal, 16)
                }
            } else if item.text("ios_state") == "restricted" {
                RopeCard()
            } else {
                VStack(spacing: 12) {
                    Image(systemName: "photo.stack").font(.title).foregroundStyle(KV.accent)
                    Text(vault.enhanced ? "Awaiting media review" : "Preview unavailable")
                        .font(KV.body(14, .bold))
                    if playing {
                        Text(vault.enhanced ? "This post hasn’t been reviewed for iPhone yet." : "The server hasn’t supplied an iPhone preview. Check the connection in Settings.")
                            .font(KV.body(13)).foregroundStyle(KV.secondary)
                    }
                }.multilineTextAlignment(.center).padding(14).frame(maxWidth: .infinity, minHeight: playing ? 240 : 136)
                    .background(KV.base, in: RoundedRectangle(cornerRadius: 14))
            }
        }.frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct Movie: View {
    let url: URL
    @State private var player: AVPlayer?
    @State private var failed = false
    var body: some View {
        ZStack {
            if failed {
                Button("Retry video") { start() }.pill(true)
            } else if let player, let video = player.currentItem {
                VideoPlayer(player: player)
                    .onReceive(video.publisher(for: \.status)) { failed = $0 == .failed }
            } else { ProgressView() }
        }
        .onAppear { start() }
        .onDisappear { player?.pause(); player = nil }
    }
    func start() {
        player = AVPlayer(url: url)
        failed = false
    }
}

struct Gallery: View {
    @Environment(\.scenePhase) private var phase
    @EnvironmentObject var vault: Vault
    @Environment(\.dismiss) var dismiss
    let items: [Entry]
    @State var current: String
    init(items: [Entry], initial: String) {
        self.items = items
        _current = State(initialValue: initial)
    }
    var body: some View {
        NavigationStack {
            TabView(selection: $current) {
                ForEach(items) { item in
                    ScrollView {
                        VStack(alignment: .leading, spacing: 15) {
                            HStack(spacing: 12) {
                                MemberPhoto(member: item.text("author"), name: item.detail, size: 44)
                                VStack(alignment: .leading, spacing: 4) {
                                    Text("@"+item.detail).font(KV.body(16, .bold))
                                    Text(item.timestamp).font(KV.body(12)).foregroundStyle(KV.muted)
                                }
                                Spacer()
                                Text(item.text("kind").capitalized).pill()
                            }
                            Preview(item: item, playing: current == item.id).padding(.horizontal, item.url == nil ? 0 : -16)
                            Label(String(item.count("views"))+" views", systemImage: "eye")
                                .font(KV.body(13)).foregroundStyle(KV.muted)
                            Divider()
                            PostActions(item: item)
                        }.padding(16)
                    }.tag(item.id)
                }
            }.tabViewStyle(.page(indexDisplayMode: .never))
            .background(KV.bg.ignoresSafeArea())
            .foregroundStyle(KV.text)
            .toolbarBackground(KV.base, for: .navigationBar)
            .toolbarBackground(.visible, for: .navigationBar)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .navigationBarLeading) {
                    Button { dismiss() } label: { Image(systemName: "xmark") }.accessibilityLabel("Close")
                }
                ToolbarItem(placement: .principal) {
                    Text("Post \((items.firstIndex { $0.id == current } ?? 0) + 1) of \(items.count)").font(KV.body(15, .bold))
                }
                ToolbarItem(placement: .navigationBarTrailing) {
                    Button { dismiss(); vault.locked = true } label: { Image(systemName: "lock") }.accessibilityLabel("Lock")
                }
            }
            .overlay { if phase != .active { Color.black.ignoresSafeArea() } }
            .task(id: current) {
                guard !vault.account.flag("incognito"), items.first(where: { $0.id == current })?.url != nil else { return }
                do {
                    try await Task.sleep(nanoseconds: 3_000_000_000)
                    try await vault.call("media/\(current)/view", "POST", ["dwell_ms": 3000])
                } catch { }
            }
        }
    }
}

struct PostActions: View {
    @EnvironmentObject var vault: Vault
    let item: Entry
    var collection = ""
    var scheduled = false
    var inGallery = true
    var reload: () async -> Void = {}
    @State private var name = ""
    @State private var adding = false
    @State private var busy = false
    var story: Bool { item.text("kind") == "story" }
    var isLiked: Bool { vault.likeChanges[item.id] ?? item.flag("liked") }
    var likeCount: Int {
        let delta = isLiked == item.flag("liked") ? 0 : (isLiked ? 1 : -1)
        return max(0, item.count("likes") + delta)
    }

    var body: some View {
        HStack(spacing: 14) {
            if !story || vault.enhanced {
                Button { toggle("like") } label: {
                    HStack(spacing: 4) {
                        Image(systemName: isLiked ? "heart.fill" : "heart").foregroundStyle(isLiked ? Color.pink : KV.accent)
                        Text(String(likeCount))
                    }
                }.accessibilityLabel("Like")
                if !story {
                    if inGallery { Button { toggle("save") } label: {
                        Image(systemName: vault.savedIDs.contains(item.id) ? "bookmark.fill" : "bookmark")
                    }.accessibilityLabel("Save") }
                    NavigationLink { Directory(section: "comments", heading: "Comments", target: item.id) } label: { Label(String(item.count("comments")), systemImage: "bubble.left") }
                    if vault.enhanced { Button { adding = true } label: { Image(systemName: "folder.badge.plus") }
                        .accessibilityLabel("Add to collection") }
                }
            }
            Spacer()
            if !item.text("author").isEmpty && vault.enhanced {
                NavigationLink { AccountView(target: item.text("author")) } label: { Image(systemName: "person.crop.circle") }.accessibilityLabel("Profile")
            }
            Menu {
                if vault.admin && vault.enhanced {
                    NavigationLink {
                        Directory(section: story ? "stories" : "media", heading: "Review post", target: item.id, staff: true)
                    } label: { Label("Review post", systemImage: "shield") }
                }
                ReportLink(kind: story ? "story" : "media", target: item.id, author: item.text("author"))
                if scheduled {
                    Button("Cancel schedule and keep private") { vault.perform {
                        try await vault.call("media/\(item.id)/schedule", "DELETE")
                        await reload()
                    } }
                }
                if !collection.isEmpty {
                    Button("Remove from collection") { vault.perform {
                        try await vault.call("mobile/action/collect", "POST", ["target": item.id, "text": collection])
                        await reload()
                    } }
                }
            } label: { Image(systemName: "ellipsis.circle") }
        }.frame(minHeight: 44).font(.system(size: 17, weight: .medium)).buttonStyle(.borderless).tint(KV.text).disabled(busy)
        .alert("Private collection", isPresented: $adding) {
            TextField("New or existing collection name", text: $name)
            Button("Add") { vault.perform {
                try await vault.call("mobile/action/collect", "POST", ["target": item.id, "text": name, "value": true])
                name = ""
            } }
            Button("Cancel", role: .cancel) {}
        }
    }

    func toggle(_ action: String) {
        busy = true
        vault.perform {
            defer { busy = false }
            let prefix = story ? "stories" : "media"
            let result = try await vault.call("\(prefix)/\(item.id)/\(action)")
            if action == "like" { vault.likeChanges[item.id] = result.flag("liked") }
            else if result.flag("saved") { vault.savedIDs.insert(item.id) }
            else { vault.savedIDs.remove(item.id) }
            UIImpactFeedbackGenerator(style: .light).impactOccurred()
        }
    }
}

struct ReportLink: View {
    @EnvironmentObject var vault: Vault
    let kind: String
    let target: String
    var author = ""
    var body: some View {
        Menu("Report") {
            ForEach(["Sensitive content", "Harassment", "Spam", "Rights violation", "Other safety concern"], id: \.self) { reason in
                Button(reason) { vault.perform {
                    if !vault.enhanced && (kind == "message" || kind == "story") {
                        guard !author.isEmpty else { throw Problem("Missing author information.") }
                        try await vault.call("report", "POST", ["target_type": "user", "target_id": author, "reason": reason+" · "+kind+" "+target])
                    } else if kind == "message" || kind == "story" {
                        try await vault.call("mobile/action/report", "POST", ["target": target, "confirm": kind, "text": reason])
                    } else {
                        try await vault.call("report", "POST", ["target_type": kind, "target_id": target, "reason": reason])
                    }
                    vault.message = "Report sent for review."
                } }
            }
        }
    }
}
