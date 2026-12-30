"""[Index 対象指定]の検証・展開・パスの正規化を行う共通モジュール（標準ライブラリのみ）。

DES-005 §2 の 1・2 を実装する。embed-dlid・index-docs・check-dlid など複数の SKILL の script が
import して使う。このモジュールは入口 script ではないので、PEP 723 とロックは持たない（使う script が宣言する）。

- `add_target_arguments` で対象指定の引数を `argparse` に登録する
- `parse_target_arguments` で引数の組み合わせを検証し、正規化した `TargetSpec` を得る（反する指定は
  `TargetSpecError`）
- `TargetSpec.to_dict` / `TargetSpec.from_dict` で、次回に再展開できる形に保つ
- `--target-file` は、script が書いた対象指定ファイル（`TargetSpec.to_dict` の形）を `load_target_file` で読む。
  検査した対象と同じ対象を、AI が引数へ書き写さずに、次の操作へ渡すためにある（要件 D-063）
- `expand` で Markdown の一覧へ展開する（存在しない・Markdown でない指定は `problems` に報告して続ける）
- 1 つの場所を対象にするかと、しない理由は、規則 `PathRules` だけで決める。名指し `locate` と走査 `walk` が使い、
  確かめるために読む文書を決める `markdown_files` も、この 2 つを使う。同じ判断を 2 か所に持たないためである
- `PathMembership` で、1 つのパスが指定の示す範囲にあるかを、展開せずに決める

対象の範囲（要件 REQ-002 §6.1。`expand` の規則。確かめるために読む文書の範囲は `markdown_files` が定める）

- 処理の対象にして書き込んでよい文書は、呼び出し側が明示した対象（`--paths`・`--dirs`）から除外（`--exclude` と固定の除外）を
  引いた集合に限る。対象の指定が無い実行と、廃止した全件指定（`--all`・保存済みの `mode: "all"`）は、別の指定へ
  読み替えず、`TargetSpecError` で拒否する
- 除外は、直接指定にもディレクトリ指定にも優先する。展開は、除外に当たるディレクトリへ入らない
- シンボリックリンクの扱いは、設定ファイル（`backend_config` の `symlinks`）で決める。`skip`（既定）では、走査で
  見つけたリンクを黙って対象から外し、直接指定したリンクだけを `problems` に報告する。`follow` では、
  リンクをたどり、リンクのパスと、プロジェクト内の実体のパスの両方に除外を適用する

仕様の解釈（設計書が数値や形式を定めていない点）

- `--paths-file` のファイルは、Markdown ファイルパスの JSON 配列とする
- パス・パターンは `/` 区切りのプロジェクトルート相対で扱う。プロジェクトルートの外に出るパスは拒否する
- `--dirs` 系・`--exclude` 系のパターンは、`*`・`?`・`[` を `fnmatch` の規則で解釈する。`/` を含まなければ
  どの階層の名前とも、含めばルートからのパス（またはその祖先のパス）と、1 階層ずつ照合する
"""

import argparse
import errno
import fnmatch
import itertools
import json
import os
import stat
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import backend_config

RESERVED_KEY = "all"
# 保存する対象指定の `mode`。全件モード（`all`）は廃止した
MODE_TARGETS = "targets"
_RETIRED_MODE_ALL = "all"

ALL_MODE_GUIDANCE = (
    "--key と --paths・--dirs（必要なら --exclude）で対象を指定し直すこと。"
    "プロジェクト全体を対象にするときは --dirs . と明示する"
)

# REQ-002 §6.1 の固定の除外（この名前のディレクトリの配下を、展開と直接指定で対象にしない）
FIXED_EXCLUDED_DIR_NAMES = frozenset(
    {
        ".git",
        ".claude",
        ".codex",
        ".temp",
        "node_modules",
        "vendor",
        "dist",
        "build",
        "target",
        "coverage",
        "__pycache__",
        ".venv",
        ".pytest_cache",
        ".mypy_cache",
    }
)

PROBLEM_MISSING = "missing"
PROBLEM_NOT_MARKDOWN = "not_markdown"
PROBLEM_NOT_DIRECTORY = "not_directory"
PROBLEM_NO_MATCH = "no_match"
PROBLEM_EXCLUDED = "excluded"
PROBLEM_UNREADABLE = "unreadable"
PROBLEM_FIXED_EXCLUDED = "fixed_excluded"
PROBLEM_SYMLINK_SKIPPED = "symlink_skipped"
#: 実体がプロジェクトルートの外にあるリンクを通る（対象の展開では使わない。`markdown_files` の一覧だけの理由）
PROBLEM_OUTSIDE_LINK = "outside_link"

_WILDCARD_CHARS = "*?["


class TargetSpecError(Exception):
    """対象指定を受理できない。`errors` に自然文の理由を持つ。"""

    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


@dataclass(frozen=True)
class TargetSpec:
    """正規化した[Index 対象指定]。`paths-file` の内容は `paths` へ取り込んである。"""

    key: str | None = None
    paths: tuple[str, ...] = ()
    dirs: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    # 設定の `symlinks` が `follow` か。展開のときだけ使い、保存する指定（`to_dict`）には含めない
    follow_symlinks: bool = False
    # 記録されたすべての[文書スコープ]の合算（読み取りだけの検査が `--key` を省略したとき）。空でないとき、
    # `key`・`paths`・`dirs`・`exclude` は使わず、各[文書スコープ]を展開した文書の和集合を対象にする。
    # 保存はしない（記録できるのは、キーを持つ単独の指定だけである）
    scopes: tuple["TargetSpec", ...] = ()

    def to_dict(self) -> dict:
        if self.scopes:
            return {
                "mode": MODE_TARGETS,
                "key": None,
                "scopes": [scope.to_dict() for scope in self.scopes],
            }
        return {
            "mode": MODE_TARGETS,
            "key": self.key,
            "paths": list(self.paths),
            "dirs": list(self.dirs),
            "exclude": list(self.exclude),
        }

    @classmethod
    def from_dict(cls, data: dict, follow_symlinks: bool = False) -> "TargetSpec":
        mode = data["mode"]
        if mode == _RETIRED_MODE_ALL:
            raise TargetSpecError(
                [
                    f"保存された指定は廃止した全件モード（mode: all）である。{ALL_MODE_GUIDANCE}"
                ]
            )
        if mode != MODE_TARGETS:
            raise TargetSpecError([f"保存された指定の mode が不正である: {mode!r}"])
        return cls(
            key=data.get("key"),
            paths=tuple(data.get("paths", [])),
            dirs=tuple(data.get("dirs", [])),
            exclude=tuple(data.get("exclude", [])),
            follow_symlinks=follow_symlinks,
        )


