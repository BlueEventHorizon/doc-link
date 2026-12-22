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

[Index 対象文書]と管理状態（`.doc-link/`）へは書き込まない。管理状態のうち読むのは[文書スコープ]だけで、
参照先を探す範囲（読む範囲）を確定するために使う（`scope_registry`。要件 REQ-002 §6.1.9）。リンクを直すのは
[プロジェクト管理 AI]である。書くのは、結果の明細の作業ファイル（`.temp/doc-link/check-links/`）だけである。
対象は `index-docs` と同じ `--key` と[Index 対象指定]で決め、引数の検証と展開は共通モジュール `target_spec` を使う。
[正式な参照]の抽出は `references`、指定ディレクトリの実走査による検査と、不在の参照先を[Index 対象リスト]の中から
探す処理は `reference_check`、文書の解析は `markdown_reader` を使い、このファイルは抽出・走査・分類を再実装しない。

## 呼び出し方

`check_links.py [--project-root DIR] [--key KEY] <対象指定の引数>`。`--project-root` はプロジェクトルート
（既定は現在のディレクトリ）で、対象指定のパスはここからの相対パスである。

## 参照元

参照元は、対象の[Index 対象リスト]のすべての文書である（[文書 ID]の有無に関わらず、リンクを持つ文書）。
読めない（存在しない・UTF-8 として復号できない）文書は、握りつぶさず、`unreadable_documents` に残して検査を続ける。

## 検出事項（明細ファイルの `findings` の `category`）

[正式な参照]（リファレンスリンクの定義で、title の最後の語が[DLID]）の、`reference_check` の分類から導く。
一致（`match`）は異常ではないので、件数（`summary.matched_references`）だけを返す。

- `path_mismatch`: [DLID]とパスの不一致。`current_path` に、現物で確認できた現在のパス。リンク先のパスが示す
  ディレクトリの中で見つけた場合と、そこに無く、今回の[Index 対象リスト]の文書の中で見つけた場合（別のディレクトリへ
  移動した文書。要件 D-062）の両方である
- `fragment_mismatch`: フラグメントが参照先のセクションへ解決しない。`current_anchor` に、その[DLID]のセクションへ
  届く現在のアンカー（title が文書の[DLID]のときは `null`）
- `missing_section`: 存在しないセクションへの参照（下の解釈を参照）
- `absent`: 読む範囲の指定ディレクトリ内にも、今回の[Index 対象リスト]の文書の中にも見つからない。`absent_reason` に、
  指定ディレクトリの走査の結果の区別（`not_found`・`directory_missing`・`directory_unreadable`・`not_directory`）。
  [Index 対象リスト]の外へ移動した文書と、読む範囲（対象と記録された[文書スコープ]を展開した文書）の外の文書は
  探さないので、不在のままである
- `duplicate`: 同じ[DLID]が複数見つかった。`duplicate_paths` に見つけたもの
- `unresolved`: リンク先パスを参照元から解決できない。`unresolved_reason` は `outside_root`・`not_markdown`

[正式な参照]でないリンク

- `link_without_dlid`: `doc_link_id` を持つ Markdown を指しているが、title に[DLID]の無いリンク（リファレンスリンクの
  定義・インラインリンクのどちらも）。`kind` は `definition`・`inline`。title に書く値 `suggested_title`
  （`<内容ハッシュ> <DLID>`）を添える。値は検査時点の参照先の現物から決め（管理状態は読まない）、フラグメントが
  見出しから生成されるアンカーに解決すればそのセクションの[セクション ID]と内容ハッシュ、フラグメントが無いか明示
  アンカーに解決すれば参照先文書の[文書 ID]と内容ハッシュである。フラグメントが現在のアンカーに解決しなくても、
  [セクション ID]を付ける前のアンカーに一致する見出しがあれば、その見出しの値を添え、現在のアンカー `current_anchor`
  も添える（付与でアンカーが変わったリンク）。どれにも解決しないとき（`fragment_unresolved`）と、
  解決した見出しに[DLID]が無いとき（`heading_without_dlid`）は、`suggested_title` を添えず
  `suggested_title_unavailable_reason` に理由を添える。値を文書へ書くのは[プロジェクト管理 AI]である
