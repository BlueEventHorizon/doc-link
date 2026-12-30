"""管理状態の保存層。`.doc-link/` の[DLID 索引]・[ToC]・[文書スコープ]を決定論的な JSON で保存・読取りする。

標準ライブラリだけで動くライブラリ用モジュールであり、入口 script を持たない。これを使う
script が PEP 723 の宣言とロックを持つ。保存と読取り、置き換えの機構だけを持ち、[ToC 候補]の検査や
確定の判定は持たない（DES-002 §4、DES-003 §2、DES-005 §5）。

## 配置

- `.doc-link/documents/<符号化した文書 ID>.json`: [DLID 索引]の記録。文書 ID ごとに 1 ファイル。[ToC]を知らない
- `.doc-link/toc/<符号化した ToC 識別キー>.json`: [確定 ToC]のうち、キーごとに決まる値。キーごとに 1 ファイル
- `.doc-link/toc/documents/<符号化した文書 ID>.json`: [ToC]の文書ごとの情報（要約と[反映済みハッシュ]）。
  文書 ID ごとに 1 ファイルで、全[ToC 識別キー]が共有する
- `.doc-link/scopes/<符号化した ToC 識別キー>.json`: [文書スコープ]。キー・`paths`・`dirs`・`exclude` だけを持つ。
  [ToC]に依存せず、[ToC]を持たないキーにも作れる（DES-003 §2、DES-005 §2.3）

## 保存の持ち方

同じ文書の値は、[ToC 識別キー]が違っても 1 つである。

- [DLID 索引]の記録: `doc_link_id`・`path`・`indexed_hash`（[索引済みハッシュ]。確定した時点の[内容ハッシュ]。
  まだ確定していなければ `None`）・`sections`・`references`・`last_check`
- [ToC]の文書ごとの情報: 要約の 7 項目（`doc_link_id`・`title`・`purpose`・`summary`・`tasks`・`keywords`・
  `content_hash`）と `applied_hash`（[反映済みハッシュ]。どの[確定 ToC]にもまだ入っていなければ `None`）。
  `content_hash` は要約を生成した時点の[内容ハッシュ]である
- [確定 ToC]のファイル: `toc_key`・`version`・`documents`（所属する文書 ID の配列）。対象指定は持たない
  （対象範囲の唯一の定義は[文書スコープ]）。
  逆参照は保存しない。参照から導ける値であり、保存すると事実が二重になる

`load_confirmed_toc` は、[確定 ToC]のファイルと、所属する文書の[ToC]の文書ごとの情報・[DLID 索引]の記録から、
`CONFIRMED_TOC_FIELDS` の形の論理的な[確定 ToC]を組み立てて返す。逆参照は参照から導いて載せる。
`save_confirmed_toc` は、同じ形の[確定 ToC]を受け取り、キーごとに決まる値（所属と版）を[確定 ToC]のファイルへ、
文書ごとの[反映済みハッシュ]を[ToC]の文書ごとの情報へ書く。[DLID 索引]の記録は書かない（書くのは
`save_dlid_record` だけである）。途中で失敗したときは[確定 ToC]のファイルを置き換えない。

`save_toc_document` は、[反映済みハッシュ]を持たない情報（要約の 7 項目だけ）を受け取ったとき、保存済みの
[反映済みハッシュ]を保つ。保存が無ければ `None` にする。

## ファイル名への対応

文書 ID と ToC 識別キーは opaque な文字列として扱い、意味を推測しない。ファイル名には、UTF-8 の
バイト列のうち `[A-Za-z0-9_-]` 以外をすべて `%XX`（大文字 16 進）にした文字列を使う。`.` も符号化
するので、`.`・`..`・先頭ドットのファイル名は生じない。対応は単射で、符号化した名前から元の文字列に
戻せる。大文字小文字だけが異なる 2 つの文字列は、大文字小文字を区別しないファイルシステムで同じ
ファイルに当たる。これを黙って上書きしないよう、ファイル内に保存した ID・キーと要求した値の一致を
保存時と読取り時に確かめ、食い違えば失敗にする。符号化後が 200 バイトを超える ID・キーは受け付けない。

## 出力規則

UTF-8、オブジェクトのキーを並べ替え、インデント 2、末尾に改行 1 つ。内容が変わらないファイルは
書き換えない。集合として意味を持つ配列（[確定 ToC] の `documents`・`references`・
`reverse_references`・`sections`・`last_checks`、[DLID 索引]の `sections`・`references`）は、正規の JSON 文字列の
順に並べて保存し、読取りでも同じ順に並べて返すので、読取り時の順序は保存時の順序と異なりうる。`sections` の
順序は `position` で判断する。それ以外の配列（`summary`・`tasks`・`keywords`）の順序は内容なので保つ。

## 失敗

読取りの失敗は `StateStoreError` で、`kind` が次のいずれかである。「無い」を空の結果として返さない。

| kind         | 意味                                                                 |
| ------------ | -------------------------------------------------------------------- |
| `missing`    | ファイルが無い                                                       |
| `unreadable` | ファイルがあるが読めない（権限、ディレクトリである、入出力の失敗等） |
| `corrupt`    | 読めたが、UTF-8・JSON・スキーマ・ID の一致のどれかが壊れている       |
| `invalid`    | 呼び出しが不正（ID・キー・skill 名・保存する内容の誤り）             |
| `write`      | 書き込みまたは置き換えに失敗した（旧ファイルは残り、一時ファイルは残らない） |
"""

