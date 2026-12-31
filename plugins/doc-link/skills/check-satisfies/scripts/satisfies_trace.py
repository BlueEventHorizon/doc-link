"""名指しされた文書の節どうしの対応を、[充足の宣言]から求める（check-satisfies だけが使う。何も書き込まない）。

DES-019 §10.5 と REQ-009「対応の照会」を実装する。入口 script ではないので、PEP 723 とロックは持たない。

- `locate_documents`: 名指しされた文書を決める。[文書 ID]は、[DLID 索引]の記録でなく、節の探索で決める
- `trace`: すべての節の対応、変わった[満たす先]、まだ確かめていない[満たす先]、宣言の誤りを求める

このモジュールが持たないもの: 文書を読んで[DLID]を探すこと（`section_lookup`）、宣言の書式と確認の記録の比べ方
（`satisfies`）、パスで名指しされた文書を決めることと節の一覧（`named_documents`）、漏れかどうかの判定（呼び出し元が行う）。

決まり

- 節の `satisfies` は、宣言に書かれたとおりの並びである。誤りに当たる[満たす先]も含む。宣言でない候補（`misplaced`・
  `invalid_format` と、2 つ目以降の `multiple`）の中身は含まない
- 節の `satisfied_by` は、名指しされた文書の中の宣言だけから集める。並びは、文書の順、文書の中の出現順である
- 誤りに当たる[満たす先]は、`satisfied_by`・`changed`・`unconfirmed` に入れない。相手の節が決まらないためである
- [満たす先]の文書は、名指しされていなくても比べる。[内容ハッシュ]は、確認の記録のある[満たす先]だけ計算する

仕様の解釈（設計書が定めていない点）

- [セクション ID]の無い節が[満たす節]のとき、`satisfied_by` には `null` を入れる。省くと、満たされている節が、
  どの節にも満たされていないように見えるためである
- その節自身を並べ、その[セクション ID]が 2 か所以上にもあるときは、`self` と `duplicated` の両方を返す。どちらも
  直す必要があるためである
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from markdown_reader import Heading
from named_documents import (
    UNRESOLVED_ID,
    NamedDocument,
    NamedDocuments,
    Unexamined,
    locate_all,
    sections_of,
)
from project_documents import Document
from satisfies import (
    DOCUMENT_ID,
    FAULT_KINDS,
    confirmation_matches,
    confirmation_of,
)
from section_lookup import RESULT_DUPLICATED, RESULT_NOT_FOUND, SectionLookup

#: その節自身を[満たす先]に並べた
SELF = "self"
#: 宣言の誤りの種類のすべて
ERROR_KINDS = (*FAULT_KINDS, RESULT_NOT_FOUND, RESULT_DUPLICATED, DOCUMENT_ID, SELF)


@dataclass(frozen=True)
class Trace:
    """対応の照会の結果。配列の要素は、結果ファイルに書く形である。"""

    documents: list[dict] = field(default_factory=list)
    changed: list[dict] = field(default_factory=list)
    unconfirmed: list[dict] = field(default_factory=list)
    errors: list[dict] = field(default_factory=list)


def locate_documents(
    root: Path, values: Iterable[str], follow_outside: bool, lookup: SectionLookup
) -> tuple[list[NamedDocument[Document]], list[dict]]:
    """（名指しされた文書、調べられなかった指定）を、渡された順に返す。`lookup` が読んだ文書を使い回す。"""
    documents = NamedDocuments(root, follow_outside, lookup.read)
    return locate_all(values, documents, lambda dlid: _locate_by_id(dlid, lookup))


def trace(named: Sequence[NamedDocument[Document]], lookup: SectionLookup) -> Trace:
    """名指しされた文書の、節どうしの対応を求める。"""
    result = Trace()
    satisfied_by: dict[str, list[str | None]] = {}

    @cache
    def hash_of(dlid: str) -> str:
        return lookup.find(dlid).located.content_hash()

    for item in named:
        declarations = item.document.declarations
        errors = [
            _place(item.path, fault.heading, fault.line)
            | {"kind": fault.kind, "dlid": None, "message": fault.describe()}
            for fault in declarations.faults
        ]
        for declaration in declarations.declarations:
            heading = declaration.heading
            place = _place(item.path, heading, declaration.line)
            for target in declaration.targets:
                dlid = target.dlid
                found = _target_errors(dlid, heading, lookup)
                if found:
                    errors += [
                        place | {"kind": kind, "dlid": dlid, "message": message}
                        for kind, message in found
                    ]
                    continue
                satisfied_by.setdefault(dlid, []).append(heading.section_id)
                if target.confirmation is None:
                    result.unconfirmed.append(place | {"target": dlid})
                elif not confirmation_matches(target.confirmation, hash_of(dlid)):
                    result.changed.append(
                        place
                        | {
                            "target": dlid,
                            "record": target.confirmation,
                            "current": confirmation_of(hash_of(dlid)),
                        }
                    )
        result.errors.extend(sorted(errors, key=lambda error: error["line"]))

    # その節を満たす節は、すべての文書の宣言を読み終えてから決まる
    result.documents.extend(_document_of(item, satisfied_by) for item in named)
    return result


def _locate_by_id(dlid: str, lookup: SectionLookup) -> str:
    found = lookup.find(dlid)
    if found.located is None:
        raise Unexamined(UNRESOLVED_ID, found.describe_failure(dlid))
    if found.located.heading is not None:
        raise Unexamined(
            UNRESOLVED_ID,
            f"{dlid} はセクション ID である（{found.located.path}:{found.located.start_line}）。"
            "文書 ID かファイルのパスを渡す",
        )
    return found.located.path


def _target_errors(
    dlid: str, heading: Heading, lookup: SectionLookup
) -> list[tuple[str, str]]:
    """`heading` の節が並べた[満たす先]の、誤りの種類と説明。誤りが無ければ空。"""
    errors = []
    if dlid == heading.section_id:
        errors.append((SELF, f"満たす先に、その節自身が並んでいる: {dlid}"))
    found = lookup.find(dlid)
    if found.located is None:
        errors.append((found.result, found.describe_failure(dlid)))
    elif found.located.heading is None:
        errors.append(
            (
                DOCUMENT_ID,
                f"満たす先に、節でなく文書 ID が並んでいる: {dlid}（{found.located.path}）",
            )
        )
    return errors


def _place(path: str, heading: Heading | None, line: int) -> dict:
    """宣言か候補の位置。`line` は 0 始まりで受け取る。`heading` は、最初の見出しより前なら `None`。"""
    return {
        "section_id": None if heading is None else heading.section_id,
        "path": path,
        "line": line + 1,
    }


def _document_of(
    item: NamedDocument[Document], satisfied_by: dict[str, list[str | None]]
) -> dict:
    # 宣言の無い節は入らない。見出しは、始まる行で見分ける
    satisfies = {
        declaration.heading.start_line + 1: [
            target.dlid for target in declaration.targets
        ]
        for declaration in item.document.declarations.declarations
    }
    return {
        "path": item.path,
        "doc_link_id": item.document.doc_id,
        "requested": item.requested,
        "sections": [
            section
            | {
                "satisfies": satisfies.get(section["start_line"], []),
                "satisfied_by": satisfied_by.get(section["section_id"], []),
            }
            for section in sections_of(item.document.parsed)
        ],
    }
