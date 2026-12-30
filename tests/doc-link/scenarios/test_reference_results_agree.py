"""参照の検査（`check-links`）と索引の構築（`index-dlid`・`index-docs`）が、同じ参照に同じ結果を返すこと（DES-016 §7.3）。

1 つの配置を、3 つの入口 script で同じ対象に実行して比べる。対象の文書は、すべて[確定 Index 対象リスト]に入る。
"""

import json
import shutil
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from scenario_support import ScenarioBase, state_store  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[3] / "plugins" / "doc-link"
sys.path.insert(0, str(PLUGIN / "skills" / "index-dlid" / "scripts"))

import index_dlid  # noqa: E402
import link_check  # noqa: E402

KEY = "k"
PATHS = ["docs/a.md", "docs/b.md", "docs/c.md"]
ID_A = "dl-00000a"
ID_B = "dl-00000b"
ID_C = "dl-00000c"
SEC_B = "dl-000001"
TWICE = "dl-000002"
MOVED = "dl-00000d"
GONE = "dl-zzzzzz"
ITEMS = (
    "unverified_links",
    "duplicate_definitions",
    "unsearched_documents",
    "unreadable_scopes",
)

A_TEXT = f"""---
doc_link_id: {ID_A}
---
# A

[match]: b.md "{ID_B}"
[section]: b.md#節 "{SEC_B}"
[duplicate]: b.md#二 "{TWICE}"
[outside]: ../../x.md "{GONE}"
[html]: ../other/x.html "{GONE}"
[missing]: b.md#x "{GONE}"
[absent]: ../none/x.md "{GONE}"
[moved]: ../old/d.md "{MOVED}"
[fragment]: b.md#x "{SEC_B}"
[MATCH]: b.md "{ID_B}"
[unverified]: ../other/bad.md
[plain]: b.md

[inline](b.md "{ID_B}")
"""
B_TEXT = f"""---
doc_link_id: {ID_B}
---
# 節<!-- {SEC_B} -->

# 二<!-- {TWICE} -->
"""
C_TEXT = f"""---
doc_link_id: {ID_C}
---
# 二<!-- {TWICE} -->

[back]: a.md#x "{ID_A}"
"""


class ReferenceResultsAgreeTest(ScenarioBase):
    def setUp(self):
        super().setUp()
        for path, text in zip(PATHS, (A_TEXT, B_TEXT, C_TEXT)):
            self.write(path, text)
        self.write("other/d.md", f"---\ndoc_link_id: {MOVED}\n---\n# D\n")
        self.write("other/x.html", "<p>")
        self.write("other/bad.md", b"\xff\xfe")
        self.write(".doc-link/scopes/broken.json", "{")

    def index_dlid(self):
        code, result = self.run_script(index_dlid, "--key", KEY, "--paths", *PATHS)
        self.assertEqual(code, 0, result)
        return result

    def index_docs(self):
        return self.build_ok(KEY, PATHS)

    def detail(self, result):
        return json.loads(Path(result["detail_path"]).read_text(encoding="utf-8"))

    def records(self):
        return {
            doc_id: state_store.load_dlid_record(self.root, doc_id)
            for doc_id in state_store.list_dlid_ids(self.root)
        }

    def test_the_check_and_both_builds_return_the_same_results(self):
        code, links = self.check_links(KEY, PATHS)
        self.assertEqual(code, 0, links)
        checked = self.detail(links)
        formal = [
            finding
            for finding in checked["findings"]
            if finding["category"] in link_check.FORMAL_CATEGORIES
        ]
        # 比べる結果が空でないことを、先に確かめる
        self.assertEqual(
            {f["category"] for f in formal}, set(link_check.FORMAL_CATEGORIES)
        )
        self.assertGreater(len(checked["findings"]), len(formal))
        for name in ITEMS:
            self.assertTrue(checked[name], name)

        for build in (self.index_dlid, self.index_docs):
            with self.subTest(build=build.__name__):
                result = build()
                detail = self.detail(result)
                self.assertEqual(detail["reference_findings"], formal)
                counts = {
                    category: count
                    for category, count in links["summary"][
                        "findings_by_category"
                    ].items()
                    if category in link_check.FORMAL_CATEGORIES
                }
                self.assertEqual(
                    result["reference_check"],
                    {
                        "summary": {
                            **counts,
                            "match": links["summary"]["matched_references"],
                        },
                        **{name: links["summary"][name] for name in ITEMS},
                    },
                )
                for name in ITEMS:
                    self.assertEqual(detail[name], checked[name], name)
                self.assertEqual(result["warnings"], links["warnings"])

    def test_both_builds_write_the_same_records(self):
        self.index_dlid()
        by_index_dlid = self.records()
        self.assertEqual(set(by_index_dlid), {ID_A, ID_B, ID_C})
        shutil.rmtree(self.root / ".doc-link" / "documents")
        self.index_docs()
        self.assertEqual(self.records(), by_index_dlid)
        # 逆の順でも、書き換えない
        self.assertFalse(self.index_dlid()["published"])

    def test_a_state_with_the_old_values_is_rebuilt_without_a_migration(self):
        """旧い版は、見つからない参照先を区別せずに記録し、`unresolved` があれば最終検査状態を `failure` にした。"""
        for build in (self.index_dlid, self.index_docs):
            with self.subTest(build=build.__name__):
                build()
                expected = self.records()
                old = json.loads(json.dumps(expected[ID_A]))
                old["last_check"] = {"result": "failure"}
                for entry in old["references"]:
                    dlid = entry["target_section_id"] or entry["target_doc_id"]
                    unresolved = entry["check"]["result"] == "unresolved"
                    entry.update(
                        kind="unknown",
                        target_doc_id=dlid,
                        target_section_id=None,
                        check={
                            "scope": "" if unresolved else "docs",
                            "result": "unresolved" if unresolved else "absent",
                            "found_path": None,
                        },
                    )
                state_store.save_dlid_record(self.root, "test", old)

                first = build()
                self.assertTrue(first["published"])
                # 文書の内容・パス・参照記述は変わっていないので、変更としては現れない
                self.assertEqual(first["change_summary"]["documents"]["unchanged"], 3)
                self.assertEqual(self.records(), expected)
                saved = self.snapshot(".doc-link")
                self.assertFalse(build()["published"])
                self.assertEqual(self.snapshot(".doc-link"), saved)


if __name__ == "__main__":
    unittest.main()
