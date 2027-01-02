# /// script
# requires-python = ">=3.15"
# dependencies = [
#     "markdown-it-py>=4.2.0",
# ]
#
# [tool.uv]
# exclude-newer = "3 days"
# ///
"""渡された節の[充足の宣言]を書き、確かめた[満たす先]の確認の記録を更新する（update-satisfies の入口 script）。

要件 REQ-009「宣言の書き込み」、設計 DES-019 §10.1・§10.2 を実装する。書くのは、[文書スコープ]に入っている文書の宣言と
前後の空行、結果ファイル（`.temp/doc-link/update-satisfies/`）だけである。管理状態（`.doc-link/`）は、設定と
[文書スコープ]の記録を読むだけで、[DLID 索引]と[ToC]は読まない。

計画と失敗の条件は `satisfies_plan`、書き込みと検証は `satisfies_writer`、節の探索は `section_lookup`、結果ファイルは
`detail_file` が持つ。このファイルは、引数・呼び出しの順・結果の組み立てだけを持つ。何を満たすかは判断しない。

## 呼び出し方

`update_satisfies.py [--project-root DIR] [--set SECTION TARGET ...] [--set-unconfirmed SECTION TARGET ...]
[--clear SECTION ...] [--confirm SECTION TARGET ...] [--requests-file FILE]`

- `--set`: 節の宣言を、渡した[満たす先]に置き換える。繰り返せる
- `--set-unconfirmed`: `--set` と同じ。ただし、まだ確かめていないものとして書き、新しい記録を付けない。繰り返せる
- `--clear`: 節の宣言を消す。繰り返せる
- `--confirm`: 確かめた[満たす先]の確認の記録を更新する。繰り返せる
- `--requests-file`: 同じ内容の JSON 配列。要素は `section` と、`satisfies`（`--set`。空なら消す）・`unconfirmed`
  （`--set-unconfirmed`）・`confirm` のどれか 1 つだけを持つ。空にできるのは `satisfies` だけである。引数と
  合わせて使える

`--set`・`--set-unconfirmed`・`--confirm` に[満たす先]が無いときは、書き忘れとみなして拒否する（終了コード 5）。

## 標準出力と結果ファイル

標準出力は件数までで、全件は結果ファイルへ書く。

標準出力

- `summary`: 結果ファイルの `written`・`unchanged`・`failed_documents`・`unsearched_documents` の件数
- `warnings`: 警告（自然文の配列）
- `checked_at`: 起動の時点
- `detail_path`: 結果ファイルの絶対パス（終了コード 4・5 では返さない）
- `written_sections`: 書いた節の[セクション ID]（終了コード 4 のときだけ返す）
- `errors`: 終了コードが 0 でないときの原因。終了コード 5 では、これと、読めなかった文書があるときの `warnings` だけを返す

結果ファイル（呼び出しごとに別のファイル。前の結果を置き換えない）

- `state`: 文書に書く前は `in_progress`、書き終えた後は `completed`。止まった実行を見分けるためである
- `checked_at`: 標準出力と同じ
- `written`: 書いた節。`section_id`・`path`・`line`（書いた後の宣言の行。消したら `null`）・`before`・`after`（前と後の
  宣言の文字列。無ければ `null`）
- `unchanged`: 今の宣言と同じなので書かなかった節。`section_id`・`path`・`line`・`declaration`（宣言の文字列。無ければ、
  `line` とともに `null`）
- `failed_documents`: 書けなかった文書。`path`・`reason`・`reverted`（元に戻したか。書いていなければ `null`）
- `unsearched_documents`: 節を探すときに読めなかった文書とディレクトリの `path`・`reason`

行は、frontmatter を含む文書全体の、1 始まりの行である。

## 終了コード

| code | 意味                                                                                                                       |
| ---- | -------------------------------------------------------------------------------------------------------------------------- |
| 0    | 完了した（書く必要が無かったときと、節を探すときに読めなかった文書があるときを含む）                                       |
| 1    | 区別のないエラー。文書を書いたかどうかは分からない                                                                         |
| 2    | 引数を受理できない（`argparse`）                                                                                           |
| 3    | 書けない、または検証を通らない文書がある。ほかの文書は書いた                                                               |
| 4    | 書いた後に、結果ファイルを書けない（3 にも当たるときを含む）                                                               |
| 5    | 何も書かずに失敗した（渡した値の誤り、設定か文書スコープの記録を読めない、文書に書く前に結果ファイルを書けない）           |
"""

import argparse
import os
import sys
from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path

# 共通モジュールは、プラグイン直下の scripts/（このファイルの 3 つ上の scripts/）にある。
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import detail_file  # noqa: E402
import satisfies_plan  # noqa: E402
import satisfies_writer  # noqa: E402
import script_args  # noqa: E402
import script_output  # noqa: E402
import state_store  # noqa: E402
import target_spec  # noqa: E402
from clock import utc_now  # noqa: E402
from satisfies_plan import Kind, Request  # noqa: E402
from section_lookup import SectionLookup  # noqa: E402