import json
import os
import re
import tempfile
from pathlib import Path

STATE_DIR_NAME = ".doc-link"
DOCUMENTS_DIR_NAME = "documents"
TOC_DIR_NAME = "toc"
TOC_DOCUMENTS_DIR_NAME = "documents"
SCOPES_DIR_NAME = "scopes"
FILE_SUFFIX = ".json"
TEMP_ROOT = (".temp", "doc-link")

MAX_ENCODED_NAME_BYTES = 200
_SAFE_BYTES = frozenset(
    b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-"
)
_SKILL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
_ENCODED_NAME = re.compile(r"(?:[A-Za-z0-9_-]|%[0-9A-F]{2})+")

KIND_MISSING = "missing"
KIND_UNREADABLE = "unreadable"
KIND_CORRUPT = "corrupt"
KIND_INVALID = "invalid"
KIND_WRITE = "write"


class StateStoreError(Exception):
    """管理状態の保存・読取りの失敗。`kind` が原因の区別、`path` が対象（無ければ `None`）。

    `reason` は、対象のパスを含まない理由の文である。例外の文（`str`）は、`reason` に `path` を 1 回だけ添える。
    `path` を別に示す呼び出し側は、`reason` を使う（例外の文を使うと、同じパスが 2 回出る）。
    """

    def __init__(self, kind: str, reason: str, path: Path | None = None):
        super().__init__(reason if path is None else f"{reason}: {path}")
        self.kind = kind
        self.reason = reason
        self.path = path


# --- ファイル名への対応 ---------------------------------------------------


def encode_name(value: str) -> str:
    """文書 ID・ToC 識別キーを、ファイル名に使える文字列へ可逆に符号化する。"""
    if not isinstance(value, str) or value == "":
        raise StateStoreError(
            KIND_INVALID, "ID・キーは空でない文字列でなければならない"
        )
    try:
        raw = value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise StateStoreError(
            KIND_INVALID, f"ID・キーを UTF-8 にできない: {exc}"
        ) from exc
    encoded = "".join(
        chr(byte) if byte in _SAFE_BYTES else f"%{byte:02X}" for byte in raw
    )
    if len(encoded.encode("ascii")) > MAX_ENCODED_NAME_BYTES:
        raise StateStoreError(
            KIND_INVALID,
            f"ID・キーが長すぎる（符号化後 {MAX_ENCODED_NAME_BYTES} バイトまで）",
        )
    return encoded


def decode_name(encoded: str) -> str:
    """`encode_name` の逆。符号化の形でない名前は `corrupt` として失敗する。"""
    if _ENCODED_NAME.fullmatch(encoded) is None:
        raise StateStoreError(KIND_CORRUPT, f"符号化の形でないファイル名: {encoded}")
    raw = bytearray()
    index = 0
    while index < len(encoded):
        if encoded[index] == "%":
            raw.append(int(encoded[index + 1 : index + 3], 16))
            index += 3
        else:
            raw.append(ord(encoded[index]))
            index += 1
    try:
        value = bytes(raw).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise StateStoreError(
            KIND_CORRUPT, f"UTF-8 でないファイル名: {encoded}"
        ) from exc
    if encode_name(value) != encoded:
        raise StateStoreError(KIND_CORRUPT, f"正規の符号化でないファイル名: {encoded}")
    return value


def dlid_record_path(project_root: Path, doc_link_id: str) -> Path:
    return (
        Path(project_root)
        / STATE_DIR_NAME
        / DOCUMENTS_DIR_NAME
        / (encode_name(doc_link_id) + FILE_SUFFIX)
    )


