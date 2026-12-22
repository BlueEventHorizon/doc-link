# /// script
# requires-python = ">=3.15"
# dependencies = [
#     "markdown-it-py>=4.2.0",
# ]
#
# [tool.uv]
# exclude-newer = "3 days"
# ///
"""[ToC]の鮮度を検査する（check-toc の入口 script）。

[Index 対象文書]と管理状態（`.doc-link/`）へは書き込まない。[確定 ToC]・[文書情報]・対象文書を読むだけである。
書くのは、結果の明細の作業ファイル（`.temp/doc-link/check-toc/`）だけである。[確定 ToC]と現物を照合して、未構築・
再構築不要・再構築必要・判定不能を区別し、再構築が必要なときは変更の件数と再構築の規模の件数を返す。照合は共通モジュール
`toc_check`（`query-docs` の検索前検査と同じもの）が行う。対象は `index-docs` と同じ `--key` と[Index 対象指定]
（`--paths`・`--dirs`・`--exclude` など）で決め、引数の検証と展開は共通モジュール `target_spec` を使う。
[ToC]は対象指定を持たない。`--key` だけを渡したときは、キーの記録された[文書スコープ]が対象範囲になる。記録があるキーに
対象指定を併せて渡したときは、記録と同じ指定なら記録を使い、違う指定は拒否する（記録は書き換えない）。記録が無いキーでは、
渡した指定を使う。

## 呼び出し方

`check_toc.py [--project-root DIR] <対象指定の引数>`。`--project-root` の既定は現在のディレクトリで、
対象指定のパスはここからの相対パスである。

`--key` も対象指定も渡さないときは、[確定 ToC]を持つキーだけを、キーごとに検査して並べる（各キーは記録された
[文書スコープ]で検査する）。標準出力は `status`（全体。1 つでも `rebuild_needed` があれば `rebuild_needed`、[確定 ToC]が
1 つも無ければ `not_built`）、`toc_keys`、`keys_without_toc`（[文書スコープ]だけを記録したキー。検査しない）、`results`
（キーごとの、下の項目と同じ要約。`detail_path` を含む）を返す。判定できないキーが 1 つでもあれば、1 を返す。

## 標準出力

終了コード 0 のとき結果の JSON、1 のときエラーの JSON（`errors` は自然文の配列）を返す。標準出力は件数までで、
文書・セクションごとの明細は明細ファイルへ書く（要件 D-061。文書を大量に移動・変更しても、標準出力の大きさが
変わらないようにするため）。

- `status`: `not_built`（未構築）・`up_to_date`（再構築不要）・`rebuild_needed`（再構築必要）のいずれか
- `counts`: 変更種別ごとの文書の件数（`new`・`departed`・`path_changed`・`content_changed`・`references_changed`）、
  変更のあるセクションの件数（`sections`）、ID 未付与・ID 重複で[確定 Index 対象リスト]に入れなかった文書の件数
  （`missing_id`・`duplicate_id`）、そのうち[確定 ToC]に入っている文書の件数（`excluded_in_toc`。再構築すると
  [確定 ToC]から除かれる）。未構築のときは `null`
- `target_spec_source`・`target_spec`: 検査に使った対象指定と、その由来（`given`: 渡した指定（記録と同じ、または記録が無いキーの指定）、`recorded`: 記録された[文書スコープ]）
- `scale`: `rebuild_needed` のときの再構築の規模（`new`・`departed`・`path_changed`・`content_changed`・`missing_id`・
  `duplicate_id`・`ai_generation`）。それ以外は `null`
- `problems`・`warnings`: 対象指定の展開が報告した、存在しない・Markdown でない指定など
- `detail_path`: 明細ファイルの絶対パス。検出が 0 件でも書く

## 明細ファイル

`.temp/doc-link/check-toc/detail-<符号化した[ToC 識別キー]>.json`。同じ[ToC 識別キー]の次の実行が置き換える。

- `documents`: 変更のある文書。`kinds`（`new`・`departed`・`path_changed`・`content_changed`・`references_changed`）、
  変更前後のパス・ハッシュ（`old_hash` が[反映済みハッシュ]、`new_hash` が[現在ハッシュ]）・参照
- `sections`: セクションごとの変更
- `excluded`・`excluded_in_toc`: ID 未付与・ID 重複で[確定 Index 対象リスト]に入れなかった文書と、そのうち[確定 ToC]に
  入っている文書

## 仕様の解釈

- 未構築・再構築不要・再構築必要は、検査として完了しているので、終了コードは 0 である
- 判定不能（[確定 ToC]・[文書情報]・対象文書を読めない、文書スコープが未記録・解釈できない、など）は、検査を完了できて
  いないので、0 を返さない。判定できなかった対象と原因を `errors` に書いて 1 を返す。再構築不要・再構築必要のどちらにも
  読み替えない
- 明細ファイルを書けないときは、件数だけを返さず、1 を返す（呼び出し元が、読めない明細のパスを受け取らないため）

## 終了コード

| code | 意味                                                                                                         |
| ---- | ------------------------------------------------------------------------------------------------------------ |
| 0    | 検査が完了した（未構築・再構築不要・再構築必要のいずれか）                                                   |
| 1    | 区別のないエラー（対象指定の拒否、判定不能、明細ファイルを書けない）                                         |
| 2    | 引数を受理できない（`argparse`）                                                                             |
"""

