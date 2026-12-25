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

読み書きの範囲（要件 REQ-002 §6.1）

- doc-link が読み書きする文書は、呼び出し側が明示した対象（`--paths`・`--dirs`）から除外（`--exclude` と固定の除外）を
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
import fnmatch
import json
import os
import unicodedata
from dataclasses import dataclass, field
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

    def to_dict(self) -> dict:
        return {
            "files": list(self.files),
            "problems": [problem.to_dict() for problem in self.problems],
            "warnings": list(self.warnings),
        }


def load_follow_symlinks(root: str | Path) -> bool:
    """設定（`.doc-link/config.json` の `symlinks`）が `follow` か。読めない・値が不正なときは `TargetSpecError`。

    既定へ黙って戻さない（要件 REQ-002 §6.1.4）。
    """
    try:
        config = backend_config.load(Path(root))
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
        has_exclude=exclude is not None or exclude_json is not None,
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


def _check_combination(
    *,
    key: str | None,
    all_targets: bool,
    has_target_spec: bool,
    has_paths_file: bool,
    has_paths_or_dirs: bool,
    has_exclude: bool,
    has_non_file_spec: bool,
) -> list[str]:
    errors = []
    if all_targets:
        errors.append(f"--all は廃止した。{ALL_MODE_GUIDANCE}")
    if key is not None:
        if key == "":
            errors.append("--key が空である")
        if key == RESERVED_KEY:
            errors.append("--key all は予約語なので指定できない")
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
        text = os.path.relpath(text, root)
    normalized = os.path.normpath(text).replace(os.sep, "/")
    if normalized == ".." or normalized.startswith("../"):
        raise TargetSpecError(
            [f"プロジェクトルートの外に出るパスは指定できない: {raw}"]
        )
    return normalized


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


def _has_fixed_excluded_dir(parts: list[str]) -> bool:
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


def _real_parts(real_root: str, path_abs: str) -> list[str] | None:
    """`path_abs` の実体がプロジェクトの中にあるとき、そのルート相対パスの要素。外にあるときは `None`。"""
    real = os.path.realpath(path_abs)
    if real == real_root:
        return []
    prefix = real_root + os.sep
    if not real.startswith(prefix):
        return None
    return [
        unicodedata.normalize("NFC", part) for part in real[len(prefix) :].split(os.sep)
    ]


def _walk(
    root: str,
    start: str,
    unreadable: list[str] | None = None,
    exclude: tuple[str, ...] = (),
    follow_symlinks: bool = False,
) -> tuple[list[str], list[str]]:
    """`start`（ルート相対）の配下を走査する。戻り値は（ディレクトリの一覧、Markdown ファイルの一覧）。

    - 固定の除外に挙げた名前のディレクトリと、`exclude` に当たるディレクトリへは入らない
    - シンボリックリンクは、`follow_symlinks` が偽のとき、ファイルもディレクトリも黙って飛ばす。
      真のときはたどり、リンクのパスと、実体がプロジェクトの中にあるときはその実体のパスの両方に、
      固定の除外と `exclude` を適用する。循環するリンクは祖先に戻る分だけ打ち切る
    - 読めなかったディレクトリ（権限不足など）は、`unreadable` が渡されたときにそのパスを追加する
      （黙って空として扱わない。配下の文書は一覧に入らないので、呼び出し側が判定できるようにする）
    """
    dirs: list[str] = []
    files: list[str] = []
    start_abs = root if start == "." else os.path.join(root, start)
    real_root = os.path.realpath(root)

    def real_excluded(entry_abs: str, is_dir: bool) -> bool:
        parts = _real_parts(real_root, entry_abs)
        if parts is None:
            return False
        if _has_fixed_excluded_dir(parts if is_dir else parts[:-1]):
            return True
        if is_dir:
            return _dir_excluded(exclude, parts)
        return any(_matches(pattern, parts) for pattern in exclude)

    def visit(directory_abs: str, relative: str, ancestors: frozenset[str]) -> None:
        try:
            entries = sorted(os.listdir(directory_abs))
        except OSError:
            if unreadable is not None:
                unreadable.append(relative)
            return
        for name in entries:
            entry_abs = os.path.join(directory_abs, name)
            is_link = os.path.islink(entry_abs)
            if is_link and not follow_symlinks:
                continue
            nfc_name = unicodedata.normalize("NFC", name)
            entry_rel = nfc_name if relative == "." else f"{relative}/{nfc_name}"
            if os.path.isdir(entry_abs):
                if name in FIXED_EXCLUDED_DIR_NAMES:
                    continue
                if _dir_excluded(exclude, entry_rel.split("/")):
                    continue
                if is_link and real_excluded(entry_abs, True):
                    continue
                real = os.path.realpath(entry_abs)
                if real in ancestors:
                    continue
                dirs.append(entry_rel)
                visit(entry_abs, entry_rel, ancestors | {real})
            elif os.path.isfile(entry_abs) and is_markdown(name):
                if is_link and real_excluded(entry_abs, False):
                    continue
                files.append(entry_rel)

    visit(start_abs, start, frozenset({os.path.realpath(start_abs)}))
    return dirs, files


