---
doc_link_id: DLID-zvepba87h7zk
---

# doc-link 設計書の構成 <!-- DLID-2f3q114x45q6 -->

要件定義書は「実現する振る舞いと制約」の正本、ここにある設計書は「どの主体・情報・状態・処理で実現するか」の正本とする。要件と設計が食い違う場合、設計だけで要件を上書きしない。

| 文書                                               | 担当する内容                                                                                                |
| -------------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| [DES-001 全体設計][des-001]                        | システム境界、主要操作の接続、全体シーケンス、共通不変条件                                                  |
| [DES-002 実行主体][des-002]                        | Skill・決定論的な script・各 AI の責務と書き込み権限                                                        |
| [DES-003 データモデル][des-003]                    | 識別子、情報源、論理的な関係・版・鮮度、[DLID 索引]と[ToC]の 2 層の管理状態                                 |
| [DES-004 状態モデル][des-004]                      | 独立した状態機械（ToC の構築、DLID 付与、doc-db の同期、DLID 索引の構築）、許可遷移、禁止遷移、失敗・再実行 |
| [DES-005 ToC 構築][des-005]                        | 対象確定、ID 確認、DLID 付与操作、差分、DLID 索引の構築・検査、情報取得、候補検査・確定                     |
| [DES-006 文書検索][des-006]                        | 検索前検査、利用者の選択、タスクの語と本文の照合、検索結果の鮮度、[DLID]の解決                              |
| [DES-007 参照と変更通知][des-007]                  | 参照検査、逆引き、[変更影響候補の通知]、参照している箇所の照会、節と[直書き]の照会                          |
| [DES-008 内容規則][des-008]                        | Markdown 解析、ID、ハッシュ、AI 生成結果の検証契約                                                          |
| [DES-009 検証設計][des-009]                        | 状態遷移と変換規則のテスト、要件との対応                                                                    |
| [DES-010 SKILL と Agent の構成][des-010]           | SKILL・カスタム Agent の責務、検査の SKILL ごとの検出事項の扱い、ユースケース、SKILL ごとのシーケンス       |
| [DES-011 検索基盤の切り替え][des-011]              | doc-db と ToC の切り替え、doc-db の同期・検索結果の対応づけ、失敗の報告と通知                               |
| [DES-017 確かめるために読む文書][des-017]          | 参照先を探す・[DLID]を照合する・節を照会するときに読む文書の一覧と、その使い方（基本設計）                  |
| [DES-018 確かめるために読む文書 詳細設計][des-018] | DES-017 の契約を実現する手段・手順、操作ごとの使い方、テスト                                                |

参照の書き直しの設計は、独立した機能の文書として[DES-015][des-015]・[DES-016][des-016]に置く。参照の検査の照合の規則と結果の構造も、書き直しと共通なので、DES-016 が持つ。

[充足の宣言][dl-gkbe9n]（ある節が満たす節の記録）の設計も、独立した機能の文書として[DES-019][des-019]に置く。[内容ハッシュ]から除くコメントの範囲も、DES-019 が持つ。

各図は理解用の表示であり、許可遷移の規範は DES-004 の遷移表とする。各処理の詳細は当該文書だけに置き、全体設計には重複して記載しない。

[des-001]: DES-001_system-overview.md "15409827e0e6 DLID-3da82gspdp44"
[des-002]: DES-002_execution-responsibilities.md "a25eb461ccd5 DLID-anz9vack2xzt"
[des-003]: DES-003_data-model.md "b18f17afb5d8 DLID-yqqrwtycr379"
[des-004]: DES-004_state-machines.md "b6beb7129899 DLID-3f92k3tz4rew"
[des-005]: DES-005_indexing.md "bd605c732dfe DLID-dgphqw70rkpz"
[des-006]: DES-006_search.md "3985f430635c DLID-nnbgpzkkm5vq"
[des-007]: DES-007_references-impact.md "9813287dd46d DLID-pr3jp4hzb8js"
[des-008]: DES-008_content-rules.md "ad003be88787 DLID-ywa6htx8vq09"
[des-009]: DES-009_verification.md "e5cc3724dd5c DLID-xmg0jcmep2h2"
[des-010]: DES-010_skill-composition.md "b893de4df91e DLID-7e90gq3sdncc"
[des-011]: DES-011_backend-switch.md "f268df76f482 DLID-dwtbdwda6d0e"
[des-017]: DES-017_markdown_files_design.md "68bcbb397ac4 dl-6z9093"
[des-018]: DES-018_markdown_files_detail_design.md "97a9acd05777 dl-2b404c"
[des-015]: ../reference-update/design/DES-015_reference_update_design.md "9ef43fd76401 dl-rvbz5p"
[des-016]: ../reference-update/design/DES-016_reference_update_detail_design.md "96e9da8f857c dl-xvkxzt"
[dl-gkbe9n]: ../satisfies-metadata/requirement/REQ-009_satisfies-metadata.md#宣言の書式 "4ee05d7da070 dl-gkbe9n"
[des-019]: ../satisfies-metadata/design/DES-019_satisfies_metadata_design.md "e7bd38e85ab6 dl-2d12a8"
