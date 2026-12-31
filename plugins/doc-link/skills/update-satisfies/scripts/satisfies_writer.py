"""計画した[充足の宣言]だけを、利用者の文書へ書き、書いた後に検証するモジュール（update-satisfies だけが使う）。

DES-019 §9.2・§9.3 と REQ-009「書き込みの境界」を実装する。入口 script ではないので、PEP 723 とロックは持たない。
何を書くかは決めない。計画は `satisfies_plan`、宣言の書式は `satisfies`、権限の確認・直前の原文の照合・置き換え・
取り消しは `document_replace` が持つ。

決まり

- 書いた後の内容は、計画の原文（`DocumentPlan.source_bytes`）から作る。読み直した内容から作ると、計画の後の編集を
  見つけられない
- 1 つの文書の失敗で止めない。書き終えた文書は戻さない
- 宣言を消す範囲は、[内容ハッシュ]から除く範囲と同じである。`content_hash.remove_comment_lines` を使い、ここでは
  判定しない
- 検証は、書いた後の文書を解析し直して行う。書いた文字列どうしを比べるだけでは、宣言として読めない誤りを見つけられない
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

import document_replace
import state_store
from content_hash import remove_comment_lines
from markdown_reader import Heading, is_blank_line
from project_documents import Document
from satisfies import Declaration
from satisfies_plan import DocumentPlan, SectionPlan

SKILL_NAME = "update-satisfies"
TEMP_PREFIX = "update_satisfies_"
WHOLE_DOCUMENT = "文書全体"

_LINE_END = re.compile(r"\r\n|\r|\n")


@dataclass(frozen=True)
class Written:
    """検証を通った節 1 つ。`line` は、書いた後の宣言の行（1 始まり）で、消したら `None`。

    `before` と `after` は、前と後の宣言の文字列で、無ければ `None`。
    """

    section_id: str | None
    path: str
    line: int | None
    before: str | None
    after: str | None


@dataclass(frozen=True)
class DocumentFailure:
    """書けなかった文書。`reverted` は、書いた後に元へ戻したか。書いていなければ `None`。"""

    path: str
    reason: str
    reverted: bool | None = None


@dataclass(frozen=True)
class WriteResult:
    written: tuple[Written, ...]
    failed: tuple[DocumentFailure, ...]


def apply_plan(root: str | Path, documents: Iterable[DocumentPlan]) -> WriteResult:
    """計画を、文書ごとに書いて検証する。"""
    written: list[Written] = []
    failed: list[DocumentFailure] = []
    for plan in documents:
        outcome = _write_document(Path(root), plan)
        if isinstance(outcome, DocumentFailure):
            failed.append(outcome)
        else:
            written.extend(outcome)
    return WriteResult(tuple(written), tuple(failed))


def _write_document(root: Path, plan: DocumentPlan) -> list[Written] | DocumentFailure:
    target = root / plan.path
    temp = {
        "temp_dir": root.joinpath(*state_store.TEMP_ROOT, SKILL_NAME),
        "temp_prefix": TEMP_PREFIX,
    }
    data = render(plan)
    if target.exists() and not document_replace.is_writable(target):
        return DocumentFailure(plan.path, "書き込み権限が無い（読み取り専用）")
    try:
        document_replace.replace_if_unchanged(target, data, plan.source_bytes, **temp)
    except document_replace.DocumentChanged:
        return DocumentFailure(
            plan.path,
            "計画した後に文書が変更された（利用者の編集を上書きしないので書かない）",
        )
    except OSError as exc:
        return DocumentFailure(plan.path, f"書き込めない: {exc}")

    try:
        problems = verify(plan, data, target.read_bytes())
    except OSError as exc:
        problems = [(WHOLE_DOCUMENT, f"書き込み後の文書を読み直せない: {exc}")]
    if problems:
        result = document_replace.revert_document(
            target, plan.source_bytes, data, **temp
        )
        causes = "; ".join(f"{location}: {cause}" for location, cause in problems)
        return DocumentFailure(
            plan.path,
            f"書き込み後の検証を通らない: {causes}。{result.outcome}",
            reverted=result.status == document_replace.REVERTED,
        )

    after = Document(plan.path, data.decode("utf-8"))
    return [
        Written(
            section.heading.section_id,
            plan.path,
            None if declaration is None else declaration.line + 1,
            section.before_text,
            None if declaration is None else declaration.comment.text,
        )
        for section, declaration in zip(
            plan.sections, _planned_declarations(plan, after), strict=True
        )
    ]


# --- 書く内容 -------------------------------------------------------------------


def render(plan: DocumentPlan) -> bytes:
    """原文の、計画した宣言だけを書き換えた内容。ほかの行と改行は、原文のまま残る。"""
    source = plan.document.parsed.lines
    lines = list(source)
    # 消すことと置き換えることは、行の数を変えないので、加える位置がずれない
    remove_comment_lines(
        lines,
        source,
        [
            _line_range(section.before)
            for section in plan.sections
            if section.before is not None and not section.targets
        ],
    )
    additions = []
    for section in plan.sections:
        if not section.targets:
            continue
        if section.before is None:
            additions.append((_insert_position(source, section.heading), section))
            continue
        comment = section.before.comment
        line = lines[comment.start_line]
        lines[comment.start_line] = (
            line[: comment.start_column]
            + section.after_text
            + line[comment.end_column :]
        )
    # 後ろの位置から加える。前に加えた行で、後の位置がずれないようにするためである
    for position, section in sorted(
        additions, key=lambda addition: addition[0], reverse=True
    ):
        _insert(lines, position, source, section)
    return "".join(lines).encode("utf-8")


def _line_range(declaration: Declaration) -> tuple[int, int]:
    return declaration.line, declaration.line + 1


def _insert_position(source: Sequence[str], heading: Heading) -> int:
    """見出しの後の、最初の空行でない行。節に見出しと空行のほかが無ければ、節の範囲の終わり。"""
    position = heading.end_line
    while position < heading.section_end_line and is_blank_line(source[position]):
        position += 1
    return position


def _insert(
    lines: list[str], position: int, source: Sequence[str], section: SectionPlan
) -> None:
    prefix = _continuation_prefix(source[section.heading.start_line], section.heading)
    line = prefix + section.after_text
    line_end = _line_end(source, section.heading)
    if position < len(lines):
        lines[position:position] = [line + line_end, prefix.rstrip() + line_end]
    elif lines[-1].endswith(("\n", "\r")):
        lines.append(line + line_end)
    else:
        # 改行で終わっていない文書は、書いた後も改行で終わらせない
        lines.append(line_end + line)


def _continuation_prefix(first_line: str, heading: Heading) -> str:
    """見出しを含む引用とリストを続けるための、行の先頭の文字列。

    見出しの記号（下線の形の見出しでは、見出しの文字）より前の文字のうち、`>` と空白はそのまま、ほかは空白にする。
    """
    if heading.end_line - heading.start_line == 1:
        before = first_line[: first_line.index("#")]
    else:
        # 見出しの文字は、行の終わりまで続く。解析器が文字を替えることがあるので、文字列でなく長さで求める
        text = heading.text.split("\n")[0].strip()
        before = first_line[: len(first_line.rstrip()) - len(text)]
        # 全角の空白などは、解析器が除くが、引用とリストの記号の一部ではなく、見出しの文字である
        before = re.split(r"[^\S \t]", before, maxsplit=1)[0]
    return "".join(char if char in "> \t" else " " for char in before)


def _line_end(source: Sequence[str], heading: Heading) -> str:
    """見出しの行の改行。無ければ文書の最初の改行、それも無ければ `\\n`。"""
    for line in (source[heading.start_line], source[0]):
        found = _LINE_END.search(line)
        if found is not None:
            return found[0]
    return "\n"


# --- 書いた後の検証 --------------------------------------------------------------


def verify(plan: DocumentPlan, data: bytes, current: bytes) -> list[tuple[str, str]]:
    """読み直した内容 `current` を、作った内容 `data` と、書く前の文書に照らす。（箇所、違い）を返す。空なら合格。"""
    if current != data:
        return [(_first_difference(data, current), "書いた内容と違う")]
    before = plan.document
    after = Document(plan.path, current.decode("utf-8"))
    if _outline(before) != _outline(after):
        # 節の対応が決まらないので、節ごとの比較はできない
        return [("見出し", "見出しの並びかセクション ID が、書く前と違う")]
    return [
        *_verify_planned(plan, after),
        *_verify_the_rest(plan, before, after),
        *_verify_other_declarations(plan, before, after),
        *_verify_hashes(before, after),
    ]


def _first_difference(expected: bytes, current: bytes) -> str:
    pairs = zip(expected.splitlines(keepends=True), current.splitlines(keepends=True))
    for number, (left, right) in enumerate(pairs, 1):
        if left != right:
            return f"{number} 行目"
    return WHOLE_DOCUMENT


def _outline(document: Document) -> list[tuple[int, str, str | None]]:
    return [
        (heading.level, heading.text, heading.section_id)
        for heading in document.parsed.headings
    ]


def _planned_indexes(plan: DocumentPlan) -> list[int]:
    """計画した節の見出しの添字（計画の順）。見出しの並びは、書く前と後で同じである。"""
    headings = plan.document.parsed.headings
    return [headings.index(section.heading) for section in plan.sections]


def _planned_declarations(
    plan: DocumentPlan, document: Document
) -> list[Declaration | None]:
    """計画した節の、`document`（書く前か後の文書）での宣言。"""
    headings = document.parsed.headings
    return [
        document.declarations.of_section(headings[index])[0]
        for index in _planned_indexes(plan)
    ]


def _location(document: Document, index: int) -> str:
    return f"{document.parsed.headings[index].start_line + 1} 行目の節"


def _verify_planned(plan: DocumentPlan, after: Document) -> list[tuple[str, str]]:
    problems = []
    for index, section in zip(_planned_indexes(plan), plan.sections, strict=True):
        declaration, faults = after.declarations.of_section(
            after.parsed.headings[index]
        )
        targets = () if declaration is None else declaration.targets
        if targets != section.targets or faults:
            problems.append(
                (_location(after, index), "充足の宣言が、計画のとおりに読めない")
            )
    return problems


def _without_planned(plan: DocumentPlan, document: Document) -> bytes:
    """計画した節の宣言の行と、直後の空行を除いた内容。"""
    lines = list(document.parsed.lines)
    remove_comment_lines(
        lines,
        document.parsed.lines,
        [
            _line_range(declaration)
            for declaration in _planned_declarations(plan, document)
            if declaration is not None
        ],
    )
    return "".join(lines).encode("utf-8")


def _verify_the_rest(
    plan: DocumentPlan, before: Document, after: Document
) -> list[tuple[str, str]]:
    old, new = _without_planned(plan, before), _without_planned(plan, after)
    if old == new:
        return []
    location = _first_difference(old, new)
    if location != WHOLE_DOCUMENT:
        location = f"計画した宣言を除いた {location}"
    return [(location, "充足の宣言と前後の空行のほかが、書く前と違う")]


def _verify_other_declarations(
    plan: DocumentPlan, before: Document, after: Document
) -> list[tuple[str, str]]:
    planned = set(_planned_indexes(plan))
    old, new = _candidates(before), _candidates(after)
    return [
        (
            WHOLE_DOCUMENT if index is None else _location(after, index),
            "計画にない節の充足の宣言が、書く前と違う",
        )
        for index in (None, *range(len(after.parsed.headings)))
        if index not in planned and old.get(index) != new.get(index)
    ]


def _candidates(document: Document) -> dict[int | None, list[tuple[str | None, str]]]:
    """節の見出しの添字ごとの、宣言と、宣言にならない候補の（誤りの種類、文字列）。最初の見出しより前は `None`。"""
    indexes = {
        heading.start_line: index
        for index, heading in enumerate(document.parsed.headings)
    }
    found: dict[int | None, list[tuple[str | None, str]]] = {}
    for declaration in document.declarations.declarations:
        index = indexes[declaration.heading.start_line]
        found.setdefault(index, []).append((None, declaration.comment.text))
    for fault in document.declarations.faults:
        index = None if fault.heading is None else indexes[fault.heading.start_line]
        found.setdefault(index, []).append((fault.kind, fault.text))
    return found


def _verify_hashes(before: Document, after: Document) -> list[tuple[str, str]]:
    problems = []
    if before.hashes.of_document() != after.hashes.of_document():
        problems.append((WHOLE_DOCUMENT, "文書の内容ハッシュが、書く前と違う"))
    headings = zip(before.parsed.headings, after.parsed.headings, strict=True)
    for index, (old, new) in enumerate(headings):
        if before.hashes.of_section(old) != after.hashes.of_section(new):
            problems.append(
                (_location(after, index), "節の内容ハッシュが、書く前と違う")
            )
    return problems