- `self_fragment_unresolved`: 参照元と同じ文書の中のフラグメント（`[見出し](#…)`・`[ラベル]: #…`）が、現在のアンカーにも
  明示アンカーにも解決しない。title に書く値は求めない。[セクション ID]を付ける前のアンカーに一致する見出しがあれば、
  `current_anchor` を添える。`kind` は `definition`・`inline`
- `inline_link_with_dlid`: [DLID]入りの title を持つが、リファレンスリンクの定義でないリンク（インラインリンク）

検査できなかったもの

- `unverified_links`: `link_without_dlid` の判定のためにリンク先の文書を読めなかったリンク（判定できなかったもの）
- `unreadable_documents`: 読めなかった参照元の文書

各検出事項は、参照元のパス `source_path`・行 `line`（1 始まり）・リンク先 `target`（記載されたパスとフラグメント）を持つ。
[正式な参照]の検出事項は、加えて `dlid`・`recorded_hash`（title に記録した[内容ハッシュ]。記録なしは `null`）・
`resolved_path` を持つ。title の記録と参照先の[現在ハッシュ]の比較は check-impact の仕事で、ここではしない。

## 標準出力と明細ファイル

標準出力は件数までで、検出事項の明細は明細ファイルへ書く（要件 D-061。文書を大量に移動して検出事項が多くなっても、
標準出力の大きさが変わらないようにするため）。

終了コード 0 のとき結果の JSON、それ以外（2 を除く）のときエラーの JSON（`errors` は自然文の配列）を返す。
検出事項があっても、検査を完了しているので終了コードは 0 である。

標準出力

- `summary`: `checked_documents`（参照元として読んだ文書の数）・`matched_references`（一致した参照の数）・
  `findings_by_category`（検出事項の `category` ごとの件数）・`findings`（検出事項の合計）・`unverified_links`・
  `unreadable_documents`・`documents_without_id`（[文書 ID]の無い文書）の件数
- `scope`: 対象指定 `target`、参照先を探して走査したディレクトリの数 `directory_count`、時点 `checked_at`。
  ディレクトリは参照を検査するたびに足されるので、参照が 1 件も無いときは 0 になる
- `problems`・`warnings`: 対象指定の展開と、読む範囲の確定が報告したもの。[文書 ID]の無い文書があるときの警告は、件数だけを持つ
- `guidance`: 検出後の案内
- `detail_path`: 明細ファイルの絶対パス。検出が 0 件でも書く

明細ファイル（`.temp/doc-link/check-links/detail-<符号化した[ToC 識別キー]>.json`。同じ[ToC 識別キー]の次の実行が
置き換える）

- `findings`・`unverified_links`・`unreadable_documents`: 上の検出事項と、検査できなかったものの全件
- `directories`: 参照先を探して走査したディレクトリ
- `documents_without_id`: [文書 ID]の無い文書のパス

## 仕様の解釈（設計書が値や形式を定めていない点）

- 存在しないセクション: `reference_check` が `absent`（`not_found`）とした参照のうち、リンク先パスの文書が指定ディレクトリの
  実走査で見つかったものを `missing_section` にする。今回の[Index 対象リスト]の文書の中でその[DLID]が見つかった
  ものは、先に `path_mismatch`・`duplicate` になるので、ここには来ない。リンク先の文書が無いものは `absent` の
  ままである。[DLID]が不在のとき、
  それが[文書 ID]か[セクション ID]かは見分けられない。リンク先の文書が存在するのにその[DLID]がどこにも無い、という
  DES-007 §4 の条件に当たるものを、まとめて `missing_section` とする。`target_doc_link_id` に、その文書の現在の
  `doc_link_id`（無ければ `null`）を添えて、文書の ID が書き換わった場合を見分けられるようにする
