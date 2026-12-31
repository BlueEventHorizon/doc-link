---
doc_link_id: DLID-7e90gq3sdncc
---

# DES-010 SKILL と Agent の構成 <!-- DLID-gf7dehdq4tpd -->

<a id="sec-1"></a>

## 1. 構成 <!-- DLID-154xfxg7rkzy -->

doc-link は次の 15 の SKILL と 2 つのカスタム Agent で構成する。SKILL はいずれも呼び出し元（[プロジェクト管理 AI]）のコンテキストで実行する継承型とする（[DES-002 §3][des-002-sec-3]）。各 SKILL は処理を script に委ね、SKILL.md にロジックを書かない。

| SKILL              | 種類 | [Index 対象文書]への書き込み                                                        | 管理状態の書き換え                                                             | 対応する要件                                                                                                                                                                                                          |
| ------------------ | ---- | ----------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `embed-dlid`       | 操作 | あり（[DLID]だけ、要件 [D-031][req-001-nfr-004]）                                   | あり（[文書スコープ]だけ）                                                     | [REQ-002 §9.2][req-002-sec-9-2]、[FR-001][req-002-fr-001]、[FR-002][req-002-fr-002]、[D-033][req-005-sec-13-1]                                                                                                        |
| `update-links`     | 操作 | あり（[リンク定義]の title・パス・フラグメントだけ、要件 [D-031][req-001-nfr-004]） | なし                                                                           | [REQ-008 起動と対象][dl-m1va8c]・[書き直す参照][dl-3wzrxg]                                                                                                                                                            |
| `index-dlid`       | 操作 | なし                                                                                | あり（[DLID 記録]、[文書スコープ]）                                            | [FR-032][req-002-fr-032]                                                                                                                                                                                              |
| `index-docs`       | 操作 | なし（要件 [D-035][req-002-fr-001]）                                                | あり（[DLID 記録]、[ToC 文書情報]、[ToC]の版、[文書スコープ]）                 | [FR-017][req-002-fr-017]、[REQ-002 §9.1][req-002-sec-9-1]、[FR-003][req-003-fr-003]〜[FR-005][req-003-fr-005]、[FR-009][req-005-fr-009]、[FR-010][req-005-fr-010]、[FR-011][req-003-fr-011]、[FR-012][req-003-fr-012] |
| `query-docs`       | 照会 | なし                                                                                | なし                                                                           | [FR-006][req-004-fr-006]                                                                                                                                                                                              |
| `resolve-dlid`     | 照会 | なし                                                                                | なし                                                                           | [FR-018][req-002-fr-018]                                                                                                                                                                                              |
| `issue-dlid`       | 照会 | なし（呼び出し元が書く）                                                            | なし（発行した値を記録しない）                                                 | [FR-030][req-002-fr-030]                                                                                                                                                                                              |
| `find-referrers`   | 照会 | なし                                                                                | なし                                                                           | [FR-031][req-005-fr-031]                                                                                                                                                                                              |
| `list-sections`    | 照会 | なし                                                                                | なし                                                                           | [FR-034][req-005-fr-034]                                                                                                                                                                                              |
| `config-backend`   | 操作 | なし                                                                                | なし（[強制スイッチ]の設定ファイルだけを書く。設定ファイルは管理状態ではない） | [REQ-006 の FR-029][req-006]                                                                                                                                                                                          |
| `check-dlid`       | 検査 | なし                                                                                | なし                                                                           | [FR-016][req-005-fr-016]、[FR-002][req-002-fr-002]                                                                                                                                                                    |
| `check-links`      | 検査 | なし                                                                                | なし                                                                           | [FR-016][req-005-fr-016]、[FR-009][req-005-fr-009]                                                                                                                                                                    |
| `check-toc`        | 検査 | なし                                                                                | なし                                                                           | [FR-016][req-005-fr-016]、[FR-011][req-003-fr-011]                                                                                                                                                                    |
| `check-dlid-index` | 検査 | なし                                                                                | なし                                                                           | [FR-016][req-005-fr-016]、[FR-033][req-002-fr-033]                                                                                                                                                                    |
| `check-impact`     | 検査 | なし                                                                                | なし                                                                           | [FR-013][req-005-fr-013]〜[FR-015][req-005-fr-015]、[FR-016][req-005-fr-016]                                                                                                                                          |

`index-docs` は、最初に[DLID 索引]を完成させる（[DES-005 §3.2][des-005]）。`index-docs`（その後）と `query-docs`（入口）は、[検索基盤]（[doc-db]か[ToC]）を判定し、[doc-db]へ接続できないときは、利用者の許可を得てから起動する（[DES-011 §2][des-011-sec-2]）。検査・解決の SKILL は、[検索基盤]によらず変わらない（[DES-011 §9][des-011-sec-9]）。`config-backend` は、[強制スイッチ]と新規に発行する[DLID]の形式と、シンボリックリンクの扱いの設定を読み書きする入口であり、[検索基盤]の判定には関わらない（[DES-011 §2][des-011-sec-2]）。

検査の SKILL は検出して返し、管理状態を書き換える SKILL はない。`check-impact` も書き換えない（要件 [D-038][req-005-fr-015]、[DES-007 §3][des-007-sec-3]）。

| カスタム Agent            | 責務                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     | 起動元       |
| ------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------ |
| `toc-updater`（情報生成） | 1 回の起動で同じディレクトリの最大 3 文書を受け持ち（同じディレクトリの文書は内容が関連していることが多く、関連する文書をまとめて読むほうが Agent の効率が高いため）、文書ごとに独立して、目的・内容概要・適用作業・検索用キーワードを生成する。記述上限 `L` 以外の検証情報を持たない（要件: [REQ-003 §7.4][req-003-sec-7-4]、[REQ-003 §11.2.2][req-003-sec-11-2-2]／設計: [DES-002 §3][des-002-sec-3]、[DES-008 §4][des-008-sec-4]）。[検索基盤]が[ToC]のとき（未導入・[強制スイッチ]・利用者の選択を含む）だけ起動する | `index-docs` |
| `query-worker`（検索）    | 割り当てられた文書を 1 件ずつ読んで、タスクに関連するかを、関連理由とともに答える。script が見せる、タスクの語と本文の照合の結果を、判断の材料にする。読み取り専用で、存在しない見出しを作らず、[ToC]と管理状態を変更しない。[文書 ID]・[セクション ID]は見ず、書かない（要件: [FR-006][req-004-fr-006]／設計: [DES-006 §2][des-006-sec-2]）                                                                                                                                                                             | `query-docs` |

<a id="sec-1-1"></a>

### 1.1 操作と照会の SKILL の責務 <!-- DLID-qd4t2gvpvqfw -->

`embed-dlid`

- [文書 ID]の無い文書へ[DLID]を発行し、frontmatter に書き込む（要件: [REQ-002 §9.2][req-002-sec-9-2]／設計: [DES-005 §2.1][des-005-sec-2-1]、[DES-008 §1][des-008-sec-1]）
- [セクション ID]を持たないすべての見出しへ[セクション ID]を発行し、見出しの行の末尾に書き込む（要件: [REQ-005 §13.1][req-005-sec-13-1]／設計: [DES-005 §2.1][des-005-sec-2-1]、[DES-008 §1][des-008-sec-1]）
- 同じ ID を持つ文書が複数あるとき、原本の候補を利用者に示し、利用者が原本を確定した後、複製側に新しい ID を発行して書き込む（要件: [FR-002][req-002-fr-002]／設計: [DES-005 §2.1][des-005-sec-2-1]）
- リンクとその title は書き換えない（要件: [REQ-002 §9.2][req-002-sec-9-2]、[D-042][req-005-fr-016]／設計: [DES-005 §2.1][des-005-sec-2-1]）
- ID の衝突は、[プロジェクトルートの下の Markdown]と照合する（要件: [REQ-002 §9.3][dl-e6fkwz]／設計: [DES-018 §4.1][dl-s934ks]）。書き込むのは対象の文書だけである。完了したとき、[ToC 識別キー]の[文書スコープ]を記録する（要件: REQ-002 §6.1.9／設計: DES-005 §2.3）
- 付与の後に参照を検査することを、案内する。この操作は、リンクが合わなくなったかを調べないためである（設計: [DES-018 §5][dl-0mwcsy]）

`update-links`

- 対象の文書の[リンク定義]のうち、候補が 1 つに決まる title・パス・フラグメントを書き直し、ほかは理由と候補とともに返す（要件: [REQ-008][dl-3wzrxg]／設計: [DES-015][dl-ednfrp]、[DES-016][dl-kj5ta3]）
- 起動を書き込みの承認とし、確認を挟まない。返した参照は、SKILL の中で直さない。シーケンスは [DES-015 §5][dl-mrtp9e] に示す

`index-dlid`

