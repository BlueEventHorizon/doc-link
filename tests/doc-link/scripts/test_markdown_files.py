import os
import shutil
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = PROJECT_ROOT / "plugins" / "doc-link" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import markdown_files  # noqa: E402
from markdown_files import check_path, list_markdown, match_name  # noqa: E402

TEMP_BASE = PROJECT_ROOT / ".temp" / "doc-link"

NFC_NAME = unicodedata.normalize("NFC", "がぎ.md")
NFD_NAME = unicodedata.normalize("NFD", "がぎ.md")


class TreeTestCase(unittest.TestCase):
    """プロジェクトルートと、その外のディレクトリを、別々に作る。"""

    DEPTH = 4

    def setUp(self):
        self.root = self.make_directory("markdown_files_")
        self.outside = self.make_directory("markdown_files_outside_")

    def make_directory(self, prefix):
        TEMP_BASE.mkdir(parents=True, exist_ok=True)
        directory = Path(tempfile.mkdtemp(dir=TEMP_BASE, prefix=prefix))
        self.addCleanup(shutil.rmtree, directory, ignore_errors=True)
        return directory

    def make(self, *relative_paths, base=None):
        for relative in relative_paths:
            path = (base or self.root) / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# t\n", encoding="utf-8")

    def link(self, name, target, base=None):
        ((base or self.root) / name).symlink_to(target)

    def lock(self, relative, mode=0o000, base=None):
        if os.geteuid() == 0:
            self.skipTest("root は権限で読めなくならない")
        directory = (base or self.root) / relative
        directory.chmod(mode)
        self.addCleanup(directory.chmod, 0o755)

    def listed(self, follow_outside):
        return list(list_markdown(self.root, follow_outside).paths)

    def reason(self, path, follow_outside=False):
        return check_path(self.root, path, follow_outside).reason

    def entity(self, path):
        """実体を見分ける値。名前の表記に依らない。調べられないものは、ほかと一致しない。"""
        try:
            status = os.stat(path)
        except OSError:
            return str(path)
        return status.st_dev, status.st_ino

    def all_paths(self):
        """規則を当てずに、`DEPTH` 階層までのすべてのパスと、循環を通るかを返す。"""
        found = {}

        def visit(directory, relative, ancestors, cyclic, depth):
            try:
                names = os.listdir(directory)
            except PermissionError:
                return
            for name in names:
                entry = os.path.join(directory, name)
                path = unicodedata.normalize("NFC", f"{relative}{name}")
                real = self.entity(entry)
                through = cyclic or real in ancestors
                found[path] = through
                if os.path.isdir(entry) and depth < self.DEPTH:
                    visit(entry, f"{path}/", ancestors | {real}, through, depth + 1)

        visit(str(self.root), "", {self.entity(self.root)}, False, 1)
        return found

    def assertAgrees(self, follow_outside):
        """すべてのパスで、1 つのパスの確認が一覧と一致する。違うのは、循環を通るパスだけである。"""
        paths = self.all_paths()
        listed = set(self.listed(follow_outside))
        # 一覧のすべてのパスを、突き合わせに含んでいる
        self.assertLessEqual(listed, set(paths))
        included = {
            path
            for path in paths
            if check_path(self.root, path, follow_outside).included
        }
        self.assertEqual(listed, {path for path in included if not paths[path]})
        return included - listed