SKILL = satisfies_writer.SKILL_NAME

EXIT_INCOMPLETE = 3
EXIT_DETAIL_NOT_WRITTEN = 4
EXIT_NOTHING_WRITTEN = 5

STATE_IN_PROGRESS = "in_progress"
STATE_COMPLETED = "completed"

REQUESTS_FILE_OPTION = "--requests-file"


class RequestsRejected(Exception):
    """渡された組を受理できない。`errors` は、当たったすべての理由（自然文）。"""

    def __init__(self, errors: Iterable[str]) -> None:
        self.errors = list(errors)
        super().__init__("; ".join(self.errors))


def build_parser() -> argparse.ArgumentParser:
    parser = script_args.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", default=os.getcwd())
    # 満たす先の足りない指定を、何も書かない失敗（終了コード 5）にするため、個数は `_requests_of` で確かめる
    parser.add_argument("--set", nargs="*", action="append", default=[])
    parser.add_argument("--set-unconfirmed", nargs="*", action="append", default=[])
    parser.add_argument("--clear", nargs="+", action="extend", default=[])
    parser.add_argument("--confirm", nargs="*", action="append", default=[])
    parser.add_argument("--requests-file")
    return parser


# --- 渡された組 -----------------------------------------------------------------


def _requests_of(args: argparse.Namespace) -> list[Request]:
    """引数とファイルの組（`--set`・`--set-unconfirmed`・`--clear`・`--confirm`・ファイルの順）。

    受理できなければ `RequestsRejected`。
    """
    replacing = (
        ("--set", Kind.SET, args.set),
        ("--set-unconfirmed", Kind.SET_UNCONFIRMED, args.set_unconfirmed),
    )
    confirming = (("--confirm", Kind.CONFIRM, args.confirm),)
    errors = [
        script_args.joined_option_message(value)
        for values in (*args.set, *args.set_unconfirmed, args.clear, *args.confirm)
        for value in values
        if script_args.is_joined_option(value)
    ]
    for option, _kind, groups in (*replacing, *confirming):
        errors += [
            _missing_targets(option, values) for values in groups if len(values) < 2
        ]
    requests = [
        *_requests_in_arguments(replacing),
        *(Request(section, ()) for section in args.clear),
        *_requests_in_arguments(confirming),
    ]
    if args.requests_file is not None:
        try:
            requests += _requests_in_file(args.requests_file)
        except (target_spec.TargetSpecError, RequestsRejected) as exc:
            errors += exc.errors
    if not requests and not errors:
        errors.append(
            "書き込む節が 1 つも指定されていない。`--set`・`--set-unconfirmed`・`--clear`・"
            f"`--confirm`・`{REQUESTS_FILE_OPTION}` のどれかで渡す"
        )
    if errors:
        raise RequestsRejected(errors)
    return requests


def _requests_in_arguments(
    options: Iterable[tuple[str, Kind, list[list[str]]]],
) -> list[Request]:
    return [
        Request(values[0], tuple(values[1:]), kind)
        for _option, kind, groups in options
        for values in groups
        if values
    ]


def _missing_targets(option: str, values: list[str]) -> str:
    where = f"`{option}` の節 {values[0]} に" if values else f"`{option}` に、節と"
    message = f"{where}、満たす先が渡されていない。節の後に、満たす先を 1 つ以上並べる"
    if option != "--confirm":
        message += "。宣言を消すときは `--clear` を使う"
    return message


def _requests_in_file(path: str) -> list[Request]:
    items = target_spec.load_json_file(path, REQUESTS_FILE_OPTION)
    label = f"{REQUESTS_FILE_OPTION} の内容 ({path})"
    if not isinstance(items, list):
        raise RequestsRejected([f"{label} は配列でなければならない"])
    requests = []
    errors = []
    for number, item in enumerate(items, 1):
        fault = _fault_of(item)
        if fault is not None:
            errors.append(f"{label} の {number} 番目の要素を受理できない: {fault}")
            continue
        (kind,) = (kind for kind in Kind if kind in item)
        requests.append(Request(item["section"], tuple(item[kind]), kind))
    if errors:
        raise RequestsRejected(errors)
    return requests


def _fault_of(item: object) -> str | None:
    """ファイルの要素を受理できない理由。受理できれば `None`。"""
    if not isinstance(item, dict):
        return "オブジェクトでない"
    unknown = sorted(item.keys() - {"section", *Kind})
    if unknown:
        return f"知らない項目がある: {', '.join(unknown)}"
    if not isinstance(item.get("section"), str):
        return "`section` に、節のセクション ID を文字列で書く"
    names = [kind for kind in Kind if kind in item]
    if len(names) != 1:
        return "`satisfies`・`unconfirmed`・`confirm` の、どれか 1 つだけを書く"
    (name,) = names
    targets = item[name]
    if not isinstance(targets, list) or not all(isinstance(v, str) for v in targets):
        return f"`{name}` は文字列の配列でなければならない"
    if name is not Kind.SET and not targets:
        return f"`{name}` が空である。満たす先を 1 つ以上書く"
    return None


