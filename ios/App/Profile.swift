import SwiftUI
import ImageIO
import PhotosUI

// Only request the authenticated projection. Never render an unreviewed website URL.
private struct ProfileArt<Placeholder: View>: View {
    @EnvironmentObject var vault: Vault
    let member: String
    let slot: String
    @ViewBuilder let placeholder: () -> Placeholder
    @State private var photo: UIImage?

    var body: some View {
        Group {
            if let photo { Image(uiImage: photo).resizable().scaledToFill() }
            else { placeholder() }
        }.task(id: member + (member == vault.account.id ? vault.artRevision.uuidString : "")) {
            photo = nil
            guard member.count == 24, member.allSatisfy({ $0.isHexDigit }) else { return }
            let url = "mobile/visual/" + member
            guard let bytes = try? await vault.data(url, query: ["slot":slot]), !Task.isCancelled else { return }
            let size = slot == "avatar" ? 256 : 1200
            let thumbnail = await Task.detached(priority: .utility) { () -> UIImage? in
                guard let source = CGImageSourceCreateWithData(bytes as CFData, nil) else { return nil }
                let options: [CFString:Any] = [kCGImageSourceCreateThumbnailFromImageAlways:true,
                                              kCGImageSourceCreateThumbnailWithTransform:true,
                                              kCGImageSourceThumbnailMaxPixelSize:size]
                guard let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else { return nil }
                return UIImage(cgImage: image)
            }.value
            if !Task.isCancelled { photo = thumbnail }
        }
    }
}

struct MemberPhoto: View {
    let member: String
    let name: String
    let size: CGFloat
    var body: some View {
        ProfileArt(member: member, slot: "avatar") { Initial(name: name, size: size) }
            .frame(width: size, height: size).clipShape(Circle())
            .overlay(Circle().stroke(KV.accent.opacity(0.7), lineWidth: 1))
            .accessibilityHidden(true)
    }
}

struct AccountView: View {
    @EnvironmentObject var vault: Vault
    @Environment(\.dismiss) private var dismiss
    var target = ""
    @State private var profile: Entry?
    @State private var favorites = "—"
    @State private var expanded = false
    @State private var thread: Entry?
    @State private var messaging = false
    @State private var busy = false
    @State private var failed = false
    @State private var choice: PhotosPickerItem?
    @State private var slot = "avatar"
    @State private var selecting = false
    @State private var confirmPhoto = false
    @State private var confirmBlock = false
    private var member: String { target.isEmpty ? vault.account.id : target }
    private var mine: Bool { member == vault.account.id }
    private var user: Entry { profile ?? (mine ? vault.account : Entry([:])) }
    private var name: String { user.text("display_name").isEmpty ? user.text("username") : user.text("display_name") }

    var body: some View {
        Group {
            if mine {
                ScrollView {
                    VStack(spacing: 10) {
                        header
                        ownerMenu.padding(.horizontal, 11)
                    }.frame(maxWidth: 600).padding(.bottom, 24)
                }.refreshable { vault.artRevision = UUID(); await load() }
            } else if let profile {
                if profile.flag("restricted") {
                    ScrollView { header; Label("Private profile", systemImage: "lock").padding() }
                } else {
                    Library(mode: "author", heading: "", author: member, profileHeader: AnyView(header))
                }
            } else if failed { retry }
            else { ProgressView() }
        }
        .foregroundStyle(KV.text).buttonStyle(.plain)
        .background(KV.color(0x02060F).ignoresSafeArea())
        .navigationBarTitleDisplayMode(.inline)
        .navigationDestination(isPresented: $messaging) {
            if let thread { Conversation(thread: thread) }
        }
        .photosPicker(isPresented: $selecting, selection: $choice, matching: .images)
        .onChange(of: choice) { if $0 != nil { confirmPhoto = true } }
        .confirmationDialog("Replace your website " + slot + "?", isPresented: $confirmPhoto, titleVisibility: .visible) {
            Button("Replace " + slot) { if let choice { changeImage(choice) } }
            Button("Cancel", role: .cancel) { choice = nil }
        } message: { Text("The photo will be published on your profile. It appears on iPhone after screening.") }
        .confirmationDialog("Block this member?", isPresented: $confirmBlock) {
            Button("Block", role: .destructive) { vault.perform {
                try await vault.call("users/"+member+"/block")
                dismiss()
            } }
        }
        .task(id: member) { await load() }
    }

    var retry: some View {
        Button("Couldn’t refresh profile. Try again") { Task { await load() } }
            .foregroundStyle(KV.accent).padding()
    }

