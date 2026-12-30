"""文書のリンクを取り出し、リンク先のパスとフラグメントの到達先を求める共通モジュール。

`check-links` が、[正式な参照]でないリンクの検査に使う。リンク先のパスの解決（`resolve_link`）は、移行も使う。
文書を書き換えない。リンクを直すのは[プロジェクト管理 AI]である。

旧形式（平文）の[セクション ID]は、見出しから生成されるアンカーに含まれる。コメントの前に空白のある[セクション ID]は、
アンカーの末尾に `-` を付ける。どちらも付与の前後でアンカーが変わるので、付与する前のアンカーを指したままのリンクを、
`Heading.anchor_before_id` から見分ける（`locate_fragment`）。
"""

import posixpath
import unicodedata
from dataclasses import dataclass

import reference_check
from markdown_reader import (
    MarkdownDocument,
    has_scheme,
    read_without_definitions,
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

    [正式な参照]を除くリファレンスリンクの定義と、定義に依存しないインラインリンクである。インラインリンクは、
    定義の行を空行に置き換えた文書を読み直して得る（`markdown_reader.read_without_definitions`）。
    """
    inline = [
        link for link in read_without_definitions(document).links if link.kind == "link"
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