@dataclass
class Problem:
    path: str
    reason: str

    def to_dict(self) -> dict:
        return {"path": self.path, "reason": self.reason}


@dataclass
class Expansion:
    files: list[str] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def load_follow_symlinks(root: str | Path) -> bool:
    """設定（`.doc-link/config.json` の `symlinks`）が `follow` か。読めない・値が不正なときは `TargetSpecError`。

    既定へ黙って戻さない（要件 REQ-002 §6.1.4）。
    """
    try:
        config = backend_config.load_dlid_settings(Path(root))
    except backend_config.BackendConfigError as error:
        raise TargetSpecError(list(error.errors)) from error
    return config.symlinks == backend_config.SYMLINKS_FOLLOW


def toc_key_of(spec: TargetSpec) -> str:
    """対象指定が示す[ToC 識別キー]。"""
    if spec.key is None:
        raise TargetSpecError(["対象指定に --key がない"])
    return spec.key


# 記録されたすべての[文書スコープ]の合算を使った実行の、結果と作業ファイルの名前。利用者は `--key all` を
# 指定できない（予約語）ので、実在のキーと衝突しない
ALL_SCOPES_LABEL = RESERVED_KEY


def label_of(spec: TargetSpec) -> str:
    """結果と作業ファイルの名前に使う文字列。キーがあればキー、記録されたすべての文書スコープの合算なら `all`。"""
    if spec.scopes:
        return ALL_SCOPES_LABEL
    return toc_key_of(spec)


def add_target_arguments(parser: argparse.ArgumentParser) -> None:
    """`--key` と対象指定の引数を登録する。組み合わせの検証は `parse_target_arguments` が行う。"""
    parser.add_argument("--key", default=None, help="[ToC 識別キー]")
    # 廃止した全件指定。拒否して案内を返すためだけに登録する
    parser.add_argument("--all", dest="all_targets", action="store_true")
    parser.add_argument("--paths", nargs="+", action="extend", default=None)
    parser.add_argument("--paths-json", default=None)
    parser.add_argument("--paths-file", default=None)
    parser.add_argument("--dirs", nargs="+", action="extend", default=None)
    parser.add_argument("--dirs-json", default=None)
    parser.add_argument("--exclude", nargs="+", action="extend", default=None)
    parser.add_argument("--exclude-json", default=None)
    parser.add_argument("--target-file", default=None)


def has_target_arguments(namespace: argparse.Namespace) -> bool:
    """`--key` 以外の対象指定の引数が 1 つでも渡されたか。

    廃止した `--all` と `--target-file` も、渡された対象指定として数える（`parse_namespace` が拒否・読取りする）。
    対象指定を受け取らなくてもよい操作（書き込まない[DLID]の発行）が、対象指定なしの実行を見分けるために使う。
    """
    return namespace.all_targets or any(
        getattr(namespace, name, None) is not None
        for name in (
            "target_file",
            "paths",
            "paths_json",
            "paths_file",
            "dirs",
            "dirs_json",
            "exclude",
            "exclude_json",
        )
    )


def parse_namespace(namespace: argparse.Namespace, root: str | Path) -> TargetSpec:
    """`add_target_arguments` で得た Namespace から `TargetSpec` を作る。

    `--target-file` があるときは、そのファイルの指定を使う。ほかの対象指定の引数（`--key` を含む）と
    併用した指定は拒否する（要件 D-063）。
    """
    target_file = getattr(namespace, "target_file", None)
    if target_file is not None:
        others = (
            namespace.key,
            namespace.paths,
            namespace.paths_json,
            namespace.paths_file,
            namespace.dirs,
            namespace.dirs_json,
            namespace.exclude,
            namespace.exclude_json,
        )
        if namespace.all_targets or any(value is not None for value in others):
            raise TargetSpecError(
                ["--target-file はほかの対象指定の引数（--key を含む）と併用できない"]
            )
        return load_target_file(target_file, root)
    return parse_target_arguments(
        root=root,
        key=namespace.key,
        all_targets=namespace.all_targets,
        paths=namespace.paths,
        paths_json=namespace.paths_json,
        paths_file=namespace.paths_file,
        dirs=namespace.dirs,
        dirs_json=namespace.dirs_json,
        exclude=namespace.exclude,
        exclude_json=namespace.exclude_json,
    )


def parse_target_arguments(
    *,
    root: str | Path,
    key: str | None = None,
    all_targets: bool = False,
    paths: list[str] | None = None,
    paths_json: str | None = None,
    paths_file: str | None = None,
    dirs: list[str] | None = None,
    dirs_json: str | None = None,
    exclude: list[str] | None = None,
    exclude_json: str | None = None,
) -> TargetSpec:
    """引数の組み合わせを DES-005 §2 の 1 に従って検証し、正規化した `TargetSpec` を返す。

    反する指定は `TargetSpecError` で拒否する。指定されなかった引数は `None` で渡す。対象の指定が無いとき
    （引数なしを含む）と、廃止した `all_targets` は、文書を読まずに拒否する。シンボリックリンクの扱いは、
    設定ファイルから読む。
    """
    root = os.path.abspath(root)
    has_target_spec = any(
        value is not None
        for value in (
            paths,
            paths_json,
            paths_file,
            dirs,
            dirs_json,
            exclude,
            exclude_json,
        )
    )

    errors = _check_combination(
        key=key,
        all_targets=all_targets,
        has_target_spec=has_target_spec,
        has_paths_file=paths_file is not None,
        has_paths_or_dirs=any(
            value is not None for value in (paths, paths_json, dirs, dirs_json)
        ),
        has_non_file_spec=any(
            value is not None
            for value in (paths, paths_json, dirs, dirs_json, exclude, exclude_json)
        ),
    )
    if errors:
        raise TargetSpecError(errors)

    follow_symlinks = load_follow_symlinks(root)
    path_items = list(paths or []) + _load_json_list(paths_json, "--paths-json")
    if paths_file is not None:
        path_items += load_string_list_file(paths_file, "--paths-file")
    dir_items = list(dirs or []) + _load_json_list(dirs_json, "--dirs-json")
    exclude_items = list(exclude or []) + _load_json_list(
        exclude_json, "--exclude-json"
    )

    if not path_items and not dir_items:
        raise TargetSpecError(
            [
                "--key に対する対象（--paths 系・--paths-file・--dirs 系）の要素が空である"
            ]
        )

    return TargetSpec(
        key=key,
        paths=_canonical(normalize_path(root, item) for item in path_items),
        dirs=_canonical(normalize_pattern(root, item) for item in dir_items),
        exclude=_canonical(normalize_pattern(root, item) for item in exclude_items),
        follow_symlinks=follow_symlinks,
    )