def toc_document_path(project_root: Path, doc_link_id: str) -> Path:
    return (
        Path(project_root)
        / STATE_DIR_NAME
        / TOC_DIR_NAME
        / TOC_DOCUMENTS_DIR_NAME
        / (encode_name(doc_link_id) + FILE_SUFFIX)
    )


def confirmed_toc_path(project_root: Path, toc_key: str) -> Path:
    return (
        Path(project_root)
        / STATE_DIR_NAME
        / TOC_DIR_NAME
        / (encode_name(toc_key) + FILE_SUFFIX)
    )


def document_scope_path(project_root: Path, key: str) -> Path:
    return (
        Path(project_root)
        / STATE_DIR_NAME
        / SCOPES_DIR_NAME
        / (encode_name(key) + FILE_SUFFIX)
    )


# --- スキーマ（DES-003 §2、REQ-003 §7.1〜7.3 にあるフィールドだけ） ---------


def _is_str(value) -> bool:
    return isinstance(value, str)


def _is_opt_str(value) -> bool:
    return value is None or isinstance(value, str)


def _is_str_list(value) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_version(value) -> bool:
    return _is_int(value) or isinstance(value, str)


def _is_object(value) -> bool:
    return isinstance(value, dict)


def _is_list(value) -> bool:
    return isinstance(value, list)


def _is_opt_object(value) -> bool:
    return value is None or isinstance(value, dict)


# 各フィールドを検査関数で表す。ここに無いフィールドは受け付けない。
_DLID_RECORD_FIELDS = {
    "doc_link_id": _is_str,
    "path": _is_str,
    "indexed_hash": _is_opt_str,
    "sections": _is_list,
    "references": _is_list,
    "last_check": _is_opt_object,
}
_TOC_DOCUMENT_FIELDS = {
    "doc_link_id": _is_str,
    "title": _is_str,
    "purpose": _is_str,
    "summary": _is_str_list,
    "tasks": _is_str_list,
    "keywords": _is_str_list,
    "content_hash": _is_str,
    "applied_hash": _is_opt_str,
}

_DOCUMENT_ENTRY_FIELDS = {"doc_link_id": _is_str, "applied_hash": _is_str}
_SECTION_FIELDS = {
    "doc_link_id": _is_str,
    "section_id": _is_str,
    "heading": _is_str,
    "position": _is_int,
    "content_hash": _is_str,
}
_REFERENCE_CHECK_FIELDS = {
    "scope": _is_str,
    "result": _is_str,
    "found_path": _is_opt_str,
}
_REFERENCE_FIELDS = {
    "source_doc_id": _is_str,
    "source_section_id": _is_opt_str,
    "position": _is_int,
    "target_doc_id": _is_str,
    "target_section_id": _is_opt_str,
    "recorded_path": _is_str,
    "kind": _is_str,
    "check": _is_object,
}
_REVERSE_REFERENCE_FIELDS = {
    "target_doc_id": _is_str,
    "target_section_id": _is_opt_str,
    "source_doc_id": _is_str,
    "source_section_id": _is_opt_str,
}
_LAST_CHECK_RESULTS = frozenset({"success", "failure", "unprocessed"})
_LAST_CHECK_FIELDS = {
    "doc_link_id": _is_str,
    "result": lambda value: isinstance(value, str) and value in _LAST_CHECK_RESULTS,
}

CONFIRMED_TOC_FIELDS = {
    "toc_key": _is_str,
    "version": _is_version,
    "documents": _is_list,
    "sections": _is_list,
    "references": _is_list,
    "reverse_references": _is_list,
    "last_checks": _is_list,
}

# 保存するファイルの形。文書ごとの値は[DLID 索引]の記録と[ToC]の文書ごとの情報が持つので、所属文書を名指す
# 項目は持たない。逆参照は参照から導けるので持たない。
_TOC_FILE_FIELDS = {
    "toc_key": _is_str,
    "version": _is_version,
    "documents": _is_str_list,
}
_RECORD_SECTION_FIELDS = {
    name: check for name, check in _SECTION_FIELDS.items() if name != "doc_link_id"
}
_RECORD_REFERENCE_FIELDS = {
    name: check for name, check in _REFERENCE_FIELDS.items() if name != "source_doc_id"
}
_RECORD_LAST_CHECK_FIELDS = {
    name: check for name, check in _LAST_CHECK_FIELDS.items() if name != "doc_link_id"
}


