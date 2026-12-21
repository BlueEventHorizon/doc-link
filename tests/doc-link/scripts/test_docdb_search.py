"""`docdb_search`（[doc-db]の検索と、[文書 ID]・[セクション ID]への対応づけ）のテスト。AC-039・AC-044。"""

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))

import docdb_client  # noqa: E402
import docdb_search as ds  # noqa: E402

ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
SEC_A1 = "DLID-00000000s001"
SEC_A2 = "DLID-00000000s002"
PATH_TO_DOC = {"docs/a.md": ID_A, "docs/b.md": ID_B}
PATHS = {ID_A: "docs/a.md", ID_B: "docs/b.md"}
SECTIONS = {ID_A: {SEC_A1: "概要", SEC_A2: "詳細"}, ID_B: {}}


def hit(path, heading_path="", score=0.5):
    return {"path": path, "heading_path": heading_path, "text": "t", "score": score}


def no_git(arguments, cwd):
    return 128, ""


class MapResultsTest(unittest.TestCase):
    def map(self, results):
        return ds.map_results({"results": results}, PATH_TO_DOC, PATHS, SECTIONS)

    def test_documents_follow_the_rank_of_their_best_chunk(self):
        found = self.map([hit("docs/b.md"), hit("docs/a.md"), hit("docs/b.md")])
        self.assertEqual([d["doc_link_id"] for d in found.documents], [ID_B, ID_A])
        self.assertEqual([d["rank"] for d in found.documents], [1, 2])
        self.assertIn("順位 1", found.documents[0]["reason"])
        self.assertIn("2 件", found.documents[0]["reason"])

    def test_relevance_is_always_maybe_and_the_reason_is_a_fixed_sentence(self):
        found = self.map([hit("docs/a.md")])
        document = found.documents[0]
        self.assertEqual(document["relevance"], "maybe")
        self.assertEqual(document["recorded_path"], "docs/a.md")
        self.assertTrue(document["reason"].startswith("doc-db の検索の上位に入った"))
        self.assertEqual(
            set(document),
            {"doc_link_id", "recorded_path", "relevance", "reason", "sections", "rank"},
        )

    def test_the_section_is_read_from_the_dlid_at_the_end_of_the_heading_path(self):
        found = self.map(
            [
                hit("docs/a.md", f"文書の題 DLID-zzzzzzzzzzzz > 概要 {SEC_A1}"),
                hit(
                    "docs/a.md", f"文書の題 <!-- {ID_A} --> > 詳細 <!-- {SEC_A2} --> ##"
                ),
                hit("docs/a.md", f"文書の題 DLID-zzzzzzzzzzzz > 概要 {SEC_A1}"),
            ]
        )
        self.assertEqual(
            found.documents[0]["sections"],
            [
                {"section_id": SEC_A1, "heading": "概要"},
                {"section_id": SEC_A2, "heading": "詳細"},
            ],
        )

    def test_a_comment_glued_to_the_heading_text_is_read(self):
        found = self.map([hit("docs/a.md", f"文書の題 > 詳細<!-- {SEC_A2} -->")])
        self.assertEqual(
            found.documents[0]["sections"],
            [{"section_id": SEC_A2, "heading": "詳細"}],
        )

    def test_a_dlid_the_document_does_not_have_falls_back_to_the_document(self):
        # コードブロックの内側の `#` の行が見出しとして分割され、実際の見出しと食い違う場合など
        for heading_path in (
            "題 > # コメント",
            "題 > コード DLID-aaaaaaaaaaaa",
            f"題 > 別の文書の見出し {ID_B}",
            f"題 > コード `<!-- {SEC_A1} -->`",
            "",
        ):
            with self.subTest(heading_path=heading_path):
                found = self.map([hit("docs/a.md", heading_path)])
                self.assertEqual(found.documents[0]["sections"], [])

    def test_a_result_without_a_matching_path_is_counted_not_listed(self):
        found = self.map([hit("docs/old.md"), hit("docs/a.md")])
        self.assertEqual(found.unmapped, 1)
        self.assertEqual([d["doc_link_id"] for d in found.documents], [ID_A])
        self.assertEqual(found.documents[0]["rank"], 1)
        self.assertEqual(found.hits, 2)

    def test_no_results_is_an_empty_list(self):
        found = self.map([])
        self.assertEqual((found.documents, found.unmapped), ([], 0))

    def test_a_malformed_response_is_a_value_error(self):
        for response in ({}, {"results": "x"}, {"results": [{"heading_path": ""}]}, []):
            with self.subTest(response=response):
                with self.assertRaises(ValueError):
                    ds.map_results(response, PATH_TO_DOC, PATHS, SECTIONS)


class FakeClient:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def query(self, key, series, query, mode, top_n):
        self.calls.append((key, series, query, mode, top_n))
        if self.error is not None:
            raise self.error
        return self.response


