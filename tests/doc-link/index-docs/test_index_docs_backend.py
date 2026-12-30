"""`index-docs` の[検索基盤]（[doc-db]・[ToC]・切り替え）のテスト。AC-036〜AC-042・AC-045・AC-048。

[doc-db]は、`FakeDocDb` で模す（接続・同期のジョブ・検索）。基盤判定（`backend_select.decide`）は、各テストが決める。
"""

import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(
    0, str(PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "index-docs" / "scripts")
)
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import backend_select  # noqa: E402
import docdb_client  # noqa: E402
import docdb_runtime  # noqa: E402
import index_docs  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase, run_json, submit_args  # noqa: E402
import state_fixtures  # noqa: E402
import state_store  # noqa: E402
import toc_check  # noqa: E402
from test_index_docs import (  # noqa: E402
    A_TEXT,
    B_TEXT,
    FIXED,
    ID_A,
    ID_B,
)

ALL = ["docs/a.md", "docs/b.md"]


class FakeDocDb:
    """[doc-db]の同期の入口を模す。`jobs` は、状態の応答（dict か例外）を順に返す。"""

    def __init__(self, jobs=None, start=None, contract=False):
        self.contract = contract
        self.jobs = list(jobs) if jobs is not None else None
        self.start = start
        self.synced = []

    def sync_documents(self, key, series, documents):
        self.synced.append((key, series, documents))
        if isinstance(self.start, Exception):
            raise self.start
        return self.start or {"job_id": "J"}

    def get_sync_status(self, job_id):
        if self.jobs is None:
            job = {
                "status": "done",
                "processed": len(self.synced[-1][2]),
                "skipped": 0,
                "failed": 0,
            }
            if self.contract:
                job["document_errors"] = []
            return job
        step = self.jobs.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


def docdb_decision(client):
    return backend_select.Decision(
        backend_select.BACKEND_DOCDB, startup="not_attempted", client=client
    )


class Base(ProjectTestCase):
    def setUp(self):
        super().setUp()
        self.write("docs/a.md", A_TEXT)
        self.write("docs/b.md", B_TEXT)
        self.decisions = []

    def decide_with(self, decision):
        def decide(root, startup=None):
            self.decisions.append(decision)
            return decision

        patcher = mock.patch.object(backend_select, "decide", side_effect=decide)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_main(self, command, *args):
        return run_json(
            index_docs.main, [command, "--project-root", str(self.root), *args]
        )

    def advance(self, *extra, paths=ALL):
        return self.run_main("advance", "--key", "k", "--paths", *paths, *extra)

    def complete_generation(self, result):
        """`toc-updater` を模し、依頼された文書へ固定値を差し込む。"""
        build_id = result["build_id"]
        for batch in result["batches"]:
            for document in batch["documents"]:
                code, stored = self.run_main(
                    "submit",
                    "--key",
                    "k",
                    "--paths",
                    *ALL,
                    "--build-id",
                    build_id,
                    *submit_args(document["doc_link_id"], FIXED),
                )
                self.assertEqual(code, 0, stored)
        return self.advance("--build-id", build_id)

    def info(self, doc_id):
        return state_fixtures.load_document(self.root, doc_id)


