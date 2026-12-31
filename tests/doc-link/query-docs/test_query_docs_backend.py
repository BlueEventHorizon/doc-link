"""`query-docs` の[検索基盤]（[doc-db]・[ToC]・切り替え・自動更新）のテスト。AC-036〜AC-044・AC-048・AC-049。

[doc-db]は、`FakeDocDb` で模す。基盤判定（`backend_select.decide`）は、各テストが決める。
"""

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import backend_select  # noqa: E402
import scope_registry  # noqa: E402
import docdb_client  # noqa: E402
import docdb_runtime  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import state_fixtures  # noqa: E402
import state_store  # noqa: E402
from target_spec import TargetSpec  # noqa: E402
from test_query_docs import (  # noqa: E402
    A_TEXT,
    ID_A,
    ID_B,
    KEY,
    SEC_A,
    TASK,
    TITLE_A,
    QueryTestBase,
)


class FakeDocDb:
    def __init__(
        self, job=None, query=None, query_error=None, sync_error=None, contract=False
    ):
        self.job = job or {"status": "done", "processed": 2, "skipped": 0, "failed": 0}
        if contract:
            # 契約を満たす doc-db は、同期の応答に document_errors を持つ
            self.job = {
                **self.job,
                "document_errors": self.job.get("document_errors", []),
            }
        self.query_response = query if query is not None else {"results": []}
        self.query_error = query_error
        self.sync_error = sync_error
        self.synced = []
        self.queried = []

    def sync_documents(self, key, series, documents):
        self.synced.append((key, series, documents))
        if self.sync_error is not None:
            raise self.sync_error
        return {"job_id": "J"}

    def get_sync_status(self, job_id):
        return self.job

    def query(self, key, series, query, mode, top_n):
        self.queried.append((key, series, query, mode, top_n))
        if self.query_error is not None:
            raise self.query_error
        return self.query_response


#: 他のテストが `decide` を差し替える前の、実物
REAL_DECIDE = backend_select.decide


def hit(path, heading_path="", score=0.9):
    return {"path": path, "heading_path": heading_path, "text": "t", "score": score}


class Base(QueryTestBase):
    def use(self, decision):
        patcher = mock.patch.object(backend_select, "decide", return_value=decision)
        patcher.start()
        self.addCleanup(patcher.stop)

    def use_docdb(self, client):
        self.use(
            backend_select.Decision(
                backend_select.BACKEND_DOCDB, startup="not_attempted", client=client
            )
        )

    def use_toc(self, forced=True, switch=None):
        self.use(
            backend_select.Decision(
                backend_select.BACKEND_TOC, forced=forced, switch=switch
            )
        )

    def unfill(self, *doc_ids):
        """[doc-db]を使う構築が作る、[AI 生成フィールド]が未生成の[文書情報]にする。"""
        for doc_id in doc_ids:
            info = state_fixtures.load_document(self.root, doc_id)
            info.update(
                {
                    "purpose": "",
                    "summary": [],
                    "tasks": [],
                    "keywords": [],
                    "content_hash": "",
                }
            )
            state_fixtures.save_document(self.root, "test", info)

    def stale(self, doc_id):
        info = state_fixtures.load_document(self.root, doc_id)
        info["content_hash"] = "0" * 64
        state_fixtures.save_document(self.root, "test", info)


