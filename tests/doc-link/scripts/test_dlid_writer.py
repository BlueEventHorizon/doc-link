import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))

import dlid_writer  # noqa: E402
import document_replace  # noqa: E402
import embed_plan  # noqa: E402
import markdown_reader  # noqa: E402
from dlid import KIND_DOCUMENT, KIND_SECTION  # noqa: E402

D1 = "DLID-000000000001"
D2 = "DLID-000000000002"
D3 = "DLID-000000000003"
D4 = "DLID-000000000004"
ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
ID_C = "DLID-pqrstvwxyz01"
ID_D = "DLID-zzzzzzzzzzzy"


def fixed_issuer():
    values = iter(f"DLID-{n:012d}" for n in range(1, 1000))
    return lambda: next(values)


def replace(project_root, target, data):
    """`apply_plan` の `write` の形で、文書を置き換える。"""
    document_replace.replace_document(
        target,
        data,
        temp_dir=project_root / ".temp" / "doc-link" / "embed-dlid",
        temp_prefix="embed_",
    )


class WriterTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))

    def read(self, path):
        return (self.root / path).read_bytes().decode("utf-8")

    def plan(self, files, origins=None):
        return embed_plan.build_plan(
            self.root, files, origins=origins, issue=fixed_issuer()
        )

    def embed(self, text, name="a.md"):
        """1 つの文書へ付与し、書き込み後の文書を返す。"""
        self.write(name, text)
        result = dlid_writer.apply_plan(self.root, self.plan([name]))
        self.assertTrue(result.succeeded, result.failed)
        return self.read(name)

    def snapshot(self):
        return {
            str(p.relative_to(self.root)): p.read_bytes()
            for p in sorted(self.root.rglob("*"))
            if p.is_file()
        }

    def temp_files(self):
        directory = self.root / ".temp" / "doc-link" / "embed-dlid"
        return sorted(directory.iterdir()) if directory.exists() else []


