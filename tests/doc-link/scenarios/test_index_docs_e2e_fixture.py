"""`fixtures/index-docs-e2e` の 4 文書で、`index-docs` の完了結果を、構築を続けながら確かめる統合テスト。

`manual/index-docs_manual.md` の場面 1〜6 のうち、AI を介さない部分である。AI の生成は固定値で差し込む。
"""

import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from scenario_support import ScenarioBase  # noqa: E402

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "index-docs-e2e"
MIXED = {"content_changed": 1, "path_changed": 1, "unchanged": 2}


class IndexDocsE2eFixtureTest(ScenarioBase):
    def setUp(self):
        super().setUp()
        shutil.copytree(FIXTURE, self.root, dirs_exist_ok=True)
        (self.root / "docs" / "sub").mkdir()

    def paths(self):
        return sorted(
            p.relative_to(self.root).as_posix() for p in self.root.glob("docs/**/*.md")
        )

    def move(self, source, target):
        (self.root / "docs" / source).rename(self.root / "docs" / target)

    def append(self, name):
        self.write(f"docs/{name}", self.read(f"docs/{name}") + "\n追記。\n")

    def assert_build(self, version, published, generated, changes, key="e2e"):
        """構築し、版、[確定 ToC]を書き換えたか、生成した文書の数、0 でない文書の変更の件数を確かめる。"""
        result = self.build_ok(key, self.paths())
        counts = result["change_summary"]["documents"]
        self.assertEqual(
            (result["version"], result["published"], result["generated_count"]),
            (version, published, generated),
        )
        self.assertEqual({k: n for k, n in counts.items() if n}, changes)

    def test_the_scenes_of_the_manual(self):
        self.assert_build(1, True, 4, {"new": 4})
        # 移動だけ: 現在のパスは[DLID 索引]が持つので、[確定 ToC]は書き換わらない
        self.move("gamma.md", "sub/gamma.md")
        self.assert_build(1, False, 0, {"path_changed": 1, "unchanged": 3})
        # 移動した文書と、本文を変えた文書の混在
        self.append("beta.md")
        self.move("delta.md", "sub/delta.md")
        self.assert_build(2, True, 1, MIXED)
        # 構築のやり直し: 中断した時点で前回の値の控えがあり、公開のあとに消える
        self.move("sub/gamma.md", "gamma.md")
        self.append("sub/delta.md")
        previous = self.root / ".temp/doc-link/index-docs/previous-e2e.json"
        self.advance("e2e", self.paths())
        self.assertTrue(previous.exists())
        self.assert_build(3, True, 1, MIXED)
        self.assertFalse(previous.exists())
        # 移動して元に戻す
        self.move("gamma.md", "sub/gamma.md")
        self.append("beta.md")
        self.advance("e2e", self.paths())
        self.move("sub/gamma.md", "gamma.md")
        self.assert_build(4, True, 1, {"content_changed": 1, "unchanged": 3})
        # 複数のキー: 変更を報告するのは、文書ごとの記録を新しくした構築だけである
        self.assert_build(1, True, 0, {"new": 4}, key="e2e2")
        self.move("gamma.md", "sub/gamma.md")
        self.append("sub/delta.md")
        self.assert_build(5, True, 1, MIXED)
        self.assert_build(1, False, 0, {"unchanged": 4}, key="e2e2")


if __name__ == "__main__":
    unittest.main()
