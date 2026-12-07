CREATE INDEX IF NOT EXISTS media_feed_recent_v1
  ON media(created_at DESC, id)
  WHERE is_deleted IS NOT 1 AND hidden IS NOT 1 AND is_private IS NOT 1;

CREATE INDEX IF NOT EXISTS media_feed_popular_v1
  ON media(likes_count DESC, views DESC, id)
  WHERE is_deleted IS NOT 1 AND hidden IS NOT 1 AND is_private IS NOT 1;

CREATE INDEX IF NOT EXISTS media_feed_taste_v1
  ON media_tags(media_id, lower(tag)) WHERE source = 'tags';