class ListTest(TreeTestCase):
    """DES-018 §6 の「一覧」の配置を、1 つずつ、設定が `skip` と `follow` のそれぞれで確かめる。"""

    def assertListed(self, expected, *, follow=None):
        """`follow` を渡さないときは、2 つの設定で同じ結果になることを確かめる。

        同じ配置のすべてのパスで、1 つのパスの確認が一覧と一致することも確かめる。
        """
        self.assertEqual(self.listed(False), expected)
        self.assertEqual(self.listed(True), expected if follow is None else follow)
        self.assertAgrees(False)
        self.assertAgrees(True)

    def test_only_markdown_outside_the_fixed_exclusions_is_listed(self):
        self.make("top.md", "docs/a.MD", "docs/b.txt", "docs/build/c.md", ".git/d.md")
        self.assertListed(["docs/a.MD", "top.md"])

    def test_linked_files_and_directories_are_listed_with_their_own_paths(self):
        self.make("docs/a.md", "docs/sub/b.md")
        self.link("file_link.md", self.root / "docs" / "a.md")
        self.link("dir_link", self.root / "docs" / "sub")
        self.assertListed(
            ["dir_link/b.md", "docs/a.md", "docs/sub/b.md", "file_link.md"]
        )

    def test_every_path_to_the_same_entity_is_listed(self):
        self.make("docs/a.md")
        self.link("one", self.root / "docs")
        self.link("two", self.root / "docs")
        self.assertListed(["docs/a.md", "one/a.md", "two/a.md"])

    def test_entities_under_a_fixed_exclusion_are_not_listed(self):
        self.make("a.md", "vendor/v.md", "vendor/deep/w.md")
        self.link("file_link.md", self.root / "vendor" / "v.md")
        self.link("dir_link", self.root / "vendor")
        self.link("deep_link", self.root / "vendor" / "deep")
        self.assertListed(["a.md"])

    def test_entities_outside_the_root_are_listed_only_when_followed(self):
        self.make("a.md")
        self.make("ext.md", base=self.outside)
        self.link("file_link.md", self.outside / "ext.md")
        self.link("dir_link", self.outside)
        self.assertListed(["a.md"], follow=["a.md", "dir_link/ext.md", "file_link.md"])

    def test_the_fixed_exclusions_do_not_apply_to_an_outside_entity_path(self):
        self.make("build/x.md", base=self.outside)
        self.link("plain", self.outside / "build")
        self.assertListed([], follow=["plain/x.md"])

    def test_a_link_back_to_an_ancestor_is_not_entered(self):
        self.make("docs/a.md")
        self.link("docs/loop", self.root / "docs")
        self.link("root_loop", self.root)
        self.assertListed(["docs/a.md"])

    def test_an_unreadable_directory_is_returned_with_its_cause(self):
        self.make("a.md", "docs/locked/b.md")
        self.lock("docs/locked")
        for follow_outside in (False, True):
            with self.subTest(follow_outside=follow_outside):
                result = list_markdown(self.root, follow_outside)
                self.assertEqual(result.paths, ("a.md",))
                self.assertEqual(
                    [entry.path for entry in result.unreadable], ["docs/locked"]
                )
                self.assertIsInstance(result.unreadable[0].cause, PermissionError)

        self.assertListed(["a.md"])

    def test_a_directory_that_can_be_listed_but_not_entered_is_returned(self):
        self.make("a.md", "docs/locked/b.md", "docs/locked/sub/c.md")
        self.lock("docs/locked", 0o444)
        for follow_outside in (False, True):
            with self.subTest(follow_outside=follow_outside):
                unreadable = list_markdown(self.root, follow_outside).unreadable
                self.assertEqual([entry.path for entry in unreadable], ["docs/locked"])
                self.assertIsInstance(unreadable[0].cause, PermissionError)
        self.assertListed(["a.md"])

    def test_a_link_whose_target_cannot_be_examined_is_returned(self):
        self.make("a.md", "vendor/v.md")
        self.make("locked/ext.md", base=self.outside)
        self.link("out.md", self.outside / "locked" / "ext.md")
        self.link("excluded.md", self.root / "vendor" / "v.md")
        self.link("broken.md", self.root / "nowhere.md")
        self.lock("locked", base=self.outside)
        self.lock("vendor")
        unreadable = {
            follow_outside: [
                entry.path
                for entry in list_markdown(self.root, follow_outside).unreadable
            ]
            for follow_outside in (False, True)
        }
        # 含まないことが決まっているものは、読めなくても報告しない
        self.assertEqual(unreadable, {False: [], True: ["out.md"]})
        self.assertListed(["a.md"])
        self.assertEqual(self.reason("out.md"), markdown_files.REASON_OUTSIDE_LINK)
        self.assertEqual(
            self.reason("out.md", True), markdown_files.REASON_UNREADABLE_DIRECTORY
        )
        self.assertEqual(
            self.reason("excluded.md"), markdown_files.REASON_FIXED_EXCLUDED
        )

    def test_a_link_that_spells_an_actual_name_in_another_case(self):
        self.make("docs/a.md", "vendor/v.md")
        if not (self.root / "DOCS").exists():
            self.skipTest("大文字小文字を区別する環境では、指す先の無いリンクである")
        self.link("excluded", self.root / "Vendor")
        self.link("same", self.root / "Docs")
        self.link("docs/loop", self.root / "Docs")
        self.assertListed(["docs/a.md", "same/a.md"])
        self.assertEqual(
            self.reason("excluded/v.md"), markdown_files.REASON_FIXED_EXCLUDED
        )

    def test_paths_are_nfc(self):
        self.make(NFD_NAME)
        self.assertListed([NFC_NAME])

    def test_the_configuration_file_is_not_read(self):
        self.make("a.md")
        (self.root / ".doc-link").mkdir()
        (self.root / ".doc-link" / "config.json").write_text("broken", "utf-8")
        self.assertListed(["a.md"])


