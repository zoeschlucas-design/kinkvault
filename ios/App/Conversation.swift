import SwiftUI

struct Composer: View {
    let prompt: String
    @Binding var draft: String
    let sending: Bool
    let send: () -> Void
    @FocusState private var focused: Bool
    var empty: Bool { draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }

    var tooLong: Bool { draft.unicodeScalars.count > 4000 }

    var body: some View {
        HStack(alignment: .bottom, spacing: 10) {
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
            }.buttonStyle(.plain).disabled(sending || empty || tooLong).opacity(empty ? 0.62 : 1)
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
            Composer(prompt: "Message", draft: $draft, sending: sending, send: send)
                .fixedSize(horizontal: false, vertical: true).layoutPriority(1)
        }
        .background(KV.bg.ignoresSafeArea())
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
                do { try await Task.sleep(nanoseconds: 10_000_000_000) } catch { return }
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
                            ChatBubble(item: item, endsGroup: !item.groups(with: next))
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
            if changed || loading { _ = try? await vault.call("conversations/"+thread.id+"/read") }
        } catch {
            if version == generation && !Task.isCancelled { self.error = error.localizedDescription }
        }
        if version == generation { loading = false }
    }

    func send() {
        let text = draft
        guard !sending, !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return }
        sending = true
        Task { @MainActor in
            defer { sending = false }
            do {
                let sent = try await vault.call("conversations/"+thread.id+"/messages", "POST", ["text": text])
                generation += 1
                if draft == text { draft = "" }
                if !sent.id.isEmpty && !items.contains(where: { $0.id == sent.id }) {
                    items.append(Entry(["id": sent.id, "author": vault.account.id, "detail": text,
                                        "created_at": sent.text("created_at")]))
                }
                jump += 1
                await refresh()
            } catch { self.error = error.localizedDescription }
        }
    }
}

private struct ChatBubble: View {
    @EnvironmentObject var vault: Vault
    let item: Entry
    let endsGroup: Bool
    var mine: Bool { item.text("author") == vault.account.id }
    var body: some View {
        HStack {
            if mine { Spacer(minLength: 46) }
            VStack(alignment: mine ? .trailing : .leading, spacing: 5) {
                VStack(alignment: .leading, spacing: 4) {
                    if item.flag("restricted") { Label("Attachment unavailable", systemImage: "paperclip").font(.caption) }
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
                if endsGroup, let date = item.date {
                    Text(date, style: .time).font(.caption2).foregroundStyle(KV.secondary).padding(.horizontal, 7)
                }
            }
            if !mine { Spacer(minLength: 46) }
        }.padding(.bottom, endsGroup ? 9 : 0)
    }
}
