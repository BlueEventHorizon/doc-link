"""Markdown の読取り規則（frontmatter・見出しとセクション範囲・リファレンスリンクの定義・アンカー）を持つ共通モジュール。

DES-008 §1・§2 と DES-007 §1 の読取りの部分を実装する。embed-dlid・index-docs・check-links など複数の SKILL の
script が import して使う。入口 script ではないので、PEP 723 とロックは持たない（使う script が宣言する）。
標準ライブラリと markdown-it-py だけを使う。ブロック構造（コードブロック・見出し・リンク定義・HTML ブロック）は
markdown-it-py の解析結果を使い、独自の正規表現で判定しない。

このモジュールが持たないもの（別タスクの範囲）: DLID の発行、重複の検出、[内容ハッシュ]の算出、title の記録語
（12 桁の小文字 16 進）の形式判定、[正式な参照]の抽出と実走査、原本への書き込み。

行番号は、文書全体（frontmatter を含む）の 0 始まりの行番号である。範囲は `[start, end)`（end は含まない）で表す。

仕様の解釈（設計書が値や形式を定めていない点）

- 行は `\\r\\n`・`\\r`・`\\n` で区切る（markdown-it-py の改行の扱いと同じ）。frontmatter の判定は行の
  `str.strip()` が `---` になるかで行う
- frontmatter の最上位のキーは、行頭（インデントなし）から始まる `キー: 値` の行から読む。キーは、引用符（`"` か
  `'`）で囲んだものも、囲みを除いた同じキーとして読む（`"doc_link_id": …` は `doc_link_id` である）。値は、引用符（`"` か
  `'`）で 1 行に閉じたもの、または引用符なしの 1 行の文字列（` #` から後ろはコメントとして除く）とする。
  複数行の値・ブロックスカラ（`|`・`>`）・コレクション・タグ・アンカー・エイリアスはスカラとして読まない。
  同じキーが複数あるときは、最初のものを採る
- `doc_link_id` は、上のスカラが DLID 形式に完全一致したときだけ[文書 ID]とする。それ以外はすべて `None`
  （[文書 ID]が存在しない）で、形式不正という別分類は作らない
- 見出しは、引用ブロックやリストの中のものも、markdown-it-py が見出しとして解析したものはすべて見出しとする。
  セクションの範囲は、文書内の出現順で、その見出し以後の最初の「同じ階層以上（レベルの数字が同じか小さい）」の
  見出しの直前まで（なければ文書の末尾まで）とする
- 見出しの[セクション ID]は、見出しの末尾にある DLID 専用の HTML コメント（直前の空白の有無を問わない）、
  または旧形式の末尾の平文の DLID から読む。アンカーの元になる表示文字列は、コメント直前の空白を残す
  （GitHub は見出しの末尾の空白を残す）。新しく書く表記は直前に空白を置かない
- 見出しのアンカーの元になる表示文字列は、テキスト・コード・文字参照の展開結果・画像の代替テキストを連結し、
  行内の改行（setext の複数行）は `\\n` のまま残す。`\\n` は制御文字（Cc）なので取り除かれる。HTML のタグ
  （行内 HTML）は文字列に含めない
- Unicode の Alphabetic 特性は `unicodedata` にない。DES-008 §2 の「Alphabetic 特性を持つ文字は取り除かない」
  は、取り除く一般カテゴリのうち Alphabetic 特性を持つ文字を残すことを指す。該当するのは Symbol（So）のうち
  丸付き・四角付きの英字だけ（U+24B6〜U+24E9、U+1F130〜U+1F149、U+1F150〜U+1F169、U+1F170〜U+1F189）なので、
  この範囲を表として持ち、So のこの範囲の文字は取り除かない。その他のカテゴリは一般カテゴリだけで決める。
  表は、GitHub の規則（github-slugger）の除去対象の正規表現（Alphabetic を除いて生成されたもの）の、
  U+24B6〜U+24E9 を残す範囲と、U+1F130〜U+1F189 の残す範囲から導いた。
- リファレンスリンクの定義のラベルは、markdown-it-py が正規化した値（前後の空白の除去・空白の圧縮・case fold
  相当）で返す。同じラベルの定義が複数あるときは、最初の定義だけを `references` に返す（markdown-it-py の解析
  結果のとおり）。2 つ目以降は `duplicate_definitions` に、原文の表記のラベルで返す
- 明示アンカーは、`<a id="…">` と `<a name="…">` のどちらも認識する（HTML ブロックと行内 HTML の `a` 要素の属性。
  コードブロックの中は除く）
- HTML コメントは、`<!--` から最初の `-->` までとする。`<!-->` と `<!--->` も、CommonMark と同じく 1 つのコメントとする。
  閉じる `-->` が無ければ、その HTML ブロックの最後の行の終わり（改行の前）までとする。画像の説明の中のコメントも含む
- スキーム付き宛先の判定は、英字で始まり英数字・`+`・`.`・`-` が続いて `:` で終わる接頭辞の有無で行う
"""

