import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fetch_comments import APIError, YouTube, fetch_video, video_id, write_csv


def comment(cid, parent=None):
    s = {'publishedAt': '2026-12-01T00:00:00Z', 'textDisplay': '日本語,\n"本文"', 'likeCount': 5}
    if parent:
        s['parentId'] = parent
    return {'id': cid, 'snippet': s}


class Tests(unittest.TestCase):
    def test_urls(self):
        for url in ['https://youtu.be/nNUSWHlI11o', 'https://www.youtube.com/watch?v=nNUSWHlI11o&t=1',
                    'https://youtube.com/shorts/nNUSWHlI11o', 'nNUSWHlI11o']:
            self.assertEqual(video_id(url), 'nNUSWHlI11o')
        with self.assertRaises(ValueError):
            video_id('https://example.com/watch?v=nNUSWHlI11o')

    def test_pagination(self):
        api = YouTube('dummy')
        with patch.object(api, 'get', side_effect=[{'items': [1], 'nextPageToken': 'a'}, {'items': [2]}]) as get:
            self.assertEqual(list(api.pages('comments', parentId='p')), [1, 2])
            self.assertEqual(get.call_args.kwargs['pageToken'], 'a')

    def test_relations_csv_and_partial_failure(self):
        api = YouTube('dummy')
        thread = {'id': 'thread', 'snippet': {'topLevelComment': comment('p'), 'totalReplyCount': 2}}
        def pages(resource, **kwargs):
            return iter([thread] if resource == 'commentThreads' else [comment('r1', 'p'), comment('r2', 'p')])
        with tempfile.TemporaryDirectory() as tmp, patch.object(api, 'get', return_value={
            'items': [{'snippet': {'title': '動画'}, 'statistics': {'commentCount': '3'}}]}), patch.object(api, 'pages', side_effect=pages):
            directory = Path(tmp)
            rows, result = fetch_video(api, 'nNUSWHlI11o', directory)
            self.assertEqual(result['total'], 3)
            self.assertEqual([r['parent_comment_id'] for r in rows], ['', 'p', 'p'])
            with (directory / 'nNUSWHlI11o.csv').open(encoding='utf-8-sig', newline='') as f:
                self.assertEqual(list(csv.DictReader(f))[1]['text'], '日本語,\n"本文"')
            def broken(resource, **kwargs):
                if resource == 'comments':
                    raise APIError('failure')
                return iter([thread])
            with patch.object(api, 'pages', side_effect=broken), self.assertRaises(APIError):
                fetch_video(api, 'nNUSWHlI11o', directory)
            self.assertTrue((directory / 'nNUSWHlI11o.partial.csv').exists())
            self.assertEqual(len(rows), 3)


if __name__ == '__main__':
    unittest.main()
