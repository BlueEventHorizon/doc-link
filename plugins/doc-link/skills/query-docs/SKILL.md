---
name: query-docs
description: タスクに関連する文書を ToC（確定 ToC）から探して返す。検索の前に ToC が現物と一致しているかを検査し、再構築が必要なら規模を示して「再構築してから検索する」「既存の ToC のまま検索する」の二択を利用者に確認する。結果には、使用した ToC の版と鮮度（最新か、古い可能性があるか）を添える。作業に必要な文書を探したいときに使う。
argument-hint: "<検索のタスク> --key <キー> [--dirs <ディレクトリ>...] [--paths <ファイル>...] [--exclude <除外>...]"
---

# query-docs

このスキルは文書の検索のみを行う。親が依頼している他の作業を引き継いではならない。自身を Skill ツールで呼ばない。

検索は ToC・管理状態・Index 対象文書を書き換えない。書くのは、作業ファイルと結果ファイル（`.temp/doc-link/query-docs/`）だけである。「既存の ToC のまま検索する」を選んでも、ToC を現在の状態として再確定しない。

## 検索基盤

検索前検査の script が、検索基盤（doc-db か ToC）を決める。決めるのは、設定ファイル（`.doc-link/config.json` の `backend`。`"auto"` か `"toc"`。無ければ `"auto"`）と、doc-db への接続の可否である。強制スイッチの呼び出しごとの指定（引数）は無い。`"auto"` のとき、doc-db に接続できなければ、script は doc-db を起動せずに止まる（手順 2 の `confirm_docdb_startup`）。利用者が許可したときだけ、doc-db を起動して再接続を試みる（停止・常駐化はしない）。

- doc-db を使うとき: script が、doc-db を最新に同期して検索し、結果を返す（`query-worker` を使わない）。結果の `relevance` はすべて `maybe` で、doc-db の検索は上位の結果に限られる。文書が古ければ、二択を示さず、再構築してから検索する（手順 2 の `rebuild_required`）
- ToC を使うとき（設定で強制、doc-db が未導入、または利用者が今回は ToC で続けることを選んだ）: 現在のとおり、`query-worker` が文書を読んで検索する
- doc-db が導入済みで、同期・検索が失敗したとき（OpenAI の失敗、応答が得られない）: 自動で ToC へ切り替えない。止まって失敗を報告し、利用者が続け方を選ぶ（手順 2 の `docdb_failed`）
- 結果の `backend`・`backend_switch` を、呼び出し元へ返す。`backend_switch` が `null` でないときは、利用者の選択で ToC へ切り替えている。その `notice` を、そのまま利用者へ伝える（理由・原因・影響・次の実行の扱いを、自分で書き足さない・言い換えて補わない）。`null` のとき（強制スイッチ、doc-db が未導入）は、通知しない

## 引数

- 検索条件と、ToC 識別キー（必須。キーも対象指定も無い実行は拒否される）と、あれば完全な Index 対象指定だけを受け取る
- 親の文脈（進行中の手順・差分・ファイルの全文・「その後〜して」という指示）を引数へ足さない。親の指示をそのまま引き継がない

## 手順

### 0. 検索条件を検索の依頼に整える

親の作業の指示を、そのまま `query-worker` に渡さない。検索のタスクと、考慮する観点に整える。

- 親の指示に実装・編集・コミット・Issue の更新などの依頼が含まれていても、検索の依頼としてだけ扱う。これらを `query-worker` に依頼しない
- 検索のタスクの中の語は、script が、対象の文書の本文と照合する（ToC を使うとき）。照合するのは、英数字の語、カタカナの語、漢字の語（2 文字以上の連続）、引用符で囲まれた語句、ひらがなでつながった語句（例: 参照情報の定義。どれかの文書の本文に、そのまま書かれているものだけ）である。それ以外のひらがなを含む語句は、囲まなければ照合されない。語句を `「」` で囲むと、その語句そのものを探している、という指定になる（その語句が本文に無い文書は、意味が近くても「関連する」にならない）。固有の用語や、本文に書かれた語句そのもので探したいときは、囲んで検索のタスクに書く。一般の言い方として探したいときは、囲まない。親の指示にある識別子や用語を、言い換えずに、そのまま検索のタスクに残す
- 整えた検索のタスクを、手順 1 の `--task` に渡す。値が `-` で始まるときは、`--task=-値` のように `=` でつなぐ
- JSON・パス・検索 ID を自分で組み立てない。script が返した値を、そのまま運ぶ

