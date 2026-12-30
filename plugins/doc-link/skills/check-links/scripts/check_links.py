# /// script
# requires-python = ">=3.15"
# dependencies = [
#     "markdown-it-py>=4.2.0",
# ]
#
# [tool.uv]
# exclude-newer = "3 days"
# ///
"""対象文書の参照を検査して、検出事項を報告する（check-links の入口 script）。

[Index 対象文書]と管理状態（`.doc-link/`）へは書き込まない。管理状態のうち読むのは[文書スコープ]だけである。リンクを
直すのは[プロジェクト管理 AI]である。書くのは、結果の明細の作業ファイル（`.temp/doc-link/check-links/`）だけである。
対象は `index-docs` と同じ `--key` と[Index 対象指定]で決め、引数の検証と展開は共通モジュール `target_spec` を使う。
照合（参照先の探索・種別・title に書く値）は共通モジュール `link_check` が行い、このファイルは、引数・対象の確定・
出力・案内だけを持つ。

## 呼び出し方

`check_links.py [--project-root DIR] [--key KEY] <対象指定の引数>`。`--project-root` はプロジェクトルート
（既定は現在のディレクトリ）で、対象指定のパスはここからの相対パスである。

## 参照元と、参照先を探す範囲

- 参照元は、対象の[Index 対象リスト]のすべての文書である（[文書 ID]の有無に関わらない）
- 参照先は、プロジェクトルートの下の Markdown の全体から探す。対象の指定・`--exclude`・[ToC 識別キー]に依らない。
  固定の除外の名前のディレクトリの配下は読まない。実体がプロジェクトルートの外にあるシンボリックリンクは、設定の
  `symlinks` が `follow` のときだけ読む

## 検出事項（明細ファイルの `findings` の `category`）

どの検出事項も、参照元のパス `source_path`・参照元の[文書 ID]`source_doc_id`・行 `line`（1 始まり）・リンク先
`target`（復号したパスとフラグメント）を持つ。

[正式な参照]（リファレンスリンクの定義で、title の最後の語が[DLID]）の種別。上から見て、最初に当たったものになる。
加えて `dlid`・`recorded_hash`（title に記録した[内容ハッシュ]。無ければ `null`）・`resolved_path`（プロジェクト
ルートの外なら `null`）を持つ。一致は検出事項でなく、件数（`summary.matched_references`）だけを返す。

- `duplicate`: 同じ[DLID]が 2 か所以上にある。`duplicate_paths`
- `unresolved`: どこにも無く、リンク先がプロジェクトルートの外か Markdown でない。`unresolved_reason` は
  `outside_root`・`not_markdown`
- `missing_section`: どこにも無く、リンク先の文書は読めた。`target_doc_link_id`・`unreadable_files`
- `absent`: どこにも無く、リンク先の文書も読めない。`absent_reason`（リンク先のパスのディレクトリの状態。
  `not_found`・`directory_missing`・`directory_unreadable`・`not_directory`）・`unreadable_files`
- `path_mismatch`: 別のパスにある。`current_path`（1 つに決まらなければ `null` で、`candidate_paths` を持つ）・
  `target_kind`
- `fragment_mismatch`: フラグメントが合わない。`fragment`・`current_anchor`（決まらなければ `null`）・`target_kind`

[正式な参照]でないリンクの種別

- `link_without_dlid`: [文書 ID]のある Markdown（同じ文書の中を含む）を指すが、title に[DLID]が無い。`kind`
  （`definition`・`inline`）・`resolved_path`・`target_doc_link_id` と、title に書く値 `suggested_title`
  （`<内容ハッシュ> <DLID>`）か、書けない理由 `suggested_title_unavailable_reason`（`fragment_unresolved`・
  `heading_without_dlid`）。フラグメントが[セクション ID]を付ける前のアンカーに一致するときは `current_anchor` も持つ。
  参照元に複数のパスで届き、パスによって別の文書を指すときは、`resolved_path`・`target_doc_link_id` が `null` で、
  値も理由も持たない
- `inline_link_with_dlid`: title が[DLID]で終わるインラインリンク。`dlid`・`recorded_hash`

title の記録と参照先の[現在ハッシュ]の比較は check-impact の仕事で、ここではしない。

## 標準出力と明細ファイル

標準出力は件数までで、全件は明細ファイルへ書く（要件 D-061。検出事項が多くても、標準出力の大きさが変わらないように
するため）。終了コード 0 のとき結果の JSON、それ以外（2 を除く）のときエラーの JSON（`errors` は自然文の配列）を返す。

標準出力

- `summary`: `checked_documents`（読んだ参照元の文書）・`matched_references`・`findings`・`findings_by_category` と、
  明細ファイルの `findings` を除く各項目の件数
- `scope`: 対象指定 `target`、参照先を探すために読んだ文書の数 `searched_documents`（同じ実体は 1、探さなければ 0）、
  時点 `checked_at`
- `problems`・`warnings`: 対象指定の展開が報告したもの。`warnings` は、[文書 ID]の無い文書・探せなかった文書・読めない
  記録・重複したリンク定義の件数も持つ
- `guidance`: 検出後の案内
- `detail_path`: 明細ファイルの絶対パス。検出が 0 件でも書く

明細ファイル（`.temp/doc-link/check-links/detail-<符号化した[ToC 識別キー]>.json`。同じ[ToC 識別キー]の次の実行が
置き換える）

- `findings`: 検出事項
- `unverified_links`: リンク先の文書を読めず、`link_without_dlid` かを判定できなかったリンク
- `duplicate_definitions`: 同じラベルの 2 つ目以降のリンク定義（`source_path`・`line`・`label`）
- `unsearched_documents`: 参照先を探すときに読めなかった文書とディレクトリ（`path`・`reason`）
- `unreadable_scopes`: 読めない[文書スコープ]の記録（`key`・`reason`）
- `unreadable_documents`: 読めなかった参照元の文書（`path`・`reason`）
- `documents_without_id`: 対象の文書のうち、[文書 ID]の無いもののパス

読めなかったものは、終了コード 1 にせず結果に残す。検査できなかった範囲が利用者に見えるようにするためである。

## 終了コード

| code | 意味                                                                                                         |
| ---- | ------------------------------------------------------------------------------------------------------------ |
| 0    | 検査を完了した（検出事項の有無に関わらない。対象が 0 件でも完了である。読めない文書は結果に残す）            |
| 1    | 区別のないエラー（対象指定の拒否、対象に使う文書スコープの記録・設定を読めない、明細ファイルを書けない）     |
| 2    | 引数を受理できない（`argparse`）                                                                             |
"""