import argparse
import os
import sys
from pathlib import Path

# 共通モジュールは、プラグイン直下の scripts/（このファイルの 3 つ上の scripts/）にある。
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import detail_file  # noqa: E402
import script_args  # noqa: E402
import script_output  # noqa: E402
import scope_registry  # noqa: E402
import state_store  # noqa: E402
import target_spec  # noqa: E402
import toc_check  # noqa: E402

SKILL = "check-toc"


def build_parser() -> argparse.ArgumentParser:
    parser = script_args.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", default=os.getcwd())
    target_spec.add_target_arguments(parser)
    return parser


def _execute_every_toc(root: Path) -> int:
    """`--key` も対象指定も無いとき、[確定 ToC]を持つキーだけを、キーごとに検査して並べる。

    各キーは、記録された[文書スコープ]で検査する（`--key` だけの実行と同じ）。[確定 ToC]を持たないキー
    （[文書スコープ]だけを記録したキー）は検査しないが、`keys_without_toc` に名前を示して、黙って落とさない。
    判定できないキーが 1 つでもあれば、判定できたキーの結果を返さず、1 を返す（再構築不要に読み替えない）。
    """
    try:
        toc_keys = state_store.list_toc_keys(root)
        scope_keys = state_store.list_scope_keys(root)
    except state_store.StateStoreError as exc:
        return script_output.emit_error([f"[ToC]のキーの一覧を読めない: {exc}"])

    results: list[dict] = []
    failures: list[str] = []
    for key in toc_keys:
        check = toc_check.check_toc(
            root, key, None, spec_source=toc_check.SPEC_SOURCE_RECORDED
        )
        if check.status == toc_check.STATUS_UNDETERMINABLE:
            failures.extend(f"{key}: {cause.describe()}" for cause in check.causes)
            continue
        try:
            path = detail_file.write_detail(root, SKILL, key, check.to_detail())
        except state_store.StateStoreError as exc:
            return script_output.emit_error([f"明細ファイルを書けない: {exc}"])
        results.append({**check.to_summary(), detail_file.DETAIL_PATH_FIELD: path})
    if failures:
        return script_output.emit_error(
            [
                "[ToC]の鮮度を判定できないキーがある（ほかのキーは `--key` で個別に検査できる）",
                *failures,
            ]
        )

    if not results:
        status = toc_check.STATUS_NOT_BUILT
    elif any(item["status"] == toc_check.STATUS_REBUILD_NEEDED for item in results):
        status = toc_check.STATUS_REBUILD_NEEDED
    else:
        status = toc_check.STATUS_UP_TO_DATE
    return script_output.emit_result(
        {
            "status": status,
            "toc_keys": toc_keys,
            "keys_without_toc": sorted(set(scope_keys) - set(toc_keys)),
            "results": results,
        }
    )


def execute(args: argparse.Namespace) -> int:
    root = Path(os.path.abspath(args.project_root))
    if scope_registry.is_keyless(args):
        return _execute_every_toc(root)
    try:
        spec = scope_registry.parse_namespace(args, root)
    except target_spec.TargetSpecError as exc:
        return script_output.emit_error(exc.errors)

    source = (
        toc_check.SPEC_SOURCE_RECORDED
        if scope_registry.is_key_only(args)
        else toc_check.SPEC_SOURCE_GIVEN
    )
    result = toc_check.check_toc(root, spec.key, spec, spec_source=source)
    if result.status == toc_check.STATUS_UNDETERMINABLE:
        return script_output.emit_error(
            ["[ToC]の鮮度を判定できない"]
            + [cause.describe() for cause in result.causes]
        )
    return detail_file.emit_with_detail(
        root, SKILL, result.toc_key, result.to_summary(), result.to_detail()
    )


def main(argv: list[str] | None = None) -> int:
    return execute(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
