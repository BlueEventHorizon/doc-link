# /// script
# requires-python = ">=3.15"
# dependencies = []
#
# [tool.uv]
# exclude-newer = "3 days"
# ///
"""管理状態（`.doc-link/`）の配置を、[DLID 索引]と[ToC]に分けた配置へ移す、一度限りの移行。プラグインには配布しない。

旧配置: 文書ごとの 1 ファイルに、パス・要約・事実が同居し（`documents/<文書 ID>.json`）、[確定 ToC]は
`tocs/<キー>.json` に、所属と逆参照だけを持つ。

新配置:

- `documents/<文書 ID>.json`: [DLID 索引]の記録（`doc_link_id`・`path`・`indexed_hash`・`sections`・`references`・`last_check`）
- `toc/<キー>.json`: [確定 ToC]のキーごとの値（`toc_key`・`version`・`documents`）。対象指定は持たない
- `toc/documents/<文書 ID>.json`: [ToC]の文書ごとの情報（要約・`content_hash`・`applied_hash`）
- `scopes/<キー>.json`: [文書スコープ]（対象範囲の唯一の定義）。旧[確定 ToC]（`tocs/<キー>.json`、および対象指定を
  まだ持つ `toc/<キー>.json`）の `target_spec` から、記録の無いキーの分を作る。既にある記録は書き換えない
  （旧[確定 ToC]の指定と違うときは、警告する）。旧 `target_spec` を解釈できない・キーが違うときは、警告して記録を作らない
  （その後の `check-toc` は、記録の方法を案内して失敗する）

`applied_hash` は[索引済みハッシュ]（`indexed_hash`）にもなる。逆参照は保存せず、参照から導く。旧形式の記録にある
検査の時点（`checked_at`）と title の記録（`recorded_content_hash`）は、今は持たないので移すときに除く。

実行: `uv run --locked tools/migrations/migrate_state_layout.py PROJECT [--apply]`

- `--apply` なし: 何も書かず、移す内容の件数だけを返す
- `--apply` あり: 新配置を一時ディレクトリに組み立て、実際の読み取り（`state_store.load_confirmed_toc`）で、移行前の
  論理的な[確定 ToC]と一致することを確かめてから、プロジェクトへ書き、旧ファイル（`tocs/`）を除く。
  問題があれば何も書かない。冪等で、途中で止まっても、もう一度実行すれば収束する（新配置へ書き終えた記録は
  そのまま使い、旧配置のまま残る記録だけを移す。`toc/` と `toc/documents/` は、記録より先に書く）

標準出力は JSON（`status`・`documents`・`tocs`・`scopes`・`warnings`・`problems`）。`scopes` は作る（作った）
[文書スコープ]の件数。終了コード: 0 成功（移す物が無い・確認だけを含む）、1 問題があり何も書いていない（プロジェクトの
ディレクトリが無い、旧形式として読めない、など）、2 引数を受理できない。
"""

import argparse
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "plugins" / "doc-link" / "scripts"))

import state_store  # noqa: E402

SKILL = "migrate-state-layout"
STATE = state_store.STATE_DIR_NAME

_OLD_SUMMARY = (
    "doc_link_id",
    "title",
    "purpose",
    "summary",
    "tasks",
    "keywords",
    "content_hash",
)
_OLD_FACTS = ("applied_hash", "sections", "references", "last_check")
_NEW_RECORD = set(state_store._DLID_RECORD_FIELDS)


class MigrationProblem(Exception):
    """移行できない状態。何も書かない。"""


def _read_json_files(directory: Path) -> dict[str, tuple[Path, object]]:
    """`<符号化した名前>.json` を、デコードした名前から（パス・内容）への対応にして返す。"""
    found: dict[str, tuple[Path, object]] = {}
    if not directory.is_dir():
        return found
    for path in sorted(directory.glob("*" + state_store.FILE_SUFFIX)):
        if not path.is_file():
            continue
        try:
            name = state_store.decode_name(path.name[: -len(state_store.FILE_SUFFIX)])
            found[name] = (path, json.loads(path.read_text(encoding="utf-8")))
        except (OSError, ValueError, state_store.StateStoreError) as exc:
            raise MigrationProblem(f"読めない: {path}: {exc}") from exc
    return found


def _drop(entry, name):
    if isinstance(entry, dict) and name in entry:
        return {key: value for key, value in entry.items() if key != name}
    return entry


