import SwiftUI

struct MainTabs: View {
    @EnvironmentObject var vault: Vault
    @AppStorage("first") var first = "Home"
    @AppStorage("reverse") var reverse = false
    @AppStorage("theme") var theme = "Night"
    @State private var drawer = false
    @State private var path = NavigationPath()
    let tabs = ["Home", "Explore", "Archive", "AI Search", "Uploads", "Messages", "More"]
    let icons = ["Home", "Compass", "Archive", "Sparkles", "PlusSquare", "MessageCircle", "Menu"]
    var background: Color { theme == "Midnight" ? .black : (theme == "Ocean" ? KV.color(0x043B50) : KV.bg) }

    var body: some View {
        NavigationStack(path: $path) {
            VStack(spacing: 0) {
                header
                content
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .id(vault.tab)
                bar
            }
            .background(background.ignoresSafeArea())
            .environment(\.font, KV.body(15))
            .toolbar(.hidden, for: .navigationBar)
        }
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
        HStack(spacing: 2) {
            Button { vault.tab = "Home" } label: { Wordmark() }
            Spacer()
            Button { vault.locked = true } label: { KV.icon("Lock", 21).frame(width: 44, height: 44) }
                .accessibilityLabel("Quick lock")
            Button { vault.tab = "Explore" } label: { KV.icon("Search", 21).frame(width: 44, height: 44) }.accessibilityLabel("Search")
            Button { vault.tab = "Notifications" } label: {
                KV.icon("Bell", 22).frame(width: 44, height: 44).overlay(alignment: .topTrailing) { badge(vault.unread) }
            }.accessibilityLabel("Notifications")
            Button { vault.tab = "Profile" } label: { MemberPhoto(member: vault.account.id, name: vault.account.text("username"), size: 36).frame(width: 44, height: 44) }
                .accessibilityLabel("Your profile")
        }.buttonStyle(.plain).foregroundStyle(KV.text).padding(.horizontal, 16).frame(minHeight: 58)
    }

    var bar: some View {
        HStack(spacing: 0) {
            ForEach(reverse ? Array(tabs.indices.reversed()) : Array(tabs.indices), id: \.self) { i in
                let selected = tabs[i] == vault.tab || (i == 6 && !tabs.contains(vault.tab))
                Button {
                    if i == 6 { drawer = true }
                    else { path = NavigationPath(); vault.tab = tabs[i] }
                } label: {
                    VStack(spacing: 4) {
                        KV.icon(icons[i], i == 3 ? 25 : 21)
                            .frame(width: 34, height: 28)
                            .background {
                                if i == 3 {
                                    Circle().fill(KV.primary).frame(width: 36, height: 36)
                                        .shadow(color: KV.accent.opacity(0.55), radius: 9)
                                }
                            }
                            .overlay(alignment: .topTrailing) {
                                if i == 5 { badge(vault.chats).offset(x: 6, y: -5) }
                            }
                        Text(tabs[i]).font(KV.body(10, .semibold)).lineLimit(1).minimumScaleFactor(0.75)
                    }.foregroundStyle(selected ? KV.accent : KV.text)
                        .frame(maxWidth: .infinity, minHeight: 60).contentShape(Rectangle())
                }.accessibilityLabel(tabs[i]).buttonStyle(.plain)
                    .accessibilityAddTraits(selected ? .isSelected : [])
            }
        }.padding(.horizontal, 4).background(KV.color(0x050E20))
            .overlay(alignment: .top) { Rectangle().fill(KV.accent.opacity(0.42)).frame(height: 1) }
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
                route("AI Search", "sparkles")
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
        let tones = [0x385DDB, 0x00879F, 0x3454AC, 0x5450CE, 0x006AFF]
        let index = name.lowercased().utf8.reduce(0) { ($0 + Int($1)) % tones.count }
        let hue = KV.color(tones[index])
        return Text(name.prefix(1).uppercased()).font(.system(size: size * 0.44, weight: .semibold)).foregroundStyle(.white)
            .frame(width: size, height: size)
            .background(LinearGradient(colors: [hue, hue.opacity(0.45), KV.base], startPoint: .topLeading, endPoint: .bottomTrailing), in: Circle())
            .overlay(Circle().stroke(KV.edge, lineWidth: 1))
            .accessibilityHidden(true)
    }
}

struct Wordmark: View {
    var body: some View {
        HStack(spacing: 0) {
            Text("K").foregroundStyle(KV.primary)
            Text("inkVault").foregroundStyle(KV.text)
        }.font(KV.body(26, .black)).tracking(-1.3).lineLimit(1).minimumScaleFactor(0.68)
            .accessibilityElement(children: .ignore).accessibilityLabel("KinkVault")
    }
}
