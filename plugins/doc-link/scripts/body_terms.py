"""検索のタスクの語を、文書の本文と照合する共通モジュール（DES-006 §2「本文の語の照合」、REQ-004 FR-006）。

[検索 AI]に見せる[文書情報]（タイトル・目的・内容概要・適用作業・キーワード・見出し）は、本文の語を網羅しない。
本文にしか無い語（要件の番号、関数名、設定のキーなど）でタスクが書かれたとき、[検索 AI]には手がかりが無い。
このモジュールは、タスクから語を取り出し、各文書の本文にその語があるかを、決定論的に調べる。調べた結果は
[検索 AI]の判断の材料であり、文書を候補から外す根拠にはしない（語が無い文書も、[検索 AI]が判定する）。

入口 script ではないので、PEP 723 とロックは持たない。標準ライブラリと `markdown_reader` だけを使う。

## 語

タスクを NFKC で正規化し、ASCII の英数字が `-`・`_`・`.` でつながった 1 かたまりを、1 つの語とする
（例: `FR-021`、`docdb_failed`、`config.json`）。日本語の語は取り出さない（語の境界を、辞書なしには決められない
ため。日本語の意味の関連は、[検索 AI]が[文書情報]から判断する）。英字を 1 つも含まないかたまり（`3`、`0.5` など）と、
1 文字のかたまりは、語としない。大文字と小文字は区別しない。同じ語は 1 回だけ取り出し、タスクでの最初の書き方を保つ。

## 照合

本文（frontmatter を除く）の各行を、NFKC で正規化して小文字にし、語の前後が ASCII の英数字でない位置を一致とする
（`db` は `docdb_failed` の中では一致しない。`index_docs` は `index_docs.py` に一致する）。行は、その行を含む
最も内側の見出しのセクションに属する。見出しの読取りは `markdown_reader`（DES-008）による。

## 仕様の解釈（設計書が値を定めていない点）

- 語ごとに見せる行の数の上限 `MAX_LINES_PER_TERM` と、1 行の文字数の上限 `MAX_LINE_CHARS` は、暫定の値である
  （設計書では TBD。実測で決める）。上限を超えた行は見せないが、一致の数（`count`）には数える
"""

import re
import unicodedata

import markdown_reader

MAX_LINES_PER_TERM = 3
MAX_LINE_CHARS = 200

_TERM_PATTERN = re.compile(r"[A-Za-z0-9]+(?:[-_.][A-Za-z0-9]+)*")
_LETTER_PATTERN = re.compile(r"[A-Za-z]")


def _fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text).lower()


def extract_terms(task: str) -> list[str]:
    """タスクから語を取り出す。並びはタスクでの出現の順で、同じ語（大文字小文字を区別しない）は 1 回だけ。"""
    terms: list[str] = []
    seen: set[str] = set()
    for match in _TERM_PATTERN.finditer(unicodedata.normalize("NFKC", task)):
        term = match.group(0)
        key = term.lower()
        if len(term) < 2 or not _LETTER_PATTERN.search(term) or key in seen:
            continue
        seen.add(key)
        terms.append(term)
    return terms


def _matcher(term: str) -> re.Pattern:
    return re.compile(r"(?<![a-z0-9])" + re.escape(term.lower()) + r"(?![a-z0-9])")


def _shorten(line: str) -> str:
    """見せる行にする。[DLID]を取り除き（検索 AI に ID を見せない）、空白を詰め、長い行は切る。"""
    text = " ".join(markdown_reader.DLID_PATTERN.sub("", line).split())
    if len(text) > MAX_LINE_CHARS:
        return text[:MAX_LINE_CHARS] + "…"
    return text


def match_document(text: str, terms: list[str]) -> dict[str, dict]:
    """文書の本文で、語ごとの一致を調べる。

    返すのは、一致のあった語だけを持つ表（語 → `count`・`section_ids`・`lines`）である。`section_ids` は、
    一致した行が属するセクションの[セクション ID]（出現の順。重ねない。[セクション ID]の無い見出しと、
    最初の見出しより前の行は入らない）。`lines` は、一致した行（[DLID]を取り除き、空白を詰め、長い行は切る）の
    先頭の `MAX_LINES_PER_TERM` 行。
    """
    if not terms:
        return {}
    document = markdown_reader.read_document(text)
    start = document.frontmatter.body_start_line if document.frontmatter.present else 0
    headings = sorted(document.headings, key=lambda heading: heading.start_line)
    matchers = {term: _matcher(term) for term in terms}
    found: dict[str, dict] = {}
    position = -1
    for index in range(start, len(document.lines)):
        while (
            position + 1 < len(headings) and headings[position + 1].start_line <= index
        ):
            position += 1
        line = document.lines[index]
        folded = _fold(line)
        for term, matcher in matchers.items():
            count = sum(1 for _ in matcher.finditer(folded))
            if count == 0:
                continue
            entry = found.setdefault(term, {"count": 0, "section_ids": [], "lines": []})
            entry["count"] += count
            section_id = headings[position].section_id if position >= 0 else None
            if section_id is not None and section_id not in entry["section_ids"]:
                entry["section_ids"].append(section_id)
            if len(entry["lines"]) < MAX_LINES_PER_TERM:
                entry["lines"].append(_shorten(line))
    return found