class DocdbBuildTest(Base):
    def test_the_default_builds_the_machine_toc_syncs_doc_db_and_generates_nothing(
        self,
    ):
        # AC-036: AI 生成フィールドを作らず、[doc-db]を更新する
        client = FakeDocDb()
        self.decide_with(docdb_decision(client))
        code, result = self.advance()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["action"], "done")
        self.assertEqual(result["backend"], "doc-db")
        self.assertIsNone(result["backend_switch"])
        self.assertEqual(result["generated_count"], 0)
        self.assertEqual(result["docdb_sync"]["status"], "synced")
        self.assertEqual(result["docdb_sync"]["listed"], 2)
        self.assertEqual(len(client.synced), 1)
        self.assertEqual([d["path"] for d in client.synced[0][2]], ALL)
        toc = state_store.load_confirmed_toc(self.root, "k")
        self.assertEqual({d["doc_link_id"] for d in toc["documents"]}, {ID_A, ID_B})
        self.assertTrue(toc["sections"])

    def test_documents_have_no_ai_fields_and_are_marked_unfilled(self):
        self.decide_with(docdb_decision(FakeDocDb()))
        self.advance()
        info = self.info(ID_A)
        self.assertEqual(
            (info["purpose"], info["summary"], info["tasks"], info["keywords"]),
            ("", [], [], []),
        )
        self.assertEqual(info["content_hash"], "")
        self.assertIsNotNone(info["applied_hash"])

    def test_the_contract_warning_is_added_unless_the_contract_is_met(self):
        self.decide_with(docdb_decision(FakeDocDb()))
        _, result = self.advance()
        self.assertTrue(any("契約" in w for w in result["warnings"]))
        self.decide_with(docdb_decision(FakeDocDb(contract=True)))
        _, result = self.advance()
        self.assertFalse(any("契約" in w for w in result["warnings"]))

    def test_a_rerun_without_changes_publishes_nothing_new_but_syncs_again(self):
        client = FakeDocDb()
        self.decide_with(docdb_decision(client))
        self.advance()
        before = self.snapshot(".doc-link")
        _, result = self.advance()
        self.assertFalse(result["published"])
        self.assertEqual(self.snapshot(".doc-link"), before)
        self.assertEqual(len(client.synced), 2)

    def test_a_moved_and_a_deleted_document_are_reflected_in_the_next_list(self):
        # AC-043: 一覧が[確定 ToC]の所属と現在のパスから作られる
        client = FakeDocDb()
        self.decide_with(docdb_decision(client))
        self.advance()
        (self.root / "docs" / "b.md").rename(self.root / "docs" / "moved.md")
        (self.root / "docs" / "a.md").unlink()
        code, result = self.advance(paths=["docs/moved.md"])
        self.assertEqual(code, 0, result)
        self.assertEqual([d["path"] for d in client.synced[-1][2]], ["docs/moved.md"])
        self.assertEqual(self.info(ID_B)["path"], "docs/moved.md")

    def test_a_content_change_keeps_the_old_ai_fields_and_leaves_them_stale(self):
        # AC-045: doc-db を使っている間に変更された文書の AI 生成フィールドは、ToC へ切り替えた後に再生成される
        toc_decision = backend_select.Decision(backend_select.BACKEND_TOC, forced=True)
        self.decide_with(toc_decision)
        code, result = self.advance()
        self.assertEqual(result["action"], "invoke_toc_updater")
        code, result = self.complete_generation(result)
        self.assertEqual(result["action"], "done")
        self.assertEqual(self.info(ID_B)["purpose"], FIXED["purpose"])

        self.decide_with(docdb_decision(FakeDocDb()))
        self.write("docs/b.md", B_TEXT + "\nmore\n")
        code, result = self.advance()
        self.assertEqual(result["action"], "done")
        info = self.info(ID_B)
        self.assertEqual(info["purpose"], FIXED["purpose"])  # 既存の値は残る
        self.assertNotEqual(info["content_hash"], info["applied_hash"])  # 古い

        self.decide_with(toc_decision)
        code, result = self.advance()
        self.assertEqual(result["action"], "invoke_toc_updater")
        generating = [
            d["doc_link_id"] for b in result["batches"] for d in b["documents"]
        ]
        self.assertEqual(generating, [ID_B])  # 変わった文書だけ。a は再生成しない

    def test_switching_to_toc_by_the_setting_generates_every_unfilled_document(self):
        self.decide_with(docdb_decision(FakeDocDb()))
        self.advance()
        self.decide_with(
            backend_select.Decision(backend_select.BACKEND_TOC, forced=True)
        )
        code, result = self.advance()
        self.assertEqual(result["action"], "invoke_toc_updater")
        self.assertEqual(result["backend"], "toc")
        self.assertTrue(result["forced"])
        self.assertIsNone(result["backend_switch"])
        generating = {
            d["doc_link_id"] for b in result["batches"] for d in b["documents"]
        }
        self.assertEqual(generating, {ID_A, ID_B})
        code, done = self.complete_generation(result)
        self.assertEqual(done["action"], "done")
        self.assertEqual(done["generated_count"], 2)
        self.assertEqual(self.info(ID_A)["purpose"], FIXED["purpose"])
        check = toc_check.check_toc(self.root, "k")
        self.assertEqual(
            (check.status, check.ai_needed, check.ai_unfilled), ("up_to_date", 0, 0)
        )


