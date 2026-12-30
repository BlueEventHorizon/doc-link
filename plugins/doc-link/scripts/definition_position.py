"""リンク定義（`[label]: …` の行）の各部分の、原文の位置を求める共通モジュール（何も書き込まない）。

DES-016 §4.1 を実装する。参照の照合と、リンク定義を書き換える操作（移行を含む）が使う。入口 script ではないので、
PEP 723 とロックは持たない（使う script が宣言する）。何を書くかは決めない。

位置は、markdown-it-py がリンク定義と認めたときの読み取り位置から得る。正規表現でリンク定義を探し直さない。
解析器と違う行をリンク定義とみなすことを防ぐためである。解析器が読んだ文字列は、引用やリストの記号と行頭の空白を
除いたものなので、原文の該当行の中で探して対応づける。1 か所に決まらなければ `None`（不明）とし、推測の位置を返さない。

使い方

- 文書の全リンク定義の位置は `read_definition_positions` で得る
- 同じ解析でほかのことも調べるときは、`track_definitions` で解析器に規則を組み込み、解析の結果の `definition`
  トークンを `locate_definition` に渡す

決まり

- 行番号は、文書全体（frontmatter を含む）の 0 始まりとする（`markdown_reader` と同じ）。1 始まりへの変換は、出力する側が行う
- 同じラベルの 2 つ目以降のリンク定義も返す。どれが有効かは決めない。使う側が、`MarkdownDocument.references` の
  `start_line` と `line` を突き合わせて見分ける
"""

from dataclasses import dataclass
from types import SimpleNamespace

from markdown_it import MarkdownIt
from markdown_it.common.utils import unescapeAll
from markdown_it.rules_block import reference as reference_rule
from markdown_it.token import Token

import markdown_reader as md

#: リンク定義のトークンの種類
DEFINITION = "definition"
#: `definition` トークンの `meta` の項目。title の（解析器が読んだ文字列, 開始, 終了）。範囲は囲みの記号を含む。
#: 解析器が title として採用した記法があるときだけ持つ
TITLE_SOURCE = "title_source"
_OFFSETS = "definition_offsets"


@dataclass(frozen=True)
class Span:
    """原文の 1 行の中の範囲 `[start, end)`。`start` と `end` が同じものは、挿入する位置を表す。"""

    line: int
    start: int
    end: int


@dataclass(frozen=True)
class DefinitionPosition:
    """リンク定義 1 件の、各部分の原文の位置。`None` は不明（原文の中で 1 か所に決まらない）。

    - `label`: 原文の表記のラベル。解析器が照合に使うラベルは大文字になり、[DLID]と比べられない
    - `line`: リンク定義の開始行
    - `destination`: 宛先。山括弧で囲んだ宛先は、囲みの中
    - `path`: 宛先のうち、最初の `?` か `#` の手前まで（`markdown_reader.split_destination` のパスと同じ範囲）
    - `fragment`: `#` の後。`#` が無ければ、宛先の末尾の長さ 0 の範囲。`#` の後が空のものも長さ 0 になるので、
      `#` があるかは、`fragment` の直前の原文の文字が `#` かで見分ける
    - `title_position`: title を挿入する位置。宛先の直後。山括弧で囲んだ宛先は、閉じ括弧の直後
    - `has_title`: 解析器が title として採用した記法があるか。中身が空の title も、次の行の title も、あるものとする
    """

    label: str
    line: int
    destination: Span | None
    path: Span | None
    fragment: Span | None
    title_position: Span | None
    has_title: bool


@dataclass(frozen=True)
class _Offsets:
    """解析器が読んだ文字列 `source` の中の範囲。"""

    source: str
    destination: tuple[int, int]
    path: tuple[int, int] | None
    fragment: tuple[int, int] | None
    title_position: tuple[int, int]


def _separator_index(parser, raw: str, href: str, separator: str) -> int | None:
    """解析後の `href` の最初の `separator` に当たる、原文 `raw` の中の位置。確かめられなければ `None`。

    文字参照の中の `#` や、エスケープした区切りを取り違えないように、前後がそれぞれ `href` の前後と同じになる
    位置だけを採る。
    """
    before, _separator, _after = href.partition(separator)
    index = raw.find(separator)
    while index >= 0:
        if (
            parser.normalizeLink(unescapeAll(raw[:index])) == before
            and parser.normalizeLink(unescapeAll(raw[index:])) == href[len(before) :]
        ):
            return index
        index = raw.find(separator, index + 1)
    return None


def _inside_brackets(source: str, start: int, end: int) -> tuple[int, int]:
    if source[start : start + 1] == "<" and source[end - 1 : end] == ">":
        return start + 1, end - 1
    return start, end


def fragment_offsets(
    parser, source: str, start: int, end: int, href: str
) -> tuple[int, int] | None:
    """宛先 `source[start:end]` の、`#` の後の範囲。`#` が無い、または区切りの位置を確かめられなければ `None`。"""
    if "#" not in href:
        return None
    start, end = _inside_brackets(source, start, end)
    index = _separator_index(parser, source[start:end], href, "#")
    return None if index is None else (start + index + 1, end)


