"""[内容ハッシュ]の算出（リファレンスリンクの定義の行と、見出しの行以外の HTML コメントを除く）と、title の記録語の形式判定を持つ共通モジュール。

DES-008 §3・DES-009 §1・DES-019 §8.2 と REQ-001 D-039 を実装する。入口 script ではないので、PEP 723 とロックは持たない。
文書の解析は `markdown_reader.read_document` の結果を使い、独自の正規表現でブロック構造を判定しない。

このモジュールが持たないもの（別タスクの範囲）: [正式な参照]の抽出、[ToC]との照合、原本への書き込み。

[内容ハッシュ]は、原文の UTF-8 バイト列の SHA-256 を小文字の 16 進 64 文字で表したもの。正規化はしない。
title に記録するのは、その先頭 12 文字（REQ-001 D-058）。title に書く値は `title_value`、記録との比較は
`record_matches` だけが行う。[ToC]・管理状態は 64 文字のままである。
文書全体はファイル全体（frontmatter を含む）、セクションは `Heading.start_line` から `Heading.section_end_line`
の直前までの原文を対象にする。

除く範囲は文書全体に対して 1 回だけ求め、文書とすべてのセクションの値を、同じ結果から求める。セクションごとに求めると、
同じ行の扱いが親と子のセクションで違うおそれがある。解析済みの文書から、必要な節の値だけを求めるときは
`ContentHashes` を使う。

除く範囲 1: リファレンスリンクの定義（DES-008 §3）

- 除くのは、リファレンスリンクの定義の行 `[start_line, end_line)` の全体である（行末の改行を含む）。
  [正式な参照]かどうか、title の有無、リンク先のスキームの有無を問わない。title が次の行に続く定義は、
  その行も `end_line` の内側なので除く
- 定義の前後の空行と、本文のリンク（インラインリンクの title を含む）は除かない
- 同じラベルの 2 つ目以降の定義は、`MarkdownDocument.references` に現れないので、除かない

除く範囲 2: 見出しの行以外の HTML コメント（DES-019 §8.2）

- `MarkdownDocument.comments` のうち、見出しの行に無いものの文字列を除く。何が書かれているかは見分けない
- コメントを除くと空行になる行は、改行ごと除き、直後に続く空行もすべて除く。空行の決まりは `markdown_reader.is_blank_line` が持つ。
  定義の行は空行でないので、そこで止まる
- 複数行のコメントは、改行も除かれて前後の文字がつながる。空行になるかは、つながった 1 行で決める。`文 <!-- a` と
  `b -->` の 2 行は、`文` が残るので、改行も直後の空行も除かない
- 文書の最後の行を改行ごと除き、その行が改行で終わっていないときは、残った最後の行の改行も除く
- 上の行の除き方は、`remove_comment_lines` として公開する。[充足の宣言]の書き込みが、宣言を消すときに使う
"""

import hashlib
import re
from collections.abc import Iterable, Sequence
from functools import cached_property

from markdown_reader import (
    Comment,
    Heading,
    MarkdownDocument,
    ReferenceDefinition,
    is_blank_line,
    read_document,
)

RECORD_LENGTH = 12
_RECORD_WORD_PATTERN = re.compile(r"[0-9a-f]{%d}" % RECORD_LENGTH)
_LINE_ENDS = ("\n", "\r")


def is_record_word(word: str | None) -> bool:
    """title に記録した[内容ハッシュ]の語か（12 桁の小文字 16 進。大文字は不可）。"""
    return word is not None and _RECORD_WORD_PATTERN.fullmatch(word) is not None


def title_value(content_hash: str) -> str:
    """[内容ハッシュ]（64 桁）から、title に書く値を得る。title に書く値は、この関数だけが決める（REQ-001 D-058）。"""
    return content_hash[:RECORD_LENGTH]


def record_matches(record: str | None, content_hash: str) -> bool:
    """title に記録した値が、[内容ハッシュ]（64 桁）と一致するか。記録なし（`None`）は一致しない。"""
    return record is not None and record == title_value(content_hash)


def read_recorded_hash(definition: ReferenceDefinition) -> str | None:
    """定義の title に記録した[内容ハッシュ]を返す。記録なしは `None`。"""
    word = definition.preceding_word
    return word if is_record_word(word) else None


def hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ContentHashes:
    """解析済みの文書 1 件の[内容ハッシュ]。値は、求められたものだけを計算する。

    除いた後の行は、最初に求められたときに 1 回だけ作り、文書とすべてのセクションで使う。
    """

    def __init__(self, document: MarkdownDocument) -> None:
        self._document = document

    @cached_property
    def _lines(self) -> list[str]:
        return _hashed_lines(self._document)

    def of_document(self) -> str:
        return _hash_lines(self._lines)

    def of_section(self, heading: Heading) -> str:
        """`heading`（この文書の見出し）のセクションの値。"""
        return _hash_lines(self._lines[heading.start_line : heading.section_end_line])


def document_content_hash(text: str) -> str:
    """文書全体の[内容ハッシュ]。"""
    return ContentHashes(read_document(text)).of_document()


def section_content_hashes(text: str) -> list[str]:
    """文書の見出しごと（出現順）のセクションの[内容ハッシュ]。"""
    document = read_document(text)
    hashes = ContentHashes(document)
    return [hashes.of_section(heading) for heading in document.headings]


def _hash_lines(lines: list[str]) -> str:
    return hash_bytes("".join(lines).encode("utf-8"))


def _hashed_lines(document: MarkdownDocument) -> list[str]:
    """文書の行ごとの、除いた後に残る文字列。行の数は変えない（除いた行は空の文字列）。"""
    lines = _without_comments(document)
    for definition in document.references:
        for index in range(definition.start_line, definition.end_line):
            lines[index] = ""
    return lines


def _without_comments(document: MarkdownDocument) -> list[str]:
    source = document.lines
    lines = list(source)
    comments = [comment for comment in document.comments if not comment.in_heading]
    # 後ろから除くと、同じ行の前のコメントの位置がずれない
    for comment in reversed(comments):
        head = lines[comment.start_line][: comment.start_column]
        tail = lines[comment.end_line][comment.end_column :]
        if comment.start_line == comment.end_line:
            lines[comment.start_line] = head + tail
            continue
        lines[comment.start_line] = head
        for index in range(comment.start_line + 1, comment.end_line):
            lines[index] = ""
        lines[comment.end_line] = tail

    comment_lines = [
        (first, end)
        for first, end in _joined_ranges(comments)
        if is_blank_line("".join(lines[first:end]))
    ]
    remove_comment_lines(lines, source, comment_lines)
    return lines


def remove_comment_lines(
    lines: list[str], source: Sequence[str], comment_lines: Iterable[tuple[int, int]]
) -> None:
    """コメントだけの行の範囲 `[開始, 終了)` と、直後に続く空行を、`lines` から除く（空の文字列にし、行の数は変えない）。

    `source` は、文書の原文の行である。[充足の宣言]の書き込みが、宣言を消す範囲と、書いた後の検証にも使う。同じ範囲で
    なければ、宣言を書いたり消したりしたときに、[内容ハッシュ]が変わるためである。
    """
    removed: set[int] = set()
    ends_with_comment = False
    for first, end in comment_lines:
        ends_with_comment = ends_with_comment or end == len(source)
        while end < len(source) and is_blank_line(source[end]):
            end += 1
        removed.update(range(first, end))
    for index in removed:
        lines[index] = ""

    # コメントの行は、前の行の改行とともに加わる。最後の行として加わったときは、その改行も除く
    if ends_with_comment and not source[-1].endswith(_LINE_ENDS):
        kept = next(
            (i for i in range(len(source) - 1, -1, -1) if i not in removed), None
        )
        if kept is not None:
            lines[kept] = lines[kept].rstrip("\r\n")


def _joined_ranges(comments: list[Comment]) -> list[tuple[int, int]]:
    """コメントを除くと 1 行につながる、行の範囲 `[開始, 終了)`。1 行のコメントでは、その行だけである。"""
    ranges: list[tuple[int, int]] = []
    for comment in comments:
        first, end = comment.start_line, comment.end_line + 1
        if ranges and first < ranges[-1][1]:
            first, end = ranges[-1][0], max(end, ranges[-1][1])
            ranges.pop()
        ranges.append((first, end))
    return ranges
