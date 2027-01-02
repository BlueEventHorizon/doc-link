"""[充足の宣言]の書き込みの計画を作るモジュール（update-satisfies だけが使う。何も書き込まない）。

DES-019 §9.1 と REQ-009「宣言の書き込み」を実装する。入口 script ではないので、PEP 723 とロックは持たない。

- `RecordedScopes`: 記録されたすべての[文書スコープ]に、文書が入っているかを決める
- `make_plan`: 渡された組から、文書ごとの計画を作る。失敗の条件に当たるものがあれば、すべてを `PlanRejected` で返す

このモジュールが持たないもの: 引数の形（入口が組にする）、節を探すこと（`section_lookup`）、宣言の書式と確認の記録の
作り方（`satisfies`）、書く位置と書き込み（`satisfies_writer`）。

決まり

- 文書を読み直さない。`SectionLookup` が読んだ文書と、その原文を計画に入れる。書く側が、計画の後の編集を見つけられる
  ようにするためである
- 誤りは、最初の 1 件で止めずにすべて集める。1 件でもあれば、計画を返さない
- [内容ハッシュ]は、確認の記録を新しく書く[満たす先]だけ計算する

仕様の解釈（設計書が定めていない点）

- 1 つの[DLID]が複数の条件に当たるときは、それぞれを 1 件とする。ただし、[DLID]の書式に合わない値は、それだけを返す。
  見つからないことも宣言に無いことも、書式が誤っている結果だからである
- 書き込む節を 1 か所に決められないときと、宣言に誤りがあるときは、更新する[満たす先]が宣言にあるかを確かめない。
  比べる宣言が決まらないためである
- 同じ理由と説明の誤りは、1 件にまとめる。複数の組が、同じ見つからない[満たす先]を持つときなどである
"""

import os
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from pathlib import Path

import scope_registry
import target_spec
from markdown_reader import Heading, is_dlid
from project_documents import Document
from satisfies import (
    DOCUMENT_ID,
    Declaration,
    Satisfaction,
    SatisfiedTarget,
    confirmation_of,
    declaration_comment,
    satisfaction_of,
)
from section_lookup import Located, SectionLookup

# 誤りの理由。ほかに、節の探索の結果（`section_lookup` の `RESULT_NOT_FOUND`・`RESULT_DUPLICATED`）と、`satisfies` の
# `NOT_SECTION`・`DOCUMENT_ID`・`FAULT_KINDS` を使う
#: [DLID]の書式に合わない
INVALID_DLID = "invalid_dlid"
#: 書き込む節と[満たす先]が、同じ節である
SELF = "self"
#: 同じ節への組が 2 つ以上ある
REPEATED_SECTION = "repeated_section"
#: 確認の記録を更新する[満たす先]が、その節の宣言に無い
NOT_DECLARED = "not_declared"
#: 書き込む節の文書が、どの[文書スコープ]にも入っていない
OUT_OF_SCOPE = "out_of_scope"


class Kind(StrEnum):
    """組の種類。値は、`--requests-file` の要素の項目の名前である。"""

    #: 宣言を置き換え、記録の無い[満たす先]に、今の値を記録する
    SET = "satisfies"
    #: 宣言を置き換え、新しい記録を付けない
    SET_UNCONFIRMED = "unconfirmed"
    #: 宣言にある[満たす先]の、確認の記録だけを今の値に更新する
    CONFIRM = "confirm"


@dataclass(frozen=True)
class Request:
    """書き込みの組 1 つ。

    `kind` が `CONFIRM` なら、宣言にある `targets` の記録を更新する。ほかは、`section` の宣言を `targets` に置き換える
    （空なら消す）。
    """

    section: str
    targets: tuple[str, ...]
    kind: Kind = Kind.SET


@dataclass(frozen=True)
class PlanError:
    """失敗の条件に当たった[DLID] 1 件。`message` は、理由の説明（自然文）。"""

    dlid: str
    reason: str
    message: str


