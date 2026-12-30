"""[Index 対象リスト]を[確定 ToC]と照合して、[ToC]の変更集合を確定する共通モジュール（何も書き込まない）。

照合の実装は `change_set.compare_documents` の 1 つだけで、このモジュールは、比べる元（`change_set.Baseline`）を
[確定 ToC]から作る。[DLID 索引]との照合は `dlid_change` が同じ実装を使う（比べる元だけが違う）。
`change_set` は[ToC]も[DLID 索引]も読まず、[ToC]を読むのはこのモジュールだけである。入口 script ではないので、
PEP 723 とロックは持たない。

[確定 ToC]との対応・判定・仕様の解釈は `change_set` の module docstring に従う。[確定 ToC]に固有の点:

- 新規は、[確定 ToC]に[文書 ID]が無いこと。対象離脱は、[確定 ToC]の[文書 ID]が今回の[Index 対象リスト]から得た
  [文書 ID]（除外した文書の[文書 ID]を含む）のどれでもないこと
- パス変更・セクション・参照の比べる元は、[確定 ToC]の所属文書の[DLID 索引]の記録である。`previous`（[DLID 索引]を
  新しくする前の記録。`toc_previous`）を渡すと、そこにある文書は、その記録を比べる元にする
- 初回構築（[確定 ToC]が `missing`）は、現在の[確定 Index 対象リスト]の全文書を新規、全セクションを追加とする。
  読めない・壊れている[確定 ToC]は、`kind` を保って `ChangeFailure` にし、初回構築として扱わない
"""

from collections.abc import Iterable
from pathlib import Path

import state_store
from change_set import (
    Baseline,
    ChangeFailure,
    ChangeSet,
    ReferenceValue,
    SectionValue,
    compare_documents,
)
from document_reading import FAILURE_STATE_UNREADABLE, Problem, state_problem


def build_change_set(
    project_root: str | Path,
    toc_key: str,
    files: Iterable[str],
    previous: dict[str, dict] | None = None,
) -> ChangeSet:
    """[確定 ToC]を比べる元にして、変更集合を確定する。対象文書と管理状態を読むだけで、何も書き込まない。"""
    return compare_documents(
        project_root,
        files,
        lambda root, current_ids, excluded_ids: toc_baseline(
            root, toc_key, current_ids, excluded_ids, previous or {}
        ),
    )


def _load_toc(root: Path, toc_key: str, previous: dict[str, dict]) -> dict | None:
    """[確定 ToC]を読む。無い（初回構築）ときだけ `None`。読めない・壊れているは失敗にする。"""
    try:
        return state_store.load_confirmed_toc(root, toc_key, previous)
    except state_store.StateStoreError as exc:
        if exc.kind == state_store.KIND_MISSING:
            return None
        raise ChangeFailure(FAILURE_STATE_UNREADABLE, [state_problem(exc)]) from exc


def toc_baseline(
    root: Path,
    toc_key: str,
    current_ids: set[str],
    excluded_ids: set[str],
    previous: dict[str, dict],
) -> Baseline:
    """[確定 ToC]を比べる元にする。`current_ids` は今回の[確定 Index 対象リスト]の[文書 ID]。"""
    toc = _load_toc(root, toc_key, previous)
    if toc is None:
        return Baseline({}, {}, {}, {}, first_build=True, departable=True)
    hashes = {entry["doc_link_id"]: entry["applied_hash"] for entry in toc["documents"]}
    paths = _recorded_paths(root, sorted(current_ids & set(hashes)), previous)
    references = {doc_id: _recorded_references(toc, doc_id) for doc_id in hashes}
    sections = {
        entry["section_id"]: SectionValue(
            entry["doc_link_id"],
            entry["position"],
            entry["heading"],
            entry["content_hash"],
        )
        for entry in toc["sections"]
        if entry["doc_link_id"] not in excluded_ids
    }
    return Baseline(hashes, paths, references, sections, False, True)


def _recorded_paths(
    root: Path, doc_ids: list[str], previous: dict[str, dict]
) -> dict[str, str]:
    paths: dict[str, str] = {}
    problems: list[Problem] = []
    for doc_id in doc_ids:
        try:
            record = previous.get(doc_id) or state_store.load_dlid_record(root, doc_id)
            paths[doc_id] = record["path"]
        except state_store.StateStoreError as exc:
            problems.append(
                state_problem(
                    exc, doc_id, "[確定 ToC]の文書の[DLID 索引]の記録を読めない"
                )
            )
    if problems:
        raise ChangeFailure(FAILURE_STATE_UNREADABLE, problems)
    return paths


def _recorded_references(toc: dict, doc_id: str) -> tuple[ReferenceValue, ...]:
    values = [
        ReferenceValue(
            position=entry["position"],
            target_dlid=entry["target_section_id"] or entry["target_doc_id"],
            recorded_path=entry["recorded_path"],
        )
        for entry in toc["references"]
        if entry["source_doc_id"] == doc_id
    ]
    return tuple(
        sorted(values, key=lambda v: (v.position, v.target_dlid, v.recorded_path))
    )
