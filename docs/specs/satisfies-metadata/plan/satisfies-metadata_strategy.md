# satisfies-metadata 実装戦略

## 調査した範囲

| 対象                                                                       | 状態                                                                                                                                                                                                                                                                                                 |
| -------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| REQ-009_satisfies-metadata.md                                              | 読んだ（全文。この feature の要件定義書）                                                                                                                                                                                                                                                            |
| DES-019_satisfies_metadata_design.md                                       | 読んだ（全文。この feature の設計書）                                                                                                                                                                                                                                                                |
| agent_data_exchange_rules.md                                               | 読んだ（全文）                                                                                                                                                                                                                                                                                       |
| doc-link_implementation_rules.md                                           | 読んだ（全文）                                                                                                                                                                                                                                                                                       |
| plugin_claude_code_authoring_guide.md                                      | 読んだ（全文）                                                                                                                                                                                                                                                                                       |
| plugin_claude_code_reference.md                                            | 読んだ（全文）                                                                                                                                                                                                                                                                                       |
| plugin_implementation_guidelines.md                                        | 読んだ（全文）                                                                                                                                                                                                                                                                                       |
| plugin_script_error_output_rules.md                                        | 読んだ（全文）                                                                                                                                                                                                                                                                                       |
| plugin_uv_usage_rules.md                                                   | 読んだ（全文）                                                                                                                                                                                                                                                                                       |
| DES-001_system-overview.md                                                 | 読んだ（検索が返した節）                                                                                                                                                                                                                                                                             |
| DES-002_execution-responsibilities.md                                      | 読んだ（検索が返した節）                                                                                                                                                                                                                                                                             |
| DES-003_data-model.md                                                      | 読んだ（検索が返した節）                                                                                                                                                                                                                                                                             |
| DES-004_state-machines.md                                                  | 読んだ（検索が返した節）。関係しないと判断: 状態遷移は増えない                                                                                                                                                                                                                                       |
| DES-005_indexing.md                                                        | 読んだ（検索が返した節）                                                                                                                                                                                                                                                                             |
| DES-006_search.md                                                          | 読んだ（検索が返した節）。関係しないと判断: [DLID]の解決と検索は変わらない                                                                                                                                                                                                                           |
| DES-007_references-impact.md                                               | 読んだ（検索が返した節）                                                                                                                                                                                                                                                                             |
| DES-008_content-rules.md                                                   | 読んだ（検索が返した節）                                                                                                                                                                                                                                                                             |
| DES-009_verification.md                                                    | 読んだ（検索が返した節）                                                                                                                                                                                                                                                                             |
| DES-010_skill-composition.md                                               | 読んだ（検索が返した節）                                                                                                                                                                                                                                                                             |
| DES-011_backend-switch.md                                                  | 読んだ（検索が返した節）                                                                                                                                                                                                                                                                             |
| DES-017_markdown_files_design.md                                           | 読んだ（検索が返した節）                                                                                                                                                                                                                                                                             |
| DES-018_markdown_files_detail_design.md                                    | 読んだ（検索が返した節）                                                                                                                                                                                                                                                                             |
| docs/specs/design/README.md                                                | 読んだ（検索が返した節）                                                                                                                                                                                                                                                                             |
| DES-012_dlid-comment.md                                                    | 読んだ（検索が返した節）。関係しないと判断: 移行は変えない。ハッシュの計算を同じ部品から得るので、決まりの変更は自動で及ぶ                                                                                                                                                                           |
| REQ-007_dlid-comment.md                                                    | 読んだ（検索が返した節）。関係しないと判断: 移行の範囲は変わらない                                                                                                                                                                                                                                   |
| ADR-014_dlid_index.md                                                      | 読んだ（検索が返した節）。関係しないと判断: 依存の向きは変わらない                                                                                                                                                                                                                                   |
| DES-015_reference_update_design.md                                         | 読んだ（検索が返した節）                                                                                                                                                                                                                                                                             |
| DES-016_reference_update_detail_design.md                                  | 読んだ（検索が返した節）                                                                                                                                                                                                                                                                             |
| REQ-008_reference-update.md                                                | 読んだ（検索が返した節）                                                                                                                                                                                                                                                                             |
| REQ-001_overview.md                                                        | 読んだ（検索が返した節）                                                                                                                                                                                                                                                                             |
| REQ-002_document-id.md                                                     | 読んだ（検索が返した節）                                                                                                                                                                                                                                                                             |
| REQ-003_toc.md                                                             | 読んだ（検索が返した節）                                                                                                                                                                                                                                                                             |
| REQ-004_search.md                                                          | 読んだ（検索が返した節）。関係しないと判断: 検索は変わらない                                                                                                                                                                                                                                         |
| REQ-005_references.md                                                      | 読んだ（検索が返した節）                                                                                                                                                                                                                                                                             |
| REQ-006_backend-switch.md                                                  | 読んだ（検索が返した節）。関係しないと判断: 検索基盤は変わらない                                                                                                                                                                                                                                     |
| 逆引き: `content_hash` の関数（`plugins/`・`tests/`）                      | 計算を呼ぶのは `change_set.py`・`link_check.py`・`migrations/dlid_comments.py`。値の比較だけに使うのは `impact_candidates.py`・`references.py`・`resolve_dlid.py`。どれも同じ関数を通るので、決まりを直すのは `content_hash.py` の 1 か所で足りる。`content_hash` を import するテストは 27 ファイル |
| 逆引き: `sha256`・`hash_bytes`（`plugins/`）                               | `content_hash.py` のほかは、移行の試行のトークンと、doc-db の KEY だけ。文書の[内容ハッシュ]を別に計算する所は該当なし                                                                                                                                                                               |
| 逆引き: `read_direct_mentions`（`plugins/`・`tests/`）                     | 使うのは `list_sections.py` だけ。テストは `test_markdown_reader.py`                                                                                                                                                                                                                                 |
| 逆引き: `_markdown_parser`・`meta` の `end`（`plugins/`）                  | `meta` の `end` を持つ子を、`_read_mentions` がリンクかコードとして扱う。インラインの HTML にも位置を記録すると、コメントの中の[DLID]が「リンクの中」に変わってしまう。`definition_position.py` と `migrations/dlid_comments.py` も同じ解析器を使うが、インラインの HTML の `end` は読まない         |
| 逆引き: `detail_file` の関数（`plugins/`・`tests/`）                       | 呼び出しごとに別のファイルへ書く関数は、書いて標準出力まで返す形だけ。同じファイルを 2 度書く公開の関数は該当なし                                                                                                                                                                                    |
| 逆引き: `list-sections`・`list_sections`（リポジトリ全体）                 | SKILL.md、README 2 つ、`tests/README.md`、`coverage_map.md`、`test_dependency_direction.py`、手動確認の手順、横断シナリオ。引数と出力の契約は変えない                                                                                                                                                |
| 逆引き: `list_markdown`・`RealPaths`・`read_text`（`plugins/`）            | [DLID]から箇所への対応を作るのは `link_check.py` の `_Checker` と、この feature の節探索。名指しされた文書を決めるのは `list_sections.py` の `_Documents` だけ。`dlid.py` の収集は、値の集合だけを作る別の役割                                                                                       |
| 逆引き: SKILL を足すときに求められるもの（`tests/doc-link/distribution/`） | 入口 script とロックファイル、SKILL ごとのテストの置き場、モジュールごとのテスト、終了コードの表、`test_dependency_direction.py` の一覧、`coverage_map.md`                                                                                                                                           |

