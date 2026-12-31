# doc-link のテスト

テストは 3 種類ある。どれも、使う文書と手順をこのディレクトリに残す。

- 自動テスト（`test_*.py`）: AI を介さない振る舞いを確かめる
- テスト用の文書（`doc-link/fixtures/`）: 自動テストと手動確認が使う
- 手動確認（`doc-link/manual/`）: AI の判断、SKILL の経路、実際の[doc-db]を確かめる

## 実行方法

```bash
# すべて
uv run --python 3.15 --exclude-newer "3 days" --with markdown-it-py python -m unittest discover -s tests -p 'test_*.py'

# 1 つのファイルだけ
uv run --python 3.15 --exclude-newer "3 days" --with markdown-it-py python tests/doc-link/scenarios/test_dlid_first.py
```

自動テストは、文書を一時ディレクトリに写して使う。リポジトリの文書と `.doc-link/` は書き換えない。

## テストを足すとき

- script を変えたら、対応するテストを同じ変更で足す。置き場は次の節の表で決める
- 確かめるために作った文書は、捨てずに `doc-link/fixtures/` に置く。既にある文書で足りるなら、それを使う
- 手で確かめた手順は、自動テストにする。AI を介するなど自動にできないものは、`doc-link/manual/` に書く
- 要件の受け入れ条件を確かめるテストは、`doc-link/distribution/coverage_map.md` に対応を書く

## 自動テスト

### スキルの入口（`doc-link/<スキル名>/`）

`test_<入口 script>.py` は、入口 script の引数・終了コード・標準出力・書き込む範囲を確かめる。`test_skill_md.py` は、`SKILL.md` の起動条件・手順・script の呼び方を確かめる。

| ディレクトリ       | 確かめる内容                                                                                                       |
| ------------------ | ------------------------------------------------------------------------------------------------------------------ |
| `check-dlid`       | [DLID]の未付与・重複の検出、件数と明細ファイル、何も書き込まないこと                                               |
| `check-dlid-index` | [DLID 索引]の鮮度（未構築・最新・更新が必要・判定できない）                                                        |
| `check-impact`     | 参照先が変わった参照の列挙、索引が古いときに返さないこと、[ToC]を読まないこと                                      |
| `check-links`      | 参照の検出事項の種別ごとの判定、添える情報、検出後の案内                                                           |
| `check-satisfies`  | 節どうしの対応、変わった満たす先と未確認の区別、宣言の誤りの種類、索引に依らないこと                               |
| `check-toc`        | [ToC]の鮮度と、再構築の規模                                                                                        |
| `config-backend`   | 設定の表示と書き込み、受理できない設定ファイルを上書きしないこと                                                   |
| `embed-dlid`       | [DLID]の付与、重複の原本の確定、書き込みの範囲、[文書スコープ]の記録                                               |
| `find-referrers`   | 渡した[DLID]を参照する箇所の列挙                                                                                   |
| `get-satisfies`    | 節の満たす先の照会、決められない理由、索引に依らないこと                                                           |
| `index-dlid`       | [ToC]を使わない[DLID 索引]の構築、複数のキー、途中の失敗と再実行                                                   |
| `index-docs`       | [ToC]の構築、[DLID 索引]を最初に完成させること、検索基盤の切り替え、`toc-updater` との受け渡し、作業ファイルの破損 |
| `issue-dlid`       | 書き込まない[DLID]の発行、既存の値との照合                                                                         |
| `list-sections`    | 節と[直書き]の照会                                                                                                 |
| `migrate`          | 移行の試行・承認・適用の入口                                                                                       |
| `query-docs`       | 検索前検査、二択の確認、検索基盤の切り替え、`query-worker` との受け渡し、結果ファイル                              |
| `read-sections`    | 節と文書の原文の取り出し、満たす先の取り出し、パスだけの取り出し、索引に依らないこと                               |
| `resolve-dlid`     | [DLID]の解決、[ToC]の有無・状態に依らないこと、結果ファイル                                                        |
| `update-links`     | リンク定義の書き直し、返す理由、書き込みの検証と取り消し                                                           |
| `update-satisfies` | 充足の宣言の書き込みと確認の記録の更新、何も書かない失敗の条件、書き込みの検証と取り消し、結果ファイル             |
| `query-worker`     | カスタム Agent の定義                                                                                              |
| `toc-updater`      | カスタム Agent の定義                                                                                              |