class ExactBytesTest(WriterTestBase):
    """書き込み後の差分が[DLID]だけである。期待するバイト列は設計書の規則から導いて固定する。"""

    def test_atx_without_frontmatter(self):
        self.assertEqual(
            self.embed("# Title\n\nbody\n"),
            f"---\ndoc_link_id: {D1}\n---\n\n# Title<!-- {D2} -->\n\nbody\n",
        )

    def test_new_frontmatter_is_followed_by_one_blank_line_only_when_needed(self):
        # 先頭の行が空行なら、すでに空行があるので足さない
        self.assertEqual(
            self.embed("\n# T\n"), f"---\ndoc_link_id: {D1}\n---\n\n# T<!-- {D2} -->\n"
        )
        # 空行がなければ 1 行足す（frontmatter の直後に本文を置かない）
        self.assertEqual(self.embed("text\n"), f"---\ndoc_link_id: {D1}\n---\n\ntext\n")

    def test_empty_document_gets_only_the_three_frontmatter_lines(self):
        self.assertEqual(self.embed(""), f"---\ndoc_link_id: {D1}\n---\n")

    def test_atx_with_closing_hashes_keeps_them_after_the_dlid(self):
        text = "---\ntitle: x\n---\n## Title ##\n\n## Other   ##   \n"
        self.assertEqual(
            self.embed(text),
            f"---\ntitle: x\ndoc_link_id: {D1}\n---\n"
            f"## Title<!-- {D2} --> ##\n\n## Other<!-- {D3} -->   ##   \n",
        )

    def test_atx_empty_heading(self):
        self.assertEqual(
            self.embed("##\n"), f"---\ndoc_link_id: {D1}\n---\n\n## <!-- {D2} -->\n"
        )

    def test_setext_headings(self):
        text = "Title\n=====\n\nSub\nline two\n---\n"
        self.assertEqual(
            self.embed(text),
            f"---\ndoc_link_id: {D1}\n---\n\n"
            f"Title<!-- {D2} -->\n=====\n\nSub\nline two<!-- {D3} -->\n---\n",
        )

    def test_setext_keeps_trailing_spaces_after_the_dlid(self):
        self.assertEqual(
            self.embed("Title  \n=====\n"),
            f"---\ndoc_link_id: {D1}\n---\n\nTitle<!-- {D2} -->  \n=====\n",
        )

    def test_heading_in_code_block_is_not_written(self):
        text = "# T\n\n```\n# not a heading\n```\n\n    # indented code\n\n<div>\n# html block\n</div>\n"
        self.assertEqual(
            self.embed(text),
            f"---\ndoc_link_id: {D1}\n---\n\n# T<!-- {D2} -->\n\n"
            "```\n# not a heading\n```\n\n    # indented code\n\n<div>\n# html block\n</div>\n",
        )

    def test_without_frontmatter_creates_one_at_the_top(self):
        self.assertEqual(
            self.embed("text only\n"), f"---\ndoc_link_id: {D1}\n---\n\ntext only\n"
        )

    def test_existing_unrecognised_value_is_replaced(self):
        text = "---\ndoc_link_id: bogus\nother: 1\n---\n# T\n"
        self.assertEqual(
            self.embed(text),
            f"---\ndoc_link_id: {D1}\nother: 1\n---\n# T<!-- {D2} -->\n",
        )

    def test_replacing_the_value_keeps_the_key_and_the_trailing_comment(self):
        # 置き換えるのは値だけで、キーの書き方・区切りの空白・行末のコメントは変えない
        cases = {
            "doc_link_id: bogus # owner note": f"doc_link_id: {D1} # owner note",
            "doc_link_id:   bogus   # note": f"doc_link_id:   {D1}   # note",
            'doc_link_id: "bogus" # note': f"doc_link_id: {D1} # note",
            '"doc_link_id": bogus # note': f'"doc_link_id": {D1} # note',
            "'doc_link_id' : bogus": f"'doc_link_id' : {D1}",
            "doc_link_id: [a, b] # note": f"doc_link_id: {D1} # note",
            "doc_link_id:": f"doc_link_id: {D1}",
            "doc_link_id: ": f"doc_link_id: {D1}",
            "doc_link_id:  ": f"doc_link_id:  {D1}",
            "doc_link_id: # note": f"doc_link_id: {D1} # note",
            "doc_link_id:\t# note": f"doc_link_id:\t{D1} # note",
        }
        for before, after in cases.items():
            with self.subTest(before=before):
                self.assertEqual(
                    self.embed(f"---\n{before}\nother: 1 # keep\n---\n# T {ID_B}\n"),
                    f"---\n{after}\nother: 1 # keep\n---\n# T {ID_B}\n",
                )

    def test_quoted_key_with_a_valid_id_is_not_issued_again(self):
        for key in ('"doc_link_id"', "'doc_link_id'"):
            with self.subTest(key=key):
                text = f"---\n{key}: {ID_A} # note\n---\n# T {ID_B}\n"
                self.assertEqual(self.embed(text), text)

    def test_existing_ids_are_kept(self):
        text = f"---\ndoc_link_id: {ID_A}\n---\n# T {ID_B}\n\n## U<!-- {ID_C} -->\n"
        self.assertEqual(
            self.embed(text + "\n## V\n"),
            text + f"\n## V<!-- {D1} -->\n",
        )

    def test_crlf_is_kept(self):
        self.assertEqual(
            self.embed("# T\r\n\r\nbody\r\n"),
            f"---\r\ndoc_link_id: {D1}\r\n---\r\n\r\n# T<!-- {D2} -->\r\n\r\nbody\r\n",
        )
        self.assertEqual(
            self.embed("---\r\nx: 1\r\n---\r\n# T\r\n", name="b.md"),
            f"---\r\nx: 1\r\ndoc_link_id: {D1}\r\n---\r\n# T<!-- {D2} -->\r\n",
        )

    def test_cr_only_is_kept(self):
        self.assertEqual(
            self.embed("# T\rbody\r"),
            f"---\rdoc_link_id: {D1}\r---\r\r# T<!-- {D2} -->\rbody\r",
        )

    def test_no_trailing_newline(self):
        self.assertEqual(
            self.embed("# T"), f"---\ndoc_link_id: {D1}\n---\n\n# T<!-- {D2} -->"
        )

    def test_links_html_and_text_are_untouched(self):
        text = (
            "# T\n\n"
            '<a id="x"></a>\n'
            '[inline](other.md "title") and [ref][r] <https://example.com>\n\n'
            f'[r]: other.md "{"a" * 64} {ID_C}"\n'
        )
        self.assertEqual(
            self.embed(text),
            f"---\ndoc_link_id: {D1}\n---\n\n# T<!-- {D2} -->\n\n"
            '<a id="x"></a>\n'
            '[inline](other.md "title") and [ref][r] <https://example.com>\n\n'
            f'[r]: other.md "{"a" * 64} {ID_C}"\n',
        )

    def test_utf8_text_is_kept(self):
        self.assertEqual(
            self.embed("# 見出し\n\n本文 ✓\n"),
            f"---\ndoc_link_id: {D1}\n---\n\n# 見出し<!-- {D2} -->\n\n本文 ✓\n",
        )

    def test_blockquote_heading(self):
        self.assertEqual(
            self.embed("> ## Quoted\n"),
            f"---\ndoc_link_id: {D1}\n---\n\n> ## Quoted<!-- {D2} -->\n",
        )

    def test_written_items_report_position_in_the_written_document(self):
        self.write("a.md", "# T\n\n## U\n")
        result = dlid_writer.apply_plan(self.root, self.plan(["a.md"]))
        self.assertEqual(
            [(i.kind, i.dlid, i.replaced, i.line, i.heading) for i in result.written],
            [
                (KIND_DOCUMENT, D1, None, None, None),
                (KIND_SECTION, D2, None, 5, f"T<!-- {D2} -->"),
                (KIND_SECTION, D3, None, 7, f"U<!-- {D3} -->"),
            ],
        )