関係しないと判断した文書は、読んだうえで、この feature が記述を変えないと確かめたものである。

## 既存実装との不一致

パスは `plugins/doc-link/` からの相対である。

| 既存実装                                                                                                              | 新仕様との食い違い                                                                                                                                                        | 処置                                                                                                                                                      |
| --------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `scripts/content_hash.py` の `_hash_range`                                                                            | 除くのは[リンク定義]の行だけ。新仕様は、見出しの行以外のコメントと、コメントだけの行に続く空行も除く。範囲ごとでなく、文書全体で 1 回除く（「内容ハッシュから除く範囲」） | 修正。除く範囲を文書ごとに 1 回求め、文書と節の両方で使う形に組み直す。公開する関数の名前と引数は変えない                                                 |
| `scripts/markdown_reader.py`                                                                                          | コメントの位置を返す関数が無い。インラインの HTML の位置を記録していない（「コメントの読み取り」）                                                                        | 修正。位置の記録と、コメントの一覧の関数を加える。`_read_mentions` は、位置の記録が増えても、リンク・画像・インラインコードだけを除く範囲とするように直す |
| `skills/list-sections/scripts/list_sections.py` の `_direct_mentions_of`                                              | 宣言の中の[DLID]を[直書き]として返す（「直書きの照会から除く」）                                                                                                          | 修正。宣言の行を除く                                                                                                                                      |
| 同じファイルの `_Documents`・`_locate_by_path`・`CHECK_REASONS`・`MAX_DOCUMENTS`・`_requested_values`・`_sections_of` | 対応の照会も同じ規則を使うが、SKILL の中にある。ほかの SKILL の script は参照できない（「check-satisfies」）                                                              | 分割。共通モジュール `scripts/named_documents.py` へ移し、`list_sections.py` はそれを使う。[文書 ID]の決め方だけは、照会ごとに違うので、使う側が渡す      |
| `scripts/link_check.py` の `_Checker` の `_entity`・`_read`・`_list`・`_read_all`・`_places`                          | 節探索と同じ「[プロジェクトルートの下の Markdown]をすべて読み、[DLID]から箇所への対応を作る」処理を、非公開で持つ（「節の探索」）                                         | 統合。共通モジュール `scripts/project_documents.py` へ移し、`link_check.py` と `section_lookup.py` が使う。参照の検査の結果と、読む時機は変えない         |
| `scripts/detail_file.py`                                                                                              | 同じ結果ファイルを、書く前と後の 2 度書く公開の関数が無い（「責務を実現する手段」「update-satisfies」）                                                                   | 修正。パスを渡して書く関数を 1 つ加える                                                                                                                   |
| `tests/doc-link/distribution/` の一覧と対応表                                                                         | 新しいモジュール・SKILL・受け入れ条件を知らない                                                                                                                           | 修正。`test_coverage_map.py` の、要件の受け入れ条件を 1 項目ずつ確かめる検査を、REQ-009 にも使える形にする                                                |