### 共通の部品（`doc-link/scripts/`）

`plugins/doc-link/scripts/<名前>.py` を、`test_<名前>.py` が 1 対 1 で確かめる。

| 分野               | テスト                                                                                                                                                                |
| ------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 文書の読み取り     | `markdown_reader`・`markdown_files`・`document_reading`・`named_documents`・`project_documents`・`section_lookup`・`content_hash`・`definition_position`・`satisfies` |
| 対象の確定         | `target_spec`・`scope_registry`                                                                                                                                       |
| [DLID]の発行と付与 | `dlid`・`embed_plan`・`embed_state_machine`・`dlid_writer`・`document_replace`                                                                                        |
| [DLID 索引]        | `dlid_index`・`dlid_change`・`dlid_index_check`・`state_store`・`change_set`                                                                                          |
| 参照               | `references`・`link_anchor`・`link_check`・`link_rewrite_plan`・`impact_candidates`                                                                                   |
| [ToC]              | `toc_previous`・`toc_change`・`toc_candidate`・`toc_check`・`update_plan`・`build_state_machine`・`ai_output_validator`                                               |
| 検索               | `search_prepare`・`body_terms`・`backend_config`・`backend_select`・`docdb_client`・`docdb_contract`・`docdb_identity`・`docdb_runtime`・`docdb_search`・`docdb_sync` |
| script の共通処理  | `script_args`・`script_output`・`detail_file`・`transition_table`・`clock`・`env_check`                                                                               |
| 移行               | `migrations/dlid_comments`（[セクション ID]の書式）・`migrations/state_layout`（管理状態の配置）・`migrations/registry`（移行の一覧）                                 |

### 通しの流れ（`doc-link/scenarios/`）

複数のスキルの入口 script を、利用者が使う順に通す。

| ファイル                                    | 確かめる内容                                                                                                                                                                               |
| ------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `test_dlid_first.py`                        | [DLID]の解決が、[ToC]の生成前・完成後・破損後、検索基盤の設定が不正なときも動くこと                                                                                                        |
| `test_index_docs_e2e_fixture.py`            | 移動・本文変更・中断・複数のキーでの、構築の完了結果（版、[確定 ToC]を書き換えたか、変更の件数）                                                                                           |
| `test_sample_project.py`                    | 実体のテスト用プロジェクトに、全スキルを通すこと                                                                                                                                           |
| `test_scenario_1_first_time.py`             | 初回の付与・検査・構築                                                                                                                                                                     |
| `test_scenario_2_3_move_and_change.py`      | 文書の移動と内容の変更                                                                                                                                                                     |
| `test_scenario_4_failure.py`                | 構築の失敗と、旧版の保持                                                                                                                                                                   |
| `test_scenario_5_multiple_keys.py`          | 複数の[ToC 識別キー]                                                                                                                                                                       |
| `test_scenario_6_out_of_scope_reference.py` | 対象の範囲の外への参照                                                                                                                                                                     |
| `test_scenario_7_later_reference.py`        | 後から書かれた参照                                                                                                                                                                         |
| `test_scenario_8_docdb_backend.py`          | 検索基盤に依らず、検査と解決が同じ結果を返すこと                                                                                                                                           |
| `test_reference_update_flow.py`             | 参照の検査から書き直しまで                                                                                                                                                                 |
| `test_reference_results_agree.py`           | 参照の検査と索引の構築が、同じ参照に同じ結果を返すこと                                                                                                                                     |
| `test_satisfies_flow.py`                    | 充足の宣言を書いた後も、索引と[ToC]の更新が要らないこと。読み出しの結果が、索引の有無で変わらないこと。HTML コメントのある文書が、[内容ハッシュ]の決まりの変更の後に一度だけ検出されること |
| `test_input_boundaries.py`                  | 不正な引数を、どの入口もエラーの JSON で拒否すること                                                                                                                                       |
| `test_external_config_absent.py`            | 呼び出し元の設定ファイルが無くても動くこと                                                                                                                                                 |

