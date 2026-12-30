"""[DLID 索引]の事実（節・参照・最終検査状態）を、現物と参照検査の結果から組み立てる共通モジュール。

[DLID 索引]は[ToC]に依存しない。このモジュールは[ToC]のモジュール（`toc_candidate` など）を import せず、
[ToC]の所属や[反映済みハッシュ]を知らない。[ToC]の側が、このモジュールの結果を読んで使う（依存は
[ToC]→[DLID 索引]の一方向）。入口 script ではないので、PEP 723 とロックは持たない。

## 操作

- `assemble_facts(...)`: [確定 Index 対象リスト]の各文書について、セクションエントリ・参照エントリ・最終検査状態を
  組み立てる。同じ入力から常に同じ結果を返す。何も書き込まない。失敗は `FactsFailure`
- `recorded_path(...)`: 記録のパスを返す。記録が無ければ `None`
- `record_path(...)`: 文書のパスだけを[DLID 索引]の記録へ書く。記録が無ければ、確定した事実を持たない（`indexed_hash` が
  `None`）記録を作り、あれば確定した事実を保つ。文書の移動を、事実を確定する前に記録するために使う
- `publish_records(...)`: 組み立てた事実を、[確定 Index 対象リスト]の文書ごとに記録として書く。[索引済みハッシュ]を
  確定した[内容ハッシュ]にする。書き込みの失敗は `FactsFailure`
- `check_references(...)`: [確定 Index 対象リスト]の全文書の参照を、`link_check` で照合する。参照の検査と同じ照合である。
  失敗は `ReferenceFailure`
- `reference_report(...)`: 照合の結果の、件数（標準出力）と全件（明細ファイル）
- `build(...)`: [DLID 索引]の構築（対象の照合・参照検査・事実の組み立て・記録の公開・文書スコープの記録）。
  `index-dlid` の本体である。失敗は `BuildFailure`

## 仕様の解釈（設計書が値や形式を定めていない点）

[確定 ToC]との対応は、`change_set.py` の module docstring の「仕様の解釈」に従う（次回の構築が、公開した記録を
同じ現物と比べて「変更なし」と判定するための前提）。

- `sections`: `change_set.current_sections`（[セクション ID]を持つ見出しごとの所属文書・位置・見出し・
  セクションの[内容ハッシュ]）と同じ値。同じ規則で現物から取るため、変更集合の判定と同じ書き方になる。
  同じ[セクション ID]が複数箇所にあるときは、change_set と同じく最初の出現を採る
- `references`: 照合の結果（`link_check.CheckResult`）のうち、[正式な参照]だけから作る（一致と、検出事項の両方）。
  `position` は、文書の[正式な参照]を定義の開始行の順に並べたときの 0 始まりの通し番号。
  `recorded_path` は、デコード済みの宛先のパスに、フラグメントがあれば `#` とフラグメントを続けたもの。
  title の記録語は持たない（REQ-003 §7.3。使う処理は、現物の title から読む）
  - `kind`: 照合の結果の `target_kind`（`document`・`section`）。`target_kind` の無い種別では、文書か[セクション ID]かが
    分からないので `unknown`
  - `target_section_id` / `target_doc_id`: `kind` が `section` なら、`target_section_id` に参照先の[DLID]を入れ、
    `target_doc_id` に、その[セクション ID]を持つ所属文書の[文書 ID]を入れる。所属文書は、今回の[確定 Index
    対象リスト]の `sections` から先に引く。そこに無いときは、今回の[確定 Index 対象リスト]に入らない文書の
    確定した事実として記録されたセクションエントリから引く。記録がどこにも無い、または複数の文書に記録されていて
    1 つに決められないときは、所属文書を知る手段がないので参照先の[DLID]をそのまま入れる。
    `kind` が `document` または `unknown` なら、`target_doc_id` に参照先の[DLID]を、`target_section_id` に
    `None` を入れる
  - `source_section_id`: `None`。設計書は、セクション単位の参照元の追跡を求めていない（REQ-003 §7.3 の「条件付き」）
  - `check`（DES-016 §7.3）: `scope` はリンク先のパスのディレクトリ（プロジェクトルート相対。ルートの直下は `.`、
    ルートの外は空文字）。`result` は区分（`match` と[正式な参照]の種別。`missing_section` は `absent` とする）。
    `found_path` は現在のパスで、一致とフラグメントの不一致ではリンク先のパス、パスの不一致では `current_path`、
    ほかの種別では `None`。検査の時点と、種別に固有の理由は、保存のスキーマに持たないので記録しない
- `last_checks`: 文書ごとに 1 件。`result` は常に `success` である。どの種別の検出事項も、検査を完了した結果である。
  検査を完了できない（参照元の文書を読めない）ときは、`check_references` が失敗し、記録を書かない
"""