- `link_without_dlid` の対象外: スキーム付きの宛先、画像、autolink、HTML の `<a>`、リンク先のパスが空（同じ文書の
  フラグメントだけ）のリンク、プロジェクトルートの外に出るリンク、Markdown でない（拡張子が `.md` でない）リンク先、
  存在しない・ファイルでないリンク先。リンク先が `doc_link_id` を持つかは、リンク先の文書の frontmatter を読んで判定する
  （保存済みの管理状態は根拠にしない）。同じリンク先は 1 回だけ読む
- `inline_link_with_dlid` の対象外: スキーム付きの宛先、画像、autolink
- インラインリンクは、リファレンスリンクの定義の行を空行に置き換えた文書を `markdown_reader` で読んで得る（定義に依存する
  参照形式の利用は、定義が無いのでリンクにならず、インラインリンクだけが残る）。`line` は、そのリンクを含む段落などの
  開始行である。同じラベルの定義が複数ある文書では、2 つ目以降の定義が有効になるので、その利用はインラインリンクとして
  現れることがある
- リファレンスリンクの定義は、使われているかに関わらず、定義 1 つにつき 1 件として検査する
- 参照元の文書を読めない、リンク先の文書を読めないことは、終了コード 1 にせず結果に残す。検査できなかった範囲が
  利用者に見えるようにするためである。終了コード 1 にするのは、対象指定の拒否と、明細ファイルを書けないことである
- 不在の参照先を[Index 対象リスト]の中から探すのは、すべての参照元を読み終えた後である（参照元を読みながら
  [DLID]と現在のパスの対応を作るので、対応が揃うのは読み終えた時点である）。読めなかった参照元の文書の[DLID]は、
  対応に入らない

## 終了コード

