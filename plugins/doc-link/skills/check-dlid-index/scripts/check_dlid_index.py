# /// script
# requires-python = ">=3.15"
# dependencies = [
#     "markdown-it-py>=4.2.0",
# ]
#
# [tool.uv]
# exclude-newer = "3 days"
# ///
"""[DLID 索引]の鮮度を検査する（check-dlid-index の入口 script）。

[Index 対象文書]と管理状態（`.doc-link/`）へは書き込まない。[DLID 索引]・対象文書を読むだけで、[ToC]を読まない。
書くのは、結果の明細の作業ファイル（`.temp/doc-link/check-dlid-index/`）だけである。[DLID 索引]と現物を照合して、
未構築・更新不要・更新必要・判定不能を区別し、更新が必要なときは変更の件数を返す。照合は共通モジュール
`dlid_index_check` が行う。対象は `index-dlid` と同じ `--key` と[Index 対象指定]（`--paths`・`--dirs`・`--exclude`
など）で決め、引数の検証と展開は共通モジュール `target_spec` を使う。

## 呼び出し方

`check_dlid_index.py [--project-root DIR] <対象指定の引数>`。`--project-root` の既定は現在のディレクトリで、
対象指定のパスはここからの相対パスである。

## 標準出力

終了コード 0 のとき結果の JSON、1 のときエラーの JSON（`errors` は自然文の配列）を返す。標準出力は件数までで、
文書・セクションごとの明細は明細ファイルへ書く（要件 D-061）。

- `status`: `not_built`（未構築）・`up_to_date`（更新不要）・`update_needed`（更新必要）のいずれか
- `key`・`target_spec`: 検査した対象
- `counts`: 変更種別ごとの文書の件数（`new`・`path_changed`・`content_changed`・`references_changed`）、変更の
  あるセクションの件数（`sections`）、ID 未付与・ID 重複で[確定 Index 対象リスト]に入れなかった文書の件数
  （`missing_id`・`duplicate_id`）
- `problems`・`warnings`: 対象指定の展開が報告した、存在しない・Markdown でない指定など
- `detail_path`: 明細ファイルの絶対パス。変更が 0 件でも書く

## 明細ファイル

`.temp/doc-link/check-dlid-index/detail-<符号化したキー>.json`。同じキーの次の実行が置き換える。

- `documents`: 変更のある文書。`kinds`（`new`・`path_changed`・`content_changed`・`references_changed`）、変更前後の
  パス・ハッシュ（`old_hash` が[索引済みハッシュ]、`new_hash` が[現在ハッシュ]）・参照
- `sections`: セクションごとの変更
- `excluded`: ID 未付与・ID 重複で[確定 Index 対象リスト]に入れなかった文書

## 仕様の解釈

- 未構築・更新不要・更新必要は、検査として完了しているので、終了コードは 0 である
- 判定不能（記録・対象文書を読めない、など）は、検査を完了できていないので、0 を返さない。判定できなかった対象と原因を
  `errors` に書いて 1 を返す。更新不要・更新必要のどちらにも読み替えない
- 明細ファイルを書けないときは、件数だけを返さず、1 を返す

## 終了コード

| code | 意味                                                                   |
| ---- | ---------------------------------------------------------------------- |
| 0    | 検査が完了した（未構築・更新不要・更新必要のいずれか）                 |
| 1    | 区別のないエラー（対象指定の拒否、判定不能、明細ファイルを書けない）   |
| 2    | 引数を受理できない（`argparse`）                                       |
"""

import argparse
import os
import sys
from pathlib import Path

# 共通モジュールは、プラグイン直下の scripts/（このファイルの 3 つ上の scripts/）にある。
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import detail_file  # noqa: E402
import dlid_index_check  # noqa: E402
import script_args  # noqa: E402
import script_output  # noqa: E402
import scope_registry  # noqa: E402
import target_spec  # noqa: E402

SKILL = "check-dlid-index"


def build_parser() -> argparse.ArgumentParser:
    parser = script_args.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", default=os.getcwd())
    target_spec.add_target_arguments(parser)
    return parser


def execute(args: argparse.Namespace) -> int:
    root = Path(os.path.abspath(args.project_root))
    try:
        spec = scope_registry.parse_namespace(args, root, allow_all_scopes=True)
    except target_spec.TargetSpecError as exc:
        return script_output.emit_error(exc.errors)

    result = dlid_index_check.check_dlid_index(root, spec)
    if result.status == dlid_index_check.STATUS_UNDETERMINABLE:
        return script_output.emit_error(
            ["[DLID 索引]の鮮度を判定できない"]
            + [cause.describe() for cause in result.causes]
        )
    return detail_file.emit_with_detail(
        root, SKILL, result.key, result.to_summary(), result.to_detail()
    )


def main(argv: list[str] | None = None) -> int:
    return execute(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
