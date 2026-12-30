"""対象の文書の参照を、プロジェクトルートの下の Markdown の全体から参照先を探して照合する共通モジュール（何も書き込まない）。

DES-016 §4.2・§4.3 を実装する。参照の検査・索引の構築・参照の書き直しが、同じ結果を使う。入口 script ではないので、
PEP 723 とロックは持たない（使う script が宣言する）。設定ファイルは読まない。`symlinks` の設定が `follow` かは、
`follow_outside` として受け取る（読むのは入口の責務である）。

照合の順序

1. 対象の文書を読み、リンクを集める。title に[DLID]のあるリンクも、URL でないリンクも無ければ、ここで終える
2. プロジェクトルートの下の Markdown のパスの一覧を作る
3. [正式な参照]でないリンクを、参照元に届くすべてのパスを起点にして確かめる
4. [正式な参照]か検出事項が 1 件以上あれば、一覧の文書をすべて読み、[DLID]と箇所の対応を作る
5. [正式な参照]の種別を、対応から 1 件ずつ決める

一覧と全文の読み取りは、起動ごとに 1 回だけである。文書は実体ごとに 1 回だけ読み、対象の文書を読んだ内容も使い回す。

決まり

- 結果は、対象の範囲と[ToC 識別キー]に依らない。変わるのは `source_path`（渡された対象のパス）だけである
- 参照先を決めるのは[DLID]である。リンク先のパスの近くを先に探さない。先に探すと、同じ重複が、置き場所によって
  一致にも重複にもなる
- 公開する結果の行は、すべて 1 始まりとする
- 同じ実体に届くパスは、同じ箇所として数える。文書を読むパスと、結果に示すパスは、一覧で最初のパスとする
- フラグメントが空（`b.md#`）のときは、フラグメントが無いものとして扱う
- `unreadable_files` は、リンク先のパスのディレクトリの直下の文書だけとする。配下まで含めると、浅いディレクトリでは
  探した範囲の全体（`unsearched_documents`）と同じになる
"""

import os
import posixpath
import unicodedata
from dataclasses import dataclass, field, replace
from functools import cached_property
from pathlib import Path

import content_hash
import definition_position
import document_reading
import link_anchor
import markdown_files
import scope_registry
from definition_position import DefinitionPosition, Span
from markdown_reader import MarkdownDocument, find_dlid_at_end, read_document
from references import FormalReference, extract_from_document
from target_spec import PathMembership, RealPaths, is_markdown

CATEGORY_DUPLICATE = "duplicate"
CATEGORY_UNRESOLVED = "unresolved"
CATEGORY_MISSING_SECTION = "missing_section"
CATEGORY_ABSENT = "absent"
CATEGORY_PATH_MISMATCH = "path_mismatch"
CATEGORY_FRAGMENT_MISMATCH = "fragment_mismatch"
CATEGORY_LINK_WITHOUT_DLID = "link_without_dlid"
CATEGORY_INLINE_LINK_WITH_DLID = "inline_link_with_dlid"

#: [正式な参照]の種別
FORMAL_CATEGORIES = frozenset(
    {
        CATEGORY_DUPLICATE,
        CATEGORY_UNRESOLVED,
        CATEGORY_MISSING_SECTION,
        CATEGORY_ABSENT,
        CATEGORY_PATH_MISMATCH,
        CATEGORY_FRAGMENT_MISMATCH,
    }
)

UNRESOLVED_OUTSIDE_ROOT = "outside_root"
UNRESOLVED_NOT_MARKDOWN = "not_markdown"

ABSENT_DIRECTORY_MISSING = "directory_missing"
ABSENT_NOT_DIRECTORY = "not_directory"
ABSENT_DIRECTORY_UNREADABLE = "directory_unreadable"
ABSENT_NOT_FOUND = "not_found"

TITLE_FRAGMENT_UNRESOLVED = "fragment_unresolved"
TITLE_HEADING_WITHOUT_DLID = "heading_without_dlid"

TARGET_DOCUMENT = "document"
TARGET_SECTION = "section"

_UNREADABLE_LINK_PATH = (
    "リンク先のパスを確かめられない: 途中のディレクトリか、リンクの指す先を読めない"
)


