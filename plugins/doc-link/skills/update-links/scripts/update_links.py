# /// script
# requires-python = ">=3.15"
# dependencies = [
#     "markdown-it-py>=4.2.0",
# ]
#
# [tool.uv]
# exclude-newer = "3 days"
# ///
"""対象文書のリンク定義の title・パス・フラグメントを、値が 1 つに決まるものだけ書き直す（update-links の入口 script）。

DES-016 §3・§7 を実装する。書くのは、[Index 対象リスト]の文書のリンク定義と、結果の明細の作業ファイル
（`.temp/doc-link/update-links/`）だけである。管理状態（`.doc-link/`）は読むだけで、[文書スコープ]も記録しない。

照合は `link_check`、書く値の判定は `link_rewrite_plan`、書き込みと検証は `link_writer`、明細は `detail_file` が行う。
このファイルは、引数・対象の確定・呼び出しの順・結果の組み立てだけを持つ。

## 呼び出し方

`update_links.py [--project-root DIR] --key KEY [対象指定の引数]`。`--project-root` はプロジェクトルート（既定は現在の
ディレクトリ）で、対象指定のパスはここからの相対パスである。

- `--key` だけを渡すと、記録された[文書スコープ]を使う。記録が無ければ拒否する
- 記録のあるキーに、記録と違う対象の指定を渡すと拒否する。記録の無いキーに渡すと、その指定を使う
- `--key` の無い実行と、記録を読めないキーの実行は拒否する

## 標準出力と明細ファイル

標準出力は件数までで、全件は明細ファイルへ書く。

標準出力

- `summary`: `rewritten`（書いたリンク定義）・`rewritten_documents`・`written_values`（`title`・`path`・`fragment` ごと）・
  `returned`・`returned_by_reason` と、明細ファイルのほかの各項目の件数
- `scope`: 対象指定 `target`、参照先を探すために読んだ文書の数 `searched_documents`、起動の時点 `checked_at`
- `problems`・`warnings`: 対象指定の展開が報告したものと、照合の警告
- `guidance`: 返した参照の扱いと、索引の更新の案内
- `detail_path`: 明細ファイルの絶対パス（終了コード 4・5 では返さない）
- `errors`: 終了コードが 0 でないときの原因（終了コード 5 では、これだけを返す）

明細ファイル（`detail-<符号化した[ToC 識別キー]>.json`。同じ[ToC 識別キー]の次の実行が置き換える）

- `state`: 文書に書く前は `in_progress`、書き終えた後は `completed`。止まった実行を見分けるためである
- `target`・`checked_at`: 標準出力の `scope` と同じ
- `rewritten`: 書いたリンク定義（`source_path`・`source_doc_id`・`line`・`label`・`target_before`・`target_after`・
  `resolved_path`（直した後）・`dlid`・`title`（書かなければ `null`））
- `returned`: 書かずに返す参照。項目は `link_rewrite_plan` が定める
- `failed_documents`: 読めない・書けない・検証を通らない文書（`path`・`location`・`reason`・`reverted`（書いていなければ
  `null`））
- `unverified_links`・`duplicate_definitions`・`unsearched_documents`・`unreadable_scopes`: 照合の結果の同じ名前の項目

## 終了コード

| code | 意味                                                                                                                                         |
| ---- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| 0    | 完了した（書かずに返した参照の有無に関わらない）                                                                                             |
| 1    | 区別のないエラー。文書を書いたかどうかは分からない                                                                                           |
| 2    | 引数を受理できない（`argparse`）                                                                                                             |
| 3    | 読めない・書き込めない・検証を通らない文書、参照先を読めない参照、または対象の指定の展開で読めないディレクトリがある。ほかは書いた           |
| 4    | 書いた後に、明細ファイルを書けない（3 にも当たるときを含む）                                                                                 |
| 5    | 何も書かずに失敗した（対象の拒否、対象に使う文書スコープの記録・設定を読めない、文書に書く前に明細ファイルを書けない）                       |
"""

import argparse
import os
import sys
from collections import Counter
from dataclasses import asdict, replace
from pathlib import Path

# 共通モジュールは、プラグイン直下の scripts/（このファイルの 3 つ上の scripts/）にある。
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import detail_file  # noqa: E402
import link_check  # noqa: E402
import link_rewrite_plan  # noqa: E402
import link_writer  # noqa: E402
import scope_registry  # noqa: E402
import script_args  # noqa: E402
import script_output  # noqa: E402
import state_store  # noqa: E402
import target_spec  # noqa: E402
from clock import utc_now  # noqa: E402

SKILL = link_writer.SKILL_NAME

EXIT_INCOMPLETE = 3
EXIT_DETAIL_NOT_WRITTEN = 4
EXIT_NOTHING_WRITTEN = 5

STATE_IN_PROGRESS = "in_progress"
STATE_COMPLETED = "completed"

_GUIDANCE_INDEX = (
    "リンク定義を書き直したので、索引の更新が要る。返された参照の扱いを決めた後に、`index-dlid`（ToC を使うときは"
    " `index-docs`）で構築・更新する"
)


def build_parser() -> argparse.ArgumentParser:
    parser = script_args.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", default=os.getcwd())
    target_spec.add_target_arguments(parser)
    return parser


def _emit(payload: dict, code: int) -> int:
    """結果の JSON を書く。`emit_result` は 0 を返すので、その返り値は使わない。"""
    script_output.emit_result(payload)
    return code


