"""書き直し計画の値だけを、利用者の文書のリンク定義へ書き、書いた後に検証するモジュール（update-links だけが使う）。

DES-016 §6 を実装する。入口 script ではないので、PEP 723 とロックは持たない（使う script が宣言する）。何を書くかは
決めない。計画は `link_rewrite_plan`、権限の確認・直前の原文の照合・置き換え・取り消しは `document_replace` が持つ。

決まり

- 書いた後の内容は、照合したときの原文（`DocumentPlan.source_bytes`）から作る。読み直した内容から作ると、照合の後の
  編集を見つけられない
- 1 つの文書の失敗で止めない。書き終えた文書は戻さない
- 検証は、書いた後の文書を解析し直して行う。書いた文字列どうしを比べるだけでは、解析の結果が変わる誤りを見つけられない
- BOM のある文書と、frontmatter を閉じる行の無い文書にも書く。書くのはリンク定義の行だけで、frontmatter の解釈に
  依らないためである
"""

import string
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import document_replace
import markdown_reader as md
import state_store
from link_check import target_text
from link_rewrite_plan import DocumentPlan, Rewrite

SKILL_NAME = "update-links"
TEMP_PREFIX = "update_links_"
WHOLE_DOCUMENT = "文書全体"

_UNENCODED = frozenset(string.ascii_letters + string.digits + "-._~/")


@dataclass(frozen=True)
class Written:
    """検証を通ったリンク定義 1 件。`target_after` は、書いた後の文書から読んだ、復号したリンク先。"""

    source_path: str
    rewrite: Rewrite
    target_after: str


@dataclass(frozen=True)
class DocumentFailure:
    """書けなかった文書。`reverted` は、書いた後に元へ戻したか。書いていなければ `None`。"""

    path: str
    location: str
    reason: str
    reverted: bool | None = None


@dataclass(frozen=True)
class WriteResult:
    written: tuple[Written, ...]
    failed: tuple[DocumentFailure, ...]


@dataclass(frozen=True)
class _Definition:
    """解析したリンク定義。使われない 2 つ目以降も含む。`href` は、解析器が符号化した宛先。"""

    line: int
    end_line: int
    label: str
    href: str
    title: str


def apply_plan(root: str | Path, documents: Iterable[DocumentPlan]) -> WriteResult:
    """計画を、文書ごとに書いて検証する。計画が空の文書は、置き換えの処理に渡さない。"""
    written: list[Written] = []
    failed: list[DocumentFailure] = []
    for document in documents:
        if not document.rewrites:
            continue
        outcome = _write_document(Path(root), document)
        if isinstance(outcome, DocumentFailure):
            failed.append(outcome)
        else:
            written.extend(outcome)
    return WriteResult(tuple(written), tuple(failed))


def _write_document(root: Path, plan: DocumentPlan) -> list[Written] | DocumentFailure:
    target = root / plan.source_path
    temp = {
        "temp_dir": root.joinpath(*state_store.TEMP_ROOT, SKILL_NAME),
        "temp_prefix": TEMP_PREFIX,
    }

    def not_written(reason: str) -> DocumentFailure:
        return DocumentFailure(plan.source_path, WHOLE_DOCUMENT, reason)

    data = render(plan)
    if target.exists() and not document_replace.is_writable(target):
        return not_written("書き込み権限が無い（読み取り専用）")
    try:
        document_replace.replace_if_unchanged(target, data, plan.source_bytes, **temp)
    except document_replace.DocumentChanged:
        return not_written(
            "照合した後に文書が変更された（利用者の編集を上書きしないので書かない）"
        )
    except OSError as exc:
        return not_written(f"書き込めない: {exc}")

    try:
        problems = verify(plan, data, target.read_bytes())
    except OSError as exc:
        problems = [(WHOLE_DOCUMENT, f"書き込み後の文書を読み直せない: {exc}")]
    if problems:
        result = document_replace.revert_document(
            target, plan.source_bytes, data, **temp
        )
        causes = "; ".join(f"{location}: {cause}" for location, cause in problems)
        return DocumentFailure(
            plan.source_path,
            problems[0][0],
            f"書き込み後の検証を通らない: {causes}。{result.outcome}",
            reverted=result.status == document_replace.REVERTED,
        )

    definitions = _by_line(md.read_document(data.decode("utf-8")))
    return [
        Written(
            plan.source_path,
            rewrite,
            target_text(
                *md.split_destination(definitions[rewrite.definition.line - 1].href)
            ),
        )
        for rewrite in plan.rewrites
    ]


# --- 書く内容 -------------------------------------------------------------------


def _encode(value: str) -> str:
    """解析を壊しうる ASCII だけを percent-encode する。日本語は、人が読める表記のまま書く。"""
    return "".join(
        char if char in _UNENCODED or not char.isascii() else f"%{ord(char):02X}"
        for char in value
    )