_SCOPE_FIELDS = {
    "key": _is_str,
    "paths": _is_str_list,
    "dirs": _is_str_list,
    "exclude": _is_str_list,
}


def _check_fields(value, fields: dict, label: str) -> None:
    if not isinstance(value, dict):
        raise StateStoreError(KIND_CORRUPT, f"{label} がオブジェクトでない")
    missing = sorted(set(fields) - set(value))
    extra = sorted(set(value) - set(fields))
    if missing or extra:
        raise StateStoreError(
            KIND_CORRUPT,
            f"{label} のフィールドが定義と合わない（不足: {missing}、定義外: {extra}）",
        )
    for name, check in fields.items():
        if not check(value[name]):
            raise StateStoreError(KIND_CORRUPT, f"{label} の {name} の型・値が不正")


def validate_dlid_record(record) -> None:
    """[DLID 索引]の記録が DES-003 §2 のフィールドを過不足なく持つことを確かめる。"""
    if isinstance(record, dict) and "applied_hash" in record:
        raise StateStoreError(
            KIND_CORRUPT,
            "旧配置の文書情報（要約と事実が 1 つのファイルにある）である。新配置へ移す移行が必要である。SKILL `doc-link:migrate` を使う。起動の前に、利用者に移行してよいかを確認する。確認が無ければ起動しない",
        )
    _check_fields(record, _DLID_RECORD_FIELDS, "DLID 索引の記録")
    for index, entry in enumerate(record["sections"]):
        _check_fields(
            entry, _RECORD_SECTION_FIELDS, f"DLID 索引の記録の sections[{index}]"
        )
    for index, entry in enumerate(record["references"]):
        _check_fields(
            entry,
            _RECORD_REFERENCE_FIELDS,
            f"DLID 索引の記録の references[{index}]",
        )
        _check_fields(
            entry["check"],
            _REFERENCE_CHECK_FIELDS,
            f"DLID 索引の記録の references[{index}].check",
        )
    if record["last_check"] is not None:
        _check_fields(
            record["last_check"],
            _RECORD_LAST_CHECK_FIELDS,
            "DLID 索引の記録の last_check",
        )


def validate_toc_document(info) -> None:
    """[ToC]の文書ごとの情報が DES-003 §2 のフィールドを過不足なく持つことを確かめる。"""
    _check_fields(info, _TOC_DOCUMENT_FIELDS, "ToC の文書ごとの情報")


def _validate_toc_file(toc) -> None:
    _check_fields(toc, _TOC_FILE_FIELDS, "確定 ToC")


def validate_confirmed_toc(toc) -> None:
    """[確定 ToC]が DES-003 §2 のフィールドを過不足なく持つことを確かめる。"""
    _check_fields(toc, CONFIRMED_TOC_FIELDS, "確定 ToC")
    for name, entry_fields in (
        ("documents", _DOCUMENT_ENTRY_FIELDS),
        ("sections", _SECTION_FIELDS),
        ("references", _REFERENCE_FIELDS),
        ("reverse_references", _REVERSE_REFERENCE_FIELDS),
        ("last_checks", _LAST_CHECK_FIELDS),
    ):
        for index, entry in enumerate(toc[name]):
            _check_fields(entry, entry_fields, f"確定 ToC の {name}[{index}]")
    for index, entry in enumerate(toc["references"]):
        _check_fields(
            entry["check"],
            _REFERENCE_CHECK_FIELDS,
            f"確定 ToC の references[{index}].check",
        )


# --- 決定論的なバイト列 -----------------------------------------------------


def _canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2)


def _sorted_set_list(items: list) -> list:
    return sorted(
        items, key=lambda item: json.dumps(item, ensure_ascii=False, sort_keys=True)
    )


def serialize(value) -> bytes:
    """同じ内容から常に同じバイト列を返す（UTF-8、キー整列、インデント 2、末尾改行）。"""
    try:
        return (_canonical(value) + "\n").encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise StateStoreError(KIND_INVALID, f"JSON にできない内容: {exc}") from exc


_TOC_SET_LISTS = (
    "documents",
    "sections",
    "references",
    "reverse_references",
    "last_checks",
)


def _normalize_toc(toc: dict) -> dict:
    normalized = dict(toc)
    for name in _TOC_SET_LISTS:
        normalized[name] = _sorted_set_list(toc[name])
    return normalized


def _normalize_record(record: dict) -> dict:
    normalized = dict(record)
    for name in ("sections", "references"):
        normalized[name] = _sorted_set_list(record[name])
    return normalized


