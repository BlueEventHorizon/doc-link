# /// script
# requires-python = ">=3.15"
# dependencies = [
#     "markdown-it-py>=4.2.0",
# ]
#
# [tool.uv]
# exclude-newer = "3 days"
# ///
"""[DLID 索引]を構築する（index-dlid の入口 script）。

対象の文書（[Index 対象文書]）は書き換えない。DLID を発行・書き込みしない（それは `embed-dlid` の責務である）。
[ToC]を読まない・書かない。書くのは、管理状態（`.doc-link/` の[DLID 索引]の記録と[文書スコープ]）と、結果の明細の
作業ファイル（`.temp/doc-link/index-dlid/`）だけである。AI を使わず、script だけで 1 回で完了する。

対象は `embed-dlid`・`index-docs` と同じ `--key` と[Index 対象指定]（`--paths`・`--dirs`・`--exclude` など）で決め、
引数の検証と展開は共通モジュール `target_spec` を使う。構築は共通モジュール `dlid_index.build` が行う: 対象を
[DLID 索引]と照合し、参照を検査し、記録（パス・[索引済みハッシュ]・セクション・参照・最終検査状態）を公開して、
最後に`--key` と対象指定を[文書スコープ]として記録する。ID 未付与・ID 重複の文書は記録に入れず、報告する。

## 呼び出し方

`index_dlid.py [--project-root DIR] <対象指定の引数>`。`--project-root` の既定は現在のディレクトリで、
対象指定のパスはここからの相対パスである。

## 標準出力

終了コード 0 のとき結果の JSON を返す。標準出力は件数までで、文書・セクションごとの明細と、参照の検査の全件は
明細ファイルへ書く（要件 D-061）。

- `key`・`published`（記録を書き換えたとき真。前回と同じ内容なら偽）
- `change_summary`: 構築前の[DLID 索引]との差の件数（`index-docs` の `change_summary` と同じ形。`departed` は常に 0）
- `reference_check`: `summary`（一致（`match`）と、[正式な参照]の種別ごとの件数。一致以外があれば、参照に検出事項がある）と、
  明細ファイルの `unverified_links`・`duplicate_definitions`・`unsearched_documents`・`unreadable_scopes` の件数
- `excluded_counts`: ID 未付与（`missing`）・ID 重複（`duplicate`）で記録に入れなかった文書の件数
- `problems`・`warnings`: 対象指定の展開が報告した、存在しない・Markdown でない指定など。`warnings` は、参照の検査
  （`check-links`）と同じ警告と、同じキーの[文書スコープ]を違う指定で置き換えたときの警告を持つ
- `scope_changed`: 同じキーの[文書スコープ]を違う指定で置き換えたときの `{"before": …, "after": …}`。初回の記録と、同じ内容の記録は `null`（要件 AC-065）
- `detail_path`: 明細ファイルの絶対パス

## 明細ファイル

`.temp/doc-link/index-dlid/detail-<符号化したキー>.json`。同じキーの次の実行が置き換える。

- `change_set`: 変更集合（除外した文書の一覧 `excluded` を含む）
- `reference_findings`: [正式な参照]の検出事項の全件。1 件の項目は、参照の検査（`check-links`）の `findings` と同じである
- `unverified_links`・`duplicate_definitions`・`unsearched_documents`・`unreadable_scopes`: 参照の検査の明細ファイルの、
  同じ名前の項目と同じ

## 終了コード

| code | 意味                                                                                                       |
| ---- | ---------------------------------------------------------------------------------------------------------- |
| 0    | 構築が完了した                                                                                             |
| 1    | 区別のないエラー（対象指定の拒否、対象を展開できない）                                                     |
| 2    | 引数を受理できない（`argparse`）                                                                           |
| 3    | 構築が失敗した。`stage`・`problems` を返す。確定済みの記録は戻らない。再実行すると、残りを書いて収束する   |
"""

import argparse
import os
import sys
from pathlib import Path

# 共通モジュールは、プラグイン直下の scripts/（このファイルの 3 つ上の scripts/）にある。
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import change_set  # noqa: E402
import detail_file  # noqa: E402
import dlid_index  # noqa: E402
import script_args  # noqa: E402
import script_output  # noqa: E402
import scope_registry  # noqa: E402
import target_spec  # noqa: E402

SKILL = "index-dlid"

EXIT_BUILD_FAILED = 3

STAGE_SCOPE = "target_scope"
STAGE_DETAIL = "result_detail"


def build_parser() -> argparse.ArgumentParser:
    parser = script_args.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", default=os.getcwd())
    target_spec.add_target_arguments(parser)
    return parser


def _failed(stage: str, problems) -> int:
    errors = [
        f"{stage}: {problem.doc_link_id or problem.path or '-'}: "
        f"{problem.field + ': ' if problem.field else ''}{problem.cause}"
        for problem in problems
    ]
    script_output.emit_result(
        {
            "errors": errors,
            "stage": stage,
            "problems": [problem.to_dict() for problem in problems],
        }
    )
    return EXIT_BUILD_FAILED


def execute(args: argparse.Namespace) -> int:
    root = Path(os.path.abspath(args.project_root))
    try:
        spec = scope_registry.parse_writer_namespace(args, root)
    except target_spec.TargetSpecError as exc:
        return script_output.emit_error(exc.errors)
    try:
        expansion = target_spec.expand(spec, root)
    except OSError as exc:
        return script_output.emit_error([f"対象指定を展開できない: {exc}"])
    unreadable = [
        problem
        for problem in expansion.problems
        if problem.reason == target_spec.PROBLEM_UNREADABLE
    ]
    if unreadable:
        # 読めないディレクトリの配下の文書は一覧に入らない。[Index 対象リスト]を確定できないので、構築しない
        return _failed(
            STAGE_SCOPE,
            [
                dlid_index.IndexProblem(
                    None, problem.path, None, "ディレクトリを読めない"
                )
                for problem in unreadable
            ],
        )

    try:
        result = dlid_index.build(root, SKILL, spec, expansion.files)
    except dlid_index.BuildFailure as failure:
        return _failed(failure.stage, failure.problems)

    summary = {
        "key": spec.key,
        "published": result.written,
        "change_summary": result.changes.summary(),
        "reference_check": result.reference_check,
        "excluded_counts": {
            reason: sum(1 for item in result.changes.excluded if item.reason == reason)
            for reason in (change_set.REASON_MISSING, change_set.REASON_DUPLICATE)
        },
        "problems": [problem.to_dict() for problem in expansion.problems],
        "warnings": [*expansion.warnings, *result.warnings],
        "scope_changed": result.scope_changed,
    }
    detail = {
        "key": spec.key,
        "change_set": result.changes.to_dict(),
        **result.reference_detail,
    }
    return detail_file.emit_with_detail(root, SKILL, spec.key, summary, detail)


def main(argv: list[str] | None = None) -> int:
    return execute(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
