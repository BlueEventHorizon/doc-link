"""呼び出し元が並べて渡した値（文書や[DLID]の指定）を読み取り、値が名指しする文書を決める共通モジュール（何も書き込まない）。

DES-019 §10.1・§10.5 と DES-018 §4.2 を実装する。値を並べる引数（`--documents` など）と、同じ値の JSON 配列を持つ
ファイルの引数（`--documents-file` など）を持つ入口 script が使う。入口 script ではないので、PEP 723 とロックは持たない。
設定ファイルは読まない。`symlinks` の設定が `follow` かは、`follow_outside` として受け取る（読むのは入口の責務である）。

- `requested_values`: 渡された値を合わせる。`requested_documents` は、文書を名指しする引数（`--documents`）に使う形
- `locate_all`: 値ごとに文書を決め、同じ実体を 1 件にまとめる。調べられない値は、理由とともに返す
- `sections_of`: 文書のすべての節

使う側が渡すもの

- 文書を読む関数。読んだ文書の型は問わない。使う側が既に読んだ文書を、使い回せるようにするためである
- [文書 ID]から文書のパスを決める関数。照会ごとに違う（[DLID 索引]の記録か、節の探索か）。決まらないときは `Unexamined`

このモジュールが持たないもの: 引数の登録（入口 script が行う）、[文書 ID]の解決、読んだ文書から結果を作ること。
"""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import markdown_files
import script_args
from document_reading import Problem
from markdown_reader import MarkdownDocument, is_dlid
from target_spec import (
    RealPaths,
    TargetSpecError,
    load_string_list_file,
    normalize_path,
)

#: 1 回に名指しできる文書の数
MAX_DOCUMENTS = 500

#: 名指しされた文書を調べられなかった理由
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


class Unexamined(Exception):
    """名指しされた文書を調べられない。照会は続ける。`reason` は `REASONS` の値。"""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


class NamedDocuments[D]:
    """名指しされた文書。確かめたパスの文書だけを読み、同じ実体は 1 回だけ読む。

    `read` は、パスの文書を読んで返す関数。読めなければ `Problem` を返す。
    """

    def __init__(
        self, root: Path, follow_outside: bool, read: Callable[[str], D | Problem]
    ) -> None:
        self._root = root
        self._follow_outside = follow_outside
        self._read = read
        self._real_paths = RealPaths(str(root))
        self._cache: dict[str, D] = {}

    def confirm(self, path: str) -> None:
        """プロジェクトルートの下の Markdown であることを確かめる。文書は読まない。"""
        check = markdown_files.check_path(self._root, path, self._follow_outside)
        if check.reason is None:
            return
        reason, state = CHECK_REASONS[check.reason]
        message = f"{state}: {path}"
        if check.actual_paths:
            message += f"（実際のパス: {', '.join(check.actual_paths)}）"
        raise Unexamined(reason, message)

    def entity(self, path: str) -> str:
        """実体を見分ける値。"""
        return self._real_paths.path(str(self._root / path))

    def read(self, path: str) -> D:
        entity = self.entity(path)
        if entity not in self._cache:
            document = self._read(path)
            if isinstance(document, Problem):
                raise Unexamined(UNREADABLE, f"文書を読めない: {document.describe()}")
            self._cache[entity] = document
        return self._cache[entity]

    def locate_by_path(self, value: str) -> str:
        """パスで名指しされた文書の、プロジェクトルートからのパス。文書は読まない。"""
        if value == "":
            raise Unexamined(NOT_FOUND, "空のパスが指定されている")
        self.confirm(value)
        return normalize_path(str(self._root), value)


@dataclass
class NamedDocument[D]:
    """名指しされた文書 1 件。`path` は最初に名指しされたパス、`requested` はこの文書を指した値（渡された順）。"""

    path: str
    document: D
    requested: list[str] = field(default_factory=list)


def locate_all[D](
    values: Iterable[str],
    documents: NamedDocuments[D],
    locate_by_id: Callable[[str], str],
) -> tuple[list[NamedDocument[D]], list[dict]]:
    """（名指しされた文書、調べられなかった指定）を、渡された順に返す。

    [DLID]の書式に合う値は[文書 ID]とみなし、`locate_by_id` でパスを決める。ほかはパスとみなす。同じ実体を指す
    2 つ目以降の値は、最初の値の文書にまとめる。調べられなかった指定は、`requested`・`reason`・`message` を持つ。
    """
    named: dict[str, NamedDocument[D]] = {}
    unexamined: list[dict] = []
    for value in values:
        locate = locate_by_id if is_dlid(value) else documents.locate_by_path
        try:
            path = locate(value)
            document = documents.read(path)
        except Unexamined as exc:
            unexamined.append(
                {"requested": value, "reason": exc.reason, "message": str(exc)}
            )
            continue
        entity = documents.entity(path)
        if entity not in named:
            named[entity] = NamedDocument(path, document)
        named[entity].requested.append(value)
    return list(named.values()), unexamined


def sections_of(document: MarkdownDocument) -> list[dict]:
    """文書のすべての節（見出しの出現順。`document.headings` と 1 対 1）。行は 1 始まりで、`end_line` の行を含む。"""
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


def requested_documents(values: Sequence[str], file: str | None) -> list[str]:
    """`--documents` と `--documents-file` で名指しされた文書の値。受理できないときは `TargetSpecError`。"""
    return requested_values(
        values,
        file,
        option="--documents",
        subject="文書",
        accepted="文書 ID かファイルのパス",
        limit=MAX_DOCUMENTS,
    )


def requested_values(
    values: Sequence[str],
    file: str | None,
    *,
    option: str,
    subject: str,
    accepted: str,
    limit: int | None = None,
) -> list[str]:
    """引数とファイルの値を合わせ、重なりを除いて返す（引数の値、ファイルの値の順）。文書は読まない。

    次のときは `TargetSpecError`: オプション名と値がつながった値がある、ファイルを受理できない、値が 1 つも無い、
    重なりを除いた値が `limit` 件を超える（`limit` が `None` なら上限は無い）。

    - `option`: 値を並べる引数の名前（`--documents` など）。ファイルの引数の名前は、これに `-file` を付けたものとする
    - `subject`・`accepted`: 失敗の説明に使う、指定するものの呼び名と、渡せる値
    """
    joined = [value for value in values if script_args.is_joined_option(value)]
    if joined:
        raise TargetSpecError(
            [script_args.joined_option_message(value) for value in joined]
        )
    file_option = f"{option}-file"
    values = list(values)
    if file is not None:
        values += load_string_list_file(file, file_option)
    values = list(dict.fromkeys(values))
    if not values:
        raise TargetSpecError(
            [
                f"{subject}が 1 つも指定されていない。`{option}` か `{file_option}` で、"
                f"{accepted}を渡す"
            ]
        )
    if limit is not None and len(values) > limit:
        raise TargetSpecError(
            [
                f"1 回に指定できる{subject}は {limit} 件までである（指定: {len(values)} 件）。"
                f"1 件も調べていない。{limit} 件以下に分けて呼ぶ"
            ]
        )
    return values
