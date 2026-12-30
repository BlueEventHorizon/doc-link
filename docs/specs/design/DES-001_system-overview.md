---
doc_link_id: DLID-3da82gspdp44
---

# DES-001 システム全体設計 <!-- DLID-he599f4215xq -->

<a id="sec-1"></a>

## 1. システム境界 <!-- DLID-gzrbkxrazr3s -->

doc-link は DocAdvisor を置き換え、[Index 対象文書]の[文書 ID]、[ToC]、検索、[DLID]の解決、参照検査、[変更影響候補の通知]を担う。[Index 対象指定]は呼び出し元が完全な desired state として渡す。Forge の設定ファイルなど、呼び出し元の設定ファイルは呼び出し元が解釈し、doc-link は直接読まない。doc-link が読む設定は、自身の設定ファイル `.doc-link/config.json` だけである（[DES-011 §2.1][des-011-sec-2-1]）。[ToC 識別キー]は[ToC]を識別するが、参照の有効範囲は限定しない。

doc-link が[Index 対象文書]に書き込めるのは、[DLID]と、[リンク定義]の title・パス・フラグメントのうち候補が 1 つに決まるものだけである（要件 [D-031][req-001-nfr-004]）。[DLID]の位置は frontmatter の `doc_link_id` と、見出しの行の末尾の[セクション ID]に限り、明示的に起動する DLID 付与操作だけが書く。[リンク定義]は、明示的に起動する参照の書き直しだけが書く（[参照の書き直しの設計][dl-pzaj26]）。ただし、適用前に利用者の承認を得て行う移行は特別な処置であり、この制約の例外とする（要件 dl-p8rvth、dl-kve7bz。設計は DES-012）。[ToC]の構築、検索、検査、[DLID]の解決、書き込まない[DLID]の発行は[Index 対象文書]を書き換えない（要件 [D-035][req-002-fr-001]、[FR-018][req-002-fr-018]、[FR-030][req-002-fr-030]）。書き込まない発行で得た[DLID]を文書に書くのは、呼び出し元である。それ以外の本文・見出し・リンクの修正は、通知を受けた[プロジェクト管理 AI]が行う。Skill、script、AI の内部責務は[DES-002][des-002]に定める。

<a id="sec-2"></a>

## 2. 全体の操作と接続 <!-- DLID-xw8rpzytg31z -->

