"""Direct candidate and taste queries for the existing feed scorer."""
import json
import os

from requests import RequestException

from sql_compat import matches
from sql_read import read_enabled


def enabled():
    return os.environ.get('SQL_FEED_DIRECT', '').strip().lower() in ('1', 'true', 'on') and read_enabled('media')


class FeedUnavailable(RuntimeError):
    pass


class DirectFeed:
    def __init__(self, store):
        self.store = store

    def _rows(self, action, params):
        try:
            return self.store.bridge.call(action, params)['rows']
        except (RuntimeError, RequestException, ValueError) as error:
            raise FeedUnavailable(action) from error

    def _scoring_rows(self, action, params):
        rows = self._rows(action, params)
        return [
            {**row, '_id': self.store.codec.loads(row['id']), 'tags': json.loads(row['tags'])}
            for row in rows
        ]

    def liked_media(self, ids):
        return self._scoring_rows('feed-taste', {
            'ids': [self.store.codec.dumps(value) for value in ids],
        })

    def candidates(self, query, weights):
        tags = sorted((tag for tag, weight in weights.items() if weight > 0),
                      key=lambda tag: (-weights[tag], tag))[:32]
        return self._scoring_rows('feed-candidates', {
            'type': query.get('media_type'),
            'tag': query.get('tags'),
            'authors': query.get('author_id', {}).get('$in'),
            'exclude': [self.store.codec.dumps(value) for value in query.get('_id', {}).get('$nin', [])],
            'taste': tags,
        })

    def documents(self, ranked, query):
        ids = [self.store.codec.dumps(row['_id']) for row in ranked]
        if not ids:
            return []
        rows = self._rows('feed-documents', {'ids': ids})
        result = []
        for row in rows:
            doc = self.store.codec.loads(row['payload'])
            if self.store.codec.dumps(doc['_id']) != row['id']:
                raise FeedUnavailable('Feed document ID mismatch')
            if matches(doc, query):
                result.append(doc)
        return result
