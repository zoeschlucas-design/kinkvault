import SwiftUI
import UserNotifications

@MainActor final class NotificationDelegate: NSObject, UIApplicationDelegate, ObservableObject {
    @Published var token = ""
    @Published var problem = ""
    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        token = deviceToken.map { String(format: "%02x", $0) }.joined()
    }
    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error) {
        problem = error.localizedDescription
    }
}

struct NotificationSettings: View {
    @EnvironmentObject var delegate: NotificationDelegate
    @EnvironmentObject var vault: Vault
    var body: some View {
        #if APPLE_PUSH
        Button("Enable alerts on this iPhone") {
            vault.perform {
                let allowed = try await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .badge])
                guard allowed else { throw Problem("Allow alerts in iPhone Settings.") }
                delegate.token = ""
                delegate.problem = ""
                UIApplication.shared.registerForRemoteNotifications()
            }
        }
        Button("Stop alerts on this iPhone") {
            vault.perform {
                try await vault.call("mobile/action/push", "POST", ["value": false])
                UIApplication.shared.unregisterForRemoteNotifications()
                vault.message = "Alerts stopped."
            }
        }
        #else
        Text("In-app notifications are available in Inbox. This build does not include Apple push.")
            .font(.footnote).foregroundStyle(.secondary)
        #endif
    }
}
