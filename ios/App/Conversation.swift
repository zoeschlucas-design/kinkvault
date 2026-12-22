import SwiftUI
import PhotosUI

struct Composer: View {
    let prompt: String
    @Binding var draft: String
    let sending: Bool
    var attach: (() -> Void)? = nil
    var hasFile = false
    let send: () -> Void
    @FocusState private var focused: Bool
    var empty: Bool { draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }

    var tooLong: Bool { draft.unicodeScalars.count > 4000 }

    var body: some View {
        HStack(alignment: .bottom, spacing: 10) {
            if let attach {
                Button(action: attach) {
                    Image(systemName: "plus.circle.fill").font(.title).foregroundStyle(KV.accent)
                        .frame(width: 38, height: 46)
                }.disabled(sending).accessibilityLabel("Attach photo, video or file")
            }
            TextField(prompt, text: $draft, axis: .vertical)
                .focused($focused).lineLimit(1...5).font(.body)
                .padding(.horizontal, 16).padding(.vertical, 11)
                .frame(maxWidth: .infinity, minHeight: 46, alignment: .leading)
                .background(KV.panel, in: RoundedRectangle(cornerRadius: 23))
                .overlay(RoundedRectangle(cornerRadius: 23).stroke(focused ? KV.accent : KV.rim))
                .contentShape(Rectangle()).onTapGesture { focused = true }
                .accessibilityIdentifier("composer.input")
            Button(action: send) {
                ZStack {
                    Circle().fill(KV.primary)
                    if sending { ProgressView().tint(.white) }
                    else { Image(systemName: "arrow.up").font(.title3.bold()).foregroundStyle(.white) }
                }.frame(width: 46, height: 46)
            }.buttonStyle(.plain).disabled(sending || (empty && !hasFile) || tooLong).opacity(empty && !hasFile ? 0.62 : 1)
                .accessibilityLabel("Send").accessibilityIdentifier("composer.send")
        }.padding(.horizontal, 16).padding(.vertical, 10)
            .background(.ultraThinMaterial).overlay(alignment: .top) { Divider() }
            .overlay(alignment: .top) {
                if tooLong {
                    Text("Over 4,000 characters").font(.caption).foregroundStyle(.orange)
                        .padding(6).background(KV.base, in: Capsule()).offset(y: -26)
                }
            }
            .toolbar {
                ToolbarItemGroup(placement: .keyboard) {
                    Spacer()
                    Button("Done") { focused = false }
                }
            }
    }
}

struct Conversation: View {
    @EnvironmentObject var vault: Vault
    let thread: Entry
    @State private var items: [Entry] = []
    @State private var draft = ""
    @State private var sending = false
    @State private var attachment: ChatFile?
    @State private var photo: PhotosPickerItem?
    @State private var picking = false
    @State private var photos = false
    @State private var files = false
    @State private var preparing = false
    @State private var reads: [Entry] = []
    @State private var lastSignal = Date.distantPast
    @State private var lastReadID = ""
    @State private var loading = true
    @State private var error = ""
    @State private var generation = 0
    @State private var atBottom = true
    @State private var jump = 0
    @Environment(\.scenePhase) private var phase

