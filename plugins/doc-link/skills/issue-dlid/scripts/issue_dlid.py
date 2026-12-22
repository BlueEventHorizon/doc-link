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

要件 REQ-002 FR-030・§6.1.9、設計 DES-005 §2.2・§2.3 を実装する。[Index 対象文書]・管理状態（`.doc-link/`）・設定ファイルに
書き込まない。発行した値を記録しない。返した値を文書に書くのは呼び出し元である。

## 呼び出し方

`issue_dlid.py [--project-root DIR] [--count N] [--key K] [<対象指定の引数>]`。`--project-root` の既定は現在の
ディレクトリ、`--count` の既定は 1。`--count` は 1 以上の整数である。対象指定の引数（`--paths`・`--dirs`・`--exclude`
など。規則は `target_spec`）は、DLID 付与操作と同じで、任意である。廃止した `--all` は、何も読まずに拒否する
（終了コード 1）。

- 対象指定を渡したとき: 読む範囲は、その対象と、記録されたすべての[文書スコープ]の文書である
- `--key` だけを渡したとき: 読む範囲は、そのキーの[文書スコープ]の文書だけである
- どちらも渡さないとき: 読む範囲は、記録されたすべての[文書スコープ]の文書である
- 記録された[文書スコープ]が使えない（1 つも無い。指定したキーの記録が無い）ときは、何も返さずに失敗し、記録の方法を案内する
  （対象指定を渡したときを除く）。記録が読めない・壊れているときも、何も返さずに失敗する

## 処理

- 発行する形式は、設定ファイルの `dlid_format`（`backend_config`）で決める
- 候補は、読む範囲の文書（除外を引いたもの）の[DLID]と、同じ発行で採用した値と照合し、一致しない値だけを採用する
  （D-076。照合は `dlid.UniqueIssuer`）。読む範囲を確定する `scope_registry` が読む管理状態は[文書スコープ]だけで、
  [確定 ToC]などは読まない。読む範囲の外の文書は読まない
- 対象文書が読めないとき（UTF-8 でない・権限がない）は、止めずに、読めた文書だけで照合し、`warnings` に載せる。
  読む範囲の文書が読めないとき、展開で読めなかったディレクトリも同じである

## 標準出力

終了コード 0 のとき結果の JSON、1 のときエラーの JSON（`errors` は自然文の配列）を返す。

- `dlids`: 発行した[DLID]の配列（採用した順。要素は互いに異なる）
- `dlid_format`: 発行した形式（`short`・`long`）
- `problems`: 指定どおりに処理できなかった対象（`path`・`reason`。無ければ空）
- `warnings`: 照合できなかった文書・ディレクトリと原因（自然文の配列。無ければ空）

## 終了コード

| code | 意味                                                                                         |
| ---- | -------------------------------------------------------------------------------------------- |
| 0    | 求められた個数を発行した                                                                     |
| 1    | 区別のないエラー（対象指定の拒否、設定ファイルを受理できない、文書スコープが無い・読めない、引き直しが上限を超えた。1 つも返さない） |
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
import scope_registry  # noqa: E402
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


def _read_targets(
    root: Path, files: list[str]
) -> tuple[list[tuple[str, str]], list[str]]:
    """対象文書を読む。読めない文書は照合から外し、警告にする（対象の外は読まない）。"""
    texts: list[tuple[str, str]] = []
    warnings: list[str] = []
    for path in files:
        try:
            texts.append((path, (root / path).read_bytes().decode("utf-8")))
        except UnicodeDecodeError as exc:
            warnings.append(f"{path}: UTF-8 として読めないので照合から外した: {exc}")
        except OSError as exc:
            warnings.append(f"{path}: 読めないので照合から外した: {exc}")
    return texts, warnings


def issue(
    root: Path,
    count: int,
    dlid_format: str,
    spec: target_spec.TargetSpec | None,
    key: str | None = None,
) -> dict:
    """`count` 個の[DLID]を発行する。上限まで衝突したときは `IssuanceExhausted` を送出する。

    `spec` があれば、読む範囲はその対象と記録されたすべての[文書スコープ]。無ければ、`key` のとき
    そのキーの[文書スコープ]、`key` も無ければ記録されたすべての[文書スコープ]。後者は、使える記録が無いとき
    `scope_registry.ScopeRegistryError` を送出する。
    """
    texts: list[tuple[str, str]] = []
    warnings: list[str] = []
    problems: list[dict] = []
    if spec is not None:
        expansion = target_spec.expand(spec, root)
        texts, warnings = _read_targets(root, expansion.files)
        warnings += [
            f"{problem.path}: ディレクトリを読めないので、配下の文書を照合から外した"
            for problem in expansion.problems
            if problem.reason == target_spec.PROBLEM_UNREADABLE
        ]
        warnings = [*expansion.warnings, *warnings]
        problems = [problem.to_dict() for problem in expansion.problems]
        read_scope = scope_registry.resolve(root, expansion.files)
    else:
        read_scope = scope_registry.resolve(root, (), key=key, require_scope=True)
    issuer = UniqueIssuer(
        root, partial(issue_dlid, dlid_format), texts, read_scope.outside
    )
    dlids = [issuer() for _ in range(count)]
    return {
        "dlids": dlids,
        "dlid_format": dlid_format,
        "problems": problems,
        "warnings": [*warnings, *read_scope.warnings, *issuer.warnings],
    }


def execute(args: argparse.Namespace) -> int:
    root = Path(os.path.abspath(args.project_root))
    try:
        spec = (
            target_spec.parse_namespace(args, root)
            if target_spec.has_target_arguments(args)
            else None
        )
        config = backend_config.load(root)
    except (target_spec.TargetSpecError, backend_config.BackendConfigError) as exc:
        return script_output.emit_error(exc.errors)
    try:
        result = issue(root, args.count, config.dlid_format, spec, args.key)
    except scope_registry.ScopeRegistryError as exc:
        return script_output.emit_error(exc.errors)
    except IssuanceExhausted as exc:
        return script_output.emit_error([str(exc)])
    return script_output.emit_result(result)


def main(argv: list[str] | None = None) -> int:
    return execute(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
