"""横断シナリオ 6（範囲外参照）（DES-009 §3、受け入れ基準 1）。

参照先は、[Index 対象リスト]の外にあっても、プロジェクトルートの下の Markdown から探す。索引の構築でも、参照の検査でも同じである。
読んだだけの参照先の文書は、索引に入れず、書き換えない。参照先のディレクトリが無い・読めないときも、構築は止まらず、不在として
記録される（D-025）。AI の生成は固定値の差し込みで代替する。
"""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from scenario_support import (  # noqa: E402
    ID_A,
    S_A,
    ScenarioBase,
    doc_text,
    state_store,
)

KEY = "k"
PATHS = ["docs/a.md"]
ID_X = "DLID-0000000000x1"
ID_M = "DLID-0000000000m1"
ID_N = "DLID-0000000000n1"
ID_Y = "DLID-0000000000y1"
REFERENCES = (
    ("x", "../ext/x.md", ID_X),
    ("m", "../ext/m.md", ID_M),
    ("n", "../nodir/n.md", ID_N),
    ("y", "../locked/y.md", ID_Y),
)
A_TEXT = doc_text(
    ID_A,
    "A",
    " ".join(f"[{label}][{label}]" for label, _, _ in REFERENCES)
    + "\n\n"
    + "\n".join(f'[{label}]: {path} "{dlid}"' for label, path, dlid in REFERENCES),
    S_A,
)
X_TEXT = doc_text(ID_X, "X", "body of x")
M_TEXT = doc_text(ID_M, "M", "body of m")
Y_TEXT = doc_text(ID_Y, "Y", "body of y")


class OutOfScopeReferenceScenarioTest(ScenarioBase):
    def setUp(self):
        super().setUp()
        self.write("docs/a.md", A_TEXT)
        self.write("ext/x.md", X_TEXT)
        self.write("ext/m.md", M_TEXT)

    def references(self):
        return {r["target_doc_id"]: r for r in self.toc(KEY)["references"]}

    def lock(self, directory):
        locked = self.root / directory
        locked.chmod(0o000)
        self.addCleanup(locked.chmod, 0o755)

    def test_scenario_6_documents_outside_the_target_list_are_found(self):
        before = self.snapshot("docs", "ext")
        result = self.build_ok(KEY, PATHS)
        found = self.references()[ID_X]["check"]
        self.assertEqual(
            found, {"result": "match", "found_path": "ext/x.md", "scope": "ext"}
        )
        self.assertNotIn(ID_X, [f["dlid"] for f in result["reference_findings"]])
        # 参照先として読んだ文書は、索引に入らず、処理した文書に数えない
        self.assertEqual([d["doc_link_id"] for d in self.toc(KEY)["documents"]], [ID_A])
        self.assertEqual(state_store.list_dlid_ids(self.root), [ID_A])
        self.assertEqual(result["change_summary"]["confirmed_documents"], 1)
        # 参照元・参照先の文書は書き換わらない
        self.assertEqual(self.snapshot("docs", "ext"), before)

    def test_scenario_6_naming_the_referenced_documents_does_not_change_the_result(
        self,
    ):
        self.build_ok(KEY, PATHS)
        alone = {dlid: r["check"] for dlid, r in self.references().items()}
        self.build_ok(KEY, [*PATHS, "ext/x.md", "ext/m.md"])
        self.assertEqual(
            {dlid: r["check"] for dlid, r in self.references().items()}, alone
        )

    def test_scenario_6_a_moved_document_outside_the_target_list_is_found(self):
        self.build_ok(KEY, PATHS)
        self.assertEqual(self.references()[ID_M]["check"]["result"], "match")
        self.write("elsewhere/m.md", M_TEXT)
        (self.root / "ext" / "m.md").unlink()
        documents_before = self.snapshot("docs")
        result = self.build_ok(KEY, PATHS)
        self.assertEqual(
            self.references()[ID_M]["check"],
            {
                "result": "path_mismatch",
                "found_path": "elsewhere/m.md",
                "scope": "ext",
            },
        )
        finding = next(f for f in result["reference_findings"] if f["dlid"] == ID_M)
        self.assertEqual(finding["category"], "path_mismatch")
        self.assertEqual(finding["current_path"], "elsewhere/m.md")
        # 参照元は書き換わらない（移動先を書き込まない）
        self.assertEqual(self.snapshot("docs"), documents_before)

    def test_scenario_6_check_links_finds_documents_outside_the_target_list(self):
        self.write("elsewhere/m.md", M_TEXT)
        (self.root / "ext" / "m.md").unlink()
        before = self.snapshot("docs", "ext", "elsewhere")
        code, links = self.check_links(KEY, PATHS)
        self.assertEqual(code, 0, links)
        reported = {f["dlid"]: f for f in links["findings"]}
        self.assertNotIn(ID_X, reported)  # 対象の外にあっても、合っていれば一致になる
        self.assertEqual(reported[ID_M]["category"], "path_mismatch")
        self.assertEqual(reported[ID_M]["current_path"], "elsewhere/m.md")
        # プロジェクトルートの下のどこにも無いものは、推測せずに不在とする
        self.assertEqual(reported[ID_N]["category"], "absent")
        self.assertEqual(reported[ID_N]["absent_reason"], "directory_missing")
        self.assertEqual(links["scope"]["target"]["paths"], PATHS)
        self.assertEqual(links["scope"]["searched_documents"], 3)
        self.assertEqual(self.snapshot("docs", "ext", "elsewhere"), before)

    def test_scenario_6_missing_directory_is_recorded_as_absent(self):
        result = self.build_ok(KEY, PATHS)
        absent = self.references()[ID_N]["check"]
        self.assertEqual(absent["result"], "absent")
        self.assertEqual(absent["scope"], "nodir")
        reasons = {f["dlid"]: f["absent_reason"] for f in result["reference_findings"]}
        self.assertEqual(reasons[ID_N], "directory_missing")
        self.assertFalse((self.root / "nodir").exists())

    def test_scenario_6_unreadable_directory_does_not_stop_the_build(self):
        if os.geteuid() == 0:
            self.skipTest("root は権限で読めなくならない")
        self.write("locked/y.md", Y_TEXT)
        self.lock("locked")
        result = self.build_ok(KEY, PATHS)
        absent = self.references()[ID_Y]["check"]
        self.assertEqual(absent["result"], "absent")
        self.assertEqual(absent["scope"], "locked")
        reasons = {f["dlid"]: f["absent_reason"] for f in result["reference_findings"]}
        self.assertEqual(reasons[ID_Y], "directory_unreadable")
        self.assertEqual(
            [found["path"] for found in result["unsearched_documents"]], ["locked"]
        )
        self.assertTrue(self.toc_bytes(KEY))

    def test_scenario_6_rerun_with_unchanged_scan_keeps_the_toc(self):
        self.build_ok(KEY, PATHS)
        state_before = self.snapshot(".doc-link")
        result = self.build_ok(KEY, PATHS)
        self.assertFalse(result["published"])
        self.assertEqual(self.snapshot(".doc-link"), state_before)


if __name__ == "__main__":
    unittest.main()
