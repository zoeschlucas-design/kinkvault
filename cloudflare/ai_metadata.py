"""Translate validated vision output into a safe media update."""

def metadata_update(result, replace_title):
    tags = result.get("tags")
    tags = list(dict.fromkeys(tag.strip().lower()[:100] for tag in tags
                              if isinstance(tag, str) and tag.strip()))[:15] if isinstance(tags, list) else []
    values = {}
    for source, destination, limit in (("caption", "ai_caption", 300), ("title", "ai_title", 80)):
        item = result.get(source)
        if isinstance(item, str) and item.strip():
            values[destination] = item.strip()[:limit]
    if not tags and not values:
        return None
    if tags:
        values["ai_tags"] = tags
    category = result.get("category")
    if isinstance(category, str) and category.strip():
        values["category"] = category.strip()[:80]
    if replace_title and "ai_title" in values:
        values["title"] = values["ai_title"]
    values.update(ai_analyzed=True, ai_metadata_status="complete")
    update = {"$set": values}
    if tags:
        update["$addToSet"] = {"tags": {"$each": tags}}
    return update