    var header: some View {
        VStack(alignment: .leading, spacing: 7) {
            MemberPhoto(member: member, name: user.text("username"), size: 80)
                .shadow(color: KV.accent.opacity(0.4), radius: 10)
                .overlay(alignment: .bottomTrailing) {
                    if mine {
                        Menu {
                            Button("Change profile photo") { slot = "avatar"; choice = nil; selecting = true }
                            Button("Change cover") { slot = "cover"; choice = nil; selecting = true }
                        } label: {
                            Image(systemName: "camera.fill").font(.caption).frame(width: 29, height: 29)
                                .background(KV.base, in: Circle()).overlay(Circle().stroke(KV.accent))
                        }.disabled(busy).accessibilityLabel("Change profile artwork")
                    }
                }
            HStack(spacing: 6) {
                Text(name).font(KV.body(name.count > 12 ? 21 : 25, .heavy)).tracking(-0.6)
                    .lineLimit(2).minimumScaleFactor(0.72)
                if user.flag("verified") { Image(systemName: "checkmark.seal.fill").foregroundStyle(KV.accent) }
                Spacer(minLength: 0)
                actions.fixedSize()
            }
            HStack {
                if !mine { Text("@"+user.text("username")) }
                if let date = user.date { Text("Member since "+date.formatted(.dateTime.month(.abbreviated).year())) }
            }.font(KV.body(12)).foregroundStyle(KV.secondary)
            if !mine && !user.flag("restricted") && !user.text("bio").isEmpty { Text(user.text("bio")).font(KV.body(14)) }
            if !user.flag("restricted") { stats }
            if failed { retry }
        }.padding(.horizontal, 12).padding(.top, mine ? 94 : 65)
            .background(alignment: .top) {
                GeometryReader { geo in
                    ProfileArt(member: member, slot: "cover") { Image("ProfileHero").resizable().scaledToFill() }
                        .frame(width: geo.size.width, height: 260).clipped()
                        .overlay(LinearGradient(colors: [.clear, KV.color(0x02060F)], startPoint: .center, endPoint: .bottom))
                        .overlay(LinearGradient(colors: [.black.opacity(0.7), .clear], startPoint: .leading, endPoint: .trailing))
                }.allowsHitTesting(false)
            }
    }

    @ViewBuilder var actions: some View {
        HStack(spacing: 6) {
            if mine {
                NavigationLink { PreferencesView() } label: { Label("Edit Profile", systemImage: "pencil").profileButton() }
                NavigationLink { SettingsView() } label: { Image(systemName: "gearshape").profileButton() }.accessibilityLabel("Settings")
            } else {
                Button(user.flag("is_following") ? "Unfollow" : "Follow") { act {
                    let result = try await vault.call("users/"+member+"/follow")
                    if result.flag("pending") { vault.message = "Follow request sent." }
                    await load()
                } }.profileButton()
                Button { act {
                    let result = try await vault.call("conversations", "POST", ["member_ids":[member]])
                    if result.flag("pending") { vault.message = "Message request sent." }
                    else if !result.id.isEmpty {
                        thread = Entry(["id":result.id,"title":name,"author":member])
                        messaging = true
                    } else { throw Problem("Unable to open conversation.") }
                } } label: { Image(systemName: "message").profileButton() }.accessibilityLabel("Message")
                Menu {
                    ReportLink(kind: "user", target: member)
                    Button("Block", role: .destructive) { confirmBlock = true }
                } label: { Image(systemName: "ellipsis").profileButton() }.accessibilityLabel("Member options")
            }
        }.disabled(busy)
    }

    func act(_ operation: @escaping @MainActor () async throws -> Void) {
        busy = true
        vault.perform { defer { busy = false }; try await operation() }
    }

    func count(_ key: String) -> String { user.raw[key] is Int ? user.count(key).formatted() : "—" }

    func statistic(_ name: String, _ value: String, _ icon: String) -> some View {
        VStack(spacing: 2) {
            Image(systemName: icon).foregroundStyle(KV.accent)
            Text(value).font(KV.body(16, .heavy)).monospacedDigit()
            Text(name).font(KV.body(11)).foregroundStyle(KV.secondary)
        }.frame(maxWidth: .infinity, minHeight: 60)
    }

    var stats: some View {
        HStack(spacing: 0) {
            NavigationLink { Library(mode: "author", heading: "Uploads", author: member) } label: {
                statistic("Uploads", count("media_count"), "play.square")
            }
            if mine {
                Divider().frame(height: 40)
                NavigationLink { Library(mode: "saved", heading: "Favorites") } label: { statistic("Favorites", favorites, "heart") }
            }
            ForEach(["following","followers"], id: \.self) { key in
                Divider().frame(height: 40)
                if mine {
                    NavigationLink { Directory(section: key, heading: key.capitalized) } label: {
                        statistic(key.capitalized, count(key), "person.2")
                    }
                } else { statistic(key.capitalized, count(key), "person.2") }
            }
        }
    }

