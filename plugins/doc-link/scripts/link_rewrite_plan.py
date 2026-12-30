"""参照の照合の結果から、リンク定義に書く値と、書かずに返す参照を決める共通モジュール（ファイルを読み書きしない）。

DES-016 §5 を実装する。参照の書き直しと、参照の検査の案内が、同じ判定を使う。案内が「直せる」と示すものと、実際に
書くものを食い違わせないためである。入口 script ではないので、PEP 723 とロックは持たない（使う script が宣言する）。

決まり

- どの検出事項も、書き直し計画か返す参照に入る。両方に入るのは、パスだけを直せる `anchor_undetermined` だけである
- 返す理由は 1 つで、`_reason` の条件の順だけで決まる
- 書く箇所が決まるかは、実際に書く値の位置だけで決める。title だけを書くなら、フラグメントの位置が不明でも書く
- 既に title のあるリンク定義に、title を書く計画は作らない

返す参照の項目（DES-016 §7.2）

- 位置と理由の項目は、いつも持つ。値が決まらない `resolved_path` と、インラインリンクの `label` は `None` である
- 値は、照合したときのものである。パスだけを直した参照（`anchor_undetermined`）でも、`target`・`resolved_path` は直す前の値で、
  直した後のパスは `current_path` にある
- 候補の項目は、値のあるものだけを持つ。`current_anchor` は、パスの不一致では、パスを直した後のアンカーである。
  `duplicate_locations` は、参照先の[DLID]が 2 か所以上にあるときだけ持つ
"""

from collections.abc import Sequence
from dataclasses import asdict, dataclass

import link_check
from definition_position import DefinitionPosition
from link_anchor import KIND_DEFINITION, KIND_INLINE
from link_check import Evidence
from markdown_reader import is_dlid

REASON_TARGET_NOT_FOUND = "target_not_found"
REASON_INLINE_LINK = "inline_link"
REASON_TITLE_WITHOUT_DLID = "title_without_dlid"
REASON_FRAGMENT_UNRESOLVED = "fragment_unresolved"
REASON_HEADING_WITHOUT_DLID = "heading_without_dlid"
REASON_SAME_NAME_HEADINGS = "same_name_headings"
REASON_LABEL_MISMATCH = "label_mismatch"
REASON_TARGET_DUPLICATED = "target_duplicated"
REASON_PATH_AMBIGUOUS = "path_ambiguous"
REASON_POSITION_UNKNOWN = "position_unknown"
REASON_ANCHOR_UNDETERMINED = "anchor_undetermined"

_NOT_FOUND_CATEGORIES = frozenset(
    {
        link_check.CATEGORY_ABSENT,
        link_check.CATEGORY_MISSING_SECTION,
        link_check.CATEGORY_UNRESOLVED,
    }
)
_UNAVAILABLE_TITLE_REASONS = {
    link_check.TITLE_FRAGMENT_UNRESOLVED: REASON_FRAGMENT_UNRESOLVED,
    link_check.TITLE_HEADING_WITHOUT_DLID: REASON_HEADING_WITHOUT_DLID,
}


@dataclass(frozen=True)
class Rewrite:
    """リンク定義 1 件の書き直し。`title`・`path`・`fragment` は書く値（符号化する前）で、変えないものは `None`。

    ほかは、結果の報告に使う値である。`resolved_path` は、直した後のリンク先のパス（ルート相対）とする。
    """

    definition: DefinitionPosition
    title: str | None
    path: str | None
    fragment: str | None
    source_doc_id: str | None
    target_before: str
    resolved_path: str
    dlid: str


@dataclass(frozen=True)
class DocumentPlan:
    """文書 1 つの書き直し計画。`source_bytes` は、照合したときの原文。"""

    source_path: str
    source_bytes: bytes
    rewrites: tuple[Rewrite, ...]