- [ToC]を使わずに、[DLID 索引]を構築する。対象を確定し、[文書 ID]を確認し（ID の無い文書と ID が重複する文書は入れずに報告する）、[DLID 索引]との差分を検出し、参照を検査し、[DLID 記録]を一括して確定して、[ToC 識別キー]の[文書スコープ]を記録する。[AI 生成フィールド]を作らず、[ToC]を読まず、書かない。[検索基盤]に関わらない（要件: [FR-032][req-002-fr-032]／設計: [DES-005 §3.1][des-005-sec-3-1]、[DES-004 §7][des-004-sec-7]）
- 結果は件数（変更の件数・参照検査の件数・除外した文書の件数）までを標準出力に返し、全件は明細ファイル（`.temp/doc-link/index-dlid/`）に書く。失敗したときは、段階と原因を返す

`index-docs`

- 最初に、`index-dlid` と同じ[DLID 索引]の構築を完成させ、[ToC 識別キー]の[文書スコープ]を記録する。以下はすべてその後に行い、どこで止まっても[DLID]を解決できる（要件: [FR-032][req-002-fr-032]／設計: [DES-005 §3.2][des-005]）
- 対象を確定し、[文書 ID]を確認する。ID の無い文書と ID が重複する文書は[ToC]に入れずに報告する（要件: [REQ-002 §8][req-002-sec-8]、[REQ-002 §9.1][req-002-sec-9-1]／設計: [DES-005 §2][des-005-sec-2]）
- [確定 ToC]と現物の差分を検出する（要件: [REQ-003 §10][req-003-sec-10]／設計: [DES-005 §3][des-005-sec-3]）
- [検索基盤]を判定する。[doc-db]のときは、機械取得の構築の後に[doc-db]を同期し、[AI 生成フィールド]を作らない。[doc-db]が失敗したときは、止まって報告し、利用者が[ToC]で続けることを選んだときに、[AI 生成フィールド]が要る文書を生成する（要件: [REQ-006][req-006]／設計: [DES-011 §6][des-011-sec-6]）
- 生成が必要な文書だけ `toc-updater` に依頼し、結果を検証する（要件: [REQ-003 §11.2.2][req-003-sec-11-2-2]、[REQ-003 §7.4][req-003-sec-7-4]／設計: [DES-005 §4][des-005-sec-4]・[§5][des-005-sec-5]、[DES-008 §4][des-008-sec-4]）
- 参照の検査は、[DLID 索引]の構築で済んだ結果（参照先を[プロジェクトルートの下の Markdown]から探す）を使う（要件: [REQ-005 §13][req-005-sec-13]／設計: [DES-007 §1][des-007-sec-1]）
- [ToC]の候補を検査し、一括して確定する（要件: [REQ-003 §11.2.4][req-003-sec-11-2-4]／設計: [DES-005 §4][des-005-sec-4]、[DES-004 §3][des-004-sec-3]）

`query-docs`

- [検索基盤]を判定する。[doc-db]のときは、二択を示さず自動で更新し、[doc-db]で検索して、文書とセクションへ対応づけた結果を返す（要件: [REQ-006][req-006]／設計: [DES-011 §7][des-011-sec-7]）
- [ToC]のとき、検索前に再構築の要否を検査し、必要なら再構築の規模を示して利用者に二択を確認する（要件: [REQ-004 §12][req-004-sec-12]／設計: [DES-006 §1][des-006-sec-1]）
- [確定 ToC]から文書を検索し、使用した版と鮮度を添えて返す（要件: [REQ-004 §12][req-004-sec-12]／設計: [DES-006 §2][des-006-sec-2]）
- 結果の全件を標準出力に返し、同じ内容を、呼び出しごとに別の結果ファイル（`.temp/doc-link/query-docs/`）に書いて、パスを返す。呼び出し元の script は、このファイルを読む。削除するのは呼び出し元である

`resolve-dlid`

- 渡された[DLID]ごとに、[DLID 索引]に記録されたパスを、その文書が今もその[DLID]を持つことを確かめてから返す。文書がどの[ToC]に入っているかは問わず、[ToC]を読まない。[セクション ID]には見出しとアンカーを添える。確かめられない[DLID]には記録されたパスに無いことを、記録の無い[DLID]にはそのことを返す。解決済みには、記録した[内容ハッシュ]を添える（要件: [FR-018][req-002-fr-018]／設計: [DES-006 §3][des-006-sec-3]）
- 結果の全件を標準出力に返し、同じ内容を、呼び出しごとに別の結果ファイル（`.temp/doc-link/resolve-dlid/`）に書いて、パスを返す。呼び出し元の script は、このファイルを読む。削除するのは呼び出し元である

`issue-dlid`

- 求められた個数（省略時は 1）の[DLID]を、設定の形式で発行し、配列で返す。[プロジェクトルートの下の Markdown]の[DLID]と、同じ発行で採用した値と照合し、一致しない値だけを返す。[ToC 識別キー]・対象指定・[文書スコープ]の記録は要らない。[Index 対象文書]・管理状態・設定ファイルに書き込まない（要件: [FR-030][req-002-fr-030]／設計: [DES-005 §2.2][des-005-sec-2-2]）
- 返した値を文書に書くのは呼び出し元である。SKILL は、書く位置（frontmatter の `doc_link_id` と見出しの行の末尾）と、1 つの値を 1 か所にだけ書くことを、呼び出し元へ示す

`find-referrers`

- 渡された[DLID]ごとに、[Index 対象リスト]の文書の本文で、その[DLID]を参照している箇所（定義の title の最後の語がその[DLID]であるリンクの位置）を探し、パス・行・その行を含む節の[DLID]を返す。現物の文書だけを読み、[ToC]と管理状態は読まない（要件: [FR-031][req-005-fr-031]／設計: [DES-007 §5][des-007-sec-5]）
- 件数を標準出力に返し、全件は明細ファイル（`.temp/doc-link/find-referrers/`）に書く。漏れの判定は呼び出し元が行う。SKILL は判定しない

`list-sections`

- 指定された文書（[文書 ID]かパス）ごとに、すべての節、[直書き]、本文で使われた[正式な参照]、[直書き]として数えなかった[DLID]を返す。[ToC 識別キー]も[Index 対象指定]も受け取らない。読むのは、[プロジェクトルートの下の Markdown]のうち、指定された文書だけである（要件: [FR-034][req-005-fr-034]／設計: [DES-007 §6][des-007-sec-6]）
- 件数を標準出力に返し、全件は、呼び出しごとに別の明細ファイル（`.temp/doc-link/list-sections/`）に書く。明細ファイルは呼び出し元の script が読む。SKILL は、全体を読み込まず、漏れも判定しない

`config-backend`

- `--backend`・`--dlid-format`・`--symlinks` のどれも渡されないときは、現在の設定（[強制スイッチ]と発行形式とシンボリックリンクの扱いの値と、設定ファイルの有無）を返す。`--backend` に `auto` か `toc`、`--dlid-format` に `short` か `long`、`--symlinks` に `skip` か `follow` を渡されたときは、渡された項目だけ設定を書く。書くのは、設定ファイルだけである。設定ファイルの書式は、script だけが知る（要件: [REQ-006 の FR-029][req-006]／設計: [DES-011 §2][des-011-sec-2]）
- 設定を変えてよいかの確認は、呼ぶ側が行う。SKILL は、利用者に確認せず、渡された値をそのまま script へ渡す

<a id="sec-1-2"></a>

### 1.2 検査の SKILL の責務 <!-- DLID-h9bg56gdypm5 -->

