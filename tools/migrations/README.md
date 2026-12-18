# セクション ID をコメント形式へ移行する

旧形式のセクション ID があるプロジェクト向けの一度限りの手順です。旧形式をそのまま使う場合は移行不要です。共有プロジェクトでは、作業前に文書を読み取る側の doc-link を更新してください。

1. このリポジトリのルートから、移行対象の Markdown（リンク元を含む）を指定して試行します。文書や索引は変更されません。

   ```sh
   uv run --locked tools/migrations/migrate_dlid_comments.py --dry-run --root /path/to/project --dirs docs
   ```

2. JSON の `diff` と `unresolved` を確認します。`record_stale` は移行前からハッシュが一致していない参照です。そのハッシュは確認済みとして更新されません。移行対象の外からのリンクは検査しません。
3. 試行内容を適用するときは、`--dry-run` を `--apply <trial_token>` に置き換えます。試行後に対象や変更内容が変わっていれば、適用は拒否されます。編集した場合は試行からやり直してください。
4. 残った箇所を確認し、`check-dlid`、`check-links`、`index-docs` の順で検査と索引更新を行います。