@dataclass(frozen=True)
class DlidLocation:
    """[DLID]の箇所。`line` は見出しの行で、文書なら `None`。"""

    path: str
    kind: str
    line: int | None


@dataclass(frozen=True)
class SameNameHeading:
    """指した見出しと同名の、ほかの見出し。"""

    line: int
    anchor: str
    section_id: str | None


@dataclass(frozen=True)
class AnchorAfter:
    """リンク先のパスを直した後の、フラグメントの照合。合わず、アンカーも決まらないとき、`anchor` は `None`。"""

    matches: bool
    anchor: str | None


@dataclass(frozen=True)
class Evidence:
    """検出事項 1 件の判定材料。

    - `definition`: リンク定義の位置（行は 1 始まりに直してある）。インラインリンクは `None`
    - `source_bytes`: 照合したときの、参照元の原文
    - `dlid_locations`: 参照先の[DLID]の箇所。参照先の[DLID]が決まらなければ空
    - `anchor_after`: パスの不一致だけが持つ
    - `relative_path`: 書く相対パス。パスの不一致と、リンク先のパスが実際の名前と大文字小文字だけ違うリンク定義が持つ。
      パスの不一致の `None` は、1 つに決まらないことを表す
    - `candidate_paths`: 参照先か現在のパスか書くパスが決まらないときの、パスの候補。title に[DLID]の無いリンク定義は、
      `relative_path` が `None` でも、これが空なら、書くパスが無い（今のパスのままでよい）
    """

    definition: DefinitionPosition | None
    source_bytes: bytes
    dlid_locations: tuple[DlidLocation, ...] = ()
    same_name_headings: tuple[SameNameHeading, ...] = ()
    anchor_after: AnchorAfter | None = None
    relative_path: str | None = None
    candidate_paths: tuple[str, ...] = ()


@dataclass
class CheckResult:
    """照合の結果。`findings` と `evidence` は同じ並びで、同じ添字が同じ検出事項を表す。

    `searched_documents` は、参照先を探すために読んだ文書の数（同じ実体は 1、探さなければ 0）である。
    """

    findings: list[dict] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    matched: list[dict] = field(default_factory=list)
    unverified_links: list[dict] = field(default_factory=list)
    duplicate_definitions: list[dict] = field(default_factory=list)
    unsearched_documents: list[dict] = field(default_factory=list)
    unreadable_scopes: list[dict] = field(default_factory=list)
    unreadable_documents: list[dict] = field(default_factory=list)
    documents_without_id: list[str] = field(default_factory=list)
    searched_documents: int = 0

    @property
    def warnings(self) -> list[str]:
        """利用者へ示す警告。件数と直し方だけを持つ。全件は、この結果の同じ名前の項目を、呼び出し側が明細ファイルに書く。"""
        texts = (
            (
                self.documents_without_id,
                "[文書 ID]の無い文書がある（{}。パスは明細ファイルの `documents_without_id`）。その文書を指すリンクは検出できず、"
                "title に書く値も示せないので、参照の検査は不完全である",
            ),
            (
                self.unsearched_documents,
                "参照先を探すときに読めなかった文書かディレクトリがある（{}。パスと原因は明細ファイルの `unsearched_documents`）。"
                "そこにある DLID は、見つからないものとして扱った",
            ),
            (
                self.unreadable_scopes,
                "読めない文書スコープの記録がある（{}。キーと原因は明細ファイルの `unreadable_scopes`）。"
                "記録を直せば、複数のパスで届く参照先の、現在のパスが決まることがある",
            ),
            (
                self.duplicate_definitions,
                "同じラベルのリンク定義が、1 つの文書に 2 つ以上ある（使われない 2 つ目以降が {}。位置は"
                "明細ファイルの `duplicate_definitions`）。不要なリンク定義を消すか、別のラベルに変える",
            ),
        )
        return [text.format(f"{len(items)} 件") for items, text in texts if items]