class RefusalTest(WriterTestBase):
    def test_unclosed_frontmatter_is_not_written(self):
        text = "---\ntitle: x\n# T\n"
        self.write("a.md", text)
        before = self.snapshot()
        result = dlid_writer.apply_plan(self.root, self.plan(["a.md"]))
        self.assertFalse(result.succeeded)
        self.assertEqual(result.written, ())
        self.assertEqual([f.path for f in result.failed], ["a.md"])
        self.assertEqual(result.failed[0].location, "frontmatter")
        self.assertEqual(self.snapshot(), before)

    def test_a_heading_ending_with_a_backslash_is_not_written(self):
        # コメントの `<` がエスケープされ、ID が文字として表示されてしまう
        text = "---\ntitle: x\n---\n# Path C:\\\n"
        self.write("a.md", text)
        before = self.snapshot()
        result = dlid_writer.apply_plan(self.root, self.plan(["a.md"]))
        self.assertFalse(result.succeeded)
        self.assertEqual([f.path for f in result.failed], ["a.md"])
        self.assertEqual(self.snapshot(), before)

    def test_embedding_keeps_every_heading_anchor(self):
        # Issue #53: ATX・閉じ `#`・Setext・同名見出し・引用の中で、付与の前後の見出しのアンカーが同じである
        text = (
            "# 概要\n\n## 概要 ##\n\nOverview\n---\n\nTwo\nLines\n===\n\n"
            "## Same\n\n## Same\n\n> ## Quoted\n\n- ## Listed\n\n## `code` *em*\n"
        )
        self.write("a.md", text)
        anchors = lambda t: [
            h.anchor for h in markdown_reader.read_document(t).headings
        ]
        written = self.embed(text)
        self.assertNotEqual(written, text)
        self.assertEqual(anchors(written), anchors(text))
        self.assertTrue(
            all(h.section_id for h in markdown_reader.read_document(written).headings)
        )

    def test_an_even_number_of_trailing_backslashes_is_written(self):
        out = self.embed("# A\\\\\n")
        self.assertIn(f"# A\\\\<!-- {D2} -->\n", out)

    def test_unclosed_frontmatter_after_blank_lines_is_not_written(self):
        self.write("a.md", "\n\n---\ntitle: x\n")
        result = dlid_writer.apply_plan(self.root, self.plan(["a.md"]))
        self.assertEqual([f.path for f in result.failed], ["a.md"])
        self.assertEqual(self.read("a.md"), "\n\n---\ntitle: x\n")

    def test_bom_document_is_not_written(self):
        self.write("a.md", "﻿---\ntitle: x\n---\n# T\n")
        result = dlid_writer.apply_plan(self.root, self.plan(["a.md"]))
        self.assertEqual([f.path for f in result.failed], ["a.md"])
        self.assertEqual(self.read("a.md"), "﻿---\ntitle: x\n---\n# T\n")

    def test_unconfirmed_plan_writes_nothing(self):
        text = f"---\ndoc_link_id: {ID_A}\n---\n# T\n"
        self.write("a.md", text)
        self.write("b.md", text)
        plan = self.plan(["a.md", "b.md"])
        self.assertFalse(plan.confirmed)
        before = self.snapshot()
        with self.assertRaises(dlid_writer.PlanNotConfirmed):
            dlid_writer.apply_plan(self.root, plan)
        self.assertEqual(self.snapshot(), before)

    def test_stale_plan_is_refused(self):
        self.write("a.md", "# T\n")
        plan = self.plan(["a.md"])
        self.write("a.md", "new line\n\n# T\n")
        result = dlid_writer.apply_plan(self.root, plan)
        self.assertEqual([f.path for f in result.failed], ["a.md"])
        self.assertEqual(self.read("a.md"), "new line\n\n# T\n")

    def test_stale_frontmatter_is_refused(self):
        self.write("a.md", "# T\n")
        plan = self.plan(["a.md"])
        self.write("a.md", f"---\ndoc_link_id: {ID_A}\n---\n# T\n")
        result = dlid_writer.apply_plan(self.root, plan)
        self.assertEqual([f.path for f in result.failed], ["a.md"])
        self.assertEqual(self.read("a.md"), f"---\ndoc_link_id: {ID_A}\n---\n# T\n")


