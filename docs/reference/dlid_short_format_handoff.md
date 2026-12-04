# DLID 短縮形式（Issue #37）: 他プロジェクトへの引き継ぎメモ

一時的な文書である。他プロジェクト（doc-link を取り込んでいるもの）が実装を揃えたら削除する。

正本は次の 2 つで、このメモは仕様を写さない。食い違ったら、正本が正しい。

- 要件定義書: `docs/specs/requirement/REQ-002_document-id.md`（FR-001・D-075〜D-078、FR-002・D-076、AC-053・AC-054）、`docs/specs/requirement/REQ-006_backend-switch.md`（FR-029）
- 設計書: `docs/specs/design/DES-008_content-rules.md`（§1）、`docs/specs/design/DES-005_indexing.md`（§2.1）、`docs/specs/design/DES-011_backend-switch.md`（§2.1・§2.4）

## 先方の実装との違い（揃えてほしい点）

1. **短縮形式は `dl-` ＋ 小文字 6 文字である。`d~` ではない。** `~` は GitHub の見出しで取り消し線になりうる（利用者が GitHub で確認済み）。長い形式は `DLID-` ＋ 小文字 12 文字のままである。チェックサムは持たない
2. **書式の定義は 1 か所に置く。** `markdown_reader.DLID_FORMATS`（形式の名前 → プレフィックス・値部分の文字数）が唯一の定義で、認識・末尾の語の取り出し・本文からの除去・発行・設定の検証が、すべてこれを使う。ほかのモジュール・docstring・テストに `DLID-` や 12 を直書きしない
3. **認識は語単位である。**
   - `find_dlid_at_end`: 末尾の空白を除いた最後の語が、DLID と完全に一致するときだけ DLID とする。語の途中に含まれる文字列は DLID としない
   - `strip_dlids`: 前後の文字が英数字でない位置の DLID だけを除く
4. **発行形式は設定で決める。** `.doc-link/config.json` の `dlid_format`（`"short"` か `"long"`。既定は `"short"`）。発行の実行ごとの引数は無い。`config-backend` に `--dlid-format short|long` を足し、指定しなかった項目は変えない。定義外の値は `argparse` が拒否する（終了コード 2）
5. **発行時に衝突を避ける（D-076）。** 候補を、対象文書・プロジェクトルート配下の全 Markdown（`--all` の走査範囲）・同じ発行で採用済みの DLID と照合し、一致したら候補だけを引き直す。100 回続けて衝突したら、何も書き込まずに失敗する（`issuance_failed`）。照合する集合は、発行が要るときに初めて作る（発行が無ければ、照合だけの文書は読まない）
6. **照合だけに読む文書が読めないときは、付与を止めず警告にする。** 読めない対象文書は、従来どおり失敗である。照合だけの文書は、重複の検出にも書き込みにも加えない
7. **設定ファイルの検証:** 受理できない設定（`dlid_format` が定義外など）では、`embed-dlid` は何も書き込まず終了コード 1 で止まる
8. **`config_backend.py` の PEP 723 に `markdown-it-py` を足し、ロックを更新する。** `backend_config` が `markdown_reader` を import するため（足さないと入口 script が起動しない）

## 古い版が混ざるときの危険

- 古い版は短縮形式を DLID として認識しない。短縮形式の見出しへ別の DLID を足す、または上書きする。**短縮形式を発行する前に、そのプロジェクトを使うすべての利用者が、認識できる版へ更新する**
- 古い版の `backend_config` は未知のキー（`dlid_format`）を拒否する。`dlid_format` を書いた設定ファイルがあると、古い版は構築・検索を止める

## 共有したいテストの観点

- 両形式の認識、大文字・長さ違い・文字集合外（`i`・`l`・`o`・`u`）・語の途中・末尾の空白（`ShortFormatTest`）
- 形式の混在した文書で、既存の DLID が書き換えられない
- 発行: 形式ごとの書式、既定が短縮形式、乱数のビット数が文字数 × 5、定義外の形式の拒否
- 衝突回避: 対象外の文書との衝突の引き直し、同じ計画の中での重複なし、100 回の上限（99 回目までの衝突のあとの成功を含む）、読めない照合だけの文書は警告、読めない対象文書は失敗
- `dlid_format` の設定: 既定、他のキーを保つ書き込み、同じ値は書き換えない、定義外の値と受理できないファイルは上書きしない

テストの置き場（このリポジトリ）: `tests/doc-link/scripts/test_markdown_reader.py`・`test_dlid.py`・`test_embed_plan.py`・`test_backend_config.py`、`tests/doc-link/config-backend/test_config_backend.py`、`tests/doc-link/embed-dlid/test_embed_dlid.py`。要件との対応は `tests/doc-link/distribution/coverage_map.md` の AC-053・AC-054。