import re
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import unquote

from markdown_it import MarkdownIt
from markdown_it.rules_inline import autolink, backtick, html_inline, image, link
from markdown_it.token import Token

# [DLID]の書式の定義は、ここだけが持つ（要件 REQ-002 FR-001）。認識・末尾の語の取り出し・本文からの除去は、
# 下の関数を使う。呼び出し側が、書式の正規表現を別に組み立てない。
CROCKFORD_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"
DLID_FORMAT_SHORT = "short"
DLID_FORMAT_LONG = "long"
#: 形式の名前から（固定プレフィックス, 値部分の文字数）への対応。値部分の乱数のビット数は、文字数 × 5 である
DLID_FORMATS = {DLID_FORMAT_SHORT: ("dl-", 6), DLID_FORMAT_LONG: ("DLID-", 12)}
DEFAULT_DLID_FORMAT = DLID_FORMAT_SHORT
_DLID_ALTERNATIVES = "|".join(
    re.escape(prefix) + f"[{CROCKFORD_ALPHABET}]{{{length}}}"
    for prefix, length in DLID_FORMATS.values()
)
_DLID_PATTERN = re.compile(f"(?:{_DLID_ALTERNATIVES})")
_DLID_COMMENT_PATTERN = re.compile(rf"<!--[ \t]*({_DLID_ALTERNATIVES})[ \t]*-->")
# 本文から除くときは、前後が英数字でない位置の DLID だけを対象にする（語の一部を除かない）
_DLID_STRIP_PATTERN = re.compile(
    f"(?<![0-9A-Za-z])(?:{_DLID_ALTERNATIVES})(?![0-9A-Za-z])"
)
DOC_LINK_ID_KEY = "doc_link_id"
FRONTMATTER_DELIMITER = "---"

_LINE_PATTERN = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+")
_BLANK_LINE_PATTERN = re.compile(r"[ \t>]*(?:\r\n|\r|\n)?")
_SCHEME_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*:")
_TOP_LEVEL_KEY_PATTERN = re.compile(
    r"(?:\"([^\"]*)\"|'([^']*)'|([^\s#\-:'\"\[\]{}][^:]*?))[ \t]*(:)(?:[ \t]+(.*))?$"
)
_COMMENT_PATTERN = re.compile(r"[ \t]#")
_HTML_COMMENT_PATTERN = re.compile(r"<!---?>|<!--[\s\S]*?(?:-->|\Z)")
_NON_SCALAR_STARTS = "|>[{&*!%@`"
_NULL_WORDS = frozenset({"null", "Null", "NULL", "~"})

# アンカー生成で取り除く一般カテゴリ（DES-008 §2）
_ANCHOR_REMOVED_CATEGORIES = frozenset(
    {"No", "Pe", "Pf", "Pi", "Ps", "Po", "Co", "Cc", "Cf", "Cn"}
)

# Symbol（So）のうち Alphabetic 特性を持つ文字の範囲（アンカーでは取り除かない）。
_ALPHABETIC_SYMBOL_RANGES = (
    (0x24B6, 0x24E9),
    (0x1F130, 0x1F149),
    (0x1F150, 0x1F169),
    (0x1F170, 0x1F189),
)


def is_dlid(value: str) -> bool:
    """`DLID_FORMATS` のいずれかの形式（固定プレフィックスと、小文字の Crockford Base32 の固定長）の完全一致だけを DLID とする（大文字は不可）。"""
    return _DLID_PATTERN.fullmatch(value) is not None


def find_dlid_at_end(text: str) -> str | None:
    """文字列の末尾の語（空白で区切った最後の語）が DLID ならその語を返す。無ければ `None`。

    語の途中に含まれる文字列は DLID としない。末尾の空白は、語の判定に影響しない。
    """
    words = text.rsplit(maxsplit=1)
    return words[-1] if words and is_dlid(words[-1]) else None


def strip_dlids(text: str) -> str:
    """文字列に含まれる DLID をすべて取り除く（空白は詰めない）。前後が英数字の位置のものは、語の一部なので除かない。"""
    return _DLID_STRIP_PATTERN.sub("", text)