class SearchTest(unittest.TestCase):
    def search(self, client, met=False):
        return ds.search(
            client,
            "/project",
            "specs",
            "検索のタスク",
            PATH_TO_DOC,
            PATHS,
            SECTIONS,
            met=met,
            runner=no_git,
        )

    def test_the_task_is_passed_as_is_in_rerank_mode(self):
        client = FakeClient({"results": [hit("docs/a.md")]})
        found = self.search(client)
        key, series, query, mode, top_n = client.calls[0]
        self.assertTrue(key.startswith("doc-link."))
        self.assertEqual((query, mode, top_n), ("検索のタスク", "rerank", ds.TOP_N))
        self.assertEqual(len(found.documents), 1)

    def test_successful_rerank_with_a_fallback_provider_keeps_the_results(self):
        client = FakeClient(
            {
                "results": [hit("docs/b.md"), hit("docs/a.md")],
                "warnings": ["rerank fell back to local: HTTP 500"],
            }
        )
        found = self.search(client)
        self.assertEqual([d["doc_link_id"] for d in found.documents], [ID_B, ID_A])

    def error(self, exc):
        with self.assertRaises(ds.DocdbSearchError) as raised:
            self.search(FakeClient(error=exc))
        return raised.exception

    def test_embedding_failures_stop_for_a_choice(self):
        exc = docdb_client.ToolError(
            "m", code=-32603, data={"code": "EMBEDDING_FAILED"}
        )
        raised = self.error(exc)
        self.assertTrue(raised.stop)
        self.assertEqual(raised.reason_code, "docdb_openai_failed")
        self.assertFalse(raised.presumed)

    def test_an_internal_error_without_an_identifier_stops_as_openai_only_for_old_versions(
        self,
    ):
        exc = docdb_client.ToolError("m", code=-32603)
        raised = self.error(exc)
        self.assertTrue(raised.stop)
        self.assertTrue(raised.presumed)
        with self.assertRaises(ds.DocdbSearchError) as faulted:
            self.search(FakeClient(error=exc), met=True)
        self.assertFalse(faulted.exception.stop)

    def test_a_dropped_connection_stops_as_no_response(self):
        raised = self.error(
            docdb_client.TransportError("x", "TransportError（OSError）")
        )
        self.assertTrue(raised.stop)
        self.assertEqual(raised.reason_code, "docdb_no_response")
        self.assertIn("応答が得られなかった", raised.cause)
        self.assertEqual((raised.timed_out, raised.retried), (False, False))

    def test_a_timeout_after_the_retry_is_carried_into_the_error(self):
        exc = docdb_client.TransportError(
            "x", "TransportError（TimeoutError）", timed_out=True
        )
        exc.retried = True
        raised = self.error(exc)
        self.assertTrue(raised.stop)
        self.assertEqual((raised.timed_out, raised.retried), (True, True))

    def test_other_failures_are_faults_and_do_not_stop_for_a_choice(self):
        for exc in (
            docdb_client.ToolError("m", code=-31002, data={"code": "KEY_TRASHED"}),
            docdb_client.ToolError("m", code=-31001, data={"code": "KEY_NOT_FOUND"}),
            docdb_client.ToolError("m", code=-32603, data={"code": "INTERNAL_ERROR"}),
            docdb_client.HttpError(500, "body", "u"),
            docdb_client.ProtocolError("p"),
        ):
            with self.subTest(exc=type(exc).__name__):
                raised = self.error(exc)
                self.assertFalse(raised.stop)
                self.assertTrue(raised.errors)

    def test_a_fault_carries_the_text_doc_db_returned(self):
        # DES-011 §8.4: doc-db が返した文（エラーの message・HTTP の本文）を添える。文の無い失敗には何も添えない
        cases = (
            (
                docdb_client.ToolError(
                    "m", code=-32603, data={"code": "INTERNAL_ERROR"}
                ),
                "m",
            ),
            (docdb_client.HttpError(500, "body", "u"), "body"),
        )
        for exc, text in cases:
            with self.subTest(exc=type(exc).__name__):
                raised = self.error(exc)
                self.assertTrue(
                    raised.errors[0].endswith(f"。doc-db が返した文: {text}")
                )
        raised = self.error(docdb_client.ProtocolError("p"))
        self.assertNotIn("doc-db が返した文", " ".join(raised.errors))

    def test_an_openai_failure_cause_carries_the_text_doc_db_returned(self):
        exc = docdb_client.ToolError(
            "EMBEDDING_FAILED: 取得できませんでした",
            code=-32603,
            data={"code": "EMBEDDING_FAILED", "http_status": 401},
        )
        raised = self.error(exc)
        self.assertTrue(raised.stop)
        self.assertIn("OpenAI の HTTP 401", raised.cause)
        self.assertTrue(
            raised.cause.endswith(
                "。doc-db が返した文: EMBEDDING_FAILED: 取得できませんでした"
            )
        )

    def test_a_rerank_failure_carries_the_warning_as_returned(self):
        warning = "rerank failed, kept merged order: 推論 API が HTTP 401 を返しました"
        with self.assertRaises(ds.DocdbSearchError) as raised:
            self.search(FakeClient({"results": [], "warnings": [warning]}))
        self.assertFalse(raised.exception.stop)
        self.assertEqual(
            raised.exception.errors,
            [
                f"doc-db のリランクが失敗したため、検索結果を返さなかった。doc-db が返した文: {warning}"
            ],
        )

    def test_only_the_rerank_failures_are_carried_in_the_order_returned(self):
        first = "rerank failed, kept merged order: 推論 API が HTTP 500 を返しました"
        second = "rerank failed, kept merged order: 推論 API が HTTP 429 を返しました"
        other = "rerank fell back to local: HTTP 500"
        with self.assertRaises(ds.DocdbSearchError) as raised:
            self.search(FakeClient({"results": [], "warnings": [first, other, second]}))
        (error,) = raised.exception.errors
        self.assertTrue(error.endswith(f"doc-db が返した文: {first} / {second}"))
        self.assertNotIn(other, error)

    def test_a_malformed_response_is_a_fault(self):
        with self.assertRaises(ds.DocdbSearchError) as raised:
            self.search(FakeClient({"results": "x"}))
        self.assertFalse(raised.exception.stop)

    def test_malformed_warnings_are_a_fault(self):
        for warnings in ("rerank failed, kept merged order: HTTP 500", [None]):
            with self.subTest(warnings=warnings):
                with self.assertRaises(ds.DocdbSearchError) as raised:
                    self.search(FakeClient({"results": [], "warnings": warnings}))
                self.assertFalse(raised.exception.stop)


if __name__ == "__main__":
    unittest.main()