def load_target_file(path: str | Path, root: str | Path) -> TargetSpec:
    """対象指定ファイル（`TargetSpec.to_dict` の形の JSON）を読み、`TargetSpec` を返す（要件 D-063）。

    ファイルは doc-link の script が書く。呼び出し元が運ぶのはパスだけなので、別のファイルを渡された場合に
    備えて、内容は引数で渡した指定と同じ規則（`parse_target_arguments`）で検証し直す。読めないファイルと、
    受理できない内容は `TargetSpecError` で拒否する。
    """
    label = f"--target-file の内容 ({path})"
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise TargetSpecError([f"--target-file を読めない: {path}: {error}"]) from error
    data = _parse_json(text, "--target-file", path)
    if not isinstance(data, dict):
        raise TargetSpecError([f"{label} は対象指定のオブジェクトでなければならない"])

    key = data.get("key")
    lists = {
        name: _require_string_list(data.get(name, []), f"{label} の {name}")
        for name in ("paths", "dirs", "exclude")
    }
    mode = data.get("mode")
    if mode == _RETIRED_MODE_ALL:
        raise TargetSpecError(
            [f"{label} は廃止した全件モード（mode: all）である。{ALL_MODE_GUIDANCE}"]
        )
    if mode != MODE_TARGETS:
        raise TargetSpecError([f"{label} の mode が不正である: {mode!r}"])
    if not isinstance(key, str):
        raise TargetSpecError([f"{label} の key が文字列でない"])
    return parse_target_arguments(
        root=root,
        key=key,
        paths=lists["paths"] or None,
        dirs=lists["dirs"] or None,
        exclude=lists["exclude"] or None,
    )


def key_errors(key: str | None) -> list[str]:
    """`--key` の値を受理できない理由。受理できるときと、渡されていないときは空。"""
    if key == "":
        return ["--key が空である"]
    if key == RESERVED_KEY:
        return ["--key all は予約語なので指定できない"]
    return []


def _check_combination(
    *,
    key: str | None,
    all_targets: bool,
    has_target_spec: bool,
    has_paths_file: bool,
    has_paths_or_dirs: bool,
    has_non_file_spec: bool,
) -> list[str]:
    errors = []
    if all_targets:
        errors.append(f"--all は廃止した。{ALL_MODE_GUIDANCE}")
    if key is not None:
        errors.extend(key_errors(key))
        if not has_target_spec and not all_targets:
            errors.append(
                "--key を指定したが対象指定（--paths 系・--paths-file・--dirs 系）がない"
            )
    elif has_target_spec:
        errors.append(
            "対象指定（--paths 系・--paths-file・--dirs 系・--exclude 系）には --key が必要である"
        )
    elif not all_targets:
        errors.append(f"対象の指定がない。{ALL_MODE_GUIDANCE}")
    if has_paths_file and has_non_file_spec:
        errors.append("--paths-file はほかの対象指定と併用できない")
    if (
        key is not None
        and has_target_spec
        and not has_paths_file
        and not has_paths_or_dirs
    ):
        errors.append(
            "--key を指定したが対象（--paths 系・--paths-file・--dirs 系）がなく、--exclude 系だけである"
        )
    return errors


def _load_json_list(text: str | None, option: str) -> list[str]:
    if text is None:
        return []
    return _require_string_list(_parse_json(text, option), option)


def load_string_list_file(path: str, option: str) -> list[str]:
    """`option` が示すファイルから、JSON の文字列の配列を読む。読めない・形が違うときは `TargetSpecError`。"""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise TargetSpecError([f"{option} を読めない: {path}: {error}"]) from error
    value = _parse_json(text, option, path)
    return _require_string_list(value, f"{option} の内容 ({path})")


def _parse_json(text: str, subject: str, path: str | None = None) -> object:
    """JSON として読む。読めない入力は、すべて `TargetSpecError` で拒否する。

    不正な構文（`JSONDecodeError`）のほか、桁数が上限を超える整数（`ValueError`）と、深すぎる入れ子
    （`RecursionError`）も、利用者が渡した入力の誤りである。例外のまま漏らさず、拒否の JSON にする。
    """
    where = "" if path is None else f"{path}: "
    try:
        return json.loads(text)
    except (ValueError, RecursionError) as error:
        raise TargetSpecError(
            [f"{subject} が JSON として読めない: {where}{error}"]
        ) from error