    var body: some View {
        VStack(spacing: 0) {
            timeline
            if !error.isEmpty {
                HStack {
                    Text(error).font(.footnote)
                    Spacer()
                    Button("Refresh") { Task { await refresh() } }
                }.padding(12).background(KV.panel)
            }
            if let attachment {
                HStack {
                    Label(attachment.name, systemImage: "paperclip").lineLimit(1)
                    Spacer()
                    Button("Remove") { self.attachment = nil }.disabled(sending)
                }.font(.footnote).padding(.horizontal, 18).padding(.vertical, 8)
            }
            if preparing { ProgressView("Preparing attachment…") }
            if !typing.isEmpty {
                Text(typing + " typing…").font(KV.body(13, .semibold)).foregroundStyle(KV.accent)
                    .frame(maxWidth: .infinity, alignment: .leading).padding(.horizontal, 18)
            }
            Composer(prompt: "Message", draft: $draft, sending: sending || preparing,
                     attach: { picking = true }, hasFile: attachment != nil, send: send)
                .fixedSize(horizontal: false, vertical: true).layoutPriority(1)
        }
        .background(KV.bg.ignoresSafeArea())
        .confirmationDialog("Attach up to 25 MB", isPresented: $picking, titleVisibility: .visible) {
            Button("Photo Library") { photos = true }
            Button("Browse Files") { files = true }
        }
        .photosPicker(isPresented: $photos, selection: $photo, matching: .any(of: [.images, .videos]))
        .onChange(of: photo) { choice in
            guard let choice else { return }
            prepare {
                guard let selected = try await choice.loadTransferable(type: LibrarySelection.self) else {
                    throw Problem("Unable to open that selection.")
                }
                defer { withExtendedLifetime(selected) {} }
                return try await ChatFile.load(selected.url)
            }
        }
        .fileImporter(isPresented: $files, allowedContentTypes: ChatFile.allowed) { result in
            prepare { try await ChatFile.load(result.get()) }
        }
        .onChange(of: draft) { text in signal(!text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty) }
        .onChange(of: phase) { if $0 != .active { signal(false); reads = [] } }
        .onDisappear { signal(false) }
        .onChange(of: atBottom) { if $0 { Task { await acknowledge() } } }
        .navigationBarTitleDisplayMode(.inline)
        .toolbar(.visible, for: .navigationBar)
        .toolbarBackground(KV.base, for: .navigationBar).toolbarBackground(.visible, for: .navigationBar)
        .toolbar {
            ToolbarItem(placement: .principal) {
                HStack(spacing: 9) {
                    Initial(name: thread.title, size: 34)
                    Text(thread.title).font(KV.body(17, .bold)).lineLimit(1)
                }
            }
            ToolbarItem(placement: .navigationBarTrailing) {
                Menu {
                    if vault.enhanced && !thread.text("author").isEmpty {
                        NavigationLink("View profile") {
                            Directory(section: "profile", heading: "Profile", target: thread.text("author"))
                        }
                    }
                    Button("Refresh") { Task { await refresh() } }
                    Button("Quick lock") { vault.locked = true }
                } label: { Image(systemName: "ellipsis") }.accessibilityLabel("Conversation options")
            }
        }
        .task {
            await refresh()
            while !Task.isCancelled {
                do { try await Task.sleep(nanoseconds: 2_500_000_000) } catch { return }
                if !sending && phase == .active && !vault.locked { await refresh() }
            }
        }
    }

    var timeline: some View {
        ScrollViewReader { reader in
            GeometryReader { box in
                ScrollView {
                    LazyVStack(spacing: 6) {
                        if loading { ProgressView().padding() }
                        else if items.isEmpty && error.isEmpty {
                            Text("Start the conversation").foregroundStyle(KV.secondary).padding()
                        }
                        ForEach(Array(items.enumerated()), id: \.element.id) { index, item in
                            let previous = index > 0 ? items[index-1] : nil
                            let next = index+1 < items.count ? items[index+1] : nil
                            if item.day != previous?.day && !item.day.isEmpty {
                                HStack {
                                    Divider().frame(maxWidth: 76)
                                    Text(item.day).font(KV.body(12, .semibold)).foregroundStyle(KV.secondary)
                                        .padding(.horizontal, 12).padding(.vertical, 6).background(.thinMaterial, in: Capsule())
                                    Divider().frame(maxWidth: 76)
                                }.padding(.vertical, 10)
                            }
                            ChatBubble(item: item, endsGroup: !item.groups(with: next),
                                       group: thread.flag("group"), receipt: receipt(item))
                        }
                        Color.clear.frame(height: 1).id("latest")
                            .onAppear { atBottom = true }.onDisappear { atBottom = false }
                    }.padding(.horizontal, 16).padding(.bottom, 8)
                        .frame(minHeight: box.size.height, alignment: .bottom)
                }
                .scrollDismissesKeyboard(.interactively)
                .refreshable { await refresh() }
                .onChange(of: jump) { _ in reader.scrollTo("latest", anchor: .bottom) }
                .onChange(of: box.size.height) { _ in
                    if atBottom { reader.scrollTo("latest", anchor: .bottom) }
                }
                .overlay(alignment: .bottomTrailing) {
                    if !atBottom {
                        Button { jump += 1 } label: {
                            Image(systemName: "arrow.down").frame(width: 44, height: 44)
                                .background(.regularMaterial, in: Circle())
                        }.padding().accessibilityLabel("Latest messages")
                    }
                }
            }
        }.background {
            GeometryReader { geo in
                Image("ArchiveKnot").resizable().scaledToFill()
                    .frame(width: geo.size.width, height: geo.size.height, alignment: .trailing)
                    .clipped().opacity(0.22).accessibilityHidden(true)
            }
        }
    }

    var typing: String {
        reads.filter { $0.flag("typing") }.map { $0.title }.joined(separator: ", ")
    }

