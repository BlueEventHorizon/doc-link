---
name: check-dlid-index
description: DLID 索引が現物の文書に対して最新かを検査する。DLID 索引が未構築か、更新が要らないか、更新が必要か（新規・移動・内容変更・参照の違い・セクションの変更の件数）、判定できないかを返す。変更のある文書の一覧は作業ファイルに書く。ToC は読まない。対象の文書と管理状態には何も書き込まない。resolve-dlid や check-impact を使う前や、文書を変更した後に DLID 索引が古くなっていないかを確かめたいときに使う。
---

# check-dlid-index

このスキルは DLID 索引の鮮度の検査のみを行う。親が依頼している他の作業を引き継いではならない。自身を Skill ツールで呼ばない。

対象文書と管理状態には何も書き込まない。DLID 索引・対象文書を読むだけで、ToC を読まない。書くのは、結果の明細の作業ファイル（`.temp/doc-link/check-dlid-index/`）だけである。DLID 索引の構築・更新は `index-dlid` の責務であり、このスキルでは行わない。

## 引数

- ToC 識別キーと Index 対象指定だけを受け取る。`index-dlid` と同じ形式である（`--key <キー>` と、`--paths`・`--paths-json`・`--paths-file`・`--dirs`・`--dirs-json`・`--exclude`・`--exclude-json` のいずれか。対象の指定は必須で、プロジェクト全体は `--dirs .` と明示する。指定の無い実行と、廃止した `--all` は、文書を読み書きせずに拒否される。シンボリックリンクは、設定 `symlinks`（既定は対象にしない）に従う）。`--target-file <パス>` は、doc-link の script が書いた対象指定ファイルを渡す形式で、ほかの対象の引数と併せて渡されない
- 受け取った引数を、解釈せずにそのまま script へ渡す。引数の検証は script が行い、反する指定は拒否される
- 親の文脈（作業の指示・差分・文書の本文など）を引数へ足さない

## 手順

### 1. 検査する

```bash
uv run --locked "${CLAUDE_SKILL_DIR}/scripts/check_dlid_index.py" --project-root "${CLAUDE_PROJECT_DIR}" {受け取った対象指定の引数}
```

- 終了コードが 0 のときは、標準出力の JSON を読み、手順 2 へ進む。未構築・更新不要・更新必要は、どれも検査が完了しており、終了コードは 0 である
- 終了コードが 0 以外のときは、標準出力の `errors` をそのまま利用者へ報告して終える。対象指定の拒否と、鮮度を判定できなかった場合（判定できなかった対象と原因が `errors` にある）の両方がここに当たる。判定できなかった場合に、最新である、または古いと読み替えて報告しない

### 2. 結果を報告する

標準出力の JSON は件数までを持つ。変更のある文書・セクションごとの明細は、`detail_path` のファイル（明細ファイル）にある。

標準出力の JSON の `status` に応じて、次を報告する。

- `not_built`: DLID 索引が未構築であること。`index-dlid` で構築できる
- `up_to_date`: 更新が要らない（最新である）こと
- `update_needed`: 更新が必要であること。あわせて `counts` を示す。変更の種別ごとの文書の件数（`new`・`path_changed`・`content_changed`・`references_changed`）、変更のあるセクションの件数（`sections`）、ID 未付与・ID 重複で記録に入れない文書の件数（`missing_id`・`duplicate_id`）。ID 未付与・ID 重複は、それだけでは更新必要にならない
- `problems`・`warnings`: 存在しない・Markdown でない指定など。あれば、あわせて報告する

明細ファイルは、報告に文書ごとの明細が要るときだけ読む。件数が多いときは、一度に全部を読まない。

- `documents`: 変更のある文書ごとに、`kinds`、変更前後のパス、索引済みハッシュ（`old_hash`）と現在ハッシュ（`new_hash`）
- `sections`: 変更のあるセクション
- `excluded`: ID 未付与・ID 重複で記録に入れない文書
