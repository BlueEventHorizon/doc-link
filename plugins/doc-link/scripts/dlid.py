"""DLID の発行、発行時の衝突回避、複数の文書にまたがる DLID の重複の検出を持つ共通モジュール。

DES-008 §1 と REQ-002 D-075・D-029 の、発行と重複検出の部分と、DES-005 §2.1 の新規候補の照合（D-076）を
実装する。新規候補の照合は、DLID 付与操作（`embed_plan`）と書き込まない発行（`issue-dlid`。FR-030）が共用する。
入口 script ではないので、PEP 723 とロックは持たない。DLID の書式（形式・固定プレフィックス・文字集合・長さ）と
認識は `markdown_reader` が持ち、ここでは再実装しない。

このモジュールが持たないもの（別の範囲）: 管理状態の全キーとの照合、原本の候補の判定・提示、再発行、
原本への書き込み、照合する文書の列挙（呼び出し側が `target_spec` で走査して渡す）。重複は報告するだけである。

仕様の解釈（設計書が値や形式を定めていない点）

- 発行は、指定された形式の値部分の文字数 × 5 ビットの `secrets.randbits` を、`markdown_reader` が定める文字集合で
  表し、その形式の固定プレフィックスを前置する。`issue_dlid` は既存の ID と照合せず、文書の内容・パス・
  タイトルから計算しない（D-030）。既存の ID との照合は `UniqueIssuer` が行う
- `UniqueIssuer` は、照合する[DLID]の集合を、最初の発行で初めて作る（発行が要らなければ照合専用の文書を
  読まない）。照合専用の文書が読めないときと、照合専用の文書を集める走査で読めなかったディレクトリは、
  失敗にせず `warnings` に載せる（照合から外れる）。管理状態の[DLID]とは照合しない（文書に無い[DLID]は、
  衝突として扱わない）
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
    """既存の[DLID]と同じ値を発行しない（D-076）。呼ぶたびに 1 つ発行する。

    - `issue`: 候補を 1 つ作る関数（形式は呼び出し側が決める）
    - `texts`: 照合する、読込み済みの文書（パス、本文）。DLID 付与操作の対象文書
    - `reserved_files`: 照合だけに読む文書のプロジェクトルート相対パス。`texts` にあるパスは読まない
    - `unreadable_dirs`: `reserved_files` を集める走査で読めなかったディレクトリ。配下の文書と照合できないことを
      `warnings` に載せる

    照合する集合は、最初の発行で初めて作る。上限まで続けて衝突したときは `IssuanceExhausted` を送出する。
    """

    def __init__(
        self,
        root: str | Path,
        issue: Callable[[], str],
        texts: Iterable[tuple[str, str]] = (),
        reserved_files: Iterable[str] = (),
        unreadable_dirs: Iterable[str] = (),
    ):
        self._root = Path(root)
        self._issue = issue
        self._texts = list(texts)
        self._reserved_files = list(reserved_files)
        self._unreadable_dirs = list(unreadable_dirs)
        self._used: set[str] | None = None
        self._warnings: list[str] = []

    @property
    def warnings(self) -> tuple[str, ...]:
        return tuple(self._warnings)

    def _build_used(self) -> set[str]:
        used: set[str] = set()
        for _, text in self._texts:
            used |= dlids_of(text)
        own = {path for path, _ in self._texts}
        for path in self._reserved_files:
            if path in own:
                continue
            try:
                used |= dlids_of((self._root / path).read_bytes().decode("utf-8"))
            except UnicodeDecodeError as exc:
                self._warnings.append(
                    f"{path}: UTF-8 として読めないので照合から外した: {exc}"
                )
            except OSError as exc:
                self._warnings.append(f"{path}: 読めないので照合から外した: {exc}")
        for path in self._unreadable_dirs:
            self._warnings.append(
                f"{path}: ディレクトリを読めないので、配下の文書を照合から外した"
            )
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