class RevertTest(WriterTestBase):
    def tampering_writer(self, transform):
        def write(project_root, target, data):
            replace(project_root, target, transform(data))

        return write

    def test_non_dlid_difference_reverts_the_document(self):
        original = "# T\n\nbody\n"
        self.write("a.md", original)
        result = dlid_writer.apply_plan(
            self.root,
            self.plan(["a.md"]),
            write=self.tampering_writer(lambda d: d.replace(b"body", b"BODY")),
        )
        self.assertEqual([f.path for f in result.failed], ["a.md"])
        self.assertTrue(result.failed[0].reverted)
        self.assertEqual(result.written, ())
        self.assertEqual(self.read("a.md"), original)
        self.assertEqual(self.temp_files(), [])

    def test_link_title_change_reverts(self):
        original = f'# T\n\n[r]: other.md "{ID_C}"\n'
        self.write("a.md", original)
        result = dlid_writer.apply_plan(
            self.root,
            self.plan(["a.md"]),
            write=self.tampering_writer(lambda d: d.replace(ID_C.encode(), b"x")),
        )
        self.assertTrue(result.failed[0].reverted)
        self.assertEqual(self.read("a.md"), original)

    def test_dlid_in_wrong_place_reverts(self):
        original = "# Title\n"
        self.write("a.md", original)
        result = dlid_writer.apply_plan(
            self.root,
            self.plan(["a.md"]),
            write=self.tampering_writer(
                lambda d: d.replace(
                    f"Title<!-- {D2} -->".encode(), f"<!-- {D2} --> Title".encode()
                )
            ),
        )
        self.assertEqual([f.path for f in result.failed], ["a.md"])
        self.assertTrue(result.failed[0].reverted)
        self.assertEqual(self.read("a.md"), original)

    def test_extra_line_reverts(self):
        original = "# T\n"
        self.write("a.md", original)
        result = dlid_writer.apply_plan(
            self.root,
            self.plan(["a.md"]),
            write=self.tampering_writer(lambda d: d + b"extra\n"),
        )
        self.assertTrue(result.failed[0].reverted)
        self.assertEqual(self.read("a.md"), original)

    def test_revert_of_one_document_keeps_the_others(self):
        self.write("a.md", "# A\n")
        self.write("b.md", "# B\n")

        def write(project_root, target, data):
            if target.name == "a.md":
                data = data + b"extra\n"
            replace(project_root, target, data)

        result = dlid_writer.apply_plan(
            self.root, self.plan(["a.md", "b.md"]), write=write
        )
        self.assertEqual([f.path for f in result.failed], ["a.md"])
        self.assertEqual(self.read("a.md"), "# A\n")
        self.assertIn(D3, self.read("b.md"))
        self.assertEqual({i.path for i in result.written}, {"b.md"})

    def test_failed_revert_is_reported_as_not_reverted(self):
        original = "# T\n"
        self.write("a.md", original)
        real = document_replace.replace_document

        def write(project_root, target, data):
            real(
                target,
                data + b"extra\n",
                temp_dir=project_root / ".temp" / "doc-link" / "embed-dlid",
                temp_prefix="embed_",
            )

        def broken(target, data, *, temp_dir, temp_prefix):
            raise OSError("disk gone")

        document_replace.replace_document = broken
        try:
            result = dlid_writer.apply_plan(self.root, self.plan(["a.md"]), write=write)
        finally:
            document_replace.replace_document = real
        self.assertFalse(result.failed[0].reverted)
        self.assertIn("取り消しにも失敗", result.failed[0].cause)


