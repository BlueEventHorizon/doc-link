[English](../README.md) | 日本語

[![License](https://img.shields.io/badge/license-MIT-green.svg)](../LICENSE)

# doc-link

<img src="../docs/images/logo.png" alt="doc-link のロゴ。青い髪の女性が、青い糸で 2 枚の文書を結んでいる。右に、鎖の記号と doc-link の文字" width="640">

Claude Code 用プラグイン `doc-link` の配布リポジトリ。

doc-link は、プロジェクトの Markdown 文書の中から、タスクに関連する文書を意味で探して返す。キーワードの一致ではなく、AI が各文書の目的・概要・適用作業・キーワードを読み、タスクとの関連を判断する（セマンティック検索）。

この検索を支えるために、文書をパスではなく恒久的な文書 ID（DLID）で管理する。文書の移動・改名に影響されずに索引（ToC）を保ち、文書間の参照関係を機械的に把握して、変更された文書を参照している文書をプロジェクト管理 AI へ通知する。[DocAdvisor](https://github.com/BlueEventHorizon/DocAdvisor) を置き換えることを目的とする。

doc-link が作られた背景と、前提にしている考え方は [doc-link の概要](../docs/overview.md) にある。

## 特長

- タスクの記述から、関連する文書を意味で探せる。キーワードが一致しなくても見つかる
- 文書を移動・改名しても、DLID で同じ文書として追跡できる
- 文書やセクションを変えたとき、それを参照している文書を機械的に特定できる
- リンク切れ・ID の重複・索引の不整合を検出できる

![タスクに関連する文書を探す流れ。ToC が最新かを検査し、AI が ToC を読んで意味で関連を判断し、関連理由と該当セクションを添えて返す](../docs/images/semantic-search.svg)

これらは、文書と見出しに付ける DLID を土台にしている。

![DLID とは。文書の frontmatter に文書 ID、見出し行の末尾にセクション ID として付ける、恒久的な識別子](../docs/images/what-is-dlid.svg)

![文書を移動・改名したときの違い。パスで管理するとリンク切れになり、DLID で管理すると同じ文書として追跡できる](../docs/images/move-rename.svg)

![文書を変更したときの流れ。参照している文書を機械的に特定し、プロジェクト管理 AI へ通知し、修正が必要かを判断する](../docs/images/change-impact.svg)

## インストール

Claude Code のセッションで、このリポジトリを marketplace として登録してから、プラグインを入れる。

```text
/plugin marketplace add BlueEventHorizon/doc-link
/plugin install doc-link@doc-link
/reload-plugins
```

Claude Code v2.1.275 以降では、次の 1 行でもよい（新しい marketplace の追加は確認を経てから行われる）。

```text
/plugin install doc-link --marketplace BlueEventHorizon/doc-link
```

### インストールの範囲

| 範囲    | 有効になる場所                 | 保存先                        | git で共有されるか |
| ------- | ------------------------------ | ----------------------------- | ------------------ |
| user    | 自分の、すべてのプロジェクト   | `~/.claude/settings.json`     | されない           |
| project | このリポジトリの共同作業者全員 | `.claude/settings.json`       | 有効化の設定だけ   |
| local   | 自分の、このリポジトリだけ     | `.claude/settings.local.json` | されない           |

- セッションで `/plugin install` を実行すると、`/plugin` の画面でプラグインの詳細が開き、範囲（User / Project / Local）を選べる
- シェルの `claude plugin install` は、`--scope` を付けなければ user の範囲に入れる（すべてのプロジェクトで使える）

```bash
claude plugin install doc-link@doc-link --scope project   # user | project | local
```

- project の範囲は、git で追跡する `.claude/settings.json` に有効化の設定を書く。共有されるのは有効化の設定だけなので、共同作業者はそれぞれ一度 `claude plugin install doc-link@doc-link --scope project` を実行する

### Codex CLI など、marketplace を使わない導入

Codex CLI 向けや、marketplace を使わずにプロジェクトへ複製して導入する仕組みは、`/meta:generate-plugin-installer` で生成する。

## 動作に必要なもの

- [uv](https://docs.astral.sh/uv/)。SKILL が呼ぶ script は `uv run` で実行され、Python（3.15 以上）と依存（markdown-it-py）は uv が用意する

- 任意: doc-db（doc-db-mcp-server）と OpenAI の鍵。あると、文書の検索を doc-db で行い、AI による文書情報の生成を省く（下の「検索基盤」）

## 使い方

SKILL は `/doc-link:<名前>` で呼ぶ。対象の文書は、ToC を分ける単位の名前（`--key`）と、対象の指定（`--dirs` か `--paths`）で渡す。

```text
/doc-link:index-docs --key specs --dirs docs/specs/
```

ToC を作ったときの `--key` と対象の指定は、その ToC を使う SKILL（`query-docs`、`check-toc`、`check-impact` など）にも同じものを渡す。書き込む・構築する SKILL（`embed-dlid`・`index-dlid`・`index-docs`）では `--key` と対象（`--paths` か `--dirs`）は必須で、プロジェクト全体は `--dirs .` と明示する。読み取りだけの検査（`check-dlid`・`check-links`・`check-toc`・`check-dlid-index`・`check-impact`・`find-referrers`）は、`--key` だけでも動き、そのキーの記録された文書スコープを使う（記録が無いときは、文書を読まずに失敗する）。それ以外の対象の無い実行は、文書を読み書きせずに拒否される（`issue-dlid` だけは例外。後述）。`embed-dlid`・`index-dlid`・`index-docs` が成功すると、そのときの `--key` と対象が「文書スコープ」として `.doc-link/scopes/` に記録される。doc-link は、記録された文書スコープの文書を、ID の衝突とリンク先の確認のために読むだけで、書き込まない。書き込むのは、指定した対象だけである。

### 文書を管理する

| SKILL              | 役割                                                                                                                                 |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------ |
| `check-dlid`       | 文書 ID・セクション ID が無い箇所と、重複を検査する（文書を書き換えない）                                                            |
| `embed-dlid`       | 文書の frontmatter と見出し行の末尾へ DLID を付与する                                                                                |
| `index-dlid`       | DLID 索引（パス・内容ハッシュ・セクション・参照）を、ToC なしで構築・更新する                                                        |
| `check-dlid-index` | DLID 索引が現物の文書に対して最新かを検査する（文書を書き換えない）                                                                  |
| `index-docs`       | ToC を構築・再構築する                                                                                                               |
| `check-toc`        | ToC が現物の文書に対して最新かを検査する（文書を書き換えない）                                                                       |
| `query-docs`       | タスクに関連する文書を、意味で探す。検索の前に、ToC が最新かを検査する                                                               |
| `resolve-dlid`     | DLID から、文書の現在のパスと内容ハッシュを得る（何も書き込まない）                                                                  |
| `issue-dlid`       | 新しい DLID を、文書にも管理状態にも書き込まずに発行して返す。文書を書くときに、見出しへ DLID を付けるのに使う（書くのは呼び出し元） |

### 参照を管理する

| SKILL            | 役割                                                                                                                                         |
| ---------------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| `check-links`    | title に DLID を持つ参照を検査し、移動した文書には移動先を、DLID の無いリンクには title に書く値を示す（文書を書き換えない）                 |
| `check-impact`   | 変更された文書を参照している文書を返す。参照元の title に記録した内容ハッシュと、現在のハッシュを比べる                                      |
| `find-referrers` | 渡した DLID を参照している箇所（パス・行・その行を含む節の DLID）を、DLID ごとに返す。全件は作業ファイル（JSON）に書く（文書を書き換えない） |

`find-referrers` が数えるのは、リファレンスリンクの定義の title の DLID が、渡した DLID であるリンクの位置である（ラベルは問わない。`[表示][ラベル]`・`[ラベル][]`・`[ラベル]` のどれも数える）。定義の行、見出し行の末尾の DLID、frontmatter、インラインリンク、コードの中、リンクでない DLID の記載は数えない。照合は完全一致で、参照をたどらない。ToC と管理状態は読まず、対象の文書の現物だけを読む。要件の節と設計の節の対応を組み立て、参照されていない節を調べるのに使う（漏れの判定は呼び出し元が行う）。

### 設定する

| SKILL            | 役割                                                                                                                                                     |
| ---------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `config-backend` | 検索基盤の強制スイッチと、新規に発行する DLID の形式の設定を、設定ファイルの書式を知らずに表示する・書く。書くのは設定ファイルだけで、文書は書き換えない |

### DLID の形式

- 新規に発行する DLID は、既定で短い形式（`dl-` ＋ 小文字 6 文字。例: `dl-7k3m2x`）である。長い形式（`DLID-` ＋ 小文字 12 文字）に変えるには、`config-backend` に `--dlid-format long` を渡す。設定は、`.doc-link/config.json` の `dlid_format`（`"short"` か `"long"`。既定は `"short"`）に書かれる
- 2 つの形式は、同じ文書の中でも混在できる。付与済みの DLID は、形式にかかわらず書き換えない
- セクション ID は見出しと同じ行の末尾で `## 設計方針 <!-- dl-7k3m2x -->` のように書く。旧形式の平文の ID も読み取れるが、自動変換はしない。共有プロジェクトでコメント形式を書く前に、文書を読み取る側の doc-link をすべて更新する。既存の ID を変換する場合は[一度限りの移行ツール](../tools/migrations/README.md)を使う
- 新しい DLID は、対象に指定した文書、記録された文書スコープの文書に書かれた DLID と、同じ実行で発行した DLID と照合し、一致したら引き直す。これらの外の文書は読まない。`issue-dlid` は対象の指定が要らず、記録されたすべての文書スコープ（`--key` を渡せばそのキーの文書スコープだけ）と照合する。文書スコープが 1 つも記録されていないときは、案内を返して失敗する（先に `embed-dlid` か `index-docs` を実行する）
- 文書を書く時点で DLID を付けたいときは、`issue-dlid` で値を受け取り、frontmatter の `doc_link_id` か見出し行の末尾に書く。1 つの値は 1 か所にだけ書く。書いた DLID は、`embed-dlid` が付けたものと同じに扱われる。発行した値は記録しないので、書くまでの間に別のブランチなどで同じ値が出たときは、`check-dlid` と `embed-dlid` が重複として検出する
- 古い版の doc-link は、短い形式を DLID として認識せず、`dlid_format` を含む設定ファイルを受理しない。短い形式を発行する前に、そのプロジェクトを使うすべての利用者が doc-link を更新しておく

### 基本の流れ

1. `index-docs` で、ToC を作る・更新する。その前に、`check-dlid` で DLID の無い文書を検出して `embed-dlid` で付与し（確認は要らない）、`check-links` でリンクを検査する。リンクの書き直しは、利用者に一覧を示して確認し、承認された分だけ行う（確認できない文脈では、書き直さず、一覧を報告する）
2. `query-docs` で、作業に必要な文書を探す。ToC が古いときは、再構築するかを利用者に確認する
3. 文書を変えたあとは、1 を行ってから、`check-impact` で、影響を受ける参照元を確かめる。参照元ごとに、変更箇所と参照元の記述を読み、確かめた参照の title の記録だけを書き換える（DLID 索引が古いと、`check-impact` は影響の一覧を返さず、`check-dlid-index` と同じ検査結果を返す）

### 検索基盤（doc-db と ToC）

ToC の構築と文書の検索の裏側（検索基盤）は、doc-db と ToC で切り替わる。

- 既定は、doc-db が動作するなら doc-db である。doc-db を使うとき、AI による文書情報の生成は行わず、文書の一覧を doc-db へ同期して検索する。検索結果は上位の結果に限られ、関連の強弱はすべて `maybe` になる。doc-db に接続できないときは、起動してよいかを利用者に聞き、許可されたときだけ doc-link が起動して接続する（停止・常駐の設定はしない）。起動に失敗したときは、起動できなかったことと起動の command を示し、「起動してやり直す」か「今回は ToC で続ける」かを選んでもらう
- doc-db が未導入のときは、何も聞かず、何も知らせずに ToC を使う（ToC が無ければ、その場で作る）。起動の許可で「今回は ToC で続ける」を選んだときは、その実行だけ ToC で続け、AI が知らせる。次の実行は、再び doc-db を先に試す
- doc-db で検索するときは、常にリランクを要求する。リランクに失敗して並べ替え前の結果が返った場合は、検索失敗を報告し、その結果を返さない
- doc-db が導入済みで、同期・検索が失敗したとき（OpenAI の呼び出しの失敗、応答が得られない）は、自動で ToC へ切り替えない。応答が得られない失敗は、1 回だけ再試行する。それでも失敗したときは、止まって失敗を報告し、「今回は ToC で続ける」か「原因を直して、もう一度 doc-db で試す」かを選んでもらう。待ち時間（600 秒）を待っても応答が無いときは、doc-db の不具合の可能性が高いことを知らせる
- doc-db が失敗したときの報告には、doc-db が返したエラーの文（例: `推論 API が HTTP 401 を返しました`）を、そのまま含める。doc-link は、その文に原因の推測を書き足さない。その文に API キーを含めないのは、doc-db の責任である
- ToC を使い続けるには、`config-backend` で `toc` を設定する（`config-backend` に `--backend toc` を渡す）。設定は、プロジェクトルートの `.doc-link/config.json` に `{"backend": "toc"}` として書かれる。値は `"auto"`（既定）か `"toc"` である。引数なしの `config-backend` は、現行設定を表示するだけで、何も書かない。ファイルが無ければ `"auto"` で、不正な値は、構築・検索を行わず、原因を返す。呼び出しごとの指定はない。doc-link が読み書きするのは、`--paths`・`--dirs` で指定したファイル・ディレクトリから `--exclude` と固定の除外を引いた範囲だけである。記録された文書スコープは、読み取り専用で、同じ除外を適用して展開する。シンボリックリンクは既定で対象にせず、`config-backend` に `--symlinks follow` を渡すとたどる（`.doc-link/config.json` の `symlinks`。`"skip"` か `"follow"`）。除外はリンクのパスと実体のパスの両方に適用する
- doc-link の処理（構築・検索）は、設定を書かない。設定を書くのは、`config-backend` を呼んだときだけである。設定ファイルは git で追跡でき、そのプロジェクトを使うすべての利用者に作用する
- **doc-db は、サンドボックスの外で起動し、常駐させておく。** サンドボックスの下の Claude Code から使うと、doc-db の OpenAI への通信が失敗し（通信の代理による TLS の書き換えなど）、失敗が報告される（ToC で続けるかを選ぶ）。doc-link は、サンドボックスを調べず、サンドボックスの設定を変えない

### 書き込む範囲

doc-link が利用者の文書へ書き込むのは DLID だけである（frontmatter の `doc_link_id` と、見出し行の末尾）。利用者の文書へ書き込む SKILL は `embed-dlid` だけである（`index-docs` は、ToC と管理状態を doc-link の保存先へ書く。`config-backend` は、設定ファイル `.doc-link/config.json` だけを書く。`issue-dlid` は何も書かず、返した DLID は呼び出し元が書く。検査の SKILL と `find-referrers` は、結果の明細を作業ファイル `.temp/doc-link/` だけに書く）。リンクや title は、利用者かプロジェクト管理 AI が書く。

## ライセンス

[MIT](../LICENSE)