| SKILL              | 検出する状態                                                                                                                                                                                                                                                                   | 検出事項の扱い（誰が、何で）                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `check-dlid`       | [文書 ID]が無い。[セクション ID]の無い見出しがある。[文書 ID]または[セクション ID]が重複している（[セクション ID]は同じ文書の中を含む）                                                                                                                                        | 検出して返すだけで、付与は行わない。付与は `embed-dlid` が行う（要件 [D-040][req-002-sec-9-2]、[D-057][req-001-sec-3-1]）                                                                                                                                                                                                                                                                                                                                                                                                   |
| `check-links`      | [正式な参照]の、パスの不一致、フラグメントの不一致、見つからない[DLID]、重複。[文書 ID]のある文書を指しているが title に[DLID]の無いリンク。[DLID]入りの title を持つが、[リンク定義]でないリンク（種別は [DES-016 §4.3][dl-g07j9y]）                                          | 検出して返すだけで、書き直さない。書き直しで直せるものは、[プロジェクト管理 AI]が `update-links` を起動する。利用者には確認しない。返された参照は、参照元を読んで直し方を決め、一覧（文書・行・書く値）を利用者に示して、承認された分だけを直す（要件 [D-057][req-001-sec-3-1]）。案内の分け方は [DES-016 §8][dl-4qr3xc] が定める。見つからない参照は、プロジェクトの外へ移動したのか、削除したのかを[プロジェクト管理 AI]が判断する。対象に[文書 ID]の無い文書があるときは、参照の検査が不完全であることを、警告として返す |
| `check-toc`        | [ToC]が無い（未構築）。[ToC]と実体ファイルの不一致（新規、離脱、移動、参照の違い、[ToC]に反映したハッシュと[現在ハッシュ]の違い。参照の違いは、参照元の位置・参照先の[DLID]・リンク先のパスで比べ、title の[内容ハッシュ]は比べない）                                          | 検出して返すだけで、再構築は行わない                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `check-dlid-index` | [DLID 索引]が無い（未構築）。[DLID 索引]と実体ファイルの不一致（新規、パスの変更、[索引済みハッシュ]と[現在ハッシュ]の違い、参照の違い、セクションの変更）。[ToC]を読まない                                                                                                    | 検出して返すだけで、構築は行わない。構築は `index-dlid`（または `index-docs`）が行う                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `check-impact`     | 参照元の title に記録した[内容ハッシュ]が、参照先の[現在ハッシュ]と異なる参照（記録が無い参照を含む）と、[DLID 索引]から把握できるその参照元。[DLID 索引]が最新であることが前提で、未構築・古ければ変更影響候補を返さずに `check-dlid-index` と同じ結果を返す。[ToC]を読まない | [プロジェクト管理 AI]が、参照元の修正が必要かを判断し、必要なら直す。確かめたあと、参照元の title の[内容ハッシュ]を書き換える。書き換えるまで、同じ参照が次の `check-impact` でも返る。修正した参照元を参照する文書は、次の `check-impact` で新しい変更として現れる                                                                                                                                                                                                                                                        |

検査の SKILL は、標準出力に件数までを返し、検出事項・変更のある文書とセクション・変更影響候補の全件は、作業ファイル（`.temp/doc-link/<SKILL の名前>/`）へ書いて、その絶対パスを返す。SKILL は、報告と修正に要る分だけ、そのファイルを読む（要件 [D-061][req-005-fr-016]、[DES-007 §4][des-007-sec-4]）。検査の SKILL が書くのは、この作業ファイルだけである。

検査の SKILL（`check-dlid`・`check-links`・`check-toc`・`check-dlid-index`・`check-impact`・`find-referrers`）は、`--key` だけを渡されたとき、そのキーの記録された[文書スコープ]を[Index 対象指定]として使う。解釈は共通の部品 `scope_registry` が 1 か所で行い、使った指定を結果に示す。記録が無い・受理できないときは、何も読まずに失敗して記録の方法を案内する。記録があるキーに対象の指定が併せて渡されたときは、記録と同じ指定なら記録を使い、違う指定は何も読まずに拒否する（範囲を変えるのは、構築する SKILL が新しい指定を記録するときだけである）。記録が無いキーに併せて渡されたときは、渡された指定を使い、記録しない。`--key` も対象の指定も渡されないときは、`check-toc` を除き、記録されたすべての[文書スコープ]を合わせた範囲を使う。`check-toc` は、[確定 ToC]を持つキーだけを、キーごとに検査する（[DES-005 §2][des-005-sec-2]、要件 [FR-017][req-002-fr-017]）。構築する SKILL（`embed-dlid`・`index-dlid`・`index-docs`）は、`--key` だけを渡されたとき、記録された[文書スコープ]を使う（記録は変わらない）。対象の指定が併せて渡されたときは、渡された指定を使い、成功したときに記録を置き換える。記録が無いキーは、何も読み書きせずに拒否する。`--key` も対象の指定も渡されない実行は、拒否する（[DES-005 §2][des-005-sec-2]）。`update-links` での扱いは、[DES-016 §3.1][dl-nnhr9n] が定める。

検査ごとの根拠は次のとおり。

- `check-dlid`: 要件[FR-016][req-005-fr-016]、[FR-002][req-002-fr-002]／設計[DES-005 §2][des-005-sec-2]、[DES-008 §1][des-008-sec-1]
- `check-links`: 要件[FR-009][req-005-fr-009]・[FR-010][req-005-fr-010]、[FR-016][req-005-fr-016]／設計[DES-007 §1][des-007-sec-1]
- `check-toc`: 要件[FR-011][req-003-fr-011]、[FR-016][req-005-fr-016]／設計[DES-005 §3][des-005-sec-3]、[DES-006 §1][des-006-sec-1]。[ToC]と実体ファイルの照合は、`query-docs` の検索前検査と共有の処理が行う。`check-toc` の入口は、その処理を呼ぶ前に、記録と違う対象指定を拒否する（前段の共通の説明、要件 [FR-016][req-005-fr-016]）。`query-docs` の検索前検査は、この拒否を持たず、新しい完全な対象指定が渡されたときはそれを優先して比較し、記録を書き換えない（要件 [FR-006][req-004-fr-006]、[DES-006 §1][des-006-sec-1]）
- `check-dlid-index`: 要件[FR-033][req-002-fr-033]、[FR-016][req-005-fr-016]／設計[DES-005 §3.1][des-005-sec-3-1]
- `check-impact`: 要件[FR-013][req-005-fr-013]〜[FR-015][req-005-fr-015]／設計[DES-007 §2][des-007-sec-2]・[§3][des-007-sec-3]。前提の検査は `check-dlid-index` と同じ script を使う

`check-impact` は、title の記録と参照先の[現在ハッシュ]が異なる参照を、変更された文書ごとにまとめて返す。

- 変更された文書の配列を返し、その要素ごとに直接の参照元の配列を持つ。
- 各参照元に、title に記録した[内容ハッシュ]（記録なしを含む）と、参照先の[現在ハッシュ]を添える。
- [セクション ID]を指す参照元は、そのセクションの範囲の[現在ハッシュ]と比べる（要件 [D-033][req-005-sec-13-1]）。
- 異なる参照が無いときは、空の配列と検査範囲を返す（[FR-014][req-005-fr-014]）。
- 間接の参照元は含めない。参照元を直すと、その参照元が次の `check-impact` で変更として現れるので、間接的な影響は 1 段ずつ検出される（要件 [D-043][req-005-fr-013]）。
- 通知の状態は持たない。比べる基準は、参照元の title の記録だけである（[DES-007 §3][des-007-sec-3]）。

<a id="sec-2"></a>

## 2. ユースケース <!-- DLID-6tfvncts0q8x -->

```mermaid
flowchart LR
    User(["ユーザー"])
    PM(["プロジェクト管理 AI"])
    Caller(["呼び出し元スキル（forge など）"])

    subgraph DL["doc-link"]
        UC1["文書に DLID を付与する<br>embed-dlid"]
        UC15["値が決まる参照を書き直す<br>update-links"]
        UC2["ToC を構築・再構築する<br>index-docs"]
        UC12["DLID 索引を構築する<br>index-dlid"]
        UC3["文書を検索する<br>query-docs"]
        UC4["DLID から現在のパスを得る<br>resolve-dlid"]
        UC9["検索基盤の設定を読み書きする<br>config-backend"]
        UC10["書き込まずに DLID を発行する<br>issue-dlid"]
        UC11["DLID を参照している箇所を得る<br>find-referrers"]
  UC14["文書の節と直書きを得る<br>list-sections"]
        subgraph CHK["検査"]
            UC5["文書 ID を検査する<br>check-dlid"]
            UC6["参照を検査する<br>check-links"]
            UC7["ToC の鮮度を検査する<br>check-toc"]
            UC8["変更の影響を検査する<br>check-impact"]
            UC13["DLID 索引の鮮度を検査する<br>check-dlid-index"]
        end
    end

    User --> UC1
    User --> UC2
    User --> UC15
    User --> UC12
    User --> UC3
    User --> UC4
    User --> UC9
    PM --> UC1
    PM --> UC2
    PM --> UC15
    PM --> UC12
    PM --> UC3
    PM --> UC4
    PM --> UC9
    PM --> CHK
    Caller --> UC1
    Caller --> UC2
    Caller --> UC15
    Caller --> UC12
    Caller --> UC3
    Caller --> UC4
    Caller --> UC9
    Caller --> UC10
    PM --> UC10
    Caller --> UC11
    PM --> UC11
  Caller --> UC14
  PM --> UC14
    Caller --> CHK
    UC3 -. "利用者が再構築を選んだとき" .-> UC2
    UC2 -. "同じ DLID 索引を確定する" .-> UC12
```

ユーザーは `embed-dlid` で重複する ID の原本を確定し、`query-docs` で再構築の二択を選ぶ。検査の SKILL は、[プロジェクト管理 AI]と呼び出し元スキルのどちらからも呼び出せる。呼び出し元スキルは呼び出し元のコンテキストで実行されるので、検査の結果は同じ[プロジェクト管理 AI]に届く。たとえば呼び出し元スキルは、検索の前に再構築が必要かを `check-toc` で判断できる。[ToC]を使わない呼び出し元は、`index-dlid` と `check-dlid-index` で[DLID 索引]だけを保ち、`resolve-dlid` と `check-impact` を使う。呼び出し元スキルは文書を[DLID]で記録しておき、読む時点で `resolve-dlid` から現在のパスを得る。呼び出し元スキルは、設定ファイルの書式を知らずに、`config-backend` で[検索基盤]の設定を読み、利用者の意図を受けたときは書く。文書を書く呼び出し元スキルは、`issue-dlid` で得た[DLID]を、見出しを書く時点で付ける。呼び出し元スキルとプロジェクト管理 AI は、`find-referrers` で節を参照している箇所を得て、要件・設計・計画の節の対応を組み立てる。