class UserEditDuringWriteTest(WriterTestBase):
    """書き込み中の利用者の編集を消さない（NFR-004）。既定の writer で、2 つの保存のタイミングを試す。"""

    USER_EDIT = "\n利用者の追記\n"

    def append_user_edit(self, target):
        target.write_bytes(target.read_bytes() + self.USER_EDIT.encode())

    def test_an_edit_between_the_read_and_the_replace_is_not_overwritten(self):
        self.write("a.md", "# T\n\nbody\n")
        real_render = dlid_writer._render

        def render_then_edit(text, document, items):
            result = real_render(text, document, items)
            self.append_user_edit(self.root / "a.md")  # 読み取りの後、置き換えの前
            return result

        with mock.patch.object(dlid_writer, "_render", render_then_edit):
            result = dlid_writer.apply_plan(self.root, self.plan(["a.md"]))
        self.assertEqual([f.path for f in result.failed], ["a.md"])
        self.assertEqual(result.written, ())
        self.assertIn("変更された", result.failed[0].cause)
        self.assertEqual(self.read("a.md"), "# T\n\nbody\n" + self.USER_EDIT)
        self.assertEqual(self.temp_files(), [])

    def test_an_edit_after_the_replace_is_kept_when_the_verification_fails(self):
        self.write("a.md", "# T\n\nbody\n")
        real_verify = dlid_writer._verify_file

        def edit_then_verify(target, before_text, items):
            self.append_user_edit(target)  # 置き換えの後、検証の前
            return real_verify(target, before_text, items)

        with mock.patch.object(dlid_writer, "_verify_file", edit_then_verify):
            result = dlid_writer.apply_plan(self.root, self.plan(["a.md"]))
        self.assertEqual([f.path for f in result.failed], ["a.md"])
        self.assertFalse(result.failed[0].reverted)
        self.assertIn("利用者の編集", result.failed[0].cause)
        self.assertIn(self.USER_EDIT, self.read("a.md"))
        self.assertEqual(self.temp_files(), [])

    def test_an_unedited_document_is_written_as_before(self):
        self.write("a.md", "# T\n")
        result = dlid_writer.apply_plan(self.root, self.plan(["a.md"]))
        self.assertTrue(result.succeeded, result.failed)


