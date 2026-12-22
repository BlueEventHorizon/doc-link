# /// script
# requires-python = ">=3.15"
# dependencies = [
#     "markdown-it-py>=4.2.0",
# ]
#
# [tool.uv]
# exclude-newer = "3 days"
# ///
"""渡された[DLID]を参照している箇所を、対象文書の本文から探して返す（find-referrers の入口 script）。

要件 REQ-005 FR-031、設計 DES-007 §5 を実装する。[Index 対象文書]と管理状態（`.doc-link/`）へは書き込まず、
[確定 ToC]と管理状態は読みもしない。書くのは、結果の明細の作業ファイル（`.temp/doc-link/find-referrers/`）だけである。
対象は `check-links` と同じ `--key` と[Index 対象指定]で決め、引数の検証と展開は共通モジュール `target_spec` を使う。
参照の利用の取り出しは `references.extract_uses`、文書の解析は `markdown_reader` を使い、このファイルは再実装しない。

## 呼び出し方

`find_referrers.py [--project-root DIR] --dlids DLID [DLID ...] [--key KEY] <対象指定の引数>`。`--project-root` は
プロジェクトルート（既定は現在のディレクトリ）で、対象指定のパスはここからの相対パスである。

## 参照している箇所

[正式な参照]の定義を使う本文のリンク（`[表示][ラベル]`・`[ラベル][]`・`[ラベル]`）のうち、定義の title の最後の語が
渡された[DLID]と完全一致するものの位置である。ラベルは問わない。定義の行、見出しの行の末尾の[DLID]、frontmatter、
インラインリンク、定義の無いラベル、コードの中、画像、リンクでない[DLID]の記載は数えない（`references.extract_uses`）。

各箇所は次を持つ。

- `path`: 文書のパス（プロジェクトルートからの相対パス）
- `line`: 行（1 始まり。frontmatter を含む文書全体の行）
- `doc_link_id`: その文書の[文書 ID]（無ければ `null`）
- `section_id`: その行を含む節の[DLID]。節は、その行を範囲に含む見出しのうち最も内側のもの（範囲は要件 D-033）で、
  その見出しの[セクション ID]である（無ければ `null`）。最初の見出しより前の行は、文書の[文書 ID]である（無ければ `null`）
- `heading_line`: その節の見出しの行（1 始まり）。最初の見出しより前の行は `null`

## 標準出力と明細ファイル

標準出力は件数までで、全件は明細ファイルへ書く（要件 D-061。渡す[DLID]と参照の数に比例して大きくなるため）。

終了コード 0 のとき結果の JSON、1 のときエラーの JSON（`errors` は自然文の配列）を返す。

標準出力

- `summary`: `dlids`（渡された[DLID]の数。重複を除く）・`referenced_dlids`（箇所が 1 件以上の[DLID]の数）・
  `unreferenced_dlids`（箇所が 0 件の[DLID]の数）・`sites`（箇所の合計）・`sites_without_section_id`（`section_id` が
  `null` の箇所の数）・`scanned_documents`（読んだ文書の数）・`unreadable_documents`（読めなかった文書の数）
- `scope`: 対象指定 `target`、時点 `checked_at`
- `problems`・`warnings`: 対象指定の展開が報告したもの。`section_id` が `null` の箇所があるときの警告
- `detail_path`: 明細ファイルの絶対パス。箇所が 0 件でも書く

明細ファイル（`.temp/doc-link/find-referrers/detail-<符号化した[ToC 識別キー]>.json`。同じ[ToC 識別キー]の次の実行が
置き換える）

- `referrers`: 渡された順（重複を除く）の[DLID]ごとの `{"dlid", "sites"}`。箇所の無い[DLID]は `sites` が空の配列
- `scanned_documents`: 読んだ文書のパス
- `unreadable_documents`: 読めなかった文書のパスと原因

## 仕様の解釈（設計書が値や形式を定めていない点）

- 箇所の並びは、文書のパスの順（対象指定の展開の順）、文書の中では行の順である
- 同じ行に、同じ[DLID]への箇所が複数あるときは、1 件にまとめる
- 読めない（存在しない・UTF-8 として復号できない）文書は、終了コード 1 にせず結果に残す。照会できなかった範囲が
  呼び出し元に見えるようにするためである
- 参照先が実在するか、リンク先のパスが正しいかは確かめない（`check-links` の仕事）

## 終了コード

| code | 意味                                                                                                  |
| ---- | ----------------------------------------------------------------------------------------------------- |
| 0    | 照会を完了した（箇所の有無に関わらない。対象が 0 件でも完了である。読めない文書は結果に残す）         |
| 1    | 区別のないエラー（[DLID]が無い・[DLID]でない値、対象指定の拒否、明細ファイルを書けない）              |
| 2    | 引数を受理できない（`argparse`）                                                                      |
"""

import argparse
import os
import sys
from pathlib import Path

