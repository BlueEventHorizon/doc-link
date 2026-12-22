"""`docdb_client`（[doc-db]の MCP を直接叩くクライアント）のテスト。HTTP の送信は `transport` に注入する。"""

import http.client
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))

import docdb_client  # noqa: E402


class FakeTransport:
    """送られた本文を記録し、用意した応答を順に返す。"""

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def __call__(self, url, payload, session_id, timeout):
        self.calls.append((url, payload, session_id, timeout))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


INIT = (
    {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {"serverInfo": {"name": "doc-db", "version": "0.4.0"}},
    },
    {"mcp-session-id": "S1"},
)
ACK = (None, {})


def tool_result(value):
    return ({"jsonrpc": "2.0", "id": 2, "result": {"structuredContent": value}}, {})


class ReadPortTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "doc-db.yaml"

    def test_reads_only_the_port(self):
        self.path.write_text(
            'server:\n  port: 58081          # comment\n  db_path: "x"\nembedding:\n  model: m\n',
            encoding="utf-8",
        )
        self.assertEqual(docdb_client.read_port(self.path), 58081)

    def test_missing_unreadable_and_portless_files_have_no_default(self):
        self.assertRaises(
            docdb_client.PortUnavailable, docdb_client.read_port, self.path
        )
        self.path.write_text("server:\n  db_path: x\n", encoding="utf-8")
        self.assertRaises(
            docdb_client.PortUnavailable, docdb_client.read_port, self.path
        )
        self.path.write_text("server:\n  port: 70000\n", encoding="utf-8")
        self.assertRaises(
            docdb_client.PortUnavailable, docdb_client.read_port, self.path
        )

    def test_the_failure_does_not_carry_the_file_body(self):
        self.path.write_text("secret: hunter2\n", encoding="utf-8")
        with self.assertRaises(docdb_client.PortUnavailable) as raised:
            docdb_client.read_port(self.path)
        self.assertNotIn("hunter2", str(raised.exception) + raised.exception.detail)

    def test_endpoint_is_localhost_only(self):
        self.assertEqual(docdb_client.endpoint_url(58080), "http://localhost:58080/mcp")


class ParseResponseTest(unittest.TestCase):
    def test_json_and_sse_give_the_same_dict(self):
        body = {"jsonrpc": "2.0", "id": 7, "result": {"a": 1}}
        as_json = docdb_client.parse_response(
            json.dumps(body).encode(), "application/json"
        )
        sse = b"event: message\ndata: " + json.dumps(body).encode() + b"\n\n"
        as_sse = docdb_client.parse_response(sse, "text/event-stream", 7)
        self.assertEqual(as_json, as_sse)

    def test_sse_skips_notifications_and_other_ids(self):
        note = {"jsonrpc": "2.0", "method": "notifications/x"}
        other = {"jsonrpc": "2.0", "id": 1, "result": {}}
        mine = {"jsonrpc": "2.0", "id": 2, "result": {"ok": True}}
        sse = "".join(
            f"data: {json.dumps(m)}\n\n" for m in (note, other, mine)
        ).encode()
        self.assertEqual(docdb_client.parse_response(sse, "text/event-stream", 2), mine)

    def test_malformed_responses_are_protocol_errors(self):
        for raw, kind in (
            (b"not json", "application/json"),
            (b"[1]", "application/json"),
            (b"", "text/event-stream"),
            (b"data: {bad\n\n", "text/event-stream"),
            (b'data: {"id": 9}\n\n', "text/event-stream"),
        ):
            with self.subTest(raw=raw):
                with self.assertRaises(docdb_client.ProtocolError):
                    docdb_client.parse_response(raw, kind, 1)


