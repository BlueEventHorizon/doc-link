"""[doc-db]での識別（KEY と series）を決める共通モジュール。

DES-011 §4 を実装する。入口 script ではないので、PEP 723 とロックは持たない。

| [doc-db]の項目 | 値                                                                                                         |
| -------------- | ---------------------------------------------------------------------------------------------------------- |
| KEY            | `doc-link.<リポジトリの識別>.<符号化した ToC 識別キー>`                                                   |
| series         | `<ワークツリーのディレクトリ名>.<8 桁>`                                                                    |

- リポジトリの識別は、`origin` の URL（`git config --get remote.origin.url`）のパスの、空でない部分を `.` で連ねた
  ものである。末尾の `.git` を除き、すべて小文字にする。ホスト名・認証情報・ポート・スキームは使わない。空でない部分が
  2 つ未満、ローカルのパス、`file://`、URL に読めないものは、取り出せないものとする。各部分は、英数字・`.`・`_`・`-`
  以外を `_` に置き換え、切り詰めない。同じリポジトリの全 clone・全ワークツリーが、同じ KEY を使う
- `origin` が無い、または取り出せないときだけ、`<プロジェクト名>.<8 桁>` にする。プロジェクト名は、共通の git ディレクトリ
  （`git rev-parse --git-common-dir`）の親ディレクトリ名（git でない、または git を実行できないときは、プロジェクトルートの
  名前）を、英数字・`_`・`-` 以外を `_` に置き換え、40 文字までにしたものである。8 桁は、共通の git ディレクトリ（git
  でなければプロジェクトルート）の絶対パスの SHA-256 の先頭である
- series の 8 桁は、プロジェクトルートの絶対パスの SHA-256 の先頭である。ワークツリーごとに別の series になる
- [ToC 識別キー]の符号化は、管理状態のファイル名と同じ規則（`state_store.encode_name`）である
"""

import hashlib
import re
import subprocess
from pathlib import Path

import state_store

KEY_PREFIX = "doc-link"
DIGEST_LENGTH = 8
NAME_LIMIT = 40
GIT_TIMEOUT_SECONDS = 5

#: `origin` の URL から取り出せるとみなすスキーム（`file` は、パスだけでリポジトリを識別できないので含めない）
REMOTE_SCHEMES = frozenset({"http", "https", "ssh", "git", "git+ssh", "ssh+git"})

_UNSAFE = re.compile(r"[^A-Za-z0-9_-]")
_REPOSITORY_UNSAFE = re.compile(r"[^a-z0-9._-]")
_URL = re.compile(
    r"^(?P<scheme>[A-Za-z][A-Za-z0-9+.-]*)://(?P<authority>[^/]*)(?P<path>/.*)?$"
)
#: scp 形式（`git@host:owner/repo.git`）。`host:` の後が `/` 始まりの 2 重（`://`）は URL なので除く
_SCP = re.compile(r"^(?:[^@/\s]+@)?[^/:\s]+:(?!//)(?P<path>[^\s]+)$")


def run_git(arguments: list[str], cwd: Path):
    """git を実行し、`(終了コード, 標準出力)` を返す。実行できないときは `(None, "")`。テストが差し替える境界。"""
    try:
        completed = subprocess.run(
            ["git", *arguments],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None, ""
    return completed.returncode, completed.stdout


def _digest(path: Path) -> str:
    return hashlib.sha256(str(path).encode("utf-8")).hexdigest()[:DIGEST_LENGTH]


def _safe(name: str) -> str:
    cleaned = _UNSAFE.sub("_", name)[:NAME_LIMIT]
    return cleaned or "project"


def _common_git_dir(root: Path, runner) -> Path | None:
    code, output = runner(["rev-parse", "--git-common-dir"], root)
    line = output.strip()
    if code != 0 or not line:
        return None
    path = Path(line)
    return (path if path.is_absolute() else root / path).resolve()


def _origin_path_parts(url: str) -> list[str] | None:
    """`origin` の URL のパスの、空でない部分（小文字）。取り出せないときは `None`。"""
    url = url.strip()
    scheme = _URL.match(url)
    if scheme is not None:
        if scheme.group("scheme").lower() not in REMOTE_SCHEMES or not scheme.group(
            "authority"
        ):
            return None
        path = scheme.group("path") or ""
        path = re.split(r"[?#]", path, maxsplit=1)[0]
    else:
        scp = _SCP.match(url)
        if scp is None:
            return None
        path = scp.group("path")
    parts = [part for part in path.split("/") if part]
    if parts and parts[-1].lower().endswith(".git"):
        parts[-1] = parts[-1][: -len(".git")]
    parts = [_REPOSITORY_UNSAFE.sub("_", part.lower()) for part in parts]
    if len(parts) < 2 or any(part.strip(".") == "" for part in parts):
        return None
    return parts


def _origin_identity(root: Path, runner) -> str | None:
    code, output = runner(["config", "--get", "remote.origin.url"], root)
    line = output.strip()
    if code != 0 or not line:
        return None
    parts = _origin_path_parts(line.splitlines()[0])
    return ".".join(parts) if parts else None


def repository_identity(project_root: str | Path, runner=run_git) -> str:
    """KEY の「リポジトリの識別」を返す。同じリポジトリの全 clone・全ワークツリーで同じになる。

    `origin` の URL から取り出せるときは `owner.repo`、取り出せないときだけ `<名前>.<8 桁>`（パスの digest）。
    """
    root = Path(project_root).resolve()
    from_origin = _origin_identity(root, runner)
    if from_origin is not None:
        return from_origin
    common = _common_git_dir(root, runner)
    if common is None:
        return f"{_safe(root.name)}.{_digest(root)}"
    base = common.parent if common.name == ".git" else common
    return f"{_safe(base.name)}.{_digest(common)}"


def key_for(project_root: str | Path, toc_key: str, runner=run_git) -> str:
    """[doc-db]の KEY。符号化できない[ToC 識別キー]（空・長すぎる）は `state_store.StateStoreError`。"""
    identity = repository_identity(project_root, runner)
    return f"{KEY_PREFIX}.{identity}.{state_store.encode_name(toc_key)}"


def series_for(project_root: str | Path) -> str:
    """[doc-db]の series。ワークツリー（プロジェクトルート）ごとに決まる。"""
    root = Path(project_root).resolve()
    return f"{_safe(root.name)}.{_digest(root)}"