def heading_id_comment(dlid: str) -> str:
    """新しく書く[セクション ID]の表記。"""
    return f"<!-- {dlid} -->"


def _heading_id(inline: Token) -> tuple[str | None, str]:
    """見出しの ID と、その原文の末尾表記を返す。"""
    content = inline.content.rstrip()
    children = inline.children or ()
    if children and children[-1].type == "html_inline":
        comment = children[-1].content
        match = _DLID_COMMENT_PATTERN.fullmatch(comment)
        if match and content.endswith(comment):
            return match[1], comment
    legacy = find_dlid_at_end(content)
    return legacy, legacy or ""


def find_heading_dlid(text: str) -> str | None:
    """検索基盤が返す ATX 見出しの原文から ID を読む。"""
    tokens, _ = parse_markdown(f"# {text}")
    if not tokens or tokens[0].type != "heading_open":
        return None
    return _heading_id(tokens[1])[0]


@dataclass(frozen=True)
class Frontmatter:
    """frontmatter の判定結果。`present` が偽なら、ほかのフィールドは意味を持たない。"""

    present: bool
    start_line: int = 0
    end_line: int = 0
    body_start_line: int = 0
    keys: dict[str, str | None] = field(default_factory=dict)

    @property
    def doc_link_id(self) -> str | None:
        """DLID 形式の単一文字列として認識できたときだけ[文書 ID]を返す。それ以外は `None`。"""
        value = self.keys.get(DOC_LINK_ID_KEY)
        if value is not None and is_dlid(value):
            return value
        return None


@dataclass(frozen=True)
class Heading:
    level: int
    text: str
    start_line: int
    end_line: int
    section_end_line: int
    section_id: str | None
    id_markup: str
    anchor: str
    # 末尾の[セクション ID]を除いた見出しから作ったアンカー。[セクション ID]を付ける前の見出しが持っていた
    # アンカーを、付与後の文書だけから復元するために使う。[セクション ID]が無ければ `anchor` と同じ。
    anchor_before_id: str
    # `anchor` と `anchor_before_id` の、重複の連番を付ける前の文字列。見出しがもともと `-1` で終わることがあるので、
    # 連番の有無をアンカーの末尾から決めず、同名の見出しはこの値で比べる。
    anchor_base: str
    anchor_base_before_id: str

    @property
    def id_is_separated(self) -> bool:
        """コメント形式の[セクション ID]の直前に空白があるか（GitHub のアンカーの末尾に `-` が付く表記）。"""
        if not self.id_markup.startswith("<!--"):
            return False
        before = self.text[: -len(self.id_markup)]
        return before.strip() != "" and before != before.rstrip(" \t")

    @property
    def text_without_id(self) -> str:
        """見出しのテキストから、末尾の[セクション ID]と前後の空白を除いたもの。[セクション ID]が無ければ前後の空白だけを除く。"""
        text = self.text.rstrip()
        if self.id_markup:
            text = text[: -len(self.id_markup)]
        return text.strip()


@dataclass(frozen=True)
class ReferenceDefinition:
    """リファレンスリンクの定義。`dlid` は title の最後の語が DLID 形式のときだけ値を持つ。

    `preceding_word` は title の最後の語の直前の語（無ければ `None`）で、記録語かの形式判定は呼び出し側が行う。
    """

    label: str
    href: str
    title: str
    path: str
    fragment: str | None
    dlid: str | None
    preceding_word: str | None
    start_line: int
    end_line: int


@dataclass(frozen=True)
class DuplicateDefinition:
    """同じラベルの 2 つ目以降のリンク定義（どのリンクからも使われない）。`label` は原文の表記。"""

    label: str
    line: int


@dataclass(frozen=True)
class Link:
    """インライン解析で得たリンク。画像は含めない。autolink は title を持たない。

    `uses_definition` は、宛先と title をリンク定義から得た（`[表示][ラベル]` など）か。
    """

    kind: str
    href: str
    title: str | None
    line: int
    uses_definition: bool


@dataclass(frozen=True)
class Comment:
    """HTML コメント 1 件。コードの中の例示は含まない。

    範囲は、開始の位置から終わりの位置の直前までである。行は文書全体の 0 始まりの行、桁は行の中の文字の位置を表す。
    `text` は、その範囲の原文である。`in_heading` は、見出しの行（下線の形では、見出しの文字の行）にあるか。
    """

    text: str
    start_line: int
    start_column: int
    end_line: int
    end_column: int
    in_heading: bool