**方針**: 宣言そのものは新しく作り、文書を読む・探す・名指しする・置き換える処理は、既存のものを共通にして使う。既存の SKILL の結果で変わるのは、[内容ハッシュ]の決まりと、[直書き]から宣言を除くことの 2 つだけとする。移す・統合する作業では、結果を変えない。

**依存により残す旧実装**: なし

## 既存の実装の使い方と、新しく作るもの

| 実現すること                                                                  | 扱い       | 現行の実装                                                                                            | 同じ役割を探した語と範囲（新しく作るとき）                                                                                                                                             |
| ----------------------------------------------------------------------------- | ---------- | ----------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 文書の一覧、パスを読んでよいかの判断                                          | 使う       | `scripts/markdown_files.py`                                                                           | —                                                                                                                                                                                      |
| 見出し・節の範囲・[DLID]の読み取り                                            | 使う       | `scripts/markdown_reader.py` の `read_document`                                                       | —                                                                                                                                                                                      |
| 書き込んでよい文書の判断                                                      | 使う       | `scripts/scope_registry.py` の `all_recorded_spec`、`scripts/target_spec.py` の `expand`・`RealPaths` | —                                                                                                                                                                                      |
| 権限の確認、直前の照合、置き換え、取り消し                                    | 使う       | `scripts/document_replace.py`                                                                         | —                                                                                                                                                                                      |
| 引数の解析、標準出力、時点                                                    | 使う       | `scripts/script_args.py`・`script_output.py`・`clock.py`                                              | —                                                                                                                                                                                      |
| 宣言の読み取りと、宣言の行の作成（`scripts/satisfies.py`）                    | 新しく作る | 該当なし                                                                                              | `satisfies`・`html_block`・`html_inline`・`<!--`（`plugins/`）→ HTML を読むのは、見出しの[セクション ID]、明示アンカー（移行を含む）、[直書き]の取り出しだけ。宣言を読むものは該当なし |
| 節の所在・原文・今の[内容ハッシュ]（`scripts/section_lookup.py`）             | 新しく作る | 箇所の対応は `project_documents.py`（上の統合）を使う。`resolve_dlid.py` は索引を読むので使えない     | `resolve`・`locate`・`list_markdown`・`section_id`（`plugins/`）→ 原文を返すものは該当なし                                                                                             |
| 書き込みの計画（`skills/update-satisfies/scripts/satisfies_plan.py`）         | 新しく作る | 該当なし                                                                                              | `plan`（`plugins/`）→ `link_rewrite_plan.py`・`embed_plan.py` は、[リンク定義]と[DLID]の書く値を決めるもので、役割が違う                                                               |
| 宣言の書き込みと検証（`skills/update-satisfies/scripts/satisfies_writer.py`） | 新しく作る | 置き換えは `document_replace.py` を使う。流れは `link_writer.py` を手本にする                         | `writer`・`verify`（`plugins/`）→ `link_writer.py`・`dlid_writer.py` の検証は、[リンク定義]と見出しに固有                                                                              |
| 対応の集計（`skills/check-satisfies/scripts/satisfies_trace.py`）             | 新しく作る | 該当なし                                                                                              | `trace`・`referrers`・`impact`（`plugins/`）→ `find_referrers.py`・`impact_candidates.py` はリンクだけを数える                                                                         |
| 4 つの SKILL と入口の script                                                  | 新しく作る | 書き方は `update-links`・`list-sections` を手本にする                                                 | —                                                                                                                                                                                      |

## アプローチ

**選択**: リスク駆動とボトムアップの組み合わせ

**根拠**:

- いちばん影響が広いのは、[内容ハッシュ]の決まりの変更である。索引・参照の検査・変更影響候補・検索前の検査が、すべてこの値を使う。最初に変え、既存の値が変わらないことを確かめてから、上に積む
- 書き込みは、読み取りの部品で結果を確かめる。読めない宣言を書いても気づけないので、読み取りを先に作る
- 読み出す 3 つの操作は、利用者の文書を変えない。書き込みより先に完成させ、実際の文書で確かめる

