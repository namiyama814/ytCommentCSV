#!/usr/bin/env python3
"""Export publicly accessible YouTube comments and every reply, using stdlib only."""
import argparse
import csv
import json
import os
from pathlib import Path
import re
import sys
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, urlopen

FIELDS = ['video_id', 'video_title', 'thread_id', 'comment_id', 'parent_comment_id',
          'comment_type', 'author', 'like_count', 'published_at', 'updated_at',
          'text', 'comment_url', 'fetched_at']


class APIError(Exception):
    pass


def video_id(value):
    value = value.strip()
    if re.fullmatch(r'[\w-]{11}', value, re.ASCII):
        return value
    parsed = urlparse(value)
    host = (parsed.hostname or '').lower()
    if host in ('youtu.be', 'www.youtu.be'):
        candidate = parsed.path.strip('/').split('/')[0]
    elif host in ('youtube.com', 'www.youtube.com', 'm.youtube.com'):
        parts = parsed.path.strip('/').split('/')
        candidate = (parts[1] if len(parts) == 2 and parts[0] in ('shorts', 'embed', 'live')
                     else parse_qs(parsed.query).get('v', [''])[0])
    else:
        candidate = ''
    if not re.fullmatch(r'[\w-]{11}', candidate, re.ASCII):
        raise ValueError(f'動画URLまたはIDが不正です: {value}')
    return candidate


class YouTube:
    def __init__(self, key):
        self.key = key
        self.calls = 0

    def get(self, resource, **params):
        url = 'https://www.googleapis.com/youtube/v3/' + resource + '?' + urlencode(params)
        # Keep the credential out of URLs, logs and exported data.
        request = Request(url, headers={'X-Goog-Api-Key': self.key})
        for attempt in range(5):
            self.calls += 1
            try:
                with urlopen(request, timeout=60) as response:
                    return json.load(response)
            except HTTPError as exc:
                try:
                    error = json.load(exc).get('error', {})
                    reason = ', '.join(e.get('reason', '') for e in error.get('errors', []))
                    message = error.get('message', 'API request failed').replace(self.key, '[REDACTED]')
                except (ValueError, AttributeError):
                    reason, message = '', 'API request failed'
                if attempt < 4 and (exc.code == 429 or exc.code >= 500 or 'rateLimitExceeded' in reason):
                    time.sleep(2 ** attempt)
                    continue
                raise APIError(f'HTTP {exc.code} {reason}: {message}') from None
            except (URLError, TimeoutError) as exc:
                if attempt == 4:
                    raise APIError('通信失敗: ' + str(exc.reason if isinstance(exc, URLError) else exc)) from None
                time.sleep(2 ** attempt)

    def pages(self, resource, **params):
        tokens = set()
        while True:
            data = self.get(resource, **params)
            yield from data.get('items', [])
            token = data.get('nextPageToken')
            if not token:
                break
            if token in tokens:
                raise APIError('ページトークンが循環しました。取得を中止しました。')
            tokens.add(token)
            params['pageToken'] = token


def row(comment, vid, title, thread, fetched, parent=''):
    s = comment['snippet']
    return dict(zip(FIELDS, [vid, title, thread, comment['id'], parent,
        'reply' if parent else 'comment', s.get('authorDisplayName', ''),
        s.get('likeCount', 0), s['publishedAt'], s.get('updatedAt', ''),
        s.get('textOriginal', s.get('textDisplay', '')),
        f'https://www.youtube.com/watch?v={vid}&lc={comment["id"]}', fetched]))


def write_csv(path, rows):
    temporary = path.with_suffix('.csv.tmp')
    with temporary.open('w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)


def fetch_video(api, vid, directory):
    fetched = datetime.now(timezone.utc).isoformat()
    metadata = api.get('videos', part='snippet,statistics', id=vid).get('items', [])
    if not metadata:
        raise APIError('動画が見つからないか、APIでアクセスできません。')
    title = metadata[0]['snippet']['title']
    rows, seen = [], set()
    top_count = reply_count = 0
    warnings = []
    partial = directory / f'{vid}.partial.csv'
    try:
        for thread in api.pages('commentThreads', part='snippet', videoId=vid,
                                maxResults=100, textFormat='plainText', order='time'):
            snippet = thread['snippet']
            top = snippet['topLevelComment']
            if top['id'] in seen:
                continue
            seen.add(top['id'])
            rows.append(row(top, vid, title, thread['id'], fetched))
            top_count += 1
            count = 0
            if snippet.get('totalReplyCount', 0):
                for reply in api.pages('comments', part='snippet', parentId=top['id'],
                                       maxResults=100, textFormat='plainText'):
                    if reply['id'] in seen:
                        continue
                    seen.add(reply['id'])
                    rows.append(row(reply, vid, title, thread['id'], fetched,
                                    reply['snippet'].get('parentId', top['id'])))
                    count += 1
                    reply_count += 1
                if count != snippet['totalReplyCount']:
                    warnings.append(f'{top["id"]}: expected {snippet["totalReplyCount"]} replies, got {count}')
            if top_count % 100 == 0:
                write_csv(partial, rows)
                print(f'{vid}: 親 {top_count} / 返信 {reply_count}', flush=True)
    except (APIError, KeyboardInterrupt):
        write_csv(partial, rows)
        raise
    write_csv(directory / f'{vid}.csv', rows)
    partial.unlink(missing_ok=True)
    return rows, {'video_id': vid, 'title': title, 'status': 'completed',
                  'top_level_comments': top_count, 'replies': reply_count, 'total': len(rows),
                  'video_comment_count': metadata[0].get('statistics', {}).get('commentCount'),
                  'fetched_at': fetched, 'warnings': warnings}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('urls', nargs='*', help='YouTube URLs or video IDs')
    parser.add_argument('--input', default='videos.txt', help='URL list, one per line')
    parser.add_argument('--output', default='output', help='Output directory')
    args = parser.parse_args()
    key = os.environ.get('YOUTUBE_API_KEY', '')
    if not key and Path('.env').exists():
        for line in Path('.env').read_text().splitlines():
            if line.startswith('YOUTUBE_API_KEY='):
                key = line.split('=', 1)[1].strip().strip('\"\'')
    if not key:
        parser.error('YOUTUBE_API_KEY 環境変数または .env を設定してください。')
    try:
        values = args.urls or [v.strip() for v in Path(args.input).read_text().splitlines()
                               if v.strip() and not v.lstrip().startswith('#')]
        ids = list(dict.fromkeys(video_id(v) for v in values))
        if not ids:
            raise ValueError('動画URLがありません。')
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    directory = Path(args.output)
    directory.mkdir(parents=True, exist_ok=True)
    api = YouTube(key)
    all_rows, results = [], []
    for vid in ids:
        try:
            rows, result = fetch_video(api, vid, directory)
            all_rows.extend(rows)
            results.append(result)
            print(f'{vid}: 完了 {len(rows)}件', flush=True)
        except APIError as exc:
            results.append({'video_id': vid, 'status': 'failed', 'error': str(exc)})
            print(f'{vid}: {exc}', file=sys.stderr, flush=True)
        (directory / 'summary.json').write_text(json.dumps(
            {'api_requests': api.calls, 'videos': results}, ensure_ascii=False, indent=2), encoding='utf-8')
    write_csv(directory / 'all_comments.csv', all_rows)
    return 1 if any(r['status'] == 'failed' for r in results) else 0


if __name__ == '__main__':
    sys.exit(main())
