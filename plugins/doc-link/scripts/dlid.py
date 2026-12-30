"""DLID の発行、発行時の衝突回避、複数の文書にまたがる DLID の重複の検出を持つ共通モジュール。

DES-008 §1 と REQ-002 D-075・D-029 の、発行と重複検出の部分と、DES-018 §4.1・REQ-008「DLID の発行」の新規候補の照合を
実装する。新規候補の照合は、DLID 付与操作（`embed-dlid`）と書き込まない発行（`issue-dlid`。FR-030）が共用する。
入口 script ではないので、PEP 723 とロックは持たない。DLID の書式（形式・固定プレフィックス・文字集合・長さ）と
認識は `markdown_reader` が持ち、ここでは再実装しない。

このモジュールが持たないもの（別の範囲）: 管理状態の全キーとの照合、原本の候補の判定・提示、再発行、
原本への書き込み、照合する文書を決める規則（`markdown_files` が持つ）。重複は報告するだけである。

仕様の解釈（設計書が値や形式を定めていない点）

- 発行は、指定された形式の値部分の文字数 × 5 ビットの `secrets.randbits` を、`markdown_reader` が定める文字集合で
  表し、その形式の固定プレフィックスを前置する。`issue_dlid` は既存の ID と照合せず、文書の内容・パス・
  タイトルから計算しない（D-030）。既存の ID との照合は `UniqueIssuer` が行う
- `UniqueIssuer` は、プロジェクトルートの下の Markdown（`markdown_files`）にある[DLID]と、同じ発行で採用した値とだけ
  照合する。[ToC 識別キー]・対象の指定・[文書スコープ]の記録を受け取らないので、それらで照合の範囲は変わらない。
  管理状態の[DLID]とは照合しない（文書に無い[DLID]は、衝突として扱わない）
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
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

import markdown_files
import target_spec
from document_reading import Problem, read_text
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

#: 発行した候補が既存の[DLID]と衝突したとき、引き直す回数の上限（DES-005 §2.1、D-076）
MAX_ISSUE_ATTEMPTS = 100


class IssuanceExhausted(Exception):
    """既存の[DLID]と衝突しない値を、引き直しの上限まで続けて発行できなかった。"""

    def __init__(self) -> None:
        super().__init__(
            f"既存の[DLID]と衝突しない値を {MAX_ISSUE_ATTEMPTS} 回続けて発行できなかった"
        )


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


def dlids_of(text: str) -> set[str]:
    """本文の[DLID]（frontmatter の `doc_link_id` と、見出しの行の末尾の[セクション ID]）の集合。"""
    document = read_document(text)
    found = {heading.section_id for heading in document.headings if heading.section_id}
    if document.frontmatter.doc_link_id:
        found.add(document.frontmatter.doc_link_id)
    return found


class UniqueIssuer:
    """既存の[DLID]と同じ値を発行しない。呼ぶたびに 1 つ発行する。

    - `issue`: 候補を 1 つ作る関数（形式は呼び出し側が決める）
    - `follow_outside`: 実体がプロジェクトルートの外にあるリンクも照合するか（設定 `symlinks` が `follow` か）

    照合する文書の一覧は、最初の候補を作る直前に作り、1 回だけ読む。発行が要らなければ、作らず、読まない。
    読めない文書とディレクトリは、照合から外して `warnings` に載せる。上限まで続けて衝突したときは
    `IssuanceExhausted` を送出する。
    """

    def __init__(
        self, root: str | Path, issue: Callable[[], str], follow_outside: bool
    ):
        self._root = Path(root)
        self._issue = issue
        self._follow_outside = follow_outside
        self._used: set[str] | None = None
        self._warnings: list[str] = []

    @property
    def warnings(self) -> tuple[str, ...]:
        """照合から外した文書・ディレクトリとその原因（最初の発行の後に確定する）。"""
        return tuple(self._warnings)

    def _build_used(self) -> set[str]:
        listed = markdown_files.list_markdown(self._root, self._follow_outside)
        for entry in listed.unreadable:
            self._warnings.append(
                f"{entry.path}: ディレクトリかリンクの先を読めないので、そこにある文書を照合から外した: "
                f"{entry.cause.strerror or entry.cause}"
            )
        used: set[str] = set()
        # 同じ実体にある[DLID]は同じなので、1 回だけ読む
        for path in target_spec.dedupe_by_entity(str(self._root), list(listed.paths)):
            text = read_text(self._root, path)
            if isinstance(text, Problem):
                self._warnings.append(f"{path}: 照合から外した: {text.reason}")
            else:
                used |= dlids_of(text)
        return used

    def __call__(self) -> str:
        if self._used is None:
            self._used = self._build_used()
        for _ in range(MAX_ISSUE_ATTEMPTS):
            candidate = self._issue()
            if candidate not in self._used:
                self._used.add(candidate)
                return candidate
        raise IssuanceExhausted()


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
