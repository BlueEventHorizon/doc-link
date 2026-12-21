# セクション ID をコメント形式へ移行する

旧形式のセクション ID、または直前に空白のあるコメント形式（`## 概要 <!-- dl-… -->`。GitHub の見出しアンカーの末尾に `-` が付く）があるプロジェクト向けの一度限りの手順です。ID の値は保ち、旧形式はコメント形式にし、直前の空白は除きます。旧形式をそのまま使う場合は移行不要です。共有プロジェクトでは、作業前に文書を読み取る側の doc-link を更新してください。

`doc-link` リポジトリのルートから、移行したいプロジェクトのルートだけを渡します。

```sh
uv run --locked tools/migrations/migrate_dlid_comments.py ~/projects/my-project
```

パスの途中で Tab を押すと補完できます。`~` を使う場合は引用符で囲まないでください。

移行先の `.doc_structure.yaml` を読み、`rules` と `specs` に設定された Markdown を選んで試行します。最初の表示は件数の要約だけで、文書には書き込みません。`d` で差分と未解決箇所を確認し、適用する場合は `y`、書き込まず終了する場合は Enter を押してください。試行後に対象や変更内容が変わった場合は、適用せず終了します。

未解決箇所は自動修正されません。たとえば `record_stale` は移行前からハッシュが一致していない参照です。移行対象外の文書からのリンクは検査しません。適用後は残った箇所を確認し、`check-dlid`、`check-links`、`index-docs` の順で検査と索引更新を行ってください。

## 移行ツールのテスト

このツール専用のテストは同じディレクトリにあります。リポジトリのルートから実行してください。

```sh
uv run --python 3.15 --exclude-newer '3 days' --with markdown-it-py --with PyYAML \
  python -m unittest discover -s tools/migrations -p 'test_*.py'
```