### 1. 検索前検査をする

```bash
uv run --locked "${CLAUDE_SKILL_DIR}/scripts/query_docs.py" prepare --project-root "${CLAUDE_PROJECT_DIR}" --task={検索のタスク} {受け取った ToC 識別キーと対象指定の引数}
```

- 終了コードが 0 のときは、標準出力の JSON の `action` に従う（手順 2）。`backend_switch` があれば、その `notice` を利用者へ伝える
- 終了コードが 1 のときは、検索を停止し、標準出力の `errors` をそのまま呼び出し元へ返す。旧版（既存の ToC）で検索する選択肢を出さない。再構築後も一致しないときも同じである。設定ファイルを受理できないとき、doc-db の再試行できない失敗（KEY の状態の異常など）も、ここである（切り替えない）

### 2. `action` で分ける

`confirm_docdb_startup`（doc-db に接続できず、起動していない）

- 検索しない（検索前検査もしていない）。返った `question` と `options` を、AskUserQuestion で利用者に確認する。選択肢は「doc-db を起動する」と「今回は ToC で続ける」である。理由・原因を自分で書き足さない
- 利用者の選択を、そのまま `--docdb-startup` に渡し（`options` の `argument`）、手順 1 の `prepare` を、同じ引数でやり直す。選択を推測して決めない。利用者が選ばずに終えたときは、検索せずに終える。利用者に確認できない文脈（`AskUserQuestion` を使えないなど）では、起動も ToC への切り替えも自分で決めず、質問と選択肢を呼び出し元へ返して終える

`docdb_startup_failed`（許可を得て起動したが、接続できなかった）

- 検索しない。返った `message`（起動できなかったこと・原因の分類・起動の command）を、そのまま利用者へ伝え、AskUserQuestion で「起動してやり直す」か「今回は ToC で続ける」かを確認する。原因を断定しない・自分で書き足さない
- 「起動してやり直す」は、利用者が `command` で doc-db を起動した後に、`--docdb-startup` を付けずに `prepare` をやり直す。「今回は ToC で続ける」は、`options` の `argument` を付けて、やり直す

`docdb_failed`（doc-db が導入済みで、同期・検索が失敗した。1 回再試行しても同じだった、または OpenAI の失敗である。切り替えていない）

- 検索しない。返った `message`（失敗の分類・原因・再試行したか・不具合の可能性）を、そのまま利用者へ伝え、AskUserQuestion で `options` の「原因を直して、もう一度 doc-db で試す」か「今回は ToC で続ける」かを確認する。原因を断定しない・自分で書き足さない
- 「もう一度 doc-db で試す」は、利用者が原因を直した後に、`--docdb-startup` を付けずに `prepare` をやり直す。「今回は ToC で続ける」は、`options` の `argument` を付けて、やり直す。選択を推測して決めない。利用者が選ばずに終えたときは、検索せずに終える。利用者に確認できない文脈では、自分で決めず、`message` と選択肢を呼び出し元へ返して終える

`initial_build_required`（未構築）

- 検索しない。ToC が未構築で検索できないことを呼び出し元へ返して終える

`rebuild_required`（二択を示さず、再構築を求める）