class DocdbSearchTest(Base):
    def test_up_to_date_syncs_then_searches_and_returns_mapped_documents(self):
        # AC-036・AC-044
        self.build()
        client = FakeDocDb(
            query={
                "results": [
                    hit("b.md"),
                    hit("a.md", f"A {SEC_A}"),
                    hit("old.md"),
                ]
            }
        )
        self.use_docdb(client)
        code, result = self.prepare()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["action"], "docdb_result")
        self.assert_result_file(result)
        self.assertEqual(result["backend"], "doc-db")
        self.assertIsNone(result["backend_switch"])
        self.assertEqual(result["freshness"], "current")
        self.assertEqual(
            result["toc_version"],
            state_store.load_confirmed_toc(self.root, KEY)["version"],
        )
        documents = result["documents"]
        self.assertEqual([d["doc_link_id"] for d in documents], [ID_B, ID_A])
        self.assertEqual({d["relevance"] for d in documents}, {"maybe"})
        self.assertEqual(
            documents[1]["sections"], [{"section_id": SEC_A, "heading": "A"}]
        )
        self.assertEqual(result["unmapped"], 1)
        self.assertEqual(result["sync"]["listed"], 2)
        for name in ("order_notice", "limit_notice", "path_notice"):
            self.assertTrue(result[name])
        self.assertNotIn("search_id", result)
        self.assertEqual(len(client.synced), 1)
        self.assertEqual(client.queried[0][2:4], (TASK, "rerank"))
        self.assertTrue(any("契約" in w for w in result["warnings"]))

    def test_rerank_failure_does_not_return_unreranked_documents(self):
        self.build()
        client = FakeDocDb(
            contract=True,
            query={
                "results": [hit("a.md")],
                "warnings": ["rerank failed, kept merged order: provider detail"],
            },
        )
        self.use_docdb(client)
        code, result = self.prepare()
        self.assertEqual(code, 1, result)
        self.assertIn("リランクが失敗", " ".join(result["errors"]))
        # REQ-006 FR-021: doc-db が返した警告の文を、書き換えずに含める
        self.assertIn(
            "doc-db が返した文: rerank failed, kept merged order: provider detail",
            " ".join(result["errors"]),
        )
        self.assertNotIn("documents", result)
        self.assertEqual([query[3] for query in client.queried], ["rerank"])

    def test_a_met_contract_has_no_warning(self):
        self.build()
        self.use_docdb(FakeDocDb(contract=True))
        _, result = self.prepare()
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["documents"], [])

    def test_a_search_changes_neither_the_state_nor_the_documents(self):
        self.build()
        self.use_docdb(FakeDocDb(query={"results": [hit("a.md")]}))
        before = self.snapshot()
        code, result = self.prepare()
        self.assertEqual((code, result["action"]), (0, "docdb_result"))
        self.assertEqual(self.saved_files(), before)
        self.assertEqual(len(self.work_files()), 1)  # 書くのは結果ファイルだけ
        self.assert_result_file(result)  # AC-069

    def test_an_unwritable_result_file_does_not_lose_the_result(self):
        self.build()
        self.write(".temp/doc-link/query-docs", "not a directory")
        self.use_docdb(FakeDocDb(query={"results": [hit("a.md")]}))
        code, result = self.prepare()
        self.assertEqual((code, result["action"]), (0, "docdb_result"))
        self.assertEqual(len(result["documents"]), 1)
        self.assertIsNone(result["detail_path"])
        self.assertIn("結果ファイルを書けない", "".join(result["warnings"]))

    def test_no_working_files_are_left_for_a_doc_db_search(self):
        self.build()
        self.use_docdb(FakeDocDb())
        code, result = self.prepare()
        self.assertEqual((code, result["action"]), (0, "docdb_result"))
        directory = self.root / ".temp" / "doc-link" / "query-docs"
        self.assertEqual(
            sorted(p.name for p in directory.glob("SEARCH-*"))
            if directory.is_dir()
            else [],
            [],
        )

    def test_not_built_still_asks_for_the_first_build(self):
        self.write("a.md", A_TEXT)
        client = FakeDocDb()
        self.use_docdb(client)
        code, result = self.prepare()
        self.assertEqual((code, result["action"]), (0, "initial_build_required"))
        self.assertEqual(client.synced, [])

    def build_empty(self):
        """[Index 対象文書]が 0 件の[確定 ToC]を、index-docs が確定した状態として保存する。"""
        (self.root / "empty").mkdir()
        spec = TargetSpec(key=KEY, dirs=("empty",))
        state_fixtures.publish_toc(self.root, KEY, [])
        scope_registry.record(self.root, "test", spec)

    def prepare_empty(self):
        return self.run_main("prepare", "--task", TASK, "--key", KEY, "--dirs", "empty")

    def test_zero_documents_are_a_normal_empty_result_without_a_search(self):
        # [doc-db]は 0 件の同期で KEY を作らず、検索は KEY_NOT_FOUND になる。異常ではなく、関連する文書が 0 件の結果にする
        self.build_empty()
        client = FakeDocDb(
            contract=True,
            query_error=docdb_client.ToolError(
                "m", code=-31001, data={"code": "KEY_NOT_FOUND"}
            ),
        )
        self.use_docdb(client)
        code, result = self.prepare_empty()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["action"], "docdb_result")
        self.assert_result_file(result)
        self.assertEqual(result["documents"], [])
        self.assertEqual(result["unmapped"], 0)
        self.assertEqual(result["sync"]["listed"], 0)
        self.assertEqual(result["sync"]["status"], "synced")
        self.assertEqual(result["warnings"], [])
        self.assertNotIn("errors", result)
        # 同期は行う（一覧に無い文書を series から切り離す）。0 件でも一覧を渡し、検索はしない
        self.assertEqual(len(client.synced), 1)
        self.assertEqual(client.synced[0][2], [])
        self.assertEqual(client.queried, [])

    def test_when_every_document_file_is_gone_the_precheck_asks_for_a_rebuild(self):
        # 現物が無い文書は、検索前検査が「再構築が要る」と先に止める。0 件の特例は、その後の同期の一覧が 0 件のときだけ
        self.build()
        (self.root / "a.md").unlink()
        (self.root / "b.md").unlink()
        client = FakeDocDb(contract=True)
        self.use_docdb(client)
        code, result = self.prepare()
        self.assertEqual((code, result["action"]), (0, "rebuild_required"))
        self.assertEqual((client.synced, client.queried), ([], []))

    def test_a_missing_key_with_documents_is_still_a_fault(self):
        # 文書を同期した直後の KEY_NOT_FOUND は、0 件ではなく障害である（DES-011 §7.2）
        self.build()
        client = FakeDocDb(
            contract=True,
            query_error=docdb_client.ToolError(
                "m", code=-31001, data={"code": "KEY_NOT_FOUND"}
            ),
        )
        self.use_docdb(client)
        code, result = self.prepare()
        self.assertEqual(code, 1)
        self.assertEqual(len(client.queried), 1)
        self.assertTrue(any("KEY_NOT_FOUND" in e for e in result["errors"]))


