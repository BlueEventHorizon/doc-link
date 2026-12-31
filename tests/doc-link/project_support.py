"""一時ディレクトリをプロジェクトルートとするテストが共有する補助。

文書の書き込み、ファイルの内容の控え、入口 script の `main()` の呼び出し、明細ファイルの読み取りを、ここに 1 つだけ置く。
管理状態を保存する補助は `state_fixtures` が、横断シナリオの補助は `scenarios/scenario_support.py` が持つ。
"""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(
    0, str(Path(__file__).resolve().parents[2] / "plugins" / "doc-link" / "scripts")
)

import backend_select  # noqa: E402
import link_check  # noqa: E402

WORK_DIR = ".temp"


def read_detail(stdout: dict) -> dict | None:
    """標準出力の JSON が示す明細ファイル（`detail_path`）の内容。示していなければ `None`。"""
    path = stdout.get("detail_path")
    return None if path is None else json.loads(Path(path).read_bytes().decode("utf-8"))


def with_detail(stdout: dict) -> dict:
    """標準出力の JSON に、明細ファイル（`detail_path`）の全件を重ねて返す。同じ名前の項目は標準出力を優先する。

    標準出力は件数までで、明細は作業ファイルにある（要件 D-061）。内容の検査は、両方を合わせた形で行う。
    標準出力に明細が載っていないことは、標準出力だけを読むテストで確かめる。
    """
    return {**(read_detail(stdout) or {}), **stdout}


def submit_args(doc_id, values) -> list[str]:
    """`toc-updater` が生成結果を渡すときの、`index_docs` の `submit` の引数。"""
    return [
        "--doc-id",
        doc_id,
        f"--purpose={values['purpose']}",
        *(
            f"--{name.replace('_', '-')}={item}"
            for name in ("summary", "applicable_tasks", "keywords")
            for item in values[name]
        ),
    ]


def force_toc_backend(testcase):
    """実機の doc-db へ接続・起動しないよう、基盤判定を[ToC]の強制スイッチに固定する。"""
    patcher = mock.patch.object(
        backend_select,
        "decide",
        return_value=backend_select.Decision(backend_select.BACKEND_TOC, forced=True),
    )
    patcher.start()
    testcase.addCleanup(patcher.stop)


def unreadable_reference_source(path):
    """参照の照合だけで、参照元 `path` を読めない状態を作る差し替え。

    実際の読めない文書では、照合より前の変更集合の確定で構築が失敗し、参照の検査の段階に届かない。
    """
    return mock.patch.object(
        link_check,
        "check",
        return_value=link_check.CheckResult(
            unreadable_documents=[{"path": path, "reason": "読めない"}]
        ),
    )


def run_json(entry, *args) -> tuple[int, dict]:
    """入口 script の処理 `entry(*args)` を呼び、（終了コード、標準出力の JSON）を返す。"""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = entry(*args)
    return code, json.loads(out.getvalue())


def file_contents(root: Path, *directories: str) -> dict[str, bytes]:
    """`directories`（省略時は `root` の全体）の下の全ファイルの、ルートからの相対パスと内容。"""
    return {
        str(path.relative_to(root)): path.read_bytes()
        for directory in directories or (".",)
        for path in sorted((root / directory).rglob("*"))
        if path.is_file()
    }


class ProjectTestCase(unittest.TestCase):
    """一時ディレクトリをプロジェクトルート（`self.root`）とする、テストの共通の土台。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))

    def snapshot(self, *directories):
        """作業ファイルを含む、全ファイルの内容。`directories` を渡すと、その下だけ。"""
        return file_contents(self.root, *directories)

    def saved_files(self):
        """対象文書と管理状態の内容（`.temp/` の作業ファイルを除く、全ファイル）。"""
        return {
            name: content
            for name, content in self.snapshot().items()
            if WORK_DIR not in Path(name).parts
        }

    def assert_result_file(self, stdout):
        """結果ファイルが、標準出力から `detail_path` を除いた内容を持つこと。ファイルのパスを返す。"""
        path = Path(stdout["detail_path"])
        self.assertTrue(path.is_absolute())
        self.assertEqual(
            read_detail(stdout),
            {name: value for name, value in stdout.items() if name != "detail_path"},
        )
        return path

    def work_files(self):
        """`.temp/` の下に書かれた作業ファイルの、ルートからの相対パス。"""
        return sorted(name for name in self.snapshot() if WORK_DIR in Path(name).parts)
