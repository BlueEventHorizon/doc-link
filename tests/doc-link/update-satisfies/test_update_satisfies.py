"""`update_satisfies`（update-satisfies の入口 script）のテスト。REQ-009「宣言の書き込み」、DES-019 §10.1・§10.2。

失敗の条件の全部は `test_satisfies_plan`、書く位置と検証は `test_satisfies_writer` が確かめる。ここでは、引数とファイル、
終了コード、結果ファイル、ほかの操作との関係を確かめる。
"""

import contextlib
import io
import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

SKILLS = Path(__file__).resolve().parents[3] / "plugins" / "doc-link" / "skills"
SCRIPT = SKILLS / "update-satisfies" / "scripts" / "update_satisfies.py"
for _skill in (
    "check-dlid-index",
    "check-impact",
    "check-satisfies",
    "index-dlid",
    "update-satisfies",
):
    sys.path.insert(0, str(SKILLS / _skill / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase, read_detail, run_json  # noqa: E402

import check_dlid_index  # noqa: E402
import check_impact  # noqa: E402
import check_satisfies  # noqa: E402
import document_replace  # noqa: E402
import index_dlid  # noqa: E402
import satisfies_writer  # noqa: E402
import scope_registry  # noqa: E402
import state_store  # noqa: E402
import target_spec  # noqa: E402
import update_satisfies as entry  # noqa: E402
from content_hash import section_content_hashes  # noqa: E402

REQ, DOC_A, DOC_B = "dl-00000a", "dl-00000b", "dl-00000c"
R1, R2 = "dl-aaaaa1", "dl-aaaaa2"
D1, D2, D3 = "dl-ddddd1", "dl-ddddd2", "dl-ddddd3"
GONE, GONE_2 = "dl-zzzzz1", "dl-zzzzz2"
TWICE = "dl-eeeee2"
OLD = "000000"

REQUIREMENT = (
    f"---\ndoc_link_id: {REQ}\n---\n\n"
    f"# 一<!-- {R1} -->\n\n一の本文\n\n"
    f"# 二<!-- {R2} -->\n\n二の本文\n"
)
RECORD_1, RECORD_2 = (value[:6] for value in section_content_hashes(REQUIREMENT))
BOTH = f"<!-- satisfies: {R1}({RECORD_1}) {R2}({RECORD_2}) -->"


def section(dlid, declaration=None):
    line = "" if declaration is None else f"{declaration}\n\n"
    return f"# 節<!-- {dlid} -->\n\n{line}本文\n"


def doc(doc_id, *sections):
    return f"---\ndoc_link_id: {doc_id}\n---\n\n" + "\n".join(sections)


def declared(*items):
    return f"<!-- satisfies: {' '.join(items)} -->"


class Base(ProjectTestCase):
    """`design/` を[文書スコープ]とし、`req.md` をその外に置く。"""

    def setUp(self):
        super().setUp()
        self.root = self.root.resolve()
        self.write("req.md", REQUIREMENT)
        self.write("design/a.md", doc(DOC_A, section(D1), section(D2)))
        self.write("design/b.md", doc(DOC_B, section(D3)))
        self.record(dirs=["design"])

    def record(self, key="k", **spec):
        scope_registry.record(
            self.root,
            "test",
            target_spec.TargetSpec(
                key=key, **{name: tuple(value) for name, value in spec.items()}
            ),
        )

    def read(self, path):
        return (self.root / path).read_bytes().decode("utf-8")

    def update(self, *args):
        """（終了コード、標準出力の JSON、結果ファイルの JSON または None）。"""
        code, stdout = run_json(entry.main, ["--project-root", str(self.root), *args])
        return code, stdout, read_detail(stdout)

    def updated(self, *args):
        """完了した実行の、（標準出力の JSON、結果ファイルの JSON）。"""
        code, stdout, detail = self.update(*args)
        self.assertEqual(code, 0, stdout)
        self.assertEqual(detail["state"], "completed")
        return stdout, detail

    def requests_file(self, value):
        self.write("requests.json", json.dumps(value))
        return "--requests-file", str(self.root / "requests.json")

    def assert_nothing_written(self, *args):
        """終了コード 5 で、どのファイルも変わらない。`errors` を返す。"""
        before = self.snapshot()
        code, stdout, _detail = self.update(*args)
        self.assertEqual((code, set(stdout) - {"warnings"}), (5, {"errors"}))
        self.assertEqual(self.snapshot(), before)
        return stdout["errors"]

    def failing_detail(self, *states):
        """`states` の結果ファイルだけを書けない状態にする。"""
        real = entry.detail_file.write_detail_to

        def write_detail_to(root, skill, path, detail):
            if detail["state"] in states:
                raise state_store.StateStoreError(
                    state_store.KIND_WRITE, "空きが無い", path
                )
            return real(root, skill, path, detail)

        return mock.patch.object(entry.detail_file, "write_detail_to", write_detail_to)

    def read_only(self, name):
        real = document_replace.is_writable
        return mock.patch.object(
            document_replace,
            "is_writable",
            lambda target: target.name != name and real(target),
        )


class WriteTest(Base):
    """5 つの引数。"""

    def setUp(self):
        super().setUp()
        self.write(
            "design/a.md",
            doc(
                DOC_A,
                section(D1, declared(f"{R1}({OLD})", f"{R2}({OLD})")),
                section(D2, declared(R1)),
            ),
        )

    def test_set_replaces_or_adds_in_the_given_order(self):
        _stdout, detail = self.updated("--set", D1, R2, R1, "--set", D3, R1, R2, R1)
        kept = declared(f"{R2}({OLD})", f"{R1}({OLD})")
        self.assertEqual(
            self.read("design/a.md"),
            doc(DOC_A, section(D1, kept), section(D2, declared(R1))),
        )
        self.assertEqual(self.read("design/b.md"), doc(DOC_B, section(D3, BOTH)))
        self.assertEqual(
            detail["written"],
            [
                {
                    "section_id": D1,
                    "path": "design/a.md",
                    "line": 7,
                    "before": declared(f"{R1}({OLD})", f"{R2}({OLD})"),
                    "after": kept,
                },
                {
                    "section_id": D3,
                    "path": "design/b.md",
                    "line": 7,
                    "before": None,
                    "after": BOTH,
                },
            ],
        )

    def test_clear_removes_the_declarations(self):
        _stdout, detail = self.updated("--clear", D1, D2, "--clear", D3)
        self.assertEqual(self.read("design/a.md"), doc(DOC_A, section(D1), section(D2)))
        self.assertEqual(
            [(item["line"], item["after"]) for item in detail["written"]],
            [(None, None)] * 2,
        )
        self.assertEqual(
            detail["unchanged"],
            [
                {
                    "section_id": D3,
                    "path": "design/b.md",
                    "line": None,
                    "declaration": None,
                }
            ],
        )

    def test_only_the_declaration_and_the_blank_line_change_in_the_file(self):
        """見出し・本文・リンクのある文書への、加える・置き換える・消す書き込みを、改行の種類ごとに確かめる。"""
        head = f"---\ndoc_link_id: {DOC_B}\n---\n\n# 節<!-- {D3} -->\n\n"
        body = (
            f'本文 [要件][r]と [r] と [直](../req.md#一 "題")  \n\n'
            f"## 子\n\n{R1} <!-- memo -->\n\n"
            f'[r]: ../req.md#一 "{OLD * 2} {R1}"\n'
        )
        for line_end in ("\n", "\r\n"):

            def on_disk(line):
                return (head + line + body).replace("\n", line_end).encode("utf-8")

            self.write("design/b.md", on_disk(""))
            for args, line in (
                (("--set", D3, R1), f"{declared(f'{R1}({RECORD_1})')}\n\n"),
                (("--set", D3, R1, R2), f"{BOTH}\n\n"),
                (("--clear", D3), ""),
            ):
                with self.subTest(line_end=line_end, args=args):
                    self.updated(*args)
                    self.assertEqual(
                        (self.root / "design/b.md").read_bytes(), on_disk(line)
                    )

    def test_confirm_updates_only_the_given_records(self):
        self.updated("--confirm", D1, R2, "--confirm", D2, R1)
        self.assertEqual(
            self.read("design/a.md"),
            doc(
                DOC_A,
                section(D1, declared(f"{R1}({OLD})", f"{R2}({RECORD_2})")),
                section(D2, declared(f"{R1}({RECORD_1})")),
            ),
        )

    def test_a_file_gives_the_same_result_and_adds_to_the_arguments(self):
        original = self.read("design/a.md")
        arguments = ("--set", D3, R1, R2, "--clear", D2, "--confirm", D1, R1)
        _stdout, by_arguments = self.updated(*arguments)
        expected = self.snapshot("design")
        items = [
            {"section": D3, "satisfies": [R1, R2]},
            {"section": D2, "satisfies": []},
            {"section": D1, "confirm": [R1]},
        ]
        for given, rest in ((items, ()), (items[1:], arguments[:4])):
            with self.subTest(rest=rest):
                self.write("design/a.md", original)
                self.write("design/b.md", doc(DOC_B, section(D3)))
                _stdout, by_file = self.updated(*rest, *self.requests_file(given))
                self.assertEqual(self.snapshot("design"), expected)
                self.assertEqual(by_file["written"], by_arguments["written"])

    def test_the_second_run_writes_nothing(self):
        arguments = ("--set", D3, R1, "--clear", D2, "--confirm", D1, R1)
        self.updated(*arguments)
        before = self.saved_files()
        times = {path: path.stat().st_mtime_ns for path in self.root.rglob("*.md")}
        stdout, detail = self.updated(*arguments)
        self.assertEqual(stdout["summary"]["written"], 0)
        self.assertEqual(stdout["summary"]["unchanged"], 3)
        self.assertEqual(
            detail["unchanged"][0],
            {
                "section_id": D3,
                "path": "design/b.md",
                "line": 7,
                "declaration": declared(f"{R1}({RECORD_1})"),
            },
        )
        self.assertEqual(self.saved_files(), before)
        self.assertEqual({path: path.stat().st_mtime_ns for path in times}, times)


class RejectedRequestTest(Base):
    """受理できない組（終了コード 5）。文書は読まない。"""

    def assert_rejected(self, needle, *args):
        with mock.patch.object(entry, "SectionLookup") as lookup:
            errors = self.assert_nothing_written(*args)
        lookup.assert_not_called()
        self.assertIn(needle, "\n".join(errors))
        return errors

    def test_arguments(self):
        for needle, args in (
            ("1 つも指定されていない", ()),
            ("満たす先が渡されていない", ("--set",)),
            ("`--clear` を使う", ("--set", D1)),
            ("`--clear` を使う", ("--set-unconfirmed", D1)),
            ("満たす先が渡されていない", ("--confirm", D1)),
            ("満たす先が渡されていない", ("--set", D1, "--set", D2, R1)),
            ("別々の引数", ("--set", D1, R1, f"--clear {D2}")),
            ("別々の引数", ("--set-unconfirmed", D1, R1, f"--clear {D2}")),
            ("別々の引数", ("--clear", D1, f"--set {D2} {R1}")),
            ("別々の引数", ("--confirm", D1, R1, "--key k")),
        ):
            with self.subTest(args=args):
                self.assert_rejected(needle, *args)

    def test_every_fault_is_returned_at_once(self):
        errors = self.assert_rejected(
            "2 番目",
            "--set",
            D1,
            "--confirm",
            D2,
            *self.requests_file([{"section": D3, "satisfies": []}, 1, {}]),
        )
        self.assertEqual(len(errors), 4)

    def test_elements_of_the_file(self):
        for needle, item in (
            ("オブジェクトでない", D1),
            ("`section`", {"satisfies": [R1]}),
            ("`section`", {"section": 1, "satisfies": [R1]}),
            ("どれか 1 つだけ", {"section": D1}),
            (
                "どれか 1 つだけ",
                {"section": D1, "satisfies": [R1], "unconfirmed": [R1]},
            ),
            ("知らない項目", {"section": D1, "satisfies": [R1], "path": "a.md"}),
            ("`satisfies` は文字列の配列", {"section": D1, "satisfies": R1}),
            ("`satisfies` は文字列の配列", {"section": D1, "satisfies": None}),
            ("`confirm` は文字列の配列", {"section": D1, "confirm": [1]}),
            ("`confirm` が空", {"section": D1, "confirm": []}),
            ("`unconfirmed` が空", {"section": D1, "unconfirmed": []}),
        ):
            with self.subTest(item=item):
                good = {"section": D3, "satisfies": [R1]}
                errors = self.assert_rejected(needle, *self.requests_file([good, item]))
                self.assertIn("2 番目の要素", errors[0])

    def test_the_file_itself(self):
        self.assert_rejected("1 つも指定されていない", *self.requests_file([]))
        self.assert_rejected("配列でなければ", *self.requests_file({}))
        for content in (b"[", b'["\xff"]', b"[" * 100000):
            with self.subTest(content=content[:5]):
                self.write("requests.json", content)
                path = str(self.root / "requests.json")
                self.assert_rejected("--requests-file", "--requests-file", path)
        self.assert_rejected(
            "none.json", "--requests-file", str(self.root / "none.json")
        )

    def test_a_setting_or_a_record_that_cannot_be_read(self):
        self.write(".doc-link/config.json", '{"symlinks": "maybe"}')
        self.assert_rejected("symlinks", "--set", D1, R1)
        (self.root / ".doc-link/config.json").unlink()
        (record,) = (self.root / ".doc-link").rglob("k.json")
        record.write_bytes(b"{broken")
        self.assert_rejected("k.json", "--set", D1, R1)
        record.unlink()
        self.assert_rejected("index-dlid", "--set", D1, R1)


class RejectedPlanTest(Base):
    """失敗の条件に当たる組（終了コード 5）。"""

    def test_one_error_stops_every_document_and_all_are_returned(self):
        errors = self.assert_nothing_written(
            "--set", D1, R1, "--set", D2, GONE, D2, REQ, "--set", D3, R1, GONE_2
        )
        for dlid in (GONE, D2, REQ, GONE_2):
            with self.subTest(dlid=dlid):
                self.assertTrue([text for text in errors if dlid in text])
        self.assertEqual(len(errors), 4)

    def test_a_wrong_dlid_in_one_request_stops_the_good_ones(self):
        self.write("twice.md", section(TWICE) + "\n" + section(TWICE))
        for dlid, needle in (
            (GONE, "どこにも無い"),
            (TWICE, "2 か所以上"),
            (REQ, "文書 ID"),
        ):
            for wrong in (("--set", D3, R1, dlid), ("--set", dlid, R1)):
                with self.subTest(wrong=wrong):
                    # `req.md` は、文書スコープに入っていないことも返る
                    first, *_rest = self.assert_nothing_written("--set", D1, R1, *wrong)
                    self.assertIn(dlid, first)
                    self.assertIn(needle, first)

    def test_the_section_of_a_wrong_declaration_is_named(self):
        self.write("design/b.md", doc(DOC_B, section(D3, declared("要件"))))
        (error,) = self.assert_nothing_written("--set", D3, R1)
        for needle in (D3, "design/b.md", "7 行目", "充足の宣言に誤りがある"):
            self.assertIn(needle, error)

    def test_a_document_outside_every_scope_is_only_a_target(self):
        (error,) = self.assert_nothing_written("--set", R1, D1)
        self.assertIn("文書スコープ", error)
        self.updated("--set", D1, R1)

    def test_a_document_that_cannot_be_read_is_warned_of(self):
        self.write("design/bad.md", b"\xff\xfe")
        code, stdout, _detail = self.update("--set", D1, GONE)
        self.assertEqual(code, 5)
        (warning,) = stdout["warnings"]
        self.assertIn("design/bad.md", warning)
        # 書く組が決まれば、書いて完了する
        stdout, detail = self.updated("--set", D1, R1)
        self.assertEqual(stdout["summary"]["unsearched_documents"], 1)
        self.assertEqual(len(stdout["warnings"]), 1)
        self.assertEqual(detail["unsearched_documents"][0]["path"], "design/bad.md")


class ExitCodeTest(Base):
    """終了コード 2・3・4 と、結果ファイルを先に書けない 5。"""

    ARGUMENTS = ("--set", D1, R1, R2, "--set", D3, R1, R2)

    def test_invalid_arguments_exit_2(self):
        for args in (("--unknown",), ("--clear",), ("--key k",)):
            with (
                self.subTest(args=args),
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as caught,
            ):
                entry.main(list(args))
            self.assertEqual(caught.exception.code, 2)

    def test_the_other_documents_are_written_and_a_rerun_writes_the_rest(self):
        original = self.read("design/a.md")
        with self.read_only("a.md"):
            code, stdout, detail = self.update(*self.ARGUMENTS)
        self.assertEqual(code, 3)
        self.assertEqual(self.read("design/a.md"), original)
        self.assertIn(BOTH, self.read("design/b.md"))
        self.assertEqual(detail["state"], "completed")
        (failure,) = detail["failed_documents"]
        self.assertEqual((failure["path"], failure["reverted"]), ("design/a.md", None))
        self.assertIn("読み取り専用", failure["reason"])
        self.assertEqual([item["section_id"] for item in detail["written"]], [D3])
        self.assertIn("failed_documents", stdout["errors"][0])

        _stdout, detail = self.updated(*self.ARGUMENTS)
        self.assertEqual([item["section_id"] for item in detail["written"]], [D1])
        self.assertEqual([item["section_id"] for item in detail["unchanged"]], [D3])
        self.assertIn(BOTH, self.read("design/a.md"))

    def test_a_write_that_does_not_pass_the_check_is_reverted(self):
        original = self.read("design/a.md")
        real = satisfies_writer.render

        def render(plan):
            data = real(plan)
            wrong = data.replace("本文".encode(), "別の文".encode())
            return wrong if plan.path == "design/a.md" else data

        with mock.patch.object(satisfies_writer, "render", render):
            code, _stdout, detail = self.update(*self.ARGUMENTS)
        self.assertEqual(code, 3)
        self.assertIs(detail["failed_documents"][0]["reverted"], True)
        self.assertEqual(self.read("design/a.md"), original)
        self.assertIn(BOTH, self.read("design/b.md"))

    def test_a_result_file_that_fails_after_the_documents_exits_4(self):
        with self.failing_detail("completed"):
            code, stdout, _detail = self.update(*self.ARGUMENTS)
        self.assertEqual(code, 4)
        self.assertEqual(stdout["written_sections"], [D1, D3])
        self.assertEqual(stdout["summary"]["written"], 2)
        self.assertNotIn("detail_path", stdout)
        self.assertEqual(len(stdout["errors"]), 1)
        self.assertIn(BOTH, self.read("design/a.md"))

    def test_exit_4_comes_before_3_and_keeps_both_causes(self):
        with self.failing_detail("completed"), self.read_only("a.md"):
            code, stdout, _detail = self.update(*self.ARGUMENTS)
        self.assertEqual((code, stdout["written_sections"]), (4, [D3]))
        lost, failure = stdout["errors"]
        self.assertIn("空きが無い", lost)
        self.assertIn("design/a.md", failure)
        self.assertIn("読み取り専用", failure)

    def test_a_result_file_that_fails_before_the_documents_exits_5(self):
        with self.failing_detail("in_progress"):
            (error,) = self.assert_nothing_written(*self.ARGUMENTS)
        self.assertIn("空きが無い", error)

    def test_a_blocked_place_of_the_result_file_exits_5(self):
        self.write(".temp/doc-link/update-satisfies", "not a directory")
        self.assert_nothing_written(*self.ARGUMENTS)


class ResultFileTest(Base):
    def test_stdout_holds_counts_and_the_file_holds_the_items(self):
        stdout, detail = self.updated("--set", D1, R1, "--clear", D2)
        lists = {"written", "unchanged", "failed_documents", "unsearched_documents"}
        self.assertEqual(
            set(stdout), {"summary", "warnings", "checked_at", "detail_path"}
        )
        self.assertEqual(set(detail), lists | {"state", "checked_at"})
        self.assertEqual(stdout["summary"], {name: len(detail[name]) for name in lists})
        self.assertEqual(stdout["checked_at"], detail["checked_at"])
        self.assertNotIn(D1, json.dumps(stdout))

    def test_the_in_progress_file_is_there_before_the_documents_are_written(self):
        class Stop(Exception):
            pass

        with (
            mock.patch.object(document_replace, "replace_document", side_effect=Stop),
            self.assertRaises(Stop),
        ):
            self.update("--set", D1, R1)
        (path,) = self.work_files()
        self.assertTrue(path.startswith(".temp/doc-link/update-satisfies/detail-"))
        detail = json.loads((self.root / path).read_bytes())
        self.assertEqual((detail["state"], detail["written"]), ("in_progress", []))

    def test_each_call_leaves_one_file_and_keeps_the_previous_one(self):
        first, _detail = self.updated("--set", D1, R1)
        before = Path(first["detail_path"]).read_bytes()
        self.updated("--set", D1, R2)
        self.assertEqual(Path(first["detail_path"]).read_bytes(), before)
        self.assertEqual(len(self.work_files()), 2)

    def test_nothing_but_the_given_documents_and_the_result_file_changes(self):
        before = self.saved_files()
        self.updated("--set", D1, R1)
        after = self.saved_files()
        self.assertEqual(after.keys(), before.keys())
        self.assertEqual(
            [name for name in before if before[name] != after[name]], ["design/a.md"]
        )


class OtherOperationsTest(Base):
    """ほかの操作との関係。"""

    def run_other(self, module, *args):
        code, stdout = run_json(module.main, ["--project-root", str(self.root), *args])
        self.assertEqual(code, 0, stdout)
        return stdout, read_detail(stdout)

    def test_it_needs_only_the_recorded_scope(self):
        # `Base` は、文書スコープだけを記録する
        kinds = {Path(name).parts[1] for name in self.snapshot(".doc-link")}
        self.assertEqual(kinds, {"scopes"})
        self.updated("--set", D1, R1)

    def test_the_index_stays_fresh_and_no_impact_is_added(self):
        # 宣言を書く節と満たす先が、どちらも参照されている。参照の 1 つは、もともと変更影響候補である
        records = {dlid: OLD * 2 for dlid in (R1, D1)}
        self.write(
            "design/ref.md",
            doc(
                "dl-00000d",
                "# 参照<!-- dl-eeeee1 -->\n\n[r][r] [d][d]\n\n"
                f'[r]: ../req.md#一 "{records[R1]} {R1}"\n'
                f'[d]: a.md#節 "{records[D1]} {D1}"\n',
            ),
        )
        target = ("--key", "all-docs", "--dirs", ".")
        self.run_other(index_dlid, *target)
        impact, impact_detail = self.run_other(check_impact, "--key", "all-docs")
        self.assertEqual(impact["counts"]["referrers"], 2)

        self.updated("--set", D1, R1, R2, "--set", R1, D2)
        fresh, _detail = self.run_other(check_dlid_index, "--key", "all-docs")
        self.assertEqual(fresh["status"], "up_to_date")
        after, after_detail = self.run_other(check_impact, "--key", "all-docs")
        self.assertEqual(after["status"], "up_to_date")
        self.assertEqual(after["counts"], impact["counts"])
        self.assertEqual(
            after_detail["changed_documents"], impact_detail["changed_documents"]
        )
        self.assertFalse((self.root / ".doc-link/toc").exists())

    def checked(self):
        """`check-satisfies` の、（変わったもの、未確認のもの）。誤りは無いことを確かめる。"""
        _stdout, detail = self.run_other(
            check_satisfies, "--documents", "req.md", "design/a.md", "design/b.md"
        )
        self.assertEqual(detail["errors"], [])
        return tuple(
            [(item["section_id"], item["target"]) for item in detail[name]]
            for name in ("changed", "unconfirmed")
        )

    def test_a_changed_target_is_returned_until_it_is_confirmed(self):
        self.write("design/b.md", doc(DOC_B, section(D3, declared(R2))))
        self.assertEqual(self.checked(), ([], [(D3, R2)]))
        self.updated("--set", D1, R1, R2, "--confirm", D3, R2)
        self.assertEqual(self.checked(), ([], []))

        self.write("req.md", REQUIREMENT.replace("本文", "変わった文"))
        self.assertEqual(self.checked()[0], [(D1, R1), (D1, R2), (D3, R2)])
        # 並びを変えても、確かめたことにはならない
        self.updated("--set", D1, R2, R1)
        self.assertEqual(self.checked()[0], [(D1, R2), (D1, R1), (D3, R2)])
        self.updated("--confirm", D1, R1)
        self.assertEqual(self.checked(), ([(D1, R2), (D3, R2)], []))

    def test_an_unconfirmed_target_is_returned_until_it_is_confirmed(self):
        """読む前に対応を書き、抜けを足し、読んだものから確かめる流れ。引数とファイルで同じになる。"""
        for first in (
            ("--set-unconfirmed", D3, R1),
            self.requests_file([{"section": D3, "unconfirmed": [R1]}]),
        ):
            with self.subTest(first=first):
                self.write("design/b.md", doc(DOC_B, section(D3)))
                self.updated(*first)
                written = doc(DOC_B, section(D3, declared(R1)))
                self.assertEqual(self.read("design/b.md"), written)
                self.assertEqual(self.checked(), ([], [(D3, R1)]))

                self.updated("--set-unconfirmed", D3, R1, R2)
                self.assertEqual(self.checked(), ([], [(D3, R1), (D3, R2)]))
                self.updated("--confirm", D3, R2)
                self.assertEqual(self.checked(), ([], [(D3, R1)]))


@unittest.skipUnless(shutil.which("uv"), "uv が使えない環境では実行しない")
class EntryScriptWithUvTest(Base):
    def uv_run(self, *args):
        return subprocess.run(
            ["uv", "run", "--locked", str(SCRIPT), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_the_document_is_written_with_exit_0(self):
        completed = self.uv_run("--project-root", str(self.root), "--set", D1, R1, R2)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout)["summary"]["written"], 1)
        self.assertIn(BOTH, self.read("design/a.md"))

    def test_each_failure_has_its_exit_code(self):
        root = ("--project-root", str(self.root))
        self.assertEqual(self.uv_run("--unknown").returncode, 2)
        self.assertEqual(self.uv_run(*root, "--set", D1, GONE).returncode, 5)
        document = self.root / "design/a.md"
        document.chmod(0o444)
        self.addCleanup(document.chmod, 0o644)
        self.assertEqual(self.uv_run(*root, "--set", D1, R1).returncode, 3)


if __name__ == "__main__":
    unittest.main()