class DocdbFailureDuringBuildTest(Base):
    """導入済みの[doc-db]の同期が失敗したとき、切り替えず、止まって報告する（AC-039・AC-040・AC-051）。"""

    def assert_stopped_after_publishing_the_machine_toc(self, code, result):
        self.assertEqual(code, 0, result)
        self.assertEqual(result["action"], "docdb_failed")
        self.assertTrue(result["dlid_index"]["ready"])
        self.assertEqual([o["id"] for o in result["options"]], ["retry", "toc"])
        self.assertIsNone(result["options"][0]["argument"])
        self.assertEqual(result["options"][1]["argument"], "--docdb-startup toc")
        self.assertTrue(result["toc_published"])
        self.assertIn("toc_version", result)
        self.assertTrue(state_store.confirmed_toc_path(self.root, "k").exists())
        # 切り替えない: ToC の生成の依頼を作らず、通知も持たない
        self.assertNotIn("build_id", result)
        self.assertNotIn("batches", result)
        self.assertNotIn("backend_switch", result)

    def test_an_openai_failure_in_the_sync_stops_after_publishing_the_machine_toc(
        self,
    ):
        job = {"status": "done", "failed": 0, "errors": ['path "docs/a.md": embed: x']}
        self.decide_with(docdb_decision(FakeDocDb([job])))
        code, result = self.advance()
        self.assert_stopped_after_publishing_the_machine_toc(code, result)
        self.assertEqual(result["reason_code"], "docdb_openai_failed")
        self.assertTrue(result["cause_presumed"])
        self.assertEqual(len(self.decisions), 1)

    def test_no_response_after_the_retry_stops_and_reports_a_likely_defect(self):
        error = docdb_client.TransportError(
            "x", "TransportError（TimeoutError）", timed_out=True
        )
        error.retried = True
        self.decide_with(docdb_decision(FakeDocDb(start=error)))
        code, result = self.advance()
        self.assert_stopped_after_publishing_the_machine_toc(code, result)
        self.assertEqual(result["reason_code"], "docdb_no_response")
        self.assertTrue(result["retried"])
        self.assertTrue(result["likely_defect"])
        self.assertIn("不具合の可能性が高い", result["message"])

    def test_a_dropped_connection_stops_without_a_likely_defect(self):
        error = docdb_client.TransportError("x", "TransportError（OSError）")
        error.retried = True
        self.decide_with(docdb_decision(FakeDocDb(start=error)))
        code, result = self.advance()
        self.assert_stopped_after_publishing_the_machine_toc(code, result)
        self.assertFalse(result["likely_defect"])

    def test_a_stop_generates_no_ai_fields(self):
        error = docdb_client.TransportError("x", "TransportError（OSError）")
        self.decide_with(docdb_decision(FakeDocDb(start=error)))
        _, result = self.advance()
        self.assertEqual(result["action"], "docdb_failed")
        self.assertTrue(result["dlid_index"]["ready"])
        self.assertEqual(self.info(ID_A)["purpose"], "")
        self.assertEqual(self.info(ID_B)["purpose"], "")
        # 機械取得の[確定 ToC]は止まる前に確定している。もう一度止まっても、何も書かない
        before = self.saved_files()
        self.assertEqual(self.advance()[1]["action"], "docdb_failed")
        self.assertEqual(self.saved_files(), before)

    def test_choosing_toc_after_a_stop_builds_as_toc_with_the_notice_and_the_count(
        self,
    ):
        # AC-041・AC-042: 利用者が「今回は ToC で続ける」を選んだ再実行
        error = docdb_client.TransportError("x", "TransportError（OSError）")
        self.decide_with(docdb_decision(FakeDocDb(start=error)))
        self.advance()
        switch = backend_select.Switch(
            backend_select.REASON_STARTUP_DECLINED, "利用者の選択"
        )
        self.decide_with(
            backend_select.Decision(
                backend_select.BACKEND_TOC, startup="not_attempted", switch=switch
            )
        )
        code, result = self.advance()
        self.assertEqual(result["action"], "invoke_toc_updater")
        self.assertEqual(result["backend"], "toc")
        self.assertEqual(
            result["backend_switch"]["reason_code"], "docdb_startup_declined"
        )
        self.assertEqual(result["backend_switch"]["ai_fields_needed"], 2)
        self.assertIn("2 件", result["backend_switch"]["notice"])
        code, done = self.complete_generation(result)
        self.assertEqual(done["action"], "done")
        self.assertEqual(done["backend"], "toc")
        self.assertEqual(
            done["backend_switch"]["reason_code"], "docdb_startup_declined"
        )
        self.assertEqual(done["generated_count"], 2)

    def test_trying_again_after_a_stop_syncs_doc_db_again(self):
        error = docdb_client.TransportError("x", "TransportError（OSError）")
        self.decide_with(docdb_decision(FakeDocDb(start=error)))
        _, stopped = self.advance()
        self.assertEqual(stopped["action"], "docdb_failed")
        client = FakeDocDb()
        self.decide_with(docdb_decision(client))
        code, done = self.advance()
        self.assertEqual(code, 0, done)
        self.assertEqual(done["action"], "done")
        self.assertEqual(done["backend"], "doc-db")
        self.assertEqual(done["docdb_sync"]["status"], "synced")
        self.assertEqual(len(client.synced), 1)

    def test_a_fault_in_the_sync_exits_4_after_publishing_the_machine_toc(self):
        # AC-040: 再試行できない失敗は、選択肢を示さず、失敗として返す
        job = {
            "status": "done",
            "errors": ['path "docs/a.md": local_path を解決できません'],
        }
        self.decide_with(docdb_decision(FakeDocDb([job])))
        code, result = self.advance()
        self.assertEqual(code, index_docs.EXIT_SYNC_FAILED)
        self.assertTrue(result["toc_published"])
        self.assertEqual(result["backend"], "doc-db")
        self.assertIsNone(result["backend_switch"])
        self.assertIn("local_path を解決できません", "".join(result["errors"]))
        self.assertNotIn("options", result)
        self.assertTrue(state_store.confirmed_toc_path(self.root, "k").exists())
        self.assertNotIn("build_id", result)

    def test_an_uninstalled_doc_db_builds_as_toc_without_a_notice(self):
        # AC-038: 未導入は利用者の状態。何も知らせず、ToC で構築を完了する
        decision = backend_select.Decision(backend_select.BACKEND_TOC, startup="failed")
        self.decide_with(decision)
        code, result = self.advance()
        self.assertEqual(result["action"], "invoke_toc_updater")
        self.assertIsNone(result["backend_switch"])
        code, done = self.complete_generation(result)
        self.assertEqual(done["action"], "done")
        self.assertEqual(done["backend"], "toc")
        self.assertIsNone(done["backend_switch"])
        self.assertEqual(done["generated_count"], 2)

    def test_the_users_choice_needs_no_generation_when_every_document_is_filled(self):
        self.decide_with(
            backend_select.Decision(backend_select.BACKEND_TOC, forced=True)
        )
        _, result = self.advance()
        self.complete_generation(result)
        switch = backend_select.Switch(
            backend_select.REASON_STARTUP_DECLINED, "利用者の選択"
        )
        self.decide_with(
            backend_select.Decision(
                backend_select.BACKEND_TOC, startup="not_attempted", switch=switch
            )
        )
        code, result = self.advance()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["action"], "done")
        self.assertEqual(result["backend"], "toc")
        self.assertEqual(
            result["backend_switch"]["reason_code"], "docdb_startup_declined"
        )
        self.assertEqual(result["backend_switch"]["ai_fields_needed"], 0)


