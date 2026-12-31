# /// script
# requires-python = ">=3.15"
# dependencies = [
#     "markdown-it-py>=4.2.0",
# ]
#
# [tool.uv]
# exclude-newer = "3 days"
# ///
"""指定された文書の、すべての節・[直書き]・本文で使われた[正式な参照]・数えなかった[DLID]を返す（list-sections の入口 script）。

要件 REQ-005 FR-034・REQ-008「節と直書きの照会」、設計 DES-018 §4.2・DES-007 §6 を実装する。[Index 対象文書]と
管理状態（`.doc-link/`）へは書き込まない。書くのは、結果の明細の作業ファイル（`.temp/doc-link/list-sections/`）だけである。
[ToC]と[文書スコープ]の記録は読まない。文書の解析と[直書き]の取り出しは `markdown_reader`、[正式な参照]と
数えなかった[DLID]の取り出しは `references`、[直書き]から除く[充足の宣言]の行（DES-019 §8.5）は `satisfies`、
名指しされたパスを読んでよいかの判断は `markdown_files` を使い、再実装しない。

調べるのは、名指しされた、プロジェクトルートの下の Markdown である。索引に入れていない文書と、`--exclude` に当たる文書も
調べる。名指しされていない文書は読まない。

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
  `reference_uses`（本文で使われた[正式な参照]の数）・`uncounted_mentions`（[直書き]に数えなかった[DLID]の数）・
  `unexamined_documents`（調べられなかった指定の数）・`unexamined_by_reason`（理由ごとの内訳。0 件の理由も持つ）
- `checked_at`: 時点
- `detail_path`: 明細ファイルの絶対パス

明細ファイル（呼び出しごとに別のファイル。前の結果を置き換えない）

- `documents`: 指定された順の、文書ごとの結果
  - `path`・`doc_link_id`（無ければ `null`）・`requested`（この文書を指した値の配列）。同じ実体を指す値は、1 件に
    まとめる。`path` は、最初に名指しされたパス（[文書 ID]なら、記録されたパス）で、シンボリックリンクを実体の
    パスに置き換えない
  - `sections`: `section_id`（無ければ `null`）・`heading`（[セクション ID]を除く見出しの文字列）・`level`・
    `start_line`・`end_line`（節の最後の行）・`is_leaf`（子の見出しを持たないか）
  - `direct_mentions`: `dlid`・`line`・`section_id`（その行を含む最も内側の節の[セクション ID]。最初の見出しより
    前なら[文書 ID]。無ければ `null`）
  - `reference_uses`: 参照先の `dlid`・本文のリンクの `line`・`section_id`（`direct_mentions` と同じ）。同じ行の同じ
    [DLID]は 1 件にまとめる
  - `uncounted_mentions`: `dlid`・`line`・`section_id`・`reason`（`inline_code`: インラインコードの中、`code_block`:
    コードブロックの中、`link`: リンクか画像の中）。[正式な参照]を使うリンクの、参照先と同じ[DLID]は含めない
- `unexamined_documents`: 調べられなかった指定の `requested`（値）・`reason`・`message`（自然文）

行は、frontmatter を含む文書全体の、1 始まりの行である。

## 調べられなかった理由（`reason`）

- `not_found`: 指定されたパスに何も無い、または実際の名前と大文字小文字だけが違う（`message` に実際のパスを示す）
- `unresolved_id`: [DLID 記録]が無い（[セクション ID]を渡した場合を含む）、または記録されたパスに、その[文書 ID]の
  文書が無い
- `not_project_markdown`: プロジェクトルートの下の Markdown でない（何に当たったかを `message` に示す）
- `unreadable`: 開けない、または UTF-8 として読めない

## 終了コード

| code | 意味                                                                                                      |
| ---- | --------------------------------------------------------------------------------------------------------- |
| 0    | 照会を完了した（調べられなかった文書があっても完了である）                                                |
| 1    | 区別のないエラー（指定が無い・上限を超えた・設定か[DLID 記録]を使えない・明細ファイルを書けない）         |
| 2    | 引数を受理できない（`argparse`）                                                                          |
"""

import argparse
import os
import sys
from pathlib import Path

