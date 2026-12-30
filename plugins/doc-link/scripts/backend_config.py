"""検索基盤の強制スイッチと DLID の発行形式の設定ファイル（`.doc-link/config.json`）を読み・書く共通モジュール。

DES-011 §2.1・§2.4、REQ-006 FR-020・FR-029・AC-048・AC-050（D-065・D-077）を実装する。入口 script ではない
ので、PEP 723 とロックは持たない。設定ファイルの書式を知るのは、このモジュールだけである。

- 読む（`load`）のは、基盤判定（`backend_select`）と、設定の入口（`config-backend`）と、DLID を発行する入口
  （`embed-dlid`。発行形式を得る）と、対象を確定する `target_spec`（`symlinks` を得る）だけである
- [DLID]の側（`embed-dlid`・`issue-dlid`・`target_spec`）は `load_dlid_settings` で読む。`backend` の値が定義外でも
  失敗しない。[DLID]の処理は[検索基盤]の設定に依存しない（REQ-002 FR-032）。`backend` を確かめるのは、[検索基盤]を
  判定する入口と、設定の入口だけである
- 書く（`save`）のは、設定の入口（`config-backend`）だけである。構築・検索・付与は、設定を書かない

## 設定ファイル

プロジェクトルート直下の `.doc-link/config.json`。JSON のオブジェクト 1 つで、キーは次の 3 つである。

- `backend`: `"auto"`（[doc-db]を先に試す）か `"toc"`（[doc-db]へ接続も起動もせず、[ToC]を使う）
- `dlid_format`: 新規に発行する DLID の形式。`markdown_reader.DLID_FORMATS` の名前（`"short"` か `"long"`）
- `symlinks`: シンボリックリンクの扱い。`"skip"`（対象にしない）か `"follow"`（たどる）。要件 REQ-002 §6.1.4

- ファイルが無い、またはキーが無いときは、`backend` は `auto`、`dlid_format` は `short`、`symlinks` は `skip` である
- 読めない（権限・ディレクトリである）、UTF-8 でない、JSON として解釈できない、オブジェクトでない、
  未知のキーがある、各キーの値が定義外のときは、`BackendConfigError` である。既定へ黙って戻さない
  （誤記のまま[doc-db]へ接続しないため）。原因（ファイルと箇所）を自然文の配列で持つ
- 管理状態（`.doc-link/documents/`・`.doc-link/toc/`）の走査は、この直下のファイルを読まない

## 書き込み

`save` は、指定された項目だけを変え、ほかのキーの値は保つ。書く前に必ず `load` で現在の設定を読むので、
受理できない設定ファイルは上書きせず、`BackendConfigError` を返す。指定した値が現在の値と同じとき（ファイルが
無い、またはキーが無くて既定と同じ値のときを含む）は、書き換えない。書き込みは、管理状態と同じ原子的な置き換え
（`state_store.write_if_changed`）で、一時ファイルは `.temp/doc-link/config-backend/` に置く。
"""

import json
from dataclasses import dataclass
from pathlib import Path

import state_store
from markdown_reader import DEFAULT_DLID_FORMAT, DLID_FORMATS

CONFIG_NAME = "config.json"
KEY_BACKEND = "backend"
KEY_DLID_FORMAT = "dlid_format"
KEY_SYMLINKS = "symlinks"

#: 書き込みの一時ファイルの置き場（`.temp/doc-link/<skill>/`）を決める SKILL の名前
WRITE_SKILL = "config-backend"

BACKEND_AUTO = "auto"
BACKEND_TOC = "toc"
BACKENDS = (BACKEND_AUTO, BACKEND_TOC)

SYMLINKS_SKIP = "skip"
SYMLINKS_FOLLOW = "follow"
SYMLINK_POLICIES = (SYMLINKS_SKIP, SYMLINKS_FOLLOW)
DEFAULT_SYMLINKS = SYMLINKS_SKIP

ALLOWED_KEYS = frozenset({KEY_BACKEND, KEY_DLID_FORMAT, KEY_SYMLINKS})


