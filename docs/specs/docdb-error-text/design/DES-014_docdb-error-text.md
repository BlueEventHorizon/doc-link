---
doc_link_id: dl-zvht3v
spec_type: design_detail
feature_type: temporary-feature
feature_note:
  - この文書が、この文書の対象範囲における現在の内容である。旧仕様（ソースコード・要件定義書・設計書・計画書）の記述は現在の内容ではなく、矛盾の有無に関わらずこの文書へ置き換わっている。
  - 旧仕様ファイルは本 feature 実装完了まで書き換えない。新規ファイル / 新規ディレクトリとして切り出すこと。
  - 本 feature 実装完了後、旧仕様との齟齬を解消する（merge）。merge は意味の統合であり、文書の物理的な結合ではない。
  - 旧仕様と同一スコープの内容は旧仕様側へ移す。スコープが異なる内容は分離したまま維持し、この文書を残す。
---

# DES-014 [doc-db]の失敗の報告 <!-- dl-rm93ct -->

[doc-db]の失敗の報告に、[doc-db]が返した文を添える設計を定める。失敗の分類（[DES-011 §2.3][DLID-2fn0zmfkgx72]）と、報告の項目（[DES-011 §8.1][DLID-fc6kgceyfk8e]）は変えない。変えるのは、報告の文に何を含めるかである。

対象範囲は、[DES-011][des-011] の次の記述である。

- [DES-011 §2.2][DLID-c065g6m6p3zk] の末尾の「例外の文言は、利用者向けの出力に載せない」
- [DES-011 §2.3][DLID-2fn0zmfkgx72] の「[doc-db]が返したエラーの文言・HTTP の本文は、利用者向けの出力に載せない」
- [DES-011 §7.2][DLID-kgetcnfk06tn] の 5 項の「失敗は固定の説明で報告し、警告の原文は含めない」
- [DES-011 §8.1][DLID-fc6kgceyfk8e] の表の「原因」の行の「失敗の分類・終了コード・HTTP の状態コード・識別子に限る」

次の記述は、この設計で変えない。分類の確度についての注記であり、[doc-db]が返した文ではないためである（[REQ-008][req-008]）。

- [DES-011 §2.3][DLID-2fn0zmfkgx72] の、識別子の無い内部エラーを OpenAI の失敗と推定し、推定であることを明記する扱い
- [DES-011 §10][DLID-qw5hyw9agt2s] の、起動したプロセスが接続の前に終了した（`exited_early`）ときの原因の要約（認証情報が無いときも、この形になる）

## [doc-db]が返した文の取り出し <!-- dl-9672mm -->

要件: dl-h25g0k、dl-7kjfq7。

[doc-db]のクライアントの例外は、[doc-db]が返した文を、失敗の分類（`detail`）とは別に持つ。プラグインが自分で作った文は、[doc-db]が返した文として扱わない。

| 失敗                                                        | [doc-db]が返した文                                                                    |
| ----------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| JSON-RPC のエラー                                           | `error.message`（文字列で、空白を除いて空でないとき）                                 |
| `tools/call` の結果の `isError`                             | 結果の `content` のうち `text` の文（空でないとき）                                   |
| HTTP の 4xx・5xx                                            | 応答の本文（空白を除いて空でないとき）                                                |
| 応答が得られない・接続の断・形式の誤り・設定                | 無い（プラグインが検出した失敗であり、[doc-db]は文を返していない）                    |
| 同期ジョブの失敗（`failed`、文書ごとの失敗）                | ジョブの応答の `errors` の文字列の要素（返された順。文字列でない要素は含めない）      |
| 検索の再順位付けの失敗（[DES-011 §7.2][DLID-kgetcnfk06tn]） | `warnings` のうち、再順位付けの失敗を示す警告の文（接頭辞を含めて、警告の文そのもの） |

- 文の中身は、解釈しない。分類は、従来どおり識別子で行う（[DES-011 §2.3][DLID-2fn0zmfkgx72]）。
- 文が無いとき（`message` が無い、空など）、プラグインは代わりの文を、[doc-db]が返した文として出さない。

## 報告への添え方 <!-- dl-14fxms -->

要件: dl-h25g0k、dl-98n2x5。

[doc-db]が返した文があるとき、報告の文の後ろに、次の形で添える。

```text
{プラグインが組み立てた文}。doc-db が返した文: {文}
```

- 文が複数あるときは、返された順に `/` でつなぐ。
- 文は、書き換えず、切り詰めない。件数も絞らない。
- 添える先は、止まって報告するときの「原因」（`cause`。[DES-011 §8.1][DLID-fc6kgceyfk8e]）と、障害のときの `errors` の要素である。どちらも、組み立てる場所は[doc-db]の同期と検索の共通モジュールだけである。そこで添えるので、`index-docs` と `query-docs` の両方の報告に効く。
- 接続の確認（`initialize`）の失敗で[doc-db]が文を返したときは、接続の失敗の分類の後ろに、同じ形で添える。起動したのに接続できなかったときの報告に出る。
- 文が無いときは、何も添えない。従来の文のままである。
- 再順位付けの失敗は、次のとおりになる（例）。

```text
doc-db のリランクが失敗したため、検索結果を返さなかった。doc-db が返した文: rerank failed, kept merged order: 推論 API が HTTP 500 を返しました（type=server_error code=overloaded message=busy; key sk-***）
```

- [ToC]で続けるときの通知（[DES-011 §8.2][DLID-kj953y91qvgb]）は変えない。

## 確かめていない事項 <!-- dl-3sk328 -->

- 同期で多くの文書が失敗したとき（OpenAI の失敗で全文書が失敗するなど）、ジョブの `errors` の件数が多く、報告が長くなる。件数を絞る上限は、量の実測が無いので設けない（TBD）。
- [doc-db]が文に認証情報を含めないこと（[REQ-008][req-008] の契約）は、[doc-db]の実装を読んで確かめた。推論 API のエラーの文言は状態コードだけを示す。再順位付けの失敗の警告には、OpenAI の応答の本文から取り出した要点（`error.type`・`error.code`・`error.message`）が添えられ、API キーと、`sk-` で始まるキーらしい文字列は伏せられる。本文の生の文字列は載らない。実機の失敗の応答では、確かめていない。

[des-011]: ../../design/DES-011_backend-switch.md "bd75e9cdcfb9 DLID-dwtbdwda6d0e"
[DLID-c065g6m6p3zk]: ../../design/DES-011_backend-switch.md#22-doc-dbへの接続と起動 "23830549f256 DLID-c065g6m6p3zk"
[DLID-qw5hyw9agt2s]: ../../design/DES-011_backend-switch.md#10-導入起動openai-の認証情報 "b1abef48722c DLID-qw5hyw9agt2s"
[DLID-2fn0zmfkgx72]: ../../design/DES-011_backend-switch.md#23-失敗の分類 "f98584129f17 DLID-2fn0zmfkgx72"
[DLID-kgetcnfk06tn]: ../../design/DES-011_backend-switch.md#72-doc-dbの検索 "915b4ebc3d05 DLID-kgetcnfk06tn"
[DLID-fc6kgceyfk8e]: ../../design/DES-011_backend-switch.md#81-失敗の報告止まる "78f9677660f8 DLID-fc6kgceyfk8e"
[DLID-kj953y91qvgb]: ../../design/DES-011_backend-switch.md#82-tocで続けるときの通知 "f8b838f449ea DLID-kj953y91qvgb"
[req-008]: ../requirement/REQ-008_docdb-error-text.md "f74f5f2b6041 dl-4cj3ag"