import argparse
import os
import sys
from collections import Counter
from pathlib import Path

# 共通モジュールは、プラグイン直下の scripts/（このファイルの 3 つ上の scripts/）にある。
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import detail_file  # noqa: E402
import link_check  # noqa: E402
import scope_registry  # noqa: E402
import script_args  # noqa: E402
import script_output  # noqa: E402
import target_spec  # noqa: E402
from clock import utc_now  # noqa: E402

SKILL = "check-links"

_GUIDANCE_DETAIL = (
    "検出事項の明細は、明細ファイル（`detail_path`）の `findings` にある。件数は `summary` にある。"
    "件数が多いときは、明細を一度に読まず、`category` ごと・参照元の文書ごとに分けて扱う"
)
_GUIDANCE_CONFIRM = (
    "書き直す前に、検出したリンクと書く値の一覧（文書・行・書く値）を利用者に示して、書き直すかを確認する。"
    "承認された分だけを書き直す。確認なしに書き直さない"
)
_GUIDANCE_FIX_LINKS = (
    "リンクを直すのは[プロジェクト管理 AI]である。パスの不一致には `current_path`、フラグメント不一致には"
    " `current_anchor` を使う。参照先は、プロジェクトルートの下の Markdown の全体から探すので、別のディレクトリへ"
    "移動した文書も、パスの不一致として `current_path` に移動先が入る。複数のパスで届き、1 つに決まらないときは、"
    "`current_path` が `null` で、`candidate_paths` に候補がある。参照先が見つからない（`absent`・"
    "`missing_section`・`unresolved`）場合は、読めた Markdown のどこにも無い。プロジェクトの外へ移動したのか、"
    "削除したのかを[プロジェクト管理 AI]が判断する"
)
_GUIDANCE_RESOLVE = (
    "title に DLID の無いリンク（`link_without_dlid`）には、検出事項の `suggested_title`（参照先の内容ハッシュと"
    ' DLID）を title に書く（`"<内容ハッシュ> <DLID>"`）。`suggested_title` が無いものは'
    " `suggested_title_unavailable_reason` に理由がある。インラインリンク（`inline_link_with_dlid`）は、"
    "リファレンスリンクの定義に書き換える"
)
_GUIDANCE_ANCHOR = (
    "検出事項に `current_anchor` があるものは、リンクのフラグメントが、参照先の見出しの今のアンカーと違う"
    "（見出しを変えた、セクション ID を付けて見出しのアンカーが変わった、など）。フラグメントを `current_anchor` に直す"
)