| 操作                  | 主な入力                                                                                                                                        | 後続へ渡す結果                                                                                                               | 書き込み境界                                                                                                                                          |
| --------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| DLID 付与             | 対象の指定、現物、管理状態の ID、[文書スコープ]                                                                                                 | 発行・書き込みした[DLID]、重複の原本候補                                                                                     | [DLID]だけを書く（要件 [D-031][req-001-nfr-004]）。重複の原本は利用者が確定する。成功したとき[文書スコープ]を記録する                                 |
| [DLID 索引]の構築     | [ToC 識別キー]、完全な[Index 対象指定]、現物、既存の[DLID 記録]                                                                                 | 変更集合（種別ごとの件数と、全件を収めた明細のファイル）、参照検査結果と ID 未付与・重複で除外した文書の件数                 | [Index 対象文書]を書き換えない。[ToC]を読まず、書かない。[DLID 記録]を確定する。成功したとき[文書スコープ]を記録する（要件 [FR-032][req-002-fr-032]） |
| [ToC]構築・再構築     | [ToC 識別キー]、完全な[Index 対象指定]、現物、既存の[確定 ToC]                                                                                  | [確定 ToC]の版、変更集合（種別ごとの件数と、全件を収めた明細のファイル）、参照検査結果と ID 未付与・重複で除外した文書の件数 | [Index 対象文書]を書き換えない。doc-link 管理状態の確定。成功したとき[文書スコープ]を記録する                                                         |
| 文書検索              | キー、検索条件、[確定 ToC]                                                                                                                      | [文書 ID]、パス、関連理由、使用版・鮮度                                                                                      | 古い版での検索を選んでも[ToC]は変更しない                                                                                                             |
| [DLID]の解決          | [DLID]の並び、[DLID 記録]、記録されたパスの現物                                                                                                 | [DLID]ごとのパスと記録した[内容ハッシュ]（セクションは見出しとアンカー）、記録されたパスに無いこと、記録が無いこと           | 何も書き換えない（要件 [FR-018][req-002-fr-018]）                                                                                                     |
| 書き込まない発行      | 個数、設定の発行形式、[プロジェクトルートの下の Markdown]の[DLID]                                                                               | 発行した[DLID]の配列。文書へは呼び出し元が書く                                                                               | 何も書き換えない。発行した値を記録しない（要件 [FR-030][req-002-fr-030]）                                                                             |
| 参照箇所の照会        | [DLID]の並び、[Index 対象指定]、現物                                                                                                            | [DLID]ごとの参照している箇所（パス・行・節の[DLID]）の件数と、全件を収めた明細のファイル                                     | [Index 対象文書]と管理状態を書き換えない。[ToC]と管理状態を読まない（要件 [FR-031][req-005-fr-031]）                                                  |
| 節と直書きの照会      | [文書 ID]・パスの並び、[DLID 記録]のパス、現物                                                                                                  | 文書ごとの節と[直書き]の件数と、全件を収めた明細のファイル                                                                   | [Index 対象文書]と管理状態を書き換えない。[ToC]を読まない（要件 [FR-034][req-005-fr-034]）                                                            |
| 参照検査              | 参照記述、[プロジェクトルートの下の Markdown]                                                                                                   | 検査範囲・時点を伴う、一致／パスの不一致／フラグメントの不一致／見つからない／重複                                           | [Index 対象文書]のリンクは変更しない                                                                                                                  |
| 参照の書き直し        | [ToC 識別キー]と[Index 対象指定]、参照検査と同じ照合の結果、[文書スコープ]                                                                      | 書き直した[リンク定義]と、書かずに返した参照の件数、全件を収めた明細のファイル                                               | 候補が 1 つに決まる[リンク定義]の title・パス・フラグメントだけを書く（要件 [書き直す参照][dl-3wzrxg]）。管理状態は書き換えない                       |
| [変更影響候補の通知]  | 参照元の title に記録した[内容ハッシュ]、参照先の[現在ハッシュ]、[DLID 記録]の参照                                                              | 変更文書と参照元の件数、検査範囲、全件を収めた明細のファイル                                                                 | [Index 対象文書]と管理状態を書き換えない（要件 [D-038][req-005-fr-015]）                                                                              |
| 不整合検査            | [Index 対象指定]、現物、[確定 ToC]                                                                                                              | 不整合の件数と、全件を収めた明細のファイル                                                                                   | [Index 対象文書]と管理状態を書き換えない。ID の付与・修復は DLID 付与操作が行う（要件 [D-035][req-002-fr-001]）                                       |
| [DLID 索引]の鮮度検査 | [ToC 識別キー]、完全な[Index 対象指定]、現物、[DLID 記録]                                                                                       | 未構築・最新・更新が必要・判定不能と、変更の件数と、全件を収めた明細のファイル                                               | 何も書き換えない。[ToC]を読まない（要件 [FR-033][req-002-fr-033]）                                                                                    |
| 設定の読み書き        | `--project-root`、任意の `--backend`（`auto` か `toc`）、任意の `--dlid-format`（`short` か `long`）、任意の `--symlinks`（`skip` か `follow`） | 現行設定（値と設定ファイルの有無）。書いたときは、前の値と変更の有無                                                         | 設定ファイル `.doc-link/config.json` だけを書く。呼ばれたときだけ書き、[Index 対象文書]と管理状態は書かない（[DES-011 §2.4][des-011-sec-2-4]）        |

[ToC]構築・再構築（[DLID 索引]の完成後）と文書検索（入口）は、[検索基盤]（[doc-db]か[ToC]）を判定する（[DES-011 §2][des-011-sec-2]）。[ToC]構築・再構築は、この判定より前に、機械取得の情報（[文書 ID]・パス・[内容ハッシュ]・セクション・参照）を持つ[DLID 索引]を完成させる。[DLID 索引]は[ToC]から独立して構築・検査でき（`index-dlid`・`check-dlid-index`）、[DLID]の解決と[変更影響候補の通知]は[DLID 索引]だけを読む。依存は[ToC]から[DLID 索引]への一方向だけである。[DLID 索引]を書くのは[DLID 索引]の構築だけで、[ToC]の側は読むだけである。[AI 生成フィールド]の生成と文書検索の実体が、[検索基盤]に依存する。