def _path_offsets(parser, source, start, end, href, fragment):
    """パスの範囲。`start`・`end` は囲みの中の宛先、`fragment` は `fragment_offsets` の結果。"""
    if "#" in href:
        if fragment is None:
            return None
        end = fragment[0] - 1
    path = href.partition("#")[0]
    if "?" not in path:
        return start, end
    index = _separator_index(parser, source[start:end], path, "?")
    return None if index is None else (start, start + index)


def line_span(lines, source: str, first_line: int, start: int, end: int) -> Span | None:
    """解析器が読んだ文字列 `source` の範囲を、原文の該当行の連続した一意な文字列に対応づける。

    `first_line` は `source` の先頭の行。`lines` は文書全体の行である。
    """
    if "\n" in source[start:end]:
        return None
    line = first_line + source.count("\n", 0, start)
    if line >= len(lines):
        return None
    line_start = source.rfind("\n", 0, start) + 1
    line_end = source.find("\n", end)
    row = source[line_start : None if line_end < 0 else line_end]
    raw_line = lines[line].rstrip("\r\n")
    column = raw_line.find(row)
    if not row or column < 0 or raw_line.find(row, column + 1) >= 0:
        return None
    return Span(line, column + start - line_start, column + end - line_start)


def _recording_reference(state, start_line, end_line, silent):
    """既存の reference 規則が採用したリンク定義から、宛先と title を読み取った範囲を得て、トークンに添える。"""
    if silent:
        return reference_rule(state, start_line, end_line, silent)
    helpers = state.md.helpers
    destinations, titles = [], []

    def capture_destination(source, pos, maximum):
        result = helpers.parseLinkDestination(source, pos, maximum)
        destinations.append((source, pos, result.pos))
        return result

    def capture_title(source, pos, maximum, previous=None):
        result = helpers.parseLinkTitle(source, pos, maximum, previous)
        titles.append((source, pos, result))
        return result

    state.md.helpers = SimpleNamespace(
        **(
            vars(helpers)
            | {
                "parseLinkDestination": capture_destination,
                "parseLinkTitle": capture_title,
            }
        )
    )
    try:
        matched = reference_rule(state, start_line, end_line, silent)
    finally:
        state.md.helpers = helpers
    if not matched:
        return False
    token = state.tokens[-1]
    href = token.meta["url"]
    ((source, start, end),) = destinations
    inner = _inside_brackets(source, start, end)
    fragment = fragment_offsets(state.md, source, start, end, href)
    token.meta[_OFFSETS] = _Offsets(
        source=source,
        destination=inner,
        path=_path_offsets(state.md, source, *inner, href, fragment),
        fragment=fragment if "#" in href else (inner[1], inner[1]),
        title_position=(end, end),
    )
    # 後ろに余分な文字がある title は、読み取れても採用されず、解析の結果の title が空になる。中身が空の title は、
    # 後ろに余分な文字があればリンク定義にならないので、ここでは必ず採用されている
    title_source, _pos, title = titles[-1]
    if title.ok and title.str == token.meta["title"]:
        token.meta[TITLE_SOURCE] = (title_source, titles[0][1], title.pos)
    return True


def track_definitions(parser: MarkdownIt) -> None:
    """解析の結果に、位置を添えた `definition` トークンが入るように、解析器に規則を組み込む。"""
    parser.options["inline_definitions"] = True
    parser.block.ruler.at("reference", _recording_reference)


def locate_definition(token: Token, lines, offset: int) -> DefinitionPosition:
    """`track_definitions` を組み込んだ解析器の `definition` トークンから、原文の位置を取り出す。

    `lines` は文書全体の行、`offset` は解析した部分の先頭の行（frontmatter の行数）である。
    """
    line = token.map[0] + offset
    offsets = token.meta[_OFFSETS]

    def span(found):
        return None if found is None else line_span(lines, offsets.source, line, *found)

    destination = span(offsets.destination)
    # 宛先の行が決まらなければ、宛先を基準にするほかの位置も決まらない
    known = destination is not None
    return DefinitionPosition(
        label=token.meta["label"],
        line=line,
        destination=destination,
        path=span(offsets.path) if known else None,
        fragment=span(offsets.fragment) if known else None,
        title_position=span(offsets.title_position) if known else None,
        has_title=TITLE_SOURCE in token.meta,
    )


def read_definition_positions(
    document: md.MarkdownDocument,
) -> tuple[DefinitionPosition, ...]:
    """文書のすべてのリンク定義の位置を、出現の順に返す。"""
    parser = md._markdown_parser()
    track_definitions(parser)
    offset = document.frontmatter.body_start_line
    return tuple(
        locate_definition(token, document.lines, offset)
        for token in parser.parse("".join(document.lines[offset:]))
        if token.type == DEFINITION
    )