def _rewritten_item(written: link_writer.Written) -> dict:
    rewrite = written.rewrite
    return {
        "source_path": written.source_path,
        "source_doc_id": rewrite.source_doc_id,
        "line": rewrite.definition.line,
        "label": rewrite.definition.label,
        "target_before": rewrite.target_before,
        "target_after": written.target_after,
        "resolved_path": rewrite.resolved_path,
        "dlid": rewrite.dlid,
        "title": rewrite.title,
    }


def _failure_causes(items: dict, expansion: target_spec.Expansion) -> list[str]:
    """完了したと言えない原因（終了コード 3）。"""
    unreadable = sum(
        problem.reason == target_spec.PROBLEM_UNREADABLE
        for problem in expansion.problems
    )
    return [
        text.format(count=count)
        for count, text in (
            (
                len(items["failed_documents"]),
                "書き直せなかった文書が {count} 件ある。文書と原因は、明細ファイルの `failed_documents` にある。"
                "原因を直して再実行すると、残りだけが書き直される",
            ),
            (
                len(items["unverified_links"]),
                "参照先の文書を読めず、書き直せるかを判定できなかった参照が {count} 件ある。参照と原因は、明細ファイルの"
                " `unverified_links` にある。原因を直して再実行する",
            ),
            (
                unreadable,
                "対象の指定の中に、読めないディレクトリが {count} 件ある（`problems` の `unreadable`）。その配下の文書は"
                "処理していない。読めるようにして再実行する",
            ),
        )
        if count
    ]


def execute(args: argparse.Namespace) -> int:
    root = Path(os.path.abspath(args.project_root))
    checked_at = utc_now()
    try:
        spec = scope_registry.parse_namespace(args, root)
        follow = target_spec.load_follow_symlinks(root)
    except target_spec.TargetSpecError as exc:
        return _emit({"errors": exc.errors}, EXIT_NOTHING_WRITTEN)

    key = target_spec.toc_key_of(spec)
    items: dict[str, list] = {
        "rewritten": [],
        "returned": [],
        "failed_documents": [],
        "unverified_links": [],
        "duplicate_definitions": [],
        "unsearched_documents": [],
        "unreadable_scopes": [],
    }

    def write_detail(state: str) -> str:
        head = {"state": state, "target": spec.to_dict(), "checked_at": checked_at}
        return detail_file.write_detail(root, SKILL, key, {**head, **items})

    try:
        write_detail(STATE_IN_PROGRESS)
    except state_store.StateStoreError as exc:
        return _emit(
            {"errors": [f"明細ファイルを書けないので、文書に何も書いていない: {exc}"]},
            EXIT_NOTHING_WRITTEN,
        )

    expansion = target_spec.expand(spec, root)
    result = link_check.check(root, expansion.files, follow_outside=follow)
    plan = link_rewrite_plan.decide(result.findings, result.evidence)
    outcome = link_writer.apply_plan(root, plan.documents)

    unreadable = [
        link_writer.DocumentFailure(
            found["path"], link_writer.WHOLE_DOCUMENT, found["reason"]
        )
        for found in result.unreadable_documents
    ]
    items.update(
        rewritten=[_rewritten_item(written) for written in outcome.written],
        returned=list(plan.returned),
        failed_documents=[asdict(item) for item in (*unreadable, *outcome.failed)],
        unverified_links=result.unverified_links,
        duplicate_definitions=result.duplicate_definitions,
        unsearched_documents=result.unsearched_documents,
        unreadable_scopes=result.unreadable_scopes,
    )
    rewrites = [written.rewrite for written in outcome.written]
    guidance = link_rewrite_plan.returned_guidance(
        plan.returned, result.unsearched_documents
    )
    if rewrites:
        guidance.append(_GUIDANCE_INDEX)
    errors = _failure_causes(items, expansion)
    # この操作の明細は `documents_without_id` を持たないので、その警告は出さない
    warnings = replace(result, documents_without_id=[]).warnings
    stdout = {
        "summary": {
            **{name: len(found) for name, found in items.items()},
            "rewritten_documents": len({w.source_path for w in outcome.written}),
            "written_values": {
                name: sum(getattr(rewrite, name) is not None for rewrite in rewrites)
                for name in ("title", "path", "fragment")
            },
            "returned_by_reason": dict(
                sorted(Counter(item["reason"] for item in plan.returned).items())
            ),
        },
        "scope": {
            "target": spec.to_dict(),
            "searched_documents": result.searched_documents,
            "checked_at": checked_at,
        },
        "problems": [problem.to_dict() for problem in expansion.problems],
        "warnings": [*expansion.warnings, *warnings],
        "guidance": guidance,
    }
    try:
        stdout[detail_file.DETAIL_PATH_FIELD] = write_detail(STATE_COMPLETED)
    except state_store.StateStoreError as exc:
        lost = (
            f"リンク定義を {len(rewrites)} 件書いた後に、明細ファイルを書けなかった。明細は残っていないので、書いた内容は"
            f"文書の差分で確かめる: {exc}"
        )
        return _emit({**stdout, "errors": [lost, *errors]}, EXIT_DETAIL_NOT_WRITTEN)
    if errors:
        return _emit({**stdout, "errors": errors}, EXIT_INCOMPLETE)
    return _emit(stdout, script_output.EXIT_OK)


def main(argv: list[str] | None = None) -> int:
    return execute(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
