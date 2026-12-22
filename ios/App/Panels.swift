import SwiftUI

struct Surface<Content: View>: View {
    let heading: String
    let content: Content
    init(_ heading: String, @ViewBuilder content: () -> Content) {
        self.heading = heading
        self.content = content()
    }
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                if !heading.isEmpty {
                    Text(heading).font(KV.body(33, .heavy)).tracking(-0.8)
                }
                content
            }.padding(18).frame(maxWidth: 600, alignment: .leading).frame(maxWidth: .infinity)
        }.foregroundStyle(KV.text).background(KV.bg.ignoresSafeArea())
            .navigationBarTitleDisplayMode(.inline)
    }
}

struct GroupCard<Content: View>: View {
    let name: String
    let content: Content
    init(_ name: String, @ViewBuilder content: () -> Content) {
        self.name = name
        self.content = content()
    }
    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(name).font(KV.body(18, .bold)).tracking(-0.5).foregroundStyle(KV.text).padding(.leading, 3)
            VStack(alignment: .leading, spacing: 16) { content }
                .frame(maxWidth: .infinity, alignment: .leading).padding(16).panel(18)
        }
    }
}

struct Shortcut: View {
    let title: String
    let icon: String
    init(_ title: String, _ icon: String) { self.title = title; self.icon = icon }
    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: icon).foregroundStyle(KV.accent).frame(width: 34, height: 34)
                .background(KV.accent.opacity(0.13), in: RoundedRectangle(cornerRadius: 11))
            Text(title).font(KV.body(15, .semibold)).foregroundStyle(KV.text)
            Spacer()
            Image(systemName: "chevron.right").font(.caption).foregroundStyle(KV.muted)
        }.frame(minHeight: 44).contentShape(Rectangle())
    }
}

struct AdminHub: View {
    @EnvironmentObject var vault: Vault
    var body: some View {
        Surface("Admin") {
            if vault.admin {
                GroupCard("Moderation") {
                    link("reports", "Open reports", "flag")
                    link("users", "Manage members", "person.2")
                    if vault.enhanced {
                        link("media", "Media approvals", "photo.stack")
                        link("stories", "Story approvals", "book")
                        link("audit", "Activity log", "clock.arrow.circlepath")
                    }
                }
                if !vault.enhanced {
                    Text("Using the web moderation API. Media review, warnings, temporary suspensions, account deletion and the activity log need the updated server.")
                        .font(KV.body(13)).foregroundStyle(KV.secondary)
                }
            } else { Text("Administrator access required.") }
        }
    }
    func link(_ key: String, _ title: String, _ icon: String) -> some View {
        NavigationLink { Directory(section: key, heading: title, staff: true) } label: { Shortcut(title, icon) }
    }
}

struct AccountView: View {
    @EnvironmentObject var vault: Vault
    var body: some View {
        Surface("") {
            HStack {
                Text("Profile").font(KV.body(26, .heavy))
                Spacer()
                Button { vault.tab = "Settings" } label: {
                    Image(systemName: "gearshape").font(.title3).frame(width: 44, height: 44).panel(14)
                }.accessibilityLabel("Settings")
            }
            VStack(spacing: 8) {
                Initial(name: vault.account.text("username"), size: 86)
                Text(vault.account.text("display_name")).font(KV.body(22, .bold))
                Text("@"+vault.account.text("username")).foregroundStyle(KV.secondary)
                if !vault.account.text("bio").isEmpty { Text(vault.account.text("bio")) }
                HStack {
                    ForEach(["followers", "following"], id: \.self) { name in
                        NavigationLink { Directory(section: name, heading: name.capitalized) } label: {
                            Text(name.capitalized).pill()
                        }
                    }
                }.padding(.top, 6)
            }.frame(maxWidth: .infinity).padding(22)
                .background {
                    Image("ArchiveKnot").resizable().scaledToFill().opacity(0.4)
                        .overlay(LinearGradient(colors: [.clear, KV.base], startPoint: .top, endPoint: .bottom))
                        .accessibilityHidden(true)
                }.clipped().panel(24, glow: true)
            GroupCard("My archive") {
                NavigationLink { Library(mode: "author", heading: "My posts", author: vault.account.id) } label: {
                    Shortcut("My posts", "photo.stack")
                }
                NavigationLink { Library(mode: "saved", heading: "Saved") } label: { Shortcut("Saved", "bookmark") }
                if vault.enhanced {
                    ForEach(["liked","history","scheduled"], id: \.self) { name in
                        NavigationLink { Library(mode: name, heading: name.capitalized) } label: {
                            Shortcut(name.capitalized, name == "liked" ? "heart" : "clock")
                        }
                    }
                    ForEach(["collections","smart","searches"], id: \.self) { name in
                        let title = name == "smart" ? "Smart collections" : (name == "searches" ? "Saved searches" : "Private collections")
                        NavigationLink { Directory(section: name, heading: title) } label: { Shortcut(title, "folder") }
                    }
                }
            }
            if vault.admin { Button { vault.tab = "Admin" } label: { Shortcut("Admin", "shield.fill") } }
        }
    }
}