def _require_string_list(value: object, label: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise TargetSpecError([f"{label} は文字列の配列でなければならない"])
    return value


def _canonical(items) -> tuple[str, ...]:
    """重複を除き、並べ替える。同じ指定は引数の順序によらず同じ形になる。"""
    return tuple(sorted(set(items)))


def normalize_path(root: str, raw: str) -> str:
    """NFC に揃え、`./` と、ルートの中に収まる `..` を解決したルート相対パス（`/` 区切り）を返す。

    ルートの外に出るパス・空のパスは `TargetSpecError` で拒否する。ルート自身は `.` で表す。
    """
    text = unicodedata.normalize("NFC", raw)
    if text == "":
        raise TargetSpecError(["空のパスは指定できない"])
    if os.path.isabs(text):
        # 文字列で比べるので、ルートも同じ形にそろえる
        relative = os.path.relpath(text, unicodedata.normalize("NFC", os.fspath(root)))
        if relative == ".." or relative.startswith(".." + os.sep):
            relative = _below_the_same_root(root, text) or relative
        text = relative
    normalized = os.path.normpath(text).replace(os.sep, "/")
    if normalized == ".." or normalized.startswith("../"):
        raise TargetSpecError(
            [f"プロジェクトルートの外に出るパスは指定できない: {raw}"]
        )
    return normalized


def _below_the_same_root(root: str, path_abs: str) -> str | None:
    """`path_abs` の途中に、`root` と同じディレクトリを別の表記で指す階層があれば、そこからの相対パス。

    大文字小文字だけが違う表記と、上の階層のシンボリックリンクを通る表記（`/tmp` と `/private/tmp` など）は、
    文字列で比べると、ルートの中のパスでも外と見える。
    """
    parts = os.path.normpath(path_abs).split(os.sep)
    for length in range(1, len(parts) + 1):
        above = os.sep.join(parts[:length]) or os.sep
        try:
            if os.path.samefile(above, root):
                return os.path.join(".", *parts[length:])
        except (OSError, ValueError):
            return None
    return None


def normalize_pattern(root: str, raw: str) -> str:
    """パターンまたはパスを正規化する。`normalize_path` と同じ規則を使う。"""
    return normalize_path(root, raw)


def is_markdown(path: str) -> bool:
    """拡張子 `.md` を大文字小文字を区別せずに Markdown とする。`.markdown` は含めない。"""
    return os.path.splitext(path)[1].lower() == ".md"


def _is_pattern(text: str) -> bool:
    return any(char in text for char in _WILDCARD_CHARS)


def _matches(pattern: str, parts: list[str]) -> bool:
    """パターン（またはパス）が、`parts` が表すパスまたはその祖先のパスに一致するか。

    - `/` を含まない要素は、どの階層の名前とも照合する。ワイルドカードを含まない要素は
      ディレクトリ名とだけ照合し、ファイル名とは照合しない
    - `/` を含む要素は、ルートからのパスと 1 階層ずつ照合し、一致したものの配下も一致とする。
      要素の `**` は、0 階層以上のディレクトリに一致する（`docs/**/design/` は `docs/design` と
      `docs/a/b/design` の両方に一致する）
    """
    if "/" not in pattern:
        names = parts if _is_pattern(pattern) else parts[:-1]
        return any(fnmatch.fnmatchcase(name, pattern) for name in names)
    return _match_prefix(pattern.split("/"), parts)


def _match_prefix(pattern_parts: list[str], parts: list[str]) -> bool:
    """パターンの要素を、パスの先頭から 1 階層ずつ照合する。照合し終えたあとの配下は、一致とする。

    要素が `**` のときは、0 階層以上のディレクトリに一致する。それ以外の要素は、1 階層の名前に
    `fnmatch` で一致する。
    """
    if not pattern_parts:
        return True
    head, rest = pattern_parts[0], pattern_parts[1:]
    if head == "**":
        return any(_match_prefix(rest, parts[skip:]) for skip in range(len(parts) + 1))
    if not parts:
        return False
    return fnmatch.fnmatchcase(parts[0], head) and _match_prefix(rest, parts[1:])


def _covers(head: str, part: str) -> bool:
    """除外の要素 `head` が、指定の要素 `part` に当たる名前のすべてに一致すると、文字列だけで言えるか。

    `part` のワイルドカードは名前ではないので、`head` のワイルドカードと `fnmatch` で照合しない。
    """
    if _is_pattern(part):
        return head in ("*", part)
    return fnmatch.fnmatchcase(part, head)


def _covers_whole(exclude: str, parts: list[str]) -> bool:
    """除外が、指定のパターン（`parts`）に一致するもののすべてに当たると、文字列だけで言えるか。

    対象が無かった理由を選ぶためだけに使う。対象にするかは、これで決めない。
    """
    if "/" not in exclude:
        # ワイルドカードの無い除外は、ファイル名と照合しない
        may_be_file = is_markdown(parts[-1]) and not _is_pattern(exclude)
        names = parts[:-1] if may_be_file else parts
        return any(_covers(exclude, name) for name in names if name != "**")
    if len(parts) == 1:
        # `/` を含まない指定は、どの階層の名前とも照合する
        parts = ["**", "*" if parts[0] == "**" else parts[0]]
    heads = exclude.split("/")

    def reach(positions: Iterable[int]) -> frozenset[int]:
        """照合し終えた要素の数。`**` は 0 階層にも一致するので、その次も含める。"""
        reached = set(positions)
        for position, head in enumerate(heads):
            if head == "**" and position in reached:
                reached.add(position + 1)
        return frozenset(reached)

    def step(positions: frozenset[int], part: str) -> frozenset[int]:
        return reach(
            position
            if position == len(heads) or heads[position] == "**"
            else position + 1
            for position in positions
            if position == len(heads)
            or heads[position] == "**"
            or _covers(heads[position], part)
        )

    # 指定の `**` は何階層にもなるので、階層の数ごとの照合の進み方を、新しいものが出なくなるまで集める
    cases = {reach([0])}
    for part in parts:
        if part != "**":
            cases = {step(positions, part) for positions in cases}
            continue
        added = cases
        while added:
            added = {step(positions, "*") for positions in added} - cases
            cases = cases | added
    return all(len(heads) in positions for positions in cases)


def has_fixed_excluded_dir(parts: Sequence[str]) -> bool:
    """`parts` に、固定の除外の名前があるか。ファイルのパスは、最後の要素（ファイル名）を除いて渡す。"""
    return any(name in FIXED_EXCLUDED_DIR_NAMES for name in parts)


def _dir_excluded(exclude: tuple[str, ...], dir_parts: list[str]) -> bool:
    """ディレクトリ（`dir_parts` が示す）が、除外のパターンに当たるか。当たるディレクトリへは入らない。

    `/` を含まないパターンは、ディレクトリのどの階層の名前とも照合する。`/` を含むパターンは、ルートからの
    パスと 1 階層ずつ照合し、一致したものの配下も一致とする。
    """
    for pattern in exclude:
        if "/" not in pattern:
            if any(fnmatch.fnmatchcase(name, pattern) for name in dir_parts):
                return True
        elif _match_prefix(pattern.split("/"), dir_parts):
            return True
    return False


class RealPaths:
    """実体のパスを、ディスク上の実際の名前で求める。

    `os.path.realpath` は、リンクに書かれた名前や、渡された名前をそのまま返す。大文字小文字を区別しない環境では、
    実際の名前と表記が違っても同じ実体に届くので、文字列で比べると、除外・循環・同じ実体の判定を誤る。
    求めた階層を覚えるので、1 回の処理の間だけ使う。
    """

    def __init__(self, root: str) -> None:
        self._actual: dict[str, str] = {}
        self._names: dict[str, list[str]] = {}
        self._given_root = root
        self._root: str | None = None

    def path(self, path_abs: str) -> str:
        """実体の絶対パス。"""
        return self._to_actual(os.path.realpath(path_abs))

    def parts(self, path_abs: str) -> list[str] | None:
        """実体がプロジェクトの中にあるとき、そのルート相対パスの要素（NFC）。外にあるときは `None`。"""
        real = self.path(path_abs)
        if self._root is None:
            self._root = self.path(self._given_root)
        if real == self._root:
            return []
        prefix = self._root.rstrip(os.sep) + os.sep
        if not real.startswith(prefix):
            return None
        return unicodedata.normalize("NFC", real[len(prefix) :]).split(os.sep)

    def spelled(self, relative: str) -> str:
        """ルート相対のパスの各階層を、実際の名前にそろえる。リンクは、リンクの名前のままにする。

        一覧に当たる名前が無い階層は、渡されたままにする。
        """
        above = self._given_root
        names = []
        for part in relative.split("/"):
            name = part if part == "." else self._actual_name(above, part)
            names.append(unicodedata.normalize("NFC", name))
            above = os.path.join(above, name)
        return "/".join(names)

    def _to_actual(self, real: str) -> str:
        if real in self._actual:
            return self._actual[real]
        parent, name = os.path.split(real)
        actual = real
        if name:
            parent = self._to_actual(parent)
            actual = os.path.join(parent, self._actual_name(parent, name))
        self._actual[real] = actual
        return actual

    def _actual_name(self, parent: str, name: str) -> str:
        """`parent` の一覧にある、`name` の実際の名前。一覧を得られない・当たる名前が無いときは、`name` のまま。"""
        names = self._names_in(parent)
        if name in names:
            return name
        for candidate in names:
            if fold_name(candidate) == fold_name(name) and _is_same_entity(
                os.path.join(parent, candidate), os.path.join(parent, name)
            ):
                return candidate
        return name

    def _names_in(self, directory: str) -> list[str]:
        if directory not in self._names:
            try:
                self._names[directory] = os.listdir(directory)
            except (OSError, ValueError):
                self._names[directory] = []
        return self._names[directory]


def fold_name(name: str) -> str:
    """大文字小文字と、Unicode の正規化の違いを除いて比べるための形。"""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).casefold())