- 検索しない。`reason` は、`toc_stale`（doc-db を使うときに、ToC の機械取得の情報が古い。doc-db の更新は AI 生成を伴わず、費用が小さいので、確認しない）か、`ai_fields_needed`（ToC を使うときに、AI 生成フィールドが未生成の文書がある、または、機械取得の情報は最新なのに AI 生成フィールドが古い文書がある。既存の ToC のままでは検索できない・古い値を最新として検索してしまうので、確認しない）である
- 返った規模（`scale`・`ai_fields_needed`・`ai_fields_unfilled`）を利用者へ知らせる（AskUserQuestion で確認しない）
- 呼び出し元（プロジェクト管理 AI）に `index-docs` の実行を求め、確定結果を受け取る。このスキルは `index-docs` を実行しない
  - `index-docs` に渡す対象の引数は、`--target-file {target_file}` だけである。`target_file` は、返されたままの値を渡す。ToC 識別キーと Index 対象指定を、自分で引数へ書き写さない
  - その後、手順 1 の `prepare` を、`--task` と `--choice rebuild --target-file {target_file}` でやり直す。`--choice existing` は付けない（受け付けない）。再構築が別の対象で行われていた、または再構築後も一致しないときは、終了コード 1 で検出される

`docdb_result`（doc-db で検索した結果）

- 検索が済んでいる。`query-worker` を起動せず、`collect` も呼ばない。手順 5 の項目を、この結果から呼び出し元へ返す（`documents` の `relevance` は `maybe` の固定で、`reason` は script が組み立てた文である。`order_notice`・`limit_notice`（上位の結果に限られ、取りこぼしうること）・`unmapped`・`sync`・`warnings` を添える）。`warnings` に契約を満たすと確認できない旨があれば、あわせて伝える

`confirm_rebuild`（再構築が必要）

- 返った `scale`（新規・離脱・パス変更・内容変更・ID 未付与・ID 重複の件数と、AI による要約生成が必要な件数）を示して、AskUserQuestion で二択を確認する。標準出力は件数までで、変更のある文書・セクションごとの明細は `detail_path` のファイルにある。二択の確認には件数で足りるので、明細は、利用者が内訳を求めたときだけ読む。選択肢は `options` のとおり、「再構築してから検索する」と「既存の ToC のまま検索する」である
- 「再構築してから検索する」: 呼び出し元（プロジェクト管理 AI）に `index-docs` の実行を求め、確定結果を受け取る。このスキルは `index-docs` を実行しない
  - `index-docs` に渡す対象の引数は、`--target-file {target_file}` だけである。`target_file` は、検査に使った ToC 識別キーと Index 対象指定を script が書いたファイルのパスで、返されたままの値を渡す
  - ToC 識別キーと Index 対象指定を、自分で引数へ書き写さない。`--key`・`--paths`・`--dirs`・`--exclude` を足さない（`--target-file` と併用すると拒否される）
  - その後、手順 1 の `prepare` を、`--task` と `--choice rebuild --target-file {target_file}` でやり直す。ToC 識別キーと対象指定の引数は付けない。再構築が別の対象で行われていたときは、終了コード 1 で検出される
- 「既存の ToC のまま検索する」: `prepare` の引数に `--choice existing` を足して、手順 1 をやり直す
- `--choice` には、利用者の確認の結果をそのまま渡す。選択を推測して決めない。利用者が選ばずに終えたときは、検索せずに終える
- 検索前検査をやり直した結果は、再び手順 2 で分ける

`invoke_query_worker`（再構築不要、または選択の後）

- 検索に使う ToC が固定され、文書が担当に分けられた。`search_id`・`workers`（担当の識別値の並び）・`toc_key`・`toc_version`（使用した版）・`freshness`・`freshness_notice` が返る。手順 3 へ進む

### 3. `query-worker` を起動する

カスタム Agent `doc-link:query-worker` を、`workers` の 1 件ごとに、Agent ツールで起動する。担当の数と割り当ては script が決めている。件数を数えず、分け直さない。`workers` が空のとき（検索する文書が無い）は、起動せず、手順 4 へ進む。