class AgreementTest(TreeTestCase):
    """すべてのパス（載るものも載らないものも）で、1 つのパスの確認が一覧と一致する。"""

    def setUp(self):
        super().setUp()
        self.make(
            "top.md",
            "docs/a.md",
            "docs/Upper.MD",
            "docs/note.txt",
            "docs/sub/b.md",
            "docs/build/x.md",
            f"docs/{NFD_NAME}",
            "vendor/v.md",
        )
        self.make("ext.md", "build/y.md", base=self.outside)
        root, outside = self.root, self.outside
        self.link("file_link.md", root / "docs" / "a.md")
        self.link("dir_link", root / "docs")
        self.link("broken.md", root / "nowhere.md")
        self.link("excluded_file.md", root / "vendor" / "v.md")
        self.link("excluded_dir", root / "vendor")
        self.link("out_file.md", outside / "ext.md")
        self.link("out_dir", outside)
        # 外の実体のパスには、固定の除外を当てない
        self.link("plain", outside / "build", base=outside)
        # 途中で固定の除外の配下・ルートの外へ出て、中へ戻る
        self.link("back", root / "docs", base=root / "vendor")
        self.link("back", root / "docs", base=outside)
        self.link("back.md", root / "docs" / "a.md", base=outside)
        # 循環
        self.link("docs/loop", root / "docs")
        self.link("root_loop", root)

    def test_the_two_results_differ_only_on_paths_through_a_cycle(self):
        for follow_outside in (False, True):
            with self.subTest(follow_outside=follow_outside):
                cyclic = self.assertAgrees(follow_outside)
                self.assertIn("docs/loop/a.md", cyclic)
                self.assertIn("root_loop/docs/a.md", cyclic)

    def test_the_listed_paths(self):
        docs = ["Upper.MD", "a.md", "sub/b.md", NFC_NAME]
        common = [
            *(f"dir_link/{name}" for name in docs),
            *(f"docs/{name}" for name in docs),
            "file_link.md",
            "top.md",
        ]
        outside = [
            *(f"out_dir/back/{name}" for name in docs),
            "out_dir/back.md",
            "out_dir/ext.md",
            "out_dir/plain/y.md",
            "out_file.md",
        ]
        self.assertEqual(self.listed(False), sorted(common))
        self.assertEqual(self.listed(True), sorted(common + outside))

    def test_reasons(self):
        expected = {
            "docs/nothing.md": markdown_files.REASON_NOT_FOUND,
            "docs/a.md/b.md": markdown_files.REASON_NOT_FOUND,
            "broken.md": markdown_files.REASON_NOT_FOUND,
            "../x.md": markdown_files.REASON_OUTSIDE_ROOT,
            "docs/../../x.md": markdown_files.REASON_OUTSIDE_ROOT,
            str(self.outside / "ext.md"): markdown_files.REASON_OUTSIDE_ROOT,
            str(self.root / "top.md"): None,
            str(self.root / "vendor" / "v.md"): markdown_files.REASON_FIXED_EXCLUDED,
            "docs/build/x.md": markdown_files.REASON_FIXED_EXCLUDED,
            "excluded_file.md": markdown_files.REASON_FIXED_EXCLUDED,
            "excluded_dir/v.md": markdown_files.REASON_FIXED_EXCLUDED,
            "excluded_dir/back/a.md": markdown_files.REASON_FIXED_EXCLUDED,
            "out_dir/build/y.md": markdown_files.REASON_FIXED_EXCLUDED,
            "docs/note.txt": markdown_files.REASON_NOT_MARKDOWN,
            "docs": markdown_files.REASON_NOT_MARKDOWN,
            ".": markdown_files.REASON_NOT_MARKDOWN,
            "": markdown_files.REASON_NOT_MARKDOWN,
            "out_file.md": None,
            "out_dir/ext.md": None,
            "out_dir/back/a.md": None,
            "docs/./sub/../a.md": None,
        }
        when_skipped = {
            path: markdown_files.REASON_OUTSIDE_LINK
            for path in expected
            # パスに固定の除外の名前があることは、リンクの実体を見なくても決まる
            if path.startswith("out_") and "/build/" not in path
        }
        for path, reason in expected.items():
            with self.subTest(path=path):
                self.assertEqual(self.reason(path, True), reason)
                self.assertEqual(
                    self.reason(path, False), when_skipped.get(path, reason)
                )

    def test_nothing_there_is_told_before_the_other_reasons(self):
        for path in ("vendor/nothing.md", "out_dir/nothing.md"):
            with self.subTest(path=path):
                self.assertEqual(self.reason(path), markdown_files.REASON_NOT_FOUND)