class SettingTest(Base):
    def config(self, text):
        path = self.root / ".doc-link" / "config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_the_forced_switch_in_the_setting_never_touches_doc_db(self):
        # AC-037
        self.config('{"backend": "toc"}')
        with mock.patch.object(
            docdb_runtime, "ensure_available", side_effect=AssertionError("接続しない")
        ):
            code, result = self.advance()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["backend"], "toc")
        self.assertTrue(result["forced"])
        self.assertIsNone(result["backend_switch"])
        self.assertEqual(result["action"], "invoke_toc_updater")

    def advance_without_connecting(self):
        with mock.patch.object(
            docdb_runtime, "ensure_available", side_effect=AssertionError("接続しない")
        ):
            code, result = self.advance()
        self.assertEqual(code, 1)
        self.assertIn(".doc-link/config.json", result["errors"][0])
        return result

    def test_an_invalid_setting_stops_the_build_without_writing_anything(self):
        # AC-048
        for text in ('{"symlinks": "x"}', '{"unknown": 1}', "{broken"):
            with self.subTest(text=text):
                self.config(text)
                before = self.snapshot()
                self.advance_without_connecting()
                self.assertEqual(self.snapshot(), before)

    def test_an_invalid_forced_switch_stops_only_the_toc(self):
        # AC-048: [DLID 索引]は完成させてから、原因を返す
        self.config('{"backend": "doc-db"}')
        result = self.advance_without_connecting()
        self.assertTrue(result["dlid_index"]["ready"])
        self.assertFalse((self.root / ".doc-link" / "toc").exists())

    def test_there_is_no_per_call_override_of_the_forced_switch(self):
        with self.assertRaises(SystemExit) as raised:
            with contextlib.redirect_stderr(io.StringIO()):
                index_docs.main(
                    ["advance", "--key", "k", "--paths", "a.md", "--backend", "toc"]
                )
        self.assertEqual(raised.exception.code, 2)


