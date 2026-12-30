import ast
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = PROJECT_ROOT / "plugins" / "doc-link" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import document_replace  # noqa: E402

ORIGINAL = b"# T\r\n\nbody\n"
WRITTEN = b"# T2\r\n\nbody\n"
USER_EDIT = "\n利用者の追記\n".encode()

IS_ROOT = hasattr(os, "geteuid") and os.geteuid() == 0


class ReplaceTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.target = self.root / "a.md"
        self.target.write_bytes(ORIGINAL)
        self.temp_dir = self.root / ".temp" / "doc-link" / "some-operation"
        self.options = {"temp_dir": self.temp_dir, "temp_prefix": "some_"}

    def assert_no_temp_files(self):
        left = list(self.temp_dir.iterdir()) if self.temp_dir.exists() else []
        self.assertEqual(left, [])


class IsWritableTest(ReplaceTestBase):
    def test_a_writable_document_is_reported_as_writable(self):
        self.assertTrue(document_replace.is_writable(self.target))

    @unittest.skipIf(IS_ROOT, "root は読み取り専用を迂回する")
    def test_a_read_only_document_is_reported_as_not_writable(self):
        self.target.chmod(0o444)
        self.assertFalse(document_replace.is_writable(self.target))

    @unittest.skipIf(IS_ROOT, "root は読み取り専用を迂回する")
    def test_a_link_to_a_read_only_document_is_reported_as_not_writable(self):
        self.target.chmod(0o444)
        link = self.root / "link.md"
        link.symlink_to(self.target)
        self.assertFalse(document_replace.is_writable(link))


class ReplaceDocumentTest(ReplaceTestBase):
    def test_the_bytes_are_replaced_as_given(self):
        document_replace.replace_document(self.target, WRITTEN, **self.options)
        self.assertEqual(self.target.read_bytes(), WRITTEN)
        self.assert_no_temp_files()

    def test_the_original_permissions_are_kept(self):
        for mode in (0o640, 0o600, 0o755, 0o444):
            with self.subTest(mode=oct(mode)):
                self.target.chmod(mode)
                document_replace.replace_document(self.target, WRITTEN, **self.options)
                self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), mode)

    def test_the_temp_file_uses_the_directory_and_prefix_of_the_caller(self):
        real_replace = os.replace
        sources = []

        def recording(source, destination):
            sources.append(Path(source))
            real_replace(source, destination)

        with mock.patch.object(document_replace.os, "replace", recording):
            document_replace.replace_document(self.target, WRITTEN, **self.options)
        self.assertEqual([path.parent for path in sources], [self.temp_dir])
        self.assertTrue(sources[0].name.startswith("some_"), sources[0].name)

    def test_a_failed_replace_keeps_the_document_and_leaves_no_temp_file(self):
        with (
            mock.patch.object(document_replace.os, "replace", side_effect=OSError("x")),
            self.assertRaises(OSError),
        ):
            document_replace.replace_document(self.target, WRITTEN, **self.options)
        self.assertEqual(self.target.read_bytes(), ORIGINAL)
        self.assertTrue(self.temp_dir.is_dir())
        self.assert_no_temp_files()

    def test_a_missing_document_is_not_created(self):
        missing = self.root / "missing.md"
        with self.assertRaises(FileNotFoundError):
            document_replace.replace_document(missing, WRITTEN, **self.options)
        self.assertFalse(missing.exists())
        self.assert_no_temp_files()


class SymlinkTest(ReplaceTestBase):
    """リンクのパスを渡しても、リンクが残り、実体の内容だけが変わる。"""

    def setUp(self):
        super().setUp()
        (self.root / "links").mkdir()
        self.link = self.root / "links" / "link.md"
        self.link.symlink_to(Path("..") / "a.md")
        self.target.chmod(0o640)

    def assert_only_the_real_file_is(self, data):
        self.assertTrue(self.link.is_symlink())
        self.assertEqual(os.readlink(self.link), os.path.join("..", "a.md"))
        self.assertFalse(self.target.is_symlink())
        self.assertEqual(self.target.read_bytes(), data)
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o640)
        self.assert_no_temp_files()

    def test_replace_keeps_the_link(self):
        document_replace.replace_document(self.link, WRITTEN, **self.options)
        self.assert_only_the_real_file_is(WRITTEN)

    def test_replace_through_a_chain_of_links_keeps_every_link(self):
        outer = self.root / "outer.md"
        outer.symlink_to(self.link)
        document_replace.replace_document(outer, WRITTEN, **self.options)
        self.assertTrue(outer.is_symlink())
        self.assert_only_the_real_file_is(WRITTEN)

    def test_replace_if_unchanged_keeps_the_link(self):
        document_replace.replace_if_unchanged(
            self.link, WRITTEN, ORIGINAL, **self.options
        )
        self.assert_only_the_real_file_is(WRITTEN)

    def test_revert_keeps_the_link(self):
        self.target.write_bytes(WRITTEN)
        result = document_replace.revert_document(
            self.link, ORIGINAL, WRITTEN, **self.options
        )
        self.assertEqual(result.status, document_replace.REVERTED)
        self.assert_only_the_real_file_is(ORIGINAL)


