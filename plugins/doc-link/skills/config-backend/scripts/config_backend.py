# /// script
# requires-python = ">=3.15"
# dependencies = [
#     "markdown-it-py>=4.2.0",
# ]
#
# [tool.uv]
# exclude-newer = "3 days"
# ///
"""[強制スイッチ]・DLID の発行形式・シンボリックリンクの扱いの設定（`.doc-link/config.json`）を、書式を知らずに読み・書く（config-backend の入口 script）。

`--backend`・`--dlid-format`・`--symlinks` のどれも無いときは、現行設定の表示だけを行い、何も書かない。`--backend auto|toc`、
`--dlid-format short|long`、`--symlinks skip|follow`（複数でもよい）があるときは、設定を書く。指定しなかった項目は、変えない。
設定ファイルの書式は、共通モジュール `backend_config` だけが知る。この script は、書式を知らない。

書くのは設定ファイル（`.doc-link/config.json`）だけである。[Index 対象文書]と管理状態（`.doc-link/documents/`・
`.doc-link/toc/`）には、何も書き込まない。設定を変えてよいかの確認は、この script を呼ぶ側が行う。この script は、
渡された値を書き込みの指示として扱い、利用者に確認しない。

## 呼び出し方

`config_backend.py [--project-root DIR] [--backend auto|toc] [--dlid-format short|long] [--symlinks skip|follow]`。
`--project-root` の既定は現在のディレクトリである。`--backend` の値が `auto` と `toc` 以外、`--dlid-format` の値が
`short` と `long` 以外、`--symlinks` の値が `skip` と `follow` 以外のときは、`argparse` が拒否し（終了コード 2）、
設定ファイルを書かない。

## 標準出力

終了コード 0 のとき結果の JSON、1 のときエラーの JSON（`errors` は自然文の配列）を返す。

- `operation`: `show`（現行設定の表示。書き込みの指定が無い）か `set`（設定の書き込み。どれかがある）
- `backend`: 処理のあとの値（`auto` か `toc`）。設定ファイルが無いとき、またはキーが無いときは `auto`
- `dlid_format`: 処理のあとの、新規に発行する DLID の形式（`short` か `long`）。設定ファイルが無いとき、または
  キーが無いときは `short`
- `symlinks`: 処理のあとの、シンボリックリンクの扱い（`skip` か `follow`）。設定ファイルが無いとき、またはキーが
  無いときは `skip`
- `present`: 処理のあとに、設定ファイルがあるか
- `changed`: 設定ファイルを書いたか。`show` では常に偽。`set` で、指定した値が現在の値と同じなら、書き換えず、偽
- `previous`: `backend` を書き換えたときだけ、変更の前の値。書き換えていないときは `null`
- `previous_dlid_format`: `dlid_format` を書き換えたときだけ、変更の前の値。書き換えていないときは `null`
- `previous_symlinks`: `symlinks` を書き換えたときだけ、変更の前の値。書き換えていないときは `null`
- `config_path`: 設定ファイルの置き場（絶対パス）
- `notice`: 書いたときだけ、利用者へ伝える通知の文。書いていないときは `null`

## 仕様の解釈

- 設定ファイルを受理できない（読めない・UTF-8 でない・JSON として解釈できない・オブジェクトでない・定義に無いキーがある・
  値が定義外）ときは、`show` でも `set` でも、原因（ファイルと箇所）を `errors` に入れて 1 を返す。`set` は、
  受理できない設定ファイルを上書きしない。利用者が内容を確かめて直すか、削除する
- 設定ファイルへの書き込みに失敗したときも 1 を返す。旧い設定ファイルは残る

## 終了コード

| code | 意味                                                                                           |
| ---- | ---------------------------------------------------------------------------------------------- |
| 0    | 現行設定の表示、設定の書き込み、現在の値と同じなので書き換えない、のいずれかが完了した         |
| 1    | 区別のないエラー（設定ファイルを受理できない、設定ファイルへの書き込みに失敗した）             |
| 2    | 引数を受理できない（`argparse`。定義外の `--backend` の値を含む）                              |
"""

import argparse
import os
import sys
from pathlib import Path

# 共通モジュールは、プラグイン直下の scripts/（このファイルの 3 つ上の scripts/）にある。
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import backend_config  # noqa: E402
import script_args  # noqa: E402
import script_output  # noqa: E402

OPERATION_SHOW = "show"
OPERATION_SET = "set"


def build_parser() -> argparse.ArgumentParser:
    parser = script_args.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", default=os.getcwd())
    parser.add_argument("--backend", choices=backend_config.BACKENDS, default=None)
    parser.add_argument(
        "--dlid-format", choices=tuple(backend_config.DLID_FORMATS), default=None
    )
    parser.add_argument(
        "--symlinks", choices=backend_config.SYMLINK_POLICIES, default=None
    )
    return parser


def written_notice(saved: backend_config.SaveResult) -> str:
    changes = []
    if saved.backend != saved.previous:
        changes.append(
            f"強制スイッチの設定（`backend`）を、`{saved.previous}` から `{saved.backend}` に"
        )
    if saved.dlid_format != saved.previous_dlid_format:
        changes.append(
            f"新規に発行する DLID の形式（`dlid_format`）を、`{saved.previous_dlid_format}` から "
            f"`{saved.dlid_format}` に"
        )
    if saved.symlinks != saved.previous_symlinks:
        changes.append(
            f"シンボリックリンクの扱い（`symlinks`）を、`{saved.previous_symlinks}` から "
            f"`{saved.symlinks}` に"
        )
    return (
        "設定ファイル（`.doc-link/config.json`）の"
        + "、".join(changes)
        + "書き換えた。この設定は、そのプロジェクトを使うすべての利用者に作用しうる。"
        "設定ファイルは、git で追跡されうる"
    )


def execute(args: argparse.Namespace) -> int:
    root = Path(os.path.abspath(args.project_root))
    path = str(backend_config.config_path(root))
    try:
        if args.backend is None and args.dlid_format is None and args.symlinks is None:
            config = backend_config.load(root)
            result = {
                "operation": OPERATION_SHOW,
                "backend": config.backend,
                "dlid_format": config.dlid_format,
                "symlinks": config.symlinks,
                "present": config.present,
                "changed": False,
                "previous": None,
                "previous_dlid_format": None,
                "previous_symlinks": None,
                "config_path": path,
                "notice": None,
            }
        else:
            saved = backend_config.save(
                root, args.backend, args.dlid_format, args.symlinks
            )
            result = {
                "operation": OPERATION_SET,
                "backend": saved.backend,
                "dlid_format": saved.dlid_format,
                "symlinks": saved.symlinks,
                "present": saved.present_before or saved.changed,
                "changed": saved.changed,
                "previous": saved.previous if saved.backend != saved.previous else None,
                "previous_dlid_format": (
                    saved.previous_dlid_format
                    if saved.dlid_format != saved.previous_dlid_format
                    else None
                ),
                "previous_symlinks": (
                    saved.previous_symlinks
                    if saved.symlinks != saved.previous_symlinks
                    else None
                ),
                "config_path": path,
                "notice": written_notice(saved) if saved.changed else None,
            }
    except backend_config.BackendConfigError as exc:
        return script_output.emit_error(exc.errors)
    return script_output.emit_result(result)


def main(argv: list[str] | None = None) -> int:
    return execute(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
