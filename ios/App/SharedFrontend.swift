import SwiftUI
import WebKit

private struct ChatRoute: Identifiable {
    let id: String
}

struct SharedFrontend: View {
    @EnvironmentObject var vault: Vault
    @Environment(\.scenePhase) private var phase
    @State private var ready = false
    @State private var failed = false
    @State private var chat: ChatRoute?
    @State private var tools = false
    @State private var attempt = UUID()

    var body: some View {
        ZStack {
            KV.bg.ignoresSafeArea()
            if failed {
                VStack(spacing: 20) {
                    Wordmark()
                    Text("Couldn’t open KinkVault securely.").foregroundStyle(KV.secondary)
                    Button("Try again") { attempt = UUID(); failed = false }.pill()
                    Button("Sign out") { vault.signOut() }
                }
            } else {
                WebsiteView(vault: vault, ready: $ready, failed: $failed, tools: $tools, chat: $chat)
                    .id(attempt).opacity(ready ? 1 : 0).allowsHitTesting(ready)
                if !ready { ProgressView().tint(KV.accent) }
            }
        }
        .fullScreenCover(item: $chat) { route in
            NavigationStack {
                Directory(section: "inbox", heading: "", target: route.id)
                    .toolbar {
                        ToolbarItem(placement: .navigationBarTrailing) { Button("Done") { chat = nil } }
                    }
            }
            .overlay { if phase != .active { Color.black.ignoresSafeArea() } }
            .alert("Messages", isPresented: Binding(get: { !vault.message.isEmpty },
                set: { if !$0 { vault.message = "" } })) { Button("OK") {} } message: { Text(vault.message) }
        }
        .sheet(isPresented: $tools) {
            NavigationStack {
                Surface("This iPhone") {
                    Button("Lock now") { tools = false; vault.locked = true }.pill()
                    NavigationLink("Device settings and account") { SettingsView() }
                    NavigationLink("Upload from Photos or Files") { UploadView() }
                    if vault.admin { NavigationLink("Admin") { AdminHub() } }
                    Button("Sign out") { vault.signOut() }
                }
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { tools = false } } }
            }
        }
    }
}

private struct WebsiteView: UIViewRepresentable {
    let vault: Vault
    @Binding var ready: Bool
    @Binding var failed: Bool
    @Binding var tools: Bool
    @Binding var chat: ChatRoute?

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.allowsInlineMediaPlayback = true
        config.mediaTypesRequiringUserActionForPlayback = [.audio]
        config.applicationNameForUserAgent = "KinkVaultNative/1"
        let delegate = context.coordinator
        config.userContentController.add(delegate, name: "kinkvault")
        let web = WKWebView(frame: .zero, configuration: config)
        web.isOpaque = false
        web.backgroundColor = .black
        web.scrollView.backgroundColor = .black
        web.scrollView.keyboardDismissMode = .interactive
        web.allowsBackForwardNavigationGestures = true
        web.navigationDelegate = delegate
        web.uiDelegate = delegate
        let refresh = UIRefreshControl()
        refresh.addTarget(delegate, action: #selector(Coordinator.refresh(_:)), for: .valueChanged)
        web.scrollView.refreshControl = refresh
        delegate.start(web)
        return web
    }

    func updateUIView(_ web: WKWebView, context: Context) {}

    static func dismantleUIView(_ web: WKWebView, coordinator: Coordinator) {
        coordinator.timer?.cancel()
        web.stopLoading()
        web.configuration.userContentController.removeScriptMessageHandler(forName: "kinkvault")
        web.uiDelegate = nil
        web.navigationDelegate = nil
    }

    @MainActor final class Coordinator: NSObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler {
        let parent: WebsiteView
        weak var web: WKWebView?
        var timer: Task<Void, Never>?
        init(_ parent: WebsiteView) { self.parent = parent }

