"""`update_links`（update-links の入口 script）のテスト。

クラスは、DES-016 §3.1、§6、§7.1、§7.2、§10「判定と検査の一致」の順に並べる。
"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILLS = PROJECT_ROOT / "plugins" / "doc-link" / "skills"
SKILL_SCRIPTS_DIR = SKILLS / "update-links" / "scripts"
sys.path.insert(0, str(SKILLS / "check-links" / "scripts"))
sys.path.insert(0, str(SKILL_SCRIPTS_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase, read_detail, run_json  # noqa: E402

import check_links  # noqa: E402
import document_replace  # noqa: E402
import link_check  # noqa: E402
import scope_registry  # noqa: E402
import state_store  # noqa: E402
import target_spec  # noqa: E402
import update_links  # noqa: E402
from content_hash import document_content_hash, title_value  # noqa: E402

DOC_M = "dl-00000m"
DOC_A = "dl-00000a"
DOC_C = "dl-00000c"
SEC_1 = "dl-000001"
SEC_2 = "dl-000002"
GONE = "dl-zzzzzz"
HASH = "a" * 12


def doc(dlid, body="# 題\n"):
    return f"---\ndoc_link_id: {dlid}\n---\n{body}"


def section(dlid, name="節"):
    return f"# {name}<!-- {dlid} -->\n"


A = doc(DOC_A, section(SEC_1) + "\n本文\n")
A_TITLE = f"{title_value(document_content_hash(A))} {DOC_A}"
SRC = ("--key", "k", "--dirs", "src")


class UpdateLinksTestCase(ProjectTestCase):
    def setUp(self):
        super().setUp()
        self.write("docs/a.md", A)

    def main(self, body, path="src/m.md"):
        self.write(path, doc(DOC_M, body))

    def read(self, path="src/m.md"):
        return (self.root / path).read_bytes().decode("utf-8")

    def run_update(self, *args):
        """（終了コード、標準出力の JSON、明細）。"""
        code, stdout = run_json(
            update_links.main, ["--project-root", str(self.root), *(args or SRC)]
        )
        return code, stdout, read_detail(stdout)

    def run_check(self, *args):
        _code, stdout = run_json(
            check_links.main, ["--project-root", str(self.root), *(args or SRC)]
        )
        return stdout, read_detail(stdout)

    def record(self, key="k", **spec):
        scope_registry.record(
            self.root,
            "test",
            target_spec.TargetSpec(
                key=key, **{name: tuple(value) for name, value in spec.items()}
            ),
        )

    def times(self):
        return {
            path: path.stat().st_mtime_ns
            for path in self.root.rglob("*.md")
            if path.is_file()
        }

    @property
    def detail_file(self):
        return state_store.TEMP_ROOT + ("update-links", "detail-k.json")

    @contextlib.contextmanager
    def faulty_replace(self, before=None, after=None):
        """`m.md` の最初の置き換えの前後に、文書のパスを受け取る処理を挟む。取り消しの置き換えには挟まない。"""
        real = document_replace.replace_document
        done = []

        def replace_document(target, data, **options):
            first = target.name == "m.md" and not done
            if first:
                done.append(target)
                if before:
                    before(target)
            real(target, data, **options)
            if first and after:
                after(target)

        with mock.patch.object(document_replace, "replace_document", replace_document):
            yield

    def failing_detail(self, *states):
        """`states` の明細だけを書けない状態にする。"""
        real = update_links.detail_file.write_detail

        def write_detail(root, skill, key, detail):
            if detail["state"] in states:
                raise state_store.StateStoreError(
                    state_store.KIND_WRITE, "書けない", Path("x")
                )
            return real(root, skill, key, detail)

        return mock.patch.object(update_links.detail_file, "write_detail", write_detail)


class TargetTest(UpdateLinksTestCase):
    """対象の確定（§3.1）。拒否は、終了コード 5 で、何も書かない。"""

    def setUp(self):
        super().setUp()
        self.main("[r]: ../docs/a.md\n")

    def assert_rejected(self, *args):
        before = self.snapshot()
        code, stdout, _detail = self.run_update(*args)
        self.assertEqual(code, 5)
        self.assertEqual(list(stdout), ["errors"])
        self.assertEqual(self.snapshot(), before)
        return "".join(stdout["errors"])

    def test_no_key_is_rejected_even_when_scopes_are_recorded(self):
        self.record(dirs=["src"])
        self.assert_rejected("--exclude", "x")
        code, stdout = run_json(update_links.main, ["--project-root", str(self.root)])
        self.assertEqual((code, list(stdout)), (5, ["errors"]))
        self.assert_rejected("--dirs", "src")

    def test_a_target_different_from_the_record_is_rejected(self):
        self.record(dirs=["src"])
        self.assertIn(
            "記録された文書スコープ",
            self.assert_rejected("--key", "k", "--dirs", "docs"),
        )

    def test_a_key_without_a_record_is_rejected(self):
        self.assertIn("index-dlid", self.assert_rejected("--key", "k"))

    def test_an_unreadable_record_is_rejected_with_the_way_to_record_again(self):
        self.record(dirs=["src"])
        (path,) = (self.root / ".doc-link").rglob("k.json")
        path.write_bytes(b"{broken")
        for args in (("--key", "k"), SRC):
            with self.subTest(args=args):
                message = self.assert_rejected(*args)
                self.assertIn("k.json", message)
                self.assertIn("範囲を記録し直す", message)

    def test_a_bad_symlinks_setting_is_rejected(self):
        for setting in ('{"symlinks": "maybe"}', "{broken"):
            with self.subTest(setting=setting):
                self.write(".doc-link/config.json", setting)
                self.assertIn("config.json", self.assert_rejected(*SRC))

    def test_the_recorded_scope_is_used_and_the_same_target_is_accepted(self):
        self.record(dirs=["src"])
        for args in (("--key", "k"), SRC):
            with self.subTest(args=args):
                self.main("[r]: ../docs/a.md\n")
                code, stdout, _detail = self.run_update(*args)
                self.assertEqual((code, stdout["summary"]["rewritten"]), (0, 1))
                self.assertEqual(stdout["scope"]["target"]["dirs"], ["src"])

    def test_nothing_but_the_target_documents_and_the_detail_changes(self):
        self.record(dirs=["src"])
        self.main("[r]: ../docs/a.md\n", "other/n.md")
        before = self.saved_files()
        self.run_update("--key", "k")
        after = self.saved_files()
        self.assertEqual(after.keys(), before.keys())
        self.assertEqual(
            [name for name in before if before[name] != after[name]], ["src/m.md"]
        )
        self.assertEqual(self.work_files(), ["/".join(self.detail_file)])

    def test_a_new_key_is_not_recorded(self):
        self.run_update()
        self.assertFalse((self.root / ".doc-link").exists())


class WriteTest(UpdateLinksTestCase):
    """書き込み（§6.1）。"""

    def test_a_title_is_written_and_recorded(self):
        self.main("[r]: ../docs/a.md\n")
        code, stdout, detail = self.run_update()
        self.assertEqual(code, 0)
        self.assertEqual(self.read(), doc(DOC_M, f'[r]: ../docs/a.md "{A_TITLE}"\n'))
        self.assertEqual(
            detail["rewritten"],
            [
                {
                    "source_path": "src/m.md",
                    "source_doc_id": DOC_M,
                    "line": 4,
                    "label": "r",
                    "target_before": "../docs/a.md",
                    "target_after": "../docs/a.md",
                    "resolved_path": "docs/a.md",
                    "dlid": DOC_A,
                    "title": A_TITLE,
                }
            ],
        )
        self.assertEqual(
            stdout["summary"]["written_values"], {"title": 1, "path": 0, "fragment": 0}
        )
        self.assertTrue(any("index-dlid" in line for line in stdout["guidance"]))

    def test_a_path_and_a_fragment_are_written_and_recorded(self):
        self.write("移動 先/c.md", doc(DOC_C, section(SEC_2, "新しい 節")))
        self.main(f'[r]: ../docs/c.md#古い "{HASH} {SEC_2}"\n')
        code, stdout, detail = self.run_update()
        self.assertEqual(code, 0)
        self.assertEqual(
            self.read(),
            doc(DOC_M, f'[r]: ../移動%20先/c.md#新しい-節 "{HASH} {SEC_2}"\n'),
        )
        (item,) = detail["rewritten"]
        self.assertEqual(item["target_before"], "../docs/c.md#古い")
        self.assertEqual(item["target_after"], "../移動 先/c.md#新しい-節")
        self.assertEqual(item["resolved_path"], "移動 先/c.md")
        self.assertIsNone(item["title"])
        self.assertEqual(
            stdout["summary"]["written_values"], {"title": 0, "path": 1, "fragment": 1}
        )

    def test_the_other_bytes_are_the_same_for_every_newline_and_the_mark(self):
        self.write("new/c.md", doc(DOC_C, section(SEC_2)))
        body = (
            "本文 {n}{n}[r]: ../docs/a.md  {n}{n}"
            f'[f]: ../docs/a.md#old "{HASH} {SEC_1}"\t{{n}}'
            f'[p]: <../docs/c.md#節> "{HASH} {SEC_2}"{{n}}終わり'
        )
        for name, newlines, mark in (
            ("crlf", ["\r\n"] * 6, ""),
            ("mixed", ["\r\n", "\n", "\r", "\r\n", "\n", "\r"], ""),
            ("bom", ["\n"] * 6, "\ufeff"),
            ("bom-crlf", ["\r\n"] * 6, "\ufeff"),
        ):
            with self.subTest(name=name):
                text = mark + "".join(
                    part + newline
                    for part, newline in zip(
                        body.split("{n}"), [*newlines, ""], strict=True
                    )
                )
                self.write("src/m.md", text)
                code, stdout, _detail = self.run_update()
                self.assertEqual((code, stdout["summary"]["rewritten"]), (0, 3))
                self.assertEqual(
                    (self.root / "src/m.md").read_bytes(),
                    text.replace("a.md  ", f'a.md "{A_TITLE}"  ')
                    .replace("#old", "#節")
                    .replace("../docs/c.md", "../new/c.md")
                    .encode("utf-8"),
                )

    def test_a_document_with_an_unclosed_frontmatter_is_written(self):
        self.write("src/m.md", "---\ntitle: x\n\n[r]: ../docs/a.md\n")
        code, _stdout, _detail = self.run_update()
        self.assertEqual(code, 0)
        self.assertEqual(
            self.read(), f'---\ntitle: x\n\n[r]: ../docs/a.md "{A_TITLE}"\n'
        )

    def test_a_symlinked_document_keeps_the_link(self):
        self.write(".doc-link/config.json", '{"symlinks": "follow"}')
        self.write("real/deep/m.md", "[r]: ../../docs/a.md\n")
        (self.root / "src/in").mkdir(parents=True)
        location = self.root / "src/in/m.md"
        location.symlink_to(self.root / "real/deep/m.md")
        code, _stdout, detail = self.run_update()
        self.assertEqual(code, 0)
        self.assertTrue(location.is_symlink())
        self.assertEqual(
            self.read("real/deep/m.md"), f'[r]: ../../docs/a.md "{A_TITLE}"\n'
        )
        self.assertEqual(detail["rewritten"][0]["source_path"], "src/in/m.md")

    def test_one_entity_reached_by_two_paths_in_the_target_is_written_once(self):
        self.write(".doc-link/config.json", '{"symlinks": "follow"}')
        self.main("[r]: ../docs/a.md\n")
        (self.root / "src/z.md").symlink_to(self.root / "src/m.md")
        code, stdout, _detail = self.run_update()
        self.assertEqual((code, stdout["summary"]["rewritten"]), (0, 1))

    def test_the_second_run_writes_nothing(self):
        self.write("new/c.md", doc(DOC_C, section(SEC_2)))
        self.main(
            "[r]: ../docs/a.md\n"
            f'[p]: ../docs/c.md#無い "{HASH} {DOC_C}"\n'
            f'[f]: ../docs/a.md#古い "{HASH} {SEC_1}"\n'
        )
        self.assertEqual(self.run_update()[1]["summary"]["rewritten"], 3)
        before, times = self.saved_files(), self.times()
        code, stdout, _detail = self.run_update()
        self.assertEqual(code, 0)
        self.assertEqual(stdout["summary"]["rewritten"], 0)
        self.assertEqual(
            stdout["summary"]["returned_by_reason"], {"anchor_undetermined": 1}
        )
        self.assertFalse(any("index-dlid" in line for line in stdout["guidance"]))
        self.assertEqual((self.saved_files(), self.times()), (before, times))

    def test_later_definitions_of_the_same_label_are_skipped(self):
        self.main("[r]: ../docs/a.md\n[r]: ../docs/none.md\n[s]: ../docs/a.md\n")
        code, stdout, detail = self.run_update()
        self.assertEqual((code, stdout["summary"]["rewritten"]), (0, 2))
        self.assertEqual(
            detail["duplicate_definitions"],
            [{"source_path": "src/m.md", "line": 5, "label": "r"}],
        )
        self.assertTrue(
            any("duplicate_definitions" in text for text in stdout["warnings"])
        )
        self.assertIn("\n[r]: ../docs/none.md\n", self.read())

    def test_returned_references_are_kept_with_exit_0(self):
        body = f'[i](../docs/a.md)\n\n[n]: ../docs/a.md "{HASH} {GONE}"\n'
        self.main(body)
        code, stdout, detail = self.run_update()
        self.assertEqual(code, 0)
        self.assertEqual(self.read(), doc(DOC_M, body))
        self.assertEqual(
            stdout["summary"]["returned_by_reason"],
            {"inline_link": 1, "target_not_found": 1},
        )
        self.assertEqual(
            sorted(item["reason"] for item in detail["returned"]),
            ["inline_link", "target_not_found"],
        )
        self.assertTrue(stdout["guidance"])


class WriteFailureTest(UpdateLinksTestCase):
    """書き込みの失敗（§6.2）。1 つの文書の失敗で、ほかの文書への書き込みは残る。"""

    BODY = "[r]: ../docs/a.md\n"

    def setUp(self):
        super().setUp()
        for name in ("l", "m", "n"):
            self.main(self.BODY, f"src/{name}.md")

    def fail(self, reverted, content=None):
        """`src/m.md` だけが失敗する実行の、失敗の原因。"""
        code, stdout, detail = self.run_update()
        self.assertEqual(code, 3)
        self.assertEqual(stdout["summary"]["failed_documents"], 1)
        self.assertEqual(
            [item["source_path"] for item in detail["rewritten"]],
            ["src/l.md", "src/n.md"],
        )
        self.assertEqual(detail["state"], "completed")
        self.assertIn("failed_documents", "".join(stdout["errors"]))
        for name in ("l", "n"):
            self.assertIn(A_TITLE, self.read(f"src/{name}.md"))
        self.assertEqual(self.read(), content or doc(DOC_M, self.BODY))
        (item,) = detail["failed_documents"]
        self.assertEqual((item["path"], item["reverted"]), ("src/m.md", reverted))
        self.assertEqual(self.work_files(), ["/".join(self.detail_file)])
        return item

    def test_a_document_changed_after_the_check_is_not_written(self):
        real = link_check.check

        def check_then_edit(*args, **options):
            result = real(*args, **options)
            self.write("src/m.md", "利用者の編集\n")
            return result

        with mock.patch.object(link_check, "check", check_then_edit):
            item = self.fail(None, "利用者の編集\n")
        self.assertIn("変更された", item["reason"])

    def test_a_read_only_document_is_not_written(self):
        real = document_replace.is_writable
        with mock.patch.object(
            document_replace,
            "is_writable",
            lambda target: target.name != "m.md" and real(target),
        ):
            self.assertIn("読み取り専用", self.fail(None)["reason"])

    def test_a_write_that_fails_leaves_the_document(self):
        def refuse(_target):
            raise OSError("空きが無い")

        with self.faulty_replace(before=refuse):
            self.assertIn("空きが無い", self.fail(None)["reason"])

    def test_a_write_that_does_not_pass_the_check_is_reverted(self):
        writer = update_links.link_writer
        real = writer.render

        def render(plan):
            data = real(plan)
            return (
                data.replace(b"[r]", b"[z]") if plan.source_path == "src/m.md" else data
            )

        with mock.patch.object(writer, "render", render):
            item = self.fail(True)
        self.assertEqual(item["location"], "4 行目")
        self.assertIn("元に戻した", item["reason"])

    def test_an_edit_after_the_write_is_kept(self):
        with self.faulty_replace(
            after=lambda target: target.write_text("編集\n", encoding="utf-8")
        ):
            item = self.fail(False, "編集\n")
        self.assertIn("利用者の編集", item["reason"])

    def test_an_unreadable_source_is_reported(self):
        self.write("src/m.md", b"\xff\xfe\x00")
        code, stdout, detail = self.run_update()
        self.assertEqual((code, stdout["summary"]["rewritten"]), (3, 2))
        (item,) = detail["failed_documents"]
        self.assertEqual((item["path"], item["reverted"]), ("src/m.md", None))


class ExitCodeTest(UpdateLinksTestCase):
    """終了コード（§7.1）。5 は `TargetTest`、書き込みの失敗の 3 は `WriteFailureTest` が確かめる。"""

    def test_invalid_arguments_exit_2(self):
        with (
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit) as caught,
        ):
            update_links.main(["--unknown"])
        self.assertEqual(caught.exception.code, 2)

    def test_a_reference_whose_target_cannot_be_read_exits_3(self):
        self.write("docs/bad.md", b"\xff\xfe\x00")
        self.main("[r]: ../docs/a.md\n[b]: ../docs/bad.md\n")
        code, stdout, detail = self.run_update()
        self.assertEqual((code, stdout["summary"]["rewritten"]), (3, 1))
        self.assertEqual(len(detail["unverified_links"]), 1)
        self.assertIn("unverified_links", "".join(stdout["errors"]))

    @unittest.skipIf(os.geteuid() == 0, "root は権限の無いディレクトリも読める")
    def test_an_unreadable_directory_exits_3_only_in_the_target(self):
        self.main("[r]: ../docs/a.md\n")
        closed = self.root / "src/closed"
        closed.mkdir()
        closed.chmod(0)
        self.addCleanup(closed.chmod, 0o700)
        code, stdout, _detail = self.run_update()
        self.assertEqual((code, stdout["summary"]["rewritten"]), (3, 1))
        self.assertEqual(
            [item["reason"] for item in stdout["problems"]], ["unreadable"]
        )
        self.assertTrue(stdout["errors"])

        self.main("[r]: ../docs/a.md\n")
        code, stdout, _detail = self.run_update("--key", "k", "--paths", "src/m.md")
        self.assertEqual((code, stdout["summary"]["unsearched_documents"]), (0, 1))
        self.assertNotIn("errors", stdout)

    def test_a_missing_path_in_the_target_is_reported_with_exit_0(self):
        code, stdout, _detail = self.run_update("--key", "k", "--paths", "src/no.md")
        self.assertEqual((code, len(stdout["problems"])), (0, 1))


class DetailTest(UpdateLinksTestCase):
    """明細ファイル（§7.2）。"""

    def setUp(self):
        super().setUp()
        self.main("[r]: ../docs/a.md\n")

    def test_stdout_holds_counts_and_the_detail_holds_the_items(self):
        code, stdout, detail = self.run_update()
        self.assertEqual(code, 0)
        self.assertEqual(
            set(stdout),
            {"summary", "scope", "problems", "warnings", "guidance", "detail_path"},
        )
        lists = [name for name, value in detail.items() if isinstance(value, list)]
        self.assertEqual(set(detail) - set(lists), {"state", "target", "checked_at"})
        self.assertCountEqual(
            lists,
            [
                "rewritten",
                "returned",
                "failed_documents",
                "unverified_links",
                "duplicate_definitions",
                "unsearched_documents",
                "unreadable_scopes",
            ],
        )
        self.assertEqual(
            stdout["summary"],
            {
                **{name: len(detail[name]) for name in lists},
                "rewritten_documents": 1,
                "written_values": {"title": 1, "path": 0, "fragment": 0},
                "returned_by_reason": {},
            },
        )
        self.assertEqual(detail["state"], "completed")
        self.assertEqual(detail["target"], stdout["scope"]["target"])
        self.assertEqual(detail["checked_at"], stdout["scope"]["checked_at"])
        self.assertEqual(stdout["scope"]["searched_documents"], 2)

    def test_the_in_progress_detail_is_written_before_the_documents(self):
        class Stop(Exception):
            pass

        def stop(_target):
            raise Stop

        with self.faulty_replace(before=stop), self.assertRaises(Stop):
            self.run_update()
        detail = json.loads(self.root.joinpath(*self.detail_file).read_bytes())
        self.assertEqual(detail["state"], "in_progress")
        self.assertEqual(detail["target"]["dirs"], ["src"])
        self.assertTrue(detail["checked_at"])
        self.assertFalse(any(v for v in detail.values() if isinstance(v, list)))

    def assert_nothing_written(self):
        before = self.snapshot("src", "docs")
        code, stdout, _detail = self.run_update()
        self.assertEqual((code, list(stdout)), (5, ["errors"]))
        self.assertEqual(self.snapshot("src", "docs"), before)

    def test_an_unwritable_detail_before_the_documents_exits_5(self):
        with self.failing_detail("in_progress"):
            self.assert_nothing_written()

    def test_an_unwritable_detail_is_found_after_a_stopped_run(self):
        # 前の実行が残した `in_progress` と同じ内容だからといって、書く処理が省かれない
        real = state_store.os.replace

        def refuse(source, target):
            if Path(target).name == "detail-k.json":
                raise OSError("書けない")
            real(source, target)

        with mock.patch.object(update_links, "utc_now", lambda: "2026-01-01T00:00:00Z"):
            with (
                mock.patch.object(link_check, "check", side_effect=RuntimeError),
                self.assertRaises(RuntimeError),
            ):
                self.run_update()
        with mock.patch.object(state_store.os, "replace", refuse):
            self.assert_nothing_written()

    def test_an_unwritable_detail_after_the_documents_exits_4(self):
        with self.failing_detail("completed"):
            code, stdout, _detail = self.run_update()
        self.assertEqual(code, 4)
        self.assertEqual(stdout["summary"]["rewritten"], 1)
        self.assertNotIn("detail_path", stdout)
        self.assertIn("明細ファイルを書けなかった", stdout["errors"][0])
        self.assertIn(A_TITLE, self.read())

    def test_exit_4_comes_before_3_and_keeps_both_causes(self):
        self.write("src/bad.md", b"\xff\xfe\x00")
        with self.failing_detail("completed"):
            code, stdout, _detail = self.run_update()
        self.assertEqual((code, len(stdout["errors"])), (4, 2))


class AgreementTest(UpdateLinksTestCase):
    """判定と検査の一致。"""

    def setUp(self):
        super().setUp()
        self.write("new/c.md", doc(DOC_C, section(SEC_2)))
        self.write("docs/spaced.md", doc("dl-00000d", f"# 節 {SEC_1[:-1]}9\n"))
        self.main(
            "[i](../docs/a.md)\n\n"
            "[t]: ../docs/a.md\n"
            "[s]: ../docs/spaced.md#節\n"
            f'[f]: ../docs/a.md#古い "{HASH} {SEC_1}"\n'
            f'[p]: ../docs/c.md#古い "{HASH} {SEC_2}"\n'
        )

    def guided_count(self, stdout):
        (line,) = [text for text in stdout["guidance"] if "書き直しで直せる" in text]
        return int(line.split(" 件")[0].split()[-1])

    def test_the_guided_count_is_what_is_written_and_every_one_matches_after(self):
        before = self.saved_files()
        checked, detail = self.run_check()
        self.assertEqual(self.saved_files(), before)
        self.assertEqual(len(detail["findings"]), 5)
        _code, updated, _detail = self.run_update()
        self.assertEqual(self.guided_count(checked), 4)
        self.assertEqual(updated["summary"]["rewritten"], 4)
        checked, detail = self.run_check()
        self.assertEqual(checked["summary"]["matched_references"], 4)
        self.assertEqual([f["kind"] for f in detail["findings"]], ["inline"])
        self.assertFalse(any("書き直しで" in text for text in checked["guidance"]))

    def test_a_reference_with_only_the_path_fixed_is_a_fragment_mismatch(self):
        self.main(f'[p]: ../docs/c.md#無い "{HASH} {DOC_C}"\n')
        checked, _detail = self.run_check()
        self.assertEqual(self.guided_count(checked), 1)
        _code, updated, _detail = self.run_update()
        self.assertEqual(updated["summary"]["rewritten"], 1)
        self.assertEqual(updated["summary"]["returned"], 1)
        _stdout, detail = self.run_check()
        self.assertEqual(
            [finding["category"] for finding in detail["findings"]],
            ["fragment_mismatch"],
        )


@unittest.skipUnless(shutil.which("uv"), "uv が使えない環境では実行しない")
class EntryScriptWithUvTest(UpdateLinksTestCase):
    SCRIPT = SKILL_SCRIPTS_DIR / "update_links.py"

    def uv_run(self, *args):
        return subprocess.run(
            ["uv", "run", "--locked", str(self.SCRIPT), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_the_document_is_rewritten_with_exit_0(self):
        self.main("[r]: ../docs/a.md\n")
        completed = self.uv_run("--project-root", str(self.root), *SRC)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout)["summary"]["rewritten"], 1)
        self.assertIn(A_TITLE, self.read())

    def test_each_failure_has_its_exit_code(self):
        root = ("--project-root", str(self.root))
        self.assertEqual(self.uv_run("--unknown").returncode, 2)
        self.assertEqual(self.uv_run(*root).returncode, 5)
        self.write("src/bad.md", b"\xff\xfe\x00")
        self.assertEqual(self.uv_run(*root, *SRC).returncode, 3)


if __name__ == "__main__":
    unittest.main()