# 共通モジュールは、プラグイン直下の scripts/（このファイルの 3 つ上の scripts/）にある。
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import detail_file  # noqa: E402
import markdown_files  # noqa: E402
import script_args  # noqa: E402
import script_output  # noqa: E402
import state_store  # noqa: E402
import target_spec  # noqa: E402
from clock import utc_now  # noqa: E402
from document_reading import Problem, read_text  # noqa: E402
from markdown_reader import (  # noqa: E402
    MarkdownDocument,
    is_dlid,
    read_direct_mentions,
    read_document,
)
from references import extract_uncounted_mentions, extract_uses  # noqa: E402
from satisfies import read_declarations  # noqa: E402

SKILL = "list-sections"
MAX_DOCUMENTS = 500

#: 文書ごとの結果が持つ配列。標準出力は、それぞれの件数の合計を持つ
ITEM_ARRAYS = ("sections", "direct_mentions", "reference_uses", "uncounted_mentions")

NOT_FOUND = "not_found"
UNRESOLVED_ID = "unresolved_id"
NOT_PROJECT_MARKDOWN = "not_project_markdown"
UNREADABLE = "unreadable"
REASONS = (NOT_FOUND, UNRESOLVED_ID, NOT_PROJECT_MARKDOWN, UNREADABLE)

#: パスの確認の理由（`markdown_files`）ごとの、結果の理由と、状態の説明
CHECK_REASONS = {
    markdown_files.REASON_NOT_FOUND: (NOT_FOUND, "パスに何も無い"),
    markdown_files.REASON_CASE_MISMATCH: (
        NOT_FOUND,
        "実際の名前と、大文字小文字だけが違う",
    ),
    markdown_files.REASON_OUTSIDE_ROOT: (
        NOT_PROJECT_MARKDOWN,
        "プロジェクトルートの外のパスなので、読まない",
    ),
    markdown_files.REASON_FIXED_EXCLUDED: (
        NOT_PROJECT_MARKDOWN,
        "固定の除外の名前のディレクトリの配下（リンクの実体を含む）なので、読まない",
    ),
    markdown_files.REASON_NOT_MARKDOWN: (
        NOT_PROJECT_MARKDOWN,
        "Markdown のファイルでないので、読まない",
    ),
    markdown_files.REASON_OUTSIDE_LINK: (
        NOT_PROJECT_MARKDOWN,
        "プロジェクトルートの外の実体を指すシンボリックリンクで、設定 `symlinks` が `follow` でないので、読まない",
    ),
    markdown_files.REASON_UNREADABLE_DIRECTORY: (
        UNREADABLE,
        "途中のディレクトリかリンクの先を読めない",
    ),
}


class _Unexamined(Exception):
    """指定された文書を調べられない。照会は続ける。"""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


class _Documents:
    """名指しされた文書。確かめたパスの文書だけを読み、同じ実体は 1 回だけ読む。"""

    def __init__(self, root: Path, follow_outside: bool) -> None:
        self._root = root
        self._follow_outside = follow_outside
        self._real_paths = target_spec.RealPaths(str(root))
        self._cache: dict[str, MarkdownDocument] = {}

    def confirm(self, path: str) -> None:
        """プロジェクトルートの下の Markdown であることを確かめる。文書は読まない。"""
        check = markdown_files.check_path(self._root, path, self._follow_outside)
        if check.reason is None:
            return
        reason, state = CHECK_REASONS[check.reason]
        message = f"{state}: {path}"
        if check.actual_paths:
            message += f"（実際のパス: {', '.join(check.actual_paths)}）"
        raise _Unexamined(reason, message)

    def entity(self, path: str) -> str:
        """実体を見分ける値。"""
        return self._real_paths.path(str(self._root / path))

    def read(self, path: str) -> MarkdownDocument:
        entity = self.entity(path)
        if entity not in self._cache:
            text = read_text(self._root, path)
            if isinstance(text, Problem):
                raise _Unexamined(UNREADABLE, f"文書を読めない: {text.describe()}")
            self._cache[entity] = read_document(text)
        return self._cache[entity]


def _locate_by_path(root: Path, value: str, documents: _Documents) -> str:
    if value == "":
        raise _Unexamined(NOT_FOUND, "空のパスが指定されている")
    documents.confirm(value)
    return target_spec.normalize_path(str(root), value)


