# YouTube コメントCSV取得

Python 3.9以降。追加パッケージ不要です。

## 実行

`.env.example` を `.env` にコピーしてAPIキーを記入するか、`YOUTUBE_API_KEY` 環境変数を設定してください。キーはソースコードや出力ファイルに保存しません。

```sh
python3 fetch_comments.py
python3 fetch_comments.py https://youtu.be/nNUSWHlI11o
python3 fetch_comments.py --input videos.txt --output output
```

引数なしでは `videos.txt` の9動画を取得します。YouTube Data API v3が有効なAPIキーが必要です。

## 出力

- `output/<動画ID>.csv`: 動画ごとのコメント。親の直後にその返信を配置。
- `output/all_comments.csv`: 今回正常に取得できた動画をまとめたCSV。
- `output/summary.json`: 動画名、親コメント数、返信数、API呼び出し数、エラーと件数差異。
- `output/<動画ID>.partial.csv`: 途中で失敗・中断した場合の取得済みデータ。正常完了したCSVとは区別します。再実行時は最初から取得します。

UTF-8 BOM付きCSV。改行・カンマ・引用符を含む本文もCSV標準のエスケープで保持します。Excel等へ取り込む際は本文とIDを文字列として指定してください（コメント本文が `=` などで始まる場合も原文を保持しています）。日時はAPIのUTC（`Z`）、取得日時もUTCです。

|列|内容|
|---|---|
|video_id / video_title|動画ID / タイトル|
|thread_id|スレッドID|
|comment_id|コメントの一意なID|
|parent_comment_id|返信先の親コメントID。親コメントは空欄|
|comment_type|comment=親、reply=返信|
|author|投稿者表示名|
|like_count|取得時点の高評価数|
|published_at / updated_at|投稿日時 / 更新日時|
|text|コメント本文（プレーンテキスト）|
|comment_url|当該コメントへのURL|
|fetched_at|取得開始日時|

`parent_comment_id` と `comment_id` を照合すると親子関係を復元できます。APIが返す返信先はトップレベルコメントです。本文の @メンションから「返信同士の会話関係」を推測しません。

## 取得範囲とエラー

`commentThreads.list` で全ページの親コメントを取得し、返信がある親には `comments.list(parentId=...)` を全ページ実行します。IDで重複を除去し、返信数の差異はサマリーに記録します。429・5xx・一時的な通信障害は最大5回試行します。動画単位の失敗後も次の動画を処理し、1本でも失敗した場合は終了コード1を返します。

対象はAPIキーで閲覧できる公開コメントです。削除済み、非公開、審査待ち等は取得できません。コメント無効、キーの制限、API未有効化、クォータ超過はエラーになります。取得中の追加・削除・高評価の変化により、動画統計や返信数とは差が生じる場合があります。APIには全コメントを同一時点で固定する機能がないため、厳密なスナップショットは保証しません。過去の成功CSVは失敗時には上書きしないため、今回の成否は必ず `summary.json` で確認してください。

公式仕様:
- https://developers.google.com/youtube/data/reference/rest/v3/commentThreads/list
- https://developers.google.com/youtube/data/reference/rest/v3/comments/list
- https://developers.google.com/youtube/data/guides/implementation/comments

## 検証

```sh
python3 -m unittest discover -s tests -v
```
