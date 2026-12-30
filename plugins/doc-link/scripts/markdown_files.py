"""確かめるために読む文書（プロジェクトルートの下の Markdown）を決める共通モジュール（標準ライブラリのみ。何も書き込まない）。

DES-017 §7 の M1・M2、DES-018 §3、REQ-008「読む Markdown の範囲」を実装する。入口 script ではないので、
PEP 723 とロックは持たない。規則をこの 1 か所に置くのは、同じ文書を、ある操作は読み、ほかの操作は読まない、という
食い違いを起こさないためである。

- `list_markdown`: 全体をたどり、文書のパスの一覧と、読めなかったディレクトリを返す
- `check_path`: 1 つのパスが同じ規則に当たるかを、全体をたどらずに確かめ、含まない理由を返す
- `match_name`: 求める名前を、ディレクトリの一覧にある名前と比べる

受け取らないもの・決めないこと

- [ToC 識別キー]・対象の指定・`--exclude`・[文書スコープ]の記録を受け取らない。[DLID]は、処理の対象に入って
  いない文書にもありうる。受け取らなければ、それらによって範囲が変わることも無い
- 書き込む文書を決めない。書き込む範囲は[Index 対象リスト]だけである。返したパスを、書き込む対象として使わない
- 設定ファイルを読まない。`symlinks` の設定が `follow` かを、`follow_outside` として受け取る（読むのは入口の
  責務である）。この設定で変わるのは、実体がプロジェクトルートの外にあるリンクを含めるかだけである

規則

- 1 つの場所を含めるかは、対象の展開と同じ規則（`target_spec` の `PathRules`）で決める。一覧も `check_path` も、
  この規則だけを使う。ここに書き写さない
- シンボリックリンクは、設定によらず、ファイルもディレクトリもたどり、たどったパスのまま扱う。同じ実体に届くパスは、
  すべて含める
- `check_path` は、規則を途中の階層ごとに当てる。走査は、固定の除外や外の実体を指すリンクに、その階層で入らない。
  最後の実体だけを見ると、その先でまたプロジェクトの中へ戻るパスが、一覧と食い違う
- 循環するリンクを通るパスは、一覧には載せないが、`check_path` は含むとする。限りなく作れるので一覧には載せられず、
  1 つのパスは限りがあって文書に届くためである。2 つの結果の違いは、これだけである
- 名前は、ディレクトリの一覧にある名前と、NFC にそろえて比べる。大文字小文字だけが違う名前は、同じとしない。
  OS が大文字小文字を区別するかに頼らない
"""

import os
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from target_spec import (
    KIND_FILE,
    PROBLEM_FIXED_EXCLUDED,
    PROBLEM_MISSING,
    PROBLEM_NOT_MARKDOWN,
    PROBLEM_OUTSIDE_LINK,
    PROBLEM_UNREADABLE,
    PathRules,
    TargetSpecError,
    Tree,
    UnreadableDirectory,
    fold_name,
    locate,
    means_absent,
    normalize_path,
    walk,
)

#: パスに何も無い（指す先の無いリンクを含む）
REASON_NOT_FOUND = "not_found"
#: 実際の名前と、大文字小文字だけが違う（`actual_paths` に実際のパス）
REASON_CASE_MISMATCH = "case_mismatch"
#: プロジェクトルートの外を指すパス（`..` で出るパスと、ルートの外の絶対パス）
REASON_OUTSIDE_ROOT = "outside_root"
#: 固定の除外の名前のディレクトリの配下（リンクの実体がその配下にあるときを含む）
REASON_FIXED_EXCLUDED = "fixed_excluded"
#: Markdown のファイルでない（ディレクトリを含む）
REASON_NOT_MARKDOWN = "not_markdown"
#: 実体がプロジェクトルートの外にあるリンクを通り、設定が `skip` である
REASON_OUTSIDE_LINK = "outside_link"
#: 途中のディレクトリか、リンクの指す先を調べられないので、確かめられない
REASON_UNREADABLE_DIRECTORY = "unreadable_directory"

#: 判断の理由（`target_spec.locate`）と、この部品が返す理由
_REASONS = {
    None: None,
    PROBLEM_MISSING: REASON_NOT_FOUND,
    PROBLEM_NOT_MARKDOWN: REASON_NOT_MARKDOWN,
    PROBLEM_FIXED_EXCLUDED: REASON_FIXED_EXCLUDED,
    PROBLEM_OUTSIDE_LINK: REASON_OUTSIDE_LINK,
    PROBLEM_UNREADABLE: REASON_UNREADABLE_DIRECTORY,
}


def _rules(follow_outside: bool) -> PathRules:
    return PathRules(follow_symlinks=True, enter_outside=follow_outside)


@dataclass(frozen=True)
class MarkdownList:
    """`paths` は、ルート相対・`/` 区切り・NFC のパス（ソート済み）。`unreadable` の配下の文書は、入っていない。"""

    paths: tuple[str, ...]
    unreadable: tuple[UnreadableDirectory, ...]