def build_parser() -> argparse.ArgumentParser:
    parser = script_args.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", default=os.getcwd())
    target_spec.add_target_arguments(parser)
    return parser


def _guidance(findings: list[dict]) -> list[str]:
    categories = {finding["category"] for finding in findings}
    guidance = []
    if findings:
        # どの種別も、リンクの書き直しか、書き直すかの判断が要る
        guidance += [_GUIDANCE_DETAIL, _GUIDANCE_CONFIRM]
    if categories & link_check.FORMAL_CATEGORIES:
        guidance.append(_GUIDANCE_FIX_LINKS)
    if categories - link_check.FORMAL_CATEGORIES:
        guidance.append(_GUIDANCE_RESOLVE)
    if any("current_anchor" in finding for finding in findings):
        guidance.append(_GUIDANCE_ANCHOR)
    return guidance


def execute(args: argparse.Namespace) -> int:
    root = Path(os.path.abspath(args.project_root))
    checked_at = utc_now()
    try:
        spec = scope_registry.parse_namespace(args, root, allow_all_scopes=True)
        follow = target_spec.load_follow_symlinks(root)
    except target_spec.TargetSpecError as exc:
        return script_output.emit_error(exc.errors)

    expansion = target_spec.expand(spec, root)
    result = link_check.check(root, expansion.files, follow_outside=follow)
    others = {
        "unverified_links": result.unverified_links,
        "duplicate_definitions": result.duplicate_definitions,
        "unsearched_documents": result.unsearched_documents,
        "unreadable_scopes": result.unreadable_scopes,
        "unreadable_documents": result.unreadable_documents,
        "documents_without_id": result.documents_without_id,
    }
    counts = Counter(finding["category"] for finding in result.findings)
    stdout = {
        "summary": {
            "checked_documents": len(expansion.files)
            - len(result.unreadable_documents),
            "matched_references": len(result.matched),
            "findings": len(result.findings),
            "findings_by_category": dict(sorted(counts.items())),
            **{name: len(items) for name, items in others.items()},
        },
        "scope": {
            "target": spec.to_dict(),
            "searched_documents": result.searched_documents,
            "checked_at": checked_at,
        },
        "problems": [problem.to_dict() for problem in expansion.problems],
        "warnings": [*expansion.warnings, *result.warnings],
        "guidance": _guidance(result.findings),
    }
    return detail_file.emit_with_detail(
        root,
        SKILL,
        target_spec.label_of(spec),
        stdout,
        {"findings": result.findings, **others},
    )


def main(argv: list[str] | None = None) -> int:
    return execute(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
