"""リンク定義（`[label]: …`）の、原文の中の位置を求める共通モジュール。DES-016 §4.1 を実装する。

ファイルを読まない・書かない。入力は、解析済みの `MarkdownDocument`（`markdown_reader.read_document` の結果）である。
入口 script ではないので、PEP 723 とロックは持たない（使う script が宣言する）。

位置は、markdown-it-py がリンク定義と認めたときに読んだ文字列と読み取り位置から得る。正規表現でリンク定義を探し
直さない。解析器と違う行をリンク定義とみなさないためである。

## 操作

- `read_definition_positions(document)`: 文書のリンク定義の位置を、出現の順に返す
- `record_definitions(parser)` と `definition_positions(document, tokens)`: 上の処理を、解析とその後に分けたもの。
  同じ解析の結果をほかの用途にも使う側（移行）が使う
- `fragment_offsets`・`line_span`: 解析器が読んだ文字列の範囲を扱う補助。インラインリンクの位置を求める側も使う

## 返す値の約束

- 行は、文書全体（frontmatter を含む）の 0 始まりの行番号で、`MarkdownDocument.lines` の添字である。桁は、その行の
  文字列の中の `[start, end)` である。`lines` は原文を改行ごとに分けただけなので、改行の種類や BOM で位置はずれない
- 宛先がラベルの次の行にあるリンク定義では、`DefinitionPosition.line`（開始行）と、範囲の行（`Span.line`）が違う
- クエリ（`?` から後）は、パスの範囲に含めない。パスだけを置き換えて、クエリを残せるようにするためである
- 同じラベルの 2 つ目以降のリンク定義も返し、`active` を偽にする

## 位置が不明（`None`）になる条件

- 解析器が読んだ宛先の行の文字列が、原文の該当行の中で 1 か所に決まらない（2 か所以上ある、または NUL の
  置き換えなどで一致しない）。このときは、すべての範囲が `None` になる
- 区切りの `#` や `?` が、文字参照やエスケープで書かれていて、原文の文字と対応しない（`a.md&#35;b`）。この
  ときは、その区切りで決まる `path`・`fragment` だけが `None` になる
"""

import re
from dataclasses import dataclass
from types import SimpleNamespace

from markdown_it import MarkdownIt
from markdown_it.common.utils import unescapeAll
from markdown_it.rules_block import reference as reference_rule
from markdown_it.token import Token

import markdown_reader as md

# 解析器のトークンの `meta` に、読み取り位置を残すときの名前
_META_KEY = "definition_source"


@dataclass(frozen=True)
class Span:
    """原文の 1 行の中の範囲。`start` と `end` が同じなら、その位置そのもの（空の範囲）を指す。"""

    line: int
    start: int
    end: int


@dataclass(frozen=True)
class ParsedRange:
    """解析器が読んだ文字列と、その中の範囲。

    文字列は、リンク定義の行から、引用やリストの記号と行頭の字下げを除いて `\\n` でつないだものである。
    範囲は複数の行にまたがりうる。原文の位置へは `line_span` で対応づける。
    """

    source: str
    start: int
    end: int


@dataclass(frozen=True)
class DefinitionPosition:
    """リンク定義 1 つの位置。範囲の `None` は、不明（原文の 1 か所に決まらない）を表す。

    - `label`: 原文の表記のラベル。複数行のラベルは、行頭の記号と字下げを除いて `\\n` でつないだもの
    - `normalized_label`: 解析器が照合に使うラベル（`ReferenceDefinition.label` と同じ値）
    - `active`: 有効なリンク定義（同じラベルの最初のもの）か
    - `line`: 開始行
    - `destination`: 宛先。山括弧で囲んだ宛先は、囲みの中
    - `path`: 宛先の中のパス（クエリの前まで）。パスが空なら、宛先の先頭の空の範囲
    - `fragment`: 宛先の中の、`#` の後。`#` が無ければ、宛先の末尾の空の範囲。中身の無い `a.md#` も空の範囲に
      なるが、この範囲の直前の文字が `#` なので見分けられる
    - `title_position`: title を挿入する位置（空の範囲）。宛先の直後。山括弧で囲んだ宛先は、閉じ括弧の直後
    - `title_source`: 解析器が読んだ title の記法（囲みの記号を含む）。title の記法が無ければ `None`
    """

    label: str
    normalized_label: str
    active: bool
    line: int
    destination: Span | None
    path: Span | None
    fragment: Span | None
    title_position: Span | None
    title_source: ParsedRange | None

    @property
    def has_title(self) -> bool:
        """title の記法があるか。中身が空の title（`""`）も、あるものとする。"""
        return self.title_source is not None


@dataclass(frozen=True)
class _DefinitionSource:
    """解析器が読んだ文字列の中の、（開始、終了）の組。原文の行に対応づける前の値である。"""

    source: str
    destination: tuple[int, int]
    path: tuple[int, int] | None
    fragment: tuple[int, int] | None
    title_position: tuple[int, int]
    title_source: ParsedRange | None

    def span(
        self, lines, first_line: int, offsets: tuple[int, int] | None
    ) -> Span | None:
        """範囲を原文の位置に対応づける。範囲が決まっていない（`None`）なら `None`。"""
        if offsets is None:
            return None
        return line_span(lines, self.source, first_line, *offsets)


def read_definition_positions(
    document: md.MarkdownDocument,
) -> tuple[DefinitionPosition, ...]:
    """文書のリンク定義の位置を、出現の順に返す。"""
    parser = md._markdown_parser()
    record_definitions(parser)
    offset = document.frontmatter.body_start_line
    return definition_positions(
        document, parser.parse("".join(document.lines[offset:]))
    )


