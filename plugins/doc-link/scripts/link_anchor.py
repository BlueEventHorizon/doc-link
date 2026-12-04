"""リンクのフラグメントの到達先と、[セクション ID]の付与で変わる見出しのアンカーを調べる共通モジュール。

`check-links`（付与の後に、解決しなくなったフラグメントを検出する）と `embed-dlid`（付与の直後に、解決しなくなった
リンクの件数を警告する）が共有する。どちらも文書を書き換えない。リンクを直すのは[プロジェクト管理 AI]である。

見出しの行の末尾に[セクション ID]を付けると、見出しから生成されるアンカー（DES-008 §2）が変わる。付与前のアンカーを
指していたリンクは、解決しなくなる。付与の後の文書だけからは、付与前のアンカーを `Heading.anchor_before_id`
（[セクション ID]を除いた見出しから作ったアンカー）として復元できる。付与の前後の文書を両方持つ `embed-dlid` は、
復元ではなく、前後の見出しの対応から、変わったアンカーを正確に求める（`anchor_changes`）。
"""

import posixpath
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import reference_check
from markdown_reader import (
    MarkdownDocument,
    has_scheme,
    read_document,
    split_destination,
)

KIND_DEFINITION = "definition"
KIND_INLINE = "inline"

# `locate_fragment` の結果の区別。
LOCATED_HEADING = "heading"  # 見出しから生成される現在のアンカーに解決する
LOCATED_EXPLICIT = "explicit"  # 明示アンカー（`<a id>`）に解決する
LOCATED_BEFORE_ID = (
    "before_id"  # どちらにも解決しないが、[セクション ID]を付ける前のアンカーに一致する
)
LOCATED_NONE = "none"  # どこにも解決しない


@dataclass(frozen=True)
class PlainLink:
    """リンクの 1 件。`line` は 0 始まり。`title` は無ければ空文字列。"""

    kind: str
    href: str
    path: str
    fragment: str | None
    title: str
    line: int


def links_of(document: MarkdownDocument) -> list[PlainLink]:
    """スキームの無い宛先のリンクを返す。

    リファレンスリンクの定義（title の最後の語が[DLID]のものは[正式な参照]なので含めない）と、定義に依存しない
    インラインリンクである。インラインリンクは、定義の行を空行に置き換えた文書を読み直して得る（定義に依存する参照形式の
    利用は、定義が無いのでリンクにならず、インラインリンクだけが残る）。
    """
    lines = list(document.lines)
    for definition in document.references:
        for index in range(definition.start_line, definition.end_line):
            lines[index] = "\n"
    inline = [
        link for link in read_document("".join(lines)).links if link.kind == "link"
    ]

    links = [
        PlainLink(
            KIND_DEFINITION,
            d.href,
            d.path,
            d.fragment,
            d.title,
            d.start_line,
        )
        for d in document.references
        if d.dlid is None
    ]
    for link in inline:
        path, fragment = split_destination(link.href)
        links.append(
            PlainLink(
                KIND_INLINE, link.href, path, fragment, link.title or "", link.line
            )
        )
    return [link for link in links if not has_scheme(link.href)]


def resolve_link(source: str, link_path: str) -> str | None:
    """参照元を基準にリンク先を解決する。プロジェクトルートの外に出るとき、または絶対パスのときは `None`。"""
    link = unicodedata.normalize("NFC", link_path)
    if link.startswith("/"):
        return None
    target = posixpath.normpath(posixpath.join(posixpath.dirname(source), link))
    if target == ".." or target.startswith("../"):
        return None
    return target


def locate_fragment(
    text: str, document: MarkdownDocument, fragment: str
) -> tuple[str, int | None]:
    """フラグメントの到達先を返す。（区別、見出しの添字）で、見出しに解決したときだけ添字がある。

    現在のアンカー（見出しから生成されるもの）、明示アンカーの順に調べる。どちらにも解決しないとき、[セクション ID]を
    持つ見出しの付与前のアンカーに一致すれば `LOCATED_BEFORE_ID` である（アンカーが変わったために解決しなくなったリンク）。
    """
    for index, heading in enumerate(document.headings):
        if heading.anchor == fragment:
            return LOCATED_HEADING, index
    if fragment in reference_check.explicit_anchors(text):
        return LOCATED_EXPLICIT, None
    for index, heading in enumerate(document.headings):
        if heading.section_id is not None and heading.anchor_before_id == fragment:
            return LOCATED_BEFORE_ID, index
    return LOCATED_NONE, None


def anchor_changes(old_text: str, new_text: str) -> frozenset[str]:
    """[セクション ID]を新しく付けたことで変わった見出しの、付与前のアンカーを返す。

    付与は見出しの行の末尾へ[DLID]を足すだけなので、前後で見出しの並びは変わらない。並びが食い違うとき（想定しない）は、
    何も変わっていないものとして扱う。
    """
    old = read_document(old_text).headings
    new = read_document(new_text).headings
    if len(old) != len(new):
        return frozenset()
    return frozenset(
        before.anchor
        for before, after in zip(old, new)
        if before.section_id is None
        and after.section_id is not None
        and before.anchor != after.anchor
    )


@dataclass(frozen=True)
class BrokenLink:
    """付与で変わったアンカーを指したままのリンク。`current_anchor` は、そのリンクが指す見出しの現在のアンカー。"""

    source_path: str
    line: int
    target: str
    current_anchor: str


@dataclass(frozen=True)
class BrokenLinkScan:
    links: tuple[BrokenLink, ...]
    unreadable: tuple[str, ...]


def find_broken_links(
    root: Path, changed: dict[str, frozenset[str]], sources: Iterable[str]
) -> BrokenLinkScan:
    """付与でアンカーが変わった文書へのリンクのうち、解決しなくなったものを探す（読むだけ）。

    `changed` は、文書のパス → `anchor_changes` の結果（空でないものだけ）。`sources` の文書を、現在の内容で読む。
    付与した文書自身の中のリンクも、参照元である。読めない文書は `unreadable` に残す。
    """
    normalized = {
        unicodedata.normalize("NFC", path): anchors for path, anchors in changed.items()
    }
    found: list[BrokenLink] = []
    unreadable: list[str] = []
    for source in sorted(set(sources)):
        try:
            text = (root / source).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            unreadable.append(source)
            continue
        document = read_document(text)
        for link in links_of(document):
            if not link.fragment:
                continue
            target = source if link.path == "" else resolve_link(source, link.path)
            if target is None:
                continue
            old_anchors = normalized.get(unicodedata.normalize("NFC", target))
            if old_anchors is None or link.fragment not in old_anchors:
                continue
            target_text = text if target == source else _read(root, target)
            if target_text is None:
                unreadable.append(target)
                continue
            target_document = (
                document if target == source else read_document(target_text)
            )
            kind, index = locate_fragment(target_text, target_document, link.fragment)
            if kind != LOCATED_BEFORE_ID or index is None:
                continue
            found.append(
                BrokenLink(
                    source,
                    link.line + 1,
                    link.href,
                    target_document.headings[index].anchor,
                )
            )
    return BrokenLinkScan(tuple(found), tuple(sorted(set(unreadable))))


def _read(root: Path, path: str) -> str | None:
    try:
        return (root / path).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
