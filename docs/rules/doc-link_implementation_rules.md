---
doc_link_id: DLID-tq1tc0r4nnpn
---

# doc-link 実装ルール <!-- DLID-9qpga2gvjnmx -->

doc-link の実装に固有のルール。`plugin_` で始まる汎用の規範文書（実装ガイドライン・uv 利用ルール・Claude Code 作成ガイド・Claude Code リファレンス・script のエラー出力）と食い違う点は、本文書が優先する。汎用の規範文書は、プロジェクト固有の採否をプロジェクトの文書に委ねている。

## 優先する範囲 [MANDATORY] <!-- DLID-62m358p4cwbs -->

本文書が汎用の規範文書より優先するのは、次の項目だけである。ここに無い項目は、汎用の規範文書に従う。

| 汎用の規範文書の記述                                                 | doc-link の扱い            |
| -------------------------------------------------------------------- | -------------------------- |
| Python script は標準ライブラリのみを基本とし、利用者に依存を求めない | 下記「実行と依存」のとおり |
| 設定は JSON にするか自前で読む                                       | PyYAML を使う              |
| SKILL.md の呼び出し例が `python3`                                    | `uv run` で呼ぶ            |
| fork 型 SKILL は既定で避ける                                         | 書かない                   |
| テストの配置とコマンドを定めない                                     | 下記「テスト」のとおり     |

## 実行と依存 [MANDATORY] <!-- DLID-q71wr7vxtx6z -->

- Python script は `uv run` で実行し、依存は script ごとに PEP 723 のインラインメタデータで宣言する。利用者の環境に必要なのは uv だけである
- 外部依存は次の 2 つだけである。ほかの依存を足すときは、利用者の許諾を得る
  - PyYAML（標準ライブラリに YAML パーサーが無いため）
  - markdown-it-py（CommonMark 準拠の Markdown パーサーが標準ライブラリに無いため）
- 外部コマンドの呼び出しは Bash で行う

## 引数解析 [MANDATORY]<!-- dl-vh3tcc -->

- script の引数解析は、`scripts/script_args.py` の `ArgumentParser` で行う。`argparse.ArgumentParser` を直接使わない
- 理由は、`--key specs` のようにオプション名と値が空白でつながった引数を、原因と直し方を示して拒否するためである。素の `argparse` は「unrecognized arguments」としか言わず、原因が読み取れない
- 位置引数で値を受ける script は、値が `script_args.is_joined_option` に当たるとき、同じ原因を添えて拒否する
- 試験が、素の `argparse.ArgumentParser` の使用と、全入口 script の拒否を検査する（`tests/doc-link/scripts/test_script_args.py`）

## Node.js [MANDATORY] <!-- DLID-6ehnfvsjn4yq -->

- Node.js を使わない。Node.js で動くツール・パッケージに依存しない
- GitHub Actions のアクションは対象外とする

## SKILL の実行モデル [MANDATORY] <!-- DLID-nrwvj497nqt8 -->

- SKILL はすべて継承型で書く。`context: fork` / `agent` を書かない
- 隔離 context が要る処理は、カスタム Agent にする

## テスト [MANDATORY] <!-- DLID-avzfrasm4v19 -->

- `plugins/` 配下の `.py` には、テストを付ける
- テストは `tests/{plugin}/{skill}/` に置き、`test_{module}.py` と命名する
- プラグイン直下の `scripts/` に置く共通 script のテストは、`tests/{plugin}/scripts/` に置く
- 移行ステップ（`scripts/migrations/`）のテストは、`tests/{plugin}/scripts/migrations/` に置く
- `scripts` という名前のスキルは作らない
- テストは次のコマンドで実行する

```bash
uv run --python 3.15 --exclude-newer "3 days" --with markdown-it-py python -m unittest discover -s tests -p 'test_*.py'
```

## 移行 [MANDATORY]<!-- dl-cqvaq8 -->

- 保存の配置・書式を変える版（`.doc-link/` の配置、DLID の書式、文書へ書く表記など）は、同じ変更に移行ステップを足す
- 移行ステップは、`plugins/doc-link/scripts/migrations/` にモジュールとして置き、`registry.py` の `STEPS` に加える。入口は SKILL `migrate` だけである
- 移行ステップは、導入した版（`SINCE`）を持つ。要るかは、記録した版ではなく、プロジェクトの現物の状態で決める
- 利用者の文書を書き換えるステップは、試行（何も書かない）と適用を分け、適用は試行のトークンで守る
- 古い版の移行ステップは消さない。古い版のプロジェクトを、どの版からでも移せるようにする
