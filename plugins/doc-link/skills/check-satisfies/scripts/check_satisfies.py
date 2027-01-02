# /// script
# requires-python = ">=3.15"
# dependencies = [
#     "markdown-it-py>=4.2.0",
# ]
#
# [tool.uv]
# exclude-newer = "3 days"
# ///
"""指定された文書のすべての節と、[充足の宣言]による対応、見直しが要る[満たす先]、宣言の誤りを返す（check-satisfies の入口 script）。

要件 REQ-009「対応の照会」、設計 DES-019 §10.1・§10.5 を実装する。[Index 対象文書]と管理状態（`.doc-link/`）へは
書き込まない。書くのは、結果ファイル（`.temp/doc-link/check-satisfies/`）だけである。節と文書は、呼び出しのたびに、
[プロジェクトルートの下の Markdown]の現物から探す。[DLID 索引]・[ToC]・[文書スコープ]の記録は読まない。

対応の集計は `satisfies_trace`、節の探索は `section_lookup`、渡された値の読み取りは `named_documents` を使い、
再実装しない。対応の無い節が漏れかどうかは、判定しない（要件 REQ-009）。

## 呼び出し方

`check_satisfies.py [--project-root DIR] [--documents VALUE [VALUE ...]] [--documents-file FILE]`

- `VALUE` は、[文書 ID]かファイルのパス（プロジェクトルートからの相対パス、または絶対パス）である。[DLID]の書式に
  合えば[文書 ID]とみなす
- `--documents-file` は、同じ値の JSON 配列を持つファイルである。両方を渡したときは、合わせて使う
- 重複を除いた値が `named_documents.MAX_DOCUMENTS` 件を超えるときは、文書を読まずに失敗する

## 標準出力と結果ファイル

終了コード 0 のとき結果の JSON、1 のときエラーの JSON（`errors` は自然文の配列）を返す。標準出力は件数までで、全件は
結果ファイルへ書く。

標準出力

- `summary`
  - `documents`（調べた文書の数）・`sections`（節の数）
  - `changed`・`unconfirmed`・`errors`（結果ファイルの同じ名前の配列の件数）・`errors_by_kind`（種類ごとの内訳。0 件の
    種類も持つ）
  - `without_satisfies`（`satisfies` が空の節の数）・`unsatisfied`（`satisfied_by` が空の節の数）。どちらも、
    渡したすべての文書の合計で、満たす側と満たされる側の節が混ざる。漏れの件数ではない
  - `unexamined_documents`（調べられなかった指定の数）・`unexamined_by_reason`（理由ごとの内訳。0 件の理由も持つ）
  - `unsearched_documents`（節を探すときに読めなかった文書とディレクトリの数）
- `warnings`: 警告（自然文の配列）
- `checked_at`: 時点
- `detail_path`: 結果ファイルの絶対パス

結果ファイル（呼び出しごとに別のファイル。前の結果を置き換えない）

- `documents`: 指定された順の、文書ごとの結果
  - `path`・`doc_link_id`（無ければ `null`）・`requested`（この文書を指した値の配列）。同じ実体を指す値は、1 件に
    まとめる。`path` は、最初に名指しされたパス（[文書 ID]なら、見つかったパス）である
  - `sections`: `section_id`（無ければ `null`）・`heading`・`level`・`start_line`・`end_line`・`is_leaf`・
    `satisfies`（[満たす先]の[セクション ID]。書かれた順）・`satisfied_by`（その節を満たす節の[セクション ID]。無い節は
    `null`）
- `changed`: 確認の記録が、今の[内容ハッシュ]と違うもの。`section_id`（宣言を持つ節）・`path`・`line`（宣言の行）・
  `target`（[満たす先]）・`record`（確認の記録）・`current`（今の値。6 桁）
- `unconfirmed`: 確認の記録が無いもの。`section_id`・`path`・`line`・`target`
- `errors`: 宣言の誤り。`section_id`（無ければ `null`）・`path`・`line`・`kind`・`dlid`（該当する[DLID]。書式と置き場の
  誤りでは `null`）・`message`（自然文）
- `unexamined_documents`: 調べられなかった指定の `requested`・`reason`・`message`
- `unsearched_documents`: 読めなかった文書とディレクトリの `path`・`reason`

行は、frontmatter を含む文書全体の、1 始まりの行である。

## 終了コード

| code | 意味                                                                                                           |
| ---- | -------------------------------------------------------------------------------------------------------------- |
| 0    | 照会を完了した（宣言の誤りや、調べられなかった文書があっても完了である）                                       |
| 1    | 区別のないエラー（指定が無い・上限を超えた・ファイルを受理できない・設定を使えない・結果ファイルを書けない）   |
| 2    | 引数を受理できない（`argparse`）                                                                               |
"""

import argparse
import os
import sys
from collections.abc import Iterable
from pathlib import Path

# 共通モジュールは、プラグイン直下の scripts/（このファイルの 3 つ上の scripts/）にある。
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import detail_file  # noqa: E402
import script_args  # noqa: E402
import script_output  # noqa: E402
import target_spec  # noqa: E402
from clock import utc_now  # noqa: E402
from named_documents import REASONS, requested_documents  # noqa: E402
from satisfies_trace import ERROR_KINDS, locate_documents, trace  # noqa: E402
from section_lookup import SectionLookup  # noqa: E402

SKILL = "check-satisfies"


def _count_by(items: list[dict], name: str, values: Iterable[str]) -> dict[str, int]:
    """項目 `name` の値ごとの件数。0 件の値も持つ。"""
    return {value: sum(item[name] == value for item in items) for value in values}


def build_parser() -> argparse.ArgumentParser:
    parser = script_args.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", default=os.getcwd())
    parser.add_argument("--documents", nargs="+", action="extend", default=[])
    parser.add_argument("--documents-file")
    return parser


def execute(args: argparse.Namespace) -> int:
    root = Path(os.path.abspath(args.project_root))
    try:
        values = requested_documents(args.documents, args.documents_file)
        follow_outside = target_spec.load_follow_symlinks(root)
    except target_spec.TargetSpecError as exc:
        return script_output.emit_error(exc.errors)
    checked_at = utc_now()
    lookup = SectionLookup(root, follow_outside=follow_outside)
    named, unexamined = locate_documents(root, values, follow_outside, lookup)
    result = trace(named, lookup)
    sections = [section for item in result.documents for section in item["sections"]]
    stdout = {
        "summary": {
            "documents": len(result.documents),
            "sections": len(sections),
            "changed": len(result.changed),
            "unconfirmed": len(result.unconfirmed),
            "errors": len(result.errors),
            "errors_by_kind": _count_by(result.errors, "kind", ERROR_KINDS),
            "without_satisfies": sum(not section["satisfies"] for section in sections),
            "unsatisfied": sum(not section["satisfied_by"] for section in sections),
            "unexamined_documents": len(unexamined),
            "unexamined_by_reason": _count_by(unexamined, "reason", REASONS),
            "unsearched_documents": len(lookup.unsearched_documents),
        },
        "warnings": lookup.warnings,
        "checked_at": checked_at,
    }
    detail = {
        "documents": result.documents,
        "changed": result.changed,
        "unconfirmed": result.unconfirmed,
        "errors": result.errors,
        "unexamined_documents": unexamined,
        "unsearched_documents": lookup.unsearched_documents,
    }
    return detail_file.emit_with_new_detail(root, SKILL, stdout, detail)


def main(argv: list[str] | None = None) -> int:
    return execute(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