class DocdbAutomaticUpdateTest(Base):
    def test_a_stale_toc_asks_for_a_rebuild_without_the_two_options(self):
        # AC-043: 二択を示さず、自動で更新する
        self.build()
        self.write("a.md", A_TEXT + "more\n")
        client = FakeDocDb()
        self.use_docdb(client)
        code, result = self.prepare()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["action"], "rebuild_required")
        self.assertEqual(result["reason"], "toc_stale")
        self.assertNotIn("options", result)
        self.assertEqual(
            result["scale"]["ai_generation"], 0
        )  # doc-db の更新は AI 生成を伴わない
        self.assertEqual(result["scale"]["content_changed"], 1)
        self.assertIsNone(result["ai_fields_needed"])
        self.assertTrue(Path(result["target_file"]).is_file())
        self.assertTrue(Path(result["detail_path"]).is_file())
        self.assertEqual(client.synced, [])
        self.assertEqual(client.queried, [])

    def test_the_existing_choice_is_not_offered(self):
        self.build()
        self.write("a.md", A_TEXT + "more\n")
        self.use_docdb(FakeDocDb())
        code, result = self.prepare("--choice", "existing")
        self.assertEqual(code, 1)
        self.assertIn("を提供しない", "".join(result["errors"]))
        self.assertNotIn("search_id", result)

    def test_after_the_rebuild_the_search_runs(self):
        self.build()
        self.write("a.md", A_TEXT + "more\n")
        self.use_docdb(FakeDocDb(query={"results": [hit("a.md")]}))
        _, confirm = self.prepare()
        self.build()  # index-docs が同じ対象で再構築した後の状態
        code, result = self.run_main(
            "prepare",
            "--task",
            TASK,
            "--choice",
            "rebuild",
            "--target-file",
            confirm["target_file"],
        )
        self.assertEqual(code, 0, result)
        self.assertEqual(result["action"], "docdb_result")
        self.assert_result_file(result)

    def test_a_rebuild_that_did_not_bring_the_toc_up_to_date_is_an_error(self):
        self.build()
        self.write("a.md", A_TEXT + "more\n")
        self.use_docdb(FakeDocDb())
        code, result = self.prepare("--choice", "rebuild")
        self.assertEqual(code, 1)
        self.assertIn(
            "再構築後も[ToC]が現物と一致していない", "".join(result["errors"])
        )

    def test_undeterminable_is_a_fault_for_doc_db_too(self):
        self.build()
        (self.root / "b.md").write_bytes(b"\xff\xfe\x00bad\n")
        client = FakeDocDb()
        self.use_docdb(client)
        code, result = self.prepare()
        self.assertEqual(code, 1)
        self.assertIn("再構築要否を判定できない", "".join(result["errors"]))
        self.assertEqual(client.synced, [])


