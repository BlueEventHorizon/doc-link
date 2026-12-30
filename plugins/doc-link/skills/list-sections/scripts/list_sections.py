# /// script
# requires-python = ">=3.15"
# dependencies = [
#     "markdown-it-py>=4.2.0",
# ]
#
# [tool.uv]
# exclude-newer = "3 days"
# ///
"""指定された文書の、すべての節と[直書き]を返す（list-sections の入口 script）。

要件 REQ-005 FR-034、設計 DES-007 §6 を実装する。[Index 対象文書]と管理状態（`.doc-link/`）へは書き込まない。
書くのは、結果の明細の作業ファイル（`.temp/doc-link/list-sections/`）だけである。[ToC]は読まない。
文書の解析と[直書き]の取り出しは `markdown_reader`、[読む範囲]の確定は `scope_registry` を使い、再実装しない。

## 呼び出し方

`list_sections.py [--project-root DIR] [--documents VALUE [VALUE ...]] [--documents-file FILE]`

- `VALUE` は、[文書 ID]かファイルのパス（プロジェクトルートからの相対パス、または絶対パス）である。[DLID]の書式に
  合えば[文書 ID]とみなす
- `--documents-file` は、同じ値の JSON 配列を持つファイルである。両方を渡したときは、合わせて使う
- 重複を除いた値が `MAX_DOCUMENTS` 件を超えるときは、何も読まずに失敗する

## 標準出力と明細ファイル

終了コード 0 のとき結果の JSON、1 のときエラーの JSON（`errors` は自然文の配列）を返す。標準出力は件数までで、全件は
明細ファイルへ書く。

標準出力

- `summary`: `documents`（調べた文書の数）・`sections`（節の数）・`direct_mentions`（[直書き]の数）・
  `unexamined_documents`（調べられなかった指定の数）・`unexamined_by_reason`（理由ごとの内訳。0 件の理由も持つ）
- `checked_at`: 時点
- `warnings`: [読む範囲]を展開したときに読めなかったディレクトリ
- `detail_path`: 明細ファイルの絶対パス

明細ファイル（呼び出しごとに別のファイル。前の結果を置き換えない）

- `documents`: 指定された順の、文書ごとの結果
  - `path`・`doc_link_id`（無ければ `null`）・`requested`（この文書を指した値の配列）
  - `sections`: `section_id`（無ければ `null`）・`heading`（[セクション ID]を除く見出しの文字列）・`level`・
    `start_line`・`end_line`（節の最後の行）・`is_leaf`（子の見出しを持たないか）
  - `direct_mentions`: `dlid`・`line`・`section_id`（その行を含む最も内側の節の[セクション ID]。最初の見出しより
    前なら[文書 ID]。無ければ `null`）
- `unexamined_documents`: 調べられなかった指定の `requested`（値）・`reason`・`message`（自然文）

行は、frontmatter を含む文書全体の、1 始まりの行である。

## 調べられなかった理由（`reason`）

- `not_found`: 指定されたパスに何も無い
- `unresolved_id`: [DLID 記録]が無い（[セクション ID]を渡した場合を含む）、または記録されたパスに無い
- `outside_read_range`: [読む範囲]の文書でない
- `unreadable`: 開けない、または UTF-8 として読めない

## 終了コード

| code | 意味                                                                                                      |
| ---- | --------------------------------------------------------------------------------------------------------- |
| 0    | 照会を完了した（調べられなかった文書があっても完了である）                                                |
| 1    | 区別のないエラー（指定が無い・上限を超えた・[文書スコープ]か[DLID 記録]を使えない・明細ファイルを書けない） |
| 2    | 引数を受理できない（`argparse`）                                                                          |
"""

import argparse
import os
import sys
from pathlib import Path

# 共通モジュールは、プラグイン直下の scripts/（このファイルの 3 つ上の scripts/）にある。
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import detail_file  # noqa: E402
import scope_registry  # noqa: E402
import script_args  # noqa: E402
import script_output  # noqa: E402
import state_store  # noqa: E402
import target_spec  # noqa: E402
from clock import utc_now  # noqa: E402
from markdown_reader import (  # noqa: E402
    MarkdownDocument,
    is_dlid,
    read_direct_mentions,
    read_document,
)

