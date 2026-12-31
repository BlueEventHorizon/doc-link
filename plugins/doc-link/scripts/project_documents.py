"""プロジェクトルートの下の Markdown を読み、[DLID]の箇所を求める共通モジュール（何も書き込まない）。

DES-016 §4.2 の読み取りの部分と、DES-019 §8.4 を実装する。参照の検査（`link_check`）と節の探索（`section_lookup`）が、
同じ箇所を数えるように、文書を読んで箇所を求める処理をこの 1 か所に置く。入口 script ではないので、PEP 723 とロックは
持たない。設定ファイルは読まない。`symlinks` の設定が `follow` かは、`follow_outside` として受け取る（読むのは入口の
責務である）。

このモジュールが持たないもの: いつ一覧を作り、いつ全文を読むか（使う側が `list_paths`・`read_all` を呼ぶ）、箇所が
2 つ以上あるときの扱い、[DLID 索引]・[ToC]・[文書スコープ]の記録を読むこと。

決まり

- 文書は実体ごとに 1 回だけ読む。先に `read` で読んだ文書も、全文を読むときに使い回す
- 同じ実体に届くパスは、同じ箇所として数える。文書を読むパスと、結果に示すパスは、一覧で最初のパスとする
- 読めない文書とディレクトリは、失敗にせず、パスと原因を返して続ける
"""

import os
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import document_reading
import markdown_files
from content_hash import ContentHashes
from markdown_reader import MarkdownDocument, read_document
from satisfies import Declarations, read_declarations
from target_spec import RealPaths

KIND_DOCUMENT = "document"
KIND_SECTION = "section"


@dataclass(frozen=True)
class DlidLocation:
    """[DLID]の箇所。`line` は見出しの行（1 始まり）で、文書なら `None`。"""

    path: str
    kind: str
    line: int | None


class Document:
    """読めた文書。`path` は読むのに使ったパス。"""

    def __init__(self, path: str, text: str) -> None:
        self.path = path
        self.text = text
        self.parsed: MarkdownDocument = read_document(text)
        self.doc_id = self.parsed.frontmatter.doc_link_id

    @cached_property
    def source_bytes(self) -> bytes:
        return self.text.encode("utf-8")

    @cached_property
    def hashes(self) -> ContentHashes:
        """[内容ハッシュ]。求めた値だけを計算する。"""
        return ContentHashes(self.parsed)

    @cached_property
    def declarations(self) -> Declarations:
        """[充足の宣言]と、その誤り。求められたときに 1 回だけ読む。"""
        return read_declarations(self.parsed)


@dataclass(frozen=True)
class Place:
    """[DLID]の箇所と、それを読んだ文書。`heading` は見出しの添字で、文書なら `None`。"""

    entity: str
    document: Document
    heading: int | None

    @property
    def kind(self) -> str:
        return KIND_DOCUMENT if self.heading is None else KIND_SECTION


class ProjectDocuments:
    """1 回の処理の間に読んだ文書と、[DLID]の箇所。

    `paths_of` と `listed` は `list_paths` が、`places`・`unreadable_paths`・`searched_documents` は `read_all` が満たす。
    どちらも、呼ぶのは 1 回だけとする。

    - `paths_of`: 実体ごとの、一覧のパス（一覧の順）
    - `listed`: 一覧のすべてのパス
    - `places`: [DLID]ごとの箇所（一覧の順。1 つの文書の中では、文書、見出しの出現順）
    - `unreadable_paths`: 読めなかった文書に届く、一覧のすべてのパス
    - `searched_documents`: 読めた文書の数（同じ実体は 1）
    """

    def __init__(self, root: str | Path, follow_outside: bool) -> None:
        self._root = os.path.abspath(root)
        self._follow_outside = follow_outside
        self._real_paths = RealPaths(self._root)
        self._entities: dict[str, str] = {}
        self._documents: dict[str, Document | document_reading.Problem] = {}
        self.paths_of: dict[str, list[str]] = {}
        self.listed: frozenset[str] = frozenset()
        self.places: dict[str, list[Place]] = {}
        self.unreadable_paths: list[str] = []
        self.searched_documents = 0

    def entity(self, path: str) -> str:
        """パスの実体。同じ実体に届くパスでは、同じ値になる。"""
        if path not in self._entities:
            self._entities[path] = self._real_paths.path(os.path.join(self._root, path))
        return self._entities[path]

    def read(self, path: str) -> Document | document_reading.Problem:
        """文書 1 件。同じ実体を既に読んでいれば、その結果を返す。"""
        entity = self.entity(path)
        if entity not in self._documents:
            text = document_reading.read_text(Path(self._root), path)
            self._documents[entity] = (
                Document(path, text) if isinstance(text, str) else text
            )
        return self._documents[entity]

    def readable(self, path: str) -> Document | None:
        document = self.read(path)
        return document if isinstance(document, Document) else None

    def list_paths(self) -> list[dict]:
        """文書のパスの一覧を作る。文書は読まない。読めなかったディレクトリの、パスと原因を返す。"""
        listing = markdown_files.list_markdown(self._root, self._follow_outside)
        self.listed = frozenset(listing.paths)
        for path in listing.paths:
            self.paths_of.setdefault(self.entity(path), []).append(path)
        return [
            {"path": entry.path, "reason": f"ディレクトリを読めない: {entry.cause}"}
            for entry in listing.unreadable
        ]

    def read_all(self) -> list[dict]:
        """一覧の文書をすべて読み、[DLID]の箇所を求める。読めなかった文書の、パスと原因を返す。"""
        unreadable = []
        for entity, paths in self.paths_of.items():
            document = self.read(paths[0])
            if isinstance(document, document_reading.Problem):
                self.unreadable_paths.extend(paths)
                unreadable.append({"path": paths[0], "reason": document.reason})
                continue
            self.searched_documents += 1
            if document.doc_id is not None:
                self._add_place(document.doc_id, Place(entity, document, None))
            for index, heading in enumerate(document.parsed.headings):
                if heading.section_id is not None:
                    self._add_place(heading.section_id, Place(entity, document, index))
        return unreadable

    def _add_place(self, dlid: str, place: Place) -> None:
        self.places.setdefault(dlid, []).append(place)

    def locations(self, dlid: str) -> tuple[DlidLocation, ...]:
        """[DLID]のすべての箇所。並びは `places` と同じである。"""
        return tuple(
            DlidLocation(
                self.paths_of[place.entity][0],
                place.kind,
                None
                if place.heading is None
                else place.document.parsed.headings[place.heading].start_line + 1,
            )
            for place in self.places.get(dlid, ())
        )
