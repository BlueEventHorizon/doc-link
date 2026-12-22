"""[DLID 索引]と現物を照合して、[DLID 索引]の鮮度を判定する共通モジュール（何も書き込まない）。

[DLID 索引]は[ToC]に依存しない。このモジュールは[ToC]のモジュールを import せず、[確定 ToC]を読まない。
`check-dlid-index` が使う。入口 script ではないので、PEP 723 とロックは持たない。[Index 対象文書]・管理状態へは
書き込まず、読むだけである。

使う部品: 対象指定の展開は `target_spec`、変更集合は `dlid_change.build_dlid_change_set`（比べる元は[DLID 索引]）。
これらを再実装しない。

## 入力と出力

`check_dlid_index(project_root, spec)` が `DlidIndexCheck` を返す。`spec` は呼び出し元が渡す完全な[Index 対象指定]である
（[DLID 索引]は対象指定を保存しないので、渡さない呼び出しは無い）。

`DlidIndexCheck.status` は次の 4 つを区別する。「判定できなかった」を、ほかの 3 つのどれにも読み替えない。

- `not_built`（未構築）: 対象の文書のどれにも、確定した[DLID 索引]の記録が無い
- `up_to_date`（更新不要）: 照合して差が無い。`confirmed` に、今回の[確定 Index 対象リスト]の文書を持つ
- `update_needed`（更新必要）: 差がある（新規・パス変更・内容変更・参照記述の変更・セクションの変更）
- `undeterminable`（判定不能）: 判定できなかった。`causes` に、判定できなかった対象と原因を持つ

## 仕様の解釈（設計書が値や形式を定めていない点）

- 照合は `change_set.compare_documents` の判定をそのまま使う（`dlid_change`）。[ToC]の `check-toc` と同じ規則で
  変更を数えるが、対象離脱は数えない（[DLID 索引]は所属を持たない）
- ID 未付与・ID 重複の文書は、それだけでは更新必要にしない。構築しても記録されず、毎回「古い」と判定されてしまうためである。
  件数（`missing_id`・`duplicate_id`）は、更新必要のときも不要のときも、報告として返す
- 判定不能にするもの: 記録を読めない・壊れている、対象指定を展開できない（`OSError`）、読めないディレクトリがある
  （配下の文書が一覧に入らず、判定できない）、対象文書を読めない
"""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import target_spec as target_spec_module
from change_set import (
    CHANGE_CONTENT,
    CHANGE_NEW,
    CHANGE_PATH,
    CHANGE_REFERENCES,
    REASON_DUPLICATE,
    REASON_MISSING,
    ChangeFailure,
    ConfirmedDocument,
    DocumentChange,
    ExcludedDocument,
    SectionChange,
)
from dlid_change import build_dlid_change_set
from target_spec import TargetSpec

STATUS_NOT_BUILT = "not_built"
STATUS_UP_TO_DATE = "up_to_date"
STATUS_UPDATE_NEEDED = "update_needed"
STATUS_UNDETERMINABLE = "undeterminable"

CAUSE_EXPANSION = "expansion"


@dataclass(frozen=True)
class Cause:
    """判定不能の原因 1 件。`target` は判定できなかった対象（パス・文書 ID など）、`kind` は原因の区別。"""

    target: str | None
    reason: str
    kind: str | None = None

    def to_dict(self) -> dict:
        return {"target": self.target, "reason": self.reason, "kind": self.kind}

    def describe(self) -> str:
        return f"{self.target}: {self.reason}" if self.target else self.reason


