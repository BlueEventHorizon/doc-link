"""[DLID 索引]を新しくする前の、[確定 ToC]に所属する文書の記録（前回の値）を控える共通モジュール。

[ToC]の構築は、最初に[DLID 索引]を完成させる（DES-005 §3.2）。[ToC]は、文書のパス・セクション・参照を
[DLID 索引]の記録から読むので、[DLID 索引]を新しくすると、前回の[確定 ToC]との違いのうち、これらの違いが分からなく
なる。そこで、新しくする前の記録を控え、[ToC]の変更集合と版を決めるときに、比べる元として使う。

控えるのは[ToC]の側の都合であり、[DLID 索引]はこのモジュールを知らない。控えは作業ファイル
（`.temp/doc-link/index-docs/previous-<符号化した[ToC 識別キー]>.json`）で、管理状態ではない。無ければ、
[DLID 索引]の記録をそのまま比べる元にする。入口 script ではないので、PEP 723 とロックは持たない。

- `save(...)`: 控えが無ければ作り、作ったとき真を返す。既にあれば変えない（[確定 ToC]を公開するまでの、最初の値を保つ。
  構築のやり直しをまたいで残る）。[確定 ToC]が無ければ何もしない。記録の無い文書は控えない。読めない・書けない
  ときは `state_store.StateStoreError`
- `load(...)`: 控えた記録を、[文書 ID]から記録への対応で返す。無ければ空。読めない・壊れているときは
  `state_store.StateStoreError`
- `clear(...)`: 控えを削除する。[確定 ToC]を公開した後と、[DLID 索引]が変わらなかったときに呼ぶ
"""

import json
from pathlib import Path

import state_store

PREFIX = "previous-"


def path_of(project_root: str | Path, skill: str, toc_key: str) -> Path:
    return (
        Path(project_root).joinpath(*state_store.TEMP_ROOT, skill)
        / f"{PREFIX}{state_store.encode_name(toc_key)}{state_store.FILE_SUFFIX}"
    )


def save(project_root: str | Path, skill: str, toc_key: str) -> bool:
    """[確定 ToC]に所属する文書の、今の[DLID 索引]の記録を控える。作ったとき真。"""
    root = Path(project_root)
    path = path_of(root, skill, toc_key)
    if path.exists():
        return False
    try:
        members = state_store.load_toc_members(root, toc_key)
    except state_store.StateStoreError as exc:
        if exc.kind == state_store.KIND_MISSING:
            return False
        raise
    records = []
    for doc_link_id in members:
        try:
            records.append(state_store.load_dlid_record(root, doc_link_id))
        except state_store.StateStoreError as exc:
            if exc.kind != state_store.KIND_MISSING:
                raise
    state_store.write_if_changed(
        root,
        skill,
        path,
        state_store.serialize({"toc_key": toc_key, "records": records}),
    )
    return True


def load(project_root: str | Path, skill: str, toc_key: str) -> dict[str, dict]:
    """控えた記録を、[文書 ID]から記録への対応で返す。控えが無ければ空。"""
    path = path_of(project_root, skill, toc_key)
    try:
        value = json.loads(path.read_bytes().decode("utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise state_store.StateStoreError(
            state_store.KIND_CORRUPT, f"前回の値の控えを読めない: {exc}", path
        ) from exc
    records = value.get("records") if isinstance(value, dict) else None
    if not isinstance(records, list) or value.get("toc_key") != toc_key:
        raise state_store.StateStoreError(
            state_store.KIND_CORRUPT, "前回の値の控えの形が正しくない", path
        )
    for record in records:
        state_store.validate_dlid_record(record)
    return {record["doc_link_id"]: record for record in records}


def clear(project_root: str | Path, skill: str, toc_key: str) -> None:
    path_of(project_root, skill, toc_key).unlink(missing_ok=True)