class PlanRejected(Exception):
    """失敗の条件に当たるものがあり、計画を作らない。`errors` は、当たったすべて（1 件以上）。"""

    def __init__(self, errors: Iterable[PlanError]) -> None:
        self.errors = tuple(errors)
        super().__init__("; ".join(error.message for error in self.errors))


@dataclass(frozen=True)
class SectionPlan:
    """書き換える節 1 つ。`heading` は、読んだ文書の見出し。`before` は今の宣言で、無ければ `None`。

    `targets` は、新しい宣言の[満たす先]の並び。空なら、宣言を消す。
    """

    heading: Heading
    before: Declaration | None
    targets: tuple[SatisfiedTarget, ...]

    @property
    def before_text(self) -> str | None:
        """今の宣言の文字列。無ければ `None`。"""
        return None if self.before is None else self.before.comment.text

    @property
    def after_text(self) -> str | None:
        """新しい宣言の文字列。消すなら `None`。"""
        return declaration_comment(self.targets) if self.targets else None


@dataclass(frozen=True)
class DocumentPlan:
    """1 つの文書の計画。`document` は読んだ文書、`sections` は書き換える節（渡された順。1 つ以上）。"""

    path: str
    document: Document
    sections: tuple[SectionPlan, ...]

    @property
    def source_bytes(self) -> bytes:
        """読んだ時の原文。"""
        return self.document.source_bytes


@dataclass(frozen=True)
class UnchangedSection:
    """今の宣言と同じなので書かない節。`line` は宣言の行（1 始まり）、`text` は宣言の文字列。宣言が無ければ `None`。"""

    section_id: str
    path: str
    line: int | None
    text: str | None


@dataclass(frozen=True)
class Plan:
    documents: tuple[DocumentPlan, ...]
    unchanged: tuple[UnchangedSection, ...]


class RecordedScopes:
    """記録されたすべての[文書スコープ]に入っている文書。実体で比べる。

    作るときに記録を読む。記録が無い・読めないときは、`target_spec.TargetSpecError` を送出する。
    """

    def __init__(self, root: str | Path) -> None:
        self._root = os.path.abspath(root)
        self._real_paths = target_spec.RealPaths(self._root)
        spec = scope_registry.all_recorded_spec(self._root)
        files = target_spec.expand(spec, self._root).files
        self._entities = frozenset(map(self._entity, files))

    def _entity(self, path: str) -> str:
        return self._real_paths.path(os.path.join(self._root, path))

    def contains(self, path: str) -> bool:
        """`path`（ルート相対）の文書が、どれかの[文書スコープ]に入っているか。"""
        return self._entity(path) in self._entities


def make_plan(
    requests: Iterable[Request],
    lookup: SectionLookup,
    is_in_scope: Callable[[str], bool],
) -> Plan:
    """渡された組の計画を作る。失敗の条件に当たるものがあれば `PlanRejected`。

    `is_in_scope` は、ルート相対のパスの文書へ書き込んでよいか（`RecordedScopes.contains`）。
    """
    requests = tuple(requests)
    satisfactions = {
        request.section: satisfaction_of(request.section, lookup.find(request.section))
        for request in requests
    }
    errors = _errors_of(requests, satisfactions, lookup, is_in_scope)
    if errors:
        raise PlanRejected(errors)

    @cache
    def current(dlid: str) -> SatisfiedTarget:
        """確認の記録が今の値の[満たす先]。"""
        located = lookup.find(dlid).located
        return SatisfiedTarget(dlid, confirmation_of(located.content_hash()))

    sections: dict[str, tuple[Located, list[SectionPlan]]] = {}
    unchanged = []
    for request in requests:
        located = lookup.find(request.section).located
        satisfaction = satisfactions[request.section]
        targets = _new_targets(request, satisfaction.targets, current)
        before = satisfaction.declaration
        if targets != satisfaction.targets:
            _, planned = sections.setdefault(located.path, (located, []))
            planned.append(SectionPlan(located.heading, before, targets))
            continue
        unchanged.append(
            UnchangedSection(
                request.section,
                located.path,
                None if before is None else before.line + 1,
                None if before is None else before.comment.text,
            )
        )
    documents = tuple(
        DocumentPlan(path, located.document, tuple(planned))
        for path, (located, planned) in sections.items()
    )
    return Plan(documents, tuple(unchanged))


