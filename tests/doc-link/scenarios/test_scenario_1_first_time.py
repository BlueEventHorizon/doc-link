"""横断シナリオ 1（初回。DES-009 §3、受け入れ基準 1）。

DLID 付与操作 → 対象指定 → ID 確認 → 変更集合 → 必要情報 → 参照実走査 → [ToC]確定 → 検索可能、を
各 SKILL の入口 script を通して 1 本の流れで確かめる。AI の生成は固定値の差し込みで代替する。
"""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from scenario_support import (  # noqa: E402
    FIXED,
    ScenarioBase,
    document_id_in,
    query_docs,
    section_id_in,
    strip_dlids,
)

import index_dlid  # noqa: E402
from content_hash import title_value  # noqa: E402

KEY = "k"
PATHS = ["docs/a.md", "docs/b.md"]
A_ORIGINAL = "# Alpha\n\nalpha body\n\n## Part\n\npart body\n"
B_ORIGINAL = "# Beta\n\nsee [alpha](a.md)\n"


class FirstTimeScenarioTest(ScenarioBase):
    def setUp(self):
        super().setUp()
        self.write("docs/a.md", A_ORIGINAL)
        self.write("docs/b.md", B_ORIGINAL)

    def written_ids(self):
        """付与された[DLID]を、文書から読む（`embed-dlid` は件数だけを返す。要件 D-040）。"""
        documents = {path: document_id_in(self.read(path)) for path in PATHS}
        sections = {
            ("docs/a.md", "Part"): section_id_in(self.read("docs/a.md"), "Part")
        }
        return documents, sections

    def test_scenario_1_from_embedding_to_searchable(self):
        # 1. DLID 付与操作。書き込まれた差分は[DLID]だけで、管理状態は[文書スコープ]の記録だけが作られる
        code, embedded = self.embed(KEY, PATHS)
        self.assertEqual(code, 0, embedded)
        self.assertEqual(embedded["state"], "完了")
        self.assertEqual(strip_dlids(self.read("docs/a.md")), A_ORIGINAL)
        self.assertEqual(strip_dlids(self.read("docs/b.md")), B_ORIGINAL)
        self.assertTrue(self.read("docs/a.md").startswith("---\ndoc_link_id: dl-"))
        self.assertEqual(list(self.state_snapshot()), [".doc-link/scopes/k.json"])
        # a.md は H1 と H2、b.md は H1 だけである（文書の ID 2 件、セクション ID 3 件）
        self.assertEqual(
            embedded["written_counts"],
            {"document_ids": 2, "section_ids": 3, "replaced": 0},
        )
        documents, sections = self.written_ids()
        id_a, id_b = documents["docs/a.md"], documents["docs/b.md"]
        section_part = sections[("docs/a.md", "Part")]
        self.assertEqual(len({id_a, id_b, section_part}), 3)

        # 2. 構築前は未構築と判定され、検索はできない
        code, stale = self.check_toc(KEY, PATHS)
        self.assertEqual((code, stale["status"]), (0, "not_built"))
        code, prepared = self.run_script(
            query_docs,
            "--task",
            "調べもの",
            "--key",
            KEY,
            "--paths",
            *PATHS,
            command="prepare",
        )
        self.assertEqual((code, prepared["action"]), (0, "initial_build_required"))

        # 3. index-docs を、対象指定から確定まで進める
        docs_before = self.snapshot("docs")
        code, invoked = self.advance(KEY, PATHS)
        self.assertEqual(code, 0, invoked)
        self.assertEqual(invoked["action"], "invoke_toc_updater")
        requested = [
            d["doc_link_id"] for b in invoked["batches"] for d in b["documents"]
        ]
        self.assertEqual(sorted(requested), sorted([id_a, id_b]))
        # 確定する前なので、[確定 ToC]のファイルは無い
        self.assertFalse((self.root / ".doc-link" / "toc" / f"{KEY}.json").exists())
        for doc_id in requested:
            code, stored = self.submit(KEY, PATHS, invoked["build_id"], doc_id)
            self.assertEqual(code, 0, stored)
        code, done = self.advance(KEY, PATHS, "--build-id", invoked["build_id"])
        self.assertEqual(code, 0, done)
        self.assertEqual(done["action"], "done")
        self.assertEqual(done["state"], "完了")
        self.assertEqual(done["publication_state"], "確定 ToC あり")
        self.assertEqual((done["version"], done["published"]), (1, True))
        self.assertEqual(done["excluded_counts"], {"missing": 0, "duplicate": 0})
        self.assertEqual(done["reference_check"]["summary"], {})
        self.assertEqual(self.snapshot("docs"), docs_before)

        toc = self.toc(KEY)
        self.assertEqual(
            sorted(d["doc_link_id"] for d in toc["documents"]), sorted([id_a, id_b])
        )
        self.assertIn(section_part, [s["section_id"] for s in toc["sections"]])
        info = self.info(id_a)
        self.assertEqual(info["title"], "Alpha")
        self.assertEqual(info["path"], "docs/a.md")
        self.assertEqual(info["purpose"], FIXED["purpose"])

        # 4. check-toc は最新と判定する
        code, fresh = self.check_toc(KEY, PATHS)
        self.assertEqual((code, fresh["status"]), (0, "up_to_date"))
        self.assertEqual(fresh["documents"], [])

        # 5. query-docs の検索前検査は、検索可能（invoke_query_worker）を返し、結果を返せる
        state_before = self.state_snapshot()
        code, prepared = self.run_script(
            query_docs,
            "--task",
            "調べもの",
            "--key",
            KEY,
            "--paths",
            *PATHS,
            command="prepare",
        )
        self.assertEqual(code, 0, prepared)
        self.assertEqual(prepared["action"], "invoke_query_worker")
        self.assertEqual(prepared["freshness"], "current")
        self.assertEqual(prepared["toc_version"], 1)
        search_id = prepared["search_id"]
        # 文書が少ないので担当は 1 つ。検索 AI は ID を見ず、文書を 1 件ずつ受け取り、見出しで答える
        self.assertEqual(prepared["workers"], [f"{search_id}-1"])
        items = self.work_through(
            prepared["workers"][0],
            lambda item: (
                {"relevance": "yes", "reason": "固定の理由", "headings": ["Part"]}
                if item["title"] == "Alpha"
                else {"relevance": "no"}
            ),
        )
        self.assertEqual([item["title"] for item in items], ["Alpha", "Beta"])
        code, found = self.run_script(
            query_docs, "--search-id", search_id, command="collect"
        )
        self.assertEqual(code, 0, found)
        self.assertEqual(
            [
                (d["doc_link_id"], d["recorded_path"], d["relevance"])
                for d in found["documents"]
            ],
            [(id_a, "docs/a.md", "yes")],
        )
        self.assertEqual(
            [s["section_id"] for s in found["documents"][0]["sections"]],
            [section_part],
        )
        # 判断がつかない文書（maybe）は、取りこぼさないために結果へ含まれる。yes と maybe が両方入る
        code, prepared = self.run_script(
            query_docs,
            "--task",
            "調べもの",
            "--key",
            KEY,
            "--paths",
            *PATHS,
            command="prepare",
        )
        self.assertEqual(code, 0, prepared)
        self.work_through(
            prepared["workers"][0],
            lambda item: (
                {"relevance": "yes", "reason": "固定の理由", "headings": ["Part"]}
                if item["title"] == "Alpha"
                else {"relevance": "maybe", "reason": "判断がつかない"}
            ),
        )
        code, found = self.run_script(
            query_docs, "--search-id", prepared["search_id"], command="collect"
        )
        self.assertEqual(code, 0, found)
        self.assertEqual(
            [(d["doc_link_id"], d["relevance"]) for d in found["documents"]],
            [(id_a, "yes"), (id_b, "maybe")],
        )
        self.assertEqual(self.state_snapshot(), state_before)
        self.assertEqual(self.snapshot("docs"), docs_before)

        # 6. resolve-dlid が、文書と[セクション ID]を解決できる
        document = self.resolve_one(id_a)
        self.assertEqual(
            (document["status"], document["kind"], document["path"]),
            ("resolved", "document", "docs/a.md"),
        )
        self.assertEqual(document["content_hash"], title_value(info["content_hash"]))
        section = self.resolve_one(section_part)
        self.assertEqual(
            (section["status"], section["kind"], section["path"]),
            ("resolved", "section", "docs/a.md"),
        )
        self.assertEqual(section["heading"], f"Part<!-- {section_part} -->")
        self.assertEqual(section["anchor"], "part")
        self.assertEqual(self.snapshot("docs"), docs_before)
        self.assertEqual(self.state_snapshot(), state_before)