class DocdbFailureTest(Base):
    """導入済みの[doc-db]が使っている途中で失敗したとき、切り替えず、止まって報告する（AC-039・AC-040・AC-051）。"""

    def stop_result(self, client):
        self.build()
        self.use_docdb(client)
        return self.prepare()

    def assert_stopped_for_a_choice(self, code, result, client=None):
        self.assertEqual(code, 0, result)
        self.assertEqual(result["action"], "docdb_failed")
        self.assertEqual([o["id"] for o in result["options"]], ["retry", "toc"])
        self.assertIsNone(result["options"][0]["argument"])
        self.assertEqual(result["options"][1]["argument"], "--docdb-startup toc")
        # 切り替えない: ToC の検索の担当を作らず、通知（backend_switch）も持たない
        self.assertNotIn("search_id", result)
        self.assertNotIn("workers", result)
        self.assertNotIn("backend_switch", result)

    def test_an_openai_failure_in_the_sync_stops_and_reports(self):
        job = {"status": "done", "errors": ['path "a.md": embed: x']}
        client = FakeDocDb(job=job)
        code, result = self.stop_result(client)
        self.assert_stopped_for_a_choice(code, result)
        self.assertEqual(result["reason_code"], "docdb_openai_failed")
        self.assertTrue(result["cause_presumed"])
        self.assertIn("断定できない", result["message"])
        self.assertEqual(client.queried, [])

    def test_an_embedding_failure_in_the_search_stops_and_reports(self):
        error = docdb_client.ToolError(
            "m", code=-32603, data={"code": "EMBEDDING_FAILED"}
        )
        code, result = self.stop_result(FakeDocDb(query_error=error, contract=True))
        self.assert_stopped_for_a_choice(code, result)
        self.assertEqual(result["reason_code"], "docdb_openai_failed")
        self.assertFalse(result["cause_presumed"])

    def test_the_stop_report_carries_the_text_doc_db_returned(self):
        error = docdb_client.ToolError(
            "quota exceeded for the project",
            code=-32603,
            data={"code": "EMBEDDING_FAILED"},
        )
        code, result = self.stop_result(FakeDocDb(query_error=error, contract=True))
        self.assert_stopped_for_a_choice(code, result)
        self.assertIn(
            "doc-db が返した文: quota exceeded for the project", result["message"]
        )

    def test_the_stop_report_without_doc_db_text_has_no_such_line(self):
        error = docdb_client.TransportError("x", "TransportError（OSError）")
        error.retried = True
        code, result = self.stop_result(FakeDocDb(query_error=error, contract=True))
        self.assert_stopped_for_a_choice(code, result)
        self.assertNotIn("doc-db が返した文", result["message"])

    def test_an_internal_error_without_an_identifier_is_presumed_for_old_versions_only(
        self,
    ):
        error = docdb_client.ToolError("m", code=-32603)
        code, result = self.stop_result(FakeDocDb(query_error=error))
        self.assert_stopped_for_a_choice(code, result)
        self.assertTrue(result["cause_presumed"])
        self.assertIn("推定", result["message"])
        code, result = self.stop_result(FakeDocDb(query_error=error, contract=True))
        self.assertEqual(code, 1)
        self.assertIn("doc-db", "".join(result["errors"]))
        self.assertNotIn("options", result)

    def test_no_response_after_the_retry_stops_and_reports_a_likely_defect(self):
        error = docdb_client.TransportError(
            "x", "TransportError（TimeoutError）", timed_out=True
        )
        error.retried = True
        code, result = self.stop_result(FakeDocDb(sync_error=error))
        self.assert_stopped_for_a_choice(code, result)
        self.assertEqual(result["reason_code"], "docdb_no_response")
        self.assertTrue(result["retried"])
        self.assertTrue(result["timed_out"])
        self.assertTrue(result["likely_defect"])
        self.assertIn("不具合の可能性が高い", result["message"])

    def test_a_dropped_connection_stops_and_reports_without_a_likely_defect(self):
        error = docdb_client.TransportError("x", "TransportError（OSError）")
        error.retried = True
        code, result = self.stop_result(FakeDocDb(query_error=error, contract=True))
        self.assert_stopped_for_a_choice(code, result)
        self.assertEqual(result["reason_code"], "docdb_no_response")
        self.assertFalse(result["likely_defect"])

    def test_a_stop_changes_neither_the_state_nor_the_documents(self):
        self.build()
        openai = docdb_client.ToolError(
            "m", code=-32603, data={"code": "EMBEDDING_FAILED", "http_status": 401}
        )
        before = self.snapshot()
        work = self.root / ".temp" / "doc-link" / "query-docs"
        for reason, docdb, queried in (
            (
                "docdb_no_response",
                FakeDocDb(sync_error=docdb_client.TransportError("x")),
                0,
            ),
            (
                "docdb_openai_failed",
                FakeDocDb(query_error=openai, contract=True),
                1,
            ),
        ):
            with self.subTest(reason=reason):
                self.use_docdb(docdb)
                _, result = self.prepare()
                self.assertEqual(
                    (result["action"], result["reason_code"]), ("docdb_failed", reason)
                )
                # 同期で止まったときは検索を呼ばず、検索で止まったときは結果を返さない
                self.assertEqual(len(docdb.queried), queried)
                self.assertNotIn("documents", result)
                self.assertFalse(work.exists())
                self.assertEqual(self.snapshot(), before)

    def test_the_report_carries_no_secrets(self):
        error = docdb_client.ToolError(
            "m", code=-32603, data={"code": "EMBEDDING_FAILED", "http_status": 401}
        )
        dummy = "dummy-value-for-test"
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": dummy}):
            _, result = self.stop_result(FakeDocDb(query_error=error, contract=True))
        text = json.dumps(result, ensure_ascii=False)
        self.assertIn("401", text)
        self.assertNotIn("OPENAI_API_KEY", text)
        self.assertNotIn(dummy, text)
        written = b"".join(self.snapshot().values()).decode("utf-8")
        self.assertNotIn(dummy, written)

    def test_other_failures_stop_as_faults_without_a_choice(self):
        # AC-040
        cases = (
            FakeDocDb(
                job={
                    "status": "done",
                    "errors": ['path "a.md": local_path を解決できません'],
                }
            ),
            FakeDocDb(
                query_error=docdb_client.ToolError(
                    "m", code=-31002, data={"code": "KEY_TRASHED"}
                )
            ),
            FakeDocDb(
                query_error=docdb_client.ToolError(
                    "m", code=-32603, data={"code": "INTERNAL_ERROR"}
                )
            ),
            FakeDocDb(query_error=docdb_client.HttpError(500, "body text", "u")),
            FakeDocDb(query={"results": "broken"}),
        )
        for client in cases:
            with self.subTest(client=client.job):
                code, result = self.stop_result(client)
                self.assertEqual(code, 1, result)
                self.assertNotIn("search_id", result)
                self.assertNotIn("options", result)
                self.assertNotIn("backend_switch", result)

    def test_a_fault_report_carries_the_text_doc_db_returned(self):
        # REQ-006 FR-021: 障害の報告に、doc-db が返した文（同期の errors・エラーの message・HTTP の本文）を含める
        cases = (
            (
                FakeDocDb(
                    job={
                        "status": "done",
                        "errors": ['path "a.md": local_path を解決できません'],
                    }
                ),
                'path "a.md": local_path を解決できません',
            ),
            (
                FakeDocDb(
                    query_error=docdb_client.ToolError(
                        "KEY_TRASHED: ゴミ箱にある",
                        code=-31002,
                        data={"code": "KEY_TRASHED"},
                    )
                ),
                "KEY_TRASHED: ゴミ箱にある",
            ),
            (
                FakeDocDb(query_error=docdb_client.HttpError(500, "body text", "u")),
                "body text",
            ),
        )
        for client, text in cases:
            with self.subTest(text=text):
                code, result = self.stop_result(client)
                self.assertEqual(code, 1, result)
                self.assertIn(f"doc-db が返した文: {text}", " ".join(result["errors"]))

    def test_an_uninstalled_doc_db_continues_as_toc_without_a_notice(self):
        # AC-038: 未導入は利用者の状態。何も知らせず、ToC で続ける
        self.build()
        self.use_toc(forced=False, switch=None)
        code, result = self.prepare()
        self.assertEqual(result["action"], "invoke_query_worker")
        self.assertEqual(result["backend"], "toc")
        self.assertIsNone(result["backend_switch"])

    def test_the_users_choice_to_continue_as_toc_carries_the_notice(self):
        # AC-042: 利用者の選択で ToC で続けるときは、通知する
        self.build()
        switch = backend_select.Switch(
            backend_select.REASON_STARTUP_DECLINED, "利用者の選択"
        )
        self.use_toc(forced=False, switch=switch)
        code, result = self.prepare()
        self.assertEqual(result["action"], "invoke_query_worker")
        self.assertEqual(
            result["backend_switch"]["reason_code"], "docdb_startup_declined"
        )
        self.assertIn(
            "doc-db から ToC へ切り替えた", result["backend_switch"]["notice"]
        )
        self.assertNotIn("OPENAI", json.dumps(result))

    def test_the_notice_carries_the_number_of_documents_to_generate(self):
        # AC-041・FR-023: 切り替えの影響として、AI 生成フィールドを作る文書の件数を伝える
        self.build()
        self.unfill(ID_A, ID_B)
        switch = backend_select.Switch(
            backend_select.REASON_STARTUP_DECLINED, "利用者の選択"
        )
        self.use_toc(forced=False, switch=switch)
        code, result = self.prepare()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["action"], "rebuild_required")
        self.assertEqual(result["reason"], "ai_fields_needed")
        self.assertNotIn("options", result)
        self.assertEqual(result["ai_fields_unfilled"], 2)
        self.assertEqual(result["backend_switch"]["ai_fields_needed"], 2)
        self.assertIn("2 件", result["backend_switch"]["notice"])