class ClientTest(unittest.TestCase):
    def client(self, replies, timeout=5):
        transport = FakeTransport(replies)
        return docdb_client.Client(
            58080, timeout=timeout, transport=transport
        ), transport

    def test_initialize_records_the_session(self):
        client, transport = self.client([INIT, ACK])
        client.initialize()
        self.assertEqual(client.session_id, "S1")
        self.assertEqual(transport.calls[0][1]["method"], "initialize")
        self.assertEqual(transport.calls[1][1]["method"], "notifications/initialized")
        self.assertEqual(transport.calls[1][2], "S1")
        self.assertEqual(transport.calls[0][3], 5)

    def test_initialize_failure_is_a_protocol_error(self):
        client, _ = self.client(
            [({"jsonrpc": "2.0", "id": 1, "error": {"code": -1, "message": "m"}}, {})]
        )
        self.assertRaises(docdb_client.ProtocolError, client.initialize)
        client, _ = self.client([(None, {})])
        self.assertRaises(docdb_client.ProtocolError, client.initialize)

    def test_the_initialize_error_text_is_the_text_doc_db_returned(self):
        def failure(error):
            client, _ = self.client([({"jsonrpc": "2.0", "id": 1, "error": error}, {})])
            with self.assertRaises(docdb_client.ProtocolError) as raised:
                client.initialize()
            return raised.exception

        self.assertEqual(
            failure({"code": -1, "message": "session limit reached"}).docdb_text,
            "session limit reached",
        )
        # 文が無い・空・文字列でない・error が dict でないとき、代わりの文を[doc-db]の文として作らない
        for error in ({"code": -1}, {"message": " "}, {"message": 5}, "bad"):
            with self.subTest(error=error):
                self.assertIsNone(failure(error).docdb_text)

    def test_query_sends_the_documented_arguments(self):
        client, transport = self.client([INIT, ACK, tool_result({"results": []})])
        found = client.query("K", "S", "task", "all", 20)
        self.assertEqual(found, {"results": []})
        call = transport.calls[2][1]
        self.assertEqual(call["method"], "tools/call")
        self.assertEqual(call["params"]["name"], "query")
        self.assertEqual(
            call["params"]["arguments"],
            {"key": "K", "series": "S", "query": "task", "mode": "all", "top_n": 20},
        )

    def test_sync_and_status_use_the_existing_tools(self):
        client, transport = self.client(
            [INIT, ACK, tool_result({"job_id": "J"}), tool_result({"status": "done"})]
        )
        self.assertEqual(
            client.sync_documents("K", "S", [{"path": "a.md"}]), {"job_id": "J"}
        )
        self.assertEqual(client.get_sync_status("J"), {"status": "done"})
        names = [c[1]["params"]["name"] for c in transport.calls[2:]]
        self.assertEqual(names, ["sync_documents", "get_sync_status"])
        self.assertEqual(
            transport.calls[2][1]["params"]["arguments"],
            {"key": "K", "series": "S", "documents": [{"path": "a.md"}]},
        )

    def test_a_tool_error_detail_carries_only_the_identifier_and_numeric_code(self):
        error = {
            "jsonrpc": "2.0",
            "id": 2,
            "error": {
                "code": -31001,
                "message": "secret body",
                "data": {"code": "KEY_NOT_FOUND"},
            },
        }
        client, _ = self.client([INIT, ACK, (error, {})])
        with self.assertRaises(docdb_client.ToolError) as raised:
            client.query("K", "S", "t", "all", 1)
        exc = raised.exception
        self.assertEqual((exc.identifier, exc.code), ("KEY_NOT_FOUND", -31001))
        self.assertEqual(exc.detail, "ToolError: KEY_NOT_FOUND")
        self.assertNotIn("secret", exc.detail)

    def test_the_openai_http_status_is_carried_when_doc_db_confirmed_it(self):
        error = {
            "jsonrpc": "2.0",
            "id": 2,
            "error": {
                "code": -32603,
                "message": "secret",
                "data": {"code": "EMBEDDING_FAILED", "http_status": 401},
            },
        }
        client, _ = self.client([INIT, ACK, (error, {})])
        with self.assertRaises(docdb_client.ToolError) as raised:
            client.query("K", "S", "t", "all", 1)
        self.assertEqual(raised.exception.identifier, "EMBEDDING_FAILED")
        self.assertIn("HTTP 401", raised.exception.detail)
        self.assertNotIn("secret", raised.exception.detail)

    def test_a_tool_error_without_an_identifier(self):
        error = {
            "jsonrpc": "2.0",
            "id": 2,
            "error": {"code": -32603, "message": "internal"},
        }
        client, _ = self.client([INIT, ACK, (error, {})])
        with self.assertRaises(docdb_client.ToolError) as raised:
            client.query("K", "S", "t", "all", 1)
        self.assertIsNone(raised.exception.identifier)
        self.assertEqual(raised.exception.detail, "ToolError: JSON-RPC -32603")

    def test_is_error_results_are_tool_errors_without_an_identifier(self):
        reply = (
            {
                "jsonrpc": "2.0",
                "id": 2,
                "result": {
                    "isError": True,
                    "content": [{"type": "text", "text": "boom"}],
                },
            },
            {},
        )
        client, _ = self.client([INIT, ACK, reply])
        with self.assertRaises(docdb_client.ToolError) as raised:
            client.query("K", "S", "t", "all", 1)
        self.assertIsNone(raised.exception.identifier)

    def test_text_content_is_parsed_when_there_is_no_structured_content(self):
        reply = (
            {
                "jsonrpc": "2.0",
                "id": 2,
                "result": {"content": [{"type": "text", "text": '{"job_id": "J"}'}]},
            },
            {},
        )
        client, _ = self.client([INIT, ACK, reply])
        self.assertEqual(client.sync_documents("K", "S", []), {"job_id": "J"})

    def test_an_expired_session_is_re_established_once(self):
        expired = docdb_client.HttpError(404, "", "u")
        client, transport = self.client(
            [INIT, ACK, expired, INIT, ACK, tool_result({"results": []})]
        )
        self.assertEqual(client.query("K", "S", "t", "all", 1), {"results": []})
        methods = [c[1]["method"] for c in transport.calls]
        self.assertEqual(methods.count("initialize"), 2)

    def test_other_http_errors_are_not_retried(self):
        client, transport = self.client(
            [INIT, ACK, docdb_client.HttpError(500, "body", "u")]
        )
        with self.assertRaises(docdb_client.HttpError) as raised:
            client.query("K", "S", "t", "all", 1)
        self.assertNotIn("body", raised.exception.detail)
        self.assertEqual(len(transport.calls), 3)

    def test_transport_errors_propagate_as_connection_failures(self):
        client, _ = self.client([docdb_client.TransportError("x")])
        self.assertRaises(docdb_client.TransportError, client.initialize)