def render(plan: DocumentPlan) -> bytes:
    """原文の、計画した箇所だけを置き換えた内容。改行・BOM・行末の空白は、原文のまま残る。"""
    lines = md.split_lines(plan.source_bytes.decode("utf-8"))
    edits = []
    for rewrite in plan.rewrites:
        definition = rewrite.definition
        # 同じ位置に入れるものは、後ろに来るものから順に並べる
        if rewrite.title is not None:
            edits.append((definition.title_position, f' "{rewrite.title}"'))
        if rewrite.fragment is not None:
            span = definition.fragment
            before = lines[span.line - 1][: span.start]
            mark = "" if before.endswith("#") else "#"
            edits.append((span, mark + _encode(rewrite.fragment)))
        if rewrite.path is not None:
            edits.append((definition.path, _encode(rewrite.path)))
    # 後ろの位置から置き換える。前の置き換えで、後の位置がずれないようにするためである
    for span, text in sorted(
        edits, key=lambda edit: (edit[0].line, edit[0].start), reverse=True
    ):
        line = lines[span.line - 1]
        lines[span.line - 1] = line[: span.start] + text + line[span.end :]
    return "".join(lines).encode("utf-8")


# --- 書いた後の検証 --------------------------------------------------------------


def verify(plan: DocumentPlan, data: bytes, current: bytes) -> list[tuple[str, str]]:
    """読み直した内容 `current` を、作った内容 `data` と、書く前の文書に照らす。（箇所、違い）を返す。空なら合格。"""
    if current != data:
        return [(_first_difference(data, current), "書いた内容と違う")]
    before = md.read_document(plan.source_bytes.decode("utf-8"))
    after = md.read_document(current.decode("utf-8"))
    return [
        *_verify_definitions(plan, before, after),
        *_verify_other_lines(plan, before, after),
        *(
            (name, "書く前と違う")
            for name, old, new in (
                ("見出し", before.headings, after.headings),
                ("frontmatter", before.frontmatter, after.frontmatter),
                ("インラインリンク", _inline_links(before), _inline_links(after)),
            )
            if old != new
        ),
    ]


def _first_difference(expected: bytes, current: bytes) -> str:
    pairs = zip(expected.splitlines(keepends=True), current.splitlines(keepends=True))
    for number, (left, right) in enumerate(pairs, 1):
        if left != right:
            return f"{number} 行目"
    return WHOLE_DOCUMENT


def _definitions(document: md.MarkdownDocument) -> list[_Definition]:
    offset = document.frontmatter.body_start_line
    tokens, _env = md.parse_markdown("".join(document.lines[offset:]))
    return [
        _Definition(
            token.map[0] + offset,
            token.map[1] + offset,
            token.meta["label"],
            token.meta["url"],
            token.meta["title"],
        )
        for token in tokens
        if token.type == "definition"
    ]


def _by_line(document: md.MarkdownDocument) -> dict[int, _Definition]:
    return {definition.line: definition for definition in _definitions(document)}


def _inline_links(document: md.MarkdownDocument) -> list[md.Link]:
    return [link for link in document.links if not link.uses_definition]


def _parts(href: str) -> tuple[str, str, str | None]:
    """符号化した宛先の、パス・`?` からのクエリ・フラグメント（`#` が無ければ `None`）。"""
    rest, mark, fragment = href.partition("#")
    path, question, query = rest.partition("?")
    return path, question + query, fragment if mark else None


def _verify_definitions(plan, before, after) -> list[tuple[str, str]]:
    rewrites = {rewrite.definition.line - 1: rewrite for rewrite in plan.rewrites}
    old_items, new_items = _definitions(before), _definitions(after)
    if len(old_items) != len(new_items):
        return [
            (
                "リンク定義",
                f"リンク定義の数が変わった（{len(old_items)} → {len(new_items)}）",
            )
        ]
    problems = []
    for old, new in zip(old_items, new_items):
        rewrite = rewrites.get(old.line)
        same = (
            old == new
            if rewrite is None
            else (old.line, old.end_line, old.label)
            == (new.line, new.end_line, new.label)
            and _is_rewritten(rewrite, old, new)
        )
        if not same:
            problems.append(
                (f"{old.line + 1} 行目", "リンク定義が、計画した値のほかも変わった")
            )
    return problems


def _is_rewritten(rewrite: Rewrite, old: _Definition, new: _Definition) -> bool:
    """計画した値が解析の結果に入り、計画しない値が書く前と同じか。"""
    path, fragment = md.split_destination(new.href)
    (old_path, old_query, old_fragment) = _parts(old.href)
    (new_path, new_query, new_fragment) = _parts(new.href)
    return (
        new.title == (old.title if rewrite.title is None else rewrite.title)
        and new_query == old_query
        and (new_path == old_path if rewrite.path is None else path == rewrite.path)
        and (
            new_fragment == old_fragment
            if rewrite.fragment is None
            else fragment == rewrite.fragment
        )
    )


def _verify_other_lines(plan, before, after) -> list[tuple[str, str]]:
    """書き直すリンク定義の行のほかは、1 行も変わっていないことを確かめる。"""
    starts = {rewrite.definition.line - 1 for rewrite in plan.rewrites}
    planned = {
        line
        for definition in _definitions(before)
        if definition.line in starts
        for line in range(definition.line, definition.end_line)
    }
    if len(before.lines) != len(after.lines):
        return [
            (
                WHOLE_DOCUMENT,
                f"行数が変わった（{len(before.lines)} → {len(after.lines)}）",
            )
        ]
    return [
        (f"{index + 1} 行目", "計画にない行が変わった")
        for index, (old, new) in enumerate(zip(before.lines, after.lines))
        if index not in planned and old != new
    ]
