"""[DLID]から、それが指す節か文書の所在・原文・今の[内容ハッシュ]を得る共通モジュール（何も書き込まない）。

DES-019 §8.4 と REQ-009「節の探し方と結果の返し方」を実装する。入口 script ではないので、PEP 723 とロックは持たない。
設定ファイルは読まない。`symlinks` の設定が `follow` かは、`follow_outside` として受け取る（読むのは入口の責務である）。

このモジュールが持たないもの（別の部品の範囲）: 文書を読んで[DLID]の箇所を求めること（`project_documents`）、
[充足の宣言]を読むこと（`satisfies`）、パスで名指しされた文書を決めること。

決まり

- 作るたびに、[プロジェクトルートの下の Markdown]の現物をすべて読む。[DLID 索引]・[ToC]・[文書スコープ]の記録は
  読まない。書いた直後の文書を見落とさないためである
- 2 か所以上にあるときは、1 つを選ばず、すべての箇所を返す
- [DLID]の書式に合わない値も、どこにも無いので `not_found` とする。例外にしない
- 結果は、読めた範囲についてのものである。読めなかった文書とディレクトリは `unsearched_documents` が持つ
"""

from dataclasses import dataclass
from pathlib import Path

from document_reading import Problem
from markdown_reader import Heading
from project_documents import (
    KIND_DOCUMENT,
    KIND_SECTION,
    DlidLocation,
    Document,
    ProjectDocuments,
)

RESULT_FOUND = "found"
RESULT_NOT_FOUND = "not_found"
RESULT_DUPLICATED = "duplicated"


@dataclass(frozen=True)
class Located:
    """1 か所に決まった節か文書。

    `document` は読んだ文書（解析の結果を含む）、`heading` はその中の見出しで、文書なら `None`。使う側が、同じ文書を
    読み直さずに済むようにするためである。行は 1 始まりで、`end_line` はその行を含む。文書の範囲は、文書の全体である。
    """

    path: str
    document: Document
    heading: Heading | None

    @property
    def kind(self) -> str:
        return KIND_DOCUMENT if self.heading is None else KIND_SECTION

    @property
    def heading_text(self) -> str | None:
        """末尾の[セクション ID]を除いた見出し。文書なら `None`。"""
        return None if self.heading is None else self.heading.text_without_id

    @property
    def start_line(self) -> int:
        return 1 if self.heading is None else self.heading.start_line + 1

    @property
    def end_line(self) -> int:
        if self.heading is None:
            return len(self.document.parsed.lines)
        return self.heading.section_end_line

    @property
    def content(self) -> str:
        """範囲の原文（子の節を含む）。改行も含めて、読んだままである。"""
        return "".join(self.document.parsed.lines[self.start_line - 1 : self.end_line])

    def content_hash(self) -> str:
        """今の[内容ハッシュ]。呼ばれたときに、この節か文書の値だけを計算する。"""
        hashes = self.document.hashes
        if self.heading is None:
            return hashes.of_document()
        return hashes.of_section(self.heading)


@dataclass(frozen=True)
class Lookup:
    """[DLID] 1 つを探した結果。

    - `result`: `RESULT_FOUND`・`RESULT_NOT_FOUND`・`RESULT_DUPLICATED` のどれか
    - `located`: `RESULT_FOUND` のときの所在。ほかでは `None`
    - `locations`: すべての箇所。`RESULT_DUPLICATED` では 2 つ以上、`RESULT_NOT_FOUND` では空
    """

    result: str
    located: Located | None = None
    locations: tuple[DlidLocation, ...] = ()

    def describe_failure(self, dlid: str) -> str | None:
        """1 か所に決まらない理由の説明（自然文）。決まっていれば `None`。"""
        if self.result == RESULT_FOUND:
            return None
        if self.result == RESULT_NOT_FOUND:
            return f"{dlid} は、プロジェクトルートの下の Markdown のどこにも無い"
        places = "、".join(
            f"{place.path}（文書 ID）"
            if place.line is None
            else f"{place.path}:{place.line}"
            for place in self.locations
        )
        return f"{dlid} が 2 か所以上にある: {places}"


class SectionLookup:
    """プロジェクトの現物を 1 回読み、[DLID]を何度でも探す。

    `unsearched_documents` は、読めなかったディレクトリと文書の、`path` と `reason` の一覧である。
    """

    def __init__(self, root: str | Path, *, follow_outside: bool) -> None:
        self._project = ProjectDocuments(root, follow_outside)
        self.unsearched_documents: list[dict] = [
            *self._project.list_paths(),
            *self._project.read_all(),
        ]

    @property
    def warnings(self) -> list[str]:
        """読めなかった文書があるときの、呼び出し元への警告（自然文）。無ければ空。"""
        if not self.unsearched_documents:
            return []
        return [
            f"読めなかった文書かディレクトリが {len(self.unsearched_documents)} 件ある（パスと原因は結果ファイルの "
            "`unsearched_documents`）。見つからない DLID は、そこにある可能性がある。"
            "1 か所に決まった DLID も、そこに重複がある可能性がある"
        ]

    def read(self, path: str) -> Document | Problem:
        """パスの文書。作ったときに読んだ文書を使い回し、同じ実体を読み直さない。読めなければ `Problem`。"""
        return self._project.read(path)

    def find(self, dlid: str) -> Lookup:
        locations = self._project.locations(dlid)
        if not locations:
            return Lookup(RESULT_NOT_FOUND)
        if len(locations) > 1:
            return Lookup(RESULT_DUPLICATED, locations=locations)
        (place,) = self._project.places[dlid]
        document = place.document
        heading = (
            None if place.heading is None else document.parsed.headings[place.heading]
        )
        located = Located(locations[0].path, document, heading)
        return Lookup(RESULT_FOUND, located, locations)
