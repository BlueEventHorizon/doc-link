"""[DLID]の解決が、[ToC]の状態に依らず動くことを、文書への付与から通しで確かめる統合テスト。

`fixtures/dlid-first` の文書（識別子の無い 2 文書。`a.md` が `b.md` を参照する）を写し、
付与 → 参照の書き直し → 構築 → 移動 → [ToC]の破損の順に、実際の入口 script を通す。
[doc-db]の確認待ちと同期の失敗は、`index-docs/test_index_docs_backend.py` が確かめる。
"""

import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from scenario_support import (  # noqa: E402
    ScenarioBase,
    document_id_in,
    index_docs,
    section_ids_in,
    state_store,
)

import backend_select  # noqa: E402
import check_dlid  # noqa: E402
import check_dlid_index  # noqa: E402
import check_impact  # noqa: E402
import check_links  # noqa: E402
import find_referrers  # noqa: E402
import index_dlid  # noqa: E402
import issue_dlid  # noqa: E402
import list_sections  # noqa: E402
import update_links  # noqa: E402

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "dlid-first"
KEY = "dlid-first"
A, B, MOVED_B = "docs/a.md", "docs/b.md", "docs/sub/b.md"
PATHS = [A, B]
# `ScenarioBase` が差し替える前の、実際の判定
REAL_DECIDE = backend_select.decide


class DlidFirstBase(ScenarioBase):
    def setUp(self):
        super().setUp()
        shutil.copytree(FIXTURE, self.root, dirs_exist_ok=True)
        code, result = self.run_script(check_dlid, "--key", KEY, "--paths", *PATHS)
        self.assertEqual((code, result["clean"]), (0, False), result)
        code, result = self.embed(KEY, PATHS)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["written_counts"]["document_ids"], 2)
        self.assertEqual(result["written_counts"]["section_ids"], 3)
        code, result = self.run_script(update_links, "--key", KEY)
        self.assertEqual((code, result["summary"]["rewritten"]), (0, 1), result)
        self.ids = {
            path: [document_id_in(self.read(path)), *section_ids_in(self.read(path))]
            for path in PATHS
        }

    def assert_resolved(self, path_of_b=B):
        """2 文書のすべての[DLID]（文書 2・節 3）が、現在のパスで解決される。"""
        expected = {i: A for i in self.ids[A]} | {i: path_of_b for i in self.ids[B]}
        self.assertEqual(len(expected), 5)
        code, result = self.resolve(*expected)
        self.assertEqual(code, 0, result)
        self.assertEqual(
            {r["dlid"]: (r["status"], r.get("path")) for r in result["results"]},
            {dlid: ("resolved", path) for dlid, path in expected.items()},
        )

    def move_b(self, source, target):
        (self.root / target).parent.mkdir(exist_ok=True)
        (self.root / source).rename(self.root / target)


class DlidFirstScenarioTest(DlidFirstBase):
    def test_dlids_resolve_at_every_stage_of_the_toc(self):
        toc_path = state_store.confirmed_toc_path(self.root, KEY)
        # [ToC]がまだ無く、生成も始まっていない
        code, result = self.advance(KEY, PATHS)
        self.assertEqual((code, result["action"]), (0, "invoke_toc_updater"), result)
        self.assertFalse(toc_path.exists())
        self.assert_resolved()
        # [ToC]が完成した
        self.build_ok(KEY, PATHS)
        self.assert_resolved()
        self.assertEqual(self.impact_documents(KEY), [])
        # 文書を移動した
        self.move_b(B, MOVED_B)
        result = self.build_ok(KEY, [A, MOVED_B])
        self.assertEqual(self.requested, [])
        self.assertEqual(result["change_summary"]["documents"]["path_changed"], 1)
        self.assert_resolved(MOVED_B)
        # [ToC]が壊れ、文書も移動した。[ToC]の構築は失敗するが、[DLID]は移動後のパスで解決される
        self.move_b(MOVED_B, B)
        toc_path.write_bytes(b"{broken")
        code, result = self.advance(KEY, PATHS)
        self.assertEqual(code, index_docs.EXIT_BUILD_FAILED, result)
        self.assertTrue(result["dlid_index"]["ready"])
        self.assertEqual(toc_path.read_bytes(), b"{broken")
        self.assert_resolved()

    def test_the_dlid_index_alone_is_enough(self):
        code, result = self.run_script(index_dlid, "--key", KEY)
        self.assertEqual(code, 0, result)
        self.assert_resolved()
        self.assertEqual(self.impact_documents(KEY), [])
        self.assertFalse((self.root / ".doc-link" / "toc").exists())


class SearchSideBrokenTest(DlidFirstBase):
    """検索の側の設定・記録が不正でも、[DLID 索引]を構築でき、[DLID]を解決できる。"""

    def break_backend_setting(self):
        config = self.root / ".doc-link" / "config.json"
        config.write_text('{"backend": "unknown"}', encoding="utf-8")

    def test_an_invalid_backend_setting_does_not_stop_the_dlid_side(self):
        self.break_backend_setting()
        self.move_b(B, MOVED_B)
        recorded = ("--key", KEY)
        for module, *args in (
            (index_dlid, *recorded, "--dirs", "docs"),
            (check_dlid, *recorded),
            (check_dlid_index, *recorded),
            (check_links, *recorded),
            (update_links, *recorded),
            (index_dlid, *recorded),
            (check_impact, *recorded),
            (find_referrers, *recorded, "--dlids", self.ids[B][0]),
            (list_sections, "--documents", self.ids[B][0]),
            (issue_dlid,),
        ):
            with self.subTest(script=module.__name__):
                code, result = self.run_script(module, *args)
                self.assertEqual(code, 0, result)
        self.assertEqual(self.embed(KEY, [A, MOVED_B])[0], 0)
        self.assert_resolved(MOVED_B)

    def test_index_docs_completes_the_dlid_index_and_then_rejects_the_setting(self):
        self.break_backend_setting()
        with mock.patch.object(backend_select, "decide", REAL_DECIDE):
            code, result = self.advance(KEY, PATHS)
        self.assertEqual(code, 1, result)
        self.assertIn("backend", "".join(result["errors"]))
        self.assertTrue(result["dlid_index"]["ready"])
        self.assertFalse((self.root / ".doc-link" / "toc").exists())
        self.assert_resolved()

    def test_a_broken_document_info_of_the_toc_does_not_stop_the_dlid_index(self):
        self.build_ok(KEY, PATHS)
        info = state_store.toc_document_path(self.root, self.ids[B][0])
        info.write_bytes(b"{broken")
        self.move_b(B, MOVED_B)
        code, result = self.advance(KEY, [A, MOVED_B])
        self.assertEqual(code, index_docs.EXIT_BUILD_FAILED, result)
        self.assertTrue(result["dlid_index"]["ready"])
        self.assertEqual(info.read_bytes(), b"{broken")
        self.assert_resolved(MOVED_B)
        # `check-toc` は、判定できないこととして失敗する
        self.assertEqual(self.check_toc(KEY, [A, MOVED_B])[0], 1)


if __name__ == "__main__":
    unittest.main()
