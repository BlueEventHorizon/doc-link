# /// script
# requires-python = ">=3.15"
# dependencies = [
#     "markdown-it-py>=4.2.0",
# ]
#
# [tool.uv]
# exclude-newer = "3 days"
# ///
"""既存のプロジェクトを、新しい版の保存の配置・書式へ移す（migrate の入口 script）。

移行は、プラグインに同梱する移行ステップ（共通 script の置き場の `migrations/`）として 1 つずつ置く。この script は、
行うステップを選び、実行する順に呼んで、結果を返す。何も書かない試行が既定で、`--apply` で適用する（要件 REQ-007、
設計 DES-012 §1）。

## 呼び出し方

`migrate.py [--project-root DIR] [--step 名前]... [--apply] [--trial-token T] <対象指定の引数>`

- `--project-root` の既定は現在のディレクトリである
- 必須のステップ（`state-layout`）は、`--step` を指定しなくても、要るときに行う
- 選ぶステップ（`dlid-comments`）は、`--step` で名前を指定したときだけ行う。対象指定（`--key` と、`--paths`・`--dirs`・
  `--exclude` など）が要る。対象指定の無い実行は、何も読み書きせずに拒否する
- `--apply` なし（試行）は何も書かない。`dlid-comments` の試行は、試行トークン（`trial_token`）を返す
- `--apply` あり（適用）は書く。`dlid-comments` の適用には、試行が返した `--trial-token` が要る。対象や移行の内容が
  試行の後に変わったときは、何も書かない

## 標準出力

終了コード 0 のとき結果の JSON、1 のときエラーの JSON（`errors` は自然文の配列）を返す。終了コード 2 は引数を受理できない。

- `mode`: `trial`（試行）か `apply`（適用）
- `steps`: 実行したステップごとに、`step`・`since`（導入した版）・`required`・`status` を持つ
  - `status`: `not_needed`（要らない）・`needed`（要る。試行）・`migrated` / `applied`（適用した）
  - `state-layout`: `counts`（`documents`・`tocs`・`scopes`）と `warnings`
  - `dlid-comments`: `trial_token`・`statistics`・`warnings`・`detail_path`（差分と未解決箇所の明細ファイル）
- ステップが失敗したときは、何も書かない。それより前に適用したステップがあれば、`errors` に示す

## 明細ファイル

`.temp/doc-link/migrate/detail-<ステップ名>.json`。同じステップの次の実行が置き換える。

- `unresolved`: 自動で修正できない箇所
- `diff`: 変更予定の文書ごとの差分
"""

import argparse
import os
import sys
from pathlib import Path

# 共通モジュールは、プラグイン直下の scripts/（このファイルの 3 つ上の scripts/）にある。
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import detail_file  # noqa: E402
import scope_registry  # noqa: E402
import script_args  # noqa: E402
import script_output  # noqa: E402
import state_store  # noqa: E402
import target_spec  # noqa: E402
from migrations import Options, registry  # noqa: E402
from migrations.state_layout import MigrationProblem  # noqa: E402

SKILL = "migrate"
APPLIED = ("migrated", "applied")


def build_parser() -> argparse.ArgumentParser:
    parser = script_args.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", default=os.getcwd())
    parser.add_argument(
        "--step",
        action="append",
        choices=registry.names(),
        help="行う選ぶステップの名前（必須のステップは常に行う）",
    )
    parser.add_argument("--apply", action="store_true", help="書き込んで移行する")
    parser.add_argument("--trial-token", default=None, help="適用する試行のトークン")
    target_spec.add_target_arguments(parser)
    return parser


def _check_arguments(args: argparse.Namespace, steps: list) -> list[str]:
    """行うステップと引数の組み合わせを検証する。何も読み書きする前に行う。"""
    errors = []
    needs_target = [step.NAME for step in steps if step.NEEDS_TARGET]
    targeted = not scope_registry.is_keyless(args)
    if needs_target and not targeted:
        errors.append(
            f"{', '.join(needs_target)} には対象指定が要る（`--key` と、`--paths`・`--dirs` など。"
            "プロジェクト全体は `--key <キー> --dirs .`）"
        )
    if targeted and not needs_target:
        errors.append(
            "対象指定を使うステップが選ばれていない。対象指定を渡すときは `--step` で名前を指定する"
        )
    if args.trial_token is not None and not needs_target:
        errors.append("--trial-token は、対象指定を使うステップの適用だけが使う")
    if args.apply and needs_target and not args.trial_token:
        errors.append(
            f"{', '.join(needs_target)} の適用には、試行が返した --trial-token が要る"
        )
    return errors


def execute(args: argparse.Namespace) -> int:
    root = Path(os.path.abspath(args.project_root))
    steps = registry.select(args.step)
    errors = _check_arguments(args, steps)
    if errors:
        return script_output.emit_error(errors)

    results, applied = [], []
    for step in steps:
        try:
            spec = (
                scope_registry.parse_writer_namespace(args, root)
                if step.NEEDS_TARGET
                else None
            )
            summary, detail = step.run(
                root, args.apply, Options(spec=spec, token=args.trial_token)
            )
            entry = {
                "step": step.NAME,
                "since": step.SINCE,
                "required": step.REQUIRED,
                **summary,
            }
            if detail is not None:
                entry[detail_file.DETAIL_PATH_FIELD] = detail_file.write_detail(
                    root, SKILL, step.NAME, detail
                )
        except target_spec.TargetSpecError as exc:
            failure = list(exc.errors)
        except (
            MigrationProblem,
            ValueError,
            OSError,
            state_store.StateStoreError,
        ) as exc:
            failure = [f"{step.NAME}: {exc}"]
        else:
            results.append(entry)
            if entry["status"] in APPLIED:
                applied.append(step.NAME)
            continue
        if applied:
            failure.append(f"次のステップは、すでに適用した: {', '.join(applied)}")
        return script_output.emit_error(failure)

    return script_output.emit_result(
        {"mode": "apply" if args.apply else "trial", "steps": results}
    )


def main(argv: list[str] | None = None) -> int:
    return execute(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