SKILL = "list-sections"
MAX_DOCUMENTS = 500

NOT_FOUND = "not_found"
UNRESOLVED_ID = "unresolved_id"
OUTSIDE_READ_RANGE = "outside_read_range"
UNREADABLE = "unreadable"
REASONS = (NOT_FOUND, UNRESOLVED_ID, OUTSIDE_READ_RANGE, UNREADABLE)


class _Unexamined(Exception):
    """指定された文書を調べられない。照会は続ける。"""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


class _ReadRange:
    """[読む範囲]の文書。範囲にある文書だけを読み、同じ文書は 1 回だけ読む。"""

    def __init__(self, root: Path, files: list[str]) -> None:
        self.root = root
        self._by_entity = {os.path.realpath(root / path): path for path in files}
        self._cache: dict[str, MarkdownDocument] = {}

    def member(self, path: str) -> str:
        """`path` と同じ実体を持つ、[読む範囲]の文書のパス。"""
        found = self._by_entity.get(os.path.realpath(self.root / path))
        if found is None:
            raise _Unexamined(
                OUTSIDE_READ_RANGE,
                f"記録された文書スコープの文書でないので、読まない: {path}",
            )
        return found

    def read(self, path: str) -> MarkdownDocument:
        if path not in self._cache:
            try:
                text = (self.root / path).read_bytes().decode("utf-8")
            except (OSError, UnicodeDecodeError) as error:
                raise _Unexamined(
                    UNREADABLE, f"文書を読めない: {path}: {error}"
                ) from error
            self._cache[path] = read_document(text)
        return self._cache[path]


def _locate_by_path(root: Path, value: str, read_range: _ReadRange) -> str:
    if value == "":
        raise _Unexamined(NOT_FOUND, "空のパスが指定されている")
    try:
        path = target_spec.normalize_path(str(root), value)
    except target_spec.TargetSpecError as exc:
        raise _Unexamined(OUTSIDE_READ_RANGE, "; ".join(exc.errors)) from exc
    if not os.path.exists(root / path):
        raise _Unexamined(NOT_FOUND, f"指定されたパスに何も無い: {path}")
    return read_range.member(path)


def _locate_by_id(root: Path, dlid: str, read_range: _ReadRange) -> str:
    """[DLID 記録]のパスの現物で、[文書 ID]を解決する（規則は resolve-dlid と同じ）。"""
    try:
        recorded = state_store.load_dlid_record(root, dlid)["path"]
    except state_store.StateStoreError as exc:
        if exc.kind != state_store.KIND_MISSING:
            raise
        raise _Unexamined(
            UNRESOLVED_ID, f"文書 ID の記録が DLID 索引に無い: {dlid}"
        ) from exc
    if not os.path.exists(root / recorded):
        raise _Unexamined(
            UNRESOLVED_ID, f"記録されたパスに文書が無い: {dlid}（{recorded}）"
        )
    path = read_range.member(recorded)
    if read_range.read(path).frontmatter.doc_link_id != dlid:
        raise _Unexamined(
            UNRESOLVED_ID,
            f"記録されたパスの文書の文書 ID が一致しない: {dlid}（{recorded}）",
        )
    return path


def _sections_of(document: MarkdownDocument) -> list[dict]:
    headings = document.headings
    following = [heading.start_line for heading in headings[1:]]
    return [
        {
            "section_id": heading.section_id,
            "heading": heading.text_without_id,
            "level": heading.level,
            "start_line": heading.start_line + 1,
            # 0 始まりで終わりを含まない行は、1 始まりで終わりを含む行と同じ値である
            "end_line": heading.section_end_line,
            "is_leaf": index >= len(following)
            or following[index] >= heading.section_end_line,
        }
        for index, heading in enumerate(headings)
    ]


