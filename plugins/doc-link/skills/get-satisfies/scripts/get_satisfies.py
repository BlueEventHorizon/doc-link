# /// script
# requires-python = ">=3.15"
# dependencies = [
#     "markdown-it-py>=4.2.0",
# ]
#
# [tool.uv]
# exclude-newer = "3 days"
# ///
"""渡された節ごとに、その節の[満たす先]の[セクション ID]を、書かれた順の配列で返す（get-satisfies の入口 script）。

要件 REQ-009「満たす先の照会」、設計 DES-019 §10.1・§10.3 を実装する。[Index 対象文書]と管理状態（`.doc-link/`）へは
書き込まない。書くのは、結果ファイル（`.temp/doc-link/get-satisfies/`）だけである。節は、呼び出しのたびに、
[プロジェクトルートの下の Markdown]の現物から探す。[DLID 索引]・[ToC]・[文書スコープ]の記録は読まない。

節の探索は `section_lookup`、[満たす先]か決められない理由を決めることは `satisfies` を使い、再実装しない。

## 呼び出し方

`get_satisfies.py [--project-root DIR] [--sections DLID [DLID ...]] [--sections-file FILE]`

- `--sections-file` は、同じ値の JSON 配列を持つファイルである。両方を渡したときは、合わせて使う
- 重なる値は、最初の 1 つだけを使う

## 標準出力と結果ファイル

終了コード 0 のとき結果の JSON、1 のときエラーの JSON（`errors` は自然文の配列）を返す。

標準出力

- `results`: 渡された順の、節ごとの結果
  - `section_id`: 渡された値
  - `satisfies`: [満たす先]の[セクション ID]の配列。宣言が無ければ空の配列。決められなければ `null`
  - `reason`: 決められない理由。`not_found`・`duplicated`（節の探索の結果）、`not_section`（[文書 ID]を渡した）、
    `multiple`・`misplaced`・`invalid_format`（宣言の誤りの種類）のどれか。決まれば `null`
- `summary`: `sections`（渡された節の数）・`without_satisfies`（宣言の無い節の数）・`unresolved`（決められない節の
  数）・`unsearched_documents`（読めなかった文書とディレクトリの数）
- `warnings`: 警告（自然文の配列）
- `checked_at`: 時点
- `detail_path`: 結果ファイルの絶対パス

結果ファイル（呼び出しごとに別のファイル。前の結果を置き換えない）

- `results`: 標準出力の項目に、次を加えたもの
  - `path`: 節のある文書のパス。節が 1 か所に決まらなければ `null`
  - `line`: 宣言の行（文書全体の、1 始まりの行）。宣言が無いときと、決められないときは `null`
  - `records`: [満たす先]の[セクション ID]から、確認の記録への対応。記録が無いものは `null`。決められなければ、
    全体が `null`
  - `message`: 決められない理由の説明（自然文）。決まれば `null`
- `unsearched_documents`: 読めなかった文書とディレクトリの `path`・`reason`

並んだ[満たす先]が実在するかは、確かめない（要件 REQ-009）。

## 終了コード

| code | 意味                                                                                                 |
| ---- | ---------------------------------------------------------------------------------------------------- |
| 0    | 照会を完了した（宣言の無い節や、決められない節があっても完了である）                                 |
| 1    | 区別のないエラー（指定が無い・ファイルを受理できない・設定を使えない・結果ファイルを書けない）       |
| 2    | 引数を受理できない（`argparse`）                                                                     |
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
import target_spec  # noqa: E402
from clock import utc_now  # noqa: E402
from named_documents import requested_values  # noqa: E402
from satisfies import satisfaction_of  # noqa: E402
from section_lookup import SectionLookup  # noqa: E402

SKILL = "get-satisfies"

#: 標準出力の `results` が持つ項目。結果ファイルは、すべての項目を持つ
SUMMARY_FIELDS = ("section_id", "satisfies", "reason")


def result_of(section_id: str, lookup: SectionLookup) -> dict:
    """節 1 つの結果（結果ファイルの形）。"""
    found = lookup.find(section_id)
    satisfaction = satisfaction_of(section_id, found)
    targets = satisfaction.targets
    declaration = satisfaction.declaration
    return {
        "section_id": section_id,
        "satisfies": None if targets is None else [target.dlid for target in targets],
        "reason": satisfaction.reason,
        "path": None if found.located is None else found.located.path,
        "line": None if declaration is None else declaration.line + 1,
        "records": None
        if targets is None
        else {target.dlid: target.confirmation for target in targets},
        "message": satisfaction.message,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = script_args.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", default=os.getcwd())
    parser.add_argument("--sections", nargs="+", action="extend", default=[])
    parser.add_argument("--sections-file")
    return parser


def execute(args: argparse.Namespace) -> int:
    root = Path(os.path.abspath(args.project_root))
    try:
        section_ids = requested_values(
            args.sections,
            args.sections_file,
            option="--sections",
            subject="節",
            accepted="節のセクション ID",
        )
        follow_outside = target_spec.load_follow_symlinks(root)
    except target_spec.TargetSpecError as exc:
        return script_output.emit_error(exc.errors)
    checked_at = utc_now()
    lookup = SectionLookup(root, follow_outside=follow_outside)
    results = [result_of(section_id, lookup) for section_id in section_ids]
    unsearched = lookup.unsearched_documents
    stdout = {
        "results": [{name: item[name] for name in SUMMARY_FIELDS} for item in results],
        "summary": {
            "sections": len(results),
            "without_satisfies": sum(item["satisfies"] == [] for item in results),
            "unresolved": sum(item["reason"] is not None for item in results),
            "unsearched_documents": len(unsearched),
        },
        "warnings": lookup.warnings,
        "checked_at": checked_at,
    }
    detail = {"results": results, "unsearched_documents": unsearched}
    return detail_file.emit_with_new_detail(root, SKILL, stdout, detail)


def main(argv: list[str] | None = None) -> int:
    return execute(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