<a id="sec-3"></a>

## 3. SKILL ごとのシーケンス <!-- DLID-av4127n5ws5j -->

各 SKILL は自分の処理だけを行い、次の SKILL の実行を促さない（要件 [D-057][req-001-sec-3-1]）。SKILL をどの順に使うかは、§3.9 の流れが定める。

<a id="sec-3-1"></a>

### 3.1 embed-dlid <!-- DLID-z9j2ys29jx12 -->

起動を書き込みの承認とし、重複する ID の原本の確定以外では利用者に確認しない（要件 [D-040][req-002-sec-9-2]）。対象は `index-docs` と同じ[ToC 識別キー]と[Index 対象指定]で決める（要件 [D-041][req-002-sec-9-2]）。

```mermaid
sequenceDiagram
    actor User as ユーザー
    participant PM as プロジェクト管理 AI
    participant Skill as embed-dlid
    participant Scripts as script 群
    participant State as 管理状態
    participant Docs as Index 対象文書

    PM->>Skill: ToC 識別キーと Index 対象指定を渡して起動
    Skill->>Scripts: 書き込みを依頼する
    Scripts->>Docs: doc_link_id・見出しを読み取る
    Scripts->>State: 既存の ID と照合する
    Scripts->>Scripts: 付与計画を作る
    opt 原本の指定を求める重複がある
        Scripts-->>Skill: 何も書き込まず、重複と原本候補を返す
        Skill->>User: 原本候補を示す
        User-->>Skill: 原本を確定する
        Skill->>Scripts: 確定した原本を添えて、書き込みを依頼し直す
    end
    loop 文書ごと
        Scripts->>Docs: DLID を書き込む
        Scripts->>Docs: 再解析して差分が DLID と表記に必要な記号・区切りだけかを検証する
    end
    Scripts-->>Skill: 書き込み結果
    Skill-->>PM: 書き込んだ件数と、書き込めなかった文書ごとのパス・問題箇所・原因
```

書き込むか、原本の確定を求めて止まるかは、script が決める。SKILL は、script の終了コードに従い、付与計画の内容を読んで書き込みへ進むかを判断しない。原本の指定を求める重複があるとき、script は何も書き込まずに終え（[DES-004 §5][des-004-sec-5] の E-06）、SKILL が原本を添えて依頼し直す（同 E-07）。

<a id="sec-3-2"></a>

### 3.2 index-docs <!-- DLID-ryhengxjsv39 -->

SKILL は入口の script を 1 本だけ呼ぶ。入口の script は、呼ばれるたびに、最初に[DLID 索引]を完成させ（[DES-005 §3.2][des-005]）、その後に[検索基盤]を判定して段階を進め、次に SKILL が行うこと（`toc-updater` の起動、起動した Agent の完了の待機、完了、エラー）を返す。SKILL はそれに従って動き、終えたら入口の script を再び呼ぶ。図の「script 群」は入口の script とその下の script を指す。`toc-updater` は、1 回の起動で最大 3 文書を受け持たせ、同時に最大 10 本を走らせる。この SKILL の前に行う工程（`check-dlid`・`embed-dlid`・`check-links`・`update-links`）は、§3.9 のとおり、[プロジェクト管理 AI]が `index-docs` の手順 0 として行う。

```mermaid
sequenceDiagram
    participant PM as プロジェクト管理 AI
    participant Skill as index-docs
    participant Scripts as script 群
    participant Agent as toc-updater
    participant State as 管理状態
    participant Docs as Index 対象文書
    participant RefDirs as プロジェクトルートの下の Markdown

    PM->>Skill: ToC 識別キーと完全な対象指定
    Skill->>Scripts: 構築を進める
    Scripts->>RefDirs: 参照先の DLID を探す
    Scripts->>State: DLID 索引を完成させる
    Scripts-->>Skill: DLID 索引の状態
    Skill->>Scripts: 検索基盤の判定、対象確定と ID 確認
    Scripts->>Docs: frontmatter を読み取る
    Scripts-->>Skill: 確定 Index 対象リストと除外した文書
    Skill->>Scripts: 差分検出と更新計画
    Scripts->>State: 確定 ToCを読み取る
    Scripts-->>Skill: 変更集合と生成対象
    loop 生成が必要な文書を最大 3 件ずつ、同時に最大 10 本
        Skill->>Agent: 文書情報の生成を依頼する
        Agent->>Scripts: 文書ごとの生成結果を渡す
        Scripts->>State: 検証して文書情報を書き込む
        Agent-->>Skill: 完了
    end
    Skill->>Scripts: 候補の検査・確定
    Scripts->>State: ToC の版を一括して確定する
    Scripts->>Scripts: 変更集合、生成した文書、参照の検出事項の明細を作業ファイルへ書く
    Scripts-->>Skill: 確定結果、変更の件数、参照検査結果の件数、除外した文書の件数、明細ファイルのパス
    Skill-->>PM: 確定結果、変更の件数、参照検査結果の件数、ID 未付与・重複で除外した文書の件数、明細ファイルのパス
```

上の図は、[検索基盤]が[ToC]のときの構築である。[DLID 索引]を完成させるところまでは、[検索基盤]によらず同じである。[doc-db]のときは、基盤判定の後、機械取得の構築と[確定 ToC]の確定を行い、`toc-updater` を起動せず、[doc-db]を同期する。同期が止まり、利用者が[ToC]で続けることを選んだときは、確定の後に、[AI 生成フィールド]が要る文書だけを `toc-updater` に生成させる（[DES-011 §6][des-011-sec-6]）。

完了結果は、標準出力に判断に要る項目と件数だけを持ち、変更集合（除外した文書を含む）、生成した文書、一致以外の参照の検出事項の全件は、作業ファイル（`.temp/doc-link/index-docs/`）に置く。SKILL は、明細が要るときだけ、そのファイルを読む（要件 [D-059][req-003-sec-11-2-4]、[DES-005 §4][des-005-sec-4]）。

<a id="sec-3-3"></a>

### 3.3 query-docs <!-- DLID-88bfc282eve1 -->

`query-docs` は、入口で[検索基盤]を判定する。[doc-db]へ接続できず実行ファイルがあるときは、起動せずに止まり、利用者に起動してよいかを確認する（今回は[ToC]で続ける選択肢を含む）。起動したのに接続できなかったときは、切り替えずに止まり、続け方を選んでもらう。

[doc-db]の操作で応答が待ち時間内に得られないとき、または接続が断たれたときだけ、script が同じ操作を 1 回だけ再試行する。再試行しても応答が得られないか、OpenAI の失敗で script が停止したときは、SKILL が失敗を報告し、続け方を利用者に選んでもらう（[DES-011 §8][des-011-sec-8]）。再順位付けの失敗など、script が障害として返したときは、結果を返さず失敗を報告する。SKILL は再試行せず、自動で[ToC]へ切り替えない（[DES-011 §7][des-011-sec-7]）。

[doc-db]のときは、二択を示さず自動で更新し、`query-worker` を起動しない（[DES-011 §7][des-011-sec-7]）。以下は、[検索基盤]が[ToC]のときの流れである。

SKILL は、親の作業の指示をそのまま `query-worker` に渡さず、検索のタスクと考慮する観点に整えて渡す。親の指示に実装や編集の依頼が含まれていても、検索の依頼としてだけ渡す。

```mermaid
sequenceDiagram
    actor User as ユーザー
    participant PM as プロジェクト管理 AI
    participant Skill as query-docs
    participant Index as index-docs
    participant Scripts as script 群
    participant Worker as query-worker

    PM->>Skill: キーと検索条件
    Note over Skill: 検索条件を検索の依頼に整える
    Skill->>Scripts: 検索前検査
    Scripts-->>Skill: 未構築、再構築不要、再構築必要、判定不能のいずれか
    alt 未構築
        Skill-->>PM: 初回構築が必要と返す
    else 判定不能
        Skill-->>PM: 障害として停止し、原因を返す
    else 再構築必要
        Skill->>User: 再構築の規模を示して二択を確認する
        alt 再構築後に検索
            User-->>Skill: 再構築を選ぶ
            Skill-->>PM: 対象指定ファイルのパスを渡して、index-docs の実行を求める
            PM->>Index: 対象指定ファイルを渡して、ToC を構築・再構築する
            Index-->>PM: 確定結果
            PM->>Skill: 対象指定ファイルを渡して、再構築後の検索前検査からやり直す
        else 既存版のまま検索
            User-->>Skill: 既存版を選ぶ
        end
    end
    Skill->>Scripts: 検索に使う ToC と版・鮮度を固定し、担当を決める
    Scripts-->>Skill: 使用版、鮮度、担当の識別値の並び
    par 担当ごと（同時に最大 10 本）
        Skill->>Worker: 担当の識別値
        loop 担当の文書ごと
            Worker->>Scripts: 文書を 1 件受け取り、答えを渡す
            Scripts-->>Worker: 次の文書（見出しが引き当てられなければ候補）
        end
        Worker-->>Skill: 完了
    end
    Skill->>Scripts: 結果を受け取る
    Scripts-->>Skill: 検査済みの結果と、結果ファイルのパス（全担当の答えが揃っていなければ失敗）
    Skill-->>PM: 検索結果（使用版と鮮度を添える）と、結果ファイルのパス
    Note over PM: 検索結果の文書を読んで作業に使うのと、結果ファイルを削除するのは、呼び出し元である
```

