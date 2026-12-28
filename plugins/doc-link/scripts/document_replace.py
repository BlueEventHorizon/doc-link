"""利用者の文書を、壊さずに置き換え、取り消す共通モジュール。

DES-016 §2.1・§6.2、DES-008 §1、REQ-001 NFR-004 の、文書を壊さないための規則を 1 か所に持つ。
入口 script ではないので、PEP 723 とロックは持たない（使う script が宣言する）。

文書の中身は解釈しない。バイト列として比べ、置き換えるだけである。何を書いてよいか、書いた結果が正しいかは、
呼び出し側が決める。

## 操作

それぞれ単独で呼べる。`temp_dir` は一時ファイルの置き場で、呼び出し側が自分の `.temp/doc-link/<skill>/` を渡す。
無ければ作る。

- `check_writable(target)`: 書き込み権限が無ければ `ReplaceRefused` を送出する。置き換えはディレクトリの権限だけで
  成功し、読み取り専用の文書も書き換えてしまうので、置き換えの前に確かめる
- `check_unchanged(target, original)`: 現在の内容が原文と違えば `ReplaceRefused` を送出する
- `replace_if_unchanged(temp_dir, target, data, original)`: `check_unchanged` の直後に置き換える
- `replace_document(temp_dir, target, data)`: 照合せずに置き換える
- `revert(temp_dir, target, original, written)`: 書いた内容のままのときだけ原文へ戻し、結果を `RevertResult` で返す

`ReplaceRefused` は、文書に何も書いていないことを表す。読み書きの失敗は `OSError` のまま送出する（`revert` だけは
送出せず、結果に入れる）。置き換えは原子的なので、置き換えに失敗した文書は元のバイト列のまま残る。

## 制約

- 照合と置き換えの間（数ミリ秒）は塞げない。ロックは、エディタが見ないので設けない
- `target` がシンボリックリンクだと、リンクが通常のファイルで置き換わる。呼び出し側が、実体のパスを渡す
- `state_store.write_if_changed` を使わないのは、元のファイルの権限を保たない（一時ファイルの権限 0600 のまま
  置き換わる）ためである
"""

import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path


class ReplaceRefused(Exception):
    """この文書には書き込まない（書き込む前の拒否）。文言は、拒否した原因である。"""


@dataclass(frozen=True)
class RevertResult:
    """取り消しの結果。`reverted` は原文へ戻したか、`cause` はその説明（戻さなかった・戻せなかった原因）。"""

    reverted: bool
    cause: str


def check_writable(target: Path) -> None:
    """書き込み権限が無ければ `ReplaceRefused` を送出する。"""
    if not os.access(target, os.W_OK):
        raise ReplaceRefused("書き込み権限が無い（読み取り専用）")


def check_unchanged(target: Path, original: bytes) -> None:
    """現在の内容が `original` と違えば `ReplaceRefused` を送出する（利用者の編集を上書きしない）。"""
    if target.read_bytes() != original:
        raise ReplaceRefused(
            "読み取った後に文書が変更された（利用者の編集を上書きしないので書かない）"
        )


def replace_if_unchanged(
    temp_dir: Path, target: Path, data: bytes, original: bytes
) -> None:
    """置き換えの直前に文書を読み直し、`original` と同じときだけ `data` へ置き換える。"""
    check_unchanged(target, original)
    replace_document(temp_dir, target, data)


def replace_document(temp_dir: Path, target: Path, data: bytes) -> None:
    """一時ファイルへ書いてから `os.replace` で置き換える。元の権限を保ち、失敗しても一時ファイルを残さない。"""
    temp_path: Path | None = None
    try:
        temp_dir.mkdir(parents=True, exist_ok=True)
        mode = stat.S_IMODE(target.stat().st_mode)
        descriptor, name = tempfile.mkstemp(
            dir=temp_dir, prefix="replace_", suffix=".tmp"
        )
        temp_path = Path(name)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temp_path, mode)
        os.replace(temp_path, target)
        temp_path = None
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def revert(
    temp_dir: Path, target: Path, original: bytes, written: bytes
) -> RevertResult:
    """文書が `written` のままのときだけ `original` へ戻し、戻ったことを読み直して確かめる。"""
    try:
        if target.read_bytes() != written:
            # 書いた内容と違う。書いた後に、利用者が文書を編集した。元のバイト列へ戻すと、その編集が消える
            return RevertResult(
                False,
                "文書が書き込んだ内容と違う（利用者の編集と思われる）ので、取り消さずそのまま残した"
                "（文書を確認すること）",
            )
        replace_document(temp_dir, target, original)
        if target.read_bytes() != original:
            return RevertResult(
                False,
                "取り消したが元のバイト列と一致しない（文書を確認すること）",
            )
    except OSError as exc:
        return RevertResult(False, f"取り消しにも失敗した（文書を確認すること）: {exc}")
    return RevertResult(True, "書き込みを取り消して元に戻した")