def _without_legacy_fields(document: dict) -> dict:
    """旧形式にだけある、検査の時点と title の記録を除く。"""
    converted = dict(document)
    if "last_check" in converted:
        converted["last_check"] = _drop(converted["last_check"], "checked_at")
    if isinstance(converted.get("references"), list):
        converted["references"] = [
            {
                **_drop(entry, "recorded_content_hash"),
                **(
                    {"check": _drop(entry["check"], "checked_at")}
                    if isinstance(entry, dict) and "check" in entry
                    else {}
                ),
            }
            if isinstance(entry, dict)
            else entry
            for entry in converted["references"]
        ]
    return converted


def _is_new_record(document: dict) -> bool:
    return isinstance(document, dict) and set(document) == _NEW_RECORD


def _convert_document(doc_id: str, path: Path, document) -> tuple[dict, dict | None]:
    """旧配置の文書ごとのファイルから、（記録、[ToC]の文書ごとの情報）を作る。

    すでに新配置の記録なら（記録, `None`）。事実を 1 つも持たない旧記録は、確定した事実が無いものとして移す。
    """
    if not isinstance(document, dict):
        raise MigrationProblem(f"文書情報が JSON のオブジェクトでない: {path}")
    if _is_new_record(document):
        return document, None
    document = _without_legacy_fields(document)
    unknown = set(document) - set(_OLD_SUMMARY) - set(_OLD_FACTS) - {"path"}
    missing = (set(_OLD_SUMMARY) | {"path"}) - set(document)
    if unknown or missing:
        raise MigrationProblem(
            f"旧形式の文書情報として読めない: {path}（不足 {sorted(missing)}、不明 {sorted(unknown)}）"
        )
    if document["doc_link_id"] != doc_id:
        raise MigrationProblem(
            f"ファイル名と doc_link_id が違う: {path}（{document['doc_link_id']!r}）"
        )
    applied = document.get("applied_hash")
    record = {
        "doc_link_id": doc_id,
        "path": document["path"],
        "indexed_hash": applied,
        "sections": document.get("sections", []),
        "references": document.get("references", []),
        "last_check": document.get("last_check"),
    }
    toc_info = {name: document[name] for name in _OLD_SUMMARY}
    toc_info["applied_hash"] = applied
    return record, toc_info


def _plan(project: Path) -> dict:
    """旧配置を読み、新配置の内容（記録・文書ごとの情報・[確定 ToC]のファイル）を組み立てる。"""
    documents = _read_json_files(project / STATE / state_store.DOCUMENTS_DIR_NAME)
    old_tocs = _read_json_files(project / STATE / "tocs")
    # 対象指定をまだ持つ（中間の配置の）`toc/<キー>.json`。`tocs/` に同じキーがあれば、`tocs/` を移す
    for key, (path, toc) in _read_json_files(
        project / STATE / state_store.TOC_DIR_NAME
    ).items():
        if isinstance(toc, dict) and "target_spec" in toc and key not in old_tocs:
            old_tocs[key] = (path, toc)
    existing_infos = _read_json_files(
        project / STATE / state_store.TOC_DIR_NAME / state_store.TOC_DOCUMENTS_DIR_NAME
    )
    records: dict[str, dict] = {}
    toc_infos: dict[str, dict] = {}
    converted_ids: list[str] = []
    for doc_id, (path, document) in documents.items():
        record, toc_info = _convert_document(doc_id, path, document)
        records[doc_id] = record
        if toc_info is not None:
            toc_infos[doc_id] = toc_info
            converted_ids.append(doc_id)
        elif doc_id in existing_infos:
            # 中断した移行の再実行: すでに新配置へ移した文書の、[ToC]の文書ごとの情報
            toc_infos[doc_id] = existing_infos[doc_id][1]
    toc_files: dict[str, dict] = {}
    scopes: dict[str, dict] = {}
    warnings: list[str] = []
    for key, (path, toc) in old_tocs.items():
        if (
            not isinstance(toc, dict)
            or toc.get("toc_key") != key
            or not isinstance(toc.get("documents"), list)
            or not all(isinstance(item, str) for item in toc["documents"])
        ):
            raise MigrationProblem(
                f"旧形式の確定 ToC として読めない（所属が文書 ID の配列でない形式は、移行の対象外）: {path}"
            )
        for field in ("version", "target_spec"):
            if field not in toc:
                raise MigrationProblem(
                    f"旧形式の確定 ToC として読めない（{field} が無い）: {path}"
                )
        for doc_id in toc["documents"]:
            if doc_id not in records:
                raise MigrationProblem(
                    f"確定 ToC の所属文書の文書情報が無い: {path}（{doc_id}）"
                )
            if doc_id not in toc_infos:
                raise MigrationProblem(
                    f"確定 ToC の所属文書の[ToC]の文書ごとの情報が無い: {path}（{doc_id}）"
                )
        toc_files[key] = {
            "toc_key": key,
            "version": toc["version"],
            "documents": sorted(toc["documents"]),
        }
        scope = _scope_from_the_old_spec(
            project, key, path, toc["target_spec"], warnings
        )
        if scope is not None:
            scopes[key] = scope
    return {
        "scopes": scopes,
        "records": records,
        "toc_infos": toc_infos,
        "converted_ids": converted_ids,
        "toc_files": toc_files,
        "old_tocs": {key: toc for key, (_, toc) in old_tocs.items()},
        "old_documents": {doc_id: doc for doc_id, (_, doc) in documents.items()},
        "warnings": warnings,
    }