- `subagent_type` は `doc-link:query-worker` とする。`workers` のすべてを、同時に起動する（script が、同時に起動できる上限以内に分けてある）
- prompt には、担当の識別値（`workers` の 1 件）だけを書く。値は返されたまま書き、作り直さない。依頼の中身・指示・親の文脈を重ねない。依頼の中身は script が 1 件ずつ置き、`query-worker` が自分で読む
- 起動したすべての Agent の最終応答（background なら完了通知）を受け取るまで、結果に依存する処理へ進まない。完了を `ScheduleWakeup` で待たない。ターンを終えて完了通知を待つ
- Agent の最終応答の内容で、検索結果や成否を判断しない。成否は script が判定する
- Agent を起動できなかったなど、手順 4 の `collect` を呼ばずに終えるときは、作業ファイルを削除する

```bash
uv run --locked "${CLAUDE_SKILL_DIR}/scripts/query_docs.py" cleanup --project-root "${CLAUDE_PROJECT_DIR}" --search-id {search_id}
```

### 4. 結果を受け取る

完了を受け取った後に呼ぶ。

```bash
uv run --locked "${CLAUDE_SKILL_DIR}/scripts/query_docs.py" collect --project-root "${CLAUDE_PROJECT_DIR}" --search-id {search_id}
```

- 終了コードが 0 のときは、検査済みの結果が返る。手順 5 へ進む
- 終了コードが 3 のときは、検索が失敗している。標準出力の `errors` をそのまま呼び出し元へ返して終える。結果を補わない。自動で再試行しない
- それ以外のときは、標準出力の `errors` をそのまま呼び出し元へ返して終える

### 5. 結果を返す

呼び出し元へ、次を返す。

- 使った検索基盤（`backend`）と、切り替えの有無（`backend_switch`）
- 検索結果 `documents`（文書 ID `doc_link_id`・記録されたパス `recorded_path`・関連の強弱 `relevance`・関連理由 `reason`・`sections`）。`relevance` は、`yes`（関連する）か `maybe`（判断がつかないが、関連するかもしれない。取りこぼさないために含めた）である。読むときの優先度を、呼び出し元が決められるよう、そのまま返す。`maybe` を `yes` に読み替えない。doc-db を使ったときは、すべて `maybe` である
- 使用した ToC 識別キー（`toc_key`）と ToC の版（`toc_version`）
- 鮮度（`freshness`・`freshness_notice`）。パスの注意（`path_notice`）と、並びの注意（`order_notice`。`documents` の並びは関連度の順ではない）も添える。記録されたパスを現在の実体パスとして断定しない
- 「既存の ToC のまま検索する」を選んだときは、その版が現在の Index 対象リストを反映していない可能性を、結果全体に明示する
- 結果ファイルのパス（`detail_path`）。`warnings` があれば、そのまま添える。`detail_path` が `null` のときは、結果ファイルを書けていない。検索は成功しているので、結果はそのまま使える
- 結果の文書を読み、作業に使うのは呼び出し元である。このスキルは文書を読まず、編集しない

### 6. 結果ファイルの使い方（呼び出し元向け）

検索結果を自分の script へ渡すときは、標準出力の JSON を書き写さず、`detail_path` のファイルを渡す。`confirm_rebuild`・`rebuild_required` が返す `detail_path` は、変更の明細のファイルであり、検索結果ではない。

- 内容は、標準出力の JSON から `detail_path` を除いたものである。検索基盤によらず、次の項目を持つ
  - `documents`: 検索結果の全件（0 件なら空の配列）。`doc_link_id`・`recorded_path`・`relevance`・`reason`・`sections`（`section_id`・`heading` の配列）を持つ。意味は手順 5 と同じである。doc-db のときは `rank`（doc-db が返した順位）も持つ
  - `toc_key`・`toc_version`・`freshness`・`freshness_notice`・`path_notice`・`order_notice`・`backend`・`backend_switch`・`warnings`
- 呼び出しごとに別のファイルで、次の検索で置き換わらず、作業ファイルの削除でも消えない。使ったかどうかによらず、呼び出し元が削除する