def _is_same_entity(left: str, right: str) -> bool:
    try:
        return os.path.samestat(os.lstat(left), os.lstat(right))
    except OSError:
        return False


@dataclass(frozen=True)
class UnreadableDirectory:
    """読めなかったディレクトリ（ルート相対のパス）と、その原因。

    指す先を調べられないシンボリックリンクは、そのリンクのパスで表す（ディレクトリかファイルかも分からない）。
    """

    path: str
    cause: OSError


def means_absent(error: OSError) -> bool:
    """そこに何も無いことを示す失敗か。指す先の無いリンクと、自分自身へ戻るだけのリンクを含む。"""
    return error.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP)


KIND_DIR = "dir"
KIND_FILE = "file"
_KIND_OTHER = "other"


@dataclass(frozen=True)
class Place:
    """たどっている場所。`parts` はたどったパス、`real_parts` は実体のパス（どちらもルート相対・NFC）。

    `real_parts` は、実体がプロジェクトの外にあるとき `None`。
    """

    path_abs: str
    parts: tuple[str, ...]
    real_parts: tuple[str, ...] | None

    @property
    def relative(self) -> str:
        return "/".join(self.parts) or "."


@dataclass(frozen=True)
class Examined:
    """場所の状態。`kinds` は、ありうる種類（空なら何も無い）。`error` は、確かめられなかった原因。

    `entity` は、実体を見分ける番号。確かめられなかったときは `None`。
    """

    kinds: frozenset[str]
    is_link: bool = False
    error: OSError | None = None
    entity: tuple[int, int] | None = None


class Tree:
    """プロジェクトルートから、名前を 1 つずつたどり、場所の種類と実体を調べる。

    見た結果を覚えるので、1 回の処理の間だけ使う。
    """

    def __init__(self, root: str) -> None:
        self._real_paths = RealPaths(root)
        self.start = Place(root, (), ())
        self._entries: dict[str, dict[str, tuple[bool, bool]] | None] = {}

    def enter(self, above: Place, name: str) -> Place:
        path_abs = os.path.join(above.path_abs, name)
        nfc_name = unicodedata.normalize("NFC", name)
        parts = (*above.parts, nfc_name)
        # 実体が外にある場所の下からは、リンクでない階層を通って、中へ戻ることがある
        if above.real_parts is None or os.path.islink(path_abs):
            real_parts = self._real_paths.parts(path_abs)
            return Place(
                path_abs,
                parts,
                None if real_parts is None else tuple(real_parts),
            )
        return Place(
            path_abs,
            parts,
            (*above.real_parts, nfc_name),
        )

    def examine(self, place: Place) -> Examined:
        """種類を確かめる。確かめられないときは、一覧とともに得られる種類から、ありうるものを返す。"""
        try:
            status = os.stat(place.path_abs)
        except OSError as error:
            if means_absent(error):
                return Examined(frozenset())
            return self._guess(place, error)
        kind = _KIND_OTHER
        if stat.S_ISDIR(status.st_mode):
            kind = KIND_DIR
        elif stat.S_ISREG(status.st_mode):
            kind = KIND_FILE
        return Examined(
            frozenset({kind}),
            os.path.islink(place.path_abs),
            entity=(status.st_dev, status.st_ino),
        )

    def _guess(self, place: Place, error: OSError) -> Examined:
        unknown = frozenset({KIND_DIR, KIND_FILE})
        entries = self._entries_in(os.path.dirname(place.path_abs))
        if entries is None:
            return Examined(unknown, error=error)
        if place.parts[-1] not in entries:
            return Examined(frozenset())
        is_link, is_dir = entries[place.parts[-1]]
        if is_link:
            return Examined(unknown, True, error)
        return Examined(frozenset({KIND_DIR if is_dir else KIND_FILE}), error=error)

    def _entries_in(self, directory: str) -> dict[str, tuple[bool, bool]] | None:
        """一覧とともに得られる、名前ごとの種類（リンクか、ディレクトリか）。得られなければ `None`。"""
        if directory not in self._entries:
            try:
                with os.scandir(directory) as entries:
                    self._entries[directory] = {
                        unicodedata.normalize("NFC", entry.name): (
                            entry.is_symlink(),
                            entry.is_dir(follow_symlinks=False),
                        )
                        for entry in entries
                    }
            except OSError:
                self._entries[directory] = None
        return self._entries[directory]

    @staticmethod
    def obstacle(place: Place, examined: Examined) -> UnreadableDirectory:
        """確かめることを妨げているもの。リンクならそのリンク、それ以外は、中へ入れない親のディレクトリ。"""
        relative = place.relative
        # 中へ入れないディレクトリの中のリンクは、リンクとしても調べられない。妨げているのは親である
        if not os.path.islink(place.path_abs):
            relative = "/".join(place.parts[:-1]) or "."
        return UnreadableDirectory(relative, examined.error)