# --- 結果 ---------------------------------------------------------------------


def _emit(payload: dict, code: int) -> int:
    """結果の JSON を書く。`emit_result` は 0 を返すので、その返り値は使わない。"""
    script_output.emit_result(payload)
    return code


def _listed_warnings(lookup: SectionLookup) -> list[str]:
    """結果ファイルを返せないときの警告。読めなかったもののパスと原因を、警告そのものに書く。"""
    return [
        f"節を探すときに読めなかったので、DLID を見落としている可能性がある: {item['path']}: {item['reason']}"
        for item in lookup.unsearched_documents
    ]


def _describe(error: satisfies_plan.PlanError) -> str:
    """誤りの説明。どの[DLID]の誤りかを、必ず示す。"""
    if error.dlid in error.message:
        return error.message
    return f"{error.dlid}: {error.message}"


def _unchanged_item(section: satisfies_plan.UnchangedSection) -> dict:
    return {
        "section_id": section.section_id,
        "path": section.path,
        "line": section.line,
        "declaration": section.text,
    }


def execute(args: argparse.Namespace) -> int:
    root = Path(os.path.abspath(args.project_root))
    checked_at = utc_now()
    try:
        requests = _requests_of(args)
        follow_outside = target_spec.load_follow_symlinks(root)
        scopes = satisfies_plan.RecordedScopes(root)
    except (RequestsRejected, target_spec.TargetSpecError) as exc:
        return _emit({"errors": exc.errors}, EXIT_NOTHING_WRITTEN)

    lookup = SectionLookup(root, follow_outside=follow_outside)

    def emit_nothing_written(errors: list[str]) -> int:
        warnings = _listed_warnings(lookup)
        payload = {"errors": errors} | ({"warnings": warnings} if warnings else {})
        return _emit(payload, EXIT_NOTHING_WRITTEN)

    try:
        plan = satisfies_plan.make_plan(requests, lookup, scopes.contains)
    except satisfies_plan.PlanRejected as exc:
        return emit_nothing_written([_describe(error) for error in exc.errors])

    items: dict[str, list] = {
        "written": [],
        "unchanged": [_unchanged_item(section) for section in plan.unchanged],
        "failed_documents": [],
        "unsearched_documents": lookup.unsearched_documents,
    }
    detail_path = detail_file.new_detail_path(root, SKILL)

    def write_detail(state: str) -> str:
        detail = {"state": state, "checked_at": checked_at, **items}
        return detail_file.write_detail_to(root, SKILL, detail_path, detail)

    try:
        write_detail(STATE_IN_PROGRESS)
    except state_store.StateStoreError as exc:
        return emit_nothing_written(
            [f"結果ファイルを書けないので、文書に何も書いていない: {exc}"]
        )

    outcome = satisfies_writer.apply_plan(root, plan.documents)
    items["written"] = [asdict(written) for written in outcome.written]
    items["failed_documents"] = [asdict(failure) for failure in outcome.failed]
    stdout = {
        "summary": {name: len(found) for name, found in items.items()},
        "checked_at": checked_at,
    }
    try:
        path = write_detail(STATE_COMPLETED)
    except state_store.StateStoreError as exc:
        # 明細が残らないので、書いた節と、書けなかった文書の原因を、標準出力に返す
        lost = (
            f"{len(outcome.written)} 個の節に書いた後に、結果ファイルを書けなかった。明細は残っていない。書いた節は "
            f"`written_sections` にある: {exc}"
        )
        failures = [
            f"書けなかった文書がある: {failure.path}: {failure.reason}"
            for failure in outcome.failed
        ]
        return _emit(
            {
                **stdout,
                "warnings": _listed_warnings(lookup),
                "written_sections": [item.section_id for item in outcome.written],
                "errors": [lost, *failures],
            },
            EXIT_DETAIL_NOT_WRITTEN,
        )
    stdout |= {"warnings": lookup.warnings, detail_file.DETAIL_PATH_FIELD: path}
    if outcome.failed:
        cause = (
            f"書けなかった文書が {len(outcome.failed)} 件ある。文書と原因は、結果ファイルの `failed_documents` にある。"
            "原因を直して再実行すると、残りだけが書き込まれる"
        )
        return _emit({**stdout, "errors": [cause]}, EXIT_INCOMPLETE)
    return _emit(stdout, script_output.EXIT_OK)


def main(argv: list[str] | None = None) -> int:
    return execute(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
