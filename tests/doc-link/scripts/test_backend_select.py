"""`backend_select`（[検索基盤]の判定と、切り替えの通知）のテスト。AC-036〜AC-038・AC-042。"""

import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))

import backend_config  # noqa: E402
import backend_select as bs  # noqa: E402
import docdb_client  # noqa: E402
import docdb_runtime  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase  # noqa: E402


def available(startup="not_attempted"):
    return docdb_runtime.Availability(
        docdb_runtime.STATUS_AVAILABLE, startup, client=object()
    )


def startup_required(detail="接続できない（接続の失敗）"):
    return docdb_runtime.Availability(
        docdb_runtime.STATUS_STARTUP_REQUIRED, "not_attempted", detail=detail
    )


def unavailable(
    cause="executable_missing", detail="実行ファイル doc-db が検索パスに無い"
):
    return docdb_runtime.Availability(
        docdb_runtime.STATUS_UNAVAILABLE, "failed", cause, detail
    )


class DecideTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.probes = 0
        self.allowed = []

    def write_config(self, text):
        path = backend_config.config_path(self.root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def provider(self, result):
        def provide(allow_startup=False):
            self.probes += 1
            self.allowed.append(allow_startup)
            return result

        return provide

    def test_the_default_is_doc_db_when_it_works(self):
        decision = bs.decide(self.root, self.provider(available()))
        self.assertEqual(decision.backend, bs.BACKEND_DOCDB)
        self.assertFalse(decision.forced)
        self.assertIsNone(decision.switch)
        self.assertIsNotNone(decision.client)
        self.assertEqual(decision.startup, "not_attempted")

    def test_a_started_doc_db_is_used_without_a_switch(self):
        decision = bs.decide(self.root, self.provider(available("succeeded")))
        self.assertEqual(
            (decision.backend, decision.startup), (bs.BACKEND_DOCDB, "succeeded")
        )
        self.assertIsNone(decision.switch)

    def test_the_forced_switch_neither_connects_nor_starts_nor_notifies(self):
        self.write_config('{"backend": "toc"}')
        decision = bs.decide(self.root, self.provider(available()))
        self.assertEqual(decision.backend, bs.BACKEND_TOC)
        self.assertTrue(decision.forced)
        self.assertIsNone(decision.switch)
        self.assertEqual(self.probes, 0)

    def test_auto_in_the_config_probes_doc_db(self):
        self.write_config('{"backend": "auto"}')
        bs.decide(self.root, self.provider(available()))
        self.assertEqual(self.probes, 1)

    def test_an_invalid_config_is_an_error_and_does_not_probe(self):
        self.write_config('{"backend": "x"}')
        with self.assertRaises(backend_config.BackendConfigError):
            bs.decide(self.root, self.provider(available()))
        self.assertEqual(self.probes, 0)

    def test_an_uninstalled_doc_db_continues_as_toc_without_a_notice(self):
        # 未導入は利用者の状態であり、失敗ではない。何も聞かず、何も知らせず、ToC で続ける（FR-021）
        decision = bs.decide(self.root, self.provider(unavailable()))
        self.assertEqual(decision.backend, bs.BACKEND_TOC)
        self.assertFalse(decision.forced)
        self.assertIsNone(decision.switch)
        self.assertIsNone(decision.pending)
        self.assertEqual(decision.startup, "failed")
        self.assertIsNone(decision.to_dict()["backend_switch"])

    def test_a_missing_doc_db_config_also_continues_as_toc_without_a_notice(self):
        decision = bs.decide(
            self.root,
            self.provider(unavailable("config_unreadable", "設定ファイルを読めない")),
        )
        self.assertEqual(decision.backend, bs.BACKEND_TOC)
        self.assertIsNone(decision.switch)
        self.assertIsNone(decision.pending)

    def test_an_unreachable_doc_db_with_an_executable_stops_to_ask_for_permission(self):
        # 起動の許可を得ていない。起動せず、構築・検索をしない
        decision = bs.decide(self.root, self.provider(startup_required()))
        self.assertIsNone(decision.backend)
        self.assertIsNone(decision.switch)
        self.assertEqual(self.allowed, [False])
        data = decision.pending.to_dict()
        self.assertEqual(data["action"], "confirm_docdb_startup")
        self.assertEqual(data["command"], "doc-db")
        self.assertEqual(
            [(o["id"], o["argument"]) for o in data["options"]],
            [("start", "--docdb-startup start"), ("toc", "--docdb-startup toc")],
        )

    def test_the_permission_to_start_is_passed_to_the_runtime(self):
        bs.decide(self.root, self.provider(available("succeeded")), startup="start")
        self.assertEqual(self.allowed, [True])

    def test_declining_continues_as_toc_without_connecting(self):
        decision = bs.decide(self.root, self.provider(available()), startup="toc")
        self.assertEqual(decision.backend, bs.BACKEND_TOC)
        self.assertFalse(decision.forced)
        self.assertEqual(decision.switch.reason_code, bs.REASON_STARTUP_DECLINED)
        self.assertEqual(self.probes, 0)
        self.assertIn("今回は ToC", decision.switch.notice)

    def test_a_failed_start_stops_without_switching_and_does_not_mention_the_sandbox(
        self,
    ):
        for cause in ("exited_early", "spawn_failed", "reconnect_failed"):
            with self.subTest(cause=cause):
                decision = bs.decide(
                    self.root,
                    self.provider(unavailable(cause, "詳細")),
                    startup="start",
                )
                self.assertIsNone(decision.backend)
                self.assertIsNone(decision.switch)
                data = decision.pending.to_dict()
                self.assertEqual(data["action"], "docdb_startup_failed")
                self.assertEqual(data["cause"], cause)
                self.assertEqual(data["command"], "doc-db")
                self.assertEqual([o["id"] for o in data["options"]], ["retry", "toc"])
                self.assertIsNone(data["options"][0]["argument"])
                text = str(data)
                self.assertNotIn("sandbox", text.lower())
                self.assertNotIn("サンドボックス", text)

    def test_an_executable_that_does_not_exist_continues_as_toc_even_with_permission(
        self,
    ):
        decision = bs.decide(self.root, self.provider(unavailable()), startup="start")
        self.assertEqual(decision.backend, bs.BACKEND_TOC)
        self.assertIsNone(decision.switch)

    def test_the_forced_switch_ignores_the_answer(self):
        self.write_config('{"backend": "toc"}')
        decision = bs.decide(self.root, self.provider(available()), startup="start")
        self.assertTrue(decision.forced)
        self.assertEqual(self.probes, 0)

    def test_the_decision_is_not_remembered(self):
        bs.decide(self.root, self.provider(unavailable()))
        again = bs.decide(self.root, self.provider(available()))
        self.assertEqual(again.backend, bs.BACKEND_DOCDB)
        self.assertEqual(self.probes, 2)

    def test_to_dict_has_no_client(self):
        decision = bs.decide(self.root, self.provider(available()))
        data = decision.to_dict()
        self.assertEqual(set(data), {"backend", "forced", "startup", "backend_switch"})
        self.assertIsNone(data["backend_switch"])


class NeverWritesConfigTest(ProjectTestCase):
    """基盤の判定は、設定ファイルを書かない（FR-029・AC-050）。"""

    def put_config(self, data):
        path = backend_config.config_path(self.root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def test_no_decision_path_creates_or_changes_the_config_file(self):
        results = {
            "available": available(),
            "started": available("succeeded"),
            "uninstalled (continue as ToC)": unavailable(),
            "startup required (stop to ask)": startup_required(),
        }
        for config in (None, b'{"backend": "auto"}', b'{"backend": "toc"}', b"{}"):
            for name, result in results.items():
                for answer in (None, "start", "toc"):
                    with self.subTest(config=config, result=name, answer=answer):
                        if config is not None:
                            self.put_config(config)
                        before = self.snapshot()
                        bs.decide(
                            self.root,
                            lambda allow_startup=False, result=result: result,
                            startup=answer,
                        )
                        self.assertEqual(self.snapshot(), before)
                        self.assertFalse((self.root / ".temp").exists())
                        backend_config.config_path(self.root).unlink(missing_ok=True)


class SwitchTest(unittest.TestCase):
    """利用者の選択で ToC へ切り替えて続けるときの通知（FR-023・AC-042）。"""

    def test_the_notice_names_the_switch_reason_cause_impact_and_next_run(self):
        switch = bs.Switch(bs.REASON_STARTUP_DECLINED, "利用者の選択").with_impact(3)
        notice = switch.notice
        self.assertIn("doc-db から ToC へ切り替えた", notice)
        self.assertIn("利用者が今回は ToC で続けることを選んだ", notice)
        self.assertIn("利用者の選択", notice)
        self.assertIn("3 件", notice)
        self.assertIn("次の実行でも、doc-db を先に試す", notice)
        self.assertIn("config.json", notice)

    def test_the_notice_points_at_config_backend_and_not_at_editing_the_file(self):
        notice = bs.Switch(bs.REASON_STARTUP_DECLINED, "c").notice
        self.assertIn("`config-backend` で `toc` を設定する", notice)
        self.assertIn("設定ファイルは `.doc-link/config.json`", notice)
        self.assertNotIn("書式", notice)
        self.assertNotIn('`backend` を `"toc"` にする', notice)

    def test_the_notice_does_not_say_doc_db_is_missing(self):
        # 未導入は通知しない。切り替えの通知は、導入を勧めない
        self.assertNotIn("導入", bs.Switch(bs.REASON_STARTUP_DECLINED, "c").notice)

    def test_every_reason_has_a_label_and_none_is_for_an_automatic_switch(self):
        # 理由は、失敗の報告（応答なし・OpenAI の失敗）と、利用者の選択（起動を断った）だけである
        self.assertEqual(
            set(bs.REASON_LABELS),
            {
                bs.REASON_NO_RESPONSE,
                bs.REASON_OPENAI_FAILED,
                bs.REASON_STARTUP_DECLINED,
            },
        )
        self.assertNotIn("docdb_unreachable", bs.REASON_LABELS)

    def test_to_dict_carries_the_notice_and_no_secrets(self):
        switch = bs.Switch(bs.REASON_STARTUP_DECLINED, "利用者の選択").with_impact(0)
        data = switch.to_dict()
        self.assertEqual((data["from"], data["to"]), ("doc-db", "toc"))
        self.assertEqual(data["reason_code"], "docdb_startup_declined")
        self.assertEqual(data["notice"], switch.notice)
        self.assertNotIn("OPENAI", str(data))


class DocdbFailureTest(unittest.TestCase):
    """[doc-db]を使っている途中の失敗は、切り替えず、止まって報告する（FR-021・AC-039・AC-051）。"""

    def no_response(self, **kwargs):
        return bs.DocdbFailure(
            bs.REASON_NO_RESPONSE, "検索の途中で応答が得られなかった", **kwargs
        )

    def test_a_no_response_failure_says_it_stopped_and_names_the_cause(self):
        message = self.no_response(retried=True).message
        self.assertIn("止まった", message)
        self.assertIn("切り替えず", message)
        self.assertIn("検索の途中で応答が得られなかった", message)
        self.assertIn("1 回再試行した", message)

    def test_a_timeout_after_the_full_wait_is_reported_as_a_likely_defect(self):
        failure = self.no_response(timed_out=True, retried=True)
        self.assertTrue(failure.likely_defect)
        self.assertIn("不具合の可能性が高い", failure.message)
        self.assertIn(str(docdb_client.OPERATION_TIMEOUT_SECONDS), failure.message)
        self.assertTrue(failure.to_dict()["likely_defect"])

    def test_a_dropped_connection_is_not_reported_as_a_likely_defect(self):
        failure = self.no_response(timed_out=False, retried=True)
        self.assertFalse(failure.likely_defect)
        self.assertNotIn("不具合の可能性", failure.message)

    def test_a_no_response_report_holds_only_the_classification(self):
        # doc-db は文を返していないので、分類と再試行のほかには何も書き足さない
        message = self.no_response(timed_out=False, retried=True).message
        self.assertEqual(
            message.splitlines()[1:],
            [
                "原因: 検索の途中で応答が得られなかった",
                "1 回再試行したが、同じ失敗だった。",
            ],
        )

    def test_an_openai_failure_does_not_assert_the_cause(self):
        failure = bs.DocdbFailure(
            bs.REASON_OPENAI_FAILED,
            "検索が OpenAI の失敗で失敗した（EMBEDDING_FAILED）",
        )
        self.assertFalse(failure.likely_defect)
        self.assertIn("断定できない", failure.message)
        self.assertIn("EMBEDDING_FAILED", failure.message)
        self.assertNotIn("推定", failure.message)

    def test_a_presumed_cause_is_marked(self):
        marked = bs.DocdbFailure(bs.REASON_OPENAI_FAILED, "c", presumed=True).message
        self.assertIn("推定", marked)
        self.assertNotIn("推定", bs.DocdbFailure(bs.REASON_OPENAI_FAILED, "c").message)

    def test_to_dict_asks_the_user_to_choose_and_carries_no_secrets(self):
        data = self.no_response(retried=True).to_dict()
        self.assertEqual(data["action"], "docdb_failed")
        self.assertEqual(data["reason_code"], "docdb_no_response")
        self.assertTrue(data["retried"])
        self.assertEqual([o["id"] for o in data["options"]], ["retry", "toc"])
        self.assertIsNone(data["options"][0]["argument"])
        self.assertEqual(data["options"][1]["argument"], "--docdb-startup toc")
        self.assertEqual(data["message"], self.no_response(retried=True).message)
        self.assertNotIn("OPENAI_API_KEY", str(data))

    def test_the_toc_option_is_the_same_as_the_one_in_the_startup_questions(self):
        failed = bs.DocdbFailure(bs.REASON_OPENAI_FAILED, "c").to_dict()["options"][1]
        asked = bs.StartupPending("confirm").to_dict()["options"][1]
        self.assertEqual(failed, asked)
        self.assertEqual(failed, bs.toc_option())


if __name__ == "__main__":
    unittest.main()