[ToC]構築・再構築は、[DLID 索引]の構築を完成させてから、[検索基盤]の判定、対象確定、ID 確認、変更検出、必要情報の取得、参照検査、候補検査、確定の順に行う。[DLID 索引]が完成した後は、どの段階で止まっても、[DLID]を解決できる。ID 確認では ID 未付与・重複の文書を除外して報告し、構築を止めない（要件 [D-036][req-002-sec-9-1]）。初回[ToC]がないキーでは検索できない。検索は、[ToC]確定後の別操作である。[DLID]の解決と[変更影響候補の通知]は、[DLID 索引]の確定後の別操作であり、[ToC]を要さない。通知の成功は、[ToC]更新の成功と同義ではない。

<a id="sec-3"></a>

## 3. 全体シーケンスの概要 <!-- DLID-wa3zfxxced6j -->

次の図は[ToC]構築（`index-docs`。最初に[DLID 索引]を完成させる）と、その後に別操作として行う[変更影響候補の通知]（`check-impact`。[DLID 索引]だけを読む）の正常系を示す。SKILL の構成と各 SKILL のシーケンスは[DES-010][des-010]に置く。修正要否は doc-link では判定しない。失敗分岐、検索時の確認、状態遷移の許可条件は処理別文書と[DES-004][des-004]に置く。

```mermaid
sequenceDiagram
    participant ProjectAI
    participant IndexDocs as index-docs
    participant CheckImpact as check-impact
    participant DeterministicScripts
    participant ContentAI
    participant ProjectDocs

    ProjectAI->>IndexDocs: ToC 識別キーと完全な対象指定
    IndexDocs->>DeterministicScripts: DLID 索引の構築（参照走査を含む）
    DeterministicScripts-->>IndexDocs: 完成した DLID 索引
    IndexDocs->>DeterministicScripts: 検索基盤の判定、対象の走査とID確認
    DeterministicScripts->>ProjectDocs: IDの読取り
    ProjectDocs-->>DeterministicScripts: doc_link_idと現在パス
    IndexDocs->>DeterministicScripts: 差分検出と更新計画
    DeterministicScripts-->>IndexDocs: 変更集合と生成対象
    IndexDocs->>ContentAI: 必要な文書情報だけ生成依頼
    ContentAI-->>IndexDocs: 要約などの生成結果
    IndexDocs->>DeterministicScripts: 検証と候補確定
    DeterministicScripts-->>IndexDocs: 確定 ToCと変更集合
    IndexDocs-->>ProjectAI: ToC確定結果と参照検査結果
    opt 参照先の内容が参照元の記録と違う
        ProjectAI->>CheckImpact: ToC 識別キーと完全な対象指定
        CheckImpact->>DeterministicScripts: 記録と違う参照と把握済み参照元を取得
        DeterministicScripts-->>CheckImpact: 変更文書・参照元・検査範囲
        CheckImpact-->>ProjectAI: 修正が必要かもしれない参照元を通知
    end
```

[変更影響候補の通知]は、何も書き換えない。参照元の title の[内容ハッシュ]を書き換えるのは[プロジェクト管理 AI]である。条件は[DES-007][des-007]で扱う。

参照先を探すときに読めない文書やディレクトリがあれば、対応から外して警告する。参照先が見つからないことは、結果として記録し、確定を妨げない（要件 [D-025][req-005-fr-009]）。

<a id="sec-4"></a>

## 4. 共通不変条件 <!-- DLID-9wx7mkwga40b -->

1. [文書 ID]はパス、本文、[ToC 識別キー]と独立し、発行済みの値を変更理由だけで再発行しない。
2. 現在の参照の存在・パス一致は、[プロジェクトルートの下の Markdown]の現物を読まずに断定しない。
3. 新しい[ToC 候補]の一部を、確定済みの現在状態として公開しない。
4. doc-link は、通知の状態を保存しない。通知の基準は、参照元の title に記録した[内容ハッシュ]だけである。
5. 逆参照と[変更影響候補の通知]範囲は、走査して登録した参照元の範囲を超えない。
6. あるキーの更新は、指定されていないキーの[ToC]を更新・削除しない。