@dataclass(frozen=True)
class PathRules:
    """1 つの場所を対象にしない理由を決める規則。名指しも走査も、この規則だけで決める。

    - `exclude`: 利用者の除外。たどったパスと、実体がプロジェクトの中にあるときはその実体のパスに照合する
    - `respelled`: 指定に書かれた表記と、実際の名前の組。書かれた表記に当たる除外も、除外とする
    - `follow_symlinks`: 偽のときは、リンクを対象にしない
    - `enter_outside`: 偽のときは、実体がプロジェクトルートの外にあるものを対象にしない
    """

    exclude: tuple[str, ...] = ()
    follow_symlinks: bool = False
    enter_outside: bool = True
    respelled: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = ()

    def reason(self, place: Place, kind: str, is_link: bool) -> str | None:
        """この階層で、対象から外れる理由。上の階層は、すでに外れていないものとする。"""
        is_dir = kind == KIND_DIR
        if is_dir and place.parts[-1] in FIXED_EXCLUDED_DIR_NAMES:
            return PROBLEM_FIXED_EXCLUDED
        if is_link and not self.follow_symlinks:
            return PROBLEM_SYMLINK_SKIPPED
        real_parts = place.real_parts
        if real_parts is None:
            if not self.enter_outside:
                return PROBLEM_OUTSIDE_LINK
        elif has_fixed_excluded_dir(real_parts if is_dir else real_parts[:-1]):
            return PROBLEM_FIXED_EXCLUDED
        if self._is_excluded_by_user(place, is_dir):
            return PROBLEM_EXCLUDED
        return None

    def excludes_whole(self, pattern: str) -> bool:
        """指定のパターンに一致するもののすべてが利用者の除外に当たると、走査しなくても言えるか。"""
        return any(
            _covers_whole(entry, list(path))
            for path in self._spellings([tuple(pattern.split("/"))])
            for entry in self.exclude
        )

    def _is_excluded_by_user(self, place: Place, is_dir: bool) -> bool:
        if not self.exclude:
            return False
        paths = [place.parts]
        if place.real_parts is not None and place.real_parts != place.parts:
            paths.append(place.real_parts)
        return any(
            _dir_excluded(self.exclude, list(path))
            if is_dir
            else any(_matches(pattern, list(path)) for pattern in self.exclude)
            for path in self._spellings(paths)
        )

    def _spellings(self, paths: list[tuple[str, ...]]) -> list[tuple[str, ...]]:
        """`paths` と、それを指定に書かれた表記で表したもの。"""
        return paths + [
            (*written, *path[len(actual) :])
            for written, actual in self.respelled
            for path in paths
            if path[: len(actual)] == actual
        ]


def _is_possible_name(name: str) -> bool:
    """OS が受け付ける名前か。受け付けない文字（NUL など）を含む名前のものは、ありえない。"""
    try:
        return b"\0" not in os.fsencode(name)
    except UnicodeEncodeError:
        return False


@dataclass(frozen=True)
class Located:
    """名指しされた場所の判断。`reason` が `None` なら対象にする。

    `reason` が `PROBLEM_UNREADABLE` のときは、`obstacle` に、確かめることを妨げているものを持つ。
    `above` は、対象にするとき、ルートからその場所までに通った実体。同じ実体を 2 度通っていれば空にする。
    """

    place: Place
    reason: str | None = None
    obstacle: UnreadableDirectory | None = None
    above: frozenset[tuple[int, int] | None] = frozenset()


def locate(tree: Tree, rules: PathRules, names: Sequence[str], kind: str) -> Located:
    """名指しされた 1 つの場所を、対象にするかを決める。`kind` は、名指しされた種類（ファイルなら Markdown）。

    理由は、次の順で最初に当たるものとする。読めないことは、ほかの理由で決まらないときだけ理由にする。

    1. 何も無い 2. 種類が違う（Markdown でない） 3. パスに固定の除外の名前がある
    4. 上の階層から見て、最初に規則（`PathRules`）に当たったもの 5. 途中か、その場所を確かめられない
    """
    if not all(_is_possible_name(name) for name in names):
        return Located(tree.start, PROBLEM_MISSING)
    place = tree.start
    passed = [tree.examine(place).entity]
    reason = None
    obstacle = None
    wrong_kind = PROBLEM_NOT_DIRECTORY if kind == KIND_DIR else PROBLEM_NOT_MARKDOWN
    for index, name in enumerate(names):
        is_last = index == len(names) - 1
        wanted = kind if is_last else KIND_DIR
        place = tree.enter(place, name)
        examined = Examined(frozenset({wanted}))
        if obstacle is None:
            examined = tree.examine(place)
            passed.append(examined.entity)
            if examined.error is not None:
                obstacle = tree.obstacle(place, examined)
        if not examined.kinds or (not is_last and KIND_DIR not in examined.kinds):
            return Located(place, PROBLEM_MISSING)
        if wanted not in examined.kinds:
            return Located(place, wrong_kind)
        if reason is None:
            reason = rules.reason(place, wanted, examined.is_link)
    if kind == KIND_FILE and not is_markdown(place.relative):
        return Located(place, wrong_kind)
    if has_fixed_excluded_dir(place.parts if kind == KIND_DIR else place.parts[:-1]):
        return Located(place, PROBLEM_FIXED_EXCLUDED)
    if reason is not None:
        return Located(place, reason)
    if obstacle is not None:
        return Located(place, PROBLEM_UNREADABLE, obstacle)
    above = frozenset(passed)
    return Located(place, above=above if len(above) == len(passed) else frozenset())


@dataclass
class Walked:
    """走査の結果。パスは、ルート相対・`/` 区切り・NFC。

    `excluded` は、利用者の除外に当たったディレクトリと Markdown、`fixed_excluded` は、固定の除外の名前の
    ディレクトリ（どちらも、その配下は載せない）。`unreadable` の配下の文書は、どこにも入っていない。
    """

    dirs: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    excluded: list[str] = field(default_factory=list)
    fixed_excluded: list[str] = field(default_factory=list)
    unreadable: list[UnreadableDirectory] = field(default_factory=list)


