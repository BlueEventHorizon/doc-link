"""対象指定を受け取るすべての入口 script が、不正な入力を、エラーの JSON で拒否する（Issue #64）。

対象指定の解釈は共通の部品（`target_spec`）が行う。入口ごとに同じ入力を与え、例外が漏れず
（終了コード 1、標準出力は `errors` を持つ JSON）、プロジェクトの全ファイルが変わらないことを確かめる。
対象指定を受け取る入口を足したときは、`ENTRIES` に足す。
"""

import contextlib
import importlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[3] / "plugins" / "doc-link"
for _directory in [PLUGIN / "scripts", *sorted((PLUGIN / "skills").glob("*/scripts"))]:
    sys.path.insert(0, str(_directory))

# （モジュール名、`--project-root` より前に置く引数、末尾に足す引数）
ENTRIES = (
    ("check_dlid", [], []),
    ("check_links", [], []),
    ("check_toc", [], []),
    ("check_dlid_index", [], []),
    ("check_impact", [], []),
    ("find_referrers", [], ["--dlids", "dl-aaaaaa"]),
    ("issue_dlid", [], []),
    ("index_dlid", [], []),
    ("index_docs", ["advance"], []),
    ("embed_dlid", ["plan"], []),
    ("embed_dlid", ["apply"], []),
    ("query_docs", ["prepare"], ["--task", "t"]),
)


class InputBoundaryTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "docs").mkdir()
        (self.root / "docs" / "a.md").write_text("# A\n", encoding="utf-8")
        (self.root / "not_utf8.json").write_bytes(b'["\xff"]')
        (self.root / "deep.json").write_text("[" * 10000, encoding="utf-8")

    def snapshot(self):
        return {
            str(path.relative_to(self.root)): path.read_bytes()
            for path in sorted(self.root.rglob("*"))
            if path.is_file()
        }

    def run_entry(self, name, before, after, *target):
        module = importlib.import_module(name)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = module.main(
                [*before, "--project-root", str(self.root), *target, *after]
            )
        return code, json.loads(out.getvalue())

    def assertRejectedByEveryEntry(self, *target):
        before_state = self.snapshot()
        for name, before, after in ENTRIES:
            with self.subTest(entry=name, command=before, target=target[:1]):
                code, result = self.run_entry(name, before, after, *target)
                self.assertEqual(code, 1, result)
                self.assertTrue(result["errors"], result)
        self.assertEqual(self.snapshot(), before_state)

    def test_a_paths_file_that_is_not_utf8(self):
        self.assertRejectedByEveryEntry(
            "--key", "k", "--paths-file", str(self.root / "not_utf8.json")
        )

    def test_a_paths_file_that_is_nested_too_deeply(self):
        self.assertRejectedByEveryEntry(
            "--key", "k", "--paths-file", str(self.root / "deep.json")
        )

    def test_json_options_that_cannot_be_decoded(self):
        for option, text in (
            ("--paths-json", "[" * 10000),
            ("--paths-json", "[" + "1" * 5000 + "]"),
            ("--dirs-json", "[" * 10000),
        ):
            with self.subTest(option=option, size=len(text)):
                self.assertRejectedByEveryEntry("--key", "k", option, text)

    def test_a_target_file_that_cannot_be_decoded(self):
        self.assertRejectedByEveryEntry(
            "--target-file", str(self.root / "not_utf8.json")
        )
        self.assertRejectedByEveryEntry("--target-file", str(self.root / "deep.json"))


if __name__ == "__main__":
    unittest.main()