class PathCheckTest(TreeTestCase):
    def test_a_name_the_os_rejects_below_an_unreadable_outside_directory(self):
        outside = Path(tempfile.mkdtemp(dir=TEMP_BASE, prefix="markdown_files_out_"))
        self.addCleanup(shutil.rmtree, outside, ignore_errors=True)
        (self.root / "out").symlink_to(outside)
        outside.chmod(0o000)
        self.addCleanup(outside.chmod, 0o755)
        for name in ("x\0.md", "x\0/b.md", "\ud800.md"):
            for follow_outside in (False, True):
                with self.subTest(name=ascii(name), follow_outside=follow_outside):
                    self.assertEqual(
                        self.reason(f"out/{name}", follow_outside),
                        markdown_files.REASON_NOT_FOUND,
                    )

    def test_a_path_below_an_unreadable_directory_cannot_be_confirmed(self):
        self.make("docs/locked/a.md", "build/locked/b.md")
        self.lock("docs/locked")
        self.lock("build/locked")
        unreadable = markdown_files.REASON_UNREADABLE_DIRECTORY
        self.assertEqual(self.reason("docs/locked/a.md"), unreadable)
        self.assertEqual(self.reason("docs/Locked/a.md"), unreadable)
        # 読めなくても、含まないことが決まっている
        self.assertEqual(
            self.reason("build/locked/b.md"), markdown_files.REASON_FIXED_EXCLUDED
        )
        self.assertEqual(
            self.reason("docs/locked/a.txt"), markdown_files.REASON_NOT_MARKDOWN
        )
        self.assertEqual(
            self.reason("docs/locked/build/a.md"), markdown_files.REASON_FIXED_EXCLUDED
        )

    def test_a_link_to_itself_is_nothing(self):
        self.link("self.md", self.root / "self.md")
        self.assertEqual(self.reason("self.md"), markdown_files.REASON_NOT_FOUND)
        self.assertEqual(self.reason("self.md/a.md"), markdown_files.REASON_NOT_FOUND)

    def test_nfc_and_nfd_names_are_the_same(self):
        self.make(NFD_NAME)
        for path in (NFC_NAME, NFD_NAME):
            self.assertIsNone(self.reason(path))

    def test_an_absolute_path_below_a_root_with_an_nfd_name(self):
        name = unicodedata.normalize("NFD", "がぎ")
        self.make(f"{name}/a.md")
        root = self.root / name
        for form in ("NFC", "NFD"):
            path = unicodedata.normalize(form, str(root / "a.md"))
            with self.subTest(form=form):
                self.assertIsNone(check_path(root, path, False).reason)

    def test_a_case_only_difference_is_not_included_and_gives_the_actual_path(self):
        self.make("docs/Sub/a.md")
        for path in (
            "Docs/Sub/a.md",
            "docs/sub/a.md",
            "docs/Sub/A.md",
            "DOCS/SUB/A.MD",
        ):
            for follow_outside in (False, True):
                with self.subTest(path=path, follow_outside=follow_outside):
                    result = check_path(self.root, path, follow_outside)
                    self.assertFalse(result.included)
                    self.assertEqual(result.reason, markdown_files.REASON_CASE_MISMATCH)
                    self.assertEqual(result.actual_paths, ("docs/Sub/a.md",))

    def test_a_case_only_difference_of_a_parent_with_nothing_below_is_nothing(self):
        self.make("docs/a.md")
        result = check_path(self.root, "Docs/b.md", False)
        self.assertEqual(result.reason, markdown_files.REASON_NOT_FOUND)
        self.assertEqual(result.actual_paths, ())

    def test_every_actual_path_is_given_when_two_names_differ_only_by_case(self):
        # 大文字小文字を区別しない環境では 2 つの名前を置けないので、ルートの一覧を差し替える
        self.make("docs/a.md", "DOCS/a.md")
        real_listdir = os.listdir

        def listing(path):
            if str(path).rstrip("/") == str(self.root):
                return ["docs", "DOCS"]
            return real_listdir(path)

        with mock.patch.object(markdown_files.os, "listdir", listing):
            both = check_path(self.root, "Docs/a.md", False)
            exact = check_path(self.root, "docs/a.md", False)
        self.assertEqual(both.reason, markdown_files.REASON_CASE_MISMATCH)
        self.assertEqual(both.actual_paths, ("DOCS/a.md", "docs/a.md"))
        self.assertTrue(exact.included)

    def test_only_the_directories_on_the_path_are_listed(self):
        self.make("docs/sub/a.md", "docs/other/b.md", "elsewhere/c.md")
        entered = []
        real_listdir = os.listdir

        def spy(path):
            entered.append(os.path.relpath(path, self.root))
            return real_listdir(path)

        with mock.patch.object(markdown_files.os, "listdir", spy):
            self.assertIsNone(self.reason("docs/sub/a.md"))
        self.assertEqual(entered, [".", "docs", "docs/sub"])