        // A stale page or a direct CDN URL must never bypass the server projection.
        private static let rules = #"""
        [
          {"trigger":{"url-filter":".*","resource-type":["image","media"]},"action":{"type":"block"}},
          {"trigger":{"url-filter":"^https://kinkvault[.]online/api/mobile/visual/","resource-type":["image","media"]},"action":{"type":"ignore-previous-rules"}},
          {"trigger":{"url-filter":"^https://kinkvault[.]online/iphone-[a-z]+[.]svg$","resource-type":["image"]},"action":{"type":"ignore-previous-rules"}},
          {"trigger":{"url-filter":"^https://kinkvault[.]online/heroes/hero-87[.]webp$","resource-type":["image"]},"action":{"type":"ignore-previous-rules"}},
          {"trigger":{"url-filter":"^https://kinkvault[.]online/static/","resource-type":["image"]},"action":{"type":"ignore-previous-rules"}},
          {"trigger":{"url-filter":"^blob:https://kinkvault[.]online/","resource-type":["image","media"]},"action":{"type":"ignore-previous-rules"}},
          {"trigger":{"url-filter":"^https://kinkvault[.]online/api/files/"},"action":{"type":"block"}},
          {"trigger":{"url-filter":"^https://kinkvault[.]online/api/chat-files/"},"action":{"type":"block"}}
        ]
        """#

        func start(_ web: WKWebView) {
            self.web = web
            armTimeout()
            Task { @MainActor [weak self, weak web] in
                guard let self, let web else { return }
                do {
                    guard let cookie = parent.vault.webSession(), cookie.isHTTPOnly,
                          let url = URL(string: "https://kinkvault.online/") else { throw URLError(.userAuthenticationRequired) }
                    let rules: WKContentRuleList? = try await WKContentRuleListStore.default().compileContentRuleList(
                        forIdentifier: "KinkVaultScreened", encodedContentRuleList: Self.rules)
                    guard let rules else { throw URLError(.cannotParseResponse) }
                    web.configuration.userContentController.add(rules)
                    await web.configuration.websiteDataStore.httpCookieStore.setCookie(cookie)
                    guard web.navigationDelegate != nil else { return }
                    web.load(URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData))
                } catch { parent.failed = true }
            }
        }

        func armTimeout() {
            timer?.cancel()
            timer = Task { @MainActor [weak self] in
                try? await Task.sleep(nanoseconds: 35_000_000_000)
                if !Task.isCancelled { self?.parent.failed = true }
            }
        }

        @objc func refresh(_ control: UIRefreshControl) {
            control.endRefreshing()
            web?.reloadFromOrigin()
        }

        func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
            parent.ready = false
            armTimeout()
        }

        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) { parent.failed = true }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
            if (error as NSError).code != NSURLErrorCancelled { parent.failed = true }
        }

        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            guard let url = action.request.url, url.scheme == "https", url.host == "kinkvault.online",
                  url.port == nil, !url.path.hasPrefix("/api/"), action.targetFrame?.isMainFrame != false
            else { decisionHandler(.cancel); return }
            if action.targetFrame == nil {
                decisionHandler(.cancel)
                webView.load(action.request)
            } else { decisionHandler(.allow) }
        }

        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            let origin = message.frameInfo.securityOrigin
            guard message.frameInfo.isMainFrame, origin.protocol == "https", origin.host == "kinkvault.online",
                  let command = message.body as? String else { return }
            if command.hasPrefix("chat:") {
                let id = String(command.dropFirst(5))
                guard id.isEmpty || (id.count == 24 && id.allSatisfy({ $0.isHexDigit })) else { return }
                parent.chat = ChatRoute(id: id)
                return
            }
            switch command {
            case "ready": timer?.cancel(); parent.ready = true
            case "settings": parent.tools = true
            case "logout": parent.vault.clear()
            default: break
            }
        }

        private func show(_ dialog: UIAlertController) -> Bool {
            guard let host = web?.window?.rootViewController, host.presentedViewController == nil else { return false }
            host.present(dialog, animated: true)
            return true
        }

        func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
                     initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
            let dialog = UIAlertController(title: "KinkVault", message: message, preferredStyle: .alert)
            dialog.addAction(UIAlertAction(title: "OK", style: .default) { _ in completionHandler() })
            if !show(dialog) { completionHandler() }
        }

        func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String,
                     defaultText: String?, initiatedByFrame frame: WKFrameInfo,
                     completionHandler: @escaping (String?) -> Void) {
            let dialog = UIAlertController(title: "KinkVault", message: prompt, preferredStyle: .alert)
            dialog.addTextField { $0.text = defaultText }
            dialog.addAction(UIAlertAction(title: "Cancel", style: .cancel) { _ in completionHandler(nil) })
            dialog.addAction(UIAlertAction(title: "OK", style: .default) { [weak dialog] _ in
                completionHandler(dialog?.textFields?.first?.text)
            })
            if !show(dialog) { completionHandler(nil) }
        }

        func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                     initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
            let dialog = UIAlertController(title: "KinkVault", message: message, preferredStyle: .alert)
            dialog.addAction(UIAlertAction(title: "Cancel", style: .cancel) { _ in completionHandler(false) })
            dialog.addAction(UIAlertAction(title: "Continue", style: .default) { _ in completionHandler(true) })
            if !show(dialog) { completionHandler(false) }
        }
    }
}