def walk(
    tree: Tree,
    rules: PathRules,
    start: Place | None = None,
    pattern: str | None = None,
    above: frozenset[tuple[int, int] | None] = frozenset(),
) -> Walked:
    """`start`（既定はプロジェクトルート）の配下から、対象にするディレクトリと Markdown を集める。

    - 1 つの場所を対象にするかは、名指しと同じ規則（`PathRules`）で決める。対象にしないディレクトリへは入らない
    - 祖先と同じ実体へ戻るリンクには入らない。循環を避けるためである。`above` は、祖先として加える実体
    - 確かめられないものは、対象でありうるときだけ `unreadable` に載せる（黙って空として扱わない。配下の文書は
      一覧に入らないので、呼び出し側が判定できるようにする）
    - `pattern` は、呼び出し側が一覧を絞るパターン。当たるものがありえない所を、`unreadable` に載せないために使う。
      一覧は絞らない
    """
    walked = Walked()
    noted: set[str] = set()

    def may_match(place: Place, kind: str) -> bool:
        if pattern is None:
            return True
        if kind == KIND_DIR:
            return _may_match_below(pattern, list(place.parts))
        return _matches(pattern, list(place.parts))

    def note(unreadable: UnreadableDirectory) -> None:
        if unreadable.path not in noted:
            noted.add(unreadable.path)
            walked.unreadable.append(unreadable)

    def visit(directory: Place, ancestors: frozenset[tuple[int, int] | None]) -> None:
        try:
            names = sorted(os.listdir(directory.path_abs))
        except OSError as error:
            if may_match(directory, KIND_DIR):
                note(UnreadableDirectory(directory.relative, error))
            return
        for name in names:
            place = tree.enter(directory, name)
            examined = tree.examine(place)
            for kind in sorted(examined.kinds & {KIND_DIR, KIND_FILE}):
                if kind == KIND_FILE and not is_markdown(name):
                    continue
                reason = rules.reason(place, kind, examined.is_link)
                if examined.error is not None:
                    if reason is None and may_match(place, kind):
                        note(tree.obstacle(place, examined))
                elif reason is not None:
                    if reason == PROBLEM_EXCLUDED:
                        walked.excluded.append(place.relative)
                    elif place.parts[-1] in FIXED_EXCLUDED_DIR_NAMES:
                        walked.fixed_excluded.append(place.relative)
                elif kind == KIND_FILE:
                    walked.files.append(place.relative)
                elif examined.entity not in ancestors:
                    walked.dirs.append(place.relative)
                    visit(place, ancestors | {examined.entity})

    start = start or tree.start
    visit(start, above | {tree.examine(start).entity})
    return walked


def _may_match_below(pattern: str, parts: list[str]) -> bool:
    """パターンが、`parts` のパスか、その配下のどこかに一致しうるか。"""
    if "/" not in pattern:
        return True
    for head, part in zip(pattern.split("/"), parts):
        if head == "**":
            return True
        if not fnmatch.fnmatchcase(part, head):
            return False
    return True


def expand(spec: TargetSpec, root: str | Path) -> Expansion:
    """正規化した指定を Markdown ファイルの一覧（ルート相対パス、ソート済み）へ展開する。

    対象は、`paths` と `dirs` が示す文書から、除外（`exclude` と固定の除外）を引いた集合に限る。除外は、
    直接指定にもディレクトリ指定にも優先する。指定の外のディレクトリは、パターンの照合のためにも、
    除外に当たるディレクトリの中は走査しない。

    存在しないパス・Markdown でないパスなどは `problems` に報告し、残りの処理を続ける。
    指定のパスまでの途中と走査中に、読めなかったディレクトリ（権限不足など）も、`problems`（`unreadable`）に報告する。配下の文書は
    一覧に入らないので、呼び出し側は、一覧が完全でないものとして扱う（対象離脱や空として扱わない）。
    同じ実体（シンボリックリンクの先を含む）は、辞書順で先のパス 1 つだけ数える。
    指定の名前が、実際の名前と大文字小文字だけ違うときは、警告して、実際の名前のパスで扱う。
    """
    root = os.path.abspath(root)
    if spec.scopes:
        return _expand_scopes(spec.scopes, root)
    result = Expansion()
    tree = Tree(root)
    spec, respelled = _with_actual_names(root, spec, result)
    rules = PathRules(
        spec.exclude, follow_symlinks=spec.follow_symlinks, respelled=respelled
    )
    found: set[str] = set()
    unreadable: set[str] = set()

    def located(entry: str, kind: str) -> Place | None:
        parts = [] if entry == "." else entry.split("/")
        judged = locate(tree, rules, parts, kind)
        if judged.obstacle is not None:
            unreadable.add(judged.obstacle.path)
        elif judged.reason is not None:
            result.problems.append(Problem(entry, judged.reason))
        return judged.place if judged.reason is None else None

    for path in spec.paths:
        if located(path, KIND_FILE) is not None:
            found.add(path)
    for entry in spec.dirs:
        if _is_pattern(entry):
            walked = _expand_pattern(tree, rules, entry, result)
        else:
            place = located(entry, KIND_DIR)
            walked = Walked() if place is None else walk(tree, rules, place)
        found.update(walked.files)
        unreadable.update(blocked.path for blocked in walked.unreadable)
    for path in sorted(unreadable):
        result.problems.append(Problem(path, PROBLEM_UNREADABLE))

    result.files = dedupe_by_entity(root, sorted(found))
    _add_warnings(found, result)
    return result


def _expand_pattern(
    tree: Tree, rules: PathRules, pattern: str, result: Expansion
) -> Walked:
    """パターンに一致するものへ絞った走査の結果。対象が無いときは、その理由を報告する。

    ワイルドカードより上の階層は、名指しされたディレクトリなので、名指しと同じに判断する。
    """
    names = list(
        itertools.takewhile(lambda part: not _is_pattern(part), pattern.split("/"))
    )
    judged = locate(tree, rules, names, KIND_DIR)
    walked = Walked()
    if judged.obstacle is not None:
        walked.unreadable.append(judged.obstacle)
    elif judged.reason is None:
        walked = walk(tree, rules, judged.place, pattern, judged.above)

    def matched(paths: Iterable[str]) -> list[str]:
        return [path for path in paths if _matches(pattern, path.split("/"))]

    files = matched(walked.files)
    # `docs/**` は `docs` にも一致する。ルートは名前を持たないので、どのパターンにも一致しない
    named = [judged.place.relative] if names and judged.reason is None else []
    if files or matched([*named, *walked.dirs]):
        return Walked(files=files, unreadable=walked.unreadable)

    reason = None
    unreadable = walked.unreadable
    if judged.reason in (PROBLEM_FIXED_EXCLUDED, PROBLEM_SYMLINK_SKIPPED):
        reason = judged.reason
    elif _names_fixed_excluded(pattern, walked.fixed_excluded):
        reason = PROBLEM_FIXED_EXCLUDED
    elif judged.reason == PROBLEM_EXCLUDED or rules.excludes_whole(pattern):
        # 利用者が除外したものは、指定の失敗（一致なし）にしない。読めない所があっても、理由は変わらない
        reason = PROBLEM_EXCLUDED
        unreadable = []
    elif not unreadable:
        # 読めない所があれば、一致するものが無いとは言えない
        reason = PROBLEM_EXCLUDED if matched(walked.excluded) else PROBLEM_NO_MATCH
    if reason is not None:
        result.problems.append(Problem(pattern, reason))
    return Walked(unreadable=unreadable)