@dataclass(frozen=True)
class MarkdownDocument:
    lines: tuple[str, ...]
    frontmatter: Frontmatter
    headings: tuple[Heading, ...]
    references: tuple[ReferenceDefinition, ...]
    links: tuple[Link, ...]
    duplicate_definitions: tuple[DuplicateDefinition, ...]
    explicit_anchors: frozenset[str]
    comments: tuple[Comment, ...]

    def heading_at(self, line: int) -> Heading | None:
        """行を範囲に含む、最も内側の節の見出し。最初の見出しより前なら `None`。

        見出しは出現の順に並び、内側の見出しは外側の見出しより後に現れるので、範囲に行を含む最後の見出しが最も内側である。
        """
        found = None
        for heading in self.headings:
            if heading.start_line <= line < heading.section_end_line:
                found = heading
        return found


@dataclass(frozen=True)
class DirectMention:
    """[直書き]（リンクにせず、本文にそのまま書いた[DLID]）の位置。実在するかは確かめていない。"""

    dlid: str
    line: int


#: [直書き]に数えなかった理由
UNCOUNTED_INLINE_CODE = "inline_code"
UNCOUNTED_CODE_BLOCK = "code_block"
UNCOUNTED_LINK = "link"
UNCOUNTED_REASONS = (UNCOUNTED_INLINE_CODE, UNCOUNTED_CODE_BLOCK, UNCOUNTED_LINK)


@dataclass(frozen=True)
class UncountedMention:
    """[直書き]に数えなかった[DLID]の出現 1 件。`link` は、それを含むリンク（画像とコードでは `None`）。"""

    dlid: str
    line: int
    reason: str
    link: Link | None


def split_lines(text: str) -> list[str]:
    """改行を保ったまま行に分ける。"""
    return _LINE_PATTERN.findall(text)


def is_blank_line(line: str) -> bool:
    """空行か。空白だけの行のほか、引用の記号 `>` と空白だけの行も空行とする（DES-019 §8.1）。"""
    return _BLANK_LINE_PATTERN.fullmatch(line) is not None


def read_frontmatter(lines: list[str]) -> Frontmatter:
    """DES-008 §1 の規則で frontmatter を判定する。閉じる行が無ければ frontmatter ではない。"""
    start = 0
    while start < len(lines) and lines[start].strip() == "":
        start += 1
    if start >= len(lines) or lines[start].strip() != FRONTMATTER_DELIMITER:
        return Frontmatter(present=False)
    for end in range(start + 1, len(lines)):
        if lines[end].strip() == FRONTMATTER_DELIMITER:
            keys = _read_top_level_keys(lines[start + 1 : end])
            return Frontmatter(
                present=True,
                start_line=start,
                end_line=end,
                body_start_line=end + 1,
                keys=keys,
            )
    return Frontmatter(present=False)


def has_unclosed_frontmatter(lines) -> bool:
    """先頭の空行を除いた最初の行が `---` なのに、frontmatter として認識されない（閉じる行が無い）か。"""
    lines = list(lines)
    start = 0
    while start < len(lines) and lines[start].strip() == "":
        start += 1
    if start >= len(lines) or lines[start].strip() != FRONTMATTER_DELIMITER:
        return False
    return not read_frontmatter(lines).present


def _read_top_level_keys(lines: list[str]) -> dict[str, str | None]:
    keys: dict[str, str | None] = {}
    for line in lines:
        match = _TOP_LEVEL_KEY_PATTERN.match(line.rstrip("\r\n"))
        if match is None:
            continue
        key = _key_of(match)
        if key in keys:
            continue
        keys[key] = _read_scalar(match.group(5))
    return keys


def _key_of(match: re.Match) -> str:
    """キーの名前。引用符（`"` か `'`）で囲んだキーは、囲みを除いた中身である。"""
    for group in (1, 2):
        if match.group(group) is not None:
            return match.group(group)
    return match.group(3).strip()


def key_value_span(line: str) -> tuple[str, int, int] | None:
    """最上位のキーの行から、（キー、値の開始位置、値の終了位置）を返す。キーの行でなければ `None`。

    位置は、改行を除いた行の中の `[開始, 終了)` である。値の後ろの空白と行末のコメント（空白に続く `#` から後ろ）は
    値に含めない。値が無い行は、開始と終了が同じ位置（値を置く位置。`:` の直後、またはコメントの直前）である。
    値だけを置き換える側（[DLID]の書き込み）が、キー・区切り・コメントを保つために使う。
    """
    body = line.rstrip("\r\n")
    match = _TOP_LEVEL_KEY_PATTERN.match(body)
    if match is None:
        return None
    key = _key_of(match)
    raw = match.group(5)
    if raw is None:
        return key, match.end(4), match.end(4)
    start = match.start(5)
    if raw == "" or raw.startswith("#"):
        return key, start, start
    if raw[:1] in "\"'":
        close = raw.find(raw[0], 1)
        if close >= 0:
            rest = raw[close + 1 :]
            if rest.strip() == "" or (
                rest[0] in " \t" and rest.lstrip().startswith("#")
            ):
                return key, start, start + close + 1
    comment = _COMMENT_PATTERN.search(raw)
    value = raw[: comment.start()] if comment is not None else raw
    return key, start, start + len(value.rstrip())