class TocRuleTest(Base):
    def test_unfilled_members_force_a_build_and_refuse_the_existing_choice(self):
        # AC-041
        self.build()
        self.unfill(ID_A)
        self.use_toc()
        code, result = self.prepare()
        self.assertEqual((code, result["action"]), (0, "rebuild_required"))
        self.assertEqual(result["reason"], "ai_fields_needed")
        self.assertEqual(result["ai_fields_unfilled"], 1)
        self.assertNotIn("options", result)
        code, refused = self.prepare("--choice", "existing")
        self.assertEqual(code, 1)
        self.assertIn("「既存のまま検索する」を選べない", "".join(refused["errors"]))
        self.assertNotIn("search_id", refused)
        code, mismatch = self.prepare("--choice", "rebuild")
        self.assertEqual(code, 1)
        self.assertIn(
            "再構築後も[ToC]が現物と一致していない", "".join(mismatch["errors"])
        )
        self.assertNotIn("search_id", mismatch)

    def test_stale_ai_fields_with_an_up_to_date_toc_force_a_build(self):
        # doc-db を使っている間に変わった文書。機械取得の情報は最新だが、AI 生成フィールドは古い
        self.build()
        self.stale(ID_B)
        self.use_toc()
        code, result = self.prepare()
        self.assertEqual(result["action"], "rebuild_required")
        self.assertEqual(result["ai_fields_needed"], 1)
        self.assertEqual(result["ai_fields_unfilled"], 0)

    def test_an_ordinary_stale_toc_keeps_the_two_options(self):
        # ToC を使うときの規則は変えない（既存の二択）
        self.build()
        self.write("a.md", A_TEXT + "more\n")
        self.use_toc()
        code, result = self.prepare()
        self.assertEqual(result["action"], "confirm_rebuild")
        self.assertEqual(
            [o["choice"] for o in result["options"]], ["rebuild", "existing"]
        )

    def test_a_filled_up_to_date_toc_is_searched_by_workers(self):
        self.build()
        self.use_toc()
        code, result = self.prepare()
        self.assertEqual(result["action"], "invoke_query_worker")
        self.assertEqual((result["backend"], result["forced"]), ("toc", True))
        self.assertIsNone(result["backend_switch"])
        self.work(result["workers"][0], {TITLE_A: []})
        _, found = self.run_main("collect", "--search-id", result["search_id"])
        self.assertEqual(found["backend"], "toc")