def _reverse_key(entry: dict) -> tuple:
    return (
        entry["target_doc_id"],
        entry["target_section_id"],
        entry["source_doc_id"],
        entry["source_section_id"],
    )


def derive_reverse_references(references: list[dict]) -> list[dict]:
    """参照（参照元 → 参照先）から、逆参照（参照先 → 参照元）を導く。同じ組は 1 件にまとめる。"""
    keys = {_reverse_key(entry) for entry in references}
    return [
        {
            "target_doc_id": key[0],
            "target_section_id": key[1],
            "source_doc_id": key[2],
            "source_section_id": key[3],
        }
        for key in sorted(
            keys, key=lambda key: tuple("" if v is None else v for v in key)
        )
    ]


# --- 置き換えの機構 ----------------------------------------------------------


def _temp_dir(project_root: Path, skill: str) -> Path:
    if not isinstance(skill, str) or _SKILL_NAME.fullmatch(skill) is None:
        raise StateStoreError(KIND_INVALID, f"skill 名が不正: {skill!r}")
    return Path(project_root).joinpath(*TEMP_ROOT, skill)


def write_if_changed(project_root: Path, skill: str, target: Path, data: bytes) -> bool:
    """`data` を `target` へ原子的に置き換える。同じバイト列なら書き換えず `False` を返す。

    一時ファイルは `.temp/doc-link/<skill>/` に書いて `os.replace` で置き換える。失敗したときは
    旧ファイルを残し、一時ファイルを削除して `StateStoreError(write)` を送出する。
    """
    temp_dir = _temp_dir(project_root, skill)
    temp_path: Path | None = None
    try:
        try:
            if target.read_bytes() == data:
                return False
        except FileNotFoundError:
            pass
        temp_dir.mkdir(parents=True, exist_ok=True)
        target.parent.mkdir(parents=True, exist_ok=True)
        descriptor, name = tempfile.mkstemp(
            dir=temp_dir, prefix="state_", suffix=".tmp"
        )
        temp_path = Path(name)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_path, target)
        temp_path = None
    except OSError as exc:
        raise StateStoreError(
            KIND_WRITE, f"書き込み・置き換えに失敗した: {_cause(exc)}", target
        ) from exc
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return True


def _cause(exc: OSError) -> str:
    """OS の失敗の原因。対象のパスは例外の `path` が持つので、パスを含む `str(exc)` は使わない。"""
    return exc.strerror or str(exc)


def _read_json(path: Path):
    try:
        raw = path.read_bytes()
    except FileNotFoundError as exc:
        raise StateStoreError(KIND_MISSING, "ファイルが無い", path) from exc
    except OSError as exc:
        raise StateStoreError(
            KIND_UNREADABLE, f"ファイルを読めない: {_cause(exc)}", path
        ) from exc
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StateStoreError(
            KIND_CORRUPT, f"UTF-8 の JSON として読めない: {exc}", path
        ) from exc


def _load_validated(path: Path, validate, id_field: str, expected_id: str):
    value = _read_json(path)
    try:
        validate(value)
        if value[id_field] != expected_id:
            raise StateStoreError(
                KIND_CORRUPT,
                f"ファイル内の {id_field} が要求した値と違う: {value[id_field]!r}",
            )
    except StateStoreError as exc:
        if exc.path is not None:
            raise
        raise StateStoreError(exc.kind, exc.reason, path) from exc
    return value


def _check_existing_identity(path: Path, id_field: str, expected_id: str) -> None:
    """既存ファイルが別の ID・キーのものなら失敗にする（大文字小文字の衝突の検出）。"""
    try:
        existing = _read_json(path)
    except StateStoreError as exc:
        if exc.kind in (KIND_MISSING, KIND_CORRUPT):
            return  # 無い、または壊れている（置き換えで直る）
        raise
    if (
        isinstance(existing, dict)
        and id_field in existing
        and existing[id_field] != expected_id
    ):
        raise StateStoreError(
            KIND_INVALID,
            f"同じファイル名に別の {id_field} が保存されている: {existing[id_field]!r}",
            path,
        )


# --- 公開する操作 -------------------------------------------------------------


def save_dlid_record(project_root: Path, skill: str, record: dict) -> bool:
    """[DLID 索引]の記録を文書 ID ごとのファイルへ保存する。書き換えたとき `True`。"""
    try:
        validate_dlid_record(record)
    except StateStoreError as exc:
        raise StateStoreError(KIND_INVALID, exc.reason) from exc
    path = dlid_record_path(project_root, record["doc_link_id"])
    _check_existing_identity(path, "doc_link_id", record["doc_link_id"])
    return write_if_changed(
        project_root, skill, path, serialize(_normalize_record(record))
    )


