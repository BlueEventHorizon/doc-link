"""[DLID 索引]の事実（節・参照・最終検査状態）を、現物と参照検査の結果から組み立てる共通モジュール。

[DLID 索引]は[ToC]に依存しない。このモジュールは[ToC]のモジュール（`toc_candidate` など）を import せず、
[ToC]の所属や[反映済みハッシュ]を知らない。[ToC]の側が、このモジュールの結果を読んで使う（依存は
[ToC]→[DLID 索引]の一方向）。入口 script ではないので、PEP 723 とロックは持たない。何も書き込まない。

## 操作

- `assemble_facts(...)`: [確定 Index 対象リスト]の各文書について、セクションエントリ・参照エントリ・最終検査状態を
  組み立てる。同じ入力から常に同じ結果を返す。失敗は `FactsFailure`

## 仕様の解釈（設計書が値や形式を定めていない点）

[確定 ToC]との対応は、`change_set.py` の module docstring の「仕様の解釈」に従う（次回の構築が、公開した記録を
同じ現物と比べて「変更なし」と判定するための前提）。

- `sections`: `change_set.current_sections`（[セクション ID]を持つ見出しごとの所属文書・位置・見出し・
  セクションの[内容ハッシュ]）と同じ値。同じ規則で現物から取るため、変更集合の判定と同じ書き方になる。
  同じ[セクション ID]が複数箇所にあるときは、change_set と同じく最初の出現を採る
- `references`: 参照検査の結果（`reference_check.check_document` の返す `ReferenceCheckResult`）から作る。
  `position` は、文書の[正式な参照]を定義の開始行の順に並べたときの 0 始まりの通し番号。
  `recorded_path` は、デコード済みの宛先のパスに、フラグメントがあれば `#` とフラグメントを続けたもの。
  title の記録語は持たない（REQ-003 §7.3。使う処理は、現物の title から読む）
  - `kind`: 検査で参照先が見つかったときの `target_kind`（`document`・`section`）。見つからない（不在・重複・
    解決不能）ときは、文書か[セクション ID]かが分からないので `unknown`
  - `target_section_id` / `target_doc_id`: `kind` が `section` なら、`target_section_id` に参照先の[DLID]を入れ、
    `target_doc_id` に、その[セクション ID]を持つ所属文書の[文書 ID]を入れる。所属文書は、今回の[確定 Index
    対象リスト]の `sections` から先に引く。そこに無いときは、今回の[確定 Index 対象リスト]に入らない文書の
    確定した事実として記録されたセクションエントリから引く。記録がどこにも無い、または複数の文書に記録されていて
    1 つに決められないときは、所属文書を知る手段がないので参照先の[DLID]をそのまま入れる。
    `kind` が `document` または `unknown` なら、`target_doc_id` に参照先の[DLID]を、`target_section_id` に
    `None` を入れる
  - `source_section_id`: `None`。設計書は、セクション単位の参照元の追跡を求めていない（REQ-003 §7.3 の「条件付き」）
  - `check`: `scope` は検査したディレクトリ（プロジェクトルート相対）で、走査しなかった（解決不能の）ときは空文字、
    検査の時点は記録しない。`result` は検査結果の区分（`match`・`path_mismatch`・
    `fragment_mismatch`・`absent`・`duplicate`・`unresolved`）、`found_path` は確認できた現在のパス（無ければ `None`）。
    `absent` の細かい理由（ディレクトリが無い・読めない等）は、保存のスキーマに持たないので記録しない
- `last_checks`: 文書ごとに 1 件。検査の時点は記録しない。`result` は、その文書の全参照の
  検査結果が `unresolved`（リンク先を解決できず走査できなかった）を含まなければ `success`、含めば `failure`。
  不在・パス不一致・フラグメント不一致・重複は、検査を完了した結果なので `success` である（D-025）。
  この処理は `unprocessed` を作らない（検査結果が渡されない文書は組み立ての失敗にする）
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import state_store
from change_set import ConfirmedDocument, current_sections
from reference_check import STATUS_UNRESOLVED, ReferenceCheckResult

RESULT_SUCCESS = "success"
RESULT_FAILURE = "failure"

KIND_UNKNOWN = "unknown"


@dataclass(frozen=True)
class IndexProblem:
    """失敗の 1 件。対象の[文書 ID]・パス・フィールドが特定できなければ `None`。"""

    doc_link_id: str | None
    path: str | None
    field: str | None
    cause: str

    def to_dict(self) -> dict:
        return {
            "doc_link_id": self.doc_link_id,
            "path": self.path,
            "field": self.field,
            "cause": self.cause,
        }


class FactsFailure(Exception):
    """事実を組み立てられなかった。`problems` は失敗の一覧。"""

    def __init__(self, problems: Sequence[IndexProblem]):
        self.problems = tuple(problems)
        super().__init__(
            "; ".join(
                f"{p.doc_link_id or p.path or '-'}: {p.cause}" for p in self.problems
            )
        )


def _outside_section_owners(
    root: Path, member_ids: set[str], section_ids: set[str]
) -> dict[str, str]:
    """今回の対象に入らない文書の確定した事実から、[セクション ID]の所属文書を引く。1 つに決まるものだけを返す。"""
    if not section_ids:
        return {}
    try:
        infos = state_store.load_all_document_infos(root)
    except state_store.StateStoreError as exc:
        raise FactsFailure(
            [
                IndexProblem(
                    None,
                    str(exc.path) if exc.path else None,
                    "references",
                    f"[文書情報]を読めない（{exc.kind}）: {exc}",
                )
            ]
        ) from exc
    owners: dict[str, set[str]] = {}
    for info in infos:
        if info["doc_link_id"] in member_ids or info["applied_hash"] is None:
            continue
        for entry in info["sections"]:
            if entry["section_id"] in section_ids:
                owners.setdefault(entry["section_id"], set()).add(info["doc_link_id"])
    return {
        section_id: next(iter(found))
        for section_id, found in owners.items()
        if len(found) == 1
    }


def _reference_entry(
    doc_id: str, position: int, result: ReferenceCheckResult, section_owner: dict
) -> dict:
    reference = result.reference
    recorded_path = reference.path
    if reference.fragment is not None:
        recorded_path += "#" + reference.fragment
    kind = result.target_kind or KIND_UNKNOWN
    if kind == "section":
        target_section_id = reference.dlid
        target_doc_id = section_owner.get(reference.dlid, reference.dlid)
    else:
        target_section_id = None
        target_doc_id = reference.dlid
    return {
        "source_doc_id": doc_id,
        "source_section_id": None,
        "position": position,
        "target_doc_id": target_doc_id,
        "target_section_id": target_section_id,
        "recorded_path": recorded_path,
        "kind": kind,
        "check": {
            "scope": result.directory or "",
            "result": result.status,
            "found_path": result.current_path,
        },
    }


def assemble_facts(
    project_root: str | Path,
    confirmed: Sequence[ConfirmedDocument],
    current: Mapping[str, tuple],
    reference_results: Mapping[str, Sequence[ReferenceCheckResult]],
) -> dict:
    """セクション・参照・最終検査状態を組み立てる。何も書き込まない。

    `confirmed` は[確定 Index 対象リスト]、`current` は[文書 ID]から（パス・解析結果・本文）への対応、
    `reference_results` は[文書 ID]から、その文書の[正式な参照]の検査結果（定義の行の順）への対応。
    返す dict は `sections`・`references`・`last_checks` を持つ。
    """
    root = Path(project_root)
    section_values = current_sections(current)
    section_owner = {sid: value.doc_link_id for sid, value in section_values.items()}
    member_ids = {item.doc_link_id for item in confirmed}
    outside_ids = {
        result.reference.dlid
        for doc_id, results in reference_results.items()
        if doc_id in member_ids
        for result in results
        if result.target_kind == "section"
        and result.reference.dlid not in section_owner
    }
    section_owner = {
        **_outside_section_owners(root, member_ids, outside_ids),
        **section_owner,
    }
    sections = [
        {
            "doc_link_id": value.doc_link_id,
            "section_id": section_id,
            "heading": value.heading,
            "position": value.position,
            "content_hash": value.content_hash,
        }
        for section_id, value in sorted(
            section_values.items(), key=lambda kv: (kv[1].doc_link_id, kv[1].position)
        )
    ]

    problems: list[IndexProblem] = []
    references: list[dict] = []
    last_checks: list[dict] = []
    for item in confirmed:
        if item.doc_link_id not in reference_results:
            problems.append(
                IndexProblem(
                    item.doc_link_id,
                    item.path,
                    "references",
                    "参照の検査結果が渡されていない",
                )
            )
            continue
        results = sorted(
            reference_results[item.doc_link_id], key=lambda r: r.reference.line
        )
        mismatched = [r for r in results if r.source_path != item.path]
        if mismatched:
            problems.append(
                IndexProblem(
                    item.doc_link_id,
                    item.path,
                    "references",
                    f"参照の検査結果の参照元が文書のパスと違う: {mismatched[0].source_path}",
                )
            )
            continue
        for position, result in enumerate(results):
            references.append(
                _reference_entry(item.doc_link_id, position, result, section_owner)
            )
        failed = any(result.status == STATUS_UNRESOLVED for result in results)
        last_checks.append(
            {
                "doc_link_id": item.doc_link_id,
                "result": RESULT_FAILURE if failed else RESULT_SUCCESS,
            }
        )
    if problems:
        raise FactsFailure(problems)
    return {"sections": sections, "references": references, "last_checks": last_checks}
