"""DLID の発行と、複数の文書にまたがる DLID の重複の検出を持つ共通モジュール。

DES-008 §1 と REQ-002 D-075・D-029 の、発行と重複検出の部分を実装する。入口 script ではないので、PEP 723 と
ロックは持たない。DLID の書式（形式・固定プレフィックス・文字集合・長さ）と認識は `markdown_reader` が持ち、
ここでは再実装しない。

このモジュールが持たないもの（別タスクの範囲）: 管理状態の全キーとの照合、原本の候補の判定・提示、再発行、
原本への書き込み、発行時の衝突回避（`embed_plan`）。重複は報告するだけである。

仕様の解釈（設計書が値や形式を定めていない点）

- 発行は、指定された形式の値部分の文字数 × 5 ビットの `secrets.randbits` を、`markdown_reader` が定める文字集合で
  表し、その形式の固定プレフィックスを前置する。このモジュールは既存の ID と照合せず、文書の内容・パス・
  タイトルから計算しない（D-030）
- [DLID]として扱う箇所は、frontmatter の `doc_link_id` と、見出しの行の末尾の語（`Heading.section_id`）だけである。
  リンクの title の[DLID]は含めない
- [文書 ID]と[セクション ID]は同じ[DLID]の空間にあるものとして扱う（D-029 は「同じ[DLID]（文書の ID または
  セクションの ID）が複数の箇所にある」と定める）。文書の ID と見出しの ID が同じ値でも重複として報告する
- 同じ文書の中の複数の見出しが同じ[DLID]を持つ場合も重複として報告する。同じパスの文書が入力に複数回現れたとき
  は、別の文書として数える
- 文書の ID の位置の `line` は `None` にする（frontmatter の中の位置は読取りの結果が持たない）。見出しの `line` は
  見出しの開始行（0 始まり）である
"""

import secrets
from collections.abc import Iterable
from dataclasses import dataclass

from markdown_reader import (
    CROCKFORD_ALPHABET,
    DEFAULT_DLID_FORMAT,
    DLID_FORMATS,
    is_dlid,
    read_document,
)

#: Crockford Base32 の 1 文字が表すビット数
BITS_PER_CHAR = 5

KIND_DOCUMENT = "document"
KIND_SECTION = "section"


def issue_dlid(dlid_format: str = DEFAULT_DLID_FORMAT) -> str:
    """指定した形式（`markdown_reader.DLID_FORMATS` の名前）の DLID を、暗号論的乱数から 1 つ発行する。"""
    if dlid_format not in DLID_FORMATS:
        raise ValueError(f"DLID の形式として定義されていない: {dlid_format}")
    prefix, length = DLID_FORMATS[dlid_format]
    number = secrets.randbits(length * BITS_PER_CHAR)
    chars = []
    for _ in range(length):
        chars.append(CROCKFORD_ALPHABET[number & 0x1F])
        number >>= BITS_PER_CHAR
    value = prefix + "".join(reversed(chars))
    if not is_dlid(value):
        raise RuntimeError(f"発行した値が DLID の形式を満たさない: {value}")
    return value


@dataclass(frozen=True)
class DlidLocation:
    """[DLID]のある箇所。`kind` は `document`（doc_link_id）か `section`（見出しの末尾の語）。"""

    path: str
    kind: str
    line: int | None
    heading_text: str | None


@dataclass(frozen=True)
class DuplicateDlid:
    dlid: str
    locations: tuple[DlidLocation, ...]


def find_duplicates(documents: Iterable[tuple[str, str]]) -> list[DuplicateDlid]:
    """（パス、本文）の組から、複数の箇所にある[DLID]を、該当するすべての箇所を添えて返す。

    返す順は、[DLID]の昇順。箇所は入力の順と見出しの出現順。
    """
    found: dict[str, list[DlidLocation]] = {}
    for path, text in documents:
        document = read_document(text)
        doc_id = document.frontmatter.doc_link_id
        if doc_id is not None:
            found.setdefault(doc_id, []).append(
                DlidLocation(
                    path=path, kind=KIND_DOCUMENT, line=None, heading_text=None
                )
            )
        for heading in document.headings:
            if heading.section_id is not None:
                found.setdefault(heading.section_id, []).append(
                    DlidLocation(
                        path=path,
                        kind=KIND_SECTION,
                        line=heading.start_line,
                        heading_text=heading.text,
                    )
                )
    return [
        DuplicateDlid(dlid=dlid, locations=tuple(locations))
        for dlid, locations in sorted(found.items())
        if len(locations) > 1
    ]
