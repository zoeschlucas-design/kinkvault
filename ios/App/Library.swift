import SwiftUI
import AVKit

struct Library: View {
    @EnvironmentObject var vault: Vault
    let mode: String
    let heading: String
    var author = ""
    var collection = ""
    var search = ""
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
                controls
                if !error.isEmpty {
                    Text(error).foregroundStyle(KV.secondary)
                    Button("Try again") { Task { await load() } }.pill()
                } else if loading { ProgressView().frame(maxWidth: .infinity) }
                else if items.isEmpty && (mode != "ai" || !query.isEmpty) {
                    Text("No matching items").foregroundStyle(KV.muted)
                }
                if grid && ["archive", "explore", "ai"].contains(mode) {
                    LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 12) {
                        ForEach(items) { item in
                            Button { selected = item } label: {
                                Preview(item: item, playing: false).padding(8).panel(16)
                            }.buttonStyle(.plain)
                        }
                    }
                } else {
                    ForEach(items) { item in
                        VStack(spacing: 10) {
                            HStack(spacing: 12) {
                                Initial(name: item.detail, size: 44)
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(item.detail).font(KV.body(15, .bold))
                                    Text("@"+item.detail).foregroundStyle(KV.muted).font(KV.body(13))
                                }.lineLimit(1)
                                Spacer()
                                if item.url != nil {
                                    Button { save(item) } label: {
                                        KV.icon("Bookmark", 19).foregroundStyle(vault.savedIDs.contains(item.id) ? KV.accent : KV.muted)
                                    }.accessibilityLabel("Save")
                                }
                            }
                            Button { selected = item } label: { Preview(item: item, playing: false) }.buttonStyle(.plain)
                            Divider()
                            if mode == "scheduled" { Text(item.text("scheduled")).font(.caption) }
                            PostActions(item: item, collection: mode == "collection" ? collection : "", scheduled: mode == "scheduled", inGallery: false) {
                                await load()
                            }
                        }.padding(12).panel(16)
                    }
                }
                if more { Button("Load more") { Task { await load(append: true) } }.pill().disabled(loading) }
            }.frame(maxWidth: 580).padding(.horizontal, 14).padding(.vertical, 12).frame(maxWidth: .infinity)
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
        .refreshable { await load() }
        .fullScreenCover(item: $selected, onDismiss: { Task { await load() } }) { item in
            Gallery(items: items, initial: item.id)
        }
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
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(["For You","Explore","Members","Archive"], id: \.self) { page in
                        Button { if page == "For You" { following = false; Task { await load() } }
                            else { vault.tab = page } } label: { Text(page).pill(page == "For You") }
                    }
                }
            }
            VStack(alignment: .leading, spacing: 10) {
                Text("Share with the community").font(KV.body(18, .bold))
                Text("Upload a photo or video, or import from a link.").foregroundStyle(KV.secondary)
                HStack(spacing: 8) {
                    Button { vault.tab = "Uploads" } label: {
                        HStack { KV.icon("ImagePlus", 17); Text("Upload media") }.primary()
                    }
                    NavigationLink { LinkImport() } label: {
                        HStack { KV.icon("Link2", 17); Text("Import link") }.pill()
                    }
                }.lineLimit(1).minimumScaleFactor(0.75)
            }.padding(16).panel(16)
            VStack(alignment: .leading, spacing: 12) {
                Text(following ? "Following" : "Community feed").font(KV.body(22, .bold)).tracking(-0.7)
                HStack {
                    ForEach(["All posts","Following"], id: \.self) { page in
                        Button { following = page == "Following"; Task { await load() } } label: { Text(page).pill(following == (page == "Following")) }
                    }
                }
            }
        } else if mode == "archive" {
            Text("Archive").font(KV.body(28, .heavy))
            HStack {
                Menu {
                    Button("All time") { month = ""; Task { await load() } }
                    ForEach(months.indices, id: \.self) { index in
                        let entry = months[index]
                        let key = String(format: "%04d-%02d", entry.raw["year"] as? Int ?? 0, entry.raw["month"] as? Int ?? 0)
                        Button(key) { month = key; Task { await load() } }
                    }
                } label: { Text(month.isEmpty ? "All time" : month).pill() }
                Spacer()
                Button { grid.toggle() } label: { KV.icon(grid ? "List" : "LayoutGrid") }
                Button { sort = sort == "asc" ? "new" : "asc"; Task { await load() } } label: { KV.icon("ArrowDownUp") }
            }
            searchBar
        } else if mode == "explore" || mode == "ai" {
            VStack(alignment: .leading, spacing: 8) {
                Text(heading).font(KV.body(28, .heavy)).tracking(-1)
                Text(mode == "ai" ? "Describe the scene, gear or vibe you're after." : "Discover new content, creators, and collections.")
                    .foregroundStyle(KV.secondary).frame(maxWidth: 245, alignment: .leading)
            }.padding(.top, 48).padding(.bottom, 16).frame(maxWidth: .infinity, alignment: .leading)
                .background(RadialGradient(colors: [KV.accent.opacity(0.25), .clear], center: .topTrailing, startRadius: 2, endRadius: 220))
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

    var searchBar: some View {
        HStack {
            TextField("Search the archive", text: $query).field().onSubmit { Task { await load() } }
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
        if mode == "ai" && query.isEmpty { items = []; more = false; return }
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
            items = append ? items + result.filter { next in !items.contains { $0.id == next.id } } : result
            for item in result {
                if item.flag("saved") { vault.savedIDs.insert(item.id) }
                else { vault.savedIDs.remove(item.id) }
            }
            more = result.count == 30 && mode != "home" && mode != "ai"
        } catch { if !Task.isCancelled && generation == id { self.error = error.localizedDescription } }
    }
}