def _read_scalar(raw: str | None) -> str | None:
    """1 行のスカラを読む。スカラとして読めない・空・null は `None`。"""
    if raw is None:
        return None
    value = raw.strip()
    if value == "" or value[0] in _NON_SCALAR_STARTS:
        return None
    if value[0] in "\"'":
        quote = value[0]
        close = value.find(quote, 1)
        if close < 0:
            return None
        rest = value[close + 1 :]
        if (
            rest != ""
            and not (rest[0] in " \t" and rest.lstrip().startswith("#"))
            and rest.strip() != ""
        ):
            return None
        return value[1:close]
    comment = _COMMENT_PATTERN.search(value)
    if comment is not None:
        value = value[: comment.start()].rstrip()
    if value in _NULL_WORDS or value == "":
        return None
    return value


def _markdown_parser() -> MarkdownIt:
    # `store_labels`: リンク定義を使うリンクのトークンの `meta` に `label` を残す
    # `inline_definitions`: リンク定義のトークンに、原文の表記のラベルを残す
    parser = MarkdownIt(
        "commonmark", {"store_labels": True, "inline_definitions": True}
    )
    for name, rule, token_type in (
        ("link", link, "link_open"),
        ("autolink", autolink, "link_open"),
        ("image", image, "image"),
        ("backticks", backtick, "code_inline"),
        ("html_inline", html_inline, "html_inline"),
    ):
        parser.inline.ruler.at(name, _recording_position(rule, token_type))
    return parser


def _recording_position(rule, token_type: str):
    """インラインのルールを包み、一致した範囲を、`token_type` のトークンの `meta` の `pos`（開始）と `end`（終了）に残す。

    markdown-it-py のインラインのトークンは、ソースの位置を持たない。リンクの行を、前のトークンの
    `softbreak` を数えて求めると、コードスパン・インラインの HTML・画像の説明・リンク先と title の間など、
    トークンにならない改行の分だけずれる。位置はルールが一致した時点の `state.pos`（段落のソース上の文字位置）である。
    """

    def recording(state, silent: bool) -> bool:
        start = state.pos
        index = len(state.tokens)
        matched = rule(state, silent)
        if matched and not silent:
            for token in state.tokens[index:]:
                if token.type == token_type:
                    token.meta["pos"] = start
                    token.meta["end"] = state.pos
                    break
        return matched

    return recording


def parse_markdown(text: str) -> tuple[list[Token], dict]:
    """markdown-it-py（CommonMark）で解析し、（トークン列、env）を返す。env の `references` が定義の表。"""
    env: dict = {}
    tokens = _markdown_parser().parse(text, env)
    return tokens, env


def read_document(text: str) -> MarkdownDocument:
    """文書を読み、frontmatter・見出し・リファレンスリンクの定義・リンク・HTML コメントを返す。"""
    lines = split_lines(text)
    frontmatter = read_frontmatter(lines)
    offset = frontmatter.body_start_line if frontmatter.present else 0
    tokens, env = parse_markdown("".join(lines[offset:]))
    return MarkdownDocument(
        lines=tuple(lines),
        frontmatter=frontmatter,
        headings=_read_headings(tokens, offset, len(lines)),
        references=_read_references(env, offset),
        links=_read_links(tokens, offset),
        duplicate_definitions=_read_duplicate_definitions(tokens, env, offset),
        explicit_anchors=_read_explicit_anchors(tokens),
        comments=_read_comments(tokens, lines, offset),
    )


def read_direct_mentions(document: MarkdownDocument) -> tuple[DirectMention, ...]:
    """文書の[直書き]を、出現の順に返す。同じ行の同じ[DLID]は 1 件にまとめる。

    インライン要素の原文から、リンク・画像・インラインコードが占める範囲と、見出しの末尾の[セクション ID]を除き、
    残りから探す。HTML ブロックは、原文の全体から探す。frontmatter・定義・コードブロックは、どちらにも当たらない。
    """
    return tuple(
        dict.fromkeys(
            found
            for found in _read_mentions(document)
            if isinstance(found, DirectMention)
        )
    )