@dataclass(frozen=True)
class DlidIndexCheck:
    status: str
    key: str
    target_spec: dict | None = None
    documents: tuple[DocumentChange, ...] = ()
    sections: tuple[SectionChange, ...] = ()
    excluded: tuple[ExcludedDocument, ...] = ()
    confirmed: tuple[ConfirmedDocument, ...] = ()
    counts: dict | None = None
    causes: tuple[Cause, ...] = ()
    problems: tuple[dict, ...] = ()
    warnings: tuple[str, ...] = ()

    def to_summary(self) -> dict:
        """標準出力へ返す要約（件数まで）。"""
        return {
            "status": self.status,
            "key": self.key,
            "target_spec": self.target_spec,
            "counts": self.counts,
            "causes": [c.to_dict() for c in self.causes],
            "problems": list(self.problems),
            "warnings": list(self.warnings),
        }

    def to_detail(self) -> dict:
        """明細ファイルへ書く全件。変更のある文書・セクションと、除外した文書である。"""
        return {
            "status": self.status,
            "key": self.key,
            "documents": [d.to_dict() for d in self.documents],
            "sections": [s.to_dict() for s in self.sections],
            "excluded": [e.to_dict() for e in self.excluded],
        }


def _undeterminable(key: str, causes: Iterable[Cause], **kwargs) -> DlidIndexCheck:
    return DlidIndexCheck(
        status=STATUS_UNDETERMINABLE, key=key, causes=tuple(causes), **kwargs
    )


def _count(documents: Iterable[DocumentChange], kind: str) -> int:
    return sum(1 for document in documents if kind in document.kinds)


def check_dlid_index(project_root: str | Path, spec: TargetSpec) -> DlidIndexCheck:
    """[DLID 索引]と現物を照合する。対象文書と管理状態を読むだけで、何も書き込まない。"""
    root = Path(project_root)
    key = target_spec_module.label_of(spec)
    common = {"target_spec": spec.to_dict()}

    try:
        expansion = target_spec_module.expand(spec, root)
    except OSError as exc:
        return _undeterminable(
            key,
            [
                Cause(
                    str(exc.filename) if exc.filename else None,
                    f"対象指定を展開できない: {exc}",
                    CAUSE_EXPANSION,
                )
            ],
            **common,
        )
    unreadable = [
        problem
        for problem in expansion.problems
        if problem.reason == target_spec_module.PROBLEM_UNREADABLE
    ]
    if unreadable:
        # 読めないディレクトリの配下の文書は一覧に入らない。空として扱わず、判定不能にする（D-026）
        return _undeterminable(
            key,
            [
                Cause(problem.path, "ディレクトリを読めない", CAUSE_EXPANSION)
                for problem in unreadable
            ],
            **common,
        )

    try:
        change_set = build_dlid_change_set(root, expansion.files)
    except ChangeFailure as failure:
        return _undeterminable(
            key,
            [
                Cause(problem.path, problem.reason, problem.state_kind or failure.kind)
                for problem in failure.problems
            ],
            **common,
        )

    changed = tuple(d for d in change_set.documents if not d.unchanged)
    counts = {
        "new": _count(changed, CHANGE_NEW),
        "path_changed": _count(changed, CHANGE_PATH),
        "content_changed": _count(changed, CHANGE_CONTENT),
        "references_changed": _count(changed, CHANGE_REFERENCES),
        "sections": len(change_set.sections),
        "missing_id": sum(
            1 for item in change_set.excluded if item.reason == REASON_MISSING
        ),
        "duplicate_id": sum(
            1 for item in change_set.excluded if item.reason == REASON_DUPLICATE
        ),
    }
    result = {
        **common,
        "documents": changed,
        "sections": change_set.sections,
        "excluded": change_set.excluded,
        "confirmed": change_set.confirmed_documents,
        "counts": counts,
        "problems": tuple(problem.to_dict() for problem in expansion.problems),
        "warnings": tuple(expansion.warnings),
    }
    if change_set.first_build and change_set.confirmed_documents:
        return DlidIndexCheck(status=STATUS_NOT_BUILT, key=key, **result)
    if changed or change_set.sections:
        return DlidIndexCheck(status=STATUS_UPDATE_NEEDED, key=key, **result)
    return DlidIndexCheck(status=STATUS_UP_TO_DATE, key=key, **result)