class PartialFailureTest(WriterTestBase):
    @unittest.skipIf(
        hasattr(os, "geteuid") and os.geteuid() == 0, "root は読み取り専用を迂回する"
    )
    def test_read_only_document_fails_and_others_are_kept(self):
        self.write("a.md", "# A\n")
        self.write("b.md", "# B\n")
        (self.root / "a.md").chmod(0o444)
        result = dlid_writer.apply_plan(self.root, self.plan(["a.md", "b.md"]))
        self.assertFalse(result.succeeded)
        self.assertEqual([f.path for f in result.failed], ["a.md"])
        self.assertEqual(self.read("a.md"), "# A\n")
        self.assertEqual(
            self.read("b.md"), f"---\ndoc_link_id: {D3}\n---\n\n# B<!-- {D4} -->\n"
        )
        self.assertEqual({i.path for i in result.written}, {"b.md"})

    def test_os_error_on_one_document_is_reported_per_document(self):
        self.write("a.md", "# A\n")
        self.write("b.md", "# B\n")

        def write(project_root, target, data):
            if target.name == "a.md":
                raise OSError("no space")
            replace(project_root, target, data)

        result = dlid_writer.apply_plan(
            self.root, self.plan(["a.md", "b.md"]), write=write
        )
        self.assertFalse(result.succeeded)
        failure = result.failed[0]
        self.assertEqual((failure.path, failure.location), ("a.md", "文書全体"))
        self.assertIn("no space", failure.cause)
        self.assertFalse(failure.reverted)
        self.assertEqual(self.read("a.md"), "# A\n")
        # 成功した文書の[DLID]は戻らず、発行済みとして報告される
        self.assertEqual(
            [(i.path, i.kind) for i in result.written],
            [("b.md", KIND_DOCUMENT), ("b.md", KIND_SECTION)],
        )
        self.assertEqual(
            self.read("b.md"), f"---\ndoc_link_id: {D3}\n---\n\n# B<!-- {D4} -->\n"
        )

    def test_unreadable_target_is_reported(self):
        self.write("a.md", "# A\n")
        plan = self.plan(["a.md"])
        (self.root / "a.md").unlink()
        result = dlid_writer.apply_plan(self.root, plan)
        self.assertEqual([f.path for f in result.failed], ["a.md"])