class _Document:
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
    def section_hashes(self) -> list[str]:
        return content_hash.section_content_hashes(self.text)

    @cached_property
    def document_hash(self) -> str:
        return content_hash.document_content_hash(self.text)

    @cached_property
    def definitions(self) -> dict[int, DefinitionPosition]:
        """1 始まりの行から、リンク定義の位置への対応。"""
        found = {}
        for position in definition_position.read_definition_positions(self.parsed):
            spans = {
                name: replace(span, line=span.line + 1)
                for name, span in vars(position).items()
                if isinstance(span, Span)
            }
            found[position.line + 1] = replace(
                position, line=position.line + 1, **spans
            )
        return found


@dataclass(frozen=True)
class _Place:
    """[DLID]の箇所。`heading` は見出しの添字で、文書なら `None`。"""

    entity: str
    document: _Document
    heading: int | None

    @property
    def kind(self) -> str:
        return TARGET_DOCUMENT if self.heading is None else TARGET_SECTION


@dataclass(frozen=True)
class _Reach:
    """1 つの起点から求めた、リンク先。

    `target` は、書かれたパスをプロジェクトルートからのパスにしたもの（外に出るときは `None`）。`paths` は、文書のある
    実際のパスで、`exact` が偽なら、書かれたパスと大文字小文字だけが違う。`reason` は、含まれない理由である。
    """

    origin: str
    target: str | None
    paths: tuple[str, ...] = ()
    exact: bool = False
    reason: str | None = None


def check(root: str | Path, sources, *, follow_outside: bool) -> CheckResult:
    """`sources`（[Index 対象リスト]の、ルート相対のパス）の参照を照合する。

    読めない参照元・参照先・記録は、失敗にせず、結果に残す。
    """
    return _Checker(os.path.abspath(root), follow_outside).run(sources)


def target_text(path: str, fragment: str | None) -> str:
    """復号したリンク先の表記。書き直しの結果のリンク先も、この形にする。"""
    return path if fragment is None else f"{path}#{fragment}"


def _corrected_link_path(link_path: str, actual: str) -> str:
    """リンク先のパスの、名前だけを `actual` の名前に直した相対パス。上の階層へ戻る部分は変えない。"""
    parts = posixpath.normpath(unicodedata.normalize("NFC", link_path)).split("/")
    names = [part for part in parts if part != ".."]
    above = parts[: len(parts) - len(names)]
    return "/".join([*above, *actual.split("/")[-len(names) :]])


def _only(values) -> str | None:
    """値がすべて同じなら、その値。違えば `None`。"""
    distinct = set(values)
    return distinct.pop() if len(distinct) == 1 else None


def _same_name_headings(
    document: MarkdownDocument, fragment: str | None
) -> tuple[SameNameHeading, ...]:
    """フラグメントが指す見出しと同名の、ほかの見出し。見出しを指さなければ空。

    [セクション ID]を付ける前のアンカーで解決したときは、付ける前のアンカーどうしで比べる。
    """
    if not fragment:
        return ()
    kind, pointed = link_anchor.locate_fragment(document, fragment)
    if pointed is None:
        return ()
    name = (
        "anchor_base"
        if kind == link_anchor.LOCATED_HEADING
        else "anchor_base_before_id"
    )
    wanted = getattr(document.headings[pointed], name)
    return tuple(
        SameNameHeading(heading.start_line + 1, heading.anchor, heading.section_id)
        for index, heading in enumerate(document.headings)
        if index != pointed and getattr(heading, name) == wanted
    )


def _judge_fragment(place: _Place, fragment: str | None) -> AnchorAfter:
    """[正式な参照]のフラグメントが、title の[DLID]の箇所に合うか。合わなければ、現在のアンカーを添える。"""
    parsed = place.document.parsed
    if place.heading is not None:
        anchor = parsed.headings[place.heading].anchor
        matches = bool(fragment) and fragment == anchor
        return AnchorAfter(matches, None if matches else anchor or None)
    if not fragment:
        return AnchorAfter(True, None)
    kind, _index = link_anchor.locate_fragment(parsed, fragment)
    return AnchorAfter(
        kind in (link_anchor.LOCATED_HEADING, link_anchor.LOCATED_EXPLICIT), None
    )


