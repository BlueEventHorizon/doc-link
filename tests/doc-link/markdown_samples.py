"""並べ方の組み合わせで確かめるテストのための、無作為な Markdown の文書と、見出しの直後への行の追加。

手で選んだ例では、引用・リスト・HTML ブロック・コードなどの並び方を網羅できない。乱数の種を固定し、毎回同じ文書を返す。
本番のコードは、見出しの位置を得るためだけに使う。
"""

import random
import re
import sys
from collections.abc import Iterator
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / "plugins" / "doc-link" / "scripts")
)

from markdown_reader import read_document, split_lines  # noqa: E402

#: 文書の部品。コメントの中身は `memo`、コードの中の例示の中身は `sample` とし、書き換えるときに見分けられるようにする
PARTS = (
    "# A\n",
    "## B\n",
    "## C<!-- dl-0123ab -->\n",
    "S\n===\n",
    "S\nT\n---\n",
    "> # Q\n",
    "> S\n> ===\n",
    "- # L\n",
    "- S\n  ===\n",
    "1. # O\n",
    "> - # M\n",
    "body\n",
    "\n",
    "\n",
    "\n",
    "> b\n",
    ">\n",
    "  item\n",
    "<!-- memo -->\n",
    "> <!-- memo -->\n",
    "- <!-- memo -->\n",
    "<!-- memo\n\nmemo -->\n",
    "text <!-- memo --> y\n",
    "x <!-- memo\nmemo --> z\n",
    "x <!-- memo\nmemo -->\n",
    "![a <!-- memo --> b](c.png)\n",
    "`<!-- sample -->` <!-- memo --> z\n",
    "```\n<!-- sample -->\n```\n",
    "```\n",
    "    code\n",
    "    <!-- sample -->\n",
    "<div>\n",
    "<div><!-- memo --> <!-- memo -->\n",
    "</div>\n",
    "[a]: b\n",
    '[c]: d\n  "t"\n',
)

_BLANK_LINE = re.compile(r"[ \t>]*[\r\n]*")
_LINE_END = re.compile(r"\r\n|\r|\n")


def random_documents(count: int, seed: int = 1) -> Iterator[str]:
    """部品を並べた文書を `count` 件返す。CRLF の文書と、改行で終わらない文書を、それぞれ約 3 割含む。"""
    generator = random.Random(seed)
    for _ in range(count):
        text = "".join(generator.choices(PARTS, k=generator.randint(1, 8)))
        if generator.random() < 0.3:
            text = text.rstrip("\n")
        if generator.random() < 0.3:
            text = text.replace("\n", "\r\n")
        yield text


def insert_after_heading(text: str, heading_index: int, line: str) -> str:
    """見出しの後の、最初の空行でない行の直前に、1 行と空行 1 つを加える。

    引用とリストの中の見出しでは、その続きになるように、行の先頭をそろえる。節に見出しと空行のほかが無ければ、節の終わりに
    加える。文書の最後に加えるときは、後ろの空行を付けず、改行で終わっているかを変えない。
    """
    lines = split_lines(text)
    heading = read_document(text).headings[heading_index]
    first = lines[heading.start_line]
    if heading.end_line - heading.start_line == 1:
        before = first[: first.index("#")]
    else:
        before = first[: first.rindex(heading.text.split("\n")[0].strip())]
    prefix = "".join(char if char in "> \t" else " " for char in before)
    line_end = (_LINE_END.search(first) or _LINE_END.search(text) or ["\n"])[0]

    at = heading.end_line
    while at < heading.section_end_line and _BLANK_LINE.fullmatch(lines[at]):
        at += 1
    if at < len(lines):
        lines[at:at] = [prefix + line + line_end, prefix.rstrip() + line_end]
    elif lines[-1].endswith(("\n", "\r")):
        lines.append(prefix + line + line_end)
    else:
        lines.append(line_end + prefix + line)
    return "".join(lines)