def _names_fixed_excluded(pattern: str, directories: list[str]) -> bool:
    """パターンに書かれた固定の除外の名前が、`directories`（走査で見つけた固定の除外）のどれかを指すか。

    ワイルドカードが当たっただけのものは、走査で見つけたものと同じに、報告しない。
    """
    parts = pattern.split("/")
    return any(
        _matches("/".join(parts[: index + 1]), directory.split("/"))
        for index, part in enumerate(parts)
        if index and part in FIXED_EXCLUDED_DIR_NAMES
        for directory in directories
        if directory.rsplit("/", 1)[-1] == part
    )


def _with_actual_names(
    root: str, spec: TargetSpec, result: Expansion
) -> tuple[TargetSpec, tuple[tuple[tuple[str, ...], tuple[str, ...]], ...]]:
    """指定に書かれたパスを、実際の名前にそろえる。違っていたものは警告し、書かれた表記との組を返す。

    違う表記のまま対象にすると、大文字小文字を区別する環境では、記録したパスで文書に届かない。ここで 1 度そろえ、
    後の処理は、実際の名前で書かれた指定と同じに扱う。

    - `paths` は、どの文字を含んでも、ファイルのパスである。`dirs` と `exclude` のうち `/` を含むものは、ルートからの
      パスなので、ワイルドカードより上の階層をそろえる
    - `/` を含まない `exclude` は、名前の照合なので、書かれたままにする
    """
    real_paths = RealPaths(root)
    respelled = []

    def actual(entry: str, is_path: bool) -> str:
        parts = entry.split("/")
        literal = len(parts)
        if not is_path:
            literal = next(
                (index for index, part in enumerate(parts) if _is_pattern(part)),
                literal,
            )
        if literal == 0:
            return entry
        above = real_paths.spelled("/".join(parts[:literal])).split("/")
        spelled = "/".join([*above, *parts[literal:]])
        if spelled != entry:
            result.warnings.append(_case_warning([entry, spelled]))
            respelled.append((tuple(parts[:literal]), tuple(above)))
        return spelled

    exclude = [
        actual(pattern, is_path=False) if "/" in pattern else pattern
        for pattern in spec.exclude
    ]
    respelled.clear()
    paths = [actual(path, is_path=True) for path in spec.paths]
    dirs = [actual(entry, is_path=False) for entry in spec.dirs]
    return replace(
        spec,
        paths=tuple(dict.fromkeys(paths)),
        dirs=tuple(dict.fromkeys(dirs)),
        exclude=tuple(dict.fromkeys([*spec.exclude, *exclude])),
    ), tuple(respelled)


class PathMembership:
    """1 つの指定の示す範囲に、パスがあるかを決める（DES-016 §4.2 の「文書の体系の中にあるか」）。

    シンボリックリンクの無い文書では、`expand` の一覧に入るかと一致する。`expand` で代えないのは、同じ実体のほかの
    パスと、`skip` のときのリンクが、一覧に入らないためである。

    - 指定の表記は、`expand` と同じに実際の名前へそろえる。記録は書かれた表記のまま保存されるので、そろえないと、
      索引に入る文書を範囲の外とする
    - パスだけで決める。リンクかどうか（`follow_symlinks`）と、実在するかは見ない。リンクの実体のパスに当たる
      除外は適用しない
    """

    def __init__(self, root: str | Path, spec: TargetSpec) -> None:
        if spec.scopes:
            raise ValueError("合算した指定は受け取らない。指定を 1 つずつ渡す")
        self._root = os.path.abspath(root)
        spec, respelled = _with_actual_names(self._root, spec, Expansion())
        self._paths = frozenset(spec.paths)
        self._dirs = spec.dirs
        self._rules = PathRules(spec.exclude, respelled=respelled)

    def contains(self, path: str) -> bool:
        """`path` は、実際の名前で表した、ルート相対のパス（`expand` や `markdown_files` の一覧と同じ形）。"""
        parts = path.split("/")
        named = path in self._paths or any(
            self._is_below(entry, parts) for entry in self._dirs
        )
        return named and is_markdown(path) and not self._is_excluded(parts)

    @staticmethod
    def _is_below(entry: str, parts: list[str]) -> bool:
        if _is_pattern(entry):
            return _matches(entry, parts)
        above = [] if entry == "." else entry.split("/")
        return len(parts) > len(above) and parts[: len(above)] == above

    def _is_excluded(self, parts: list[str]) -> bool:
        """上の階層から順に、リンクでない場所として、対象の展開と同じ規則を当てる。"""
        for length in range(1, len(parts) + 1):
            names = tuple(parts[:length])
            place = Place(os.path.join(self._root, *names), names, names)
            kind = KIND_FILE if length == len(parts) else KIND_DIR
            if self._rules.reason(place, kind, is_link=False) is not None:
                return True
        return False


def _expand_scopes(scopes: tuple[TargetSpec, ...], root: str) -> Expansion:
    """各[文書スコープ]を、自分の除外で展開し、文書の和集合にする。

    除外は、スコープごとに自分の範囲にだけ効く（あるスコープの除外が、別のスコープの文書を外さない）。
    和集合に入った文書については、別のスコープの除外で報告された問題を残さない。
    """
    files: set[str] = set()
    problems: dict[tuple[str, str], Problem] = {}
    warnings: set[str] = set()
    for scope in scopes:
        part = expand(scope, root)
        files.update(part.files)
        warnings.update(part.warnings)
        for problem in part.problems:
            problems[(problem.path, problem.reason)] = problem
    merged = Expansion()
    merged.files = dedupe_by_entity(root, sorted(files))
    merged.problems = [
        problems[key]
        for key in sorted(problems)
        if not (key[1] == PROBLEM_EXCLUDED and key[0] in files)
    ]
    # 表記の違いは、別々のスコープの間にもある
    _add_warnings(files, merged)
    merged.warnings = sorted(warnings.union(merged.warnings))
    return merged


def dedupe_by_entity(root: str, files: list[str]) -> list[str]:
    """同じ実体（シンボリックリンクの先を含む）は、入力の順で先のパス 1 つだけ残す。"""
    real_paths = RealPaths(os.path.abspath(root))
    seen: set[str] = set()
    unique = []
    for file in files:
        real = real_paths.path(os.path.join(root, file))
        if real in seen:
            continue
        seen.add(real)
        unique.append(file)
    return unique


def _add_warnings(candidates: set[str], result: Expansion) -> None:
    folded: dict[str, list[str]] = {}
    for file in sorted(candidates):
        folded.setdefault(file.casefold(), []).append(file)
    for variants in folded.values():
        if len(variants) > 1:
            result.warnings.append(_case_warning(variants))


def _case_warning(variants: list[str]) -> str:
    return "大文字小文字だけが異なるパスがある: " + ", ".join(variants)