import posixpath
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import link_check
import scope_registry
import state_store
import target_spec
from document_reading import Problem, read_text
from change_set import (
    ChangeFailure,
    ChangeSet,
    ConfirmedDocument,
    current_sections,
)
from dlid_change import build_dlid_change_set
from markdown_reader import read_document

RESULT_SUCCESS = "success"

KIND_UNKNOWN = "unknown"

RESULT_MATCH = "match"

#: 照合の結果のうち、[正式な参照]の検出事項とは別に報告する項目（標準出力に件数、明細ファイルに全件）
REPORTED_ITEMS = (
    "unverified_links",
    "duplicate_definitions",
    "unsearched_documents",
    "unreadable_scopes",
)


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
        records = state_store.load_all_dlid_records(root)
    except state_store.StateStoreError as exc:
        raise FactsFailure(
            [
                IndexProblem(
                    None,
                    str(exc.path) if exc.path else None,
                    "references",
                    f"[DLID 索引]の記録を読めない（{exc.kind}）: {exc.reason}",
                )
            ]
        ) from exc
    owners: dict[str, set[str]] = {}
    for record in records:
        if record["doc_link_id"] in member_ids or record["indexed_hash"] is None:
            continue
        for entry in record["sections"]:
            if entry["section_id"] in section_ids:
                owners.setdefault(entry["section_id"], set()).add(record["doc_link_id"])
    return {
        section_id: next(iter(found))
        for section_id, found in owners.items()
        if len(found) == 1
    }


def _formal_findings(check: link_check.CheckResult) -> list[dict]:
    return [
        finding
        for finding in check.findings
        if finding["category"] in link_check.FORMAL_CATEGORIES
    ]


def _recorded_check(reference: dict) -> dict:
    """参照検査結果。`reference` は、一致した[正式な参照]（`category` を持たない）か、その検出事項である。"""
    category = reference.get("category", RESULT_MATCH)
    resolved_path = reference["resolved_path"]
    if category in (RESULT_MATCH, link_check.CATEGORY_FRAGMENT_MISMATCH):
        found_path = resolved_path
    elif category == link_check.CATEGORY_PATH_MISMATCH:
        found_path = reference["current_path"]
    else:
        found_path = None
    return {
        "scope": ""
        if resolved_path is None
        else posixpath.dirname(resolved_path) or ".",
        "result": link_check.CATEGORY_ABSENT
        if category == link_check.CATEGORY_MISSING_SECTION
        else category,
        "found_path": found_path,
    }


def _reference_entry(
    doc_id: str, position: int, reference: dict, section_owner: dict
) -> dict:
    dlid = reference["dlid"]
    kind = reference.get("target_kind", KIND_UNKNOWN)
    in_section = kind == link_check.TARGET_SECTION
    return {
        "source_doc_id": doc_id,
        "source_section_id": None,
        "position": position,
        "target_doc_id": section_owner.get(dlid, dlid) if in_section else dlid,
        "target_section_id": dlid if in_section else None,
        "recorded_path": reference["target"],
        "kind": kind,
        "check": _recorded_check(reference),
    }