<a id="sec-5"></a>

## 5. 本書で確定しないこと <!-- DLID-mzr6cep22ym1 -->

保存方式（JSON ファイル）、同一 ID の複数キー間での見え方は個別設計で決定済みである（[DES-002][des-002]、[DES-003][des-003]、[DES-005][des-005]、[DES-006][des-006]、[DES-007][des-007]）。これらの選択は対応する個別設計に理由と帰結を記録する。参照先を読めない場合も[ToC]の確定を止めないことは、要件 [D-025][req-005-fr-009] が定める。

[des-002]: DES-002_execution-responsibilities.md "86f1feebd1e8 DLID-anz9vack2xzt"
[des-010]: DES-010_skill-composition.md "72c631d60d05 DLID-7e90gq3sdncc"
[des-004]: DES-004_state-machines.md "1bc8a5389e81 DLID-3f92k3tz4rew"
[des-007]: DES-007_references-impact.md "022341fa7386 DLID-pr3jp4hzb8js"
[req-005-fr-031]: ../requirement/REQ-005_references.md#fr-031-参照している箇所の照会- "f13e081120e1 dl-ahkgtb"
[des-005]: DES-005_indexing.md "2eae864fbedb DLID-dgphqw70rkpz"
[des-003]: DES-003_data-model.md "d467c0cf139e DLID-yqqrwtycr379"
[des-006]: DES-006_search.md "1e3529391b20 DLID-nnbgpzkkm5vq"
[des-011-sec-2]: DES-011_backend-switch.md#2-基盤判定- "02786b17d5a1 DLID-1m0mz21ac6eg"
[des-011-sec-2-1]: DES-011_backend-switch.md#21-強制スイッチの設定ファイル- "5e9f407777d4 DLID-mrgdxghyajjc"
[des-011-sec-2-4]: DES-011_backend-switch.md#24-設定の読み書きconfig-backend- "06268c83bf83 DLID-ftcbyr80cezt"
[req-002-fr-018]: ../requirement/REQ-002_document-id.md#fr-018-dlidの解決- "43c40cd23d9a DLID-8vajyevfatkv"
[req-001-nfr-004]: ../requirement/REQ-001_overview.md#nfr-004-index-対象文書への書き込み境界- "a8b572ab45e7 DLID-kp2w32mbpdb8"
[req-002-fr-001]: ../requirement/REQ-002_document-id.md#fr-001-文書-idの発行と読み取り- "8fe24cf5a303 DLID-z0g4zx0wr0cn"
[req-002-fr-030]: ../requirement/REQ-002_document-id.md#fr-030-書き込まないdlidの発行- "e3b6763b00f2 dl-87eg0z"
[req-002-sec-9-1]: ../requirement/REQ-002_document-id.md#91-文書-id確認処理- "510a59ad1957 DLID-5ht9ebyeq2m3"
[req-005-fr-009]: ../requirement/REQ-005_references.md#fr-009-id-付きリンクの検査- "de7b1829436b DLID-zacf5tmy6x4x"
[req-005-fr-015]: ../requirement/REQ-005_references.md#fr-015-変更報告の管理- "af90698a6186 DLID-8btcs80840gr"
[req-002-fr-032]: ../requirement/REQ-002_document-id.md#fr-032-dlid-索引の構築- "53be938f5732 dl-t1xqkc"
[req-002-fr-033]: ../requirement/REQ-002_document-id.md#fr-033-dlid-索引の鮮度の検査- "13af5babb741 dl-sx6g9f"
[req-005-fr-034]: ../requirement/REQ-005_references.md#fr-034-節と直書きの照会 "2d7bf4f7f717 dl-467bn4"
[dl-pzaj26]: ../reference-update/design/DES-015_reference_update_design.md#1-概要 "f95596c507c8 dl-pzaj26"
[dl-3wzrxg]: ../reference-update/requirement/REQ-008_reference-update.md#書き直す参照 "c366b169366a dl-3wzrxg"
