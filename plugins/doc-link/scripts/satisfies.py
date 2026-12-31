"""[充足の宣言]（節が満たす節の[セクション ID]を並べた、HTML コメントの行）の書式の決まりを持つ共通モジュール。

DES-019 §8.3 と REQ-009「宣言の書式」を実装する。宣言を読むこと、宣言の行を作ること、確認の記録を作る・比べることを、
ここだけが持つ。入口 script ではないので、PEP 723 とロックは持たない。
コメントの位置は `markdown_reader.read_document` の結果を使うので、コードの中の例示は候補にならない。

節の[満たす先]か、決められない理由を決める処理（`satisfaction_of`）も、ここに 1 つだけ置く。節を探した結果は、使う側から
受け取る。このモジュールは、節を探す部品（`section_lookup`）に依存しない。

このモジュールが持たないもの（別の部品の範囲）: 節を探すこと、並んだ[DLID]が実在するか・節か文書かの確認、宣言を文書へ
書く位置、原本への書き込み。

中身が `satisfies:` で始まるコメントを、宣言の候補とする。書式と置き場が正しい候補だけを宣言とし、ほかは、誤りの種類と
ともに返す。例外にしない。

行番号は、`markdown_reader` と同じく、文書全体（frontmatter を含む）の 0 始まりである。

仕様の解釈（設計書が定めていない点）

- `satisfies:` と最初の項目の間、`<!--` と `satisfies:` の間の空白は、無くてもよい
- 項目の区切りは、半角空白とタブだけとする。ほかの空白（全角の空白など）で区切った候補は `invalid_format` になる
- 引用の中の複数行のコメントは、2 行目以降の先頭の `>` を、中身に含めずに候補かを決める
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass

from markdown_reader import (
    Comment,
    Heading,
    MarkdownDocument,
    is_blank_line,
    is_dlid,
)

#: 誤りの種類。複数に当たるときは、この順で最初のものとする
MULTIPLE = "multiple"
MISPLACED = "misplaced"
INVALID_FORMAT = "invalid_format"
FAULT_KINDS = (MULTIPLE, MISPLACED, INVALID_FORMAT)

_FAULT_DESCRIPTIONS = {
    MULTIPLE: "同じ節に、先に宣言がある",
    MISPLACED: "見出しの直後の、それだけの行に置かれていない",
    INVALID_FORMAT: "書式に合わない",
}

#: 宣言の誤りでない理由。節の代わりに[文書 ID]を渡したこと、[満たす先]に[文書 ID]を並べたこと
NOT_SECTION = "not_section"
DOCUMENT_ID = "document_id"

CONFIRMATION_LENGTH = 6
_CONFIRMATION_PATTERN = re.compile(r"[0-9a-f]{%d}" % CONFIRMATION_LENGTH)
_CANDIDATE_PATTERN = re.compile(r"<!--\s*(?:(?<=[\r\n])[\s>]*)?satisfies:")
_FORMAT_PATTERN = re.compile(r"<!--[ \t]*satisfies:[ \t]*(.*?)[ \t]*-->")
_SEPARATOR_PATTERN = re.compile(r"[ \t]+")


@dataclass(frozen=True)
class SatisfiedTarget:
    """[満たす先] 1 件。`confirmation` は確認の記録で、無ければ `None`（まだ確かめていない）。"""

    dlid: str
    confirmation: str | None = None


@dataclass(frozen=True)
class Declaration:
    """[充足の宣言] 1 件。`heading` は宣言を持つ節の見出し、`targets` は書かれた順の、重なりの無い並び。"""

    heading: Heading
    targets: tuple[SatisfiedTarget, ...]
    comment: Comment

    @property
    def line(self) -> int:
        """宣言の行（0 始まり）。"""
        return self.comment.start_line


@dataclass(frozen=True)
class DeclarationFault:
    """宣言にならない候補 1 件。`kind` は `FAULT_KINDS` の値、`heading` は属する節（最初の見出しより前なら `None`）。"""

    kind: str
    heading: Heading | None
    comment: Comment

    @property
    def line(self) -> int:
        """候補が始まる行（0 始まり）。"""
        return self.comment.start_line

    @property
    def text(self) -> str:
        """候補の文字列。"""
        return self.comment.text

    def describe(self) -> str:
        """誤りの説明（自然文）。行は 1 始まりで示す。"""
        return f"{self.line + 1} 行目: {_FAULT_DESCRIPTIONS[self.kind]}: {self.text}"


@dataclass(frozen=True)
class Declarations:
    """文書の宣言と誤り。どちらも出現の順である。"""

    declarations: tuple[Declaration, ...]
    faults: tuple[DeclarationFault, ...]

    def of_section(
        self, heading: Heading
    ) -> tuple[Declaration | None, tuple[DeclarationFault, ...]]:
        """`heading`（この文書の見出し）の節の宣言（無ければ `None`）と誤り。子の節のものは含まない。"""
        line = heading.start_line
        return (
            next((d for d in self.declarations if d.heading.start_line == line), None),
            tuple(
                fault
                for fault in self.faults
                if fault.heading is not None and fault.heading.start_line == line
            ),
        )


@dataclass(frozen=True)
class Satisfaction:
    """節 1 つの[満たす先]か、決められない理由。

    - `targets`: 書かれた順の[満たす先]。宣言が無ければ空。決められなければ `None`
    - `declaration`: `targets` を得た宣言。宣言が無いときと、決められないときは `None`
    - `reason`・`message`: 決められない理由と、その説明（自然文）。決まれば `None`
    """

    targets: tuple[SatisfiedTarget, ...] | None = None
    declaration: Declaration | None = None
    reason: str | None = None
    message: str | None = None


def confirmation_of(content_hash: str) -> str:
    """[内容ハッシュ]（64 桁）から、確認の記録を得る。title の記録（`content_hash.title_value`）とは別の値である。"""
    return content_hash[:CONFIRMATION_LENGTH]


def confirmation_matches(confirmation: str | None, content_hash: str) -> bool:
    """確認の記録が、[内容ハッシュ]（64 桁）と一致するか。記録なし（`None`）は一致しない。"""
    return confirmation is not None and confirmation == confirmation_of(content_hash)


def declaration_comment(targets: Iterable[SatisfiedTarget]) -> str:
    """宣言の行の文字列（改行と行の先頭の記号を含まない）。`targets` は 1 つ以上を渡す。"""
    items = (
        target.dlid
        if target.confirmation is None
        else f"{target.dlid}({target.confirmation})"
        for target in targets
    )
    return f"<!-- satisfies: {' '.join(items)} -->"


def read_declarations(document: MarkdownDocument) -> Declarations:
    """文書の宣言と、宣言にならない候補の誤りを返す。"""
    declarations: list[Declaration] = []
    faults: list[DeclarationFault] = []
    declared: set[int] = set()
    for comment in document.comments:
        if _CANDIDATE_PATTERN.match(comment.text) is None:
            continue
        heading = document.heading_at(comment.start_line)
        targets = _read_targets(comment)
        if heading is not None and heading.start_line in declared:
            kind = MULTIPLE
        elif heading is None or not _follows_heading(document, heading, comment):
            kind = MISPLACED
        elif targets is None:
            kind = INVALID_FORMAT
        else:
            declared.add(heading.start_line)
            declarations.append(Declaration(heading, targets, comment))
            continue
        faults.append(DeclarationFault(kind, heading, comment))
    return Declarations(tuple(declarations), tuple(faults))


def satisfaction_of(dlid: str, lookup) -> Satisfaction:
    """`dlid` の節の[満たす先]か、決められない理由を返す。`lookup` は、それを探した結果（`section_lookup.Lookup`）。

    節に誤りが 1 つでもあれば決められない。正しい宣言の後に 2 つ目がある（`multiple`）ときも、どちらを使うかが
    決まらない。誤りが 2 つ以上あれば、理由は最初の誤りの種類とし、説明にはすべてを書く。
    """
    located = lookup.located
    if located is None:
        return Satisfaction(reason=lookup.result, message=lookup.describe_failure(dlid))
    if located.heading is None:
        return Satisfaction(
            reason=NOT_SECTION,
            message=f"{dlid} は文書 ID である（{located.path}）。節のセクション ID を渡す",
        )
    declaration, faults = located.document.declarations.of_section(located.heading)
    if faults:
        described = "、".join(fault.describe() for fault in faults)
        return Satisfaction(
            reason=faults[0].kind,
            message=f"{located.path} の充足の宣言に誤りがある: {described}",
        )
    if declaration is None:
        return Satisfaction(targets=())
    return Satisfaction(targets=declaration.targets, declaration=declaration)


def _follows_heading(
    document: MarkdownDocument, heading: Heading, comment: Comment
) -> bool:
    """コメントの行にほかの文字もコメントも無く、見出しの行との間に空行しか無いか。"""
    lines = document.lines
    before = lines[comment.start_line][: comment.start_column]
    after = lines[comment.end_line][comment.end_column :]
    return (
        not comment.in_heading
        and is_blank_line(before + after)
        and all(map(is_blank_line, lines[heading.end_line : comment.start_line]))
    )


def _read_targets(comment: Comment) -> tuple[SatisfiedTarget, ...] | None:
    """候補の中身の[満たす先]の並び。書式に合わなければ `None`。同じ[DLID]は、最初の 1 つを使う。"""
    # `.` は `\r` にも一致するので、1 行に収まることは、行番号で確かめる
    match = _FORMAT_PATTERN.fullmatch(comment.text)
    if match is None or comment.start_line != comment.end_line:
        return None
    targets: dict[str, SatisfiedTarget] = {}
    for item in _SEPARATOR_PATTERN.split(match[1]):
        target = _read_target(item)
        if target is None:
            return None
        targets.setdefault(target.dlid, target)
    return tuple(targets.values())


def _read_target(item: str) -> SatisfiedTarget | None:
    dlid, opening, rest = item.partition("(")
    if not is_dlid(dlid):
        return None
    if not opening:
        return SatisfiedTarget(dlid)
    confirmation = rest.removesuffix(")")
    if confirmation == rest or _CONFIRMATION_PATTERN.fullmatch(confirmation) is None:
        return None
    return SatisfiedTarget(dlid, confirmation)