class BackendConfigError(Exception):
    """設定ファイルを受理できない。`errors` は自然文の配列。"""

    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


@dataclass(frozen=True)
class BackendConfig:
    """読んだ設定。`backend` は `auto` か `toc`。`dlid_format` は新規に発行する DLID の形式（`short` か `long`）。

    `present` は、設定ファイルがあったか。`keys` は、設定ファイルに書かれていたキー（未指定の項目は既定値）。
    """

    backend: str
    present: bool
    dlid_format: str = DEFAULT_DLID_FORMAT
    keys: frozenset[str] = frozenset()
    symlinks: str = DEFAULT_SYMLINKS


@dataclass(frozen=True)
class SaveResult:
    """書き込みの結果。`previous` は変更の前の `backend`、`backend` は書いた後の値。

    `previous_dlid_format`・`dlid_format` は、発行形式の変更の前と後。`changed` は、設定ファイルを書いたか。
    `present_before` は、書く前に設定ファイルがあったか。
    """

    previous: str
    backend: str
    changed: bool
    present_before: bool
    previous_dlid_format: str = DEFAULT_DLID_FORMAT
    dlid_format: str = DEFAULT_DLID_FORMAT
    previous_symlinks: str = DEFAULT_SYMLINKS
    symlinks: str = DEFAULT_SYMLINKS


def config_path(project_root: str | Path) -> Path:
    return Path(project_root) / state_store.STATE_DIR_NAME / CONFIG_NAME


def load(project_root: str | Path) -> BackendConfig:
    """設定を読む。ファイルが無い・キーが無いときは既定値。受理できないときは `BackendConfigError`。"""
    config = load_dlid_settings(project_root)
    if config.backend not in BACKENDS:
        raise BackendConfigError(
            [
                f"{state_store.STATE_DIR_NAME}/{CONFIG_NAME} の {KEY_BACKEND} は "
                f'"{BACKEND_AUTO}" か "{BACKEND_TOC}" でなければならない'
            ]
        )
    return config


def load_dlid_settings(project_root: str | Path) -> BackendConfig:
    """[DLID]の処理に要る設定（`dlid_format`・`symlinks`）を読む。

    `backend` の値は確かめず、書かれたまま返す（[検索基盤]の判定に使わない）。ほかは `load` と同じである。
    """
    path = config_path(project_root)
    shown = f"{state_store.STATE_DIR_NAME}/{CONFIG_NAME}"
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return BackendConfig(BACKEND_AUTO, False)
    except OSError as exc:
        raise BackendConfigError([f"{shown} を読めない: {exc}"]) from exc
    try:
        data = json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise BackendConfigError([f"{shown} が UTF-8 でない: {exc}"]) from exc
    except json.JSONDecodeError as exc:
        raise BackendConfigError(
            [
                f"{shown} が JSON として解釈できない（{exc.lineno} 行 {exc.colno} 列）: {exc.msg}"
            ]
        ) from exc
    if not isinstance(data, dict):
        raise BackendConfigError([f"{shown} は JSON のオブジェクトでなければならない"])
    unknown = sorted(set(data) - ALLOWED_KEYS)
    if unknown:
        raise BackendConfigError(
            [
                f"{shown} に定義に無いキーがある: {', '.join(unknown)}"
                f"（使えるキーは {', '.join(sorted(ALLOWED_KEYS))}）"
            ]
        )
    backend = data.get(KEY_BACKEND, BACKEND_AUTO)
    dlid_format = data.get(KEY_DLID_FORMAT, DEFAULT_DLID_FORMAT)
    if not isinstance(dlid_format, str) or dlid_format not in DLID_FORMATS:
        names = " か ".join(f'"{name}"' for name in DLID_FORMATS)
        raise BackendConfigError(
            [f"{shown} の {KEY_DLID_FORMAT} は {names} でなければならない"]
        )
    symlinks = data.get(KEY_SYMLINKS, DEFAULT_SYMLINKS)
    if not isinstance(symlinks, str) or symlinks not in SYMLINK_POLICIES:
        names = " か ".join(f'"{name}"' for name in SYMLINK_POLICIES)
        raise BackendConfigError(
            [f"{shown} の {KEY_SYMLINKS} は {names} でなければならない"]
        )
    return BackendConfig(backend, True, dlid_format, frozenset(data), symlinks)