def load_dlid_record(project_root: Path, doc_link_id: str) -> dict:
    """[DLID 索引]の記録を読む。無い・読めない・壊れているは `StateStoreError` で区別して失敗する。"""
    path = dlid_record_path(project_root, doc_link_id)
    value = _load_validated(path, validate_dlid_record, "doc_link_id", doc_link_id)
    return _normalize_record(value)


def load_all_dlid_records(project_root: Path) -> list[dict]:
    """保存済みの[DLID 索引]の記録をすべて、文書 ID の昇順で返す。1 つでも読めなければ失敗する。"""
    return [
        load_dlid_record(project_root, doc_link_id)
        for doc_link_id in list_dlid_ids(project_root)
    ]


def save_toc_document(project_root: Path, skill: str, info: dict) -> bool:
    """[ToC]の文書ごとの情報を文書 ID ごとのファイルへ保存する。書き換えたとき `True`。

    `applied_hash` を持たない `info`（要約の 7 項目だけ）は、保存済みの[反映済みハッシュ]を保って保存する。
    保存が無ければ `None` にする。
    """
    if isinstance(info, dict) and "applied_hash" not in info:
        doc_link_id = info.get("doc_link_id")
        recorded = None
        if isinstance(doc_link_id, str) and doc_link_id != "":
            try:
                recorded = _recorded_applied_hash(
                    toc_document_path(project_root, doc_link_id)
                )
            except StateStoreError as exc:
                if exc.kind not in (KIND_MISSING, KIND_CORRUPT):
                    raise
        info = {**info, "applied_hash": recorded}
    try:
        validate_toc_document(info)
    except StateStoreError as exc:
        raise StateStoreError(KIND_INVALID, exc.reason) from exc
    path = toc_document_path(project_root, info["doc_link_id"])
    _check_existing_identity(path, "doc_link_id", info["doc_link_id"])
    return write_if_changed(project_root, skill, path, serialize(info))


def _recorded_applied_hash(path: Path) -> str | None:
    existing = _read_json(path)
    validate_toc_document(existing)
    return existing["applied_hash"]


def load_toc_document(project_root: Path, doc_link_id: str) -> dict:
    """[ToC]の文書ごとの情報を読む。無い・読めない・壊れているは `StateStoreError` で区別して失敗する。"""
    path = toc_document_path(project_root, doc_link_id)
    return _load_validated(path, validate_toc_document, "doc_link_id", doc_link_id)


def _member_ids(toc: dict) -> list[str]:
    """[確定 ToC]の所属文書の文書 ID。文書ごとの値が所属文書のものでなければ `invalid` で失敗する。"""
    members = [entry["doc_link_id"] for entry in toc["documents"]]
    if len(set(members)) != len(members):
        raise StateStoreError(
            KIND_INVALID, "確定 ToC の documents の文書 ID が重複している"
        )
    known = set(members)
    for name, id_field in (
        ("sections", "doc_link_id"),
        ("references", "source_doc_id"),
        ("last_checks", "doc_link_id"),
    ):
        for entry in toc[name]:
            if entry[id_field] not in known:
                raise StateStoreError(
                    KIND_INVALID,
                    f"確定 ToC の {name} の文書が documents に無い: {entry[id_field]}",
                )
    checked = [entry["doc_link_id"] for entry in toc["last_checks"]]
    if len(set(checked)) != len(checked):
        raise StateStoreError(
            KIND_INVALID, "確定 ToC の last_checks の文書 ID が重複している"
        )
    return members