| code | 意味                                                                                                  |
| ---- | ----------------------------------------------------------------------------------------------------- |
| 0    | 検査を完了した（検出事項の有無に関わらない。対象が 0 件でも完了である。読めない文書は結果に残す）     |
| 1    | 区別のないエラー（対象指定の拒否、文書スコープの記録を読めない、明細ファイルを書けない）              |
| 2    | 引数を受理できない（`argparse`）                                                                      |
"""

import argparse
import os
import sys
from dataclasses import dataclass
from pathlib import Path

# 共通モジュールは、プラグイン直下の scripts/（このファイルの 3 つ上の scripts/）にある。
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

import detail_file  # noqa: E402
import link_anchor  # noqa: E402
import reference_check  # noqa: E402
from clock import utc_now  # noqa: E402
import scope_registry  # noqa: E402
import script_args  # noqa: E402
import script_output  # noqa: E402
import target_spec  # noqa: E402
from content_hash import (  # noqa: E402
    document_content_hash,
    is_record_word,
    section_content_hashes,
    title_value,
)
from markdown_reader import MarkdownDocument, is_dlid, read_document  # noqa: E402
from references import extract_from_document  # noqa: E402

SKILL = "check-links"

CATEGORY_PATH_MISMATCH = reference_check.STATUS_PATH_MISMATCH
CATEGORY_FRAGMENT_MISMATCH = reference_check.STATUS_FRAGMENT_MISMATCH
CATEGORY_MISSING_SECTION = "missing_section"
CATEGORY_ABSENT = reference_check.STATUS_ABSENT
CATEGORY_DUPLICATE = reference_check.STATUS_DUPLICATE
CATEGORY_UNRESOLVED = reference_check.STATUS_UNRESOLVED
CATEGORY_LINK_WITHOUT_DLID = "link_without_dlid"
CATEGORY_INLINE_LINK_WITH_DLID = "inline_link_with_dlid"
CATEGORY_SELF_FRAGMENT_UNRESOLVED = "self_fragment_unresolved"

KIND_INLINE = link_anchor.KIND_INLINE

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
    " `current_anchor` を使う。別のディレクトリへ移動した文書も、今回の対象文書の中にあれば、パスの不一致として"
    " `current_path` に移動先が入る。参照先が見つからない（`absent`・`missing_section`）場合は、今回の対象文書の"
    "中に無い。対象の外へ移動したのか、削除したのかを[プロジェクト管理 AI]が判断する"
)
_GUIDANCE_RESOLVE = (
    "title に DLID の無いリンク（`link_without_dlid`）には、検出事項の `suggested_title`（参照先の内容ハッシュと"
    ' DLID）を title に書く（`"<内容ハッシュ> <DLID>"`）。`suggested_title` が無いものは'
    " `suggested_title_unavailable_reason` に理由がある。インラインリンク（`inline_link_with_dlid`）は、"
    "リファレンスリンクの定義に書き換える"
)
_GUIDANCE_ANCHOR = (
    "検出事項に `current_anchor` があるものは、リンクのフラグメントが、セクション ID を付ける前の見出しのアンカーの"
    "ままである（付与で見出しのアンカーが変わった）。フラグメントを `current_anchor` に直す。"
    "`self_fragment_unresolved`（同じ文書の中のリンク）は、`current_anchor` が無ければ、フラグメントがどの見出し・"
    "明示アンカーにも解決しないので、リンクを直すか削除するかを判断する"
)

REASON_FRAGMENT_UNRESOLVED = "fragment_unresolved"
REASON_HEADING_WITHOUT_DLID = "heading_without_dlid"

_FORMAL_CATEGORIES = frozenset(
    {
        CATEGORY_PATH_MISMATCH,
        CATEGORY_FRAGMENT_MISMATCH,
        CATEGORY_MISSING_SECTION,
        CATEGORY_ABSENT,
        CATEGORY_DUPLICATE,
        CATEGORY_UNRESOLVED,
    }
)


def build_parser() -> argparse.ArgumentParser:
    parser = script_args.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", default=os.getcwd())
    target_spec.add_target_arguments(parser)
    return parser


def _target(path: str, fragment: str | None) -> str:
    return path if fragment is None else f"{path}#{fragment}"


@dataclass
class _Targets:
    """リンク先の文書の `doc_link_id` を読む。同じリンク先は 1 回だけ読む。"""

    root: str

    def __post_init__(self) -> None:
        self._cache: dict[str, tuple[str, str | None]] = {}
        self._texts: dict[str, str] = {}

    def resolve(self, source: str, link_path: str) -> str | None:
        """参照元を基準にリンク先を解決する。ルートの外に出るときは `None`。"""
        return link_anchor.resolve_link(source, link_path)

    def doc_link_id(self, target: str) -> tuple[str, str | None]:
        """（状態、値）を返す。状態は `skip`（対象外）・`read`（値は `doc_link_id`、無ければ `None`）・
        `unreadable`（値は理由）。"""
        if target not in self._cache:
            self._cache[target] = self._read(target)
        return self._cache[target]

    def _read(self, target: str) -> tuple[str, str | None]:
        if not target_spec.is_markdown(target):
            return "skip", None
        absolute = os.path.join(self.root, target)
        if not os.path.isfile(absolute):
            return "skip", None
        try:
            text = Path(absolute).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as error:
            return "unreadable", str(error)
        self._texts[target] = text
        return "read", read_document(text).frontmatter.doc_link_id

    def suggested_title(self, target: str, fragment: str | None, doc_id: str) -> dict:
        """title に書く値を、検査時点の現物から決める（DES-007 §1）。`doc_link_id` を読めたリンク先に使う。

        フラグメントが見出しから生成されるアンカーに解決すればそのセクションの値、無いか明示アンカーに
        解決すれば文書の値。どちらにも解決しないときと、解決した見出しに DLID が無いときは、値を返さず理由を返す。
        どちらにも解決しなくても、[セクション ID]を付ける前のアンカーに一致する見出しがあるときは、その見出しの値に、
        現在のアンカー `current_anchor` を添える（付与でアンカーが変わったリンクである）。
        """
        text = self._texts[target]
        document = read_document(text)
        if fragment is not None:
            kind, index = link_anchor.locate_fragment(text, document, fragment)
            if kind in (link_anchor.LOCATED_HEADING, link_anchor.LOCATED_BEFORE_ID):
                heading = document.headings[index]
                if heading.section_id is None:
                    return {
                        "suggested_title_unavailable_reason": REASON_HEADING_WITHOUT_DLID
                    }
                value = title_value(section_content_hashes(text)[index])
                result = {"suggested_title": f"{value} {heading.section_id}"}
                if kind == link_anchor.LOCATED_BEFORE_ID:
                    result["current_anchor"] = heading.anchor
                return result
            if kind == link_anchor.LOCATED_NONE:
                return {
                    "suggested_title_unavailable_reason": REASON_FRAGMENT_UNRESOLVED
                }
        return {
            "suggested_title": f"{title_value(document_content_hash(text))} {doc_id}"
        }


def _formal_finding(
    result: reference_check.ReferenceCheckResult,
    scanner: reference_check.DirectoryScanner,
) -> dict | None:
    """[正式な参照]の検査結果を検出事項にする。一致は `None`。"""
    if result.status == reference_check.STATUS_MATCH:
        return None
    reference = result.reference
    category = result.status
    finding = {
        "category": category,
        "source_path": result.source_path,
        "line": reference.line + 1,
        "target": _target(reference.path, reference.fragment),
        "dlid": reference.dlid,
        "recorded_hash": reference.recorded_hash,
        "resolved_path": result.resolved_path,
    }
    if category == CATEGORY_PATH_MISMATCH:
        finding["current_path"] = result.current_path
        finding["target_kind"] = result.target_kind
    elif category == CATEGORY_FRAGMENT_MISMATCH:
        finding["fragment"] = reference.fragment
        finding["current_anchor"] = result.current_anchor
        finding["target_kind"] = result.target_kind
    elif category == CATEGORY_DUPLICATE:
        finding["duplicate_paths"] = list(result.duplicate_paths)
    elif category == CATEGORY_UNRESOLVED:
        finding["unresolved_reason"] = result.unresolved_reason
    elif category == CATEGORY_ABSENT:
        finding["absent_reason"] = result.absent_reason
        finding["unreadable_files"] = list(result.unreadable_files)
        scanned = scanner.scan(result.directory)
        document = scanned.documents.get(result.resolved_path)
        if result.absent_reason == reference_check.ABSENT_NOT_FOUND and document:
            finding["category"] = CATEGORY_MISSING_SECTION
            finding["target_doc_link_id"] = document.doc_id
            del finding["absent_reason"]
    return finding


def _check_source(
    source: str,
    document: MarkdownDocument,
    *,
    scanner: reference_check.DirectoryScanner,
    targets: _Targets,
    checked_at: str,
    findings: list[dict],
    unverified: list[dict],
    directories: set[str],
    absent: list[tuple[dict, reference_check.ReferenceCheckResult]],
) -> int:
    """参照元 1 文書を検査する。一致した[正式な参照]の数を返す。

    この文書で見つけた検出事項と未検証には、参照元の[文書 ID]（`source_doc_id`。持たなければ `None`）
    を添える（要件 FR-010 の通知項目）。
    """
    first_finding, first_unverified = len(findings), len(unverified)
    matched = _check_references(
        source,
        document,
        scanner=scanner,
        targets=targets,
        checked_at=checked_at,
        findings=findings,
        unverified=unverified,
        directories=directories,
        absent=absent,
    )
    source_doc_id = document.frontmatter.doc_link_id
    for item in findings[first_finding:] + unverified[first_unverified:]:
        item["source_doc_id"] = source_doc_id
    return matched


def _self_fragment_finding(
    source: str,
    text: str,
    document: MarkdownDocument,
    link: link_anchor.PlainLink,
) -> dict | None:
    """同じ文書の中のフラグメントが解決しないとき、検出事項にする。解決する（または見出しに届く）ときは `None`。

    [セクション ID]を付ける前のアンカーに一致する見出しがあるときは、現在のアンカー `current_anchor` を添える。
    """
    kind, index = link_anchor.locate_fragment(text, document, link.fragment)
    if kind not in (link_anchor.LOCATED_NONE, link_anchor.LOCATED_BEFORE_ID):
        return None
    finding = {
        "category": CATEGORY_SELF_FRAGMENT_UNRESOLVED,
        "source_path": source,
        "line": link.line + 1,
        "target": _target("", link.fragment),
        "kind": link.kind,
    }
    if kind == link_anchor.LOCATED_BEFORE_ID:
        finding["current_anchor"] = document.headings[index].anchor
    return finding


def _check_references(
    source: str,
    document: MarkdownDocument,
    *,
    scanner: reference_check.DirectoryScanner,
    targets: _Targets,
    checked_at: str,
    findings: list[dict],
    unverified: list[dict],
    directories: set[str],
    absent: list[tuple[dict, reference_check.ReferenceCheckResult]],
) -> int:
    """参照元 1 文書の参照を検査する。一致した[正式な参照]の数を返す。

    指定ディレクトリ内に不在だった参照は、検出事項とともに `absent` へ控える。すべての参照元を読み終えた後に、
    [Index 対象リスト]の文書の中から探し直すためである（`_relocate_absent`）。
    """
    matched = 0
    for reference in extract_from_document(document):
        result = reference_check.check_reference(
            scanner.root, source, reference, checked_at=checked_at, scanner=scanner
        )
        if result.directory is not None:
            directories.add(result.directory)
        finding = _formal_finding(result, scanner)
        if finding is None:
            matched += 1
        else:
            findings.append(finding)
            if result.status == reference_check.STATUS_ABSENT:
                absent.append((finding, result))

    source_text = None
    for link in link_anchor.links_of(document):
        words = link.title.split()
        if words and is_dlid(words[-1]):
            if link.kind == KIND_INLINE:
                recorded = words[-2] if len(words) >= 2 else None
                findings.append(
                    {
                        "category": CATEGORY_INLINE_LINK_WITH_DLID,
                        "source_path": source,
                        "line": link.line + 1,
                        "target": _target(link.path, link.fragment),
                        "dlid": words[-1],
                        "recorded_hash": recorded if is_record_word(recorded) else None,
                    }
                )
            continue
        if link.path == "":
            # 同じ文書の中のフラグメント。解決しないものだけを検出する（title に書く値は求めない）。
            if link.fragment:
                if source_text is None:
                    source_text = "".join(document.lines)
                finding = _self_fragment_finding(source, source_text, document, link)
                if finding is not None:
                    findings.append(finding)
            continue
        resolved = targets.resolve(source, link.path)
        if resolved is None:
            continue
        state, value = targets.doc_link_id(resolved)
        entry = {
            "source_path": source,
            "line": link.line + 1,
            "target": _target(link.path, link.fragment),
            "resolved_path": resolved,
        }
        if state == "unreadable":
            unverified.append({**entry, "kind": link.kind, "reason": value})
        elif state == "read" and value is not None:
            findings.append(
                {
                    **entry,
                    "category": CATEGORY_LINK_WITHOUT_DLID,
                    "kind": link.kind,
                    "target_doc_link_id": value,
                    **targets.suggested_title(resolved, link.fragment, value),
                }
            )
    return matched


def _relocate_absent(
    absent: list[tuple[dict, reference_check.ReferenceCheckResult]],
    index: reference_check.DlidIndex,
    scanner: reference_check.DirectoryScanner,
) -> None:
    """指定ディレクトリ内に不在だった参照を、[Index 対象リスト]の文書の中から探し直す（要件 D-062）。

    見つかった参照の検出事項を、その場で（並びを変えずに）パスの不一致・重複へ書き換える。
    """
    for finding, result in absent:
        relocated = reference_check.relocate(result, index)
        if relocated is result:
            continue
        source_doc_id = finding["source_doc_id"]
        finding.clear()
        finding.update(_formal_finding(relocated, scanner))
        finding["source_doc_id"] = source_doc_id


def _guidance(findings: list[dict]) -> list[str]:
    categories = {finding["category"] for finding in findings}
    guidance = []
    if findings:
        guidance.append(_GUIDANCE_DETAIL)
    rewrite_categories = _FORMAL_CATEGORIES | {
        CATEGORY_LINK_WITHOUT_DLID,
        CATEGORY_INLINE_LINK_WITH_DLID,
        CATEGORY_SELF_FRAGMENT_UNRESOLVED,
    }
    if categories & rewrite_categories:
        guidance.append(_GUIDANCE_CONFIRM)
    if categories & _FORMAL_CATEGORIES:
        guidance.append(_GUIDANCE_FIX_LINKS)
    if categories & {CATEGORY_LINK_WITHOUT_DLID, CATEGORY_INLINE_LINK_WITH_DLID}:
        guidance.append(_GUIDANCE_RESOLVE)
    if any("current_anchor" in finding for finding in findings) or (
        CATEGORY_SELF_FRAGMENT_UNRESOLVED in categories
    ):
        guidance.append(_GUIDANCE_ANCHOR)
    return guidance


def _warning_without_id(count: int) -> str:
    """文書 ID の無い文書があるときの警告。その文書を指すリンクは、title に書く値を示せない。

    パスは明細ファイルの `documents_without_id` に書く（件数に比例して大きくなるため）。
    """
    return (
        f"[文書 ID]の無い文書がある（{count} 件。パスは明細ファイルの `documents_without_id`）。"
        "その文書を指すリンクは検出できず、title に書く値も示せないので、参照の検査は不完全である"
    )


def execute(args: argparse.Namespace) -> int:
    root = Path(os.path.abspath(args.project_root))
    try:
        spec = scope_registry.parse_namespace(args, root, allow_all_scopes=True)
    except target_spec.TargetSpecError as exc:
        return script_output.emit_error(exc.errors)

    expansion = target_spec.expand(spec, root)
    try:
        read_scope = scope_registry.resolve(root, expansion.files)
    except scope_registry.ScopeRegistryError as exc:
        return script_output.emit_error(exc.errors)
    scanner = reference_check.DirectoryScanner(root, read_scope.files)
    targets = _Targets(str(root))
    checked_at = utc_now()

    findings: list[dict] = []
    unverified: list[dict] = []
    unreadable: list[dict] = []
    directories: set[str] = set()
    without_id: list[str] = []
    absent: list[tuple[dict, reference_check.ReferenceCheckResult]] = []
    index = reference_check.DlidIndex()
    matched = 0
    for source in expansion.files:
        try:
            text = (root / source).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as error:
            unreadable.append({"path": source, "reason": str(error)})
            continue
        document = read_document(text)
        if document.frontmatter.doc_link_id is None:
            without_id.append(source)
        index.add_document(source, document.frontmatter.doc_link_id, document.headings)
        matched += _check_source(
            source,
            document,
            scanner=scanner,
            targets=targets,
            checked_at=checked_at,
            findings=findings,
            unverified=unverified,
            directories=directories,
            absent=absent,
        )
    _relocate_absent(absent, index, scanner)

    warnings = [*expansion.warnings, *read_scope.warnings]
    if without_id:
        warnings.append(_warning_without_id(len(without_id)))

    counts: dict[str, int] = {}
    for finding in findings:
        counts[finding["category"]] = counts.get(finding["category"], 0) + 1
    summary = {
        "summary": {
            "checked_documents": len(expansion.files) - len(unreadable),
            "matched_references": matched,
            "findings_by_category": dict(sorted(counts.items())),
            "findings": len(findings),
            "unverified_links": len(unverified),
            "unreadable_documents": len(unreadable),
            "documents_without_id": len(without_id),
        },
        "scope": {
            "target": spec.to_dict(),
            "directory_count": len(directories),
            "checked_at": checked_at,
        },
        "problems": [problem.to_dict() for problem in expansion.problems],
        "warnings": warnings,
        "guidance": _guidance(findings),
    }
    detail = {
        "findings": findings,
        "unverified_links": unverified,
        "unreadable_documents": unreadable,
        "directories": sorted(directories),
        "documents_without_id": without_id,
    }
    return detail_file.emit_with_detail(
        root, SKILL, target_spec.label_of(spec), summary, detail
    )


def main(argv: list[str] | None = None) -> int:
    return execute(build_parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
