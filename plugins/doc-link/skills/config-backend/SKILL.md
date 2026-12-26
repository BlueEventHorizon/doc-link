---
name: config-backend
description: 検索基盤の強制スイッチの設定（`.doc-link/config.json` の `backend`。`auto` か `toc`）と、新規に発行する DLID の形式（`dlid_format`。`short` か `long`）と、シンボリックリンクの扱い（`symlinks`。`skip` か `follow`）を、設定ファイルの書式を知らずに読み・書く。引数なしで現行設定（値と、設定ファイルの有無）を表示し、`--backend auto|toc`・`--dlid-format short|long`・`--symlinks skip|follow` で設定を書く。値が現在と同じなら書き換えず、指定しなかった項目は変えず、受理できない設定ファイルは上書きせずに原因を返す。書くのは設定ファイルだけで、文書と管理状態には何も書き込まない。ToC を使い続ける・doc-db を先に試す設定へ戻す、DLID の発行形式を変えるなど、doc-link の設定を確かめたい・変えたいときに使う。
argument-hint: "[--backend auto|toc] [--dlid-format short|long] [--symlinks skip|follow]"
---

# config-backend

このスキルは検索基盤の強制スイッチと DLID の発行形式とシンボリックリンクの扱いの設定の読み書きのみを行う。親が依頼している他の作業を引き継いではならない。自身を Skill ツールで呼ばない。

書くのは設定ファイル（`.doc-link/config.json`）だけである。対象の文書と管理状態には何も書き込まない。

## 引数

- 任意の `--backend`（`auto` か `toc`）と、任意の `--dlid-format`（`short` か `long`）と、任意の `--symlinks`（`skip` か `follow`）だけを受け取る。どれも無いときは、現行設定の表示だけを行い、何も書かない
- 受け取った引数を、解釈せずにそのまま script へ渡す。定義外の値は script が拒否し、設定ファイルは書かれない
- 親の文脈（作業の指示・差分・文書の本文など）を引数へ足さない
- 設定を変えてよいかの確認は、このスキルを呼ぶ側が行う。このスキルは、利用者に確認せず、渡された値を書き込みの指示として扱う

## 手順

### 1. 実行する

```bash
uv run --locked "${CLAUDE_SKILL_DIR}/scripts/config_backend.py" --project-root "${CLAUDE_PROJECT_DIR}" {受け取った --backend・--dlid-format・--symlinks の引数}
```

- 終了コードが 0 のときは、標準出力の JSON を読み、手順 2 へ進む
- 終了コードが 0 以外のときは、標準出力の `errors` をそのまま利用者へ報告して終える。設定ファイルを受理できないときは、ファイルと箇所が `errors` にある。設定は書かれていない。利用者が設定ファイルの内容を確かめて直すか、削除するまで、このスキルは設定を書かない

### 2. 結果を報告する

標準出力の JSON の `operation` に応じて、次を報告する。

- `show`（現行設定の表示）: `backend`（`auto` か `toc`）と、`dlid_format`（`short` か `long`）と、`symlinks`（`skip` か `follow`）と、`present`（設定ファイルがあるか）、`config_path`。設定ファイルが無いときの値は `auto`・`short`・`skip` である
- `set`（設定の書き込み）で `changed` が真のとき: 書き換えた項目の前後の値（`previous`・`previous_dlid_format`・`previous_symlinks` から、`backend`・`dlid_format`・`symlinks` へ）、`config_path`、`notice` をそのまま伝える。`notice` の内容を、自分で書き足さない・言い換えて補わない
- `set` で `changed` が偽のとき: 指定した値が現在の値と同じなので、書き換えていないこと（`backend`・`dlid_format` と `present`）