# 共通モジュールは、プラグイン直下の scripts/（このファイルの 3 つ上の scripts/）にある。
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import detail_file  # noqa: E402
import script_args  # noqa: E402
import script_output  # noqa: E402
import scope_registry  # noqa: E402
import target_spec  # noqa: E402
from clock import utc_now  # noqa: E402
from markdown_reader import MarkdownDocument, is_dlid, read_document  # noqa: E402
from references import extract_uses  # noqa: E402

SKILL = "find-referrers"


def build_parser() -> argparse.ArgumentParser:
    parser = script_args.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", default=os.getcwd())
    parser.add_argument("--dlids", nargs="+", action="extend", default=None)
    target_spec.add_target_arguments(parser)
    return parser


def _unique(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _section_of(document: MarkdownDocument, line: int) -> tuple[str | None, int | None]:
    """行を含む節の（[DLID]、見出しの 0 始まりの行）。最初の見出しより前なら（[文書 ID]、`None`）。

    見出しは出現の順に並び、内側の見出しは外側の見出しより後に現れるので、範囲に行を含む最後の見出しが最も内側である。
    """
    found = None
    for heading in document.headings:
        if heading.start_line <= line < heading.section_end_line:
            found = heading
    if found is None:
        return document.frontmatter.doc_link_id, None
    return found.section_id, found.start_line


def sites_of(
    path: str, document: MarkdownDocument, wanted: frozenset[str]
) -> dict[str, list[dict]]:
    """文書 1 件の中の、渡された[DLID]ごとの箇所。同じ行の同じ[DLID]は 1 件にまとめる。"""
    sites: dict[str, list[dict]] = {}
    seen: set[tuple[str, int]] = set()
    for use in extract_uses(document):
        if use.dlid not in wanted or (use.dlid, use.line) in seen:
            continue
        seen.add((use.dlid, use.line))
        section_id, heading_line = _section_of(document, use.line)
        sites.setdefault(use.dlid, []).append(
            {
                "path": path,
                "line": use.line + 1,
                "doc_link_id": document.frontmatter.doc_link_id,
                "section_id": section_id,
                "heading_line": None if heading_line is None else heading_line + 1,
            }
        )
    return sites


def _warning_without_section_id(count: int) -> str:
    return (
        f"節の DLID が無い箇所がある（{count} 件。明細ファイルの `section_id` が null）。"
        "見出しにセクション ID が無い、または最初の見出しより前で文書 ID が無い。"
        "embed-dlid で付与すると得られる"
    )


def execute(args: argparse.Namespace) -> int:
    if not args.dlids:
        return script_output.emit_error(["[DLID]が 1 つも渡されていない（--dlids）"])
    invalid = [value for value in args.dlids if not is_dlid(value)]
    if invalid:
        return script_output.emit_error(
            [f"[DLID]として認識できない値: {value!r}" for value in invalid]
        )
    dlids = _unique(args.dlids)
    root = Path(os.path.abspath(args.project_root))
    try:
        spec = scope_registry.parse_namespace(args, root, allow_all_scopes=True)
    except target_spec.TargetSpecError as exc:
        return script_output.emit_error(exc.errors)

    expansion = target_spec.expand(spec, root)
    checked_at = utc_now()
    wanted = frozenset(dlids)
    found: dict[str, list[dict]] = {dlid: [] for dlid in dlids}
    scanned: list[str] = []
    unreadable: list[dict] = []
    for source in expansion.files:
        try:
            text = (root / source).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as error:
            unreadable.append({"path": source, "reason": str(error)})
            continue
        scanned.append(source)
        for dlid, sites in sites_of(source, read_document(text), wanted).items():
            found[dlid].extend(sites)

    sites_total = sum(len(sites) for sites in found.values())
    without_section = sum(
        1 for sites in found.values() for site in sites if site["section_id"] is None
    )
    referenced = sum(1 for sites in found.values() if sites)
    warnings = list(expansion.warnings)
    if without_section:
        warnings.append(_warning_without_section_id(without_section))
    summary = {
        "summary": {
            "dlids": len(dlids),
            "referenced_dlids": referenced,
            "unreferenced_dlids": len(dlids) - referenced,
            "sites": sites_total,
            "sites_without_section_id": without_section,
            "scanned_documents": len(scanned),
            "unreadable_documents": len(unreadable),
        },
        "scope": {"target": spec.to_dict(), "checked_at": checked_at},
        "problems": [problem.to_dict() for problem in expansion.problems],
        "warnings": warnings,
    }
    detail = {
        "referrers": [{"dlid": dlid, "sites": found[dlid]} for dlid in dlids],
        "scanned_documents": scanned,
        "unreadable_documents": unreadable,
    }
    return detail_file.emit_with_detail(
        root, SKILL, target_spec.label_of(spec), summary, detail
    )


def main(argv: list[str] | None = None) -> int:
    return execute(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