def read_uncounted_mentions(
    document: MarkdownDocument,
) -> tuple[UncountedMention, ...]:
    """[直書き]に数えなかった、コードの中とリンク・画像の中の[DLID]の出現を、出現の順にすべて返す。

    範囲が重なるときは、外側の範囲の理由とする。見出しの末尾の[セクション ID]・frontmatter・定義は返さない。
    [正式な参照]の参照先と同じかは区別しない（`references.extract_uncounted_mentions` が除く）。
    """
    return tuple(
        found
        for found in _read_mentions(document)
        if isinstance(found, UncountedMention)
    )


def _read_mentions(
    document: MarkdownDocument,
) -> Iterator[DirectMention | UncountedMention]:
    offset = document.frontmatter.body_start_line if document.frontmatter.present else 0
    tokens, _env = parse_markdown("".join(document.lines[offset:]))
    for index, token in enumerate(tokens):
        first_line = (token.map[0] if token.map else 0) + offset
        if token.type in ("fence", "code_block"):
            # フェンスの内容は、開始行（言語名などを書く行）の次の行から始まる
            text = token.content
            if token.type == "fence":
                text = f"{token.info}\n{text}"
            for dlid, line in _find_dlids(text, first_line):
                yield UncountedMention(dlid, line, UNCOUNTED_CODE_BLOCK, None)
            continue
        if token.type not in ("inline", "html_block"):
            continue
        text = token.content
        if index > 0 and tokens[index - 1].type == "heading_open":
            _section_id, markup = _heading_id(token)
            text = text.rstrip()
            text = text[: len(text) - len(markup)]
        covered = 0
        for child in token.children or ():
            if child.type not in ("link_open", "image", "code_inline"):
                continue
            # 外側の範囲のトークンが先に並ぶ。その中の範囲（リンクの中のコードなど）は、外側に含まれる
            if child.meta["pos"] < covered:
                continue
            start, covered = child.meta["pos"], child.meta["end"]
            line = first_line + text.count("\n", 0, start)
            reason = (
                UNCOUNTED_INLINE_CODE if child.type == "code_inline" else UNCOUNTED_LINK
            )
            enclosing = _link(child, line) if child.type == "link_open" else None
            for dlid, found_line in _find_dlids(text[start:covered], line):
                yield UncountedMention(dlid, found_line, reason, enclosing)
            # 行を数えられるように、改行を残して空白に置き換える
            text = (
                text[:start]
                + re.sub(r"[^\n]", " ", text[start:covered])
                + text[covered:]
            )
        for dlid, line in _find_dlids(text, first_line):
            yield DirectMention(dlid, line)


def _find_dlids(text: str, first_line: int) -> Iterator[tuple[str, int]]:
    """文字列の中の（[DLID]、行）。前後が英数字のものは、語の一部なので探さない。"""
    for match in _DLID_STRIP_PATTERN.finditer(text):
        yield match[0], first_line + text.count("\n", 0, match.start())


class _AnchorCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.anchors: set[str] = set()

    def handle_starttag(self, tag, attrs) -> None:
        if tag != "a":
            return
        for name, value in attrs:
            if name in ("id", "name") and value:
                self.anchors.add(value)


def _read_explicit_anchors(tokens: list[Token]) -> frozenset[str]:
    collector = _AnchorCollector()
    for token in tokens:
        if token.type == "html_block":
            collector.feed(token.content)
        for child in token.children or ():
            if child.type == "html_inline":
                collector.feed(child.content)
    collector.close()
    return frozenset(collector.anchors)


def _read_comments(
    tokens: list[Token], lines: list[str], offset: int
) -> tuple[Comment, ...]:
    comments = []
    for index, token in enumerate(tokens):
        if token.type == "html_block":
            # ブロックの最後の改行は、行の終わりであって、閉じていないコメントの一部ではない
            content = token.content.removesuffix("\n")
            spans = [found.span() for found in _HTML_COMMENT_PATTERN.finditer(content)]
        elif token.type == "inline":
            content = token.content
            spans = list(_inline_comment_spans(token.children))
        else:
            continue
        if not spans:
            continue
        first, last = token.map
        locate = _source_locator(content, lines[first + offset : last + offset])
        in_heading = index > 0 and tokens[index - 1].type == "heading_open"
        for start, end in spans:
            start_line, start_column = locate(start)
            end_line, end_column = locate(end)
            start_line += first + offset
            end_line += first + offset
            source = "".join(lines[start_line : end_line + 1])
            tail = len(lines[end_line]) - end_column
            comments.append(
                Comment(
                    text=source[start_column : len(source) - tail],
                    start_line=start_line,
                    start_column=start_column,
                    end_line=end_line,
                    end_column=end_column,
                    in_heading=in_heading,
                )
            )
    return tuple(comments)


