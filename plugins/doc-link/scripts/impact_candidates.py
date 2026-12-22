"""変更影響候補の列挙を持つ共通モジュール（何も書き込まない）。

DES-007 §2・§3、DES-010 §1.2・§3.7、DES-009 §1（`check-impact`）、REQ-005 FR-013〜FR-015 と
REQ-001 D-033・D-038・D-039・D-043 を実装する。`check-impact` の入口 script が使う。入口 script ではないので、
PEP 723 とロックは持たない。[DLID 索引]・参照元の文書を読むだけで、書き込まない。通知の状態を持たない。
[ToC]を読まない。

[DLID 索引]が最新であること（`dlid_index_check.check_dlid_index` が `up_to_date` を返すこと）は、呼び出し側が確かめる。
このモジュールはその確認をしない（`check-dlid-index` の判定を別に実装しない）。

使う部品（再実装しない）: [DLID 索引]の記録の読取りは `state_store`、[正式な参照]の抽出と title の記録語の
読取りは `references`（`content_hash.read_recorded_hash` を経由）、文書の解析は `markdown_reader`。

## 列挙の規則

- 参照元は、今回の[確定 Index 対象リスト]の文書の[DLID 索引]の記録（`references`）から把握する。参照元の文書の位置は、
  その記録の `path` である
- 参照元の現物を読み、[正式な参照]を定義の開始行の順に取り出す。記録の参照エントリの `position`（同じ順の
  0 始まりの通し番号）で、現物の参照と対応づける。title の記録は現物から読む（[DLID 索引]には保存しない。
  記録だけを書き換えても[内容ハッシュ]は変わらず、[DLID 索引]が古いと判定されない。D-039）
- 参照先の[現在ハッシュ]は、現物から計算せず、参照先の文書の記録の値を使う。参照先が[セクション ID]
  なら、そのセクションの `content_hash`。文書の[DLID]なら、その文書の[索引済みハッシュ]
- 参照先は、今回の[確定 Index 対象リスト]の文書の記録（`sections`・[索引済みハッシュ]）から先に引く。そこに無いときは、
  確定した値を持つすべての記録から引く。同じ文書の記録は[ToC 識別キー]が違っても 1 つなので、参照先が別のキーの
  対象にだけ入っていても比べられる。そのときの値は、その文書を最後に構築した時点のものである
- 記録と[現在ハッシュ]の比較は `content_hash.record_matches`、返す `current_hash`（title に書く値）は
  `content_hash.title_value` が決める。一致しない参照と、記録なしの参照を影響候補にする
- 参照先の[DLID]が、どの記録にも確定した値として記録されていない参照は、比べず、影響候補にしない
  （`check-links` が検出する）
- 間接の参照元は列挙しない（D-043）。直接の参照元だけを、変更された文書ごとにまとめる

## 仕様の解釈（設計書が値や形式を定めていない点）

- 参照先が[セクション ID]か文書の[DLID]かは、参照エントリの `kind` に頼らず、参照先の[DLID]を `sections` の
  `section_id`、次に `documents` の `doc_link_id` と照合して決める。`kind` が `unknown`（検査で参照先を見つけられなかった）
  でも、記録にその[DLID]があれば比べる
- 今回の[確定 Index 対象リスト]に入らない文書のうち、同じ[セクション ID]を記録した記録が複数あるとき（セクションを
  別の文書へ移した後、移動元の文書の[DLID 索引]をまだ更新していないとき）は、どれが現在の所属かを記録だけでは
  決められない。記録と異なる所属文書のそれぞれについて、影響候補にする
- 「変更された文書」は、参照先の所属文書である。[セクション ID]を指す参照は、そのセクションの所属文書の要素にまとめ、
  参照元ごとに `target_section_id`・`target_heading` を添える。変更された文書の `path` は、所属文書の記録の
  `path` である
- `line` は 1 始まりの行番号（定義の開始行）。`definition` は定義の原文（改行を除く）である
- 参照元に記録の参照エントリがあるのに、現物のその位置に参照が無い、または参照先の[DLID]が違うときは、
  [DLID 索引]と現物が食い違っており列挙の根拠にならない。推測で補わず、失敗にする（`ImpactFailure`）
- 参照元の現物・記録の読取りに失敗したときも、握りつぶさず `ImpactFailure` にする。
  このとき変更影響候補は返さない
- 並びは決定論的である: 変更された文書は[文書 ID]の昇順、参照元は（参照元のパス、行）の昇順
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import state_store
from content_hash import record_matches, title_value
from markdown_reader import read_document
from references import extract_from_document

TARGET_DOCUMENT = "document"
TARGET_SECTION = "section"


class ImpactFailure(Exception):
    """列挙を完了できなかった。`errors` は原因の自然文の配列。変更影響候補は返さない。"""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


@dataclass(frozen=True)
class Referrer:
    """直接の参照元 1 件。`recorded_hash` は title に記録した[内容ハッシュ]（記録なしは `None`）。"""

    source_doc_id: str
    source_path: str
    line: int
    definition: str
    label: str
    link_path: str
    fragment: str | None
    target_dlid: str
    target_kind: str
    target_section_id: str | None
    target_heading: str | None
    recorded_hash: str | None
    current_hash: str

    def to_dict(self) -> dict:
        return {
            "source_doc_id": self.source_doc_id,
            "source_path": self.source_path,
            "line": self.line,
            "definition": self.definition,
            "label": self.label,
            "link_path": self.link_path,
            "fragment": self.fragment,
            "target_dlid": self.target_dlid,
            "target_kind": self.target_kind,
            "target_section_id": self.target_section_id,
            "target_heading": self.target_heading,
            "recorded_hash": self.recorded_hash,
            "current_hash": self.current_hash,
        }


@dataclass(frozen=True)
class ChangedDocument:
    """変更された文書（参照先の所属文書）と、その直接の参照元。"""

    doc_link_id: str
    path: str
    referrers: tuple[Referrer, ...]

    def to_dict(self) -> dict:
        return {
            "doc_link_id": self.doc_link_id,
            "path": self.path,
            "referrers": [referrer.to_dict() for referrer in self.referrers],
        }


@dataclass(frozen=True)
class ImpactResult:
    """列挙の結果。`scanned_documents` は参照を調べた参照元の文書（検査範囲）。"""

    toc_key: str
    scanned_documents: tuple[str, ...]
    changed_documents: tuple[ChangedDocument, ...]


def _document_path(root: Path, doc_link_id: str) -> str:
    try:
        return state_store.load_dlid_record(root, doc_link_id)["path"]
    except state_store.StateStoreError as exc:
        raise ImpactFailure(
            [f"[DLID 索引]の記録を読めない（{doc_link_id}、{exc.kind}）: {exc}"]
        ) from exc


def _read_source(root: Path, doc_link_id: str, path: str):
    try:
        text = (root / path).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ImpactFailure(
            [f"参照元の文書を読めない（{doc_link_id}）: {path}: {exc}"]
        ) from exc
    document = read_document(text)
    return document, extract_from_document(document)


def _entry_dlid(entry: dict) -> str:
    return entry["target_section_id"] or entry["target_doc_id"]


@dataclass(frozen=True)
class _Target:
    """参照先 1 件の記録。`owner` は所属文書の[文書 ID]、`current_hash` は記録した[内容ハッシュ]。"""

    owner: str
    current_hash: str
    kind: str
    section_id: str | None
    heading: str | None


def _section_target(section: dict) -> _Target:
    return _Target(
        section["doc_link_id"],
        section["content_hash"],
        TARGET_SECTION,
        section["section_id"],
        section["heading"],
    )


class _Targets:
    """参照先の[DLID]から、記録した値を引く。今回の対象の文書の記録を先に、次に確定した値を持つすべての記録を見る。"""

    def __init__(self, root: Path, records: dict[str, dict]) -> None:
        self._root = root
        members = [r for r in records.values() if r["indexed_hash"] is not None]
        self._sections = {
            entry["section_id"]: {"doc_link_id": r["doc_link_id"], **entry}
            for r in members
            for entry in r["sections"]
        }
        self._applied = {r["doc_link_id"]: r["indexed_hash"] for r in members}
        self._outside: tuple[dict, dict] | None = None

    def find(self, dlid: str) -> list[_Target]:
        section = self._sections.get(dlid)
        if section is not None:
            return [_section_target(section)]
        if dlid in self._applied:
            return [_Target(dlid, self._applied[dlid], TARGET_DOCUMENT, None, None)]
        sections, applied = self._outside_records()
        if dlid in sections:
            return [_section_target(section) for section in sections[dlid]]
        if dlid in applied:
            return [_Target(dlid, applied[dlid], TARGET_DOCUMENT, None, None)]
        return []

    def _outside_records(self) -> tuple[dict, dict]:
        """今回の対象に入らない文書の、確定した値。最初に要るときに 1 回だけ読む。"""
        if self._outside is None:
            try:
                infos = state_store.load_all_dlid_records(self._root)
            except state_store.StateStoreError as exc:
                raise ImpactFailure(
                    [f"[DLID 索引]の記録を読めない（{exc.kind}）: {exc}"]
                ) from exc
            sections: dict[str, list[dict]] = {}
            applied: dict[str, str] = {}
            for info in infos:
                doc_id = info["doc_link_id"]
                if doc_id in self._applied or info["indexed_hash"] is None:
                    continue
                applied[doc_id] = info["indexed_hash"]
                for entry in info["sections"]:
                    sections.setdefault(entry["section_id"], []).append(
                        {"doc_link_id": doc_id, **entry}
                    )
            self._outside = (sections, applied)
        return self._outside


def _load_records(root: Path, doc_ids: Sequence[str]) -> dict[str, dict]:
    records = {}
    for doc_id in doc_ids:
        try:
            records[doc_id] = state_store.load_dlid_record(root, doc_id)
        except state_store.StateStoreError as exc:
            raise ImpactFailure(
                [f"[DLID 索引]の記録を読めない（{doc_id}、{exc.kind}）: {exc}"]
            ) from exc
    return records


def enumerate_impact(
    project_root: str | Path, key: str, member_ids: Sequence[str]
) -> ImpactResult:
    """記録と[現在ハッシュ]が異なる参照を、変更された文書ごとにまとめて返す。何も書き込まない。

    `member_ids` は今回の[確定 Index 対象リスト]の[文書 ID]。これらの文書が参照元である。
    """
    root = Path(project_root)
    records = _load_records(root, sorted(member_ids))
    targets = _Targets(root, records)

    entries_by_source: dict[str, list[dict]] = {
        doc_id: list(record["references"])
        for doc_id, record in records.items()
        if record["references"]
    }

    changed: dict[str, list[Referrer]] = {}
    scanned: list[str] = []
    for source_id in sorted(entries_by_source):
        source_path = records[source_id]["path"]
        document, current = _read_source(root, source_id, source_path)
        scanned.append(source_path)
        end_lines = {d.start_line: d.end_line for d in document.references}
        for entry in sorted(entries_by_source[source_id], key=lambda e: e["position"]):
            position = entry["position"]
            dlid = _entry_dlid(entry)
            if position >= len(current) or current[position].dlid != dlid:
                raise ImpactFailure(
                    [
                        f"[DLID 索引]の参照と参照元の現物が食い違っている"
                        f"（{source_path}、位置 {position}、参照先 {dlid}）"
                    ]
                )
            reference = current[position]
            definition = "".join(
                document.lines[reference.line : end_lines[reference.line]]
            ).rstrip("\r\n")
            # 記録がどこにも無い参照先は、比べない（check-links が検出する）。
            for target in targets.find(dlid):
                if record_matches(reference.recorded_hash, target.current_hash):
                    continue
                changed.setdefault(target.owner, []).append(
                    Referrer(
                        source_doc_id=source_id,
                        source_path=source_path,
                        line=reference.line + 1,
                        definition=definition,
                        label=reference.label,
                        link_path=reference.path,
                        fragment=reference.fragment,
                        target_dlid=dlid,
                        target_kind=target.kind,
                        target_section_id=target.section_id,
                        target_heading=target.heading,
                        recorded_hash=reference.recorded_hash,
                        current_hash=title_value(target.current_hash),
                    )
                )

    documents = tuple(
        ChangedDocument(
            doc_link_id=owner,
            path=_document_path(root, owner),
            referrers=tuple(
                sorted(changed[owner], key=lambda r: (r.source_path, r.line))
            ),
        )
        for owner in sorted(changed)
    )
    return ImpactResult(
        toc_key=key,
        scanned_documents=tuple(scanned),
        changed_documents=documents,
    )