<a id="sec-3-4"></a>

### 3.4 check-dlid <!-- DLID-sxtd5pf1atkb -->

```mermaid
sequenceDiagram
    participant PM as プロジェクト管理 AI
    participant Skill as check-dlid
    participant Scripts as script 群
    participant Docs as Index 対象文書

    PM->>Skill: ToC 識別キーと完全な対象指定
    Skill->>Scripts: 文書 ID を検査する
    Scripts->>Docs: frontmatter と見出しの行の末尾の DLID を読み取る
    Scripts-->>Skill: ID 未付与の文書と見出し、重複する DLID と該当パス
    Skill-->>PM: 検出結果
```

検査できなかった対象（存在はするが、読めないディレクトリ、固定除外の名前のディレクトリの指定、リンクとして飛ばした対象、Markdown でないファイルの指定など）があるときは、検出事項が無くても、検査できなかった対象を報告し、結果の `clean` を偽にする（要件 [D-054][req-002-fr-002]）。存在しない指定は、検査する文書が無いだけなので、報告するが、`clean` を偽にしない（要件 [D-054][req-002-fr-002]）。

<a id="sec-3-5"></a>

### 3.5 check-links <!-- DLID-nwn04tk644ex -->

```mermaid
sequenceDiagram
    participant PM as プロジェクト管理 AI
    participant Skill as check-links
    participant Scripts as script 群
    participant Docs as Index 対象文書
    participant RefDirs as プロジェクトルートの下の Markdown

    PM->>Skill: ToC 識別キーと完全な対象指定
    Skill->>Scripts: 参照を検査する
    Scripts->>Docs: 参照元のリンクを読み取る
    Scripts->>RefDirs: 参照先の DLID を探す
    Scripts->>Scripts: 検出事項の明細を作業ファイルへ書く
    Scripts-->>Skill: 検出事項の種別ごとの件数、明細ファイルのパス
    Skill-->>PM: 検出結果（件数、明細ファイルのパス）と、直し方の案内
    Note over PM: 書き直しと、返された参照の確認は、§3.9 の流れで行う
```

<a id="sec-3-6"></a>

### 3.6 check-toc <!-- DLID-20xt1fpqm1k7 -->

```mermaid
sequenceDiagram
    participant PM as プロジェクト管理 AI
    participant Skill as check-toc
    participant Scripts as script 群
    participant State as 管理状態
    participant Docs as Index 対象文書

    PM->>Skill: ToC 識別キーと完全な対象指定
    Skill->>Scripts: ToC と現物を照合する
    Scripts->>State: 確定 ToCを読み取る
    Scripts->>Docs: 対象文書のハッシュを計算する
    Scripts-->>Skill: 未構築、新規・離脱・移動・内容変更の一覧、または判定不能
    Skill-->>PM: 検出結果
```

<a id="sec-3-7"></a>

### 3.7 check-impact <!-- DLID-1nny3y551m4v -->

```mermaid
sequenceDiagram
    participant PM as プロジェクト管理 AI
    participant Skill as check-impact
    participant Scripts as script 群
    participant State as DLID 索引
    participant Docs as Index 対象文書

    PM->>Skill: ToC 識別キーと完全な対象指定
    Skill->>Scripts: DLID 索引が最新かを確かめる
    alt DLID 索引が未構築・古い
        Scripts-->>Skill: check-dlid-index と同じ検出結果
        Skill-->>PM: 変更影響候補は返さず、検出結果を返す
    else DLID 索引が最新
        Skill->>Scripts: 記録と違う参照を列挙する
        Scripts->>State: 参照関係と、参照先の索引済みハッシュを読み取る
        Scripts->>Docs: 参照元の title の記録を読み取る
        Scripts-->>Skill: 変更された文書ごとの参照元の一覧
        Skill-->>PM: 変更影響候補
        opt 参照元の修正が必要
            PM->>Docs: 参照元を修正する
        end
        PM->>Docs: title の内容ハッシュを書き換える
    end
```

`check-impact` は、変更影響候補を返したあとの動きを、[プロジェクト管理 AI]に次のとおり指示する。判断・修正・title の[内容ハッシュ]の書き換えは[プロジェクト管理 AI]が行い、script は行わない（要件 [FR-014][req-005-fr-014]、[D-031][req-001-nfr-004]）。

- 参照元ごとに、変更箇所と参照元の該当記述を読み、参照元の修正が必要かを判断する。
- 必要なら、参照元を直す。
- 判断の結果（参照元ごとの、修正の要否と根拠）を、報告に残す。
- 確かめた参照の title に、参照先の[現在ハッシュ]を書く。値は `check-impact` が返したものを使う。
- 確かめていない参照の title は、書き換えない。読まずに一括で書き換えない。読まずに書き換えると、その参照の通知が消え、変更の検出が意味を失う。
- 書いたあとは、`check-impact` をもう一度実行する。
- 報告が空になるまで、これを繰り返す。

<a id="sec-3-8"></a>

### 3.8 resolve-dlid <!-- DLID-venmkyh8532z -->

```mermaid
sequenceDiagram
    participant Caller as 呼び出し元スキル・プロジェクト管理 AI
    participant Skill as resolve-dlid
    participant Scripts as script 群
    participant State as DLID 索引
    participant Docs as Index 対象文書

    Caller->>Skill: DLID の並び
    Skill->>Scripts: 解決を依頼する
    Scripts->>State: 記録されたパス、所属する文書、索引済みハッシュを読み取る
    alt DLID 索引を読み取れない
        Scripts-->>Skill: 失敗と原因
        Skill-->>Caller: 失敗と原因を返す
    else 読み取れた
        loop DLID ごと
            Scripts->>Docs: 記録されたパスの文書を読み、DLID を照合する
        end
        Scripts-->>Skill: DLID ごとの解決結果と、結果ファイルのパス
        Skill-->>Caller: 解決済み（パス、内容ハッシュ、セクションは見出しとアンカー）、記録されたパスに無い、記録が無いのいずれかと、結果ファイルのパス
        Note over Caller: 結果ファイルを、使い終えたら削除する
    end
```

[プロジェクト管理 AI]が参照を書くときは、次の順で行う。

- 参照先を含む[ToC 識別キー]で `check-dlid-index` を実行する。古ければ、`index-dlid`（[ToC]を使うときは `index-docs`）を実行する。
- `resolve-dlid` で、参照先の[DLID]のパスと[内容ハッシュ]を得る。
- [リンク定義]の title に、`"<内容ハッシュ> <DLID>"` を書く。title の無い[リンク定義]を書いて、`update-links` に title を書かせてもよい。このときは、前の 2 つは要らない。
- 参照の行を足したときは、参照元の本文が変わるので、`index-dlid`（[ToC]を使うときは `index-docs`）を実行する。
- title の[内容ハッシュ]だけを書き換えたときは、参照元の[内容ハッシュ]が変わらないので、索引の更新は要らない。

<a id="sec-3-9"></a>

### 3.9 運用の流れ（導入と変更後で共通） <!-- DLID-7abvxracbbba -->

要件 [D-057][req-001-sec-3-1] の流れを、通しの図で示す。この流れは `index-docs` を起点とし、[プロジェクト管理 AI]が `index-docs` の手順 0 として行う。各 SKILL の動きは §3.1〜§3.8 に従い、各 SKILL は次の SKILL の実行を促さない。導入は、この流れの初回である。変更後も、毎回 `check-dlid` から行う。[DLID]の無い文書は[ToC]に入らず、検索と参照の対象から外れるためである。