def _scope_from_the_old_spec(
    project: Path, key: str, path: Path, spec, warnings: list[str]
) -> dict | None:
    """旧[確定 ToC]の対象指定から、[文書スコープ]の記録を作る。作らないときは `None`（理由は警告に積む）。

    既にある記録は書き換えない。旧指定と違うときは、既にある記録を使うことを警告する。
    """
    scope = None
    if isinstance(spec, dict) and spec.get("key") == key:
        candidate = {
            "key": key,
            "paths": spec.get("paths"),
            "dirs": spec.get("dirs"),
            "exclude": spec.get("exclude"),
        }
        try:
            state_store.validate_document_scope(candidate)
            scope = candidate
        except state_store.StateStoreError:
            scope = None
    try:
        recorded = state_store.load_document_scope(project, key)
    except state_store.StateStoreError as exc:
        if exc.kind != state_store.KIND_MISSING:
            warnings.append(
                f"{key}: 既にある文書スコープを読めない（書き換えない）: {exc}"
            )
            return None
    else:
        if scope is not None and recorded != state_store._normalize_scope(scope):
            warnings.append(
                f"{key}: 既にある文書スコープが、旧確定 ToC の対象指定と違う（既にある記録を使い、書き換えない）: {path}"
            )
        return None
    if scope is None:
        warnings.append(
            f"{key}: 旧確定 ToC の対象指定から文書スコープを作れない（解釈できない、またはキーが違う）。"
            f"`index-dlid`・`index-docs`・`embed-dlid` のいずれかで記録する: {path}"
        )
    return scope


def _logical_toc_before(plan: dict, key: str) -> dict:
    """移行前の保存から、論理的な[確定 ToC]を組み立てる（`reverse_references` を除く）。"""
    old_toc = plan["old_tocs"][key]
    toc = {
        "toc_key": key,
        "version": old_toc["version"],
        "documents": [],
        "sections": [],
        "references": [],
        "last_checks": [],
    }
    for doc_id in old_toc["documents"]:
        facts = _facts_before(plan, doc_id)
        toc["documents"].append(
            {"doc_link_id": doc_id, "applied_hash": facts["applied_hash"]}
        )
        toc["sections"] += [
            {"doc_link_id": doc_id, **entry} for entry in facts["sections"]
        ]
        toc["references"] += [
            {"source_doc_id": doc_id, **entry} for entry in facts["references"]
        ]
        if facts["last_check"] is not None:
            toc["last_checks"].append({"doc_link_id": doc_id, **facts["last_check"]})
    return toc


def _facts_before(plan: dict, doc_id: str) -> dict:
    """文書の事実（反映済みハッシュ・節・参照・最終検査状態）。旧配置のファイルから直接読む（新配置のものは記録から）。"""
    document = plan["old_documents"][doc_id]
    if _is_new_record(document):
        return {
            "applied_hash": document["indexed_hash"],
            "sections": document["sections"],
            "references": document["references"],
            "last_check": document["last_check"],
        }
    document = _without_legacy_fields(document)
    return {
        "applied_hash": document.get("applied_hash"),
        "sections": document.get("sections", []),
        "references": document.get("references", []),
        "last_check": document.get("last_check"),
    }


def _canonical(toc: dict) -> dict:
    return {
        name: (
            sorted(value, key=lambda item: json.dumps(item, sort_keys=True))
            if isinstance(value, list)
            else value
        )
        for name, value in toc.items()
    }


def _write_new_layout(root: Path, plan: dict, only_converted: bool) -> None:
    """新配置を `root` の下へ書く。順序: [文書スコープ]、ToC の文書ごとの情報、[確定 ToC]のファイル、記録。

    [文書スコープ]を先に書くのは、[確定 ToC]のファイルから対象指定を除く前に、その値を残すためである。
    """
    for scope in plan["scopes"].values():
        state_store.save_document_scope(root, SKILL, scope)
    for doc_id, info in plan["toc_infos"].items():
        state_store.write_if_changed(
            root,
            SKILL,
            state_store.toc_document_path(root, doc_id),
            state_store.serialize(info),
        )
    for key, toc_file in plan["toc_files"].items():
        state_store.write_if_changed(
            root,
            SKILL,
            state_store.confirmed_toc_path(root, key),
            state_store.serialize(toc_file),
        )
    ids = plan["converted_ids"] if only_converted else list(plan["records"])
    for doc_id in ids:
        state_store.write_if_changed(
            root,
            SKILL,
            state_store.dlid_record_path(root, doc_id),
            state_store.serialize(plan["records"][doc_id]),
        )