def save_confirmed_toc(project_root: Path, skill: str, toc: dict) -> bool:
    """[確定 ToC]を保存する。[ToC]の文書ごとの情報か[確定 ToC]のファイルを 1 つでも書き換えたとき `True`。

    キーごとに決まる値（所属・版）を[確定 ToC]のファイルへ、文書ごとの[反映済みハッシュ]を[ToC]の文書ごとの
    情報へ書く。節・参照・最終検査状態は[DLID 索引]の値であり、書かない（`save_dlid_record` が書く）。
    所属する文書の[ToC]の文書ごとの情報か[DLID 索引]の記録が無いときは、何も書かずに `invalid` で失敗する。
    """
    try:
        validate_confirmed_toc(toc)
    except StateStoreError as exc:
        raise StateStoreError(KIND_INVALID, exc.reason) from exc
    members = _member_ids(toc)
    path = confirmed_toc_path(project_root, toc["toc_key"])
    _check_existing_identity(path, "toc_key", toc["toc_key"])
    applied = {
        entry["doc_link_id"]: entry["applied_hash"] for entry in toc["documents"]
    }
    infos: list[dict] = []
    for doc_link_id in members:
        for label, load in (
            ("[ToC]の文書ごとの情報", load_toc_document),
            ("[DLID 索引]の記録", load_dlid_record),
        ):
            try:
                loaded = load(project_root, doc_link_id)
            except StateStoreError as exc:
                kind = KIND_INVALID if exc.kind == KIND_MISSING else exc.kind
                raise StateStoreError(
                    kind,
                    f"確定 ToC に入れる文書の{label}を読めない（{doc_link_id}）: {exc.reason}",
                    exc.path,
                ) from exc
            if load is load_toc_document:
                infos.append({**loaded, "applied_hash": applied[doc_link_id]})
    toc_file = {
        "toc_key": toc["toc_key"],
        "version": toc["version"],
        "documents": sorted(members),
    }
    written = False
    for info in infos:
        written |= write_if_changed(
            project_root,
            skill,
            toc_document_path(project_root, info["doc_link_id"]),
            serialize(info),
        )
    written |= write_if_changed(project_root, skill, path, serialize(toc_file))
    return written


def _assemble_toc(project_root: Path, toc_file: dict, records: dict) -> dict:
    """[確定 ToC]のファイルと、所属する文書の情報・記録から、論理的な[確定 ToC]を組み立てる。

    `records` にある文書は、保存済みの記録の代わりに、その値を使う。
    """

    def load_record(root, doc_link_id):
        if doc_link_id in records:
            return records[doc_link_id]
        return load_dlid_record(root, doc_link_id)

    toc = {
        "toc_key": toc_file["toc_key"],
        "version": toc_file["version"],
        "documents": [],
        "sections": [],
        "references": [],
        "reverse_references": [],
        "last_checks": [],
    }
    for doc_link_id in toc_file["documents"]:
        loaded = {}
        for label, name, load in (
            ("[ToC]の文書ごとの情報", "info", load_toc_document),
            ("[DLID 索引]の記録", "record", load_record),
        ):
            try:
                loaded[name] = load(project_root, doc_link_id)
            except StateStoreError as exc:
                # 所属する文書の情報・記録が無いことは、[確定 ToC]が無い（未構築）こととは違う。
                kind = KIND_CORRUPT if exc.kind == KIND_MISSING else exc.kind
                raise StateStoreError(
                    kind,
                    f"確定 ToC の文書の{label}を読めない（{doc_link_id}）: {exc.reason}",
                    exc.path,
                ) from exc
        info, record = loaded["info"], loaded["record"]
        if info["applied_hash"] is None:
            raise StateStoreError(
                KIND_CORRUPT,
                f"確定 ToC の文書の[ToC]の文書ごとの情報に、反映済みハッシュが無い（{doc_link_id}）",
                toc_document_path(project_root, doc_link_id),
            )
        toc["documents"].append(
            {"doc_link_id": doc_link_id, "applied_hash": info["applied_hash"]}
        )
        toc["sections"] += [
            {"doc_link_id": doc_link_id, **entry} for entry in record["sections"]
        ]
        toc["references"] += [
            {"source_doc_id": doc_link_id, **entry} for entry in record["references"]
        ]
        if record["last_check"] is not None:
            toc["last_checks"].append(
                {"doc_link_id": doc_link_id, **record["last_check"]}
            )
    toc["reverse_references"] = derive_reverse_references(toc["references"])
    return _normalize_toc(toc)


def load_toc_members(project_root: Path, toc_key: str) -> list[str]:
    """[確定 ToC]に所属する文書の文書 ID。[確定 ToC]のファイルだけを読む。"""
    path = confirmed_toc_path(project_root, toc_key)
    return list(
        _load_validated(path, _validate_toc_file, "toc_key", toc_key)["documents"]
    )


def load_confirmed_toc(
    project_root: Path, toc_key: str, records: dict[str, dict] | None = None
) -> dict:
    """[確定 ToC]を読む。初回構築前は `missing` で失敗する（空の ToC は返さない）。

    返すのは `CONFIRMED_TOC_FIELDS` の形で、文書ごとの値は所属する文書の[ToC]の文書ごとの情報と
    [DLID 索引]の記録から組み立てる。逆参照は参照から導く。`records`（文書 ID から記録への対応）を渡すと、その文書は、
    保存済みの記録の代わりに、渡した記録を使う（[DLID 索引]を新しくする前の値と比べるため。`toc_previous`）。
    """
    path = confirmed_toc_path(project_root, toc_key)
    toc_file = _load_validated(path, _validate_toc_file, "toc_key", toc_key)
    return _assemble_toc(project_root, toc_file, records or {})