def _newline_of(path: Path) -> str:
    """設定ファイルの最初の行の改行。ファイルが無い・改行が無いときは `\\n`。"""
    try:
        first = path.read_bytes().partition(b"\n")
    except FileNotFoundError:
        return "\n"
    return "\r\n" if first[1] and first[0].endswith(b"\r") else "\n"


def save(
    project_root: str | Path,
    backend: str | None = None,
    dlid_format: str | None = None,
    symlinks: str | None = None,
) -> SaveResult:
    """設定を書く。指定した項目だけを変え、ほかのキーと改行（LF か CRLF）は保つ。受理できない設定ファイルは上書きしない。

    指定した値が現在の値と同じなら、書き換えない。`backend` が `auto` か `toc` でない、`dlid_format` または
    `symlinks` が定義外、またはすべてが `None` のときは `ValueError`（何も書かない）。設定ファイルを受理できない、
    または書き込みに失敗したときは `BackendConfigError`（旧い設定ファイルは残る）。
    """
    if backend is None and dlid_format is None and symlinks is None:
        raise ValueError(
            "backend・dlid_format・symlinks の少なくとも 1 つを指定しなければならない"
        )
    if backend is not None and (
        not isinstance(backend, str) or backend not in BACKENDS
    ):
        raise ValueError(
            f'backend は "{BACKEND_AUTO}" か "{BACKEND_TOC}" でなければならない: {backend!r}'
        )
    if dlid_format is not None and (
        not isinstance(dlid_format, str) or dlid_format not in DLID_FORMATS
    ):
        raise ValueError(
            f"dlid_format は {' か '.join(DLID_FORMATS)} でなければならない: {dlid_format!r}"
        )
    if symlinks is not None and (
        not isinstance(symlinks, str) or symlinks not in SYMLINK_POLICIES
    ):
        raise ValueError(
            f"symlinks は {' か '.join(SYMLINK_POLICIES)} でなければならない: {symlinks!r}"
        )
    current = load(project_root)
    new_backend = current.backend if backend is None else backend
    new_format = current.dlid_format if dlid_format is None else dlid_format
    new_symlinks = current.symlinks if symlinks is None else symlinks
    if (
        new_backend == current.backend
        and new_format == current.dlid_format
        and new_symlinks == current.symlinks
    ):
        return SaveResult(
            current.backend,
            new_backend,
            False,
            current.present,
            current.dlid_format,
            new_format,
            current.symlinks,
            new_symlinks,
        )
    values: dict[str, str] = {}
    if KEY_BACKEND in current.keys or new_backend != current.backend:
        values[KEY_BACKEND] = new_backend
    if KEY_DLID_FORMAT in current.keys or new_format != current.dlid_format:
        values[KEY_DLID_FORMAT] = new_format
    if KEY_SYMLINKS in current.keys or new_symlinks != current.symlinks:
        values[KEY_SYMLINKS] = new_symlinks
    try:
        text = json.dumps(values, ensure_ascii=False, indent=2) + "\n"
        data = text.replace("\n", _newline_of(config_path(project_root))).encode(
            "utf-8"
        )
        state_store.write_if_changed(
            Path(project_root), WRITE_SKILL, config_path(project_root), data
        )
    except (OSError, state_store.StateStoreError) as exc:
        shown = f"{state_store.STATE_DIR_NAME}/{CONFIG_NAME}"
        raise BackendConfigError([f"{shown} を書き込めない: {exc}"]) from exc
    return SaveResult(
        current.backend,
        new_backend,
        True,
        current.present,
        current.dlid_format,
        new_format,
        current.symlinks,
        new_symlinks,
    )