struct Preview: View {
    let item: Entry
    let playing: Bool
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if !item.text("body").isEmpty {
                Text(item.title).font(.title2.bold())
                Text(item.text("body")).lineLimit(playing ? nil : 4)
            } else if let url = item.url {
                if item.text("kind") == "video" {
                    if playing { Movie(url: url).frame(minHeight: 260) }
                    else {
                        Image(systemName: "play.circle.fill").font(.system(size: 48))
                            .frame(maxWidth: .infinity, minHeight: 180).background(Color.indigo.opacity(0.2))
                    }
                } else {
                    AsyncImage(url: url) { phase in
                        switch phase {
                        case .success(let image): image.resizable().scaledToFit()
                        case .empty: ProgressView().frame(maxWidth: .infinity, minHeight: 150)
                        default: RopeCard()
                        }
                    }
                }
                Text(item.title).font(.headline)
            } else { RopeCard() }
            if playing { Text(item.detail).font(.caption).foregroundStyle(.secondary) }
        }.frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct Movie: View {
    let url: URL
    @State private var player: AVPlayer?
    var body: some View {
        VideoPlayer(player: player)
            .onAppear { player = AVPlayer(url: url) }
            .onDisappear { player?.pause(); player = nil }
    }
}

struct Gallery: View {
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
                        VStack {
                            Preview(item: item, playing: current == item.id)
                                .onTapGesture(count: 2) {
                                    if item.url != nil { vault.perform {
                                        try await vault.call("mobile/action/favourite", "POST", ["target": item.id])
                                        vault.savedIDs.insert(item.id)
                                        UINotificationFeedbackGenerator().notificationOccurred(.success)
                                    } }
                                }
                            PostActions(item: item)
                        }.padding()
                    }.tag(item.id)
                }
            }.tabViewStyle(.page(indexDisplayMode: .automatic))
            .toolbar {
                Button("Done") { dismiss() }
                Button("Lock") { vault.locked = true }
            }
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
    @State private var liked: Bool?
    @State private var busy = false
    var story: Bool { item.text("kind") == "story" }

    var body: some View {
        HStack(spacing: 18) {
            if item.url != nil || !item.text("body").isEmpty {
                Button { toggle("like") } label: {
                    HStack(spacing: 4) {
                        Image(systemName: (liked ?? item.flag("liked")) ? "heart.fill" : "heart")
                        Text(String(item.raw["likes"] as? Int ?? 0))
                    }
                }.accessibilityLabel("Like")
                if !story {
                    if inGallery { Button { toggle("save") } label: {
                        Image(systemName: vault.savedIDs.contains(item.id) ? "bookmark.fill" : "bookmark")
                    }.accessibilityLabel("Save") }
                    NavigationLink { Directory(section: "comments", heading: "Comments", target: item.id) } label: { Image(systemName: "bubble.left") }
                    Button { adding = true } label: { Image(systemName: "folder.badge.plus") }
                        .accessibilityLabel("Add to collection")
                }
            }
            Spacer()
            if !vault.enhanced && item.flag("saved") {
                Button("Remove bookmark") { vault.perform {
                    try await vault.call("media/"+item.id+"/save")
                    await reload()
                } }
            }
            if !item.text("author").isEmpty && vault.enhanced {
                NavigationLink("Profile") { Directory(section: "profile", heading: "Profile", target: item.text("author")) }
            }
            Menu {
                ReportLink(kind: story ? "story" : "media", target: item.id)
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
        }.frame(minHeight: 44).buttonStyle(.borderless).disabled(busy)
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
            if action == "like" { liked = result.flag("liked") }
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
    var body: some View {
        Menu("Report") {
            ForEach(["Sensitive content", "Harassment", "Spam", "Rights violation", "Other safety concern"], id: \.self) { reason in
                Button(reason) { vault.perform {
                    if kind == "message" || kind == "story" {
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