def _suggested_title(document: _Document, fragment: str | None) -> tuple[dict, str]:
    """title に書く値の項目と、その値が示す[DLID]。値を決められなければ、理由の項目と空文字。"""
    kind, index = (
        link_anchor.locate_fragment(document.parsed, fragment)
        if fragment
        else (link_anchor.LOCATED_EXPLICIT, None)
    )
    if kind == link_anchor.LOCATED_NONE:
        return {"suggested_title_unavailable_reason": TITLE_FRAGMENT_UNRESOLVED}, ""
    if index is None:
        value, dlid = document.document_hash, document.doc_id
    else:
        heading = document.parsed.headings[index]
        if heading.section_id is None:
            return {
                "suggested_title_unavailable_reason": TITLE_HEADING_WITHOUT_DLID
            }, ""
        value, dlid = document.section_hashes[index], heading.section_id
    items = {"suggested_title": f"{content_hash.title_value(value)} {dlid}"}
    if kind == link_anchor.LOCATED_BEFORE_ID:
        items["current_anchor"] = heading.anchor
    return items, dlid


class _Checker:
    def __init__(self, root: str, follow_outside: bool) -> None:
        self._root = root
        self._follow_outside = follow_outside
        self._real_paths = RealPaths(root)
        self._result = CheckResult()
        self._entities: dict[str, str] = {}
        self._documents: dict[str, _Document | document_reading.Problem] = {}
        self._looked: dict[str, tuple[tuple[str, ...], bool, str | None]] = {}
        # 一覧のパス（実体ごと、一覧の順）
        self._paths_of: dict[str, list[str]] = {}
        self._listed: frozenset[str] = frozenset()
        self._places: dict[str, list[_Place]] = {}
        self._unreadable_paths: list[str] = []

    # 読み取り

    def _entity(self, path: str) -> str:
        if path not in self._entities:
            self._entities[path] = self._real_paths.path(os.path.join(self._root, path))
        return self._entities[path]

    def _read(self, path: str) -> _Document | document_reading.Problem:
        entity = self._entity(path)
        if entity not in self._documents:
            text = document_reading.read_text(Path(self._root), path)
            self._documents[entity] = (
                _Document(path, text) if isinstance(text, str) else text
            )
        return self._documents[entity]

    def _readable(self, path: str) -> _Document | None:
        document = self._read(path)
        return document if isinstance(document, _Document) else None

    def _list(self) -> None:
        listing = markdown_files.list_markdown(self._root, self._follow_outside)
        self._listed = frozenset(listing.paths)
        for path in listing.paths:
            self._paths_of.setdefault(self._entity(path), []).append(path)
        self._result.unsearched_documents.extend(
            {"path": entry.path, "reason": f"ディレクトリを読めない: {entry.cause}"}
            for entry in listing.unreadable
        )

    def _read_all(self) -> None:
        for entity, paths in self._paths_of.items():
            document = self._read(paths[0])
            if isinstance(document, document_reading.Problem):
                self._unreadable_paths.extend(paths)
                self._result.unsearched_documents.append(
                    {"path": paths[0], "reason": document.reason}
                )
                continue
            self._result.searched_documents += 1
            if document.doc_id is not None:
                self._places.setdefault(document.doc_id, []).append(
                    _Place(entity, document, None)
                )
            for index, heading in enumerate(document.parsed.headings):
                if heading.section_id is not None:
                    self._places.setdefault(heading.section_id, []).append(
                        _Place(entity, document, index)
                    )

    @cached_property
    def _memberships(self) -> list[PathMembership]:
        return [PathMembership(self._root, spec) for spec in self._scopes.specs]

    # 照合

    def run(self, sources) -> CheckResult:
        result = self._result
        self._scopes = scope_registry.read_recorded_scopes(self._root)
        result.unreadable_scopes = [
            {"key": scope.key, "reason": scope.reason}
            for scope in self._scopes.unreadable
        ]
        targets = []
        for source in sources:
            document = self._read(source)
            if isinstance(document, document_reading.Problem):
                result.unreadable_documents.append(
                    {"path": source, "reason": document.reason}
                )
                continue
            if document.doc_id is None:
                result.documents_without_id.append(source)
            result.duplicate_definitions.extend(
                {"source_path": source, "line": item.line + 1, "label": item.label}
                for item in document.parsed.duplicate_definitions
            )
            formal = extract_from_document(document.parsed)
            plain = link_anchor.links_of(document.parsed)
            targets.append((source, document, formal, plain))
        if not any(formal or plain for _source, _document, formal, plain in targets):
            return result

        self._list()
        # 検出事項があるかは、起点ごとに確かめるまで決まらない。判定材料の箇所は、全文を読んだ後に求める
        checked = [
            [
                found
                for link in plain
                if (found := self._check_plain(source, document, link)) is not None
            ]
            for source, document, _formal, plain in targets
        ]
        if not any(
            formal or found
            for (_source, _document, formal, _plain), found in zip(targets, checked)
        ):
            return result

        self._read_all()
        for (source, document, formal, _plain), found in zip(targets, checked):
            for reference in formal:
                self._check_formal(source, document, reference)
            for finding, evidence, dlid in found:
                self._add(
                    finding,
                    replace(evidence, dlid_locations=self._locations(dlid)),
                )
        return result

    def _add(self, finding: dict, evidence: Evidence) -> None:
        self._result.findings.append(finding)
        self._result.evidence.append(evidence)

    def _locations(self, dlid: str) -> tuple[DlidLocation, ...]:
        return tuple(
            DlidLocation(
                self._paths_of[place.entity][0],
                place.kind,
                None
                if place.heading is None
                else place.document.parsed.headings[place.heading].start_line + 1,
            )
            for place in self._places.get(dlid, ())
        )

    def _reaches(self, source: str, link_path: str) -> list[_Reach]:
        """参照元に届くすべてのパスを起点にして、リンク先を求める。並びは一覧の順である。

        対象のパスが一覧に無くても（循環するリンクを通るパスなど）、同じ実体のパスが一覧にあれば、それを起点にする。
        """
        reaches = []
        for origin in self._paths_of.get(self._entity(source), [source]):
            if link_path == "":
                reaches.append(_Reach(origin, origin, (origin,), exact=True))
                continue
            target = link_anchor.resolve_link(origin, link_path)
            if target is None:
                reaches.append(
                    _Reach(origin, None, reason=markdown_files.REASON_OUTSIDE_ROOT)
                )
            else:
                reaches.append(_Reach(origin, target, *self._look(target)))
        return reaches

    def _look(self, target: str) -> tuple[tuple[str, ...], bool, str | None]:
        """パスにある文書の、（実際のパス、書かれたとおりのパスか、含まれない理由）。"""
        if target in self._listed:
            return (target,), True, None
        if target not in self._looked:
            found = markdown_files.check_path(self._root, target, self._follow_outside)
            # 大文字小文字だけが違うパスにあるものが、文書とは限らない
            actual = tuple(
                path
                for path in found.actual_paths
                if path in self._listed
                or markdown_files.check_path(
                    self._root, path, self._follow_outside
                ).included
            )
            self._looked[target] = (
                (target,) if found.included else actual,
                found.included,
                found.reason,
            )
        return self._looked[target]

    # [正式な参照]でないリンク

    def _check_plain(
        self, source: str, document: _Document, link: link_anchor.PlainLink
    ) -> tuple[dict, Evidence, str] | None:
        """（検出事項、判定材料、参照先の[DLID]）を返す。検出しなければ `None`。"""
        common = {
            "source_path": source,
            "source_doc_id": document.doc_id,
            "line": link.line + 1,
            "target": target_text(link.path, link.fragment),
        }
        definition = (
            document.definitions[link.line + 1]
            if link.kind == link_anchor.KIND_DEFINITION
            else None
        )
        evidence = Evidence(definition, document.source_bytes)
        dlid = find_dlid_at_end(link.title)
        if dlid is not None:
            words = link.title.split()
            recorded = words[-2] if len(words) >= 2 else None
            finding = {
                "category": CATEGORY_INLINE_LINK_WITH_DLID,
                **common,
                "dlid": dlid,
                "recorded_hash": recorded
                if content_hash.is_record_word(recorded)
                else None,
            }
            return finding, evidence, dlid

        reaches = self._reaches(source, link.path)
        # 書かれたとおりのパスで届く起点があれば、大文字小文字だけが違う起点は使わない
        used = [reach for reach in reaches if reach.exact] or [
            reach for reach in reaches if reach.paths
        ]
        paths = list(dict.fromkeys(path for reach in used for path in reach.paths))
        documents = {self._entity(path): self._read(path) for path in paths}
        if not any(
            isinstance(found, _Document) and found.doc_id is not None
            for found in documents.values()
        ):
            self._note_unverified(common, link, used or reaches, documents)
            return None

        finding = {
            "category": CATEGORY_LINK_WITHOUT_DLID,
            **common,
            "kind": link.kind,
            "resolved_path": None,
            "target_doc_link_id": None,
        }
        if len(documents) > 1:
            return finding, replace(evidence, candidate_paths=tuple(paths)), ""
        (found,) = documents.values()
        title, dlid = _suggested_title(found, link.fragment)
        finding |= {
            "resolved_path": used[0].target,
            "target_doc_link_id": found.doc_id,
            **title,
        }
        evidence = replace(
            evidence,
            same_name_headings=_same_name_headings(found.parsed, link.fragment),
        )
        if definition is not None and not used[0].exact:
            relative = _only(_corrected_link_path(link.path, path) for path in paths)
            evidence = replace(
                evidence,
                relative_path=relative,
                candidate_paths=() if relative is not None else tuple(paths),
            )
        return finding, evidence, dlid

    def _note_unverified(self, common, link, reaches, documents) -> None:
        """リンク先の Markdown を読めず、[文書 ID]があるかが分からないリンクを、結果に残す。"""
        for reach in reaches:
            problems = [documents[self._entity(path)] for path in reach.paths]
            reasons = [
                problem.reason
                for problem in problems
                if isinstance(problem, document_reading.Problem)
            ]
            if (
                reach.reason == markdown_files.REASON_UNREADABLE_DIRECTORY
                and is_markdown(reach.target)
            ):
                reasons.append(_UNREADABLE_LINK_PATH)
            if reasons:
                self._result.unverified_links.append(
                    {
                        **common,
                        "kind": link.kind,
                        "resolved_path": reach.target,
                        "reason": reasons[0],
                    }
                )
                return

    # [正式な参照]

    def _check_formal(
        self, source: str, document: _Document, reference: FormalReference
    ) -> None:
        """種別は、この関数の条件の順だけで決まる。"""
        places = self._places.get(reference.dlid, [])
        reaches = self._reaches(source, reference.path)
        entities = {place.entity for place in places}
        base = next(
            (
                reach
                for reach in reaches
                if reach.exact
                and (
                    self._entity(reach.paths[0]) in entities
                    if places
                    else self._readable(reach.paths[0]) is not None
                )
            ),
            None,
        )
        reached = base is not None
        by_case = [
            reach
            for reach in reaches
            if not reach.exact
            and any(self._entity(path) in entities for path in reach.paths)
        ]
        if base is None:
            base = by_case[0] if by_case and len(places) == 1 else reaches[0]

        common = {
            "source_path": source,
            "source_doc_id": document.doc_id,
            "line": reference.line + 1,
            "target": target_text(reference.path, reference.fragment),
            "dlid": reference.dlid,
        }
        evidence = Evidence(
            document.definitions[reference.line + 1],
            document.source_bytes,
            dlid_locations=self._locations(reference.dlid),
        )

        def add(category: str, items: dict, **materials) -> None:
            self._add(
                {
                    "category": category,
                    **common,
                    "recorded_hash": reference.recorded_hash,
                    "resolved_path": base.target,
                    **items,
                },
                replace(evidence, **materials),
            )

        if len(places) > 1:
            paths = sorted({location.path for location in evidence.dlid_locations})
            add(CATEGORY_DUPLICATE, {"duplicate_paths": paths})
            return
        if not places:
            add(*self._not_found(base, reached))
            return

        (place,) = places
        same_name = _same_name_headings(place.document.parsed, reference.fragment)
        fragment = _judge_fragment(place, reference.fragment)
        if not reached:
            current, candidates, relative = self._new_path(
                place, reference, reaches, by_case
            )
            items = {"current_path": current, "target_kind": place.kind}
            if current is None:
                items["candidate_paths"] = list(candidates)
            add(
                CATEGORY_PATH_MISMATCH,
                items,
                same_name_headings=same_name,
                anchor_after=fragment,
                relative_path=relative,
                candidate_paths=candidates if current is None else (),
            )
        elif not fragment.matches:
            add(
                CATEGORY_FRAGMENT_MISMATCH,
                {
                    "fragment": reference.fragment or None,
                    "current_anchor": fragment.anchor,
                    "target_kind": place.kind,
                },
                same_name_headings=same_name,
            )
        else:
            self._result.matched.append(
                {**common, "resolved_path": base.target, "target_kind": place.kind}
            )

    def _not_found(self, reach: _Reach, readable: bool) -> tuple[str, dict]:
        """[DLID]の箇所が無い[正式な参照]の、種別と固有の項目。"""
        if reach.target is None:
            return CATEGORY_UNRESOLVED, {"unresolved_reason": UNRESOLVED_OUTSIDE_ROOT}
        if (
            not is_markdown(reach.target)
            or reach.reason == markdown_files.REASON_NOT_MARKDOWN
        ):
            return CATEGORY_UNRESOLVED, {"unresolved_reason": UNRESOLVED_NOT_MARKDOWN}
        directory = posixpath.dirname(reach.target)
        unreadable = {
            path
            for path in self._unreadable_paths
            if posixpath.dirname(path) == directory
        }
        if readable:
            return CATEGORY_MISSING_SECTION, {
                "target_doc_link_id": self._readable(reach.paths[0]).doc_id,
                "unreadable_files": sorted(unreadable),
            }
        if reach.exact:
            unreadable.add(reach.target)
        return CATEGORY_ABSENT, {
            "absent_reason": self._directory_state(directory),
            "unreadable_files": sorted(unreadable),
        }

    def _directory_state(self, directory: str) -> str:
        """リンク先のパスのディレクトリの状態。名前の大文字小文字だけが違うディレクトリは、環境によらず、無いものとする。"""
        reason = markdown_files.check_path(
            self._root, directory, self._follow_outside
        ).reason
        if reason in (
            markdown_files.REASON_NOT_FOUND,
            markdown_files.REASON_CASE_MISMATCH,
        ):
            return ABSENT_DIRECTORY_MISSING
        if reason == markdown_files.REASON_UNREADABLE_DIRECTORY:
            return ABSENT_DIRECTORY_UNREADABLE
        absolute = os.path.join(self._root, directory)
        if not os.path.isdir(absolute):
            return ABSENT_NOT_DIRECTORY
        try:
            os.listdir(absolute)
        except OSError:
            return ABSENT_DIRECTORY_UNREADABLE
        return ABSENT_NOT_FOUND

    def _new_path(
        self,
        place: _Place,
        reference: FormalReference,
        reaches: list[_Reach],
        by_case: list[_Reach],
    ) -> tuple[str | None, tuple[str, ...], str | None]:
        """パスの不一致の、（現在のパス、参照先に届くパスの候補、書く相対パス）。決まらないものは `None`。

        大文字小文字だけの違いで届く起点があれば、その起点だけを使い、名前だけを直す。
        """
        if by_case:
            actual = [
                [path for path in reach.paths if self._entity(path) == place.entity]
                for reach in by_case
            ]
            if len(actual[0]) == 1:
                relative = _only(
                    _corrected_link_path(reference.path, path)
                    for paths in actual
                    for path in paths
                )
                return actual[0][0], (), relative
            reaches = by_case
            candidates = tuple(actual[0])
        else:
            candidates = tuple(self._paths_of[place.entity])
        current = self._current_path(candidates)
        if current is None:
            return None, candidates, None
        relative = _only(
            posixpath.relpath(current, posixpath.dirname(reach.origin) or ".")
            for reach in reaches
        )
        return current, candidates, relative

    def _current_path(self, candidates: tuple[str, ...]) -> str | None:
        """候補が 1 つならそのパス。2 つ以上なら、文書の体系の中にあるものが 1 つのときだけ、そのパス。"""
        if len(candidates) == 1:
            return candidates[0]
        if self._scopes.unreadable:
            return None
        inside = [
            path
            for path in candidates
            if any(membership.contains(path) for membership in self._memberships)
        ]
        return inside[0] if len(inside) == 1 else None