def _locate_by_id(root: Path, dlid: str, documents: _Documents) -> str:
    """[DLID 記録]のパスの現物で、[文書 ID]を解決する。"""
    try:
        recorded = state_store.load_dlid_record(root, dlid)["path"]
    except state_store.StateStoreError as exc:
        if exc.kind != state_store.KIND_MISSING:
            raise
        raise _Unexamined(
            UNRESOLVED_ID, f"文書 ID の記録が DLID 索引に無い: {dlid}"
        ) from exc
    try:
        documents.confirm(recorded)
    except _Unexamined as exc:
        reason = UNRESOLVED_ID if exc.reason == NOT_FOUND else exc.reason
        raise _Unexamined(
            reason, f"{dlid} の記録されたパスの文書を調べられない: {exc}"
        ) from exc
    if documents.read(recorded).frontmatter.doc_link_id != dlid:
        raise _Unexamined(
            UNRESOLVED_ID,
            f"記録されたパスの文書の文書 ID が一致しない: {dlid}（{recorded}）",
        )
    return recorded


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


def _place_of(document: MarkdownDocument, dlid: str, line: int) -> dict:
    """[DLID]の位置。`line` は 0 始まりで受け取る。"""
    heading = document.heading_at(line)
    return {
        "dlid": dlid,
        "line": line + 1,
        "section_id": document.frontmatter.doc_link_id
        if heading is None
        else heading.section_id,
    }


def _direct_mentions_of(document: MarkdownDocument) -> list[dict]:
    # 充足の宣言は 1 行を占めるので、行で除ける。書式の誤った候補は宣言でないので、除かない
    declared = {found.line for found in read_declarations(document).declarations}
    return [
        _place_of(document, found.dlid, found.line)
        for found in read_direct_mentions(document)
        if found.line not in declared
    ]


def _reference_uses_of(document: MarkdownDocument) -> list[dict]:
    return [
        _place_of(document, found.dlid, found.line)
        for found in dict.fromkeys(extract_uses(document))
    ]


def _uncounted_mentions_of(document: MarkdownDocument) -> list[dict]:
    return [
        _place_of(document, found.dlid, found.line) | {"reason": found.reason}
        for found in extract_uncounted_mentions(document)
    ]


def examine(
    root: Path, values: list[str], follow_outside: bool
) -> tuple[list[dict], list[dict]]:
    """（文書ごとの結果、調べられなかった指定）を返す。[DLID 記録]を読めないときは `StateStoreError`。"""
    documents = _Documents(root, follow_outside)
    results: dict[str, dict] = {}
    unexamined: list[dict] = []
    for value in values:
        locate = _locate_by_id if is_dlid(value) else _locate_by_path
        try:
            path = locate(root, value, documents)
            document = documents.read(path)
        except _Unexamined as exc:
            unexamined.append(
                {"requested": value, "reason": exc.reason, "message": str(exc)}
            )
            continue
        entity = documents.entity(path)
        if entity not in results:
            results[entity] = {
                "path": path,
                "doc_link_id": document.frontmatter.doc_link_id,
                "requested": [],
                "sections": _sections_of(document),
                "direct_mentions": _direct_mentions_of(document),
                "reference_uses": _reference_uses_of(document),
                "uncounted_mentions": _uncounted_mentions_of(document),
            }
        results[entity]["requested"].append(value)
    return list(results.values()), unexamined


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
        follow_outside = target_spec.load_follow_symlinks(root)
        checked_at = utc_now()
        documents, unexamined = examine(root, values, follow_outside)
    except target_spec.TargetSpecError as exc:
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
            **{
                name: sum(len(item[name]) for item in documents) for name in ITEM_ARRAYS
            },
            "unexamined_documents": len(unexamined),
            "unexamined_by_reason": {
                reason: sum(1 for item in unexamined if item["reason"] == reason)
                for reason in REASONS
            },
        },
        "checked_at": checked_at,
    }
    detail = {"documents": documents, "unexamined_documents": unexamined}
    return detail_file.emit_with_new_detail(root, SKILL, summary, detail)


def main(argv: list[str] | None = None) -> int:
    return execute(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