def assemble_facts(
    project_root: str | Path,
    confirmed: Sequence[ConfirmedDocument],
    current: Mapping[str, tuple],
    check: link_check.CheckResult,
) -> dict:
    """セクション・参照・最終検査状態を組み立てる。何も書き込まない。

    `confirmed` は[確定 Index 対象リスト]、`current` は[文書 ID]から（パス・解析結果・本文）への対応、
    `check` は、`confirmed` の全文書を参照元とした照合の結果（`check_references` が返す値）。
    返す dict は `sections`・`references`・`last_checks` を持つ。
    """
    root = Path(project_root)
    section_values = current_sections(current)
    section_owner = {sid: value.doc_link_id for sid, value in section_values.items()}
    member_ids = {item.doc_link_id for item in confirmed}
    formal = [*check.matched, *_formal_findings(check)]
    outside_ids = {
        reference["dlid"]
        for reference in formal
        if reference.get("target_kind") == link_check.TARGET_SECTION
        and reference["dlid"] not in section_owner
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

    by_source: dict[str, list[dict]] = {item.path: [] for item in confirmed}
    for reference in sorted(formal, key=lambda reference: reference["line"]):
        source_path = reference["source_path"]
        if source_path not in by_source:
            raise FactsFailure(
                [
                    IndexProblem(
                        None,
                        source_path,
                        "references",
                        "参照の検査結果の参照元が、[確定 Index 対象リスト]に無い",
                    )
                ]
            )
        by_source[source_path].append(reference)
    references = [
        _reference_entry(item.doc_link_id, position, reference, section_owner)
        for item in confirmed
        for position, reference in enumerate(by_source[item.path])
    ]
    last_checks = [
        {"doc_link_id": item.doc_link_id, "result": RESULT_SUCCESS}
        for item in confirmed
    ]
    return {"sections": sections, "references": references, "last_checks": last_checks}


def _unconfirmed_record(doc_link_id: str, path: str) -> dict:
    return {
        "doc_link_id": doc_link_id,
        "path": path,
        "indexed_hash": None,
        "sections": [],
        "references": [],
        "last_check": None,
    }


def recorded_path(project_root: str | Path, doc_link_id: str) -> str | None:
    """[DLID 索引]の記録のパス。記録が無ければ `None`。読めない・壊れた記録は `StateStoreError` で失敗する。"""
    try:
        return state_store.load_dlid_record(Path(project_root), doc_link_id)["path"]
    except state_store.StateStoreError as exc:
        if exc.kind == state_store.KIND_MISSING:
            return None
        raise


def record_path(
    project_root: str | Path, skill: str, doc_link_id: str, path: str
) -> bool:
    """文書のパスだけを[DLID 索引]の記録へ書く。書き換えたとき `True`。

    記録が無ければ、確定した事実を持たない記録を作る。あれば確定した事実を保つ。
    読めない・壊れた記録は、新しい記録で置き換えず、`state_store.StateStoreError` のまま失敗する。
    """
    root = Path(project_root)
    try:
        record = state_store.load_dlid_record(root, doc_link_id)
    except state_store.StateStoreError as exc:
        if exc.kind != state_store.KIND_MISSING:
            raise
        record = _unconfirmed_record(doc_link_id, path)
    else:
        record["path"] = path
    return state_store.save_dlid_record(root, skill, record)


def _record_of(entry_id: str, path: str, hash_: str, facts: dict) -> dict:
    return {
        "doc_link_id": entry_id,
        "path": path,
        "indexed_hash": hash_,
        "sections": [
            {k: v for k, v in entry.items() if k != "doc_link_id"}
            for entry in facts["sections"]
            if entry["doc_link_id"] == entry_id
        ],
        "references": [
            {k: v for k, v in entry.items() if k != "source_doc_id"}
            for entry in facts["references"]
            if entry["source_doc_id"] == entry_id
        ],
        "last_check": next(
            (
                {k: v for k, v in entry.items() if k != "doc_link_id"}
                for entry in facts["last_checks"]
                if entry["doc_link_id"] == entry_id
            ),
            None,
        ),
    }


def publish_records(
    project_root: str | Path,
    skill: str,
    confirmed: Sequence[ConfirmedDocument],
    hashes: Mapping[str, str],
    facts: dict,
) -> bool:
    """[確定 Index 対象リスト]の文書ごとに、事実を[DLID 索引]の記録として書く。書き換えたとき `True`。

    `hashes` は[文書 ID]から、確定した[内容ハッシュ]（[索引済みハッシュ]になる）への対応、`facts` は
    `assemble_facts` の結果。文書ごとに書き、途中で失敗したときは、書き終えた記録を戻さない。
    """
    root = Path(project_root)
    written = False
    for item in confirmed:
        record = _record_of(
            item.doc_link_id, item.path, hashes[item.doc_link_id], facts
        )
        try:
            written |= state_store.save_dlid_record(root, skill, record)
        except state_store.StateStoreError as exc:
            raise FactsFailure(
                [
                    IndexProblem(
                        item.doc_link_id,
                        item.path,
                        "record",
                        f"[DLID 索引]の記録を書けない（{exc.kind}）: {exc}",
                    )
                ]
            ) from exc
    return written


# --- 参照検査 ------------------------------------------------------------------


class ReferenceFailure(Exception):
    """参照を検査できなかった。`problems` は失敗の一覧。"""

    def __init__(self, problems: Sequence[IndexProblem]):
        self.problems = tuple(problems)
        super().__init__(
            "; ".join(
                f"{p.doc_link_id or p.path or '-'}: {p.cause}" for p in self.problems
            )
        )


def check_references(
    project_root: str | Path, confirmed: Sequence[ConfirmedDocument]
) -> link_check.CheckResult:
    """[確定 Index 対象リスト]の全文書の参照を照合する。何も書き込まない。

    読めない参照元があれば失敗にする。一部の文書の参照が欠けた索引を、確定しないためである。
    """
    try:
        follow = target_spec.load_follow_symlinks(project_root)
    except target_spec.TargetSpecError as exc:
        raise ReferenceFailure(
            [IndexProblem(None, None, "references", "; ".join(exc.errors))]
        ) from exc
    doc_ids = {item.path: item.doc_link_id for item in confirmed}
    result = link_check.check(project_root, list(doc_ids), follow_outside=follow)
    if result.unreadable_documents:
        raise ReferenceFailure(
            [
                IndexProblem(
                    doc_ids[document["path"]],
                    document["path"],
                    "references",
                    f"参照元の文書を読めない: {document['reason']}",
                )
                for document in result.unreadable_documents
            ]
        )
    return result


def reference_report(check: link_check.CheckResult) -> tuple[dict, dict]:
    """照合の結果の（標準出力の `reference_check` の値、明細ファイルに加える項目）を返す（DES-016 §7.3）。

    件数は標準出力へ、全件は明細ファイルへ出す（全件は件数に比例して大きくなるため）。[正式な参照]でないリンクの
    検出事項は、索引に記録しないので、どちらにも入れない。
    """
    findings = _formal_findings(check)
    counts = Counter(finding["category"] for finding in findings)
    if check.matched:
        counts[RESULT_MATCH] = len(check.matched)
    items = {name: getattr(check, name) for name in REPORTED_ITEMS}
    return (
        {
            "summary": dict(sorted(counts.items())),
            **{name: len(found) for name, found in items.items()},
        },
        {"reference_findings": findings, **items},
    )


# --- 構築 ----------------------------------------------------------------------

STAGE_CHANGES = "change_set"
STAGE_REFERENCES = "reference_check"
STAGE_ASSEMBLY = "facts_assembly"
STAGE_PUBLISH = "publish"


class BuildFailure(Exception):
    """[DLID 索引]を構築できなかった。`stage` は失敗した段階、`problems` は失敗の一覧。確定済みの記録は戻らない。"""

    def __init__(self, stage: str, problems: Sequence[IndexProblem]):
        self.stage = stage
        self.problems = tuple(problems)
        super().__init__(
            f"{stage}: "
            + "; ".join(
                f"{p.doc_link_id or p.path or '-'}: {p.cause}" for p in self.problems
            )
        )


@dataclass(frozen=True)
class BuildResult:
    """構築の結果。`changes` は、構築前の[DLID 索引]との差（公開した記録の差）である。

    `reference_check`・`reference_detail` は、`reference_report` が返す 2 つの値である。
    """

    changes: ChangeSet
    reference_check: dict
    reference_detail: dict
    written: bool
    warnings: tuple[str, ...]
    scope_changed: dict | None = None


def _change_problems(exc: ChangeFailure) -> list[IndexProblem]:
    return [
        IndexProblem(
            None,
            problem.path,
            None,
            problem.reason
            + (f"（{problem.state_kind}）" if problem.state_kind else ""),
        )
        for problem in exc.problems
    ]


def build(
    project_root: str | Path,
    skill: str,
    spec,
    files: Sequence[str],
) -> BuildResult:
    """[DLID 索引]を構築する。`spec` は完全な[Index 対象指定]、`files` はその展開した[Index 対象リスト]。

    対象を[DLID 索引]と照合し、参照を検査して、記録を公開し、最後に[文書スコープ]を記録する。
    [ToC]を読まない・書かない。利用者の文書へは書き込まない。失敗は `BuildFailure`（確定済みの記録は戻さない）。
    """
    root = Path(project_root)
    try:
        changes = build_dlid_change_set(root, files)
    except ChangeFailure as exc:
        raise BuildFailure(STAGE_CHANGES, _change_problems(exc)) from exc
    confirmed = changes.confirmed_documents
    try:
        check = check_references(root, confirmed)
    except ReferenceFailure as exc:
        raise BuildFailure(STAGE_REFERENCES, exc.problems) from exc

    texts = {}
    problems: list[IndexProblem] = []
    for item in confirmed:
        text = read_text(root, item.path)
        if isinstance(text, Problem):
            problems.append(
                IndexProblem(item.doc_link_id, item.path, None, text.reason)
            )
            continue
        texts[item.doc_link_id] = (item.path, read_document(text), text)
    if problems:
        raise BuildFailure(STAGE_ASSEMBLY, problems)
    hashes = {
        change.doc_link_id: change.new_hash
        for change in changes.documents
        if change.new_hash is not None
    }
    try:
        facts = assemble_facts(root, confirmed, texts, check)
        written = publish_records(root, skill, confirmed, hashes, facts)
    except FactsFailure as exc:
        stage = (
            STAGE_PUBLISH
            if exc.problems and exc.problems[0].field == "record"
            else STAGE_ASSEMBLY
        )
        raise BuildFailure(stage, exc.problems) from exc
    reference_check, reference_detail = reference_report(check)
    scope = scope_registry.record(root, skill, spec)
    return BuildResult(
        changes=changes,
        reference_check=reference_check,
        reference_detail=reference_detail,
        written=written,
        warnings=tuple([*check.warnings, *scope.warnings]),
        scope_changed=scope.changed,
    )
