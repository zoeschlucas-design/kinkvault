import SwiftUI

struct MainTabs: View {
    @EnvironmentObject var vault: Vault
    @AppStorage("first") var first = "Home"
    @AppStorage("reverse") var reverse = false
    @AppStorage("theme") var theme = "Night"
    @State private var drawer = false
    @State private var path = NavigationPath()
    let tabs = ["Home", "Explore", "Archive", "AI Search", "Uploads", "Messages", "More"]
    let icons = ["Home", "Compass", "Archive", "", "PlusSquare", "MessageCircle", "Menu"]
    var background: Color { theme == "Midnight" ? .black : (theme == "Ocean" ? KV.color(0x043B50) : KV.bg) }

    var body: some View {
        NavigationStack(path: $path) {
            content
                .environment(\.font, KV.body(14))
                .toolbar(.hidden, for: .navigationBar)
                .safeAreaInset(edge: .top, spacing: 0) { header }
                .id(vault.tab)
        }
        .safeAreaInset(edge: .bottom, spacing: 0) { bar }
        .onChange(of: vault.tab) { _ in path = NavigationPath() }
        .sheet(isPresented: $drawer) { drawerContent.presentationDetents([.large]).presentationDragIndicator(.visible) }
        .onAppear { vault.tab = first }
        .task {
            while !Task.isCancelled {
                if let info = try? await vault.call("notifications/unread-count", "GET") {
                    vault.unread = info.raw["count"] as? Int ?? 0
                }
                if let info = try? await vault.call("conversations-unread/count", "GET") {
                    vault.chats = info.raw["unread"] as? Int ?? 0
                }
                do { try await Task.sleep(nanoseconds: 30_000_000_000) } catch { break }
            }
        }
    }

    @ViewBuilder var content: some View {
        switch vault.tab {
        case "Explore": Library(mode: "explore", heading: "Explore")
        case "Archive": Library(mode: "archive", heading: "Archive")
        case "AI Search": Library(mode: "ai", heading: "AI Search")
        case "Uploads", "Create": UploadView()
        case "Messages", "Inbox": Directory(section: "inbox", heading: "Messages")
        case "Profile": AccountView()
        case "Settings": SettingsView()
        case "Admin": AdminHub()
        case "Saved": Library(mode: "saved", heading: "Saved")
        case "Stories": Library(mode: "stories", heading: "Stories")
        case "Members": Directory(section: "people", heading: "Members")
        case "Notifications": Directory(section: "notifications", heading: "Notifications")
        default: Library(mode: "home", heading: "Home")
        }
    }

    var header: some View {
        HStack(spacing: 7) {
            Button { drawer = true } label: { KV.icon("Menu", 22).frame(width: 36, height: 44) }.accessibilityLabel("More")
            Button { vault.tab = "Home" } label: {
                HStack(spacing: 1) {
                    Text("K").font(KV.body(32, .black)).foregroundStyle(KV.primary)
                        .shadow(color: KV.accent.opacity(0.6), radius: 6)
                    Text("inkVault").font(KV.body(21, .heavy)).tracking(-0.6)
                }.lineLimit(1).minimumScaleFactor(0.7)
            }
            Spacer(minLength: 0)
            Button { vault.locked = true } label: { KV.icon("Lock", 18).frame(width: 29, height: 44) }
                .accessibilityLabel("Quick lock")
            Button { vault.tab = "Explore" } label: { KV.icon("Search", 20).frame(width: 32, height: 44) }
                .accessibilityLabel("Search the archive")
            Button { vault.tab = "Notifications" } label: {
                KV.icon("Bell", 20).frame(width: 36, height: 44).overlay(alignment: .topTrailing) { badge(vault.unread) }
            }.accessibilityLabel("Notifications")
            Button { vault.tab = "Profile" } label: { Initial(name: vault.account.text("username"), size: 38) }
                .accessibilityLabel("Your profile")
        }.buttonStyle(.plain).foregroundStyle(KV.text).padding(.horizontal, 12).frame(height: 56)
            .background(background).overlay(alignment: .bottom) { KV.rim.frame(height: 1) }
    }

    var bar: some View {
        HStack(spacing: 1) {
            ForEach(reverse ? Array(tabs.indices.reversed()) : Array(tabs.indices), id: \.self) { i in
                Button {
                    if tabs[i] == "More" { drawer = true }
                    else { path = NavigationPath(); vault.tab = tabs[i] }
                } label: {
                    if i == 3 {
                        Text("K").font(KV.body(30, .black)).foregroundStyle(KV.color(0x4FB0FF))
                            .frame(maxWidth: 60, minHeight: 46)
                            .background(RadialGradient(colors: [KV.color(0x12407F), KV.color(0x071A3A)],
                                center: .top, startRadius: 2, endRadius: 42), in: Capsule())
                            .overlay(Capsule().stroke(KV.color(0x4FB0FF), lineWidth: 1.5))
                            .shadow(color: KV.accent.opacity(0.7), radius: 9)
                    } else {
                        VStack(spacing: 3) {
                            KV.icon(icons[i])
                            Text(tabs[i]).font(KV.body(10, .medium)).lineLimit(1).minimumScaleFactor(0.68)
                        }.frame(maxWidth: .infinity, minHeight: 50)
                            .foregroundStyle(vault.tab == tabs[i] ? KV.accent : KV.color(0xC9D6EA))
                            .overlay(alignment: .topTrailing) { if i == 5 { badge(vault.chats) } }
                    }
                }.accessibilityLabel(tabs[i]).buttonStyle(.plain)
            }
        }.padding(.horizontal, 4).padding(.vertical, 6)
            .background(KV.base.ignoresSafeArea(edges: .bottom))
            .overlay(alignment: .top) { KV.accent.opacity(0.45).frame(height: 1) }
            .shadow(color: KV.accent.opacity(0.15), radius: 10, y: -4)
    }

    @ViewBuilder func badge(_ count: Int) -> some View {
        if count > 0 {
            Text(count > 99 ? "99+" : String(count)).font(.caption2.bold()).foregroundStyle(.white)
                .padding(3).background(.red, in: Capsule())
        }
    }

    var drawerContent: some View {
        Surface("More") {
            GroupCard("Account") {
                route("Profile", "person.crop.circle")
                route("Settings", "gearshape")
                if vault.admin { route("Admin", "shield.fill") }
                Button { drawer = false; vault.locked = true } label: { Shortcut("Quick lock", "lock") }
            }
            GroupCard("Browse") {
                route("Saved", "bookmark")
                route("Stories", "book")
                route("Members", "person.2")
                route("Notifications", "bell")
                route("Messages", "bubble.left.and.bubble.right")
                route("Archive", "archivebox")
            }
            Button("Log out", role: .destructive) { drawer = false; vault.signOut() }
                .frame(maxWidth: .infinity, minHeight: 44)
        }.padding(.top, 12).background(KV.bg).preferredColorScheme(.dark)
    }
    func route(_ title: String, _ icon: String) -> some View {
        Button {
            drawer = false
            path = NavigationPath()
            vault.tab = title
        } label: { Shortcut(title, icon) }
    }
}

struct Initial: View {
    let name: String
    let size: CGFloat
    var body: some View {
        Text(name.prefix(1).uppercased()).font(KV.body(size * 0.43, .bold)).foregroundStyle(.white)
            .frame(width: size, height: size).background(KV.primary, in: Circle()).overlay(Circle().stroke(KV.rim))
    }
}