class SameRecordsTest(ScenarioBase):
    """[ToC]の構築（`index-docs`）と[DLID 索引]の構築（`index-dlid`）で、[DLID 記録]の値が同じになる（AC-061）。"""

    def test_index_docs_and_index_dlid_write_the_same_dlid_records(self):
        self.write("docs/a.md", A_ORIGINAL)
        self.write("docs/b.md", B_ORIGINAL)
        code, embedded = self.embed(KEY, PATHS)
        self.assertEqual(code, 0, embedded)

        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        other_root = Path(other.name)
        for path in PATHS:
            target = other_root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((self.root / path).read_bytes())

        code, built = self.build(KEY, PATHS)
        self.assertEqual(code, 0, built)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = index_dlid.main(
                ["--project-root", str(other_root), "--key", KEY, "--paths", *PATHS]
            )
        self.assertEqual(code, 0, out.getvalue())

        via_toc = self.snapshot(".doc-link/documents")
        via_index = {
            str(p.relative_to(other_root)): p.read_bytes()
            for p in sorted((other_root / ".doc-link" / "documents").rglob("*"))
            if p.is_file()
        }
        self.assertEqual(len(via_toc), 2)
        self.assertEqual(via_toc, via_index)
        self.assertEqual(
            self.snapshot(".doc-link/scopes"),
            {
                str(p.relative_to(other_root)): p.read_bytes()
                for p in sorted((other_root / ".doc-link" / "scopes").rglob("*"))
                if p.is_file()
            },
        )


if __name__ == "__main__":
    unittest.main()
