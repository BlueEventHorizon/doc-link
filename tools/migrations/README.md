# 移行ツール

## 管理状態の配置を分ける（`migrate_state_layout.py`）

管理状態（`.doc-link/`）の配置は、[DLID 索引]（`documents/`）と[ToC]（`toc/`、`toc/documents/`）に分かれています。旧配置（`documents/` に要約と事実が同居し、`tocs/` に[確定 ToC]がある）のプロジェクトは、doc-link を更新した後、最初に一度だけ移行します。移行するまで、旧配置の記録を読んだ SKILL は「旧配置の文書情報である」と報告して止まります。

```sh
uv run --locked tools/migrations/migrate_state_layout.py ~/projects/my-project          # 件数の確認だけ（何も書かない）
uv run --locked tools/migrations/migrate_state_layout.py ~/projects/my-project --apply  # 移行する
```

- 移行は、新配置を一時ディレクトリに組み立て、実際の読み取りで、移行前の[確定 ToC]（所属・節・参照・最終検査状態・反映済みハッシュ）と一致することを確かめてから書きます。一致しなければ何も書きません。
- 何度実行しても同じ結果になります。途中で止まったときは、もう一度実行してください。
- 旧形式にだけある検査の時点（`checked_at`）と title の記録（`recorded_content_hash`）は、移すときに除きます。逆参照は保存せず、参照から導きます。
- 文書の内容は変えません。

## セクション ID をコメント形式へ移行する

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