@dataclass(frozen=True)
class RewritePlan:
    """判定の結果。`documents` は、書くもののある文書だけを持つ。`returned` は、返す参照（明細の形）である。"""

    documents: tuple[DocumentPlan, ...]
    returned: tuple[dict, ...]

    @property
    def rewrite_count(self) -> int:
        return sum(len(document.rewrites) for document in self.documents)


@dataclass(frozen=True)
class _Values:
    """書く値。返す理由があっても、分かる値を持つ。"""

    title: str | None = None
    path: str | None = None
    fragment: str | None = None


def decide(findings: Sequence[dict], evidence: Sequence[Evidence]) -> RewritePlan:
    """照合の検出事項と判定材料（同じ添字が対応する）から、書き直し計画と返す参照を決める。"""
    rewrites: dict[str, list[Rewrite]] = {}
    source_bytes: dict[str, bytes] = {}
    returned = []
    for finding, material in zip(findings, evidence, strict=True):
        values = _values(finding, material)
        reason = _reason(finding, material, values)
        if reason is not None:
            returned.append(_returned(finding, material, reason))
        # アンカーが決まらなくても、パスは直せる
        if reason is None or (
            reason == REASON_ANCHOR_UNDETERMINED and values.path is not None
        ):
            source = finding["source_path"]
            source_bytes[source] = material.source_bytes
            rewrites.setdefault(source, []).append(_rewrite(finding, material, values))
    return RewritePlan(
        tuple(
            DocumentPlan(source, source_bytes[source], tuple(items))
            for source, items in rewrites.items()
        ),
        tuple(returned),
    )


def _values(finding: dict, evidence: Evidence) -> _Values:
    category = finding["category"]
    if category == link_check.CATEGORY_LINK_WITHOUT_DLID:
        return _Values(
            finding.get("suggested_title"),
            evidence.relative_path,
            finding.get("current_anchor"),
        )
    if category == link_check.CATEGORY_FRAGMENT_MISMATCH:
        return _Values(fragment=finding["current_anchor"])
    if category == link_check.CATEGORY_PATH_MISMATCH:
        return _Values(
            path=evidence.relative_path, fragment=evidence.anchor_after.anchor
        )
    return _Values()


def _reason(finding: dict, evidence: Evidence, values: _Values) -> str | None:
    """書かずに返す理由。DES-016 §5.2 の表の順に見て、最初に当たったもの。"""
    category = finding["category"]
    definition = evidence.definition
    without_dlid = category == link_check.CATEGORY_LINK_WITHOUT_DLID
    path_mismatch = category == link_check.CATEGORY_PATH_MISMATCH

    if category in _NOT_FOUND_CATEGORIES:
        return REASON_TARGET_NOT_FOUND
    if definition is None:
        return REASON_INLINE_LINK
    if without_dlid:
        if definition.has_title:
            return REASON_TITLE_WITHOUT_DLID
        unavailable = finding.get("suggested_title_unavailable_reason")
        if unavailable is not None:
            return _UNAVAILABLE_TITLE_REASONS[unavailable]
        if evidence.same_name_headings:
            return REASON_SAME_NAME_HEADINGS
        label = definition.label.strip()
        if values.title is not None and is_dlid(label) and label != _dlid(finding):
            return REASON_LABEL_MISMATCH
    if category == link_check.CATEGORY_DUPLICATE or (
        without_dlid and len(evidence.dlid_locations) > 1
    ):
        return REASON_TARGET_DUPLICATED
    if (path_mismatch and values.path is None) or (
        without_dlid and evidence.candidate_paths
    ):
        return REASON_PATH_AMBIGUOUS
    if not _positions_are_known(definition, values):
        return REASON_POSITION_UNKNOWN
    undetermined = (
        not evidence.anchor_after.matches
        if path_mismatch
        else category == link_check.CATEGORY_FRAGMENT_MISMATCH
    )
    if undetermined and not values.fragment:
        return REASON_ANCHOR_UNDETERMINED
    return None


