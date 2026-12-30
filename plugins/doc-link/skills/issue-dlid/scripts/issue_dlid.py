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

要件 REQ-002 FR-030・REQ-008「DLID の発行」、設計 DES-018 §4.1 を実装する。[Index 対象文書]・管理状態（`.doc-link/`）・
設定ファイルに書き込まない。発行した値を記録しない。返した値を文書に書くのは呼び出し元である。

## 呼び出し方

`issue_dlid.py [--project-root DIR] [--count N] [--key K] [<対象指定の引数>]`。`--project-root` の既定は現在の
ディレクトリ、`--count` の既定は 1。`--count` は 1 以上の整数である。

`--key` と対象指定の引数（`--paths`・`--dirs`・`--exclude` など。規則は `target_spec`）は、要らない。渡している呼び出し元を
失敗させないために受け取るが、結果に影響しない。対象を展開せず、[文書スコープ]の記録も読まない。書式の誤り（`--key` の無い
対象指定、`--key all` など）と、廃止した `--all` は、文書を読まずに拒否する（終了コード 1）。

## 処理

- 発行する形式は、設定ファイルの `dlid_format`（`backend_config`）で決める
- 候補は、プロジェクトルートの下の Markdown（`markdown_files`）の[DLID]と、同じ発行で採用した値と照合し、一致しない値だけを
  採用する（照合は `dlid.UniqueIssuer`）。どの[文書スコープ]にも無い文書と、`--exclude` に当たる文書も照合する。管理状態は
  読まない
- 読めない文書（UTF-8 でない・権限がない）とディレクトリは、照合から外して `warnings` に載せ、発行を続ける

## 標準出力

終了コード 0 のとき結果の JSON、1 のときエラーの JSON（`errors` は自然文の配列）を返す。

- `dlids`: 発行した[DLID]の配列（採用した順。要素は互いに異なる）
- `dlid_format`: 発行した形式（`short`・`long`）
- `warnings`: 照合できなかった文書・ディレクトリと原因（自然文の配列。無ければ空）

## 終了コード

| code | 意味                                                                                         |
| ---- | -------------------------------------------------------------------------------------------- |
| 0    | 求められた個数を発行した                                                                     |
| 1    | 区別のないエラー（引数の書式の拒否、設定ファイルを受理できない、引き直しが上限を超えた。1 つも返さない） |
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
import script_args  # noqa: E402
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
    parser = script_args.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", default=os.getcwd())
    parser.add_argument("--count", type=_positive_int, default=1)
    target_spec.add_target_arguments(parser)
    return parser


def _reject_malformed_arguments(args: argparse.Namespace, root: Path) -> None:
    """`--key` と対象指定の書式を確かめる。受理した値は、結果に影響しないので使わない。"""
    if target_spec.has_target_arguments(args):
        target_spec.parse_namespace(args, root)
        return
    errors = target_spec.key_errors(args.key)
    if errors:
        raise target_spec.TargetSpecError(errors)


def issue(root: Path, count: int, dlid_format: str, follow_outside: bool) -> dict:
    """`count` 個の[DLID]を発行する。上限まで衝突したときは `IssuanceExhausted` を送出する。"""
    issuer = UniqueIssuer(root, partial(issue_dlid, dlid_format), follow_outside)
    dlids = [issuer() for _ in range(count)]
    return {
        "dlids": dlids,
        "dlid_format": dlid_format,
        "warnings": list(issuer.warnings),
    }


def execute(args: argparse.Namespace) -> int:
    root = Path(os.path.abspath(args.project_root))
    try:
        _reject_malformed_arguments(args, root)
        follow_outside = target_spec.load_follow_symlinks(root)
        config = backend_config.load_dlid_settings(root)
        result = issue(root, args.count, config.dlid_format, follow_outside)
    except (target_spec.TargetSpecError, backend_config.BackendConfigError) as exc:
        return script_output.emit_error(exc.errors)
    except IssuanceExhausted as exc:
        return script_output.emit_error([str(exc)])
    return script_output.emit_result(result)


def main(argv: list[str] | None = None) -> int:
    return execute(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