def expand(spec: TargetSpec, root: str | Path) -> Expansion:
    """正規化した指定を Markdown ファイルの一覧（ルート相対パス、ソート済み）へ展開する。

    対象は、`paths` と `dirs` が示す文書から、除外（`exclude` と固定の除外）を引いた集合に限る。除外は、
    直接指定にもディレクトリ指定にも優先する。指定の外のディレクトリは、パターンの照合のためにも、
    除外に当たるディレクトリの中は走査しない。

    存在しないパス・Markdown でないパスなどは `problems` に報告し、残りの処理を続ける。
    走査中に読めなかったディレクトリ（権限不足など）も、`problems`（`unreadable`）に報告する。配下の文書は
    一覧に入らないので、呼び出し側は、一覧が完全でないものとして扱う（対象離脱や空として扱わない）。
    同じ実体（シンボリックリンクの先を含む）は、辞書順で先のパス 1 つだけ数える。
    """
    root = os.path.abspath(root)
    if spec.scopes:
        return _expand_scopes(spec.scopes, root)
    result = Expansion()
    candidates: set[str] = set()
    unreadable: list[str] = []

    for path in spec.paths:
        _add_direct_path(root, path, spec, candidates, result)
    for entry in spec.dirs:
        _add_dir_entry(root, entry, spec, candidates, result, unreadable)
    for path in sorted(set(unreadable)):
        result.problems.append(Problem(path, PROBLEM_UNREADABLE))

    candidates = _apply_exclude(root, spec, candidates, result)
    result.files = dedupe_by_entity(root, sorted(candidates))
    _add_warnings(candidates, result)
    return result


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
    merged.warnings = sorted(warnings)
    return merged


def _symlink_component(root: str, parts: list[str]) -> bool:
    """ルート相対パスの途中の階層（最後の要素を含む）に、シンボリックリンクがあるか。"""
    current = root
    for part in parts:
        current = os.path.join(current, part)
        if os.path.islink(current):
            return True
    return False


def _add_direct_path(
    root: str, path: str, spec: TargetSpec, candidates: set[str], result: Expansion
) -> None:
    absolute = os.path.join(root, path)
    parts = path.split("/")
    if not os.path.exists(absolute):
        result.problems.append(Problem(path, PROBLEM_MISSING))
    elif not os.path.isfile(absolute) or not is_markdown(path):
        result.problems.append(Problem(path, PROBLEM_NOT_MARKDOWN))
    elif _has_fixed_excluded_dir(parts[:-1]):
        result.problems.append(Problem(path, PROBLEM_FIXED_EXCLUDED))
    elif not spec.follow_symlinks and _symlink_component(root, parts):
        result.problems.append(Problem(path, PROBLEM_SYMLINK_SKIPPED))
    else:
        candidates.add(path)


def _add_dir_entry(
    root: str,
    entry: str,
    spec: TargetSpec,
    candidates: set[str],
    result: Expansion,
    unreadable: list[str],
) -> None:
    if _is_pattern(entry):
        # 利用者が除外したものは、指定の失敗（一致なし）にしない。直接指定のディレクトリと同じ扱いにする
        if _dir_excluded(spec.exclude, entry.split("/")):
            result.problems.append(Problem(entry, PROBLEM_EXCLUDED))
            return
        dirs, files = _walk(root, ".", unreadable, spec.exclude, spec.follow_symlinks)
        matched = False
        for directory in dirs:
            if _matches(entry, directory.split("/")):
                matched = True
        for file in files:
            if _matches(entry, file.split("/")):
                matched = True
                candidates.add(file)
        if not matched:
            result.problems.append(Problem(entry, PROBLEM_NO_MATCH))
        return
    absolute = root if entry == "." else os.path.join(root, entry)
    parts = [] if entry == "." else entry.split("/")
    if not os.path.exists(absolute):
        result.problems.append(Problem(entry, PROBLEM_MISSING))
    elif not os.path.isdir(absolute):
        result.problems.append(Problem(entry, PROBLEM_NOT_DIRECTORY))
    elif _has_fixed_excluded_dir(parts):
        # 指定されたディレクトリそのものが、固定除外の名前（またはその配下）である。黙って 0 件にしない
        result.problems.append(Problem(entry, PROBLEM_FIXED_EXCLUDED))
    elif not spec.follow_symlinks and _symlink_component(root, parts):
        result.problems.append(Problem(entry, PROBLEM_SYMLINK_SKIPPED))
    elif parts and _dir_excluded(spec.exclude, parts):
        result.problems.append(Problem(entry, PROBLEM_EXCLUDED))
    else:
        candidates.update(
            _walk(root, entry, unreadable, spec.exclude, spec.follow_symlinks)[1]
        )


def _apply_exclude(
    root: str, spec: TargetSpec, candidates: set[str], result: Expansion
) -> set[str]:
    """除外に当たる候補を除く。直接指定したファイルが当たったときは、除外されたことを報告する。

    シンボリックリンクをたどるときは、実体がプロジェクトの中にあれば、その実体のパスにも照合する。
    """
    real_root = os.path.realpath(root)
    kept = set()
    for file in candidates:
        parts = file.split("/")
        excluded = any(_matches(pattern, parts) for pattern in spec.exclude)
        if not excluded and spec.follow_symlinks:
            real_parts = _real_parts(real_root, os.path.join(root, file))
            if real_parts is not None:
                excluded = _has_fixed_excluded_dir(real_parts[:-1]) or any(
                    _matches(pattern, real_parts) for pattern in spec.exclude
                )
        if excluded:
            if file in spec.paths:
                # 直接指定したファイルを理由なく除かない
                result.problems.append(Problem(file, PROBLEM_EXCLUDED))
            continue
        kept.add(file)
    return kept


def dedupe_by_entity(root: str, files: list[str]) -> list[str]:
    """同じ実体（シンボリックリンクの先を含む）は、入力の順で先のパス 1 つだけ残す。"""
    seen: set[str] = set()
    unique = []
    for file in files:
        real = os.path.realpath(os.path.join(root, file))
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
            result.warnings.append(
                "大文字小文字だけが異なるパスがある: " + ", ".join(variants)
            )