class SettingTest(Base):
    def config(self, text):
        path = self.root / ".doc-link" / "config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def setUp(self):
        super().setUp()
        mock.patch.stopall()  # 基盤判定の差し替えを外し、設定ファイルを読ませる
        self.addCleanup(mock.patch.stopall)

    def test_the_forced_switch_in_the_setting_is_used_without_connecting(self):
        # AC-037
        self.build()
        self.config('{"backend": "toc"}')
        with mock.patch.object(
            docdb_runtime, "ensure_available", side_effect=AssertionError("接続しない")
        ):
            code, result = self.prepare()
        self.assertEqual(code, 0, result)
        self.assertEqual((result["backend"], result["forced"]), ("toc", True))
        self.assertIsNone(result["backend_switch"])

    def test_an_invalid_setting_stops_the_search_with_the_reason(self):
        # AC-048
        self.build()
        self.config("not json")
        with mock.patch.object(
            docdb_runtime, "ensure_available", side_effect=AssertionError("接続しない")
        ):
            code, result = self.prepare()
        self.assertEqual(code, 1)
        self.assertIn(".doc-link/config.json", result["errors"][0])
        self.assertNotIn("search_id", result)


class StartupPermissionTest(Base):
    """AC-047: 接続できないとき、利用者の許可を得てから起動する。許可の前は、検索前検査も検索もしない。"""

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

    def test_without_an_answer_it_asks_and_neither_checks_nor_searches(self):
        self.build()
        self.use_real_decide(self.required())
        before = sorted(p for p in self.root.rglob("*") if p.is_file())
        code, result = self.prepare()
        self.assertEqual(code, 0, result)
        self.assertEqual(result["action"], "confirm_docdb_startup")
        self.assertEqual(result["command"], "doc-db")
        self.assertNotIn("search_id", result)
        self.assertEqual(self.allowed, [False])
        self.assertEqual(before, sorted(p for p in self.root.rglob("*") if p.is_file()))

    def test_an_empty_task_is_refused_before_asking_to_start_doc_db(self):
        # 空のタスクは、基盤判定より前に拒否する。起動を求めず、接続も確かめない（Issue #42）
        self.build()
        self.use_real_decide(self.required())
        before = sorted(p for p in self.root.rglob("*") if p.is_file())
        for task in ("", " ", "　"):
            with self.subTest(task=task):
                code, result = self.run_main(
                    "prepare", f"--task={task}", "--key", KEY, "--paths", "a.md", "b.md"
                )
                self.assertEqual(code, 1, result)
                self.assertEqual(result["errors"], ["検索のタスクが空である"])
        self.assertEqual(self.allowed, [])
        self.assertEqual(before, sorted(p for p in self.root.rglob("*") if p.is_file()))

    def test_the_permission_is_passed_on_and_a_started_doc_db_is_used(self):
        self.build()
        client = FakeDocDb(query={"results": [hit("a.md")]})
        self.use_real_decide(
            docdb_runtime.Availability(
                docdb_runtime.STATUS_AVAILABLE, "succeeded", client=client
            )
        )
        code, result = self.prepare("--docdb-startup", "start")
        self.assertEqual(code, 0, result)
        self.assertEqual(self.allowed, [True])
        self.assertEqual(
            (result["action"], result["startup"]), ("docdb_result", "succeeded")
        )

    def test_a_failed_start_stops_with_the_cause_and_does_not_switch(self):
        self.build()
        self.use_real_decide(
            docdb_runtime.Availability(
                docdb_runtime.STATUS_UNAVAILABLE,
                "failed",
                docdb_runtime.CAUSE_EXITED_EARLY,
                "終了コード 1",
            )
        )
        code, result = self.prepare("--docdb-startup", "start")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["action"], "docdb_startup_failed")
        self.assertEqual(result["cause"], "exited_early")
        self.assertNotIn("backend_switch", result)

    def test_a_failed_start_report_carries_the_text_doc_db_returned(self):
        # REQ-006 FR-021: 接続の確認の失敗で doc-db が返した文は、検出した分類の後ろに、書き換えずに載る
        self.build()
        self.use_real_decide(
            docdb_runtime.Availability(
                docdb_runtime.STATUS_UNAVAILABLE,
                "failed",
                docdb_runtime.CAUSE_RECONNECT_FAILED,
                "initialize の失敗。doc-db が返した文: session limit reached",
            )
        )
        code, result = self.prepare("--docdb-startup", "start")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["action"], "docdb_startup_failed")
        self.assertIn("doc-db が返した文: session limit reached", result["message"])

    def test_declining_continues_as_toc_with_the_notice_and_never_connects(self):
        self.build()
        self.use_real_decide(self.required())
        code, result = self.prepare("--docdb-startup", "toc")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["backend"], "toc")
        self.assertEqual(
            result["backend_switch"]["reason_code"], "docdb_startup_declined"
        )
        self.assertEqual(self.allowed, [])

    def test_an_unknown_answer_is_refused(self):
        self.build()
        with self.assertRaises(SystemExit):
            with mock.patch("sys.stderr"):
                self.prepare("--docdb-startup", "yes")


if __name__ == "__main__":
    unittest.main()