class DocdbTextTest(unittest.TestCase):
    """DES-011 §8.3: doc-db が返した文を `docdb_text` に、書き換えずに持つ。プラグインが作った文は入れない。"""

    def raised(self, reply):
        client = docdb_client.Client(
            58080, timeout=5, transport=FakeTransport([INIT, ACK, reply])
        )
        with self.assertRaises(docdb_client.ToolError) as raised:
            client.query("K", "S", "t", "all", 1)
        return raised.exception

    def test_the_json_rpc_message_is_the_text_doc_db_returned(self):
        message = (
            "EMBEDDING_FAILED: 取得できませんでした。サーバーログを確認してください"
        )
        exc = self.raised(
            (
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "error": {
                        "code": -32603,
                        "message": message,
                        "data": {"code": "EMBEDDING_FAILED"},
                    },
                },
                {},
            )
        )
        self.assertEqual(exc.docdb_text, message)
        self.assertEqual(exc.detail, "ToolError: EMBEDDING_FAILED")

    def test_a_missing_or_blank_message_is_not_replaced_by_our_own_text(self):
        for error in (
            {"code": -32603},
            {"code": -32603, "message": "  "},
            {"code": -32603, "message": 1},
        ):
            with self.subTest(error=error):
                exc = self.raised(({"jsonrpc": "2.0", "id": 2, "error": error}, {}))
                self.assertIsNone(exc.docdb_text)
                self.assertEqual(str(exc), "doc-db がエラーを返した")

    def test_the_is_error_text_is_the_text_doc_db_returned(self):
        def reply(content):
            return (
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "result": {"isError": True, "content": content},
                },
                {},
            )

        self.assertEqual(
            self.raised(reply([{"type": "text", "text": "boom"}])).docdb_text, "boom"
        )
        empty = self.raised(reply([]))
        self.assertIsNone(empty.docdb_text)
        self.assertIn("isError", str(empty))

    def test_the_http_error_body_is_the_text_doc_db_returned(self):
        self.assertEqual(
            docdb_client.HttpError(500, " body\n", "u").docdb_text, " body\n"
        )
        self.assertIsNone(docdb_client.HttpError(500, "", "u").docdb_text)
        self.assertIsNone(docdb_client.HttpError(500, " \n", "u").docdb_text)

    def test_failures_we_detected_carry_no_text(self):
        for exc in (
            docdb_client.TransportError("x", "TransportError（OSError）"),
            docdb_client.ProtocolError("p"),
            docdb_client.PortUnavailable("q"),
        ):
            with self.subTest(exc=type(exc).__name__):
                self.assertIsNone(exc.docdb_text)