class ReplaceIfUnchangedTest(ReplaceTestBase):
    def test_an_unchanged_document_is_replaced(self):
        document_replace.replace_if_unchanged(
            self.target, WRITTEN, ORIGINAL, **self.options
        )
        self.assertEqual(self.target.read_bytes(), WRITTEN)
        self.assert_no_temp_files()

    def test_a_document_changed_after_the_check_is_not_written(self):
        edited = ORIGINAL + USER_EDIT
        self.target.write_bytes(edited)
        with self.assertRaises(document_replace.DocumentChanged):
            document_replace.replace_if_unchanged(
                self.target, WRITTEN, ORIGINAL, **self.options
            )
        self.assertEqual(self.target.read_bytes(), edited)
        self.assert_no_temp_files()

    def test_a_change_of_only_the_newline_is_a_change(self):
        edited = ORIGINAL.replace(b"\r\n", b"\n")
        self.target.write_bytes(edited)
        with self.assertRaises(document_replace.DocumentChanged):
            document_replace.replace_if_unchanged(
                self.target, WRITTEN, ORIGINAL, **self.options
            )
        self.assertEqual(self.target.read_bytes(), edited)

    def test_a_changed_document_is_distinguished_from_an_os_error(self):
        # 使う側は、OSError を「書き込めない」として扱う
        self.assertFalse(issubclass(document_replace.DocumentChanged, OSError))
        self.target.unlink()
        with self.assertRaises(FileNotFoundError):
            document_replace.replace_if_unchanged(
                self.target, WRITTEN, ORIGINAL, **self.options
            )


class RevertDocumentTest(ReplaceTestBase):
    def setUp(self):
        super().setUp()
        self.target.write_bytes(WRITTEN)

    def revert(self):
        return document_replace.revert_document(
            self.target, ORIGINAL, WRITTEN, **self.options
        )

    def test_the_document_is_returned_to_the_original(self):
        self.target.chmod(0o640)
        self.assertEqual(
            self.revert(), document_replace.RevertResult(document_replace.REVERTED)
        )
        self.assertEqual(self.target.read_bytes(), ORIGINAL)
        self.assertEqual(stat.S_IMODE(self.target.stat().st_mode), 0o640)
        self.assert_no_temp_files()

    def test_a_document_edited_after_the_replace_is_kept(self):
        self.target.write_bytes(WRITTEN + USER_EDIT)
        self.assertEqual(
            self.revert(), document_replace.RevertResult(document_replace.KEPT_EDITED)
        )
        self.assertEqual(self.target.read_bytes(), WRITTEN + USER_EDIT)
        self.assert_no_temp_files()

    def test_a_document_that_does_not_match_after_the_revert_is_reported(self):
        def broken(target, data, *, temp_dir, temp_prefix):
            target.write_bytes(data + b"extra")

        with mock.patch.object(document_replace, "replace_document", broken):
            result = self.revert()
        self.assertEqual(
            result, document_replace.RevertResult(document_replace.MISMATCHED)
        )

    def test_an_os_error_is_returned_with_its_cause(self):
        error = OSError("disk gone")
        with mock.patch.object(document_replace.os, "replace", side_effect=error):
            result = self.revert()
        self.assertEqual(result.status, document_replace.REVERT_FAILED)
        self.assertIs(result.error, error)
        self.assertEqual(self.target.read_bytes(), WRITTEN)
        self.assert_no_temp_files()

    def test_a_document_removed_after_the_replace_is_reported_as_failed(self):
        self.target.unlink()
        result = self.revert()
        self.assertEqual(result.status, document_replace.REVERT_FAILED)
        self.assertIsInstance(result.error, FileNotFoundError)
        self.assertFalse(self.target.exists())


class ContentIsNotJudgedTest(ReplaceTestBase):
    """何を書いてよいかは使う側が決める。部品は、文書の中身で拒否しない。"""

    DOCUMENTS = {
        "bom": b"\xef\xbb\xbf---\ntitle: x\n---\n# T\n",
        "unclosed_frontmatter": b"---\ntitle: x\n# T\n",
        "not_utf8": b"\xff\xfe# T\n",
    }

    def test_every_document_is_replaced_and_reverted(self):
        for name, original in self.DOCUMENTS.items():
            with self.subTest(document=name):
                written = original + b"added\n"
                self.target.write_bytes(original)
                self.assertTrue(document_replace.is_writable(self.target))
                document_replace.replace_if_unchanged(
                    self.target, written, original, **self.options
                )
                self.assertEqual(self.target.read_bytes(), written)
                result = document_replace.revert_document(
                    self.target, original, written, **self.options
                )
                self.assertEqual(result.status, document_replace.REVERTED)
                self.assertEqual(self.target.read_bytes(), original)

    def test_the_module_does_not_import_any_other_plugin_module(self):
        tree = ast.parse(
            (SCRIPTS_DIR / "document_replace.py").read_text(encoding="utf-8")
        )
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                names.add((node.module or "").split(".")[0])
        plugin_modules = {path.stem for path in SCRIPTS_DIR.glob("*.py")}
        self.assertEqual(names & plugin_modules, set())


if __name__ == "__main__":
    unittest.main()
