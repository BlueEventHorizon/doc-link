"""[正式な参照]の抽出を持つ共通モジュール（何も書き込まない）。

DES-007 §1・DES-008 §2 と REQ-001 D-032 を実装する。check-links・check-impact・index-docs など複数の SKILL の
script が import して使う。入口 script ではないので、PEP 723 とロックは持たない（使う script が宣言する）。
文書の解析は `markdown_reader.read_document` の結果を使い、title の記録語の形式判定は
`content_hash.read_recorded_hash` を使う。独自の正規表現でブロック構造を判定しない。

[正式な参照]は、リファレンスリンクの定義のうち、title の最後の語が[DLID]であるものである。
次のものは[正式な参照]にしない（判定は `markdown_reader` の結果に従う）: title に[DLID]の無い定義、インラインリンク、
画像、autolink・HTML の `<a>`、スキーム付きの宛先、コードブロック・HTML ブロック内の定義、定義の無いラベルを使った
リンク、宛先に空白を含むなど成立しない書き方。[DLID]入りの title を持つインラインリンクは check-links が報告する。

このモジュールが持たないもの（別の部品の範囲）: 指定ディレクトリの実走査による検査（`reference_check`）、
参照記述の比較、[ToC]との照合。

仕様の解釈（設計書が値や形式を定めていない点）

- 参照先が文書の[DLID]か[セクション ID]かは、抽出では区別しない（走査の結果で決まる）
- `line` は、定義の開始行の 0 始まりの行番号（文書全体。frontmatter を含む）
- 参照は定義の開始行の順に返す

参照の利用（`extract_uses`。DES-007 §5）

[正式な参照]の定義を使う本文のリンク（`[表示][ラベル]`・`[ラベル][]`・`[ラベル]`）の位置を取り出す。

- markdown-it-py は、定義を使うリンクを、定義の宛先と title を持つリンクとして返す。定義の行を空行にして読み直しても
  残るリンク（`markdown_reader.read_without_definitions`）は、定義に依存しないインラインリンクなので除く。除くのは、
  行・宛先・title が同じものを、残ったリンクの数だけである
- title の最後の語が[DLID]で、宛先にスキームが無いものだけを返す（[正式な参照]と同じ条件）
- 画像、コードの中、定義の無いラベル、frontmatter、見出しの行の末尾の[DLID]は、パーサーがリンクにしないので返らない
- `line` は、リンクを含むブロックの開始行に、リンクより前の改行の数を足したもの（0 始まり。文書全体）
- 同じラベルの定義が複数あり、2 つ目以降が 1 つ目と同じ宛先・title を持つ文書では、その利用を
  インラインリンクと見分けられず、返さない（2 つ目以降の定義は、読み直した文書で有効になるため）
"""

from collections import Counter
from dataclasses import dataclass

from content_hash import read_recorded_hash
from markdown_reader import (
    MarkdownDocument,
    find_dlid_at_end,
    has_scheme,
    read_document,
    read_without_definitions,
)


@dataclass(frozen=True)
class FormalReference:
    """[正式な参照]。`recorded_hash` は title に記録した[内容ハッシュ]で、無ければ `None`（記録なし）。

    `path`・`fragment` は、パーセント符号化をデコードした値。`path` が空なら参照元の文書自身を指す。
    `fragment` は `#` が無ければ `None`。
    """

    dlid: str
    recorded_hash: str | None
    label: str
    path: str
    fragment: str | None
    line: int

    def to_dict(self) -> dict:
        return {
            "dlid": self.dlid,
            "recorded_hash": self.recorded_hash,
            "label": self.label,
            "path": self.path,
            "fragment": self.fragment,
            "line": self.line,
        }


def extract_from_document(document: MarkdownDocument) -> tuple[FormalReference, ...]:
    """解析済みの文書から[正式な参照]を取り出す。"""
    found = []
    for definition in document.references:
        if definition.dlid is None or has_scheme(definition.href):
            continue
        found.append(
            FormalReference(
                dlid=definition.dlid,
                recorded_hash=read_recorded_hash(definition),
                label=definition.label,
                path=definition.path,
                fragment=definition.fragment,
                line=definition.start_line,
            )
        )
    found.sort(key=lambda reference: reference.line)
    return tuple(found)


def extract_references(text: str) -> tuple[FormalReference, ...]:
    """文書の原文から[正式な参照]を取り出す。"""
    return extract_from_document(read_document(text))


@dataclass(frozen=True)
class ReferenceUse:
    """[正式な参照]の定義を使う本文のリンク 1 件。`dlid` は定義の title の最後の語、`line` は 0 始まり。"""

    dlid: str
    line: int


def extract_uses(document: MarkdownDocument) -> tuple[ReferenceUse, ...]:
    """解析済みの文書から、[正式な参照]の定義を使う本文のリンクを、出現の順に取り出す。"""
    inline = Counter(
        (link.line, link.href, link.title)
        for link in read_without_definitions(document).links
        if link.kind == "link"
    )
    found = []
    for link in document.links:
        if link.kind != "link" or link.title is None or has_scheme(link.href):
            continue
        dlid = find_dlid_at_end(link.title)
        if dlid is None:
            continue
        key = (link.line, link.href, link.title)
        if inline[key] > 0:
            inline[key] -= 1
            continue
        found.append(ReferenceUse(dlid=dlid, line=link.line))
    return tuple(found)