def _new_targets(
    request: Request,
    declared: tuple[SatisfiedTarget, ...],
    current: Callable[[str], SatisfiedTarget],
) -> tuple[SatisfiedTarget, ...]:
    """新しい宣言の[満たす先]の並び。`declared` は、今の宣言の並び。"""
    if request.kind is Kind.CONFIRM:
        return tuple(
            current(target.dlid) if target.dlid in request.targets else target
            for target in declared
        )
    # 既にある記録は、満たす先が変わっていても変えない。変えると、見直していない変更まで、確かめたことになる
    recorded = {
        target.dlid: target for target in declared if target.confirmation is not None
    }
    added = SatisfiedTarget if request.kind is Kind.SET_UNCONFIRMED else current
    return tuple(
        recorded.get(dlid) or added(dlid) for dlid in dict.fromkeys(request.targets)
    )


# --- 失敗の条件 -----------------------------------------------------------------


def _errors_of(
    requests: tuple[Request, ...],
    satisfactions: dict[str, Satisfaction],
    lookup: SectionLookup,
    is_in_scope: Callable[[str], bool],
) -> list[PlanError]:
    """失敗の条件に当たるすべて。渡された組の順に、節、[満たす先]の順で並べる。"""
    counts = Counter(request.section for request in requests)
    errors: list[PlanError] = []
    for request in requests:
        section = request.section
        satisfaction = satisfactions[section]
        errors += _section_errors(section, satisfaction, lookup, is_in_scope)
        if counts[section] > 1:
            message = f"{section} への組が {counts[section]} つある。1 つにまとめる"
            errors.append(PlanError(section, REPEATED_SECTION, message))
        for dlid in request.targets:
            errors += _target_errors(dlid, request, satisfaction, lookup)
    return list(dict.fromkeys(errors))


def _invalid_dlid(value: str) -> PlanError:
    return PlanError(value, INVALID_DLID, f"DLID の書式に合わない: {value!r}")


def _section_errors(
    dlid: str,
    satisfaction: Satisfaction,
    lookup: SectionLookup,
    is_in_scope: Callable[[str], bool],
) -> list[PlanError]:
    if not is_dlid(dlid):
        return [_invalid_dlid(dlid)]
    errors = []
    if satisfaction.reason is not None:
        errors.append(PlanError(dlid, satisfaction.reason, satisfaction.message))
    located = lookup.find(dlid).located
    if located is not None and not is_in_scope(located.path):
        message = (
            f"{dlid} の文書 {located.path} は、どの文書スコープにも入っていないので、"
            "書き込めない"
        )
        errors.append(PlanError(dlid, OUT_OF_SCOPE, message))
    return errors


def _target_errors(
    dlid: str, request: Request, satisfaction: Satisfaction, lookup: SectionLookup
) -> list[PlanError]:
    if not is_dlid(dlid):
        return [_invalid_dlid(dlid)]
    errors = []
    if dlid == request.section:
        message = f"書き込む節と満たす先が、同じ節である: {dlid}"
        errors.append(PlanError(dlid, SELF, message))
    found = lookup.find(dlid)
    if found.located is None:
        errors.append(PlanError(dlid, found.result, found.describe_failure(dlid)))
    elif found.located.heading is None:
        message = (
            f"満たす先に、節でなく文書 ID が渡された: {dlid}（{found.located.path}）"
        )
        errors.append(PlanError(dlid, DOCUMENT_ID, message))
    if request.kind is Kind.CONFIRM and satisfaction.targets is not None:
        if all(target.dlid != dlid for target in satisfaction.targets):
            message = (
                f"確認の記録を更新する {dlid} が、{request.section} の充足の宣言に無い"
            )
            errors.append(PlanError(dlid, NOT_DECLARED, message))
    return errors