def _positions_are_known(definition: DefinitionPosition, values: _Values) -> bool:
    return all(
        position is not None
        for value, position in (
            (values.title, definition.title_position),
            (values.path, definition.path),
            (values.fragment, definition.fragment),
        )
        if value
    )


def _dlid(finding: dict) -> str:
    """参照先の[DLID]。title に書く値があれば、その[DLID]である。"""
    title = finding.get("suggested_title")
    return finding["dlid"] if title is None else title.split()[-1]


def _rewrite(finding: dict, evidence: Evidence, values: _Values) -> Rewrite:
    return Rewrite(
        definition=evidence.definition,
        title=values.title,
        path=values.path,
        fragment=values.fragment or None,
        source_doc_id=finding["source_doc_id"],
        target_before=finding["target"],
        resolved_path=_resolved_after(finding, values),
        dlid=_dlid(finding),
    )


def _resolved_after(finding: dict, values: _Values) -> str:
    if finding["category"] == link_check.CATEGORY_PATH_MISMATCH:
        return finding["current_path"]
    resolved = finding["resolved_path"]
    if values.path is None:
        return resolved
    # title の無いリンク定義のパスは、名前の大文字小文字だけが変わる。書く相対パスの名前は、リンク先のパスの末尾に当たる
    names = [name for name in values.path.split("/") if name != ".."]
    return "/".join([*resolved.split("/")[: -len(names)], *names])


def _returned(finding: dict, evidence: Evidence, reason: str) -> dict:
    definition = evidence.definition
    after = evidence.anchor_after
    candidates = {
        "suggested_title": finding.get("suggested_title"),
        "current_anchor": finding.get("current_anchor")
        or (after.anchor if after is not None else None),
        "current_path": finding.get("current_path"),
        "candidate_paths": list(evidence.candidate_paths),
        "duplicate_locations": [asdict(item) for item in evidence.dlid_locations]
        if len(evidence.dlid_locations) > 1
        else None,
        "candidate_headings": [asdict(item) for item in evidence.same_name_headings],
    }
    return {
        "source_path": finding["source_path"],
        "source_doc_id": finding["source_doc_id"],
        "resolved_path": finding.get("resolved_path"),
        "line": finding["line"],
        "label": None if definition is None else definition.label,
        "kind": KIND_INLINE if definition is None else KIND_DEFINITION,
        "target": finding["target"],
        "reason": reason,
        **{name: value for name, value in candidates.items() if value},
    }


def returned_guidance(
    returned: Sequence[dict], unsearched_documents: Sequence[dict]
) -> list[str]:
    """返した参照の扱いの案内（DES-016 §8）。参照の検査と参照の書き直しが、同じ文を示す。該当するものだけを返す。"""
    reasons = [item["reason"] for item in returned]
    guidance = []
    if reasons:
        guidance.append(
            f"`update-links` が書かずに返す参照が {len(reasons)} 件ある。`update-links` の後に残るので、参照元を読んで直し方を"
            "決め、一覧（文書・行・書く値）を利用者に示して、承認された分だけを直す。利用者に確認できない文脈では、直さずに"
            "一覧を報告する"
        )
    duplicated = reasons.count(REASON_TARGET_DUPLICATED)
    if duplicated:
        guidance.append(
            f"そのうち {duplicated} 件は、参照先の DLID が重複している（`{REASON_TARGET_DUPLICATED}`）。先に重複を直す。"
            "重複している箇所（`update-links` の明細ファイルの `duplicate_locations`）を利用者に示し、どれが原本かを確認する。"
            "原本でない箇所の DLID を、`issue-dlid` で発行した値に替えてから、検査し直す。参照元は、その後に見直す"
        )
    if REASON_TARGET_NOT_FOUND in reasons and unsearched_documents:
        guidance.append(
            "見つからない参照があり、参照先を探すときに読めなかった文書かディレクトリもある（明細ファイルの"
            " `unsearched_documents`）。参照先を見落とした可能性がある。読めない原因を直して検査し直すまで、参照を消さない"
        )
    return guidance
