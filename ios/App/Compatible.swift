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
            case "author":
                values["author"] = account.text("username")
                guard !account.text("username").isEmpty else { return [] }
                source = try await rows("media", values)
            case "stories": source = try await rows("stories", values)
            case "saved": source = try await rows("saved", values)
            case "archive": source = try await rows("archive/items", values)
            case "explore": source = try await rows(query["kind"] == "story" ? "stories" : "media", values)
            case "ai":
                let result = try await call("ksi/search", "POST", ["query": q])
                source = (result.raw["items"] as? [JSON] ?? []).map(Entry.init)
            default: throw Problem("This view requires the KinkVault server update.")
            }
            return source.map { entry in
                let story = mode == "stories" || query["kind"] == "story"
                let state = entry.text("ios_state")
                return Entry(["id": entry.id, "kind": story ? "story" : entry.text("media_type"),
                              "ios_state": state, "path": state == "approved" && !story ? entry.text("ios_path") : "",
                              "title": state == "approved" ? entry.title : "",
                              "detail": entry.text("author_username"), "author": entry.text("author_id"),
                              "created_at": entry.text("created_at"), "saved": entry.flag("saved"),
                              "liked": entry.flag("liked"), "likes": entry.raw["likes_count"] as? Int ?? 0,
                              "comments": entry.raw["comments_count"] as? Int ?? 0, "views": entry.raw["views"] as? Int ?? 0])
            }
        case "mobile/admin/users":
            guard admin else { throw Problem("Administrator access required.") }
            return try await rows("admin/users", ["q": q, "limit": "50"]).map {
                Entry(["id": $0.id, "title": $0.text("username"), "detail": $0.text("role"), "banned": $0.flag("banned")])
            }
        case "mobile/admin/reports":
            guard admin else { throw Problem("Administrator access required.") }
            return try await rows("admin/reports", ["status": "open"]).map {
                Entry(["id": $0.id, "title": $0.text("target_type"), "author": $0.text("target_id"), "detail": $0.text("reason")])
            }
        case "mobile/list/comments":
            return try await rows("media/"+target+"/comments").map {
                Entry(["id": $0.id, "title": $0.text("username"), "author": $0.text("author_id"), "detail": $0.text("text")])
            }
        case "mobile/list/people":
            return try await rows("search/users", ["q": q]).map { Entry(["id": $0.id, "title": $0.text("username")]) }
        case "mobile/list/inbox":
            return try await rows("conversations").filter { $0.text("type") == "dm" }.map {
                Entry(["id": $0.id, "title": $0.title, "detail": $0.text("last_message_at")])
            }
        case "mobile/list/messages":
            return try await rows("conversations/"+target+"/messages").map {
                Entry(["id": $0.id, "title": $0.text("sender_username"), "detail": $0.text("text"),
                       "author": $0.text("sender_id"), "created_at": $0.text("created_at"), "restricted": !$0.text("attachment_url").isEmpty])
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
