# /// script
# requires-python = ">=3.15"
# dependencies = [
#     "markdown-it-py>=4.2.0",
# ]
#
# [tool.uv]
# exclude-newer = "3 days"
# ///
"""[DLID]を、どこにも書き込まずに発行して返す（issue-dlid の入口 script）。

要件 REQ-002 FR-030、設計 DES-005 §2.2 を実装する。[Index 対象文書]・管理状態（`.doc-link/`）・設定ファイルに
書き込まない。発行した値を記録しない。返した値を文書に書くのは呼び出し元である。

## 呼び出し方

`issue_dlid.py [--project-root DIR] [--count N]`。`--project-root` の既定は現在のディレクトリ、`--count` の既定は 1。
`--count` は 1 以上の整数である。

## 処理

- 発行する形式は、設定ファイルの `dlid_format`（`backend_config`）で決める
- 候補は、プロジェクトルート配下の全 Markdown（`--all` と同じ走査。固定の除外を適用する）の[DLID]と、同じ発行で
  採用した値と照合し、一致しない値だけを採用する（D-076。照合は `dlid.UniqueIssuer`）。[確定 ToC]と管理状態は
  読まない
- 照合のためにだけ読む文書が読めないとき、走査でディレクトリを読めなかったときは、止めずに `warnings` に載せる

## 標準出力

終了コード 0 のとき結果の JSON、1 のときエラーの JSON（`errors` は自然文の配列）を返す。

- `dlids`: 発行した[DLID]の配列（採用した順。要素は互いに異なる）
- `dlid_format`: 発行した形式（`short`・`long`）
- `warnings`: 照合できなかった文書・ディレクトリと原因（自然文の配列。無ければ空）

## 終了コード

| code | 意味                                                                                         |
| ---- | -------------------------------------------------------------------------------------------- |
| 0    | 求められた個数を発行した                                                                     |
| 1    | 区別のないエラー（設定ファイルを受理できない、引き直しが上限を超えた。1 つも返さない）       |
| 2    | 引数を受理できない（`argparse`。1 以上の整数でない `--count` を含む）                        |
"""

import argparse
import os
import sys
from functools import partial
from pathlib import Path

# 共通モジュールは、プラグイン直下の scripts/（このファイルの 3 つ上の scripts/）にある。
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import backend_config  # noqa: E402
import script_output  # noqa: E402
import target_spec  # noqa: E402
from dlid import IssuanceExhausted, UniqueIssuer, issue_dlid  # noqa: E402


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"1 以上の整数でない: {value!r}") from None
    if number < 1:
        raise argparse.ArgumentTypeError(f"1 以上の整数でない: {value!r}")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", default=os.getcwd())
    parser.add_argument("--count", type=_positive_int, default=1)
    return parser


def issue(root: Path, count: int, dlid_format: str) -> dict:
    """`count` 個の[DLID]を発行する。上限まで衝突したときは `IssuanceExhausted` を送出する。"""
    scan = target_spec.expand(target_spec.TargetSpec(target_spec.MODE_ALL), root)
    unreadable = [
        problem.path
        for problem in scan.problems
        if problem.reason == target_spec.PROBLEM_UNREADABLE
    ]
    issuer = UniqueIssuer(
        root,
        partial(issue_dlid, dlid_format),
        reserved_files=scan.files,
        unreadable_dirs=unreadable,
    )
    dlids = [issuer() for _ in range(count)]
    return {
        "dlids": dlids,
        "dlid_format": dlid_format,
        "warnings": list(issuer.warnings),
    }


def execute(args: argparse.Namespace) -> int:
    root = Path(os.path.abspath(args.project_root))
    try:
        config = backend_config.load(root)
    except backend_config.BackendConfigError as exc:
        return script_output.emit_error(exc.errors)
    try:
        result = issue(root, args.count, config.dlid_format)
    except IssuanceExhausted as exc:
        return script_output.emit_error([str(exc)])
    return script_output.emit_result(result)


def main(argv: list[str] | None = None) -> int:
    return execute(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