class AppendDocdbTextTest(unittest.TestCase):
    def test_texts_are_appended_as_returned_and_joined_in_order(self):
        append = docdb_client.append_docdb_text
        self.assertEqual(append("失敗した", "a"), "失敗した。doc-db が返した文: a")
        self.assertEqual(
            append("失敗した", ["a", "  ", "b"]), "失敗した。doc-db が返した文: a / b"
        )

    def test_nothing_is_appended_without_a_text(self):
        append = docdb_client.append_docdb_text
        for texts in (None, [], ["", " "], ""):
            with self.subTest(texts=texts):
                self.assertEqual(append("失敗した", texts), "失敗した")


class TruncatedResponseTest(unittest.TestCase):
    """応答の本文が途中で切れた（`http.client.IncompleteRead`）のは、操作の途中の接続の断である（AC-051）。

    `urllib` は、この例外を `OSError` にしない。`post_json_rpc` が `TransportError` にしないと、再試行されない。
    """

    @staticmethod
    def truncated():
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.headers.items.return_value = [("Content-Type", "application/json")]
        response.read.side_effect = http.client.IncompleteRead(b'{"jsonrpc":', 500)
        return response

    @staticmethod
    def ok(body):
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.headers.items.return_value = [("Content-Type", "application/json")]
        response.read.return_value = json.dumps(body).encode()
        return response

    def post(self):
        return docdb_client.post_json_rpc(
            "http://127.0.0.1:1/mcp", {"jsonrpc": "2.0", "id": 1}, None, 1
        )

    def test_a_truncated_body_is_a_transport_error(self):
        with mock.patch("urllib.request.urlopen", return_value=self.truncated()):
            with self.assertRaises(docdb_client.TransportError) as raised:
                self.post()
        self.assertFalse(raised.exception.timed_out)
        self.assertIn("IncompleteRead", raised.exception.detail)

    def test_a_truncated_error_body_is_still_an_http_error(self):
        error = urllib.error.HTTPError("http://x", 500, "x", {}, None)
        error.read = mock.Mock(side_effect=http.client.IncompleteRead(b"", 5))
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(docdb_client.HttpError) as raised:
                self.post()
        self.assertEqual(raised.exception.status, 500)

    def test_a_cut_that_succeeds_on_the_retry_is_not_reported(self):
        init = {"jsonrpc": "2.0", "id": 1, "result": {}}
        called = {
            "jsonrpc": "2.0",
            "id": 2,
            "result": {"structuredContent": {"results": []}},
        }
        replies = [
            self.ok(init),
            self.ok({}),
            self.truncated(),
            self.ok(called),
        ]
        client = docdb_client.Client(58080, timeout=1)
        with mock.patch("urllib.request.urlopen", side_effect=replies) as opened:
            self.assertEqual(client.query("K", "S", "t", "all", 1), {"results": []})
        self.assertEqual(opened.call_count, 4)

    def test_a_cut_that_repeats_is_reported_after_exactly_one_retry(self):
        init = {"jsonrpc": "2.0", "id": 1, "result": {}}
        replies = [self.ok(init), self.ok({}), self.truncated(), self.truncated()]
        client = docdb_client.Client(58080, timeout=1)
        with mock.patch("urllib.request.urlopen", side_effect=replies) as opened:
            with self.assertRaises(docdb_client.TransportError) as raised:
                client.query("K", "S", "t", "all", 1)
        self.assertTrue(raised.exception.retried)
        self.assertEqual(opened.call_count, 4)