def _list_ids(directory: Path) -> list[str]:
    try:
        names = sorted(entry.name for entry in directory.iterdir())
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise StateStoreError(
            KIND_UNREADABLE, f"ディレクトリを読めない: {_cause(exc)}", directory
        ) from exc
    # 管理状態は `.json` のファイルだけで構成する。それ以外の名前（`.DS_Store`、エディタの
    # 一時ファイルなど）は管理状態ではないので、読み飛ばす。
    return [
        decode_name(name[: -len(FILE_SUFFIX)])
        for name in names
        if name.endswith(FILE_SUFFIX)
    ]


def list_dlid_ids(project_root: Path) -> list[str]:
    """保存済みの[DLID 索引]の記録の文書 ID を、ファイル名から昇順で返す。保存が一つも無ければ空。

    ディレクトリごと無いことと、ファイルが一つも無いことは同じ「保存なし」であり、読めない
    ディレクトリは失敗にする。`.json` でない名前のファイルは管理状態ではないので数えない。
    """
    return _list_ids(Path(project_root) / STATE_DIR_NAME / DOCUMENTS_DIR_NAME)


def list_toc_document_ids(project_root: Path) -> list[str]:
    """保存済みの[ToC]の文書ごとの情報の文書 ID を、ファイル名から昇順で返す。保存が一つも無ければ空。"""
    return _list_ids(
        Path(project_root) / STATE_DIR_NAME / TOC_DIR_NAME / TOC_DOCUMENTS_DIR_NAME
    )


def list_toc_keys(project_root: Path) -> list[str]:
    """保存済みの[確定 ToC]の[ToC 識別キー]を、ファイル名から昇順で返す。"""
    return _list_ids(Path(project_root) / STATE_DIR_NAME / TOC_DIR_NAME)


# --- 文書スコープ（DES-003 §2、DES-005 §2.3） ---------------------------------


def validate_document_scope(scope) -> None:
    """[文書スコープ]の形（`key`・`paths`・`dirs`・`exclude`）を検査する。不正は `corrupt` で失敗する。"""
    _check_fields(scope, _SCOPE_FIELDS, "文書スコープ")
    if scope["key"] == "":
        raise StateStoreError(KIND_CORRUPT, "文書スコープの key が空である")


def _normalize_scope(scope: dict) -> dict:
    """集合として意味を持つ配列（`paths`・`dirs`・`exclude`）を、重複を除いて昇順に並べる。"""
    return {
        "key": scope["key"],
        "paths": sorted(set(scope["paths"])),
        "dirs": sorted(set(scope["dirs"])),
        "exclude": sorted(set(scope["exclude"])),
    }


def normalize_document_scope(scope: dict) -> dict:
    """保存・読取りが使う[文書スコープ]の正規形（`save_document_scope` が書く値、`load_document_scope` が返す値）を返す。"""
    return _normalize_scope(scope)


def save_document_scope(project_root: Path, skill: str, scope: dict) -> bool:
    """[文書スコープ]を[ToC 識別キー]ごとのファイルへ保存する。書き換えたとき `True`。

    同じ内容なら書き換えない。保存済みの同じキーの記録は、完全な desired state として置き換える。
    """
    try:
        validate_document_scope(scope)
    except StateStoreError as exc:
        raise StateStoreError(KIND_INVALID, exc.reason) from exc
    path = document_scope_path(project_root, scope["key"])
    _check_existing_identity(path, "key", scope["key"])
    return write_if_changed(
        project_root, skill, path, serialize(_normalize_scope(scope))
    )


def load_document_scope(project_root: Path, key: str) -> dict:
    """[文書スコープ]を読む。無い・読めない・壊れているは `StateStoreError` で区別して失敗する。"""
    path = document_scope_path(project_root, key)
    value = _load_validated(path, validate_document_scope, "key", key)
    return _normalize_scope(value)


def list_scope_keys(project_root: Path) -> list[str]:
    """記録された[文書スコープ]の[ToC 識別キー]を、ファイル名から昇順で返す。記録が無ければ空。"""
    return _list_ids(Path(project_root) / STATE_DIR_NAME / SCOPES_DIR_NAME)
