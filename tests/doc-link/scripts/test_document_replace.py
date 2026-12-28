"""文書の置き換えと取り消しの部品（`document_replace`）の試験。"""

import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))

import document_replace  # noqa: E402

ORIGINAL = "# 見出し\r\n\n本文\n".encode()
WRITTEN = "# 見出し\r\n\n書いた本文\n".encode()
EDITED = WRITTEN + "利用者の追記\n".encode()


class ReplaceTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.temp_dir = self.root / "work" / "place"
        self.target = self.root / "docs" / "a.md"
        self.target.parent.mkdir()
        self.target.write_bytes(ORIGINAL)

    def assert_no_temp_files(self):
        """置き場にも、文書の隣にも、一時ファイルが無い。"""
        left = list(self.temp_dir.iterdir()) if self.temp_dir.exists() else []
        self.assertEqual(left, [])
        self.assertEqual(list(self.target.parent.iterdir()), [self.target])


class CheckWritableTest(ReplaceTestBase):
    def test_a_writable_document_is_accepted(self):
        document_replace.check_writable(self.target)

    @unittest.skipIf(
        hasattr(os, "geteuid") and os.geteuid() == 0, "root は読み取り専用を迂回する"
    )
    def test_a_read_only_document_is_refused(self):
        self.target.chmod(0o444)
        with self.assertRaisesRegex(document_replace.ReplaceRefused, "読み取り専用"):
            document_replace.check_writable(self.target)
        self.assertEqual(self.target.read_bytes(), ORIGINAL)


class ReplaceIfUnchangedTest(ReplaceTestBase):
    def test_an_unchanged_document_is_replaced(self):
        document_replace.replace_if_unchanged(
            self.temp_dir, self.target, WRITTEN, ORIGINAL
        )
        self.assertEqual(self.target.read_bytes(), WRITTEN)
        self.assert_no_temp_files()

    def test_a_document_changed_after_it_was_read_is_not_written(self):
        self.target.write_bytes(EDITED)
        with self.assertRaisesRegex(document_replace.ReplaceRefused, "変更された"):
            document_replace.replace_if_unchanged(
                self.temp_dir, self.target, WRITTEN, ORIGINAL
            )
        self.assertEqual(self.target.read_bytes(), EDITED)
        self.assert_no_temp_files()

    def test_a_document_that_disappeared_is_an_os_error(self):
        self.target.unlink()
        with self.assertRaises(FileNotFoundError):
            document_replace.replace_if_unchanged(
                self.temp_dir, self.target, WRITTEN, ORIGINAL
            )
        self.assertFalse(self.target.exists())

    def test_the_content_is_not_interpreted(self):
        # BOM・閉じる行の無い frontmatter・UTF-8 でないバイト列のどれも、部品は拒否しない
        cases = {
            "bom": b"\xef\xbb\xbf---\ntitle: x\n---\n# T\n",
            "unclosed_frontmatter": b"---\ntitle: x\n# T\n",
            "not_utf8": b"\xff\xfe\x00",
        }
        for name, original in cases.items():
            with self.subTest(case=name):
                self.target.write_bytes(original)
                written = original + b"added\r\n"
                document_replace.check_writable(self.target)
                document_replace.replace_if_unchanged(
                    self.temp_dir, self.target, written, original
                )
                self.assertEqual(self.target.read_bytes(), written)
                result = document_replace.revert(
                    self.temp_dir, self.target, original, written
                )
                self.assertTrue(result.reverted, result.cause)
                self.assertEqual(self.target.read_bytes(), original)


class ReplaceDocumentTest(ReplaceTestBase):
    def test_it_replaces_without_comparing(self):
        self.target.write_bytes(EDITED)
        document_replace.replace_document(self.temp_dir, self.target, WRITTEN)
        self.assertEqual(self.target.read_bytes(), WRITTEN)

    def test_the_permissions_are_kept(self):
        for mode in (0o640, 0o755):
            with self.subTest(mode=oct(mode)):
                self.target.chmod(mode)
                document_replace.replace_document(self.temp_dir, self.target, WRITTEN)
                self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), mode)

    def test_the_temporary_file_is_made_in_the_given_directory(self):
        sources = []
        real_replace = os.replace

        def record(source, target):
            sources.append(Path(source))
            real_replace(source, target)

        with mock.patch.object(document_replace.os, "replace", record):
            document_replace.replace_document(self.temp_dir, self.target, WRITTEN)
        self.assertEqual([source.parent for source in sources], [self.temp_dir])
        self.assert_no_temp_files()

    def test_a_failed_replace_keeps_the_document_and_leaves_no_temporary_file(self):
        with (
            mock.patch.object(
                document_replace.os, "replace", side_effect=OSError("no space")
            ),
            self.assertRaisesRegex(OSError, "no space"),
        ):
            document_replace.replace_document(self.temp_dir, self.target, WRITTEN)
        self.assertEqual(self.target.read_bytes(), ORIGINAL)
        self.assertTrue(self.temp_dir.is_dir())
        self.assert_no_temp_files()


class RevertTest(ReplaceTestBase):
    def setUp(self):
        super().setUp()
        self.target.write_bytes(WRITTEN)

    def revert(self):
        return document_replace.revert(self.temp_dir, self.target, ORIGINAL, WRITTEN)

    def test_a_written_document_goes_back_to_the_original(self):
        self.target.chmod(0o640)
        result = self.revert()
        self.assertTrue(result.reverted)
        self.assertIn("元に戻した", result.cause)
        self.assertEqual(self.target.read_bytes(), ORIGINAL)
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o640)
        self.assert_no_temp_files()

    def test_a_document_edited_after_the_write_is_kept(self):
        self.target.write_bytes(EDITED)
        result = self.revert()
        self.assertFalse(result.reverted)
        self.assertIn("利用者の編集", result.cause)
        self.assertEqual(self.target.read_bytes(), EDITED)

    def test_a_failed_revert_is_reported(self):
        with mock.patch.object(
            document_replace, "replace_document", side_effect=OSError("disk gone")
        ):
            result = self.revert()
        self.assertFalse(result.reverted)
        self.assertIn("取り消しにも失敗", result.cause)
        self.assertIn("disk gone", result.cause)
        self.assertEqual(self.target.read_bytes(), WRITTEN)

    def test_an_unreadable_document_is_reported(self):
        self.target.unlink()
        result = self.revert()
        self.assertFalse(result.reverted)
        self.assertIn("取り消しにも失敗", result.cause)

    def test_a_revert_that_does_not_restore_the_original_is_reported(self):
        def broken(temp_dir, target, data):
            target.write_bytes(data + b"extra")

        with mock.patch.object(document_replace, "replace_document", broken):
            result = self.revert()
        self.assertFalse(result.reverted)
        self.assertIn("元のバイト列と一致しない", result.cause)


if __name__ == "__main__":
    unittest.main()