def _inline_comment_spans(
    children: list[Token] | None, base: int = 0
) -> Iterator[tuple[int, int]]:
    """インラインのコメントの、段落のソースの中の（開始、終了）。`base` は、`children` のソースの始まりの位置。"""
    for child in children or ():
        if child.type == "html_inline" and child.content.startswith("<!--"):
            yield base + child.meta["pos"], base + child.meta["end"]
        elif child.type == "image":
            # 画像の説明は別に解析されるので、位置は説明の始まり（`![` の次）から数えてある
            yield from _inline_comment_spans(
                child.children, base + child.meta["pos"] + len("![")
            )


def _source_locator(
    content: str, source: list[str]
) -> Callable[[int], tuple[int, int]]:
    """ブロックのソース `content` の中の位置を、原文の行 `source` の中の（行、桁）に変える関数を返す。

    解析器は、ブロックのソースから、引用とリストの記号・字下げ・見出しの記号を除き、前後の空白を落とす。どの行も、残った
    文字は原文の行に続けて現れるので、行の中のその場所を基準に桁を求める。除かれた部分は後ろに空白と `#` しか
    残さないので、同じ文字列が 2 か所にあっても、最後のものが求める場所である。
    """
    rows = content.split("\n")
    # 解析器は、改行をそろえ、NUL を U+FFFD に替える
    source = [line.rstrip("\r\n").replace("\0", "\ufffd") for line in source]
    # 前の空白を落とすときに、空白だけの行がまるごと落ちることがある
    skipped = 0
    while rows[0].strip() not in source[skipped]:
        skipped += 1

    def locate(position: int) -> tuple[int, int]:
        row = content.count("\n", 0, position)
        line = source[row + skipped]
        visible = rows[row].strip()
        if not visible:
            return row + skipped, len(line)
        column = position - (content.rfind("\n", 0, position) + 1)
        indent = len(rows[row]) - len(rows[row].lstrip())
        return row + skipped, line.rfind(visible) + column - indent

    return locate


def _read_headings(
    tokens: list[Token], offset: int, line_count: int
) -> tuple[Heading, ...]:
    raw: list[tuple[int, Token, int, int]] = []
    for index, token in enumerate(tokens):
        if token.type != "heading_open":
            continue
        inline = tokens[index + 1]
        start, end = token.map
        raw.append(
            (
                int(token.tag[1:]),
                inline,
                start + offset,
                end + offset,
            )
        )

    anchors = AnchorGenerator()
    anchors_before_id = AnchorGenerator()
    headings = []
    for position, (level, inline, start, end) in enumerate(raw):
        section_end = line_count
        for later_level, _inline, later_start, _end in raw[position + 1 :]:
            if later_level <= level:
                section_end = later_start
                break
        section_id, id_markup = _heading_id(inline)
        display = _display_text(inline)
        # コメント形式の ID は描画されないので表示文字列に入らない。直前の空白は、GitHub が見出しの末尾に
        # 残してアンカーの末尾に `-` を付けるので、`display` に残す（`shown` は付与前の見出しの文字列）。
        shown = display.rstrip()
        if (
            section_id is not None
            and id_markup == section_id
            and shown.endswith(section_id)
        ):
            shown = shown[: len(shown) - len(section_id)].rstrip()
        headings.append(
            Heading(
                level=level,
                text=inline.content,
                start_line=start,
                end_line=end,
                section_end_line=section_end,
                section_id=section_id,
                id_markup=id_markup,
                anchor=anchors.slug(display),
                anchor_before_id=anchors_before_id.slug(shown),
                anchor_base=anchor_base(display),
                anchor_base_before_id=anchor_base(shown),
            )
        )
    return tuple(headings)


def _display_text(inline: Token) -> str:
    """強調・リンクなどの記号を除いた表示文字列（アンカーの元）。"""
    parts: list[str] = []
    for child in inline.children or []:
        if child.type in ("text", "text_special", "code_inline"):
            parts.append(child.content)
        elif child.type in ("softbreak", "hardbreak"):
            parts.append("\n")
        elif child.type == "image":
            parts.append(_alt_text(child))
    return "".join(parts)


