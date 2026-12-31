---
name: resolve-dlid
description: DLID（文書 ID・セクション ID）の並びから、管理状態に記録されたパスの文書を確かめて現在のパスを得る。解決済みにはパスと内容ハッシュ（セクションは見出しとアンカー）を返し、記録されたパスに無い・記録が無いものはそのとおり返す。結果の全件は、呼び出しごとに別の作業ファイル（JSON）にも書く。文書にも管理状態にも書き込まない。呼び出し元のスキルやプロジェクト管理 AI が、文書を DLID で記録しておき、読む時点で現在のパスを得るとき、また参照を書くときに参照先のパスと内容ハッシュを得るときに使う。
argument-hint: "<DLID>..."
---

# resolve-dlid

このスキルは DLID の解決のみを行う。親が依頼している他の作業を引き継いではならない。自身を Skill ツールで呼ばない。

文書と管理状態には何も書き込まない。書くのは、結果ファイル（`.temp/doc-link/resolve-dlid/`）だけである。記録されたパスの外は探索しない。

## 引数

- DLID の並びだけを受け取る。ToC 識別キーは受け取らない
- 受け取った DLID を、解釈せずにそのまま script へ渡す。DLID として認識できない値は script が拒否する
- 親の文脈（作業の指示・差分・文書の本文など）を引数へ足さない

## 手順

### 1. 解決する

```bash
uv run --locked "${CLAUDE_SKILL_DIR}/scripts/resolve_dlid.py" --project-root "${CLAUDE_PROJECT_DIR}" {受け取った DLID の並び}
```

- 終了コードが 0 のときは、標準出力の JSON を読み、手順 2 へ進む。記録されたパスに無い DLID や記録の無い DLID があっても終了コードは 0 である
- 終了コードが 0 以外のときは、標準出力の `errors` をそのまま利用者へ報告して終える。管理状態を読めないときは、失敗とその原因（`kind` と対象）である。「記録が無い」と取り違えて報告しない

### 2. 結果を報告する

標準出力の `results` から、DLID ごとに次のいずれかを報告する。

- 解決済み（`status` が `resolved`）: `path`（記録されたパスで、現物の DLID と一致したもの）と、内容ハッシュ。セクション（`kind` が `section`）には `heading` と `anchor` を添える
  - `content_hash_state` が `recorded` のときは `content_hash` を報告する
  - `unavailable`（得られない）のときは、内容ハッシュを報告せず、その旨を報告する
- 記録されたパスに無い（`not_at_recorded_path`）: `recorded_paths` を添えて報告する。これは現在の実体パスではない。確かめられなかったので、別の場所を探さない
- 記録が無い（`no_record`）: 記録が無いと報告する

あわせて、結果ファイルのパス（`detail_path`）を返す。`warnings` があれば、そのまま添える。`detail_path` が `null` のときは、結果ファイルを書けていない。解決は成功しているので、上の結果はそのまま使える。

### 3. 結果ファイルの使い方（呼び出し元向け）

結果を自分の script へ渡すときは、標準出力の JSON を書き写さず、`detail_path` のファイルを渡す。

- 内容は、標準出力の JSON から `detail_path` を除いたものである。`results`（渡した順。重複は 1 件）と `warnings` を持つ
- `results` の各要素は、`dlid`・`kind`（`document`・`section`。記録が無ければ `null`）・`status` を持つ
  - `resolved` のとき: `path`・`content_hash`（得られなければ `null`）・`content_hash_state`。`kind` が `section` なら `heading`（見出しの文字列。行末の DLID を含む）・`anchor` も持つ
  - `not_at_recorded_path` のとき: `recorded_paths`（記録されたパスの配列）
- 呼び出しごとに別のファイルで、次の実行で置き換わらない。使ったかどうかによらず、呼び出し元が削除する

## 参照を書くときの手順（プロジェクト管理 AI 向け）

プロジェクト管理 AI が参照を書くときは、次の順で行う。

1. 参照先を含む ToC 識別キーで `check-dlid-index` を実行する。古ければ `index-dlid`（ToC も更新するなら `index-docs`）を実行する
2. `resolve-dlid` で、参照先の DLID のパスと内容ハッシュを得る
3. リファレンスリンクの定義の title に、`"<内容ハッシュ> <DLID>"` を書く
4. 参照の行を足したときは、参照元の本文が変わるので、`index-dlid`（ToC も更新するなら `index-docs`）を実行する
5. title の内容ハッシュだけを書き換えたときは、参照元の内容ハッシュが変わらないので、`index-dlid`・`index-docs` は要らない

書くのはプロジェクト管理 AI であり、`resolve-dlid` ではない。手順 1〜3 の代わりに、title の無いリンク定義を書いて `update-links` を起動してもよい。書く値が 1 つに決まれば、`update-links` が title を書く。
