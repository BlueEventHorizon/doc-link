"""[Index 対象リスト]を[DLID 索引]と照合して、DLID の変更集合を確定する共通モジュール（何も書き込まない）。

[DLID 索引]は[ToC]に依存しない。このモジュールは[ToC]のモジュールを import せず、[確定 ToC]を読まない。
照合の実装は `change_set.compare_documents` の 1 つだけで、このモジュールは、比べる元（`Baseline`）を
[DLID 索引]の記録から作る。入口 script ではないので、PEP 723 とロックは持たない。

## 比べる元

[Index 対象リスト]の文書のうち、[DLID 索引]の記録を持ち、[索引済みハッシュ]を確定している文書が、比べる元にある。

- 新規: 記録が無い、または[索引済みハッシュ]を確定していない（パスだけの記録）文書
- パス変更・内容変更・参照記述の変更: 記録のパス・[索引済みハッシュ]・参照と、現物の違い
- セクションの変更: 記録のセクションと現物の違い。比べるのは、今回の[確定 Index 対象リスト]の文書の記録だけである
- 対象離脱は判定しない。[DLID 索引]は文書ごとの記録で、キーへの所属を持たない。対象から外れた文書の記録は残る
  （`resolve-dlid` は、記録されたパスの現物で確かめる）。所属の離脱は[ToC]の責務である

変更種別・仕様の解釈（参照記述の比較値・セクションの位置・見出し）は、`change_set` の module docstring に従う。
"""

from collections.abc import Iterable
from pathlib import Path

import state_store
from change_set import (
    FAILURE_STATE_UNREADABLE,
    Baseline,
    ChangeFailure,
    ChangeSet,
    Problem,
    ReferenceValue,
    SectionValue,
    compare_documents,
)


def _references(record: dict) -> tuple[ReferenceValue, ...]:
    values = [
        ReferenceValue(
            position=entry["position"],
            target_dlid=entry["target_section_id"] or entry["target_doc_id"],
            recorded_path=entry["recorded_path"],
        )
        for entry in record["references"]
    ]
    return tuple(
        sorted(values, key=lambda v: (v.position, v.target_dlid, v.recorded_path))
    )


def dlid_baseline(
    root: Path, current_ids: set[str], excluded_ids: set[str]
) -> Baseline:
    """[DLID 索引]を比べる元にする。`current_ids` は今回の[確定 Index 対象リスト]の[文書 ID]。"""
    hashes: dict[str, str] = {}
    paths: dict[str, str] = {}
    references: dict[str, tuple[ReferenceValue, ...]] = {}
    sections: dict[str, SectionValue] = {}
    problems: list[Problem] = []
    for doc_id in sorted(current_ids):
        try:
            record = state_store.load_dlid_record(root, doc_id)
        except state_store.StateStoreError as exc:
            if exc.kind == state_store.KIND_MISSING:
                continue
            problems.append(
                Problem(
                    str(exc.path) if exc.path else doc_id,
                    f"[DLID 索引]の記録を読めない: {exc}",
                    exc.kind,
                )
            )
            continue
        if record["indexed_hash"] is None:
            continue
        hashes[doc_id] = record["indexed_hash"]
        paths[doc_id] = record["path"]
        references[doc_id] = _references(record)
        for entry in record["sections"]:
            sections[entry["section_id"]] = SectionValue(
                doc_id, entry["position"], entry["heading"], entry["content_hash"]
            )
    if problems:
        raise ChangeFailure(FAILURE_STATE_UNREADABLE, problems)
    return Baseline(
        hashes, paths, references, sections, first_build=not hashes, departable=False
    )


def build_dlid_change_set(project_root: str | Path, files: Iterable[str]) -> ChangeSet:
    """[DLID 索引]を比べる元にして、変更集合を確定する。対象文書と管理状態を読むだけで、何も書き込まない。"""
    return compare_documents(project_root, files, dlid_baseline)
