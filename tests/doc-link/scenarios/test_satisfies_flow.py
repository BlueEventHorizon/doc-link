"""[DLID 索引]と[ToC]を構築した後に、充足の宣言を書き、変え、消すシナリオ（REQ-009「通常の参照との区別」）。

宣言は[内容ハッシュ]に入らないので、どの書き込みの後も、索引の更新が要らず、変更影響候補も増えない。
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from scenario_support import (  # noqa: E402
    ScenarioBase,
    section_id_in,
)

import check_dlid_index  # noqa: E402
import update_links  # noqa: E402
import update_satisfies  # noqa: E402

KEY = "k"
REQUIREMENT = "# 要件\n\n## 一\n\n一の本文\n\n## 二\n\n二の本文\n"
DESIGN = "# 設計\n\n## 甲\n\n[要件][r]\n\n## 乙\n\n本文\n\n[r]: req.md#一\n"
PLAN = "# 計画\n\n[設計][d]\n\n[d]: design.md#甲\n"
PATHS = ("docs/req.md", "docs/design.md", "docs/plan.md")


class SatisfiesFlowTest(ScenarioBase):
    def setUp(self):
        super().setUp()
        for path, text in zip(PATHS, (REQUIREMENT, DESIGN, PLAN), strict=True):
            self.write(path, text)
        self.assertEqual(self.embed(KEY, PATHS)[0], 0)
        self.assertEqual(self.run_script(update_links, "--key", KEY)[0], 0)
        self.build_ok(KEY, PATHS)

    def assert_nothing_to_update(self):
        for code, result in (
            self.run_script(check_dlid_index, "--key", KEY),
            self.check_toc_recorded(KEY),
        ):
            self.assertEqual((code, result["status"]), (0, "up_to_date"), result)
        self.assertEqual(self.impact_documents(KEY), [])

    def test_no_write_makes_the_index_or_the_toc_old(self):
        self.assert_nothing_to_update()
        requirement, design = self.read(PATHS[0]), self.read(PATHS[1])
        one, two = (section_id_in(requirement, name) for name in ("一", "二"))
        section = section_id_in(design, "甲")
        for args in (
            ("--set", section, one),
            ("--set", section, two, one),
            ("--clear", section),
        ):
            with self.subTest(args=args):
                code, result = self.run_script(update_satisfies, *args)
                self.assertEqual((code, result["summary"]["written"]), (0, 1), result)
                self.assert_nothing_to_update()
        self.assertEqual(self.read(PATHS[1]), design)
        self.build_ok(KEY, PATHS)
        self.assertEqual(self.requested, [])


if __name__ == "__main__":
    unittest.main()