### 配布物の規約（`doc-link/distribution/`）

| ファイル                               | 確かめる内容                                                              |
| -------------------------------------- | ------------------------------------------------------------------------- |
| `test_dependency_direction.py`         | [DLID]の側の部品が、[ToC]の部品を使わないこと                             |
| `test_script_conformance.py`           | すべての `.py` にテストがあり、終了コードを宣言していること               |
| `test_script_environment.py`           | 依存の宣言とロック、`uv` での起動、一時ファイルの置き場                   |
| `test_skill_agent_conformance.py`      | `SKILL.md` とカスタム Agent の作成規約                                    |
| `test_distribution_references.py`      | 配布物が、開発用の文書を参照しないこと                                    |
| `test_no_external_config_reference.py` | 配布物が、呼び出し元の設定ファイルを読まないこと                          |
| `test_coverage_map.py`                 | `coverage_map.md`（要件とテストの対応の記録）が、実在するテストを指すこと |

### 補助の部品

- `doc-link/project_support.py`: 一時ディレクトリをプロジェクトにするテストの土台と、入口 script の呼び出し
- `doc-link/state_fixtures.py`: 管理状態を作る・読む部品
- `doc-link/markdown_samples.py`: 部品を無作為に並べた文書（乱数の種は固定）と、見出しの直後への行の追加
- `doc-link/scenarios/scenario_support.py`: 通しの流れで使う呼び出し。AI の生成は固定値で差し込む
- `doc-link/distribution/distribution_support.py`: 配布物の走査

## テスト用の文書（`doc-link/fixtures/`）

| ディレクトリ      | 中身                                                                                          | 使うテスト                                                      |
| ----------------- | --------------------------------------------------------------------------------------------- | --------------------------------------------------------------- |
| `dlid-first/`     | [DLID]の無い 2 文書。一方が他方を参照する。付与から確かめるときに使う                         | `test_dlid_first.py`、`manual/index-docs_manual.md`             |
| `index-docs-e2e/` | [DLID]を付けた 4 文書。移動と本文変更を試すときに使う                                         | `test_index_docs_e2e_fixture.py`、`manual/index-docs_manual.md` |
| `sample-project/` | 要件・設計・計画・ルールと、境界の文書（空、見出し無し、重複、閉じていない frontmatter など） | `test_sample_project.py`                                        |

手動確認で書き換えた文書は、`git restore` で最初の姿に戻す。

## 手動確認（`doc-link/manual/`）

| ファイル                    | 確かめる内容                                                                                              | 行うとき                                                |
| --------------------------- | --------------------------------------------------------------------------------------------------------- | ------------------------------------------------------- |
| `repository-docs_manual.md` | テスト用のブランチで本リポジトリの実際の文書を操作し、参照と充足の宣言を扱う SKILL が期待どおりに動くこと | 文書を読む・書く SKILL か、その script を変えたとき     |
| `index-docs_manual.md`      | 実際の SKILL と Agent を通した、[DLID]の解決と[ToC]の構築・検査・検索                                     | `index-docs`・`index-dlid`・`resolve-dlid` を変えたとき |
| `toc-updater_manual.md`     | `toc-updater` が生成する[文書情報]の品質                                                                  | `toc-updater` の定義か、依頼の中身を変えたとき          |
| `query-worker_manual.md`    | `query-worker` の、関連するかの判断の品質                                                                 | `query-worker` の定義か、依頼の中身を変えたとき         |
| `docdb_manual.md`           | 実際の[doc-db]の起動・同期・検索と、[ToC]への切り替え                                                     | [doc-db]との接続を変えたとき                            |