```mermaid
sequenceDiagram
    actor User as ユーザー
    participant PM as プロジェクト管理 AI
    participant Check as check-dlid
    participant Embed as embed-dlid
    participant Links as check-links
    participant Update as update-links
    participant Docs as Index 対象文書
    participant Index as index-docs
    participant Impact as check-impact

    PM->>Check: DLID を検査する
    Check-->>PM: ID 未付与の文書と見出し、重複
    opt 検出がある
        PM->>Embed: 起動する（起動が書き込みの承認）
        Embed-->>PM: 書き込んだ件数
    end
    PM->>Links: 参照を検査する
    Links-->>PM: 検出事項と、title に書く値
    opt 書き直しで直せる参照がある
        PM->>Update: 起動する（起動が書き込みの承認）
        Update->>Docs: 候補が 1 つに決まるリンク定義を書き直す
        Update-->>PM: 書き直した件数と、書かずに返した参照
    end
    opt 返された参照がある
        PM->>User: 直し方の一覧（文書・行・書く値）を示して確認する
        User-->>PM: 直す分を承認する
        PM->>Docs: 承認された分の参照を直す
    end
    PM->>Index: ToC を構築・更新する（ToC を使わないときは index-dlid で DLID 索引を構築・更新する）
    Index-->>PM: 確定結果、変更の件数、参照検査結果の件数、除外した文書の件数、明細ファイルのパス
    PM->>Impact: 変更の影響を検査する
    Impact-->>PM: 変更影響候補
    opt 参照元の本文を直す
        PM->>Docs: 参照元を修正する
        Note over PM: DLID の検査からやり直す
    end
```

`check-links` と `update-links` を `index-docs` の前に置くのは、参照のリンク先と[DLID]が[DLID 索引]に記録されるためである。書く値は参照先の現物から決まり、どちらも[ToC]を読まない。`check-impact` を `index-docs`（または `index-dlid`）の後に置くのは、最新の[DLID 索引]を前提とするためである。[ToC]は前提としない。参照元の本文を直すと[DLID 索引]が古くなるので、DLID の検査からやり直す。title の[内容ハッシュ]だけを書いたときは、参照元の[内容ハッシュ]が変わらないので、やり直さない。検出が無いときは、`embed-dlid` と `update-links` は起動しない。利用者に確認できない文脈では、返された参照を直さずに、一覧を報告する。

<a id="sec-3-10"></a>

### 3.10 config-backend <!-- DLID-8h32wka90zzk -->

```mermaid
sequenceDiagram
    participant Caller as 利用者・呼び出し元スキル・プロジェクト管理 AI
    participant Skill as config-backend
    participant Script as script
    participant Config as 設定ファイル

    Caller->>Skill: 現行設定の表示（--backend なし）、または設定の書き込み（--backend auto・toc）
    Skill->>Script: 設定の読み取りまたは書き込みを依頼する
    Script->>Config: 現在の設定を読む
    alt 設定ファイルを受理できない
        Script-->>Skill: 失敗と原因
        Skill-->>Caller: 失敗と原因を返す（上書きしない）
    else 現行設定の表示（--backend なし）
        Script-->>Skill: 現在の値と、設定ファイルの有無
        Skill-->>Caller: 現在の設定を返す
    else 現在の値と同じ
        Script-->>Skill: 変わらない
        Skill-->>Caller: 書き換えずに、変わらないことを返す
    else 現在の値と異なる
        Script->>Config: 設定を書く（原子的に置き換える）
        Script-->>Skill: 変更の前後の値、置き場、作用の範囲
        Skill-->>Caller: 書いたことと、全員に作用しうることを返す
    end
```

書くのは設定ファイルだけで、[Index 対象文書]と管理状態には書かない。値を渡す前に、利用者の意図があることを確かめるのは、呼ぶ側である。SKILL は利用者に確認せず、渡された値を書き込みの指示として扱う。`auto` と `toc` 以外の値は、script の引数の検査で拒否され、設定ファイルは書かれない。

<a id="sec-3-11"></a>

### 3.11 issue-dlid <!-- dl-61j80m -->

```mermaid
sequenceDiagram
    participant Caller as 呼び出し元スキル・プロジェクト管理 AI
    participant Skill as issue-dlid
    participant Script as script
    participant Config as 設定ファイル
    participant Docs as プロジェクトルートの下の Markdown

    Caller->>Skill: 個数（省略時は 1）
    Skill->>Script: 発行を依頼する
    Script->>Config: 発行形式と symlinks を読む
    alt 設定ファイルを受理できない
        Script-->>Skill: 失敗と原因
        Skill-->>Caller: 失敗と原因を返す
    else 読めた
        Script->>Docs: 既存の DLID を集める
        loop 個数分
            Script->>Script: 候補を作り、既存と採用済みに無ければ採用する
        end
        alt 引き直しが上限を超えた
            Script-->>Skill: 失敗（1 つも返さない）
            Skill-->>Caller: 失敗と原因を返す
        else 発行できた
            Script-->>Skill: DLID の配列と、読めなかったものの警告
            Skill-->>Caller: DLID の配列と警告
        end
    end
    Note over Caller: 返った値を 1 つずつ、見出しの行の末尾か frontmatter に書く
```

[DLID]を書くのは呼び出し元であり、doc-link の書き込みではない（要件 [FR-030][req-002-fr-030]）。書いた後は、§3.9 の流れで[DLID 索引]（`index-dlid`）または[ToC]（`index-docs`）に入れる。書いた[DLID]は、[DLID 索引]を構築するまで管理状態に記録されず、それまでの解決は「記録が無い」を返す（要件 [FR-030][req-002-fr-030]）。書いた[DLID]は既存の[DLID]として扱われるので、`check-dlid` は検出せず、`embed-dlid` は書き換えない。

<a id="sec-3-12"></a>

### 3.12 find-referrers <!-- dl-cezh6q -->

```mermaid
sequenceDiagram
    participant Caller as 呼び出し元スキル・プロジェクト管理 AI
    participant Skill as find-referrers
    participant Script as script
    participant Docs as Index 対象文書
    participant Detail as 明細ファイル

    Caller->>Skill: DLID の並び、ToC 識別キーと Index 対象指定
    Skill->>Script: 照会を依頼する
    alt DLID でない値・対象指定を受理できない
        Script-->>Skill: 失敗と原因
        Skill-->>Caller: 失敗と原因を返す
    else 受理した
        Script->>Docs: 対象を展開し、文書を 1 件ずつ読む
        loop 文書ごと
            Script->>Script: 定義を使うリンクのうち、title の DLID が渡された DLID のものを取り出し、行と節を求める
        end
        Script->>Detail: DLID ごとの箇所・読めなかった文書を書く
        alt 明細ファイルを書けない
            Script-->>Skill: 失敗と原因
            Skill-->>Caller: 失敗と原因を返す
        else 書けた
            Script-->>Skill: 件数・範囲・警告・明細ファイルのパス
            Skill-->>Caller: 件数・範囲・警告・明細ファイルのパス
        end
    end
    Note over Caller: 明細ファイルを読み、節の対応を組み立てて漏れを判定する
```

[ToC]と管理状態は読まないので、[ToC]が古くても照会できる。結果は今回読んだ現物の範囲に限られる（要件 [FR-031][req-005-fr-031]）。箇所が見つからないことは、走査した範囲に無いことだけを示す。

<a id="sec-3-13"></a>

### 3.13 index-dlid <!-- dl-kexxmq -->

```mermaid
sequenceDiagram
    participant PM as プロジェクト管理 AI
    participant Skill as index-dlid
    participant Scripts as script 群
    participant Docs as Index 対象文書
    participant State as DLID 索引
    participant Detail as 明細ファイル

    PM->>Skill: ToC 識別キーと完全な対象指定
    Skill->>Scripts: 構築を依頼する
    Scripts->>Docs: 対象を展開し、frontmatter と本文を読む
    Scripts->>State: 記録済みの DLID 記録を読み取る
    Scripts->>Scripts: 変更集合を確定し、参照を検査する
    alt いずれかの段階が失敗
        Scripts-->>Skill: 失敗した段階と原因
        Skill-->>PM: 失敗した段階と原因を返す
    else すべて成功
        Scripts->>State: 文書ごとに DLID 記録を書き、文書スコープを記録する
        Scripts->>Detail: 変更集合・除外した文書・参照の検出事項を書く
        Scripts-->>Skill: 件数・除外した文書の件数・明細ファイルのパス
        Skill-->>PM: 件数と明細ファイルのパスを返す
    end
```

[ToC]を読まず、書かない。[Index 対象文書]へは書かない。`index-docs` が最初に呼ぶ部品と同じ部品で、同じ[DLID 記録]を確定する（[DES-005 §3.1][des-005-sec-3-1]）。

<a id="sec-3-14"></a>

### 3.14 check-dlid-index <!-- dl-52zc67 -->