    var ownerMenu: some View {
        VStack(spacing: 6) {
            NavigationLink { PreferencesView() } label: {
                HStack {
                    Image(systemName: "person").foregroundStyle(KV.accent)
                    VStack(alignment: .leading, spacing: 3) {
                        Text("About Me").font(KV.body(15, .bold))
                        Text(user.text("bio").isEmpty ? "Add a short bio so members know you." : user.text("bio"))
                            .font(KV.body(12)).foregroundStyle(KV.secondary).lineLimit(2)
                    }
                    Spacer()
                    Label("Edit", systemImage: "pencil").profileButton()
                }.padding(12).profileSurface()
            }.padding(.bottom, 7)
            NavigationLink { Library(mode: "author", heading: "My Uploads", author: member) } label: {
                row("My Uploads", "square.and.arrow.up", count("media_count"))
            }
            NavigationLink { Library(mode: "saved", heading: "Favorites") } label: { row("Favorites", "heart", favorites) }
            if vault.enhanced {
                NavigationLink { Library(mode: "history", heading: "Watch History") } label: { row("Watch History", "clock") }
                NavigationLink { Directory(section: "collections", heading: "Collections") } label: { row("Collections", "square.stack.3d.up") }
            }
            ForEach(["following","followers"], id: \.self) { key in
                NavigationLink { Directory(section: key, heading: key.capitalized) } label: {
                    row(key.capitalized, key == "following" ? "person.badge.plus" : "person.2", count(key))
                }
            }
            if vault.enhanced {
                NavigationLink { Directory(section: "blocked", heading: "Block List") } label: { row("Block List", "nosign") }
            }
            Button { withAnimation { expanded.toggle() } } label: { row("Account & Settings", "gearshape", "", expanded) }
            if expanded { extras.padding(.leading, 15) }
        }
    }

    var extras: some View {
        VStack(spacing: 6) {
            NavigationLink { SettingsView() } label: { row("Settings & privacy", "lock") }
            NavigationLink { UploadView() } label: { row("Import", "arrow.down.circle") }
            if vault.admin { NavigationLink { AdminHub() } label: { row("Admin", "shield") } }
            if vault.enhanced {
                ForEach(["liked","scheduled"], id: \.self) { key in
                    NavigationLink { Library(mode: key, heading: key.capitalized) } label: { row(key.capitalized, "photo.stack") }
                }
                NavigationLink { Directory(section: "smart", heading: "Smart collections") } label: { row("Smart collections", "folder") }
                NavigationLink { Directory(section: "searches", heading: "Saved searches") } label: { row("Saved searches", "magnifyingglass") }
            }
        }
    }

    func row(_ label: String, _ icon: String, _ value: String = "", _ open: Bool = false) -> some View {
        HStack(spacing: 12) {
            Image(systemName: icon).foregroundStyle(KV.accent).frame(width: 22)
            Text(label).font(KV.body(14, .semibold))
            Spacer()
            Text(value).font(KV.body(12)).foregroundStyle(KV.secondary)
            Image(systemName: open ? "chevron.down" : "chevron.right").font(.caption)
        }.padding(.horizontal, 12).frame(minHeight: 44).profileSurface()
    }

    func changeImage(_ selected: PhotosPickerItem) {
        act {
            defer { choice = nil }
            guard let file = try await selected.loadTransferable(type: LibrarySelection.self) else {
                throw Problem("Couldn’t import this photo.")
            }
            defer { withExtendedLifetime(file) {} }
            let limit = slot == "avatar" ? 5 : 12
            let photo = try await ChatFile.load(file.url)
            guard photo.data.count <= limit * 1024 * 1024 else { throw Problem("Choose a photo under \(limit) MB.") }
            let mime = file.url.pathExtension == "png" ? "image/png" : "image/jpeg"
            let boundary = UUID().uuidString
            var body = Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"\(photo.name)\"\r\nContent-Type: \(mime)\r\n\r\n".utf8)
            body.append(photo.data)
            body.append(Data("\r\n--\(boundary)--\r\n".utf8))
            _ = try await vault.data("auth/"+slot, "POST", bytes: body, contentType: "multipart/form-data; boundary="+boundary)
            vault.artRevision = UUID()
            await load()
        }
    }

    @MainActor func load() async {
        failed = false
        do {
            let username: String
            if mine { username = vault.account.text("username") }
            else {
                guard let person = try await vault.rows("mobile/list/profile", ["target":member]).first,
                      person.id == member else { throw Problem("Unavailable profile") }
                username = person.title
            }
            guard !username.isEmpty, !username.contains("/") else { throw Problem("Unknown member") }
            let result = try await vault.call("users/"+username, "GET")
            try Task.checkCancellation()
            guard result.id == member else { throw Problem("Account changed") }
            profile = result
            if mine, let saved = try? await vault.rows("saved", ["limit":"200"]) {
                favorites = saved.count == 200 ? "200+" : saved.count.formatted()
            }
        } catch {
            if !Task.isCancelled { profile = nil; failed = true }
        }
    }
}

private extension View {
    func profileSurface() -> some View {
        background(LinearGradient(colors: [KV.color(0x092047), KV.color(0x040E23)],
                                  startPoint: .leading, endPoint: .trailing), in: RoundedRectangle(cornerRadius: 11))
            .overlay(RoundedRectangle(cornerRadius: 11).stroke(KV.accent.opacity(0.48)))
    }
    func profileButton() -> some View {
        font(KV.body(12, .semibold)).padding(.horizontal, 9).frame(minHeight: 32).profileSurface()
    }
}
