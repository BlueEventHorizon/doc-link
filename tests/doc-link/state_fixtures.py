"""テストが管理状態を作る・読むための共通の部品。

文書 1 件の状態は、[DLID 索引]の記録（`documents/`）と、[ToC]の文書ごとの情報（`toc/documents/`）の
2 つのファイルに分かれて保存される。多くのテストは文書の状態を「パス・要約・事実」のひとまとまりで作り、
読むので、そのまとまりと 2 つのファイルとの変換をここに置く。本番のコードは使わない。
"""

import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / "plugins" / "doc-link" / "scripts")
)

import dlid_index  # noqa: E402
import document_reading  # noqa: E402
import markdown_reader  # noqa: E402
import state_store  # noqa: E402
import toc_candidate  # noqa: E402
import toc_change  # noqa: E402

_TOC_FIELDS = (
    "doc_link_id",
    "title",
    "purpose",
    "summary",
    "tasks",
    "keywords",
    "content_hash",
    "applied_hash",
)
_RECORD_FACTS = ("sections", "references", "last_check")


def record_path(root, skill, doc_link_id, path) -> bool:
    """文書のパスだけを[DLID 索引]の記録へ書く。記録が無ければ、確定した事実を持たない記録を作る。"""
    try:
        record = {**state_store.load_dlid_record(root, doc_link_id), "path": path}
    except state_store.StateStoreError as exc:
        if exc.kind != state_store.KIND_MISSING:
            raise
        record = {
            "doc_link_id": doc_link_id,
            "path": path,
            "indexed_hash": None,
            "sections": [],
            "references": [],
            "last_check": None,
        }
    return state_store.save_dlid_record(root, skill, record)


def save_document(root, skill, info) -> bool:
    """文書の状態を保存する。書き換えたとき `True`。

    `info` は `path` と要約（`doc_link_id`・`title`・`purpose`・`summary`・`tasks`・`keywords`・`content_hash`）を
    持つ。`applied_hash` を持てば、[ToC]の文書ごとの情報へ書く。`sections`・`references`・`last_check` を
    持てば、[DLID 索引]の記録の事実として書き、`applied_hash` を[索引済みハッシュ]にする。どちらも
    持たなければ、保存済みの値を保つ（パスだけを書く記録は、確定した事実を持たない）。
    """
    toc_info = {name: info[name] for name in _TOC_FIELDS if name in info}
    written = state_store.save_toc_document(root, skill, toc_info)
    written |= record_path(root, skill, info["doc_link_id"], info["path"])
    if any(name in info for name in _RECORD_FACTS):
        record = state_store.load_dlid_record(root, info["doc_link_id"])
        for name in _RECORD_FACTS:
            if name in info:
                record[name] = info[name]
        record["indexed_hash"] = info.get("applied_hash")
        written |= state_store.save_dlid_record(root, skill, record)
    return written


def load_document(root, doc_link_id) -> dict:
    """文書の状態を、パス・要約・事実のひとまとまりで読む（`save_document` の逆）。"""
    record = state_store.load_dlid_record(root, doc_link_id)
    info = state_store.load_toc_document(root, doc_link_id)
    return {
        **info,
        "path": record["path"],
        "indexed_hash": record["indexed_hash"],
        "sections": record["sections"],
        "references": record["references"],
        "last_check": record["last_check"],
    }


def save_confirmed_toc(root, skill, toc) -> bool:
    """論理的な[確定 ToC]を保存する。

    文書ごとの事実（節・参照・最終検査状態）を[DLID 索引]の記録へ書いてから、`state_store.save_confirmed_toc` で
    [確定 ToC]を保存する（本番では `dlid_index.build` が先に記録を書く）。記録のパスは、
    保存済みの値を保つ（無い記録・情報は、最小の値で作る）。
    """
    for entry in toc["documents"]:
        doc_id = entry["doc_link_id"]
        try:
            state_store.load_toc_document(root, doc_id)
        except state_store.StateStoreError as exc:
            if exc.kind != state_store.KIND_MISSING:
                raise
            state_store.save_toc_document(
                root,
                skill,
                {
                    "doc_link_id": doc_id,
                    "title": "t",
                    "purpose": "p",
                    "summary": [],
                    "tasks": [],
                    "keywords": [],
                    "content_hash": entry["applied_hash"],
                },
            )
        try:
            record = state_store.load_dlid_record(root, doc_id)
        except state_store.StateStoreError as exc:
            if exc.kind != state_store.KIND_MISSING:
                raise
            record = {
                "doc_link_id": doc_id,
                "path": f"{doc_id}.md",
                "indexed_hash": None,
                "sections": [],
                "references": [],
                "last_check": None,
            }
        record["sections"] = [
            {k: v for k, v in e.items() if k != "doc_link_id"}
            for e in toc["sections"]
            if e["doc_link_id"] == doc_id
        ]
        record["references"] = [
            {k: v for k, v in e.items() if k != "source_doc_id"}
            for e in toc["references"]
            if e["source_doc_id"] == doc_id
        ]
        record["last_check"] = next(
            (
                {k: v for k, v in e.items() if k != "doc_link_id"}
                for e in toc["last_checks"]
                if e["doc_link_id"] == doc_id
            ),
            None,
        )
        record["indexed_hash"] = entry["applied_hash"]
        state_store.save_dlid_record(root, skill, record)
    return state_store.save_confirmed_toc(root, skill, toc)


def publish_index_and_toc(root, skill, key, changes, check):
    """[DLID 索引]を先に確定してから、[ToC]を公開する（`index-docs` と同じ順）。[文書スコープ]は記録しない。"""
    previous = {}
    for doc_link_id in state_store.list_dlid_ids(root):
        try:
            previous[doc_link_id] = state_store.load_dlid_record(root, doc_link_id)
        except state_store.StateStoreError:
            continue
    confirmed = changes.confirmed_documents
    current = {}
    for item in confirmed:
        text = document_reading.read_text(root, item.path)
        current[item.doc_link_id] = (
            item.path,
            markdown_reader.read_document(text),
            text,
        )
    facts = dlid_index.assemble_facts(root, confirmed, current, check)
    hashes = {c.doc_link_id: c.new_hash for c in changes.documents if c.new_hash}
    dlid_index.publish_records(root, skill, confirmed, hashes, facts)
    return toc_candidate.build_and_publish(root, skill, key, changes, check, previous)


def publish_toc(root, key, paths):
    """保存済みの文書の状態から、`index-docs` が確定した[ToC]と同じものを作って公開する。

    [文書スコープ]は記録しない（要るテストが記録する）。
    """
    changes = toc_change.build_change_set(root, key, list(paths))
    check = dlid_index.check_references(root, changes.confirmed_documents)
    return publish_index_and_toc(root, "test", key, changes, check)
