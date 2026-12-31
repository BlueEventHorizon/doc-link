"""[DLID 索引]と[ToC]を構築した後に、充足の宣言を書き、変え、消し、読み出すシナリオ（REQ-009「通常の参照との区別」）。

宣言は[内容ハッシュ]に入らないので、どの書き込みの後も、索引の更新が要らず、変更影響候補も増えない。読み出しの結果は、索引の
有無で変わらない。

HTML コメントを[内容ハッシュ]から除く前の計算で作った索引と記録が、更新の後に一度だけ古くなることも確かめる（DES-019 §8.2）。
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
    section_id_in,
)

import check_dlid_index  # noqa: E402
import check_satisfies  # noqa: E402
import content_hash  # noqa: E402
import get_satisfies  # noqa: E402
import index_dlid  # noqa: E402
import read_sections  # noqa: E402
import update_links  # noqa: E402
import update_satisfies  # noqa: E402

KEY = "k"
REQUIREMENT = "# 要件\n\n## 一\n\n一の本文\n\n## 二\n\n二の本文\n"
DESIGN = "# 設計\n\n## 甲\n\n[要件][r]\n\n## 乙\n\n本文\n\n[r]: req.md#一\n"
PLAN = "# 計画\n\n[設計][d]\n\n[d]: design.md#甲\n"
PATHS = ("docs/req.md", "docs/design.md", "docs/plan.md")


class FlowBase(ScenarioBase):
    def prepare(self, texts):
        """`texts`（パスから内容）に[DLID]と参照の title を書き、[DLID 索引]と[ToC]を構築する。"""
        for path, text in texts.items():
            self.write(path, text)
        self.assertEqual(self.embed(KEY, texts)[0], 0)
        self.assertEqual(self.run_script(update_links, "--key", KEY)[0], 0)
        self.build_ok(KEY, texts)

    def statuses(self):
        """（`check-dlid-index`、`check-toc`）の結果。"""
        results = []
        for code, result in (
            self.run_script(check_dlid_index, "--key", KEY),
            self.check_toc_recorded(KEY),
        ):
            self.assertEqual(code, 0, result)
            results.append(result)
        return results

    def assert_nothing_to_update(self):
        for result in self.statuses():
            self.assertEqual(result["status"], "up_to_date", result)
        self.assertEqual(self.impact_documents(KEY), [])


class SatisfiesFlowTest(FlowBase):
    def setUp(self):
        super().setUp()
        self.prepare(dict(zip(PATHS, (REQUIREMENT, DESIGN, PLAN), strict=True)))
        requirement, self.design = self.read(PATHS[0]), self.read(PATHS[1])
        self.one, self.two = (section_id_in(requirement, name) for name in "一二")
        self.section = section_id_in(self.design, "甲")

    def update(self, *args):
        code, result = self.run_script(update_satisfies, *args)
        self.assertEqual((code, result["summary"]["written"]), (0, 1), result)

    def test_no_write_makes_the_index_or_the_toc_old(self):
        self.assert_nothing_to_update()
        for args in (
            ("--set", self.section, self.one),
            ("--set", self.section, self.two, self.one),
            ("--clear", self.section),
        ):
            with self.subTest(args=args):
                self.update(*args)
                self.assert_nothing_to_update()
        self.assertEqual(self.read(PATHS[1]), self.design)
        self.build_ok(KEY, PATHS)
        self.assertEqual(self.requested, [])

    def test_reading_gives_the_same_result_without_the_index_and_the_toc(self):
        self.update("--set", self.section, self.two, self.one)

        def read_all():
            results = []
            for module, *args in (
                (get_satisfies, "--sections", self.section, self.one),
                (read_sections, "--dlids", self.section, "--satisfied"),
                (check_satisfies, "--documents", *PATHS),
            ):
                code, result = self.run_script(module, *args)
                self.assertEqual(code, 0, result)
                for name in ("checked_at", "detail_path"):
                    del result[name]
                results.append(result)
            return results

        before = self.saved_files()
        with_index = read_all()
        self.assertEqual(self.saved_files(), before)
        self.assertEqual(with_index[0]["results"][0]["satisfies"], [self.two, self.one])
        shutil.rmtree(self.root / ".doc-link")
        self.assertEqual(read_all(), with_index)


class HashWithoutCommentsTest(FlowBase):
    """コメントを除く前の計算で作った索引と title の記録を、今の計算で読む。"""

    COMMENTED, PLAIN, REFERRER = "docs/commented.md", "docs/plain.md", "docs/ref.md"
    TEXTS = {
        COMMENTED: "# 有\n\n## 一\n\n<!-- memo -->\n\n一の本文\n\n## 二\n\n二の本文\n",
        PLAIN: "# 無\n\n```\n<!-- sample -->\n```\n",
        REFERRER: "# 参照\n\n[a] [b] [c] [d]\n\n"
        "[a]: commented.md\n[b]: commented.md#一\n[c]: commented.md#二\n[d]: plain.md\n",
    }

    def setUp(self):
        super().setUp()
        with mock.patch.object(
            content_hash, "_without_comments", lambda document: list(document.lines)
        ):
            self.prepare(self.TEXTS)
            self.assert_nothing_to_update()
        text = self.read(self.COMMENTED)
        self.document, self.one = document_id_in(text), section_id_in(text, "一")

    def assert_only_the_commented_document_is_old(self, result, status):
        self.assertEqual(result["status"], status)
        self.assertEqual(
            [(item["new_path"], item["kinds"]) for item in result["documents"]],
            [(self.COMMENTED, ["content_changed"])],
        )

    def assert_settled_after_the_records_are_rewritten(self):
        """記録と違う参照は、コメントを含む文書と節へのものだけで、書き直すと返らなくなる。"""
        found = self.impact_documents(KEY)
        self.assertEqual({dlid for dlid, _, _ in found}, {self.document, self.one})
        self.assertEqual(len(found), 2)
        text = self.read(self.REFERRER)
        for _dlid, recorded, current in found:
            self.assertEqual(text.count(recorded), 1)
            text = text.replace(recorded, current[: len(recorded)])
        self.write(self.REFERRER, text)
        self.assert_nothing_to_update()

    def test_index_docs_settles_it_and_generates_only_the_commented_document(self):
        dlid_index, toc = self.statuses()
        self.assert_only_the_commented_document_is_old(dlid_index, "update_needed")
        self.assert_only_the_commented_document_is_old(toc, "rebuild_needed")
        # 索引が古い間は、変更影響候補を返さない
        code, result = self.check_impact(KEY)
        self.assertEqual((code, result["status"]), (0, "update_needed"))
        self.assertNotIn("changed_documents", result)

        self.build_ok(KEY, self.TEXTS)
        self.assertEqual(self.requested, [self.document])
        self.assert_settled_after_the_records_are_rewritten()

    def test_index_dlid_settles_only_the_dlid_index(self):
        self.assertEqual(self.run_script(index_dlid, "--key", KEY)[0], 0)
        dlid_index, toc = self.statuses()
        self.assertEqual(dlid_index["status"], "up_to_date")
        self.assertEqual(toc["status"], "rebuild_needed")
        self.assertEqual(len(self.impact_documents(KEY)), 2)


if __name__ == "__main__":
    unittest.main()