class IdempotenceAndFilesTest(WriterTestBase):
    def test_second_run_makes_no_difference(self):
        self.write("a.md", "---\ntitle: x\n---\n# T\n\nSub\n---\n")
        first = dlid_writer.apply_plan(self.root, self.plan(["a.md"]))
        self.assertTrue(first.succeeded)
        after_first = self.snapshot()
        plan = self.plan(["a.md"])
        self.assertEqual(plan.items, ())
        second = dlid_writer.apply_plan(self.root, plan)
        self.assertTrue(second.succeeded)
        self.assertEqual(second.written, ())
        self.assertEqual(self.snapshot(), after_first)

    def test_permissions_are_kept(self):
        self.write("a.md", "# T\n")
        (self.root / "a.md").chmod(0o640)
        dlid_writer.apply_plan(self.root, self.plan(["a.md"]))
        self.assertEqual(stat.S_IMODE((self.root / "a.md").stat().st_mode), 0o640)

    def test_temp_files_are_not_left(self):
        self.write("a.md", "# T\n")
        dlid_writer.apply_plan(self.root, self.plan(["a.md"]))
        self.assertEqual(self.temp_files(), [])
        self.assertTrue((self.root / ".temp" / "doc-link" / "embed-dlid").is_dir())

    def test_symlink_is_kept_and_target_is_written(self):
        real = self.root / "real" / "t.md"
        real.parent.mkdir()
        real.write_text("# T\n", encoding="utf-8")
        link = self.root / "link.md"
        link.symlink_to(real)
        result = dlid_writer.apply_plan(self.root, self.plan(["link.md"]))
        self.assertTrue(result.succeeded)
        self.assertTrue(link.is_symlink())
        self.assertEqual(
            real.read_text(encoding="utf-8"),
            f"---\ndoc_link_id: {D1}\n---\n\n# T<!-- {D2} -->\n",
        )

    def test_failed_write_does_not_leave_temp_files(self):
        self.write("a.md", "# T\n")

        def write(project_root, target, data):
            raise OSError("boom")

        dlid_writer.apply_plan(self.root, self.plan(["a.md"]), write=write)
        self.assertEqual(self.temp_files(), [])


class ReissueTest(WriterTestBase):
    DOC = (
        f"---\ndoc_link_id: {ID_A}\n---\n"
        f"# T {ID_B}\n\n"
        f"Sub <!-- {ID_D} -->\n---\n\n"
        '[inline](other.md "title") <https://example.com>\n'
        f'[r]: other.md "{"a" * 64} {ID_C}"\n'
    )

    def test_copy_is_reissued_and_original_is_unchanged(self):
        self.write("orig.md", self.DOC)
        self.write("copy.md", self.DOC)
        files = ["orig.md", "copy.md"]
        unresolved = self.plan(files)
        self.assertFalse(unresolved.confirmed)
        origins = {
            report.dlid: next(loc for loc in report.locations if loc.path == "orig.md")
            for report in unresolved.duplicates
        }
        plan = self.plan(files, origins=origins)
        self.assertTrue(plan.confirmed)

        result = dlid_writer.apply_plan(self.root, plan)
        self.assertTrue(result.succeeded, result.failed)
        self.assertEqual(self.read("orig.md"), self.DOC)
        # 直前に空白のあるコメントは、再発行で空白ごと置き換える（空白は GitHub のアンカーを変える）
        expected = (
            self.DOC.replace(ID_A, D1)
            .replace(f" {ID_B}", f"<!-- {D2} -->")
            .replace(f" <!-- {ID_D} -->", f"<!-- {D3} -->")
        )
        self.assertEqual(self.read("copy.md"), expected)
        self.assertEqual(
            [(i.kind, i.replaced, i.dlid) for i in result.written],
            [
                (KIND_DOCUMENT, ID_A, D1),
                (KIND_SECTION, ID_B, D2),
                (KIND_SECTION, ID_D, D3),
            ],
        )

    def test_rerun_after_reissue_finds_no_duplicates(self):
        self.write("orig.md", self.DOC)
        self.write("copy.md", self.DOC)
        files = ["orig.md", "copy.md"]
        first = self.plan(files)
        origins = {
            report.dlid: next(loc for loc in report.locations if loc.path == "orig.md")
            for report in first.duplicates
        }
        dlid_writer.apply_plan(self.root, self.plan(files, origins=origins))
        again = self.plan(files)
        self.assertEqual(again.duplicates, ())
        self.assertEqual(again.items, ())