```mermaid
sequenceDiagram
    participant PM as プロジェクト管理 AI
    participant Skill as check-dlid-index
    participant Scripts as script 群
    participant Docs as Index 対象文書
    participant State as DLID 索引
    participant Detail as 明細ファイル

    PM->>Skill: ToC 識別キーと完全な対象指定
    Skill->>Scripts: 鮮度の検査を依頼する
    Scripts->>State: DLID 記録を読み取る
    Scripts->>Docs: 対象を展開し、現物と比べる
    alt 対象・記録を読み取れない
        Scripts-->>Skill: 判定不能と原因
    else 判定できた
        Scripts->>Detail: 変更のある文書・除外した文書を書く
        Scripts-->>Skill: 未構築・最新・更新が必要のいずれかと、件数・明細ファイルのパス
    end
    Skill-->>PM: 結果を返す
```

何も書き込まない（明細の作業ファイルを除く）。[ToC]を読まない。

<a id="sec-3-15"></a>

### 3.15 list-sections<!-- dl-jar8fx -->

```mermaid
sequenceDiagram
    participant Caller as 呼び出し元スキル・プロジェクト管理 AI
    participant Skill as list-sections
    participant Script as script
    participant State as 管理状態
    participant Docs as 指定された文書
    participant Detail as 明細ファイル

    Caller->>Skill: 文書 ID・パスの並び
    Skill->>Script: 照会を依頼する
    Script->>State: 文書 ID の DLID 記録を読む
    alt 指定が無い・上限を超えた・DLID 記録を読めない
        Script-->>Skill: 失敗と原因
        Skill-->>Caller: 失敗と原因を返す
    else 受理した
        loop プロジェクトルートの下の Markdown である文書ごと
            Script->>Docs: 読む
            Script->>Script: 節・直書き・正式な参照・数えなかった DLID を取り出す
        end
        Script->>Detail: 文書ごとの取り出した結果と、調べられなかった文書を書く
        alt 明細ファイルを書けない
            Script-->>Skill: 失敗と原因
            Skill-->>Caller: 失敗と原因を返す
        else 書けた
            Script-->>Skill: 件数・警告・明細ファイルのパス
            Skill-->>Caller: 件数・警告・明細ファイルのパス
        end
    end
    Note over Caller: script で明細ファイルを読み、使い終えたら削除する
```

[DLID 索引]が古くても、パスで指定した文書は照会できる。[文書 ID]で指定した文書は、記録されたパスに無ければ、調べられなかった文書として返る。

<a id="sec-4"></a>

## 4. カスタム Agent との受け渡し <!-- DLID-ytajmhsv2p1t -->

SKILL とカスタム Agent の間の依頼と結果は、[Agent とのデータ受け渡し規約][exchange-rules]に従う。運ぶのは script が生成した識別値だけで、置き場は `.temp/doc-link/<skill>/` の下で、識別値から script が決める（[DES-002 §4][des-002-sec-4]）。依頼と結果は script が書き、書き終えてから公開する。結果は Agent が script へ渡し（`toc-updater` は値を引数で、`query-worker` は答えの JSON を標準入力で）、script が書く。`query-worker` の答えは、script が形式と見出しの引き当てを検査し、通ったものだけを書く。`query-worker` への依頼は、文書 1 件ごとに script が書いて公開し、その絶対パスを返す。読む側は script から絶対パスを受け取って直接読む。終了の値は文字列で、正常は `"0"` とする（`query-worker` は、担当のすべての文書に答えが置かれていることが、終了の値の代わりになる）。成否は script が判定する。処理が終わったら、依頼と結果を削除する。

| 項目                               | `toc-updater`（情報生成）                                                                                                                         | `query-worker`（検索）                                                                                                                                                                                                                                                                                                                                                                                                                      |
| ---------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 識別値                             | 構築 ID と[文書 ID]の並び（最大 3）                                                                                                               | 検索 ID に枝番を付けた、担当の識別値（担当の数だけある）                                                                                                                                                                                                                                                                                                                                                                                    |
| 依頼                               | 対象文書の絶対パス、フィールドごとの記述上限 `L`（要件 [D-044][req-003-sec-7-4]）。内部許容上限 `H` は含めない（要件 [NFR-008][req-001-nfr-008]） | 検索のタスクと[ToC 識別キー]（担当に共通）。担当の文書は、script が 1 件ずつ、見せる内容（中身は[DES-006 §2][des-006-sec-2]）の絶対パスで渡す                                                                                                                                                                                                                                                                                               |
| 結果                               | 目的、内容概要、適用される作業、検索用キーワード。見出しから取得できない場合はタイトル                                                            | 文書ごとに、関連の強弱（`yes`・`maybe`・`no`）、`yes`・`maybe` なら関連理由と、必要ならセクションの見出しの並び（script が[文書 ID]・[セクション ID]へ引き当てる）。結果には `relevance` を付け、`no` は含めない                                                                                                                                                                                                                            |
| エラー値                           | `"source_unreadable"`（対象文書を読めなかった）                                                                                                   | なし（関連しない答えが、空集合に当たる）                                                                                                                                                                                                                                                                                                                                                                                                    |
| script の検査                      | `L`・`H` による長さの検証（[DES-008 §4][des-008-sec-4]）                                                                                          | 答えが JSON として読め、キーと型が合うこと（関連の強弱が `yes`・`maybe`・`no` のどれかであること。`no` に理由・見出しが付いていないこと）。答えの見出しが、その文書のセクションの見出しに引き当てられること（正規化した完全一致、またはその文書の中で一意に決まる前方一致）。合わないときは何も保存せず、直すべき箇所と、その文書の見出しの候補を返す。Agent は同じ文書に答え直せる。見出しを読み替えて補わない。保存した答えは上書きしない |
| 終了の値が無い、または定義外のとき | その文書の生成を失敗とし、B-04 の失敗として扱う（[DES-004 §3][des-004-sec-3]）                                                                    | 検索を失敗として返す。いずれかの担当で、答えの保存されていない文書が残っているとき（Agent が答えを渡せなかったとき）である。関連する文書が無いときは、すべての文書に `no` の答えが保存されている                                                                                                                                                                                                                                            |
| 削除する時点                       | [文書情報]を確定した後、または構築の終了時                                                                                                        | `query-docs` が結果を返した後                                                                                                                                                                                                                                                                                                                                                                                                               |