## フェーズ

### フェーズ 1: 宣言を読めて、既存の操作に影響しない

- **目標**: 手で書いた宣言が、書式の誤りの種類とともに読める。宣言を加えても、文書と節の[内容ハッシュ]が変わらない。`list-sections` が宣言の中の[DLID]を返さない
- **スコープ**: DES-019「コメントの読み取り」「内容ハッシュから除く範囲」「宣言の読み取り」「直書きの照会から除く」
- **検証ポイント**:
  - 変える前の計算で得た固定の値と、変えた後の値が、コメントの無い文書で同じである
  - 無作為に並べた文書で、宣言の有無によって[内容ハッシュ]が変わらない
  - 全テストの成功

### フェーズ 2: 宣言を使って、節と対応を取り出せる

- **目標**: `get-satisfies`・`read-sections`・`check-satisfies` が、索引の無いプロジェクトでも動く
- **スコープ**: DES-019「節の探索」「共通の決まり」「get-satisfies」「read-sections」「check-satisfies」。`project_documents.py` への統合と、`named_documents.py` への分割を含む
- **検証ポイント**:
  - 統合と分割を終えた時点で、`check-links`・`update-links`・`list-sections` の既存のテストが、テストを変えずに成功する
  - 作業ツリーのプラグインを読み込み、DES-019 と REQ-009 に対して 3 つの SKILL を実行し、結果が文書の内容と合う

### フェーズ 3: 宣言を書き込める

- **目標**: `update-satisfies` で、宣言を加える・置き換える・消す・確認の記録を更新できる
- **スコープ**: DES-019「計画の作り方」「書く位置と消す範囲」「書いた後の検証」「update-satisfies」
- **検証ポイント**:
  - 無作為に並べた文書で、書いて消すと、元の原文と 1 バイトも違わない。書いたとおりに読める
  - 書き込みの失敗のそれぞれで、文書と終了コードが設計のとおりになる

### フェーズ 4: 説明をそろえ、実際の文書で使う

- **目標**: 利用者が README だけで使える。この feature の設計書の宣言に、確認の記録が付いている
- **スコープ**: DES-019「テスト」。`README.md`・`ja/README.ja.md`・`tests/README.md`・`coverage_map.md`・`tests/doc-link/manual/`
- **検証ポイント**:
  - `coverage_map.md` に、REQ-009 の受け入れ条件が 1 項目ずつある
  - DES-019 の宣言に `update-satisfies` で確認の記録を付け、`check-satisfies` の誤りと未確認が 0 件になる。索引を更新し、`check-impact` の候補が 0 件になる

## リスクと対策

| リスク                                                                         | 影響度 | 対策（どのフェーズで潰すか）                                                                                               |
| ------------------------------------------------------------------------------ | ------ | -------------------------------------------------------------------------------------------------------------------------- |
| [内容ハッシュ]が、コメントの無い文書でも変わり、利用者のすべての記録が古くなる | 高     | フェーズ 1 の最初に、変える前の値を固定したテストを置いてから、計算を直す                                                  |
| 引用・リスト・HTML ブロックの中で、除く範囲と書く範囲がずれる                  | 高     | 決まりは試作で約 7 万 8 千件を確かめてある。フェーズ 1 と 3 で、同じ作り方の無作為の試験を恒久的なテストにする             |
| 文中のコメントの位置を記録したことで、`list-sections` の理由の区別が変わる     | 中     | フェーズ 1。既存の理由のテストを変えずに成功させる。文中のコメントの中の[DLID]が[直書き]のままであることを、テストに加える |
| `link_check.py` の統合で、参照の検査の結果か、読む時機が変わる                 | 中     | フェーズ 2 の最初に、統合だけを行い、既存のテストを変えずに成功させてから、節探索を作る                                    |
| 見出し以外にコメントのある文書が、更新の後に一度だけ「変わった」と検出される   | 低     | 設計のとおりで、不具合ではない。フェーズ 4 で README に書く                                                                |
| 解析の回数が増えて遅くなる                                                     | 低     | 今の計算は、文書 41 件で 0.29 秒。フェーズ 1 の後に同じ条件で測り、結果を報告する                                          |

## この計画の外で行うこと

- **既存の仕様への統合**: 実装を終えた後に行う。変える所は、DES-019「既存の設計から変わること」のほか、REQ-001 の NFR-004 と §5.1、REQ-002 の §6.1.10（確かめるために読む文書の使いどころ）と AC-030、REQ-003 の §10.1.2、REQ-005 の FR-034、設計書の一覧 `docs/specs/design/README.md` である
- **既存の設計書への宣言の書き込み**: 統合の後に、節ごとに読んで決める
- **版の更新と CHANGELOG**: 公開の手順で行う