class MatchNameTest(unittest.TestCase):
    """名前の比較は、一覧を与えて、OS に依らずに確かめる。"""

    def test_an_exact_name(self):
        result = match_name("a.md", ["b.md", "a.md"])
        self.assertEqual((result.exact, result.case_variants), ("a.md", ()))

    def test_no_name(self):
        result = match_name("a.md", ["b.md", "a.mdx"])
        self.assertEqual((result.exact, result.case_variants), (None, ()))

    def test_the_actual_name_is_given_for_an_nfd_name(self):
        self.assertEqual(match_name(NFC_NAME, [NFD_NAME]).exact, NFD_NAME)
        self.assertEqual(match_name(NFD_NAME, [NFC_NAME]).exact, NFC_NAME)

    def test_a_case_only_difference_is_found_across_normalization(self):
        actual = unicodedata.normalize("NFD", "École.md")
        result = match_name("école.md", [actual])
        self.assertEqual((result.exact, result.case_variants), (None, (actual,)))

    def test_every_name_that_differs_only_by_case_is_given(self):
        names = ["readme.md", "README.md", "other.md"]
        result = match_name("Readme.md", names)
        self.assertIsNone(result.exact)
        self.assertEqual(result.case_variants, ("README.md", "readme.md"))

    def test_an_exact_name_is_distinguished_from_its_case_variants(self):
        result = match_name("readme.md", ["README.md", "readme.md"])
        self.assertEqual(result.exact, "readme.md")
        self.assertEqual(result.case_variants, ("README.md",))


if __name__ == "__main__":
    unittest.main()