[req-002-sec-9-2]: ../requirement/REQ-002_document-id.md#92-dlid-付与操作- "3caf29a67ab6 DLID-mkcvqte59nvc"
[req-002-sec-9-1]: ../requirement/REQ-002_document-id.md#91-文書-id確認処理- "510a59ad1957 DLID-5ht9ebyeq2m3"
[req-004-sec-12]: ../requirement/REQ-004_search.md#12-文書検索- "4cf09e7d9578 DLID-r6j09pswcpzg"
[req-005-sec-13]: ../requirement/REQ-005_references.md#13-文書参照とリンク検査- "8466f85ce6d3 DLID-9nc60w1jj966"
[req-003-sec-10]: ../requirement/REQ-003_toc.md#10-既存tocとの比較による変更検出- "e3247f33a154 DLID-djxbs1zd8bwk"
[req-003-sec-7-4]: ../requirement/REQ-003_toc.md#74-ai-生成フィールドの上限- "dca816a48467 DLID-afs68x15mq0n"
[req-003-sec-11-2-2]: ../requirement/REQ-003_toc.md#1122-文書情報の取得と生成- "d4f2adc9bd26 DLID-6vjpqdstr90y"
[req-005-sec-13-1]: ../requirement/REQ-005_references.md#131-セクション参照- "4a66937e9726 DLID-5p5ms6a74w73"
[req-002-sec-8]: ../requirement/REQ-002_document-id.md#8-index-対象リストの確定- "b016d8a5e55d DLID-ephpayqvh78w"
[req-003-sec-11-2-4]: ../requirement/REQ-003_toc.md#1124-toc-候補の検査と確定- "b71200b47013 DLID-3mhrvbx44c87"
[des-002-sec-3]: DES-002_execution-responsibilities.md#3-skill-と-script-の接続規則- "c0df9e910fdf DLID-gjwba2n3mq4v"
[des-008-sec-4]: DES-008_content-rules.md#4-ai-生成フィールド- "db4f46758070 DLID-7et3ryybpbag"
[des-006-sec-2]: DES-006_search.md#2-検索結果の契約- "0f2213f09aba DLID-p07g3hc4e4xd"
[des-006-sec-3]: DES-006_search.md#3-dlidの解決- "4957a2ac34b5 DLID-m0xegzfyhc3k"
[des-005-sec-2-1]: DES-005_indexing.md#21-dlid-付与操作- "ceec2470483a DLID-kxx8fczbwref"
[des-008-sec-1]: DES-008_content-rules.md#1-文書-idの読取りと書込み- "efb3a0d1c4e2 DLID-cf1n0ndmf0fe"
[des-005-sec-2]: DES-005_indexing.md#2-対象確定id-確認と-dlid-付与- "f2f62693600a DLID-6b3d2nqzpw75"
[des-005-sec-3]: DES-005_indexing.md#3-変更集合の確定- "09434608a130 DLID-ext9ze054hbx"
[des-005-sec-4]: DES-005_indexing.md#4-必要情報の取得と候補確定- "78b2340bc473 DLID-dfsegbf7p2q9"
[des-005-sec-5]: DES-005_indexing.md#5-書き込みの単位- "81a1b21f58e5 DLID-hs82xgzwkpyz"
[des-007-sec-1]: DES-007_references-impact.md#1-正式な参照と検査根拠- "e464a4162e82 DLID-pnrn5dyy7z05"
[des-004-sec-3]: DES-004_state-machines.md#3-toc構築再構築の実行- "9a3f0746e6ec DLID-kz06g0w7tsvs"
[des-004-sec-5]: DES-004_state-machines.md#5-dlid-付与操作の実行- "82a90487c315 DLID-evgp45p8prf7"
[des-006-sec-1]: DES-006_search.md#1-検索前の判定- "04b78714750b DLID-ksmh21dbz9zv"
[des-007-sec-2]: DES-007_references-impact.md#2-逆参照と影響候補- "6cfe708aeaec DLID-9chw5bzdm8zm"
[des-007-sec-3]: DES-007_references-impact.md#3-変更影響候補の通知- "0ad2245def0d DLID-mjeyc85ak4w3"
[req-006]: ../requirement/REQ-006_backend-switch.md "647bb1abf1b8 DLID-emxm9mx5a4d2"
[des-011-sec-2]: DES-011_backend-switch.md#2-基盤判定- "417b78a6a9e6 DLID-1m0mz21ac6eg"
[des-011-sec-6]: DES-011_backend-switch.md#6-構築index-docs- "5c8fc1465832 DLID-bxb28mdy9mv6"
[des-011-sec-7]: DES-011_backend-switch.md#7-検索query-docs- "180269839dcd DLID-2g8yj5b314bg"
[des-011-sec-9]: DES-011_backend-switch.md#9-検査解決の-skill- "b54e9fcce46a DLID-fa8b68px7c38"
[exchange-rules]: ../../rules/agent_data_exchange_rules.md "a0265234eeb5 DLID-2g3cgnnry3bm"
[des-002-sec-4]: DES-002_execution-responsibilities.md#4-保留と後続設計- "bc49263045f0 DLID-8ck587eq1qnd"
[req-001-nfr-008]: ../requirement/REQ-001_overview.md#nfr-008-生成指示と検証基準の分離- "6e9a7dfc967a DLID-fc5e4s6nctp9"
[req-002-fr-001]: ../requirement/REQ-002_document-id.md#fr-001-文書-idの発行と読み取り- "8fe24cf5a303 DLID-z0g4zx0wr0cn"
[req-002-fr-030]: ../requirement/REQ-002_document-id.md#fr-030-書き込まないdlidの発行- "e3b6763b00f2 dl-87eg0z"
[des-005-sec-2-2]: DES-005_indexing.md#22-書き込まない発行- "9b1a3f474cff dl-zn44qp"
[req-005-fr-031]: ../requirement/REQ-005_references.md#fr-031-参照している箇所の照会- "f13e081120e1 dl-ahkgtb"
[des-007-sec-5]: DES-007_references-impact.md#5-参照している箇所の照会- "b7406ba0bfee dl-q3cvmy"
[req-002-fr-002]: ../requirement/REQ-002_document-id.md#fr-002-文書-idの検証- "65ab0ed4ddcf DLID-edwjjf150svm"
[req-002-fr-017]: ../requirement/REQ-002_document-id.md#fr-017-toc-識別キーとindex-対象指定の受領- "71adc9d7f6dd DLID-3wc02prwb6x7"
[req-002-fr-018]: ../requirement/REQ-002_document-id.md#fr-018-dlidの解決- "836f5b4a5a69 DLID-8vajyevfatkv"
[req-003-fr-003]: ../requirement/REQ-003_toc.md#fr-003-文書の移動改名の認識- "1cd7663d13bb DLID-grzqdx81bakh"
[req-003-fr-005]: ../requirement/REQ-003_toc.md#fr-005-文書情報の生成- "b5dc7d434a07 DLID-65nf6n2jax82"
[req-003-fr-011]: ../requirement/REQ-003_toc.md#fr-011-文書全体の変更検出- "52a6aacc0782 DLID-a7nqc4aq8zwb"
[req-003-fr-012]: ../requirement/REQ-003_toc.md#fr-012-セクション単位の変更検出- "9f23bd5f0f0b DLID-8kfhte6q4ywd"
[req-004-fr-006]: ../requirement/REQ-004_search.md#fr-006-文書検索- "0c77ab9df95a DLID-481cwc8365a3"
[req-005-fr-009]: ../requirement/REQ-005_references.md#fr-009-id-付きリンクの検査- "de7b1829436b DLID-zacf5tmy6x4x"
[req-005-fr-010]: ../requirement/REQ-005_references.md#fr-010-参照パス修正情報の通知- "c50189c32c47 DLID-ev07yszprm9m"
[req-005-fr-013]: ../requirement/REQ-005_references.md#fr-013-変更影響候補の特定- "ef89c2dbe39b DLID-cnw6h5pzv3wz"
[req-005-fr-014]: ../requirement/REQ-005_references.md#fr-014-変更影響候補の通知- "6c8c8c9ab15a DLID-j0z4w1wm0g4p"
[req-005-fr-015]: ../requirement/REQ-005_references.md#fr-015-変更報告の管理- "af90698a6186 DLID-8btcs80840gr"
[req-005-fr-016]: ../requirement/REQ-005_references.md#fr-016-不整合検査- "1ba6ae736fde DLID-jhkngqtfdnhn"
[req-001-nfr-004]: ../requirement/REQ-001_overview.md#nfr-004-index-対象文書への書き込み境界- "a8b572ab45e7 DLID-kp2w32mbpdb8"
[req-001-sec-3-1]: ../requirement/REQ-001_overview.md#31-システム全体フロー- "2602854e1c8b DLID-5e8mpztyp4me"
[des-007-sec-4]: DES-007_references-impact.md#4-不整合検査- "8444ac0f5d3b DLID-wpjybjaee1df"
[des-011-sec-8]: DES-011_backend-switch.md#8-失敗の報告と通知- "0d92a309f486 DLID-dgcb7xq6remn"
[req-002-fr-032]: ../requirement/REQ-002_document-id.md#fr-032-dlid-索引の構築- "53be938f5732 dl-t1xqkc"
[req-002-fr-033]: ../requirement/REQ-002_document-id.md#fr-033-dlid-索引の鮮度の検査- "13af5babb741 dl-sx6g9f"
[des-005-sec-3-1]: DES-005_indexing.md#31-dlid-索引の構築と鮮度の検査- "a06d7e9bd8e3 dl-2rwdbw"
[des-004-sec-7]: DES-004_state-machines.md#7-dlid-索引の構築の実行- "4164458a121e dl-1486v8"
[req-005-fr-034]: ../requirement/REQ-005_references.md#fr-034-節と直書きの照会 "1830bc65c402 dl-467bn4"
[des-007-sec-6]: DES-007_references-impact.md#6-節と直書きの照会 "52b185f09dd9 dl-gbgdcr"
[dl-m1va8c]: ../reference-update/requirement/REQ-008_reference-update.md#起動と対象 "6623b3a17666 dl-m1va8c"
[dl-3wzrxg]: ../reference-update/requirement/REQ-008_reference-update.md#書き直す参照 "c366b169366a dl-3wzrxg"
[dl-e6fkwz]: ../requirement/REQ-002_document-id.md#93-dlidを発行するときの照合 "bdbd70f2b239 dl-e6fkwz"
[dl-s934ks]: DES-018_markdown_files_detail_design.md#41-dlid-の発行 "869181696d1c dl-s934ks"
[dl-0mwcsy]: DES-018_markdown_files_detail_design.md#5-skill-の案内 "71fcf524c781 dl-0mwcsy"
[dl-ednfrp]: ../reference-update/design/DES-015_reference_update_design.md#des-015-参照の書き直し-基本設計 "17f8fa8719c8 dl-ednfrp"
[dl-kj5ta3]: ../reference-update/design/DES-016_reference_update_detail_design.md#des-016-参照の書き直し-詳細設計 "d12657a7879d dl-kj5ta3"
[dl-mrtp9e]: ../reference-update/design/DES-015_reference_update_design.md#5-シーケンス図 "279e78b91b82 dl-mrtp9e"
[dl-g07j9y]: ../reference-update/design/DES-016_reference_update_detail_design.md#43-検出事項と判定材料の構造 "597e6f5a5277 dl-g07j9y"
[dl-4qr3xc]: ../reference-update/design/DES-016_reference_update_detail_design.md#8-検査の案内 "4c9e61e92fb3 dl-4qr3xc"
[dl-nnhr9n]: ../reference-update/design/DES-016_reference_update_detail_design.md#31-引数と対象の確定 "d5b6208895f2 dl-nnhr9n"
[des-005]: DES-005_indexing.md "2eae864fbedb DLID-dgphqw70rkpz"