class RetryTest(unittest.TestCase):
    """応答が得られない失敗・接続の断は、1 回だけ再試行する（FR-021・AC-051）。"""

    def client(self, replies):
        transport = FakeTransport(replies)
        return docdb_client.Client(58080, timeout=5, transport=transport), transport

    def timeout(self):
        return docdb_client.TransportError(
            "x", "TransportError（TimeoutError）", timed_out=True
        )

    def dropped(self):
        return docdb_client.TransportError(
            "x", "TransportError（ConnectionResetError）"
        )

    def tool_calls(self, transport):
        return [c[1] for c in transport.calls if c[1].get("method") == "tools/call"]

    def test_a_timeout_that_succeeds_on_the_retry_is_not_reported(self):
        client, transport = self.client(
            [INIT, ACK, self.timeout(), tool_result({"results": []})]
        )
        self.assertEqual(client.query("K", "S", "t", "all", 1), {"results": []})
        self.assertEqual(len(self.tool_calls(transport)), 2)

    def test_a_dropped_connection_that_succeeds_on_the_retry_is_not_reported(self):
        client, transport = self.client(
            [INIT, ACK, self.dropped(), tool_result({"results": []})]
        )
        self.assertEqual(client.query("K", "S", "t", "all", 1), {"results": []})
        self.assertEqual(len(self.tool_calls(transport)), 2)

    def test_a_failure_that_repeats_is_raised_after_exactly_one_retry(self):
        client, transport = self.client([INIT, ACK, self.timeout(), self.timeout()])
        with self.assertRaises(docdb_client.TransportError) as raised:
            client.query("K", "S", "t", "all", 1)
        self.assertTrue(raised.exception.retried)
        self.assertTrue(raised.exception.timed_out)
        self.assertEqual(len(self.tool_calls(transport)), 2)

    def test_the_retry_records_whether_the_last_failure_was_a_timeout(self):
        client, _ = self.client([INIT, ACK, self.timeout(), self.dropped()])
        with self.assertRaises(docdb_client.TransportError) as raised:
            client.query("K", "S", "t", "all", 1)
        self.assertTrue(raised.exception.retried)
        self.assertFalse(raised.exception.timed_out)

    def test_the_retry_sends_the_same_request(self):
        client, transport = self.client([INIT, ACK, self.timeout(), self.timeout()])
        with self.assertRaises(docdb_client.TransportError):
            client.sync_documents("K", "S", [{"path": "a.md", "local_path": "/a.md"}])
        first, second = self.tool_calls(transport)
        self.assertEqual(first["params"], second["params"])

    def test_sync_and_status_calls_are_retried_too(self):
        client, transport = self.client(
            [
                INIT,
                ACK,
                self.timeout(),
                tool_result({"job_id": "J"}),
                self.dropped(),
                tool_result({"status": "done"}),
            ]
        )
        self.assertEqual(client.sync_documents("K", "S", []), {"job_id": "J"})
        self.assertEqual(client.get_sync_status("J"), {"status": "done"})
        self.assertEqual(len(self.tool_calls(transport)), 4)

    def test_errors_the_server_returned_are_not_retried(self):
        error = (
            {
                "jsonrpc": "2.0",
                "id": 2,
                "error": {
                    "code": -32603,
                    "message": "m",
                    "data": {"code": "EMBEDDING_FAILED"},
                },
            },
            {},
        )
        client, transport = self.client([INIT, ACK, error])
        with self.assertRaises(docdb_client.ToolError):
            client.query("K", "S", "t", "all", 1)
        self.assertEqual(len(self.tool_calls(transport)), 1)

    def test_the_connection_check_is_not_retried(self):
        client, transport = self.client([self.timeout()])
        with self.assertRaises(docdb_client.TransportError) as raised:
            client.initialize()
        self.assertFalse(raised.exception.retried)
        self.assertEqual(len(transport.calls), 1)


class TimedOutTest(unittest.TestCase):
    """待ち時間の超過と、そのほかの通信の失敗を、見分ける。"""

    def failure(self, error):
        with mock.patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaises(docdb_client.TransportError) as raised:
                docdb_client.post_json_rpc(
                    "http://localhost:1/mcp",
                    {"jsonrpc": "2.0", "id": 1, "method": "x"},
                    None,
                    1,
                )
        return raised.exception

    def test_a_read_timeout_is_a_timeout(self):
        self.assertTrue(self.failure(TimeoutError()).timed_out)

    def test_a_connect_timeout_wrapped_by_urllib_is_a_timeout(self):
        self.assertTrue(self.failure(urllib.error.URLError(TimeoutError())).timed_out)

    def test_a_refused_or_reset_connection_is_not_a_timeout(self):
        for error in (
            urllib.error.URLError(ConnectionRefusedError()),
            ConnectionResetError(),
        ):
            with self.subTest(error=type(error).__name__):
                exc = self.failure(error)
                self.assertFalse(exc.timed_out)
                self.assertFalse(exc.retried)

    def test_the_detail_carries_the_class_name_only(self):
        self.assertEqual(
            self.failure(TimeoutError("secret detail")).detail,
            "TransportError（TimeoutError）",
        )


if __name__ == "__main__":
    unittest.main()
