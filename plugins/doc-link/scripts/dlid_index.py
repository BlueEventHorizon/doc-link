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
- `check_references(...)`: [確定 Index 対象リスト]の全文書の参照を検査する（参照先は、記録された[文書スコープ]の文書も
  読む）。不在の参照は、[Index 対象リスト]の文書の中から探し直す。失敗は `ReferenceFailure`
- `reference_report(...)`: 参照検査の結果の、分類ごとの件数と、一致以外の検出事項の全件
- `build(...)`: [DLID 索引]の構築（対象の照合・参照検査・事実の組み立て・記録の公開・文書スコープの記録）。
  `index-dlid` の本体である。失敗は `BuildFailure`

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

import scope_registry
import state_store
from change_set import (
    ChangeFailure,
    ChangeSet,
    ConfirmedDocument,
    current_sections,
)
from clock import utc_now
from dlid_change import build_dlid_change_set
from markdown_reader import read_document
from reference_check import (
    STATUS_ABSENT,
    STATUS_MATCH,
    STATUS_UNRESOLVED,
    DirectoryScanner,
    ReferenceCheckError,
    ReferenceCheckResult,
    build_index,
    check_document,
    relocate,
)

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
        records = state_store.load_all_dlid_records(root)
    except state_store.StateStoreError as exc:
        raise FactsFailure(
            [
                IndexProblem(
                    None,
                    str(exc.path) if exc.path else None,
                    "references",
                    f"[DLID 索引]の記録を読めない（{exc.kind}）: {exc}",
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


def _relocate_absent(root: Path, files, results: dict) -> dict:
    """指定ディレクトリ内に不在だった参照を、[Index 対象リスト]の文書の中から探し直す（要件 D-062）。

    ID 未付与・ID 重複で[ToC]に入れなかった文書も、[Index 対象リスト]の文書なので探す対象である。
    不在の参照が 1 件も無ければ、対象文書を読み直さない。
    """
    if not any(
        result.status == STATUS_ABSENT for found in results.values() for result in found
    ):
        return results
    index = build_index(root, files)
    return {
        doc_id: [relocate(result, index) for result in found]
        for doc_id, found in results.items()
    }


def check_references(
    project_root: str | Path,
    files: Sequence[str],
    confirmed: Sequence[ConfirmedDocument],
) -> tuple[dict, list[str]]:
    """[確定 Index 対象リスト]の全文書の参照を検査する。`(文書 ID ごとの検査結果, 警告)` を返す。何も書き込まない。"""
    root = Path(project_root)
    try:
        read_scope = scope_registry.resolve(root, files)
    except scope_registry.ScopeRegistryError as exc:
        raise ReferenceFailure(
            [IndexProblem(None, None, "references", "; ".join(exc.errors))]
        ) from exc
    scanner = DirectoryScanner(root, read_scope.files)
    now = utc_now()
    results = {}
    problems: list[IndexProblem] = []
    for item in confirmed:
        try:
            results[item.doc_link_id] = check_document(
                root, item.path, checked_at=now, scanner=scanner
            )
        except ReferenceCheckError as exc:
            problems.append(
                IndexProblem(item.doc_link_id, item.path, "references", str(exc))
            )
    if problems:
        raise ReferenceFailure(problems)
    return _relocate_absent(root, files, results), list(read_scope.warnings)


def reference_report(results) -> tuple[dict, list[dict]]:
    """参照検査結果の（分類ごとの件数、一致以外の検出事項の全件）を返す。

    件数は標準出力へ、検出事項は明細ファイルへ出す（検出事項は件数に比例して大きくなるため）。
    """
    summary: dict[str, int] = {}
    findings = []
    for found in results.values():
        for result in found:
            summary[result.status] = summary.get(result.status, 0) + 1
            if result.status != STATUS_MATCH:
                findings.append(result.to_dict())
    findings.sort(
        key=lambda item: (
            item["source_path"],
            item["reference"]["line"],
            item["reference"]["dlid"],
        )
    )
    return dict(sorted(summary.items())), findings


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
    """構築の結果。`changes` は、構築前の[DLID 索引]との差（公開した記録の差）である。"""

    changes: ChangeSet
    reference_summary: dict
    reference_findings: list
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
    try:
        results, warnings = check_references(root, files, changes.confirmed_documents)
    except ReferenceFailure as exc:
        raise BuildFailure(STAGE_REFERENCES, exc.problems) from exc

    confirmed = changes.confirmed_documents
    texts = {}
    problems: list[IndexProblem] = []
    for item in confirmed:
        try:
            text = (root / item.path).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            problems.append(
                IndexProblem(item.doc_link_id, item.path, None, f"読めない: {exc}")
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
        facts = assemble_facts(root, confirmed, texts, results)
        written = publish_records(root, skill, confirmed, hashes, facts)
    except FactsFailure as exc:
        stage = (
            STAGE_PUBLISH
            if exc.problems and exc.problems[0].field == "record"
            else STAGE_ASSEMBLY
        )
        raise BuildFailure(stage, exc.problems) from exc
    summary, findings = reference_report(results)
    scope = scope_registry.record(root, skill, spec)
    return BuildResult(
        changes=changes,
        reference_summary=summary,
        reference_findings=findings,
        written=written,
        warnings=tuple([*warnings, *scope.warnings]),
        scope_changed=scope.changed,
    )
