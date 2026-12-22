import Foundation

// While the server rolls out, use the existing API for member data. Never use
// original URL, avatar, poster or attachment fields as a display fallback.
extension Vault {
    func compatibleRows(_ path: String, _ query: [String: String]) async throws -> [Entry] {
        let target = query["target"] ?? ""
        let q = query["q"] ?? ""
        let mode = query["mode"] ?? ""
        switch path {
        case "mobile/library":
            let source: [Entry]
            var values = ["limit": "30", "skip": query["skip"] ?? "0"]
            for key in ["q", "tag", "author", "year", "month"] {
                if let value = query[key], !value.isEmpty { values[key] = value }
            }
            if query["sort"] == "popular" { values["sort"] = "popular" }
            if let kind = query["kind"], !kind.isEmpty { values["media_type"] = kind }
            switch mode {
            case "home", "following":
                values["following"] = mode == "following" ? "true" : "false"
                source = try await rows("feed", values)
            case "saved": source = try await rows("saved", values)
            case "archive": source = try await rows("archive/items", values)
            case "explore": source = try await rows(query["kind"] == "story" ? "stories" : "media", values)
            case "ai":
                let result = try await call("ksi/search", "POST", ["query": q])
                source = (result.raw["items"] as? [JSON] ?? []).map(Entry.init)
            default: throw Problem("This view requires the KinkVault server update.")
            }
            return source.map { entry in
                Entry(["id": entry.id, "kind": entry.text("media_type"), "title": "Web only",
                       "detail": entry.text("author_username"), "saved": entry.flag("saved")])
            }
        case "mobile/list/people":
            return try await rows("search/users", ["q": q]).map { Entry(["id": $0.id, "title": $0.text("username")]) }
        case "mobile/list/inbox":
            return try await rows("conversations").filter { $0.text("type") == "dm" }
        case "mobile/list/messages":
            return try await rows("conversations/"+target+"/messages").map {
                Entry(["id": $0.id, "title": $0.text("sender_username"), "detail": $0.text("text"),
                       "restricted": !$0.text("attachment_url").isEmpty])
            }
        case "mobile/list/notifications":
            return try await rows("notifications").map {
                Entry(["id": $0.id, "title": $0.text("type").capitalized, "detail": $0.text("text"), "current": !$0.flag("read")])
            }
        case "mobile/list/followers", "mobile/list/following":
            let kind = path.hasSuffix("followers") ? "followers" : "following"
            return try await rows("users/"+account.id+"/connections", ["kind": kind]).map {
                Entry(["id": $0.id, "title": $0.text("username")])
            }
        default: throw Problem("This view requires the KinkVault server update.")
        }
    }
}