def _direct_mentions_of(document: MarkdownDocument) -> list[dict]:
    mentions = []
    for mention in read_direct_mentions(document):
        heading = document.heading_at(mention.line)
        mentions.append(
            {
                "dlid": mention.dlid,
                "line": mention.line + 1,
                "section_id": document.frontmatter.doc_link_id
                if heading is None
                else heading.section_id,
            }
        )
    return mentions


def examine(
    root: Path, values: list[str], files: list[str]
) -> tuple[list[dict], list[dict]]:
    """（文書ごとの結果、調べられなかった指定）を返す。[DLID 記録]を読めないときは `StateStoreError`。"""
    read_range = _ReadRange(root, files)
    documents: dict[str, dict] = {}
    unexamined: list[dict] = []
    for value in values:
        locate = _locate_by_id if is_dlid(value) else _locate_by_path
        try:
            path = locate(root, value, read_range)
            document = read_range.read(path)
        except _Unexamined as exc:
            unexamined.append(
                {"requested": value, "reason": exc.reason, "message": str(exc)}
            )
            continue
        if path not in documents:
            documents[path] = {
                "path": path,
                "doc_link_id": document.frontmatter.doc_link_id,
                "requested": [],
                "sections": _sections_of(document),
                "direct_mentions": _direct_mentions_of(document),
            }
        documents[path]["requested"].append(value)
    return list(documents.values()), unexamined


def build_parser() -> argparse.ArgumentParser:
    parser = script_args.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", default=os.getcwd())
    parser.add_argument("--documents", nargs="+", action="extend", default=[])
    parser.add_argument("--documents-file")
    return parser


def _requested_values(args: argparse.Namespace) -> list[str]:
    """重複を除いた、指定された値。受理できないときは `TargetSpecError`。"""
    joined = [value for value in args.documents if script_args.is_joined_option(value)]
    if joined:
        raise target_spec.TargetSpecError(
            [script_args.joined_option_message(value) for value in joined]
        )
    values = list(args.documents)
    if args.documents_file is not None:
        values += target_spec.load_string_list_file(
            args.documents_file, "--documents-file"
        )
    values = list(dict.fromkeys(values))
    if not values:
        raise target_spec.TargetSpecError(
            [
                "文書が 1 つも指定されていない。`--documents` か `--documents-file` で、"
                "文書 ID かファイルのパスを渡す"
            ]
        )
    if len(values) > MAX_DOCUMENTS:
        raise target_spec.TargetSpecError(
            [
                f"1 回に指定できる文書は {MAX_DOCUMENTS} 件までである（指定: {len(values)} 件）。"
                f"1 件も調べていない。{MAX_DOCUMENTS} 件以下に分けて呼ぶ"
            ]
        )
    return values


def execute(args: argparse.Namespace) -> int:
    root = Path(os.path.abspath(args.project_root))
    try:
        values = _requested_values(args)
        scope = scope_registry.resolve(root, require_scope=True)
        checked_at = utc_now()
        documents, unexamined = examine(root, values, scope.files)
    except (target_spec.TargetSpecError, scope_registry.ScopeRegistryError) as exc:
        return script_output.emit_error(exc.errors)
    except state_store.StateStoreError as exc:
        return script_output.emit_error(
            [
                f"DLID 索引の記録を読めない: kind={exc.kind}（対象: {exc.path}）: {exc.reason}"
            ]
        )
    summary = {
        "summary": {
            "documents": len(documents),
            "sections": sum(len(item["sections"]) for item in documents),
            "direct_mentions": sum(len(item["direct_mentions"]) for item in documents),
            "unexamined_documents": len(unexamined),
            "unexamined_by_reason": {
                reason: sum(1 for item in unexamined if item["reason"] == reason)
                for reason in REASONS
            },
        },
        "checked_at": checked_at,
        "warnings": scope.warnings,
    }
    detail = {"documents": documents, "unexamined_documents": unexamined}
    return detail_file.emit_with_new_detail(root, SKILL, summary, detail)


def main(argv: list[str] | None = None) -> int:
    return execute(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
