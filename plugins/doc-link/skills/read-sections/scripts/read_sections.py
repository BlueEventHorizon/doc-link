# /// script
# requires-python = ">=3.15"
# dependencies = [
#     "markdown-it-py>=4.2.0",
# ]
#
# [tool.uv]
# exclude-newer = "3 days"
# ///
"""渡された[DLID]が指す節か文書、または渡された節の[満たす先]の、パスと原文を返す（read-sections の入口 script）。

要件 REQ-009「節の内容の取り出し」、設計 DES-019 §10.1・§10.4 を実装する。[Index 対象文書]と管理状態（`.doc-link/`）へは
書き込まない。書くのは、結果ファイル（`.temp/doc-link/read-sections/`）だけである。節と文書は、呼び出しのたびに、
[プロジェクトルートの下の Markdown]の現物から探す。[DLID 索引]・[ToC]・[文書スコープ]の記録は読まない。

節の探索と原文は `section_lookup`、[満たす先]か決められない理由を決めることは `satisfies` を使い、再実装しない。

## 呼び出し方

`read_sections.py [--project-root DIR] [--dlids DLID [DLID ...]] [--dlids-file FILE] [--satisfied] [--paths-only]`

- `--dlids`: 取り出す[DLID]。[文書 ID]も渡せる。`--dlids-file` は、同じ値の JSON 配列を持つファイルである。両方を
  渡したときは、合わせて使う。重なる値は、最初の 1 つだけを使う
- `--satisfied`: 渡した節の代わりに、その節の[満たす先]を取り出す。同じ[満たす先]は 1 件にまとめる
- `--paths-only`: 原文を結果ファイルに入れない

## 標準出力と結果ファイル

終了コード 0 のとき結果の JSON、1 のときエラーの JSON（`errors` は自然文の配列）を返す。

標準出力

- `paths`: 取り出したもののある文書のパスの配列（重なりを除く。`items` の順）
- `unresolved`: 取り出せない[DLID]の `dlid`・`reason`
- `summary`: `items`（取り出したものの数）・`unresolved`（取り出せない[DLID]の数）・`unsearched_documents`（読めなかった
  文書とディレクトリの数）。`--satisfied` のときは、`without_satisfies`（渡した節のうち、宣言の無いものの数）も持つ
- `warnings`: 警告（自然文の配列）
- `checked_at`: 時点
- `detail_path`: 結果ファイルの絶対パス

結果ファイル（呼び出しごとに別のファイル。前の結果を置き換えない）

- `items`: 取り出したものごとの `dlid`・`kind`（`section`・`document`）・`path`・`heading`（[セクション ID]を除く見出し。
  文書なら `null`）・`start_line`・`end_line`・`content`（原文。`--paths-only` では、項目が無い）。渡した順で、
  `--satisfied` のときは、渡した節の順の、書かれた順である
- `unresolved`: 標準出力の項目に、`message`（理由の説明。自然文）を加えたもの
- `unsearched_documents`: 読めなかった文書とディレクトリの `path`・`reason`
- `--satisfied` のとき、`items` と `unresolved` の要素は `satisfied_by` も持つ。それを[満たす先]に持つ、渡した節の配列
  （渡した順）である。渡した節そのものの[満たす先]を決められないときの `unresolved` では、空の配列である

行は、frontmatter を含む文書全体の、1 始まりの行である。

## 取り出せない理由（`reason`）

- `not_found`・`duplicated`: 節の探索の結果
- `not_section`: `--satisfied` で、[文書 ID]を渡した
- `multiple`・`misplaced`・`invalid_format`: `--satisfied` で渡した節の、宣言の誤りの種類
- `document_id`: [満たす先]に、[文書 ID]が並んでいる

## 終了コード

| code | 意味                                                                                                 |
| ---- | ---------------------------------------------------------------------------------------------------- |
| 0    | 取り出しを完了した（取り出せない[DLID]や、宣言の無い節があっても完了である）                         |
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
from satisfies import DOCUMENT_ID, satisfaction_of  # noqa: E402
from section_lookup import Located, SectionLookup  # noqa: E402

SKILL = "read-sections"


def _item(dlid: str, located: Located, with_content: bool) -> dict:
    item = {
        "dlid": dlid,
        "kind": located.kind,
        "path": located.path,
        "heading": located.heading_text,
        "start_line": located.start_line,
        "end_line": located.end_line,
    }
    if with_content:
        item["content"] = located.content
    return item


def _unresolved(dlid: str, reason: str, message: str) -> dict:
    return {"dlid": dlid, "reason": reason, "message": message}


def read_named(
    dlids: list[str], lookup: SectionLookup, with_content: bool
) -> dict[str, list]:
    """渡された[DLID]が指す節か文書を取り出す（結果ファイルの形）。"""
    items, unresolved = [], []
    for dlid in dlids:
        found = lookup.find(dlid)
        if found.located is None:
            unresolved.append(
                _unresolved(dlid, found.result, found.describe_failure(dlid))
            )
        else:
            items.append(_item(dlid, found.located, with_content))
    return {"items": items, "unresolved": unresolved}


def read_satisfied(
    section_ids: list[str], lookup: SectionLookup, with_content: bool
) -> dict[str, list]:
    """渡された節の[満たす先]を取り出す（結果ファイルの形と、宣言の無い節 `without_satisfies`）。"""
    items, unresolved, without_satisfies = [], [], []
    satisfied_by: dict[str, list[str]] = {}
    for section_id in section_ids:
        satisfaction = satisfaction_of(section_id, lookup.find(section_id))
        if satisfaction.targets is None:
            entry = _unresolved(section_id, satisfaction.reason, satisfaction.message)
            unresolved.append(entry | {"satisfied_by": []})
        elif not satisfaction.targets:
            without_satisfies.append(section_id)
        else:
            for target in satisfaction.targets:
                satisfied_by.setdefault(target.dlid, []).append(section_id)
    for dlid, sections in satisfied_by.items():
        found = lookup.find(dlid)
        if found.located is None:
            entry = _unresolved(dlid, found.result, found.describe_failure(dlid))
        elif found.located.heading is None:
            entry = _unresolved(
                dlid,
                DOCUMENT_ID,
                f"満たす先に、節でなく文書 ID が並んでいる: {dlid}（{found.located.path}）",
            )
        else:
            item = _item(dlid, found.located, with_content)
            items.append(item | {"satisfied_by": sections})
            continue
        unresolved.append(entry | {"satisfied_by": sections})
    return {
        "items": items,
        "unresolved": unresolved,
        "without_satisfies": without_satisfies,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = script_args.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", default=os.getcwd())
    parser.add_argument("--dlids", nargs="+", action="extend", default=[])
    parser.add_argument("--dlids-file")
    parser.add_argument("--satisfied", action="store_true")
    parser.add_argument("--paths-only", action="store_true")
    return parser


def execute(args: argparse.Namespace) -> int:
    root = Path(os.path.abspath(args.project_root))
    try:
        dlids = requested_values(
            args.dlids,
            args.dlids_file,
            option="--dlids",
            subject="DLID ",
            accepted="節のセクション ID か文書 ID",
        )
        follow_outside = target_spec.load_follow_symlinks(root)
    except target_spec.TargetSpecError as exc:
        return script_output.emit_error(exc.errors)
    checked_at = utc_now()
    lookup = SectionLookup(root, follow_outside=follow_outside)
    read = read_satisfied if args.satisfied else read_named
    # `items`・`unresolved` と、`--satisfied` のときの `without_satisfies`（件数だけを返す）
    result = read(dlids, lookup, with_content=not args.paths_only)
    unsearched = lookup.unsearched_documents
    stdout = {
        "paths": list(dict.fromkeys(item["path"] for item in result["items"])),
        "unresolved": [
            {"dlid": entry["dlid"], "reason": entry["reason"]}
            for entry in result["unresolved"]
        ],
        "summary": {
            **{name: len(entries) for name, entries in result.items()},
            "unsearched_documents": len(unsearched),
        },
        "warnings": lookup.warnings,
        "checked_at": checked_at,
    }
    detail = {
        "items": result["items"],
        "unresolved": result["unresolved"],
        "unsearched_documents": unsearched,
    }
    return detail_file.emit_with_new_detail(root, SKILL, stdout, detail)


def main(argv: list[str] | None = None) -> int:
    return execute(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
