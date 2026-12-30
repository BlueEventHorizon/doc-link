"""対象文書の読み取りと、読めなかったものを並べて返す失敗の型を持つ共通モジュール（標準ライブラリのみ）。

付与計画（`embed_plan`）・変更集合（`change_set`）・更新計画（`update_plan`）は、どれも対象文書のすべてを読み、読めない文書を空の結果や
既定値で代替せずに、すべて集めて失敗にする。その読み取りと、失敗の 1 件の表し方・利用者へ示す文を、ここに 1 つだけ
置く。入口 script ではないので、PEP 723 とロックは持たない。

- `Problem`: 失敗の 1 件
- `ProblemsError`: `Problem` の一覧を持つ失敗。操作ごとの失敗は、これを継承して型で見分ける
- `read_text`・`read_texts`: 対象文書を UTF-8 で厳密に読む。`read_texts` は、読めない文書があれば、渡された型の
  失敗にする
- `state_problem`: 管理状態の失敗（`state_store.StateStoreError`）を `Problem` にする

管理状態は読まない（`state_store` を import しない）。`state_problem` は、受け取った例外の値だけを使う。
"""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

FAILURE_DOCUMENT_UNREADABLE = "document_unreadable"
FAILURE_STATE_UNREADABLE = "state_unreadable"


@dataclass(frozen=True)
class Problem:
    """失敗の 1 件。`path` は文書のパスまたは管理状態のパス、`state_kind` は管理状態の失敗の `kind`。

    `reason` には、`path` を重ねて書かない（`describe` が 1 回だけ添える）。
    """

    path: str | None
    reason: str
    state_kind: str | None = None

    def describe(self) -> str:
        """利用者へ示す文。`path` が無い失敗（文書に結びつかないもの）は、理由だけにする。"""
        return f"{self.path}: {self.reason}" if self.path else self.reason


class ProblemsError(Exception):
    """`problems` を持つ失敗。`kind` は失敗の区別。"""

    def __init__(self, kind: str, problems: Iterable[Problem]):
        self.problems = tuple(problems)
        super().__init__(
            f"{kind}: " + "; ".join(problem.describe() for problem in self.problems)
        )
        self.kind = kind


def state_problem(exc, subject: str | None = None, context: str = "") -> Problem:
    """管理状態の失敗 `exc`（`state_store.StateStoreError`）を `Problem` にする。

    `subject` は、`exc` が対象のパスを持たないときに代わりに示す値（文書 ID など）。`context` は、理由の前に添える文。
    """
    return Problem(
        str(exc.path) if exc.path else subject,
        f"{context}: {exc.reason}" if context else exc.reason,
        exc.kind,
    )


def read_text(root: Path, path: str) -> str | Problem:
    """対象文書 1 件の本文。読めなければ、その理由を持つ `Problem`。"""
    try:
        return (root / path).read_bytes().decode("utf-8")
    except UnicodeDecodeError as exc:
        return Problem(path, f"UTF-8 として読めない: {exc}")
    except OSError as exc:
        # OS の失敗の文はパスを含む。パスは `Problem.path` が示すので、原因だけを使う
        return Problem(path, f"読めない: {exc.strerror or exc}")


def read_texts(
    root: Path, paths: Iterable[str], failure: type[ProblemsError]
) -> list[tuple[str, str]]:
    """対象文書を読み、（パス、本文）を渡された順に返す。読めない文書は、すべて集めて `failure` にする。"""
    texts: list[tuple[str, str]] = []
    problems: list[Problem] = []
    for path in paths:
        text = read_text(root, path)
        if isinstance(text, Problem):
            problems.append(text)
        else:
            texts.append((path, text))
    if problems:
        raise failure(FAILURE_DOCUMENT_UNREADABLE, problems)
    return texts