@dataclass(frozen=True)
class PathCheck:
    """1 つのパスの確認の結果。`reason` が `None` なら含む。

    `actual_paths` は、理由が `REASON_CASE_MISMATCH` のときの、実際のパスのすべて。大文字小文字を区別する環境では
    2 つ以上ありうるので、1 つを選ばない。
    """

    reason: str | None = None
    actual_paths: tuple[str, ...] = ()

    @property
    def included(self) -> bool:
        return self.reason is None


@dataclass(frozen=True)
class NameMatch:
    """名前の比較の結果。値は、一覧にある実際の名前。どちらも空なら、当たる名前が無い。"""

    exact: str | None = None
    case_variants: tuple[str, ...] = ()


def list_markdown(root: str | Path, follow_outside: bool) -> MarkdownList:
    """プロジェクトルートの下の Markdown の一覧を作る。読めないディレクトリは、外して原因とともに返す。"""
    walked = walk(Tree(os.path.abspath(root)), _rules(follow_outside))
    return MarkdownList(
        paths=tuple(sorted(walked.files)),
        unreadable=tuple(sorted(walked.unreadable, key=lambda entry: entry.path)),
    )


def match_name(wanted: str, names: list[str]) -> NameMatch:
    """`wanted` を、ディレクトリの一覧にある名前と、NFC にそろえて比べる。"""
    wanted_nfc = unicodedata.normalize("NFC", wanted)
    exact = None
    variants = []
    for name in sorted(names):
        name_nfc = unicodedata.normalize("NFC", name)
        if name_nfc == wanted_nfc:
            exact = name
        elif fold_name(name) == fold_name(wanted):
            variants.append(name)
    return NameMatch(exact, tuple(variants))


def check_path(root: str | Path, path: str, follow_outside: bool) -> PathCheck:
    """パス 1 つが、一覧の規則に当たるかを確かめる。文書は開かない。例外を投げない。

    `path` は、ルート相対のパスか絶対パス。ルートの下の絶対パスは、ルート相対に直して確かめる。文書はルートからの
    パスで扱うので、ルートまでの部分の表記の違いは、名前の違いとしない。

    何も無いことと、大文字小文字だけの違いを、ほかの理由より先に決める。ほかの理由の順は、`target_spec.locate` による。
    """
    root = os.path.abspath(root)
    try:
        normalized = normalize_path(root, path or ".")
    except TargetSpecError:
        return PathCheck(REASON_OUTSIDE_ROOT)
    if normalized == ".":
        return PathCheck(REASON_NOT_MARKDOWN)

    parts = normalized.split("/")
    found = _find(root, parts)
    tree = Tree(root)
    if found.exact is not None:
        judged = locate(tree, _rules(follow_outside), found.exact, KIND_FILE)
        return PathCheck(_REASONS[judged.reason])
    if found.unreadable is not None:
        # 名前を確かめられなくても、含まないことが決まっていれば、その理由を返す
        names = [*found.unreadable, *parts[len(found.unreadable) :]]
        judged = locate(tree, _rules(follow_outside), names, KIND_FILE)
        return PathCheck(_REASONS[judged.reason] or REASON_UNREADABLE_DIRECTORY)
    if found.case_variants:
        return PathCheck(
            REASON_CASE_MISMATCH,
            tuple(
                sorted(
                    unicodedata.normalize("NFC", "/".join(names))
                    for names in found.case_variants
                )
            ),
        )
    if found.variant_unreadable:
        return PathCheck(REASON_UNREADABLE_DIRECTORY)
    return PathCheck(REASON_NOT_FOUND)


@dataclass
class _Found:
    """パスの各階層を、ディレクトリの一覧にある実際の名前で探した結果。値は、階層ごとの実際の名前。

    `unreadable` は、名前の一致するパスのうち、読めなかったところまで（最後のリンクの指す先を調べられないときは、
    そのリンクまで）。`variant_unreadable` は、大文字小文字だけが違うパスの途中で読めなかったか。
    """

    exact: tuple[str, ...] | None = None
    case_variants: tuple[tuple[str, ...], ...] = ()
    unreadable: tuple[str, ...] | None = None
    variant_unreadable: bool = False


def _find(root: str, parts: list[str]) -> _Found:
    """`parts` に当たる実際のパスを探す。読むのは、パスの途中のディレクトリの一覧だけである。"""
    found = _Found()

    def note_unreadable(directory: tuple[str, ...], is_exact: bool) -> None:
        if is_exact:
            found.unreadable = directory
        else:
            found.variant_unreadable = True

    reached: list[tuple[tuple[str, ...], bool]] = [((), True)]
    for part in parts:
        following = []
        for names, is_exact in reached:
            try:
                listing = os.listdir(os.path.join(root, *names))
            except OSError as error:
                if not means_absent(error):
                    note_unreadable(names, is_exact)
                continue
            match = match_name(part, listing)
            if match.exact is not None:
                following.append(((*names, match.exact), is_exact))
            following.extend(((*names, name), False) for name in match.case_variants)
        reached = following

    variants = []
    for names, is_exact in reached:
        try:
            os.stat(os.path.join(root, *names))
        except OSError as error:
            if not means_absent(error):
                note_unreadable(names, is_exact)
            continue
        if is_exact:
            found.exact = names
        else:
            variants.append(names)
    found.case_variants = tuple(variants)
    return found
