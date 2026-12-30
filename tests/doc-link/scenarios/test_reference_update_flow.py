"""導入時と変更後の運用の流れ（REQ-008「検査から書き直しまでの流れ」）を、入口 script で通すシナリオ。

DLID の付与 → 参照の検査 → 参照の書き直し → DLID 索引の構築 → 変更影響の検査を、`--key` だけの実行で順に行う。
対象はディレクトリで指定するので、文書を移動しても[文書スコープ]は変わらない。AI は介さない。
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from scenario_support import (  # noqa: E402
    ScenarioBase,
    document_id_in,
    section_id_in,
)

import embed_dlid  # noqa: E402
import index_dlid  # noqa: E402
import update_links  # noqa: E402

KEY = "k"
A = """# 概要

全体は[設計][d]、判断は[方針][s]、用語は[同じ文書][t]を参照する。

## 用語

用語の説明

[d]: design.md
[s]: design.md#設計方針
[t]: #用語
"""
DESIGN = """# 設計

設計の本文

## 設計方針

方針の本文
"""
C = """# 手順

[概要][a]を参照する。

[a]: overview.md
"""


class ReferenceUpdateFlowTest(ScenarioBase):
    def setUp(self):
        super().setUp()
        self.write("docs/overview.md", A)
        self.write("docs/design.md", DESIGN)
        self.write("docs/steps.md", C)
        code, embedded = self.run_script(
            embed_dlid, "--key", KEY, "--dirs", "docs", command="apply"
        )
        self.assertEqual(code, 0, embedded)

    def findings(self):
        code, checked = self.check_links(KEY)
        self.assertEqual(code, 0, checked)
        return checked["findings"]

    def rewrite(self):
        code, updated = self.run_script(update_links, "--key", KEY)
        self.assertEqual(code, 0, updated)
        self.assertEqual(updated["returned"], [])
        return updated["rewritten"]

    def index(self):
        code, result = self.run_script(index_dlid, "--key", KEY)
        self.assertEqual(code, 0, result)
        return result

    def assert_settled(self):
        """書き直しの後は、検査の検出が 0 件で、2 回目の書き直しは何も書かない。"""
        self.assertEqual(self.findings(), [])
        before = self.saved_files()
        times = {p: p.stat().st_mtime_ns for p in self.root.rglob("*.md")}
        self.assertEqual(self.rewrite(), [])
        self.assertEqual(self.saved_files(), before)
        self.assertEqual({p: p.stat().st_mtime_ns for p in times}, times)

    def introduce(self):
        """導入: 付与の後の書き直しと、最初の構築。"""
        rewritten = self.rewrite()
        self.index()
        return {item["label"]: item["title"] for item in rewritten}

    def move_and_rename(self):
        """設計の文書を別のディレクトリへ移し、節の見出しを改名する。DLID は変わらない。"""
        text = self.read("docs/design.md")
        self.write("docs/spec/design.md", text.replace("## 設計方針", "## 新しい方針"))
        (self.root / "docs/design.md").unlink()

    def test_the_introduction_writes_every_title(self):
        self.assertEqual(
            [finding["category"] for finding in self.findings()],
            ["link_without_dlid"] * 4,
        )
        titles = self.introduce()
        design = self.read("docs/design.md")
        overview = self.read("docs/overview.md")
        self.assertEqual(
            {label: title.split()[-1] for label, title in titles.items()},
            {
                "a": document_id_in(overview),
                "d": document_id_in(design),
                "s": section_id_in(design, "設計方針"),
                "t": section_id_in(overview, "用語"),
            },
        )
        self.assertTrue(
            overview.endswith(
                f'[d]: design.md "{titles["d"]}"\n'
                f'[s]: design.md#設計方針 "{titles["s"]}"\n'
                f'[t]: #用語 "{titles["t"]}"\n'
            )
        )
        self.assert_settled()
        self.assertEqual(self.index()["reference_check"]["summary"], {"match": 4})
        self.assertEqual(self.impact_documents(KEY), [])

    def test_a_move_and_a_rename_are_followed_and_the_old_hashes_are_still_found(self):
        titles = self.introduce()
        self.move_and_rename()
        self.assertEqual(
            [
                (finding["category"], finding["current_path"])
                for finding in self.findings()
            ],
            [("path_mismatch", "docs/spec/design.md")] * 2,
        )
        # 書き直しの前の変更影響候補。書き直しで増えも減りもしないことを、後で確かめる
        self.index()
        affected = self.impact_documents(KEY)
        recorded = {title.split()[-1]: title.split()[0] for title in titles.values()}
        design = self.read("docs/spec/design.md")
        moved = {document_id_in(design), section_id_in(design, "新しい方針")}
        self.assertEqual({dlid for dlid, _old, _new in affected}, moved)
        for dlid, old, new in affected:
            self.assertEqual(old, recorded[dlid])
            self.assertNotEqual(new, old)

        before = self.saved_files()
        rewritten = self.rewrite()
        self.assertEqual(
            [
                (item["label"], item["target_before"], item["target_after"])
                for item in rewritten
            ],
            [
                ("d", "design.md", "spec/design.md"),
                ("s", "design.md#設計方針", "spec/design.md#新しい方針"),
            ],
        )
        # 変わるのは参照元の文書だけで、既にある title は変わらない
        after = self.saved_files()
        self.assertEqual(
            [name for name in before if before[name] != after[name]],
            ["docs/overview.md"],
        )
        self.assertIn(
            f'[d]: spec/design.md "{titles["d"]}"\n'
            f'[s]: spec/design.md#新しい方針 "{titles["s"]}"\n',
            self.read("docs/overview.md"),
        )
        self.assert_settled()
        result = self.index()
        self.assertEqual(result["reference_check"]["summary"], {"match": 4})
        # 参照元の内容ハッシュは変わらない
        self.assertEqual(result["change_summary"]["documents"]["content_changed"], 0)
        self.assertEqual(self.impact_documents(KEY), affected)


if __name__ == "__main__":
    unittest.main()