def _validate(plan: dict) -> None:
    try:
        for record in plan["records"].values():
            state_store.validate_dlid_record(record)
        for info in plan["toc_infos"].values():
            state_store.validate_toc_document(info)
        for toc_file in plan["toc_files"].values():
            state_store._validate_toc_file(toc_file)
        for scope in plan["scopes"].values():
            state_store.validate_document_scope(scope)
    except state_store.StateStoreError as exc:
        raise MigrationProblem(f"移行後の値が検証に通らない: {exc}") from exc
    for key, toc_file in plan["toc_files"].items():
        for doc_id in toc_file["documents"]:
            if plan["records"][doc_id]["indexed_hash"] is None:
                raise MigrationProblem(
                    f"確定 ToC の所属文書に、確定した事実が無い: {key}（{doc_id}）"
                )


def _verify_with_the_real_reader(plan: dict) -> list[str]:
    """一時ディレクトリへ新配置を組み立て、実際の読み取りが、移行前の論理的な[確定 ToC]と一致することを確かめる。"""
    warnings: list[str] = []
    with tempfile.TemporaryDirectory() as staging:
        root = Path(staging)
        _write_new_layout(root, plan, only_converted=False)
        for key in plan["toc_files"]:
            try:
                after = state_store.load_confirmed_toc(root, key)
            except state_store.StateStoreError as exc:
                raise MigrationProblem(
                    f"移行後の確定 ToC を読めない: {key}: {exc}"
                ) from exc
            before = _logical_toc_before(plan, key)
            derived = after.pop("reverse_references")
            if _canonical(after) != _canonical({**before}):
                raise MigrationProblem(
                    f"移行の前後で、論理的な確定 ToC が一致しない: {key}"
                )
            stored = plan["old_tocs"][key].get("reverse_references")
            if stored is not None and _canonical({"r": stored}) != _canonical(
                {"r": derived}
            ):
                warnings.append(
                    f"{key}: 保存されていた逆参照が、参照から導いた値と違う（導いた値を使う）"
                )
    return warnings


def migrate(project: Path, apply: bool) -> dict:
    if not project.is_dir():
        raise MigrationProblem(f"プロジェクトのディレクトリが無い: {project}")
    state = project / STATE
    if not state.is_dir():
        return _result("nothing_to_migrate", {}, [])
    plan = _plan(project)
    old_tocs_dir = state / "tocs"
    work_needed = (
        bool(plan["converted_ids"]) or old_tocs_dir.is_dir() or bool(plan["toc_files"])
    )
    if not work_needed:
        return _result("nothing_to_migrate", plan, [])
    _validate(plan)
    warnings = [*plan["warnings"], *_verify_with_the_real_reader(plan)]
    if not apply:
        return _result("dry_run", plan, warnings)
    _write_new_layout(project, plan, only_converted=True)
    if old_tocs_dir.is_dir():
        for path in old_tocs_dir.glob("*" + state_store.FILE_SUFFIX):
            path.unlink()
        for path in old_tocs_dir.iterdir():
            if path.name == ".DS_Store":
                path.unlink()
        try:
            old_tocs_dir.rmdir()
        except OSError as exc:
            warnings.append(
                f"旧配置の tocs/ に、移行の対象でないファイルが残っている: {exc}"
            )
    return _result("migrated", plan, warnings)


def _result(status: str, plan, warnings: list[str]) -> dict:
    return {
        "status": status,
        "documents": len(plan.get("converted_ids", [])) if plan else 0,
        "tocs": len(plan.get("toc_files", {})) if plan else 0,
        "scopes": len(plan.get("scopes", {})) if plan else 0,
        "warnings": warnings,
        "problems": [],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("project", type=Path, help="移行するプロジェクトのルート")
    parser.add_argument("--apply", action="store_true", help="書き込んで移行する")
    args = parser.parse_args(argv)
    try:
        result = migrate(args.project.resolve(), args.apply)
    except MigrationProblem as exc:
        result = {
            "status": "blocked",
            "documents": 0,
            "tocs": 0,
            "scopes": 0,
            "warnings": [],
            "problems": [str(exc)],
        }
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
