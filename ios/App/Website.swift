import SwiftUI

enum KV {
    static func color(_ rgb: Int) -> Color {
        Color(red: Double((rgb >> 16) & 255) / 255, green: Double((rgb >> 8) & 255) / 255,
              blue: Double(rgb & 255) / 255)
    }
    static let bg = color(0x02060F)
    static let panel = color(0x08162B)
    static let base = color(0x050E20)
    static let accent = color(0x50BFFF)
    static let text = color(0xF3F7FF)
    static let secondary = color(0xC6CBD6)
    static let muted = color(0x99A3B7)
    static let rim = Color.white.opacity(0.145)
    static let edge = LinearGradient(colors: [.white.opacity(0.42), .white.opacity(0.09), accent.opacity(0.25)],
                                     startPoint: .topLeading, endPoint: .bottomTrailing)
    static let primary = LinearGradient(colors: [accent, color(0x1078FF), color(0x0036D5)],
                                        startPoint: .topLeading, endPoint: .bottomTrailing)
    static func body(_ size: CGFloat, _ weight: Font.Weight = .regular) -> Font {
        Font.custom("PlusJakartaSans-Regular", size: size, relativeTo: .body).weight(weight)
    }
    static func icon(_ name: String, _ size: CGFloat = 21) -> some View {
        Image("KV"+name).renderingMode(.template).resizable().scaledToFit().frame(width: size, height: size)
    }
}

extension View {
    func panel(_ radius: CGFloat = 18, glow: Bool = false) -> some View {
        background(LinearGradient(colors: [KV.color(0x0C2140), KV.color(0x040D1D)],
                                  startPoint: .topLeading, endPoint: .bottomTrailing))
            .clipShape(RoundedRectangle(cornerRadius: radius))
            .overlay(RoundedRectangle(cornerRadius: radius).stroke(KV.edge, lineWidth: glow ? 1.2 : 0.55))
            .shadow(color: .black.opacity(0.16), radius: 8, y: 4)
    }

    func field() -> some View {
        font(KV.body(16)).padding(.horizontal, 16).frame(minHeight: 48)
            .background(KV.color(0x071325), in: RoundedRectangle(cornerRadius: 12))
            .overlay(RoundedRectangle(cornerRadius: 12).stroke(KV.accent.opacity(0.32)))
            .foregroundStyle(KV.text).textInputAutocapitalization(.never).autocorrectionDisabled()
    }
    func primary() -> some View {
        font(KV.body(14, .bold)).foregroundStyle(.white).frame(maxWidth: .infinity, minHeight: 52)
            .background(KV.primary, in: RoundedRectangle(cornerRadius: 16))
            .shadow(color: KV.accent.opacity(0.25), radius: 10, y: 4)
    }
    func pill(_ active: Bool = false) -> some View {
        font(KV.body(14, .semibold)).foregroundStyle(active ? Color.white : KV.secondary)
            .padding(.horizontal, 18).frame(minHeight: 44)
            .background { if active { Capsule().fill(KV.primary) } else { Capsule().fill(KV.panel) } }
            .overlay(Capsule().stroke(KV.accent.opacity(0.36)))
    }
}

struct AgeGate: View {
    @Binding var accepted: Bool
    @State private var left = false
    var body: some View {
        ZStack {
            KV.bg.ignoresSafeArea()
            if left {
                Button("Return to age verification") { left = false }
            } else {
                ScrollView {
                    VStack(spacing: 16) {
                        Text("18+").font(.system(size: 12, design: .monospaced)).tracking(3).foregroundStyle(KV.accent)
                        Text("Age Verification").font(KV.body(34, .bold)).tracking(-1)
                        Text("KinkVault is a community for adults. By entering you confirm you are at least 18 years old or the legal age in your jurisdiction, whichever is higher.")
                            .foregroundStyle(KV.secondary)
                        Text("Sensitive archive media is web-only.").font(KV.body(12)).foregroundStyle(KV.muted)
                        Button { accepted = true } label: { Text("I am 18 or older — Enter").primary() }
                        Button("Leave") { left = true }.frame(minHeight: 44)
                    }.multilineTextAlignment(.center).padding(30).panel(22, glow: true)
                        .frame(maxWidth: 510).padding(.horizontal, 16).padding(.vertical, 90)
                }
            }
        }.preferredColorScheme(.dark).foregroundStyle(KV.text)
    }
}

