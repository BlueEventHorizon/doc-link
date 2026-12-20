---
doc_link_id: dl-4cj3ag
spec_type: requirement_detail
feature_type: temporary-feature
feature_note:
  - この文書が、この文書の対象範囲における現在の内容である。旧仕様（ソースコード・要件定義書・設計書・計画書）の記述は現在の内容ではなく、矛盾の有無に関わらずこの文書へ置き換わっている。
  - 旧仕様ファイルは本 feature 実装完了まで書き換えない。新規ファイル / 新規ディレクトリとして切り出すこと。
  - 本 feature 実装完了後、旧仕様との齟齬を解消する（merge）。merge は意味の統合であり、文書の物理的な結合ではない。
  - 旧仕様と同一スコープの内容は旧仕様側へ移す。スコープが異なる内容は分離したまま維持し、この文書を残す。
---

# REQ-008 [doc-db]の失敗の報告 <!-- dl-85jpgt -->

[doc-db]が失敗したときに、利用者へ何を報告するかを定める。対象範囲は、[REQ-006][req-006] の報告の内容（[FR-021][req-006-fr-021] の報告の項、[FR-023][req-006-fr-023] の理由の項、[NFR-009][req-006-nfr-009] の通知の内容、[AC-042][req-006-ac-042] の通知と結果の内容）と、[FR-028][req-006-fr-028] の契約への追加である。

## 失敗の扱いと報告の内容 <!-- dl-h25g0k -->

- プラグインは、[doc-db]の失敗を、分類（OpenAI の失敗か、再試行できるか、障害か）だけで扱う。[doc-db]のエラーの詳細を解釈しない。
- 報告には、失敗の分類と、[doc-db]が返したエラーの文を含める。
  - [doc-db]が返したエラーの文とは、[doc-db]が失敗を伝えるために返す文である。エラーの文言、同期の失敗の文、プラグインが失敗として扱った警告の文を含む。
  - [doc-db]が返した文は、書き換えず、要約せず、そのまま含める。
- プラグインは、原因を推測して書き足さない。特定の原因を断定しない。
- [doc-db]が文を返さない失敗（応答が得られない、接続が断たれた、など）は、失敗の分類だけを報告する。
- [ToC]で続けるときの通知（[FR-023][req-006-fr-023]）の項目は変わらない。理由は、利用者の選択を示す。[doc-db]が返した文は、選択の前の報告で伝わっているので、通知に繰り返さない。
- 認証情報を含めない責任は、文を書く[doc-db]が持つ（次節）。プラグインは、OpenAI の認証情報を読まず、[doc-db]へ渡さない（[NFR-009][req-006-nfr-009] のうち、この部分は変わらない）。

## [doc-db]に求める契約の追加 <!-- dl-7kjfq7 -->

[doc-db]は、プラグインへ返すエラーの文と警告の文に、認証情報（API キーと、その一部）を含めない。

- 対象は、JSON-RPC のエラーの `message`、HTTP のエラーの応答の本文、同期ジョブの応答の `errors`、検索の応答の `warnings` である。
- この契約は、[FR-028][req-006-fr-028] の契約に加わる。

## 受け入れ条件 <!-- dl-98n2x5 -->

- [doc-db]が文を返した失敗では、報告が、失敗の分類と、[doc-db]が返した文を、書き換えずに含むこと。
- [doc-db]の再順位付けが失敗し、プラグインが検索を失敗として扱ったとき、報告が、[doc-db]が返した警告の文を含むこと。
- [doc-db]が文を返さない失敗では、報告が、失敗の分類を含み、プラグインが推測した原因を含まないこと。
- 出力・作業ファイル・管理状態に、プラグインが OpenAI の認証情報を書き込まないこと（[AC-046][req-006-ac-046] は変わらない）。

[req-006]: ../../requirement/REQ-006_backend-switch.md "0f4eac56800b DLID-emxm9mx5a4d2"
[req-006-fr-021]: ../../requirement/REQ-006_backend-switch.md#fr-021-doc-dbが使えないときの扱い "e2bb316b3cad DLID-p310fey990k1"
[req-006-fr-023]: ../../requirement/REQ-006_backend-switch.md#fr-023-tocで続けるときの通知 "a27e4ed26e4a DLID-teevqc3s1v6d"
[req-006-fr-028]: ../../requirement/REQ-006_backend-switch.md#fr-028-doc-dbに求める契約 "6f2687eb6b8a DLID-w17kedmxgr9s"
[req-006-nfr-009]: ../../requirement/REQ-006_backend-switch.md#nfr-009-認証情報の非取扱い "1563cf97b0a5 DLID-mc29rz833cbk"
[req-006-ac-042]: ../../requirement/REQ-006_backend-switch.md#ac-042-tocで続けるときの通知 "84fb8f54e79a DLID-4ym355hx2w8b"
[req-006-ac-046]: ../../requirement/REQ-006_backend-switch.md#ac-046-認証情報の非取扱い "9bcbdb2eae9b DLID-sfmhp1b5d8nv"
