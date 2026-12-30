"""利用者の文書を、確かめてから置き換え、必要なら取り消す共通モジュール。

DES-016 §2.1・§6.2、DES-008 §1 を実装する。入口 script ではないので、PEP 723 とロックは持たない。標準ライブラリだけを
使う。利用者の文書へ書くすべての操作が使う。

何を書いてよいか、どの文書を対象にするかは、使う側が決める。このモジュールは、文書の種類・中身の書式を知らず、
バイト列だけを扱う。

## 公開する処理

- `is_writable`: 書き込み権限があるか。置き換えはディレクトリの権限だけで成功し、読み取り専用の文書も書き換えてしまう
  ので、読み取り専用の文書を守る操作は、書く前にこれで確かめる。置き換えの処理は、権限を確かめない
- `replace_document`: 一時ファイルからの置き換え
- `replace_if_unchanged`: 置き換えの直前に読み直し、渡された原文と同じときだけ置き換える
- `revert_document`: 文書が書いた内容のままのときだけ、原文へ戻す

## 共通の決まり

- 一時ファイルのディレクトリ（`temp_dir`）と名前の接頭辞（`temp_prefix`）は、使う側が渡す。操作ごとに分け、残ったときに
  どの操作のものか分かるようにするためである。使う側は、プロジェクトの `state_store.TEMP_ROOT`（`.temp/doc-link`）の下の、
  操作ごとのディレクトリを渡す。ディレクトリが無ければ作る。失敗しても一時ファイルを残さない
- 渡されたパスがシンボリックリンクのときは、リンクの実体を置き換える（リンクを通常のファイルで置き換えない）。
  使う側が実体のパスを求めなくても守られるように、この解決は `replace_document` の中で行う
- 利用者の編集を消さない（要件 NFR-004）。読み直しと置き換えの間（数ミリ秒）は塞げない。ロックは、エディタが見ないので
  設けない
- `state_store.write_if_changed` は使わない。元のファイルの権限を保たない（一時ファイルの権限 0600 のまま置き換わる）
  ためである。管理状態の保存層（共用部品）は、この都合では書き換えない
"""

import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path

# `revert_document` の結果
REVERTED = "reverted"  # 原文へ戻した
KEPT_EDITED = "kept_edited"  # 書いた内容と違うので、戻さずに残した
MISMATCHED = "mismatched"  # 戻したが、原文と一致しない
REVERT_FAILED = "revert_failed"  # 読み書きに失敗した（`error` が原因）


class DocumentChanged(Exception):
    """置き換えの直前に、文書が渡された原文と違っていた。何も書いていない。"""


@dataclass(frozen=True)
class RevertResult:
    """取り消しの結果。`error` は `status` が `REVERT_FAILED` のときの原因で、ほかは `None`。"""

    status: str
    error: OSError | None = None

    @property
    def outcome(self) -> str:
        """利用者へ示す文。"""
        if self.status == REVERTED:
            return "書き込みを取り消して元に戻した"
        if self.status == KEPT_EDITED:
            return (
                "文書が書き込んだ内容と違う（利用者の編集と思われる）ので、取り消さずそのまま残した"
                "（文書を確認すること）"
            )
        if self.status == MISMATCHED:
            return "取り消したが元のバイト列と一致しない（文書を確認すること）"
        return f"取り消しにも失敗した（文書を確認すること）: {self.error}"


def is_writable(target: Path) -> bool:
    """文書に書き込み権限があるか。シンボリックリンクなら、実体の権限を見る。"""
    return os.access(target, os.W_OK)


def replace_document(
    target: Path, data: bytes, *, temp_dir: Path, temp_prefix: str
) -> None:
    """一時ファイルへ書いてから `os.replace` で置き換える。元の権限を保ち、失敗しても一時ファイルを残さない。

    `target` がシンボリックリンクなら、リンクを残し、実体を置き換える。失敗は `OSError` で、文書は元のまま残る。
    """
    real = Path(os.path.realpath(target))
    temp_path: Path | None = None
    try:
        temp_dir.mkdir(parents=True, exist_ok=True)
        mode = stat.S_IMODE(real.stat().st_mode)
        descriptor, name = tempfile.mkstemp(
            dir=temp_dir, prefix=temp_prefix, suffix=".tmp"
        )
        temp_path = Path(name)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp_path, mode)
        os.replace(temp_path, real)
        temp_path = None
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def replace_if_unchanged(
    target: Path, data: bytes, original: bytes, *, temp_dir: Path, temp_prefix: str
) -> None:
    """置き換えの直前に文書を読み直し、`original` と違えば書かずに `DocumentChanged` を送出する。

    読み直しと置き換えの間は塞げない（ロックは、エディタが見ないので設けない）。
    """
    if target.read_bytes() != original:
        raise DocumentChanged(str(target))
    replace_document(target, data, temp_dir=temp_dir, temp_prefix=temp_prefix)


def revert_document(
    target: Path, original: bytes, written: bytes, *, temp_dir: Path, temp_prefix: str
) -> RevertResult:
    """文書が `written`（書いた内容）のままのときだけ、`original` へ戻す。失敗も送出せずに返す。

    書いた内容と違えば、書いた後に利用者が編集している。戻すとその編集が消えるので、そのまま残す。
    """
    try:
        if target.read_bytes() != written:
            return RevertResult(KEPT_EDITED)
        replace_document(target, original, temp_dir=temp_dir, temp_prefix=temp_prefix)
        if target.read_bytes() != original:
            return RevertResult(MISMATCHED)
    except OSError as exc:
        return RevertResult(REVERT_FAILED, exc)
    return RevertResult(REVERTED)