def record_definitions(parser: MarkdownIt) -> None:
    """解析器が、リンク定義を読み取り位置付きの `definition` トークンとして返すようにする。"""
    parser.options.update(inline_definitions=True)
    parser.block.ruler.at("reference", _recording_reference)


def definition_positions(
    document: md.MarkdownDocument, tokens: list[Token]
) -> tuple[DefinitionPosition, ...]:
    """`record_definitions` を適用した解析器の結果から、`definition` トークンごとの位置を、トークンの順に返す。

    `tokens` は、`document` の frontmatter を除いた本文を解析したものである。
    """
    offset = document.frontmatter.body_start_line
    active_lines = {d.label: d.start_line for d in document.references}
    positions = []
    for token in tokens:
        if token.type != "definition":
            continue
        line = token.map[0] + offset
        parsed = token.meta[_META_KEY]
        positions.append(
            DefinitionPosition(
                label=token.meta["label"],
                normalized_label=token.meta["id"],
                active=active_lines.get(token.meta["id"]) == line,
                line=line,
                destination=parsed.span(document.lines, line, parsed.destination),
                path=parsed.span(document.lines, line, parsed.path),
                fragment=parsed.span(document.lines, line, parsed.fragment),
                title_position=parsed.span(document.lines, line, parsed.title_position),
                title_source=parsed.title_source,
            )
        )
    return tuple(positions)


def fragment_offsets(
    parser: MarkdownIt, source: str, start: int, end: int, href: str
) -> tuple[int, int] | None:
    """宛先（`source[start:end]`。山括弧の囲みを含みうる）の中の、`#` の後の範囲。

    `href` は、解析器が正規化した宛先である。`#` が無い、または原文の `#` と対応づけられなければ `None`。
    """
    start, end = _inside_brackets(source, start, end)
    index = _literal_delimiter(parser, source[start:end], href, href.find("#"))
    return None if index is None else (start + index + 1, end)


def line_span(lines, source: str, first_line: int, start: int, end: int) -> Span | None:
    """解析器が読んだ文字列の範囲を、原文の該当行の中の位置に対応づける。

    `first_line` は、`source` の先頭の行の、`lines` での行番号である。`source` の行は、原文の行から引用やリストの
    記号と字下げを除いたものなので、原文の行の中で探す。1 か所に決まらない、または範囲が行をまたぐときは `None`。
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


def _inside_brackets(source: str, start: int, end: int) -> tuple[int, int]:
    if source[start : start + 1] == "<" and source[end - 1 : end] == ">":
        return start + 1, end - 1
    return start, end


def _literal_delimiter(
    parser: MarkdownIt, raw: str, href: str, index: int
) -> int | None:
    """解析後の宛先 `href` の `index` にある区切りの文字が、宛先の原文 `raw` のどこにあるか。

    前後の部分がどちらも解析後の値と一致する文字だけを、区切りと認める。`index` が負（区切りが無い）なら `None`。
    """
    if index < 0:
        return None
    for match in re.finditer(re.escape(href[index]), raw):
        position = match.start()
        if (
            parser.normalizeLink(unescapeAll(raw[:position])) == href[:index]
            and parser.normalizeLink(unescapeAll(raw[position:])) == href[index:]
        ):
            return position
    return None


def _definition_source(
    parser: MarkdownIt,
    source: str,
    start: int,
    end: int,
    href: str,
    title_source: ParsedRange | None,
) -> _DefinitionSource:
    """宛先（`source[start:end]`。山括弧の囲みを含みうる）を、パスとフラグメントに分ける。"""
    inner_start, inner_end = _inside_brackets(source, start, end)
    if "#" in href:
        fragment = fragment_offsets(parser, source, start, end, href)
    else:
        fragment = (inner_end, inner_end)

    query = href.partition("#")[0].find("?")
    if query >= 0:
        index = _literal_delimiter(parser, source[inner_start:inner_end], href, query)
        path_end = None if index is None else inner_start + index
    elif "#" in href:
        path_end = None if fragment is None else fragment[0] - 1
    else:
        path_end = inner_end
    return _DefinitionSource(
        source=source,
        destination=(inner_start, inner_end),
        path=None if path_end is None else (inner_start, path_end),
        fragment=fragment,
        title_position=(end, end),
        title_source=title_source,
    )


def _recording_reference(state, start_line, end_line, silent):
    """既存の reference 規則が採用した定義に、補助パーサーが読んだ文字列と範囲を添える。"""
    if silent:
        return reference_rule(state, start_line, end_line, silent)
    helpers = state.md.helpers
    destinations, titles = [], []

    def capture_destination(source, pos, maximum):
        result = helpers.parseLinkDestination(source, pos, maximum)
        if result.ok:
            destinations.append((source, pos, result.pos))
        return result

    def capture_title(source, pos, maximum, previous=None):
        result = helpers.parseLinkTitle(source, pos, maximum, previous)
        titles.append((source, pos, result.pos, result.str, result.ok))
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
    title_source = None
    # 規則は、title の後ろに余分な文字があると title を捨てて宛先までに戻す。そのときは、読んだ title が
    # 採用された値と違う。複数行の title は続きを読むたびに呼ばれるので、開始は最初、終了は最後の呼び出しから得る
    if titles and titles[-1][4] and token.meta["title"] == titles[-1][3]:
        title_source = ParsedRange(titles[-1][0], titles[0][1], titles[-1][2])
    # 規則が採用した定義では、宛先はちょうど 1 回読まれている
    [(source, start, end)] = destinations
    token.meta[_META_KEY] = _definition_source(
        state.md, source, start, end, token.meta["url"], title_source
    )
    return True