    func receipt(_ item: Entry) -> String {
        guard item.text("author") == vault.account.id,
              items.last(where: { $0.text("author") == vault.account.id })?.id == item.id,
              let date = item.date else { return "" }
        let seen = reads.compactMap { Entry(["created_at": $0.text("last_read_at")]).date }.filter { $0 >= date }
        guard let last = seen.max() else { return "Sent" }
        let label = thread.flag("group") ? "Seen by " + String(seen.count) : "Seen"
        return label + " · " + last.formatted(date: .omitted, time: .shortened)
    }

    func prepare(_ operation: @escaping () async throws -> ChatFile) {
        guard !preparing, !sending else { return }
        preparing = true
        vault.perform {
            defer { preparing = false; photo = nil }
            attachment = try await operation()
        }
    }

    func signal(_ active: Bool) {
        guard vault.authenticated, !active || (phase == .active && !vault.locked) else { return }
        if active && Date().timeIntervalSince(lastSignal) < 2 { return }
        if !active && lastSignal == .distantPast { return }
        lastSignal = active ? Date() : .distantPast
        Task { _ = try? await vault.call("conversations/"+thread.id+"/typing", "POST", ["active":active]) }
    }

    @MainActor func acknowledge() async {
        guard atBottom, phase == .active, !vault.locked, !Task.isCancelled,
              let last = items.last, lastReadID != last.id else { return }
        if (try? await vault.call("conversations/"+thread.id+"/read")) != nil { lastReadID = last.id }
    }

    @MainActor func refresh() async {
        generation += 1
        let version = generation
        do {
            let updated = try await vault.rows("mobile/list/messages", ["target": thread.id])
            guard version == generation, !Task.isCancelled else { return }
            let changed = updated.last?.id != items.last?.id
            if loading || (changed && atBottom) { jump += 1 }
            items = updated
            error = ""
            await acknowledge()
            let statuses = try? await vault.rows("conversations/"+thread.id+"/reads")
            if generation == version && phase == .active { reads = statuses ?? [] }
        } catch {
            if version == generation && !Task.isCancelled { self.error = error.localizedDescription; reads = [] }
        }
        if version == generation { loading = false }
    }

    func send() {
        let text = draft
        guard !sending, !preparing, attachment != nil || !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
        sending = true
        Task { @MainActor in
            defer { sending = false }
            do {
                let sent: Entry
                if let attachment {
                    sent = try await attachment.upload("conversations/"+thread.id, caption: text, vault: vault)
                    self.attachment = nil
                } else {
                    sent = try await vault.call("conversations/"+thread.id+"/messages", "POST", ["text": text])
                }
                generation += 1
                if draft == text { draft = "" }
                if !sent.id.isEmpty && !items.contains(where: { $0.id == sent.id }) {
                    items.append(Entry(["id": sent.id, "author": vault.account.id, "detail": text,
                                        "created_at": sent.text("created_at"), "restricted": !sent.text("attachment_url").isEmpty]))
                }
                jump += 1
                await refresh()
            } catch { self.error = error.localizedDescription; reads = [] }
        }
    }
}

private struct ChatBubble: View {
    @EnvironmentObject var vault: Vault
    let item: Entry
    let endsGroup: Bool
    let group: Bool
    let receipt: String
    var mine: Bool { item.text("author") == vault.account.id }
    var body: some View {
        HStack {
            if mine { Spacer(minLength: 46) }
            VStack(alignment: mine ? .trailing : .leading, spacing: 5) {
                VStack(alignment: .leading, spacing: 4) {
                    if group && !mine { Text(item.title).font(.caption.bold()).foregroundStyle(KV.accent) }
                    if item.flag("restricted") { ChatAttachment(item: item) }
                    if !item.detail.isEmpty { Text(item.detail).font(.body) }
                }.foregroundStyle(.white).padding(.horizontal, 15).padding(.vertical, 11)
                    .background {
                        if mine { KV.primary }
                        else { LinearGradient(colors: [KV.color(0x292D36), KV.color(0x191C24)], startPoint: .top, endPoint: .bottom) }
                    }
                    .clipShape(RoundedRectangle(cornerRadius: 19, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 19, style: .continuous).stroke(KV.rim, lineWidth: 0.6))
                    .contextMenu {
                        Button("Copy") { UIPasteboard.general.string = item.detail }
                        if !mine { ReportLink(kind: "message", target: item.id, author: item.text("author")) }
                    }
                if !receipt.isEmpty {
                    Text(receipt).font(.caption2).foregroundStyle(KV.accent).padding(.horizontal, 7)
                } else if endsGroup, let date = item.date {
                    Text(date, style: .time).font(.caption2).foregroundStyle(KV.secondary).padding(.horizontal, 7)
                }
            }
            if !mine { Spacer(minLength: 46) }
        }.padding(.bottom, endsGroup ? 9 : 0)
    }
}
