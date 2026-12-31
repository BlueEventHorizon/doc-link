"""結果の全件（明細）を作業ファイルへ書く共通モジュール。

要件 D-059・D-061 を実装する。検査（`check-dlid`・`check-links`・`check-toc`・`check-impact`）、検索前検査
（`query-docs`）、構築（`index-docs`）、参照している箇所の照会（`find-referrers`）、節と直書きの照会（`list-sections`）、
満たす先の照会（`get-satisfies`）、節の内容の取り出し（`read-sections`）、対応の照会（`check-satisfies`）、文書への書き込み
（`update-links`・`update-satisfies`）の入口 script が使う。入口 script ではないので、PEP 723 とロックは持たない。

標準出力には、呼び出し元（[プロジェクト管理 AI]）の判断に要る項目と件数だけを返し、件数に比例して大きくなる明細
（検出事項、変更のある文書とセクション、変更影響候補など）は、ここで作業ファイルへ書く。文書を大量に移動・変更
したときも、標準出力の大きさが変わらないようにするためである。

## 置き場と名前

`.temp/doc-link/<SKILL の名前>/detail-<符号化した[ToC 識別キー]>.json`。SKILL と[ToC 識別キー]の組ごとに 1 つで、
同じ組の次の実行が置き換える。`list-sections`・`get-satisfies`・`read-sections`・`check-satisfies`・`update-satisfies` は、
呼び出しごとに別のファイル（`detail-<時刻>-<乱数>.json`。`emit_with_new_detail`）とし、次の実行で置き換えない
（要件 FR-034・REQ-009）。`update-satisfies` は、文書に書く前と後の 2 度、同じファイルに書く。`new_detail_path` で 1 度だけ決めた
パスを、`write_detail_to` に渡す（DES-019 §10.2）。符号化は `state_store.encode_name`、直列化は `state_store.serialize`
（同じ内容から同じバイト列）、置き換えは `state_store.write_if_changed`（一時ファイルへ書き終えてから 1 回）を使う。

## 仕様の解釈

- 明細が 0 件でも書く。呼び出し元が、パスの有無で分岐しなくて済むようにするためである
- [Index 対象文書]と管理状態（`.doc-link/`）へは書き込まない。書くのは上の作業ファイルだけである
- プロジェクトルートが既存のディレクトリでないときは、書かない（書けない場合として扱う）。存在しないルートの下に
  ディレクトリを作らないためである
- 書けないときは、既定値で代替せず、`state_store.StateStoreError` を呼び出し側へ伝える。`emit_with_detail` は、
  それをエラーの JSON（終了コード 1）にする。明細を捨てて件数だけを返すことはしない

## 結果ファイル

`query-docs` の検索結果と `resolve-dlid` の解決結果は、標準出力に全件を返したうえで、同じ内容をファイルにも書く
（`emit_with_result_file`。要件 AC-068・AC-069）。呼び出し元が、結果を書き写さずに自分の script へ渡すためである。
置き場と名前は、呼び出しごとに別の明細ファイルと同じである。書けないときも、結果は標準出力にあるので失敗にせず、
パスを `null` にして `warnings` に原因を加える。
"""

import os
import secrets
from datetime import UTC, datetime
from pathlib import Path

import script_output
import state_store

DETAIL_PREFIX = "detail-"
DETAIL_PATH_FIELD = "detail_path"
WARNINGS_FIELD = "warnings"


def detail_path(project_root: str | Path, skill: str, toc_key: str) -> Path:
    """明細ファイルのパス。SKILL と[ToC 識別キー]の組ごとに 1 つである。"""
    return Path(project_root).joinpath(
        *state_store.TEMP_ROOT,
        skill,
        f"{DETAIL_PREFIX}{state_store.encode_name(toc_key)}{state_store.FILE_SUFFIX}",
    )


def write_detail(
    project_root: str | Path, skill: str, toc_key: str, detail: dict
) -> str:
    """明細を作業ファイルへ書き、その絶対パスを返す。書けないときは `StateStoreError`。"""
    return write_detail_to(
        project_root, skill, detail_path(project_root, skill, toc_key), detail
    )


def new_detail_path(project_root: str | Path, skill: str) -> Path:
    """呼び出しごとに別の明細ファイルのパス。時刻と乱数で名前を作り、前の結果を置き換えない。"""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return Path(project_root).joinpath(
        *state_store.TEMP_ROOT,
        skill,
        f"{DETAIL_PREFIX}{stamp}-{secrets.token_hex(4)}{state_store.FILE_SUFFIX}",
    )


def write_detail_to(
    project_root: str | Path, skill: str, path: Path, detail: dict
) -> str:
    """明細を `path` へ書き、その絶対パスを返す。既にあれば置き換える。書けないときは `StateStoreError`。

    `path` は、`detail_path` か `new_detail_path` で得たものを渡す。
    """
    root = Path(project_root)
    if not root.is_dir():
        raise state_store.StateStoreError(
            state_store.KIND_MISSING,
            f"プロジェクトルートが既存のディレクトリでない: {root}",
            root,
        )
    state_store.write_if_changed(root, skill, path, state_store.serialize(detail))
    return os.path.abspath(path)


def emit_with_detail(
    project_root: str | Path, skill: str, toc_key: str, summary: dict, detail: dict
) -> int:
    """明細を書いてから、要約に明細ファイルのパスを足して標準出力へ返す。

    明細を書けないときは、要約を返さず、エラーの JSON と終了コード 1 を返す。
    """
    return _emit(
        project_root, skill, detail_path(project_root, skill, toc_key), summary, detail
    )


def emit_with_new_detail(
    project_root: str | Path, skill: str, summary: dict, detail: dict
) -> int:
    """`emit_with_detail` と同じだが、呼び出しごとに別の明細ファイルへ書く。"""
    return _emit(
        project_root, skill, new_detail_path(project_root, skill), summary, detail
    )


def emit_with_result_file(project_root: str | Path, skill: str, result: dict) -> int:
    """結果の全件を標準出力へ返し、同じ内容を呼び出しごとに別のファイルへ書く。

    ファイルの内容は、標準出力から `detail_path` を除いたものである。書けないときも結果を返す（終了コード 0）。
    そのときの `detail_path` は `None` で、`warnings` に原因を加える。
    """
    result = {**result, WARNINGS_FIELD: list(result.get(WARNINGS_FIELD, []))}
    path = None
    try:
        path = write_detail_to(
            project_root, skill, new_detail_path(project_root, skill), result
        )
    except state_store.StateStoreError as exc:
        result[WARNINGS_FIELD].append(f"結果ファイルを書けない: {exc}")
    return script_output.emit_result({**result, DETAIL_PATH_FIELD: path})


def _emit(
    project_root: str | Path, skill: str, target: Path, summary: dict, detail: dict
) -> int:
    try:
        path = write_detail_to(project_root, skill, target, detail)
    except state_store.StateStoreError as exc:
        return script_output.emit_error([f"明細ファイルを書けない: {exc}"])
    return script_output.emit_result({**summary, DETAIL_PATH_FIELD: path})