struct SignIn: View {
    @EnvironmentObject var vault: Vault
    @State private var email = ""
    @State private var password = ""
    @State private var username = ""
    @State private var busy = false
    @State private var joining = false
    @State private var recovery = false
    @State private var errorText = ""
    var body: some View {
        ZStack {
            KV.bg.ignoresSafeArea()
            RadialGradient(colors: [KV.color(0x0066FF).opacity(0.18), .clear], center: .top,
                           startRadius: 0, endRadius: 350).ignoresSafeArea()
            ScrollView {
                VStack(spacing: 32) {
                    Wordmark().frame(maxWidth: .infinity, minHeight: 150, alignment: .leading)
                        .padding(.horizontal, 20)
                        .background { Image("ArchiveKnot").resizable().scaledToFill().accessibilityHidden(true) }
                        .clipped().clipShape(RoundedRectangle(cornerRadius: 18))
                    VStack(alignment: .leading, spacing: 16) {
                        if recovery {
                            Text("Account recovery").font(KV.body(28, .bold))
                            Text("Contact a KinkVault administrator for a secure, single-use password reset link.")
                                .foregroundStyle(KV.secondary)
                            Button("Back to login") { recovery = false }
                        } else { credentials }
                    }.padding(12)
                }.padding(12).panel(22, glow: true).frame(maxWidth: 448)
                    .padding(.horizontal, 16).padding(.top, 40).padding(.bottom, 36)
            }.scrollDismissesKeyboard(.interactively)
        }.foregroundStyle(KV.text).preferredColorScheme(.dark)
    }

    @ViewBuilder var credentials: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(joining ? "Join the vault" : "Log in").font(KV.body(30, .heavy)).tracking(-1)
            Text(joining ? "Create your account. 18+ only." : "Welcome back to KinkVault.").foregroundStyle(KV.secondary)
        }.padding(.bottom, 8)
        if !errorText.isEmpty {
            Text(errorText).foregroundStyle(KV.color(0xFF7B97)).padding(12)
                .background(KV.color(0x0A2540)).clipShape(RoundedRectangle(cornerRadius: 8))
        }
        if joining { TextField("Username", text: $username).field() }
        TextField("Email", text: $email).keyboardType(.emailAddress).textContentType(.username).field()
        SecureField("Password", text: $password).textContentType(joining ? .newPassword : .password)
            .field().onSubmit { submit() }
        if !joining {
            Button("Forgot password?") { recovery = true }.font(KV.body(12, .semibold))
                .frame(maxWidth: .infinity, alignment: .trailing).foregroundStyle(KV.color(0x6AA8FF))
        }
        Button { submit() } label: {
            if busy { ProgressView().primary() }
            else { Text(joining ? "CREATE ACCOUNT" : "LOG IN").tracking(2).primary() }
        }.disabled(busy)
        HStack(spacing: 4) {
            Text(joining ? "Already in?" : "No account?").foregroundStyle(KV.secondary)
            Button(joining ? "Log in" : "Join now") { joining.toggle(); errorText = "" }
                .foregroundStyle(KV.color(0x6AA8FF))
        }.frame(maxWidth: .infinity).padding(.vertical, 8)
    }

    func submit() {
        guard !busy else { return }
        guard !email.isEmpty, !password.isEmpty, !joining || !username.isEmpty else {
            errorText = "Complete all fields to continue."
            return
        }
        busy = true
        errorText = ""
        Task {
            defer { busy = false }
            do { try await vault.login(email, password, username: joining ? username : nil); password = "" }
            catch { errorText = error.localizedDescription }
        }
    }
}