class RerunReconcilesWrittenIdsTest(WriterTestBase):
    """E-07: 失敗した実行の再実行は、書き込み済みの[DLID]を既存の[DLID]として照合し直す。"""

    @unittest.skipIf(
        hasattr(os, "geteuid") and os.geteuid() == 0, "root は読み取り専用を迂回する"
    )
    def test_written_ids_are_not_reissued_or_reported_as_duplicates(self):
        self.write("a.md", "# A\n")
        self.write("b.md", "# B\n")
        (self.root / "a.md").chmod(0o444)
        first = dlid_writer.apply_plan(self.root, self.plan(["a.md", "b.md"]))
        self.assertFalse(first.succeeded)
        written_b = self.read("b.md")

        (self.root / "a.md").chmod(0o644)
        plan = self.plan(["a.md", "b.md"])
        self.assertEqual(plan.duplicates, ())
        self.assertEqual({item.path for item in plan.items}, {"a.md"})
        second = dlid_writer.apply_plan(self.root, plan)
        self.assertTrue(second.succeeded)
        self.assertEqual(self.read("b.md"), written_b)
        self.assertTrue(self.read("a.md").startswith("---\ndoc_link_id: DLID-"))


class VerifyWrittenTest(unittest.TestCase):
    def test_accepts_only_the_planned_difference(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "a.md").write_text("# T\n", encoding="utf-8")
            plan = embed_plan.build_plan(tmp, ["a.md"], issue=fixed_issuer())
        after = f"---\ndoc_link_id: {D1}\n---\n\n# T<!-- {D2} -->\n"
        self.assertEqual(
            dlid_writer.verify_written("# T\n", after, list(plan.items)), []
        )
        legacy = f"---\ndoc_link_id: {D1}\n---\n\n# T {D2}\n"
        self.assertNotEqual(
            dlid_writer.verify_written("# T\n", legacy, list(plan.items)), []
        )

    def test_rejects_text_change_in_heading(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "a.md").write_text("# T\n", encoding="utf-8")
            plan = embed_plan.build_plan(tmp, ["a.md"], issue=fixed_issuer())
        after = f"---\ndoc_link_id: {D1}\n---\n\n# U<!-- {D2} -->\n"
        self.assertNotEqual(
            dlid_writer.verify_written("# T\n", after, list(plan.items)), []
        )

    def test_rejects_changed_frontmatter_key(self):
        before = "---\ntitle: x\n---\n# T\n"
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "a.md").write_text(before, encoding="utf-8")
            plan = embed_plan.build_plan(tmp, ["a.md"], issue=fixed_issuer())
        after = f"---\ntitle: y\ndoc_link_id: {D1}\n---\n# T<!-- {D2} -->\n"
        self.assertNotEqual(
            dlid_writer.verify_written(before, after, list(plan.items)), []
        )

    def test_rejects_a_changed_comment_or_key_on_the_doc_link_id_line(self):
        before = "---\ndoc_link_id: bogus # owner note\n---\n# T\n"
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "a.md").write_text(before, encoding="utf-8")
            plan = embed_plan.build_plan(tmp, ["a.md"], issue=fixed_issuer())
        items = list(plan.items)
        kept = f"---\ndoc_link_id: {D1} # owner note\n---\n# T<!-- {D2} -->\n"
        self.assertEqual(dlid_writer.verify_written(before, kept, items), [])
        for line in (
            f"doc_link_id: {D1}",
            f"doc_link_id: {D1} # other note",
            f'"doc_link_id": {D1} # owner note',
        ):
            with self.subTest(line=line):
                after = f"---\n{line}\n---\n# T<!-- {D2} -->\n"
                self.assertNotEqual(
                    dlid_writer.verify_written(before, after, items), []
                )

    def test_rejects_removed_heading(self):
        before = "# T\n\n## U\n"
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "a.md").write_text(before, encoding="utf-8")
            plan = embed_plan.build_plan(tmp, ["a.md"], issue=fixed_issuer())
        after = f"---\ndoc_link_id: {D1}\n---\n\n# T<!-- {D2} -->\n"
        self.assertNotEqual(
            dlid_writer.verify_written(before, after, list(plan.items)), []
        )


if __name__ == "__main__":
    unittest.main()
