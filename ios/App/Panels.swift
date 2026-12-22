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
            HStack(spacing: 8) {
                Capsule().fill(KV.primary).frame(width: 3, height: 16)
                Text(name).font(KV.body(17,.bold)).tracking(-0.4)
            }.padding(.leading, 3)
            VStack(alignment: .leading, spacing: 12) { content }
                .frame(maxWidth: .infinity, alignment: .leading).padding(14).panel(16, glow: true)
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
        Surface("") {
            if vault.admin {
                SectionBanner(title: "Admin", subtitle: "Moderation and account management")
                    .padding(.horizontal, -18).padding(.top, -18)
                if vault.enhanced { ScanSummary() }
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

private struct ScanSummary: View {
    @EnvironmentObject var vault: Vault
    @State private var states: [Entry] = []
    @State private var loading = false
    @State private var failed = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Label("Media screening", systemImage: "shield.lefthalf.filled").font(KV.body(17,.bold))
                Spacer()
                if loading { ProgressView() }
                else {
                    Button { Task { await refresh() } } label: {
                        Image(systemName: "arrow.clockwise").frame(width: 44,height: 44)
                    }.accessibilityLabel("Refresh scan counts")
                }
            }
            if failed {
                Text("Scan counts unavailable. Tap refresh to retry.").font(.footnote)
            } else if !states.isEmpty {
                LazyVGrid(columns: [GridItem(.adaptive(minimum: 95))], alignment: .leading, spacing: 12) {
                    ForEach(states) { state in
                        VStack(alignment: .leading, spacing: 4) {
                            Text(state.count("count").formatted()).font(KV.body(21,.bold)).monospacedDigit()
                                .foregroundStyle(state.id == "review" ? Color.orange : KV.accent)
                            Text(state.id == "explicit" ? "Web only" : state.title.capitalized)
                                .font(KV.body(12)).foregroundStyle(KV.secondary)
                        }.frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
                Text("Includes previous revisions and attachment scans.").font(.caption).foregroundStyle(KV.muted)
            }
        }.padding(16).panel(18, glow: true).task { await refresh() }
    }

    @MainActor func refresh() async {
        guard vault.admin, vault.enhanced, !loading else { return }
        loading = true
        defer { loading = false }
        do {
            states = try await vault.rows("mobile/admin/scans")
            failed = false
        } catch { failed = !Task.isCancelled }
    }
}