def _alt_text(image: Token) -> str:
    """画像の説明（`alt`）の文字列。説明の中の画像（`![a ![b](x)](y)`）の説明も含める（CommonMark の仕様）。"""
    parts: list[str] = []
    for child in image.children or []:
        if child.type in ("text", "text_special", "code_inline"):
            parts.append(child.content)
        elif child.type == "image":
            parts.append(_alt_text(child))
    return "".join(parts)


def _read_references(env: dict, offset: int) -> tuple[ReferenceDefinition, ...]:
    definitions = []
    for label, entry in env.get("references", {}).items():
        title = entry.get("title") or ""
        words = title.split()
        last = words[-1] if words else None
        dlid = last if last is not None and is_dlid(last) else None
        preceding = words[-2] if len(words) >= 2 else None
        href = entry["href"]
        path, fragment = split_destination(href)
        start, end = entry["map"]
        definitions.append(
            ReferenceDefinition(
                label=label,
                href=href,
                title=title,
                path=path,
                fragment=fragment,
                dlid=dlid,
                preceding_word=preceding if dlid is not None else None,
                start_line=start + offset,
                end_line=end + offset,
            )
        )
    return tuple(definitions)


def _read_duplicate_definitions(
    tokens: list[Token], env: dict, offset: int
) -> tuple[DuplicateDefinition, ...]:
    # 解析器の重複の一覧のラベルは大文字にそろえてあるので、原文の表記は、同じ行のリンク定義のトークンから取る
    labels = {
        token.map[0]: token.meta["label"]
        for token in tokens
        if token.type == "definition"
    }
    return tuple(
        DuplicateDefinition(label=labels[start], line=start + offset)
        for start in (entry["map"][0] for entry in env.get("duplicate_refs", ()))
    )


def _read_links(tokens: list[Token], offset: int) -> tuple[Link, ...]:
    links = []
    for token in tokens:
        if token.type != "inline":
            continue
        # 段落が複数行のとき、リンクの行は段落の先頭行に、段落のソースのリンクの位置までの改行の数を足したものである。
        first_line = (token.map[0] if token.map else 0) + offset
        for child in token.children or []:
            if child.type != "link_open":
                continue
            line = first_line + token.content.count("\n", 0, child.meta["pos"])
            links.append(_link(child, line))
    return tuple(links)


def _link(token: Token, line: int) -> Link:
    return Link(
        kind="autolink" if token.markup == "autolink" else "link",
        href=str(token.attrGet("href") or ""),
        title=_title(token),
        line=line,
        uses_definition="label" in token.meta,
    )


def _title(token: Token) -> str | None:
    value = token.attrGet("title")
    return None if value is None else str(value)


def has_scheme(href: str) -> bool:
    """スキームの付いた宛先（`https:` など）か。参照として扱わない（DES-008 §2 規則 6）。"""
    return _SCHEME_PATTERN.match(href) is not None


def split_destination(href: str) -> tuple[str, str | None]:
    """宛先を最初の `#` で、（パス、フラグメント）に分け、どちらもパーセント符号化をデコードして返す。

    `#` が無ければフラグメントは `None`。パスが空なら参照元の文書自身を指す（規則 7・8）。
    """
    path, separator, fragment = href.partition("#")
    # ファイル名中の %3F は区切りではない。クエリはリンク先の照合に使わない。
    return unquote(path.partition("?")[0]), (unquote(fragment) if separator else None)


class AnchorGenerator:
    """見出しの表示文字列からアンカーを作る。同じ文書の重複には、2 つ目以降に `-1`、`-2` を付ける。"""

    def __init__(self) -> None:
        self._occurrences: dict[str, int] = {}

    def slug(self, display_text: str) -> str:
        base = anchor_base(display_text)
        slug = base
        while slug in self._occurrences:
            self._occurrences[base] += 1
            slug = f"{base}-{self._occurrences[base]}"
        self._occurrences[slug] = 0
        return slug


def anchor_base(display_text: str) -> str:
    """小文字にし、DES-008 §2 の文字を取り除き、半角空白を `-` に置き換える（重複の連番は付けない）。"""
    kept = []
    for char in display_text.lower():
        if _anchor_removes(char):
            continue
        kept.append("-" if char == " " else char)
    return "".join(kept)


def _anchor_removes(char: str) -> bool:
    category = unicodedata.category(char)
    if category in _ANCHOR_REMOVED_CATEGORIES:
        return True
    if category == "Pd":
        return char != "-"
    if category == "So" and any(
        low <= ord(char) <= high for low, high in _ALPHABETIC_SYMBOL_RANGES
    ):
        return False
    if category[0] == "S":
        return True
    if category[0] == "Z":
        return char != " "
    return False