#: 他のテストが `decide` を差し替える前の、実物
REAL_DECIDE = backend_select.decide


class StartupPermissionTest(Base):
    """AC-047: 接続できないとき、利用者の許可を得てから起動する。許可の前は、構築しない。"""

    def use_real_decide(self, availability):
        self.allowed = []

        def provider(allow_startup=False):
            self.allowed.append(allow_startup)
            return availability

        def decide(root, startup=None):
            return REAL_DECIDE(root, provider, startup)

        patcher = mock.patch.object(backend_select, "decide", side_effect=decide)
        patcher.start()
        self.addCleanup(patcher.stop)

    def required(self):
        return docdb_runtime.Availability(
            docdb_runtime.STATUS_STARTUP_REQUIRED,
            "not_attempted",
            detail="接続できない",
        )

    def assert_only_the_dlid_index_is_written(self, result):
        """[doc-db]の回答を待つ間も、[DLID 索引]は完成している。[ToC]は作らない。"""
        self.assertTrue(result["dlid_index"]["ready"])
        self.assertEqual(state_store.list_dlid_ids(self.root), [ID_A, ID_B])
        self.assertEqual(state_store.list_scope_keys(self.root), ["k"])
        self.assertFalse((self.root / ".doc-link" / "toc").exists())
        work = self.root / ".temp" / "doc-link" / "index-docs"
        self.assertEqual([p for p in work.rglob("*") if p.is_file()], [])

    def test_without_an_answer_it_asks_and_writes_only_the_dlid_index(self):
        self.use_real_decide(self.required())
        code, result = self.advance()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["action"], "confirm_docdb_startup")
        self.assertEqual(
            [o["argument"] for o in result["options"]],
            ["--docdb-startup start", "--docdb-startup toc"],
        )
        self.assertEqual(self.allowed, [False])
        self.assert_only_the_dlid_index_is_written(result)

    def test_the_permission_starts_and_the_build_uses_doc_db(self):
        client = FakeDocDb()
        self.use_real_decide(
            docdb_runtime.Availability(
                docdb_runtime.STATUS_AVAILABLE, "succeeded", client=client
            )
        )
        code, result = self.advance("--docdb-startup", "start")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.allowed, [True])
        self.assertEqual((result["action"], result["backend"]), ("done", "doc-db"))
        self.assertEqual(result["startup"], "succeeded")

    def test_a_failed_start_stops_without_building_or_switching(self):
        self.use_real_decide(
            docdb_runtime.Availability(
                docdb_runtime.STATUS_UNAVAILABLE,
                "failed",
                docdb_runtime.CAUSE_RECONNECT_FAILED,
                "10 秒以内に接続できなかった",
            )
        )
        code, result = self.advance("--docdb-startup", "start")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["action"], "docdb_startup_failed")
        self.assertEqual(result["cause"], "reconnect_failed")
        self.assertNotIn("backend_switch", result)
        self.assert_only_the_dlid_index_is_written(result)

    def test_declining_builds_as_toc_with_the_notice(self):
        self.use_real_decide(self.required())
        code, result = self.advance("--docdb-startup", "toc")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.allowed, [])
        self.assertEqual(result["action"], "invoke_toc_updater")
        self.assertEqual(result["backend"], "toc")
        self.assertEqual(
            result["backend_switch"]["reason_code"], "docdb_startup_declined"
        )
        code, done = self.complete_generation(result)
        self.assertEqual(
            done["backend_switch"]["reason_code"], "docdb_startup_declined"
        )

    def test_the_answer_is_refused_on_a_continued_build(self):
        code, result = self.advance("--build-id", "x", "--docdb-startup", "start")
        self.assertEqual(code, 1)
        self.assertIn("--docdb-startup", result["errors"][0])


if __name__ == "__main__":
    unittest.main()
