import argparse
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unicodedata
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS_DIR = PROJECT_ROOT / "plugins" / "doc-link" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import target_spec  # noqa: E402
from target_spec import TargetSpecError  # noqa: E402

TEMP_BASE = PROJECT_ROOT / ".temp" / "doc-link"


class TreeTestCase(unittest.TestCase):
    """プロジェクト内の .temp/doc-link/ 以下に fixture のディレクトリ構成を作る。"""

    def setUp(self):
        TEMP_BASE.mkdir(parents=True, exist_ok=True)
        self.root = Path(tempfile.mkdtemp(dir=TEMP_BASE, prefix="target_spec_"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    def make(self, *relative_paths):
        for relative in relative_paths:
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# t\n", encoding="utf-8")

    def parse(self, **kwargs):
        return target_spec.parse_target_arguments(root=self.root, **kwargs)

    def files(self, **kwargs):
        return target_spec.expand(self.parse(**kwargs), self.root)


class NormalizePathTest(TreeTestCase):
    def test_an_absolute_path_below_a_root_with_an_nfd_name(self):
        root = self.root / unicodedata.normalize("NFD", "がぎ")
        root.mkdir()
        for form in ("NFC", "NFD"):
            path = unicodedata.normalize(form, str(root / "a.md"))
            with self.subTest(form=form):
                self.assertEqual(target_spec.normalize_path(str(root), path), "a.md")
                self.assertEqual(target_spec.normalize_path(root, path), "a.md")
        with self.assertRaises(TargetSpecError):
            target_spec.normalize_path(str(root), str(self.root / "a.md"))

    def test_an_absolute_path_through_a_link_above_the_root(self):
        root = self.root / "project"
        root.mkdir()
        (self.root / "alias").symlink_to(root)
        path = str(self.root / "alias" / "docs" / "a.md")
        self.assertEqual(target_spec.normalize_path(str(root), path), "docs/a.md")
        self.assertEqual(
            target_spec.normalize_path(str(root), str(self.root / "alias")), "."
        )


class UnusableNameTest(TreeTestCase):
    def test_a_name_the_os_rejects_is_reported_missing_and_the_rest_continues(self):
        self.make("docs/a.md")
        for name in ("docs/x\0.md", "docs/\udc80.md", "x\0/b.md", "x\0/y/b.md"):
            with self.subTest(name=ascii(name)):
                result = self.files(key="k", paths=[name, "docs/a.md"], dirs=[name])
                self.assertEqual(result.files, ["docs/a.md"])
                self.assertEqual(
                    [p.reason for p in result.problems],
                    [target_spec.PROBLEM_MISSING] * 2,
                )

    def test_below_a_link_to_the_outside(self):
        self.make("docs/a.md")
        (self.root / "up").symlink_to(self.root.parent)
        for follow in (False, True):
            for name in ("up/x\0.md", "up/\ud800/b.md", "up/\udc80.md"):
                with self.subTest(follow=follow, name=ascii(name)):
                    result = target_spec.expand(
                        target_spec.TargetSpec(
                            key="k",
                            paths=(name, "docs/a.md"),
                            dirs=(name, f"{name}/*"),
                            follow_symlinks=follow,
                        ),
                        self.root,
                    )
                    self.assertEqual(result.files, ["docs/a.md"])
                    self.assertEqual(
                        [p.reason for p in result.problems],
                        [target_spec.PROBLEM_MISSING] * 2
                        + [target_spec.PROBLEM_NO_MATCH],
                    )


class KeyErrorsTest(unittest.TestCase):
    def test_only_an_empty_key_and_the_reserved_key_are_errors(self):
        for key in (None, "k", "ALL", " "):
            with self.subTest(key=key):
                self.assertEqual(target_spec.key_errors(key), [])
        self.assertIn("空である", target_spec.key_errors("")[0])
        self.assertIn("予約語", target_spec.key_errors("all")[0])


class HasTargetArgumentsTest(unittest.TestCase):
    """対象指定を受け取らなくてもよい操作が、対象指定なしの実行を見分ける。"""

    def parse(self, *argv):
        parser = argparse.ArgumentParser()
        target_spec.add_target_arguments(parser)
        return parser.parse_args(list(argv))

    def test_only_the_key_is_not_a_target(self):
        self.assertFalse(target_spec.has_target_arguments(self.parse()))
        self.assertFalse(target_spec.has_target_arguments(self.parse("--key", "k")))

    def test_every_target_argument_counts(self):
        for argv in (
            ("--paths", "a.md"),
            ("--paths-json", "[]"),
            ("--paths-file", "p.txt"),
            ("--dirs", "docs"),
            ("--dirs-json", "[]"),
            ("--exclude", "x"),
            ("--exclude-json", "[]"),
            ("--target-file", "t.json"),
            ("--all",),
        ):
            with self.subTest(argv=argv):
                self.assertTrue(target_spec.has_target_arguments(self.parse(*argv)))


class CombinationTest(TreeTestCase):
    def assertRejected(self, **kwargs):
        with self.assertRaises(TargetSpecError) as context:
            self.parse(**kwargs)
        self.assertTrue(context.exception.errors)

    def test_no_arguments_is_rejected_with_guidance(self):
        with self.assertRaises(TargetSpecError) as context:
            self.parse()
        self.assertIn("--dirs .", "".join(context.exception.errors))

    def test_all_flag_alone_is_rejected_with_guidance(self):
        with self.assertRaises(TargetSpecError) as context:
            self.parse(all_targets=True)
        self.assertIn("--dirs .", "".join(context.exception.errors))

    def test_paths_and_paths_json_are_concatenated(self):
        spec = self.parse(key="k", paths=["a.md"], paths_json='["b.md"]')
        self.assertEqual(spec.paths, ("a.md", "b.md"))

    def test_dirs_and_dirs_json_are_concatenated(self):
        spec = self.parse(key="k", dirs=["a"], dirs_json='["b"]')
        self.assertEqual(spec.dirs, ("a", "b"))

    def test_exclude_and_exclude_json_are_concatenated(self):
        spec = self.parse(key="k", paths=["a.md"], exclude=["x"], exclude_json='["y"]')
        self.assertEqual(spec.exclude, ("x", "y"))

    def test_paths_dirs_exclude_can_be_combined(self):
        spec = self.parse(key="k", paths=["a.md"], dirs=["d"], exclude=["e"])
        self.assertEqual(spec.key, "k")

    def test_target_spec_without_key_is_rejected(self):
        for name, value in [
            ("paths", ["a.md"]),
            ("paths_json", "[]"),
            ("paths_file", "x.json"),
            ("dirs", ["d"]),
            ("dirs_json", "[]"),
            ("exclude", ["e"]),
            ("exclude_json", "[]"),
        ]:
            with self.subTest(name=name):
                self.assertRejected(**{name: value})

    def test_key_all_is_rejected(self):
        self.assertRejected(key="all", paths=["a.md"])

    def test_empty_key_is_rejected(self):
        self.assertRejected(key="", paths=["a.md"])

    def test_all_with_target_spec_is_rejected(self):
        self.assertRejected(all_targets=True, paths=["a.md"])
        self.assertRejected(all_targets=True, dirs=["d"])
        self.assertRejected(all_targets=True, exclude=["e"])

    def test_all_with_key_is_rejected(self):
        self.assertRejected(all_targets=True, key="k", paths=["a.md"])

    def test_key_without_target_spec_is_rejected(self):
        self.assertRejected(key="k")

    def test_key_with_only_exclude_is_rejected(self):
        self.assertRejected(key="k", exclude=["e"])

    def test_key_with_empty_target_lists_is_rejected(self):
        self.assertRejected(key="k", paths_json="[]")

    def test_paths_file_alone_is_accepted(self):
        listing = self.root / "list.json"
        listing.write_text(json.dumps(["a.md", "./b/../c.md"]), encoding="utf-8")
        spec = self.parse(key="k", paths_file=str(listing))
        self.assertEqual(spec.paths, ("a.md", "c.md"))

    def test_paths_file_with_other_spec_is_rejected(self):
        listing = self.root / "list.json"
        listing.write_text("[]", encoding="utf-8")
        for other in ({"paths": ["a.md"]}, {"dirs": ["d"]}, {"exclude": ["e"]}):
            with self.subTest(other=other):
                self.assertRejected(key="k", paths_file=str(listing), **other)

    def test_invalid_json_is_rejected(self):
        self.assertRejected(key="k", paths_json="not json")
        self.assertRejected(key="k", paths_json='{"a": 1}')
        self.assertRejected(key="k", paths_json="[1]")

    def test_missing_paths_file_is_rejected(self):
        self.assertRejected(key="k", paths_file=str(self.root / "nothing.json"))

    def test_a_paths_file_that_is_not_utf8_is_rejected_with_the_option_and_the_path(
        self,
    ):
        # Issue #64: UnicodeDecodeError のまま漏らさない
        listing = self.root / "bad.json"
        listing.write_bytes(b'["\xff"]')
        with self.assertRaises(TargetSpecError) as context:
            self.parse(key="k", paths_file=str(listing))
        message = "".join(context.exception.errors)
        self.assertIn("--paths-file", message)
        self.assertIn(str(listing), message)

    def test_json_that_cannot_be_decoded_is_rejected_for_every_json_input(self):
        # Issue #64 の同種: 深すぎる入れ子は RecursionError、桁数の多すぎる整数は ValueError になる
        bad_inputs = {
            "deeply nested": "[" * 10000,
            "huge integer": "[" + "1" * 5000 + "]",
        }
        for name, text in bad_inputs.items():
            listing = self.root / "listing.json"
            listing.write_text(text, encoding="utf-8")
            for option in ("paths_json", "dirs_json", "exclude_json"):
                with self.subTest(name=name, option=option):
                    with self.assertRaises(TargetSpecError) as context:
                        self.parse(key="k", paths=["a.md"], **{option: text})
                    self.assertIn(
                        "JSON として読めない", "".join(context.exception.errors)
                    )
            with self.subTest(name=name, option="paths_file"):
                with self.assertRaises(TargetSpecError) as context:
                    self.parse(key="k", paths_file=str(listing))
                self.assertIn("--paths-file", "".join(context.exception.errors))

    def test_all_violations_are_reported_together(self):
        with self.assertRaises(TargetSpecError) as context:
            self.parse(key="all", all_targets=True)
        self.assertGreaterEqual(len(context.exception.errors), 2)


class NormalizationTest(TreeTestCase):
    def test_dot_slash_and_inner_dotdot_are_resolved(self):
        spec = self.parse(key="k", paths=["./a/../b/./c.md"])
        self.assertEqual(spec.paths, ("b/c.md",))

    def test_path_is_normalized_to_nfc(self):
        decomposed = unicodedata.normalize("NFD", "がぎ.md")
        spec = self.parse(key="k", paths=[decomposed])
        self.assertEqual(spec.paths, (unicodedata.normalize("NFC", "がぎ.md"),))

    def test_path_outside_root_is_rejected(self):
        for path in ("../x.md", "a/../../x.md", "/etc/hosts.md"):
            with self.subTest(path=path):
                with self.assertRaises(TargetSpecError):
                    self.parse(key="k", paths=[path])

    def test_dirs_and_exclude_outside_root_are_rejected(self):
        with self.assertRaises(TargetSpecError):
            self.parse(key="k", dirs=["../x"])
        with self.assertRaises(TargetSpecError):
            self.parse(key="k", paths=["a.md"], exclude=["../x"])

    def test_absolute_path_inside_root_is_made_relative(self):
        spec = self.parse(key="k", paths=[str(self.root / "a" / "b.md")])
        self.assertEqual(spec.paths, ("a/b.md",))

    def test_empty_path_is_rejected(self):
        with self.assertRaises(TargetSpecError):
            self.parse(key="k", paths=[""])

    def test_is_markdown_is_case_insensitive_and_excludes_markdown_extension(self):
        self.assertTrue(target_spec.is_markdown("a.md"))
        self.assertTrue(target_spec.is_markdown("a.MD"))
        self.assertTrue(target_spec.is_markdown("a.Md"))
        self.assertFalse(target_spec.is_markdown("a.markdown"))
        self.assertFalse(target_spec.is_markdown("a.txt"))
        self.assertFalse(target_spec.is_markdown("md"))


class FixedExclusionTest(TreeTestCase):
    def setUp(self):
        super().setUp()
        self.make(
            "a.md",
            "docs/b.md",
            "docs/node_modules/x.md",
            "docs/sub/.temp/y.md",
            ".git/g.md",
            ".claude/c.md",
            ".codex/c.md",
            ".temp/t.md",
            "vendor/v.md",
            "dist/d.md",
            "build/b.md",
            "target/t.md",
            "coverage/c.md",
            "__pycache__/p.md",
            ".venv/v.md",
            ".pytest_cache/p.md",
            ".mypy_cache/m.md",
            "docs/build.md",
        )

    def test_the_root_directory_skips_fixed_excluded_directories(self):
        self.assertEqual(
            self.files(key="k", dirs=["."]).files,
            ["a.md", "docs/b.md", "docs/build.md"],
        )

    def test_dirs_skips_fixed_excluded_directories(self):
        result = self.files(key="k", dirs=["docs"])
        self.assertEqual(result.files, ["docs/b.md", "docs/build.md"])

    def test_dirs_pattern_skips_fixed_excluded_directories(self):
        result = self.files(key="k", dirs=["*"])
        self.assertEqual(result.files, ["a.md", "docs/b.md", "docs/build.md"])

    def test_dirs_on_fixed_excluded_directory_yields_nothing(self):
        self.assertEqual(self.files(key="k", dirs=["vendor"]).files, [])
        self.assertEqual(self.files(key="k", dirs=["docs/node_modules"]).files, [])

    def test_dirs_on_fixed_excluded_directory_is_reported(self):
        for entry in ("vendor", "docs/node_modules"):
            with self.subTest(entry=entry):
                result = self.files(key="k", dirs=[entry])
                self.assertEqual(
                    [p.to_dict() for p in result.problems],
                    [{"path": entry, "reason": "fixed_excluded"}],
                )

    def test_dirs_on_the_root_is_not_reported_as_fixed_excluded(self):
        self.assertEqual(self.files(key="k", dirs=["."]).problems, [])

    def test_directly_specified_files_in_fixed_excluded_directories_are_reported(self):
        paths = [".git/g.md", "docs/node_modules/x.md", ".temp/t.md", "vendor/v.md"]
        result = self.files(key="k", paths=[*paths, "a.md"])
        self.assertEqual(result.files, ["a.md"])
        self.assertEqual(
            {p.path: p.reason for p in result.problems},
            {path: target_spec.PROBLEM_FIXED_EXCLUDED for path in paths},
        )

    def test_paths_file_files_in_fixed_excluded_directories_are_reported(self):
        listing = self.root / "list.json"
        listing.write_text(json.dumps([".git/g.md"]), encoding="utf-8")
        result = self.files(key="k", paths_file=str(listing))
        self.assertEqual(result.files, [])
        self.assertEqual(
            [p.to_dict() for p in result.problems],
            [{"path": ".git/g.md", "reason": "fixed_excluded"}],
        )

    def test_a_file_named_like_a_fixed_excluded_directory_is_not_excluded(self):
        self.make("docs/vendor")
        self.assertEqual(self.files(key="k", paths=["docs/build.md"]).problems, [])


class ExpansionTest(TreeTestCase):
    def setUp(self):
        super().setUp()
        self.make(
            "top.md",
            "docs/a.md",
            "docs/deep/b.md",
            "docs/deep/c.txt",
            "docs/Up.MD",
            "docs/old.markdown",
            "other/d.md",
            "other/draft/e.md",
            "skip/f.md",
            "skip/draft.md",
        )

    def test_dirs_collects_markdown_recursively(self):
        result = self.files(key="k", dirs=["docs"])
        self.assertEqual(result.files, ["docs/Up.MD", "docs/a.md", "docs/deep/b.md"])

    def test_dirs_root(self):
        result = self.files(key="k", dirs=["."])
        self.assertIn("top.md", result.files)
        self.assertIn("other/d.md", result.files)

    def test_dirs_pattern_matches_directories_and_files(self):
        result = self.files(key="k", dirs=["do*", "top.m?"])
        self.assertEqual(
            result.files,
            ["docs/Up.MD", "docs/a.md", "docs/deep/b.md", "top.md"],
        )

    def test_dirs_pattern_with_slash_matches_from_root(self):
        result = self.files(key="k", dirs=["docs/de*"])
        self.assertEqual(result.files, ["docs/deep/b.md"])

    def test_double_star_matches_zero_or_more_directories(self):
        self.make(
            "specs/design/a.md",
            "specs/x/design/b.md",
            "specs/x/y/design/c.md",
            "specs/x/other/d.md",
            "specs/e.md",
        )
        expected = [
            "specs/design/a.md",
            "specs/x/design/b.md",
            "specs/x/y/design/c.md",
        ]
        for pattern in ("specs/**/design/", "**/design", "specs/**/design/**"):
            with self.subTest(pattern=pattern):
                result = self.files(key="k", dirs=[pattern])
                self.assertEqual(result.files, expected)

    def test_double_star_in_exclude_matches_zero_or_more_directories(self):
        self.make(
            "specs/design/a.md",
            "specs/x/design/b.md",
            "specs/x/y/design/c.md",
            "specs/x/other/d.md",
            "specs/e.md",
        )
        result = self.files(key="k", dirs=["specs"], exclude=["specs/**/design"])
        self.assertEqual(result.files, ["specs/e.md", "specs/x/other/d.md"])
        result = self.files(key="k", dirs=["specs"], exclude=["specs/**/y"])
        self.assertEqual(
            result.files,
            [
                "specs/design/a.md",
                "specs/e.md",
                "specs/x/design/b.md",
                "specs/x/other/d.md",
            ],
        )

    def test_dirs_pattern_without_slash_matches_any_level(self):
        result = self.files(key="k", dirs=["draft*"])
        self.assertEqual(result.files, ["other/draft/e.md", "skip/draft.md"])

    def test_dirs_pattern_matching_non_markdown_file_adds_nothing(self):
        result = self.files(key="k", paths=["top.md"], dirs=["c.t*"])
        self.assertEqual(result.files, ["top.md"])

    def test_exclude_plain_name_matches_directory_at_any_level_not_filename(self):
        result = self.files(key="k", dirs=["other", "skip"], exclude=["draft"])
        self.assertEqual(result.files, ["other/d.md", "skip/draft.md", "skip/f.md"])

    def test_exclude_plain_name_does_not_match_filename(self):
        result = self.files(key="k", dirs=["skip"], exclude=["f.md"])
        self.assertEqual(result.files, ["skip/draft.md", "skip/f.md"])

    def test_exclude_with_slash_matches_path_exactly_or_descendants(self):
        result = self.files(key="k", dirs=["docs"], exclude=["docs/deep"])
        self.assertEqual(result.files, ["docs/Up.MD", "docs/a.md"])
        result = self.files(key="k", dirs=["docs"], exclude=["docs/a.md"])
        self.assertEqual(result.files, ["docs/Up.MD", "docs/deep/b.md"])

    def test_exclude_with_slash_does_not_match_partial_name(self):
        result = self.files(key="k", dirs=["docs"], exclude=["docs/de"])
        self.assertEqual(len(result.files), 3)

    def test_exclude_with_slash_is_not_a_name_match_at_other_levels(self):
        self.make("x/docs/deep/z.md")
        result = self.files(key="k", dirs=["docs", "x"], exclude=["docs/deep"])
        self.assertIn("x/docs/deep/z.md", result.files)
        self.assertNotIn("docs/deep/b.md", result.files)

    def test_exclude_pattern_without_slash_matches_directory_and_file_names(self):
        result = self.files(key="k", dirs=["docs", "other"], exclude=["dra*", "U?.MD"])
        self.assertEqual(result.files, ["docs/a.md", "docs/deep/b.md", "other/d.md"])

    def test_exclude_pattern_with_slash_matches_path_or_ancestor(self):
        result = self.files(key="k", dirs=["docs"], exclude=["docs/d*"])
        self.assertEqual(result.files, ["docs/Up.MD", "docs/a.md"])

    def test_exclude_applies_to_directly_specified_paths_and_reports_them(self):
        result = self.files(key="k", paths=["top.md", "docs/a.md"], exclude=["docs"])
        self.assertEqual(result.files, ["top.md"])
        self.assertEqual(
            [problem.to_dict() for problem in result.problems],
            [{"path": "docs/a.md", "reason": target_spec.PROBLEM_EXCLUDED}],
        )

    def test_missing_and_non_markdown_paths_are_reported_and_rest_continues(self):
        result = self.files(
            key="k",
            paths=[
                "top.md",
                "nothing.md",
                "docs/old.markdown",
                "docs/deep/c.txt",
                "docs",
            ],
        )
        self.assertEqual(result.files, ["top.md"])
        reported = {problem.path: problem.reason for problem in result.problems}
        self.assertEqual(
            reported,
            {
                "nothing.md": target_spec.PROBLEM_MISSING,
                "docs/old.markdown": target_spec.PROBLEM_NOT_MARKDOWN,
                "docs/deep/c.txt": target_spec.PROBLEM_NOT_MARKDOWN,
                "docs": target_spec.PROBLEM_NOT_MARKDOWN,
            },
        )

    def test_missing_directory_pattern_without_match_and_non_directory_are_reported(
        self,
    ):
        result = self.files(key="k", dirs=["absent", "zzz*", "top.md", "docs"])
        reported = {problem.path: problem.reason for problem in result.problems}
        self.assertEqual(
            reported,
            {
                "absent": target_spec.PROBLEM_MISSING,
                "zzz*": target_spec.PROBLEM_NO_MATCH,
                "top.md": target_spec.PROBLEM_NOT_DIRECTORY,
            },
        )
        self.assertEqual(len(result.files), 3)

    def test_uppercase_extension_is_markdown_in_every_specification_method(self):
        direct = self.files(key="k", paths=["docs/Up.MD"])
        walked = self.files(key="k", dirs=["docs"])
        pattern = self.files(key="k", dirs=["docs/U*"])
        for result in (direct, walked, pattern):
            self.assertIn("docs/Up.MD", result.files)

    def test_the_root_directory_lists_every_markdown(self):
        self.assertEqual(
            self.files(key="k", dirs=["."]).files,
            [
                "docs/Up.MD",
                "docs/a.md",
                "docs/deep/b.md",
                "other/d.md",
                "other/draft/e.md",
                "skip/draft.md",
                "skip/f.md",
                "top.md",
            ],
        )


class UnreadableDirectoryTest(TreeTestCase):
    """権限不足で読めないディレクトリは、黙って空として扱わず `unreadable` として報告する。"""

    def setUp(self):
        super().setUp()
        if os.geteuid() == 0:
            self.skipTest("root は権限で読めなくならない")
        self.make("docs/ok/a.md", "docs/locked/b.md", "docs/locked/deep/c.md")
        self.locked = self.root / "docs" / "locked"
        self.locked.chmod(0o000)
        self.addCleanup(self.locked.chmod, 0o755)

    def reasons(self, result):
        return [(p.path, p.reason) for p in result.problems]

    def test_the_root_directory_reports_the_unreadable_subdirectory(self):
        result = self.files(key="k", dirs=["."])
        self.assertEqual(result.files, ["docs/ok/a.md"])
        self.assertEqual(
            self.reasons(result), [("docs/locked", target_spec.PROBLEM_UNREADABLE)]
        )

    def test_directory_entry_reports_the_unreadable_subdirectory(self):
        result = self.files(key="k", dirs=["docs"])
        self.assertEqual(result.files, ["docs/ok/a.md"])
        self.assertEqual(
            self.reasons(result), [("docs/locked", target_spec.PROBLEM_UNREADABLE)]
        )

    def test_directory_entry_that_is_itself_unreadable(self):
        result = self.files(key="k", dirs=["docs/locked"])
        self.assertEqual(result.files, [])
        self.assertEqual(
            self.reasons(result), [("docs/locked", target_spec.PROBLEM_UNREADABLE)]
        )

    def test_pattern_entry_reports_it_once(self):
        result = self.files(key="k", dirs=["docs/*"])
        self.assertEqual(
            [r for r in self.reasons(result) if r[1] == target_spec.PROBLEM_UNREADABLE],
            [("docs/locked", target_spec.PROBLEM_UNREADABLE)],
        )

    def test_a_directory_that_can_be_listed_but_not_entered_is_reported(self):
        self.locked.chmod(0o444)
        for target in ({"dirs": ["."]}, {"dirs": ["docs/locked"]}, {"dirs": ["doc*"]}):
            with self.subTest(target=target):
                self.assertEqual(
                    self.reasons(self.files(key="k", **target)),
                    [("docs/locked", target_spec.PROBLEM_UNREADABLE)],
                )

    def test_what_is_named_below_the_directory_is_not_reported_as_missing(self):
        for mode in (0o444, 0o000):
            self.locked.chmod(mode)
            for target in (
                {"paths": ["docs/locked/b.md"]},
                {"dirs": ["docs/locked/deep"]},
            ):
                with self.subTest(mode=mode, target=target):
                    self.assertEqual(
                        self.reasons(self.files(key="k", **target)),
                        [("docs/locked", target_spec.PROBLEM_UNREADABLE)],
                    )

    def test_what_is_decided_without_reading_keeps_its_reason(self):
        self.make("vendor/v.md")
        (self.root / "vendor").chmod(0o000)
        self.addCleanup((self.root / "vendor").chmod, 0o755)
        self.locked.chmod(0o444)
        result = self.files(
            key="k",
            dirs=["docs/locked/deep", "docs/locked/none"],
            paths=["docs/locked/none.md", "docs/locked/b.txt", "vendor/v.md"],
            exclude=["deep"],
        )
        self.assertEqual(
            sorted(self.reasons(result)),
            [
                ("docs/locked/b.txt", target_spec.PROBLEM_MISSING),
                ("docs/locked/deep", target_spec.PROBLEM_EXCLUDED),
                ("docs/locked/none", target_spec.PROBLEM_MISSING),
                ("docs/locked/none.md", target_spec.PROBLEM_MISSING),
                ("vendor/v.md", target_spec.PROBLEM_FIXED_EXCLUDED),
            ],
        )

    def test_a_pattern_does_not_report_where_it_cannot_match(self):
        for mode in (0o444, 0o000):
            self.locked.chmod(mode)
            for pattern, reported in (
                ("docs/o*/", False),
                ("other/**/x/", False),
                ("docs/*", True),
                ("**/deep/", True),
                ("d*p", True),
            ):
                with self.subTest(mode=mode, pattern=pattern):
                    reasons = self.reasons(self.files(key="k", dirs=[pattern]))
                    self.assertEqual(
                        ("docs/locked", target_spec.PROBLEM_UNREADABLE) in reasons,
                        reported,
                    )
        # 一覧にある名前から、当たるものが無いと分かる
        self.locked.chmod(0o444)
        result = self.files(key="k", dirs=["docs/*/none/"])
        self.assertEqual(
            self.reasons(result), [("docs/*/none", target_spec.PROBLEM_NO_MATCH)]
        )

    def test_a_directory_that_hides_no_document_is_not_reported(self):
        self.locked.chmod(0o755)
        (self.locked / "b.md").rename(self.locked / "b.txt")
        (self.locked / "link.md").symlink_to(self.root / "docs" / "ok" / "a.md")
        (self.locked / "vendor").mkdir()
        self.locked.chmod(0o444)
        result = self.files(key="k", dirs=["."], exclude=["deep"])
        self.assertEqual(result.files, ["docs/ok/a.md"])
        self.assertEqual(result.problems, [])

    def test_readable_tree_has_no_unreadable_problem(self):
        self.locked.chmod(0o755)
        result = self.files(key="k", dirs=["."])
        self.assertEqual(result.problems, [])
        self.assertEqual(
            result.files, ["docs/locked/b.md", "docs/locked/deep/c.md", "docs/ok/a.md"]
        )


class SymlinkTest(TreeTestCase):
    """REQ-002 §6.1.4: 設定 `symlinks` が `skip`（既定）なら対象にせず、`follow` ならたどる。"""

    def setUp(self):
        super().setUp()
        self.make("real/a.md", "real/sub/b.md")
        outside = Path(tempfile.mkdtemp(dir=TEMP_BASE, prefix="target_spec_outside_"))
        self.addCleanup(shutil.rmtree, outside, ignore_errors=True)
        (outside / "ext.md").write_text("# e\n", encoding="utf-8")
        self.outside = outside

    def follow(self):
        config = self.root / ".doc-link" / "config.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('{"symlinks": "follow"}', encoding="utf-8")

    def link_directory(self, name="link", target=None):
        (self.root / name).symlink_to(
            target or self.root / "real", target_is_directory=True
        )

    def test_the_default_is_to_skip_links_found_while_walking_silently(self):
        self.link_directory()
        (self.root / "file_link.md").symlink_to(self.root / "real" / "a.md")
        result = self.files(key="k", dirs=["."])
        self.assertEqual(result.files, ["real/a.md", "real/sub/b.md"])
        self.assertEqual(result.problems, [])
        self.assertEqual(result.warnings, [])

    def test_a_directly_named_link_is_reported_when_links_are_skipped(self):
        (self.root / "file_link.md").symlink_to(self.root / "real" / "a.md")
        self.link_directory()
        result = self.files(key="k", paths=["file_link.md", "link/a.md", "real/a.md"])
        self.assertEqual(result.files, ["real/a.md"])
        self.assertEqual(
            {p.path: p.reason for p in result.problems},
            {
                "file_link.md": target_spec.PROBLEM_SYMLINK_SKIPPED,
                "link/a.md": target_spec.PROBLEM_SYMLINK_SKIPPED,
            },
        )

    def test_a_directory_entry_that_is_a_link_is_reported_when_links_are_skipped(self):
        self.link_directory()
        result = self.files(key="k", dirs=["link"])
        self.assertEqual(result.files, [])
        self.assertEqual(
            [p.to_dict() for p in result.problems],
            [{"path": "link", "reason": "symlink_skipped"}],
        )

    def test_pattern_entries_do_not_follow_links_either(self):
        self.link_directory()
        self.assertEqual(
            self.files(key="k", dirs=["li*"]).problems[0].reason,
            target_spec.PROBLEM_NO_MATCH,
        )

    def test_a_pattern_entry_the_user_excluded_is_reported_as_excluded_not_no_match(
        self,
    ):
        # 実在しないディレクトリでも、利用者が除外したものは、指定の失敗（no_match）にしない
        (self.root / "docs" / "design").mkdir(parents=True)
        (self.root / "docs" / "design" / "d.md").write_text("# D\n")
        result = self.files(
            key="k", dirs=["docs/**/design", "docs/**/plan"], exclude=["plan"]
        )
        self.assertEqual(result.files, ["docs/design/d.md"])
        self.assertEqual(
            [p.to_dict() for p in result.problems],
            [{"path": "docs/**/plan", "reason": "excluded"}],
        )

    def test_a_pattern_entry_that_is_not_excluded_still_reports_no_match(self):
        result = self.files(key="k", dirs=["docs/**/plan"])
        self.assertEqual(
            [p.to_dict() for p in result.problems],
            [{"path": "docs/**/plan", "reason": "no_match"}],
        )

    def test_symlinked_directory_is_followed_and_same_entity_counted_once(self):
        self.follow()
        self.link_directory()
        result = self.files(key="k", dirs=["."])
        self.assertEqual(result.files, ["link/a.md", "link/sub/b.md"])

    def test_symlink_pointing_outside_root_is_kept_with_in_project_path(self):
        self.follow()
        self.link_directory("ext_link", self.outside)
        (self.root / "file_link.md").symlink_to(self.outside / "ext.md")
        self.assertEqual(
            self.files(key="k", dirs=["ext_link"]).files, ["ext_link/ext.md"]
        )
        self.assertEqual(
            self.files(key="k", paths=["file_link.md"]).files, ["file_link.md"]
        )
        both = self.files(key="k", paths=["file_link.md"], dirs=["ext_link"])
        self.assertEqual(both.files, ["ext_link/ext.md"])

    def test_symlink_cycle_terminates(self):
        self.follow()
        (self.root / "real" / "loop").symlink_to(
            self.root / "real", target_is_directory=True
        )
        result = self.files(key="k", dirs=["."])
        self.assertEqual(result.files, ["real/a.md", "real/sub/b.md"])

    def test_exclusion_applies_to_the_link_path_when_following(self):
        self.follow()
        self.link_directory()
        result = self.files(key="k", dirs=["."], exclude=["link"])
        self.assertEqual(result.files, ["real/a.md", "real/sub/b.md"])

    def test_exclusion_applies_to_the_real_path_inside_the_project_when_following(
        self,
    ):
        self.follow()
        self.link_directory()
        (self.root / "file_link.md").symlink_to(self.root / "real" / "a.md")
        result = self.files(key="k", dirs=["."], exclude=["real"])
        self.assertEqual(result.files, [])
        direct = self.files(key="k", paths=["file_link.md"], exclude=["real"])
        self.assertEqual(direct.files, [])
        self.assertEqual(
            [p.to_dict() for p in direct.problems],
            [{"path": "file_link.md", "reason": "excluded"}],
        )

    def test_a_link_into_a_fixed_excluded_directory_is_not_reached_by_following(self):
        self.follow()
        self.make("vendor/v.md")
        (self.root / "via.md").symlink_to(self.root / "vendor" / "v.md")
        self.link_directory("vlink", self.root / "vendor")
        result = self.files(key="k", dirs=["."])
        self.assertEqual(result.files, ["real/a.md", "real/sub/b.md"])

    def test_a_directly_named_link_into_a_fixed_excluded_directory(self):
        self.follow()
        self.make("vendor/v.md")
        (self.root / "via.md").symlink_to(self.root / "vendor" / "v.md")
        self.link_directory("vlink", self.root / "vendor")
        result = self.files(key="k", paths=["via.md"], dirs=["vlink"])
        self.assertEqual(result.files, [])
        self.assertEqual(
            sorted((p.path, p.reason) for p in result.problems),
            [
                ("via.md", target_spec.PROBLEM_FIXED_EXCLUDED),
                ("vlink", target_spec.PROBLEM_FIXED_EXCLUDED),
            ],
        )

    def test_an_excluded_directory_is_not_entered_through_a_link_above_it(self):
        if os.geteuid() == 0:
            self.skipTest("root は権限で読めなくならない")
        self.follow()
        self.link_directory()
        locked = self.root / "real" / "sub"
        self.addCleanup(locked.chmod, 0o755)
        for mode in (0o444, 0o000):
            locked.chmod(mode)
            with self.subTest(mode=mode):
                result = self.files(key="k", dirs=["."], exclude=["real/sub"])
                self.assertEqual(result.files, ["link/a.md"])
                self.assertEqual(result.problems, [])

    def test_an_invalid_setting_stops_before_any_target_is_decided(self):
        config = self.root / ".doc-link" / "config.json"
        config.parent.mkdir(parents=True)
        config.write_text('{"symlinks": "maybe"}', encoding="utf-8")
        with self.assertRaises(TargetSpecError) as caught:
            self.parse(key="k", dirs=["."])
        self.assertIn("symlinks", "".join(caught.exception.errors))

    def test_broken_symlink_is_reported_missing(self):
        (self.root / "broken.md").symlink_to(self.root / "nowhere.md")
        result = self.files(key="k", paths=["broken.md"])
        self.assertEqual(result.files, [])
        self.assertEqual(result.problems[0].reason, target_spec.PROBLEM_MISSING)


class WalkTest(TreeTestCase):
    """公開の走査 `walk` の、外の実体へ入るかの指定と、読めなかったディレクトリの原因。"""

    def walk(self, **rules):
        return target_spec.walk(
            target_spec.Tree(str(self.root)), target_spec.PathRules(**rules)
        )

    def link_outside(self):
        outside = Path(tempfile.mkdtemp(dir=TEMP_BASE, prefix="target_spec_outside_"))
        self.addCleanup(shutil.rmtree, outside, ignore_errors=True)
        (outside / "ext.md").write_text("# e\n", encoding="utf-8")
        self.make("docs/a.md")
        (self.root / "in_link").symlink_to(self.root / "docs")
        (self.root / "out_link").symlink_to(outside)
        (self.root / "out_file.md").symlink_to(outside / "ext.md")

    def test_outside_entities_are_entered_by_default(self):
        self.link_outside()
        walked = self.walk(follow_symlinks=True)
        self.assertEqual(walked.dirs, ["docs", "in_link", "out_link"])
        self.assertEqual(
            walked.files,
            ["docs/a.md", "in_link/a.md", "out_file.md", "out_link/ext.md"],
        )

    def test_outside_entities_are_neither_listed_nor_entered_when_told_so(self):
        self.link_outside()
        walked = self.walk(follow_symlinks=True, enter_outside=False)
        self.assertEqual(walked.dirs, ["docs", "in_link"])
        self.assertEqual(walked.files, ["docs/a.md", "in_link/a.md"])

    def test_an_unreadable_directory_is_given_with_its_cause(self):
        if os.geteuid() == 0:
            self.skipTest("root は権限で読めなくならない")
        self.make("docs/a.md", "locked/b.md")
        locked = self.root / "locked"
        locked.chmod(0o000)
        self.addCleanup(locked.chmod, 0o755)
        walked = self.walk()
        self.assertEqual(walked.files, ["docs/a.md"])
        self.assertEqual([entry.path for entry in walked.unreadable], ["locked"])
        self.assertIsInstance(walked.unreadable[0].cause, PermissionError)

    def test_what_cannot_be_examined_is_given(self):
        if os.geteuid() == 0:
            self.skipTest("root は権限で読めなくならない")
        self.link_outside()
        self.make("locked/b.md")
        outside = (self.root / "out_link").resolve()
        for directory in (self.root / "locked", outside):
            directory.chmod(0o444)
            self.addCleanup(directory.chmod, 0o755)
        walked = self.walk(follow_symlinks=True)
        self.assertEqual(walked.files, ["docs/a.md", "in_link/a.md"])
        self.assertEqual(
            [entry.path for entry in walked.unreadable],
            ["locked", "out_file.md", "out_link"],
        )


class PatternEntryTest(TreeTestCase):
    """パターンの指定も、名指しと同じ規則で判断する。"""

    def reasons(self, **spec):
        return [
            (problem.path, problem.reason)
            for problem in self.files(key="k", **spec).problems
        ]

    def test_an_exclusion_is_not_compared_with_the_wildcards_of_the_entry(self):
        self.make("docs/design/a.md", "docs/x/design/b.md", "docs/x/y/design/c.md")
        for entry, exclude, expected in (
            (
                "docs/**/design",
                "docs/*/design",
                ["docs/design/a.md", "docs/x/y/design/c.md"],
            ),
            ("docs/**/design", "docs/?", ["docs/design/a.md"]),
            ("docs/**/design", "??", None),
            ("docs/*", "docs/?", ["docs/design/a.md"]),
            ("d*", "d?", None),
            # `/` を含まない指定は、どの階層の名前とも照合する。`/` を含む除外は、ルートから照合する
            ("x*", "x*/**", ["docs/x/design/b.md", "docs/x/y/design/c.md"]),
            # ワイルドカードの無い除外は、ファイル名と照合しない
            ("**/a.md", "a.md", ["docs/design/a.md"]),
        ):
            with self.subTest(entry=entry, exclude=exclude):
                result = self.files(key="k", dirs=[entry], exclude=[exclude])
                if expected is None:
                    expected = self.files(key="k", dirs=[entry]).files
                    self.assertEqual(len(expected), 3)
                self.assertEqual(result.files, expected)
                self.assertEqual(result.problems, [])

    def test_what_the_user_excluded_is_not_reported_as_no_match(self):
        self.make("docs/a.md", "docs/old/b.md")
        for entry, exclude in (
            ("doc*", "docs"),
            ("docs/o*", "docs/old"),
            ("docs/o*", "old"),
            ("docs/a*", "docs/a.md"),
            ("docs/o*", "docs"),
            ("docs/*/plan", "docs/*/plan"),
            # `**` が何階層でも、除外に当たる
            ("docs/**/plan", "docs/*"),
            ("docs/**/plan", "**/plan"),
        ):
            with self.subTest(entry=entry, exclude=exclude):
                self.assertEqual(
                    self.reasons(dirs=[entry], exclude=[exclude]),
                    [(entry, target_spec.PROBLEM_EXCLUDED)],
                )
        self.assertEqual(self.reasons(dirs=["docs/*"], exclude=["old"]), [])

    def test_the_reason_does_not_depend_on_the_spelling(self):
        self.make("docs/old/b.md")
        if not (self.root / "Docs").exists():
            self.skipTest("大文字小文字を区別する環境")
        self.assertEqual(
            self.reasons(dirs=["Docs/o*"], exclude=["Docs"]),
            [("docs/o*", target_spec.PROBLEM_EXCLUDED)],
        )

    def test_a_directory_without_documents_is_a_match_but_the_root_is_not(self):
        self.assertEqual(
            self.reasons(dirs=["*"]), [("*", target_spec.PROBLEM_NO_MATCH)]
        )
        (self.root / "docs").mkdir()
        self.assertEqual(self.reasons(dirs=["docs/**"]), [])

    def test_the_named_part_is_judged_as_a_named_directory(self):
        self.make("vendor/v.md", "docs/build/b.md", "docs/a.md")
        (self.root / "link").symlink_to(self.root / "docs")
        for entry, reason in (
            ("vendor/*", target_spec.PROBLEM_FIXED_EXCLUDED),
            ("docs/build/**", target_spec.PROBLEM_FIXED_EXCLUDED),
            ("link/*", target_spec.PROBLEM_SYMLINK_SKIPPED),
            ("dist/*", target_spec.PROBLEM_NO_MATCH),
            ("docs/a.md/*", target_spec.PROBLEM_NO_MATCH),
        ):
            with self.subTest(entry=entry):
                self.assertEqual(self.reasons(dirs=[entry]), [(entry, reason)])

    def test_the_fixed_exclusion_is_told_before_the_exclusion_by_the_user(self):
        self.make("vendor/v.md", "docs/a.md", "docs/x/build/b.md")
        (self.root / "link").symlink_to(self.root / "docs")
        for named, entry, reason in (
            ("vendor", "vendor/*", target_spec.PROBLEM_FIXED_EXCLUDED),
            ("link", "link/*", target_spec.PROBLEM_SYMLINK_SKIPPED),
            ("docs/x/build", "docs/*/build", target_spec.PROBLEM_FIXED_EXCLUDED),
        ):
            exclude = [named.rsplit("/", 1)[-1]]
            for written in (named, entry):
                with self.subTest(written=written):
                    self.assertEqual(
                        self.reasons(dirs=[written], exclude=exclude),
                        [(written, reason)],
                    )

    def test_a_fixed_name_written_below_a_wildcard_is_reported_when_it_exists(self):
        self.make("docs/a.txt", "docs/x/build/b.md")
        for entry, reason in (
            ("docs/**/build", target_spec.PROBLEM_FIXED_EXCLUDED),
            ("docs/*/build/*", target_spec.PROBLEM_FIXED_EXCLUDED),
            ("docs/**/vendor", target_spec.PROBLEM_NO_MATCH),
            ("*/build", target_spec.PROBLEM_NO_MATCH),
            # ワイルドカードが当たっただけのものは、走査で見つけたものと同じに扱う
            ("docs/x/b*", target_spec.PROBLEM_NO_MATCH),
        ):
            with self.subTest(entry=entry):
                self.assertEqual(self.reasons(dirs=[entry]), [(entry, reason)])

    def test_no_match_is_not_told_when_something_could_not_be_read(self):
        if os.geteuid() == 0:
            self.skipTest("root は権限で読めなくならない")
        self.make("docs/locked/deep/c.md")
        locked = self.root / "docs" / "locked"
        locked.chmod(0o000)
        self.addCleanup(locked.chmod, 0o755)
        self.assertEqual(
            self.reasons(dirs=["**/deep/"]),
            [("docs/locked", target_spec.PROBLEM_UNREADABLE)],
        )


class WayBackFromOutsideTest(TreeTestCase):
    """外を指すリンクの下から、リンクでない階層を通って、プロジェクトの中へ戻る場所の除外。"""

    def test_the_exclusion_is_applied_to_the_entity(self):
        self.make("docs/a.md", "other/old/x.md", "other/new/y.md")
        (self.root / "docs" / "up").symlink_to(self.root.parent)
        back = f"docs/up/{self.root.name}/other"
        rules = target_spec.PathRules(("other/old",), follow_symlinks=True)
        tree = target_spec.Tree(str(self.root))
        for path, reason in (
            (f"{back}/old/x.md", target_spec.PROBLEM_EXCLUDED),
            (f"{back}/new/y.md", None),
        ):
            with self.subTest(path=path):
                judged = target_spec.locate(
                    tree, rules, path.split("/"), target_spec.KIND_FILE
                )
                self.assertEqual(judged.reason, reason)
        start = target_spec.locate(
            tree, rules, back.split("/"), target_spec.KIND_DIR
        ).place
        self.assertEqual(
            target_spec.walk(tree, rules, start).files, [f"{back}/new/y.md"]
        )


class LocateAgreesWithWalkTest(TreeTestCase):
    """名指しと走査が、同じ場所を同じに判断する。規則を 2 か所に持つと、片方だけを直したときに食い違う。"""

    def setUp(self):
        super().setUp()
        self.make(
            "docs/a.md",
            "docs/b.txt",
            "docs/old/c.md",
            "docs/vendor/d.md",
            "vendor/e.md",
            "locked/f.md",
            "closed/g.md",
        )
        outside = Path(tempfile.mkdtemp(dir=TEMP_BASE, prefix="target_spec_outside_"))
        self.addCleanup(shutil.rmtree, outside, ignore_errors=True)
        (outside / "h.md").write_text("# h\n", encoding="utf-8")
        for name, target in {
            "to_docs": self.root / "docs",
            "to_old": self.root / "docs" / "old",
            "to_vendor": self.root / "vendor",
            "to_file.md": self.root / "docs" / "old" / "c.md",
            "to_vendor_file.md": self.root / "vendor" / "e.md",
            "to_locked_file.md": self.root / "locked" / "f.md",
            "to_outside": outside,
            "to_nothing.md": self.root / "none.md",
        }.items():
            (self.root / name).symlink_to(target)

    def every_path(self):
        found = []
        for directory, names, files in os.walk(self.root, followlinks=True):
            relative = os.path.relpath(directory, self.root)
            found.extend(
                (os.path.normpath(os.path.join(relative, name)), kind)
                for group, kind in (
                    (names, target_spec.KIND_DIR),
                    (files, target_spec.KIND_FILE),
                )
                for name in group
            )
        return found

    def test_every_path(self):
        if os.geteuid() == 0:
            self.skipTest("root は権限で読めなくならない")
        every_path = self.every_path()
        for name, mode in (("locked", 0o444), ("closed", 0o000)):
            (self.root / name).chmod(mode)
            self.addCleanup((self.root / name).chmod, 0o755)
        for exclude in ((), ("old",), ("docs/old",), ("to_docs/old", "*_file.md")):
            for follow in (False, True):
                for enter_outside in (False, True):
                    rules = target_spec.PathRules(exclude, follow, enter_outside)
                    tree = target_spec.Tree(str(self.root))
                    walked = target_spec.walk(tree, rules)
                    accepted = {
                        target_spec.KIND_DIR: set(walked.dirs),
                        target_spec.KIND_FILE: set(walked.files),
                    }
                    unreadable = {entry.path for entry in walked.unreadable}
                    for path, kind in every_path:
                        judged = target_spec.locate(tree, rules, path.split("/"), kind)
                        with self.subTest(rules=rules, path=path, reason=judged.reason):
                            self.assertEqual(
                                judged.reason is None, path in accepted[kind]
                            )
                            if judged.obstacle is not None:
                                self.assertIn(judged.obstacle.path, unreadable)


class ActualNameTest(TreeTestCase):
    """実体は、リンクや指定に書かれた名前でなく、ディスク上の実際の名前で判定する。"""

    def setUp(self):
        super().setUp()
        self.make("docs/a.md", "vendor/v.md")
        if not (self.root / "DOCS").exists():
            self.skipTest("大文字小文字を区別する環境では、別の名前は別の実体である")
        config = self.root / ".doc-link" / "config.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('{"symlinks": "follow"}', encoding="utf-8")

    def link(self, name, target):
        (self.root / name).symlink_to(target)

    def test_a_link_into_a_fixed_excluded_directory(self):
        self.link("by_dir", self.root / "Vendor")
        self.link("by_file.md", self.root / "VENDOR" / "V.md")
        self.assertEqual(self.files(key="k", dirs=["."]).files, ["docs/a.md"])

    def test_a_link_into_a_directory_the_user_excluded(self):
        self.make("old/b.md")
        self.link("by_dir", self.root / "Old")
        result = self.files(key="k", dirs=["."], exclude=["old"])
        self.assertEqual(result.files, ["docs/a.md"])

    def test_a_link_whose_target_spells_the_root_differently(self):
        self.link("by_dir", str(self.root).swapcase() + "/vendor")
        self.assertEqual(self.files(key="k", dirs=["."]).files, ["docs/a.md"])

    def test_the_same_entity_is_counted_once(self):
        self.link("by_dir", self.root / "Docs")
        self.link("by_file.md", self.root / "docs" / "A.md")
        self.assertEqual(self.files(key="k", dirs=["."]).files, ["by_dir/a.md"])

    def test_a_cycle_is_cut_at_the_first_return(self):
        self.link("docs/loop", self.root / "Docs")
        walked = target_spec.walk(
            target_spec.Tree(str(self.root)),
            target_spec.PathRules(follow_symlinks=True),
        )
        self.assertEqual(walked.files, ["docs/a.md"])

    def test_the_actual_name_is_kept_among_paths_that_differ_only_in_case(self):
        for target in (
            {"dirs": ["Docs"]},
            {"paths": ["DOCS/A.md"]},
            {"dirs": ["docs"], "paths": ["Docs/a.md", "DOCS/A.md"]},
        ):
            with self.subTest(target=target):
                result = self.files(key="k", **target)
                self.assertEqual(result.files, ["docs/a.md"])
                self.assertEqual(result.problems, [])
                self.assertTrue(result.warnings)

    def test_an_exclusion_spelled_differently_still_excludes(self):
        self.make("docs/old/b.md", "docs/old/sub/c.md")
        for target, exclude in (
            ({"dirs": ["Docs"]}, "Docs/old"),
            ({"dirs": ["Docs"]}, "Docs/o*"),
            ({"dirs": ["Docs"]}, "D*s/old"),
            ({"dirs": ["Docs"]}, "**/Docs/old"),
            ({"dirs": ["docs"]}, "Docs/OLD"),
            ({"dirs": ["docs"]}, "Docs/o*"),
            ({"dirs": ["doc*"]}, "Docs/old"),
            ({"paths": ["docs/a.md"], "dirs": ["docs/Old/sub"]}, "Old"),
            ({"paths": ["docs/a.md", "Docs/Old/b.md"]}, "Docs/Old/b.md"),
            ({"paths": ["docs/a.md", "docs/Old/b.md"]}, "Old"),
        ):
            with self.subTest(target=target, exclude=exclude):
                result = self.files(key="k", **target, exclude=[exclude])
                self.assertEqual(result.files, ["docs/a.md"])

    def test_an_exclusion_of_the_whole_entry_is_reported(self):
        result = self.files(key="k", dirs=["Docs"], exclude=["Docs"])
        self.assertEqual(result.files, [])
        self.assertEqual(
            [(p.path, p.reason) for p in result.problems],
            [("docs", target_spec.PROBLEM_EXCLUDED)],
        )

    def test_a_path_with_a_wildcard_character_is_still_a_path(self):
        self.make("docs/[id].md")
        for target in (
            {"paths": ["Docs/[ID].md"]},
            {"paths": ["Docs/[id].md"], "dirs": ["docs/none*", "docs"]},
        ):
            with self.subTest(target=target):
                result = self.files(key="k", **target, exclude=["a.m*"])
                self.assertEqual(result.files, ["docs/[id].md"])
                self.assertTrue(result.warnings)

    def test_a_pattern_is_spelled_down_to_the_first_wildcard(self):
        self.make("docs/old/b.md")
        result = self.files(key="k", dirs=["Docs/o*"])
        self.assertEqual(result.files, ["docs/old/b.md"])
        self.assertEqual(result.problems, [])
        self.assertTrue(result.warnings)

    def test_the_reason_does_not_depend_on_the_spelling(self):
        (self.root / "docs" / "a.txt").write_text("t", encoding="utf-8")
        for name in ("a.txt", "none.md", "a.md"):
            for excluded in ("docs", "docs/a*"):
                with self.subTest(name=name, excluded=excluded):
                    correct = self.files(
                        key="k", paths=[f"docs/{name}"], exclude=[excluded]
                    )
                    other = self.files(
                        key="k",
                        paths=[f"Docs/{name}"],
                        exclude=[excluded.replace("docs", "Docs")],
                    )
                    self.assertEqual(other.files, correct.files)
                    self.assertEqual(other.problems, correct.problems)
        vendor = self.files(key="k", paths=["Vendor/v.md"], exclude=["Vendor"])
        self.assertEqual(
            [(p.path, p.reason) for p in vendor.problems],
            [("vendor/v.md", target_spec.PROBLEM_FIXED_EXCLUDED)],
        )

    def test_what_is_reported_excluded_is_not_a_target_by_another_entry(self):
        self.make("docs/old/b.md", "docs/x/old/c.md")
        result = self.files(
            key="k", paths=["docs/Old/b.md"], dirs=["docs"], exclude=["Old"]
        )
        self.assertEqual(result.files, ["docs/a.md", "docs/x/old/c.md"])
        self.assertEqual(
            [(p.path, p.reason) for p in result.problems],
            [("docs/old/b.md", target_spec.PROBLEM_EXCLUDED)],
        )

    def test_a_link_keeps_its_own_name(self):
        self.link("Alias", self.root / "docs")
        self.assertEqual(self.files(key="k", dirs=["alias"]).files, ["Alias/a.md"])

    def test_scopes_that_spell_the_same_directory_differently(self):
        scopes = tuple(self.parse(key=key, dirs=[key]) for key in ("Docs", "docs"))
        result = target_spec.expand(target_spec.TargetSpec(scopes=scopes), self.root)
        self.assertEqual(result.files, ["docs/a.md"])
        self.assertEqual(len(result.warnings), 1)

    def test_an_absolute_path_that_spells_the_root_differently(self):
        other = str(self.root).swapcase()
        self.assertEqual(
            target_spec.normalize_path(str(self.root), other + "/docs/a.md"),
            "docs/a.md",
        )
        with self.assertRaises(TargetSpecError):
            target_spec.normalize_path(str(self.root), os.path.dirname(other))

    def test_an_excluded_directory_is_not_entered_by_another_spelling(self):
        self.make("docs/old/b.md")
        locked = self.root / "docs" / "old"
        locked.chmod(0o000)
        self.addCleanup(locked.chmod, 0o755)
        result = self.files(key="k", dirs=["Docs"], exclude=["docs/old"])
        self.assertEqual(result.files, ["docs/a.md"])
        self.assertEqual(result.problems, [])

    def test_a_directly_named_exclusion_is_reported(self):
        self.make("old/b.md")
        result = self.files(
            key="k",
            dirs=["Vendor", "Old"],
            paths=["VENDOR/v.md", "Old/b.md"],
            exclude=["old"],
        )
        self.assertEqual(result.files, [])
        self.assertEqual(
            sorted((p.path, p.reason) for p in result.problems),
            [
                ("old", target_spec.PROBLEM_EXCLUDED),
                ("old/b.md", target_spec.PROBLEM_EXCLUDED),
                ("vendor", target_spec.PROBLEM_FIXED_EXCLUDED),
                ("vendor/v.md", target_spec.PROBLEM_FIXED_EXCLUDED),
            ],
        )


class ExcludePriorityTest(TreeTestCase):
    """除外は、直接指定にもディレクトリ指定にも優先する。除外したディレクトリへは入らない。"""

    def setUp(self):
        super().setUp()
        self.make("docs/a.md", "docs/old/b.md", "docs/old/deep/c.md", "top.md")

    def test_an_excluded_directory_is_not_entered(self):
        from unittest import mock

        entered = []
        real_listdir = os.listdir

        def spy(path):
            entered.append(os.path.basename(str(path)))
            return real_listdir(path)

        with mock.patch.object(target_spec.os, "listdir", spy):
            result = self.files(key="k", dirs=["docs"], exclude=["old"])
        self.assertEqual(result.files, ["docs/a.md"])
        self.assertNotIn("old", entered)
        self.assertNotIn("deep", entered)

    def test_a_pattern_entry_does_not_enter_excluded_directories(self):
        from unittest import mock

        entered = []
        real_listdir = os.listdir

        def spy(path):
            entered.append(os.path.basename(str(path)))
            return real_listdir(path)

        with mock.patch.object(target_spec.os, "listdir", spy):
            result = self.files(key="k", dirs=["do*"], exclude=["docs/old"])
        self.assertEqual(result.files, ["docs/a.md"])
        self.assertNotIn("old", entered)

    def test_a_directory_entry_that_is_itself_excluded_is_reported(self):
        result = self.files(key="k", dirs=["docs/old"], exclude=["docs/old"])
        self.assertEqual(result.files, [])
        self.assertEqual(
            [p.to_dict() for p in result.problems],
            [{"path": "docs/old", "reason": "excluded"}],
        )

    def test_exclusion_wins_over_a_direct_path_and_a_directory_that_both_name_it(self):
        result = self.files(
            key="k", paths=["docs/old/b.md"], dirs=["docs"], exclude=["docs/old"]
        )
        self.assertEqual(result.files, ["docs/a.md"])
        self.assertEqual(
            [p.to_dict() for p in result.problems],
            [{"path": "docs/old/b.md", "reason": "excluded"}],
        )


class WarningTest(TreeTestCase):
    def test_case_only_differing_paths_warn(self):
        self.make("lower/a.md")
        spec = target_spec.TargetSpec(
            key="k",
            paths=("lower/a.md", "Lower/A.md"),
        )
        result = target_spec.expand(spec, self.root)
        self.assertTrue(any("大文字小文字" in warning for warning in result.warnings))

    def test_paths_in_different_scopes_that_differ_only_in_case_warn(self):
        self.make("docs/a.md", "docs/b.md")
        scopes = (
            self.parse(key="x", paths=["docs/a.md"]),
            self.parse(key="y", paths=["docs/b.md"]),
        )
        from unittest import mock

        with (
            mock.patch.object(
                target_spec, "dedupe_by_entity", lambda _root, files: files
            ),
            mock.patch.object(
                target_spec,
                "expand",
                side_effect=[
                    target_spec.Expansion(files=["docs/A.md"]),
                    target_spec.Expansion(files=["docs/a.md"]),
                ],
            ),
        ):
            merged = target_spec._expand_scopes(scopes, str(self.root))
        self.assertEqual(len(merged.warnings), 1)
        self.assertIn("docs/A.md, docs/a.md", merged.warnings[0])


class PathMembershipTest(TreeTestCase):
    """パスが指定の範囲にあるか。シンボリックリンクの無い文書では、`expand` の一覧に入るかと一致する。"""

    def contains(self, path, follow_symlinks=False, **spec):
        spec = target_spec.TargetSpec(
            key="k",
            follow_symlinks=follow_symlinks,
            **{name: tuple(value) for name, value in spec.items()},
        )
        return target_spec.PathMembership(self.root, spec).contains(path)

    def assertMembers(self, spec, inside=(), outside=()):
        for expected, paths in ((True, inside), (False, outside)):
            for path in paths:
                with self.subTest(spec=spec, path=path):
                    self.assertEqual(self.contains(path, **spec), expected)

    def test_paths_match_exactly(self):
        self.assertMembers(
            {"paths": ["docs/a.md"]},
            ["docs/a.md"],
            ["a.md", "docs/b.md", "x/docs/a.md", "docs/a.md/b.md"],
        )
        # `paths` のワイルドカードの文字は、名前の一部である
        self.assertMembers({"paths": ["docs/[a].md"]}, ["docs/[a].md"], ["docs/a.md"])

    def test_dirs_match_below_the_path_from_the_root(self):
        self.assertMembers(
            {"dirs": ["docs"]},
            ["docs/a.md", "docs/deep/b.md"],
            ["a/docs/a.md", "docs2/a.md", "docs.md"],
        )
        self.assertMembers(
            {"dirs": ["docs/deep"]}, ["docs/deep/b.md"], ["docs/a.md", "deep/b.md"]
        )

    def test_the_root_matches_every_document(self):
        self.assertMembers({"dirs": ["."]}, ["a.md", "docs/deep/b.md"], ["a.txt"])

    def test_wildcards(self):
        self.assertMembers(
            {"dirs": ["docs/*/design"]},
            ["docs/x/design/a.md"],
            ["docs/design/a.md", "docs/x/y/design/a.md"],
        )
        self.assertMembers(
            {"dirs": ["draft*"]}, ["a/draft1/b.md", "a/draft.md"], ["a/b.md"]
        )

    def test_double_star(self):
        self.assertMembers(
            {"dirs": ["docs/**/design"]},
            ["docs/design/a.md", "docs/x/y/design/a.md"],
            ["design/a.md", "docs/x/a.md"],
        )

    def test_exclude(self):
        self.assertMembers(
            {"paths": ["docs/old/p.md"], "dirs": ["docs"], "exclude": ["old"]},
            ["docs/a.md", "docs/old.md"],
            ["docs/old/b.md", "docs/x/old/c.md", "docs/old/p.md"],
        )
        self.assertMembers(
            {"dirs": ["docs"], "exclude": ["docs/old", "docs/**/dr*"]},
            ["docs/a.md", "docs/x/old/c.md"],
            ["docs/old/b.md", "docs/x/draft.md", "docs/dr/a.md"],
        )

    def test_the_fixed_exclusion(self):
        self.assertMembers(
            {"paths": ["vendor/p.md"], "dirs": [".", "docs/build", "docs/b*"]},
            ["a.md", "docs/build.md"],
            ["vendor/p.md", "docs/build/a.md", "docs/build/x/a.md"],
        )

    def test_what_is_not_markdown(self):
        self.assertMembers(
            {"paths": ["a.txt"], "dirs": ["docs"]}, ["docs/A.MD"], ["a.txt", "docs/b"]
        )

    def test_a_document_that_does_not_exist_is_judged_by_its_path(self):
        self.assertFalse((self.root / "docs").exists())
        self.assertTrue(self.contains("docs/a.md", dirs=["docs"]))

    def test_a_link_is_judged_by_its_own_path(self):
        self.make("real/a.md", "vendor/v.md")
        (self.root / "docs").mkdir()
        (self.root / "docs" / "link.md").symlink_to(self.root / "real" / "a.md")
        (self.root / "docs" / "dir").symlink_to(self.root / "real")
        (self.root / "docs" / "fixed").symlink_to(self.root / "vendor")
        for follow in (False, True):
            for path in ("docs/link.md", "docs/dir/a.md", "docs/fixed/v.md"):
                with self.subTest(follow=follow, path=path):
                    # 実体のパスに当たる除外は、適用しない
                    self.assertTrue(
                        self.contains(path, follow, dirs=["docs"], exclude=["real"])
                    )
                    self.assertFalse(self.contains(path, follow, dirs=["real"]))
            self.assertFalse(
                self.contains("docs/dir/a.md", follow, dirs=["docs"], exclude=["dir"])
            )

    def test_a_merged_spec_is_not_accepted(self):
        scope = target_spec.TargetSpec(key="k", dirs=("docs",))
        with self.assertRaises(ValueError):
            target_spec.PathMembership(
                self.root, target_spec.TargetSpec(scopes=(scope,))
            )

    def test_every_document_agrees_with_the_expansion(self):
        self.make(
            "top.md",
            "docs/a.md",
            "docs/Up.MD",
            "docs/note.txt",
            "docs/[id].md",
            "docs/design/b.md",
            "docs/x/design/c.md",
            "docs/x/y/design/d.md",
            "docs/old/e.md",
            "docs/x/old/f.md",
            "docs/build/g.md",
            "docs/build.md",
            "a/docs/h.md",
            "a/docs/old/i.md",
            "design/j.md",
            "vendor/k.md",
            unicodedata.normalize("NFD", "docs/がぎ/l.md"),
        )
        documents = target_spec.walk(
            target_spec.Tree(str(self.root)), target_spec.PathRules()
        ).files
        documents += ["docs/build/g.md", "vendor/k.md", "docs/note.txt"]
        targets = (
            {"dirs": ["."]},
            {"dirs": ["docs"]},
            {"dirs": ["docs/x", "a"]},
            {"dirs": ["docs/がぎ"]},
            {"dirs": ["docs/build", "vendor"]},
            {"dirs": ["*"]},
            {"dirs": ["**"]},
            {"dirs": ["doc*"]},
            {"dirs": ["docs/*"]},
            {"dirs": ["docs/**"]},
            {"dirs": ["docs/**/design"]},
            {"dirs": ["**/design"]},
            {"dirs": ["docs/*/design"]},
            {"dirs": ["docs/**/build"]},
            {"dirs": ["*.md"]},
            {"dirs": ["docs/[au]*"]},
            {"dirs": ["none"]},
            {"dirs": ["docs/a.md"]},
            {"paths": ["docs/a.md", "docs/[id].md", "vendor/k.md", "docs/note.txt"]},
            {"paths": ["docs/old/e.md"], "dirs": ["design"]},
            # 実際の名前と大文字小文字だけが違う表記
            {"dirs": ["Docs"]},
            {"dirs": ["DOCS/X"]},
            {"dirs": ["Docs/**/design"]},
            {"dirs": ["docs/**/Design"]},
            {"paths": ["Docs/A.md", "TOP.md"]},
            {"paths": ["docs/Old/e.md"], "dirs": ["docs"]},
        )
        excludes = (
            (),
            ("old",),
            ("Old",),
            ("a.md",),
            ("docs/old",),
            ("Docs/old",),
            ("Docs/OLD",),
            ("docs/**/design",),
            ("**/old",),
            ("*.MD",),
            ("d*",),
            ("docs/*",),
            ("docs/x", "[a]"),
            ("docs/old/e.md",),
        )
        seen = set()
        for target in targets:
            for exclude in excludes:
                spec = target_spec.TargetSpec(
                    key="k",
                    exclude=exclude,
                    **{name: tuple(value) for name, value in target.items()},
                )
                membership = target_spec.PathMembership(self.root, spec)
                members = [path for path in documents if membership.contains(path)]
                with self.subTest(target=target, exclude=exclude):
                    self.assertEqual(
                        sorted(members), target_spec.expand(spec, self.root).files
                    )
                seen.update(members)
        # どの文書も、少なくとも 1 つの組み合わせで当たる（固定の除外と Markdown でないものを除く）
        self.assertEqual(seen, set(documents[:-3]))


class PersistenceTest(TreeTestCase):
    def setUp(self):
        super().setUp()
        self.make("docs/a.md", "docs/b/c.md", "docs/b/skip/d.md", "e.md")

    def test_saved_spec_re_expands_to_same_list(self):
        spec = self.parse(
            key="k",
            paths=["./e.md", "docs/../e.md"],
            dirs=["docs", "do*"],
            exclude=["skip"],
        )
        before = target_spec.expand(spec, self.root)
        saved = json.dumps(spec.to_dict(), ensure_ascii=False)
        restored = target_spec.TargetSpec.from_dict(json.loads(saved))
        self.assertEqual(restored, spec)
        self.assertEqual(target_spec.expand(restored, self.root), before)

    def test_same_spec_in_different_order_gives_same_saved_form(self):
        first = self.parse(key="k", paths=["e.md", "docs/a.md"], dirs=["x", "y"])
        second = self.parse(key="k", paths=["docs/a.md", "./e.md"], dirs=["y", "x"])
        self.assertEqual(first.to_dict(), second.to_dict())

    def test_paths_file_content_is_stored_in_paths(self):
        listing = self.root / "list.json"
        listing.write_text(json.dumps(["e.md", "docs/a.md"]), encoding="utf-8")
        spec = self.parse(key="k", paths_file=str(listing))
        listing.unlink()
        self.assertEqual(
            target_spec.expand(spec, self.root).files, ["docs/a.md", "e.md"]
        )

    def test_a_saved_all_mode_is_rejected_with_guidance(self):
        with self.assertRaises(TargetSpecError) as caught:
            target_spec.TargetSpec.from_dict({"mode": "all", "key": None})
        self.assertIn("--dirs .", "".join(caught.exception.errors))

    def test_the_symlink_policy_is_not_saved(self):
        spec = target_spec.TargetSpec(key="k", paths=("a.md",), follow_symlinks=True)
        self.assertNotIn("follow_symlinks", spec.to_dict())
        self.assertFalse(
            target_spec.TargetSpec.from_dict(spec.to_dict()).follow_symlinks
        )
        self.assertTrue(
            target_spec.TargetSpec.from_dict(spec.to_dict(), True).follow_symlinks
        )

    def test_from_dict_rejects_unknown_mode(self):
        with self.assertRaises(TargetSpecError):
            target_spec.TargetSpec.from_dict({"mode": "weird"})


class TargetFileTest(TreeTestCase):
    """D-063: script が書いた対象指定ファイルを `--target-file` で受け取る。"""

    def setUp(self):
        super().setUp()
        self.make("docs/a.md", "docs/b/c.md", "e.md")

    def save(self, data, name="target.json"):
        path = self.root / name
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return str(path)

    def parse_command_line(self, *arguments):
        parser = argparse.ArgumentParser()
        target_spec.add_target_arguments(parser)
        return target_spec.parse_namespace(
            parser.parse_args(list(arguments)), self.root
        )

    def test_file_gives_the_same_spec_as_the_arguments(self):
        spec = self.parse(key="k", paths=["e.md"], dirs=["docs"], exclude=["b"])
        restored = self.parse_command_line("--target-file", self.save(spec.to_dict()))
        self.assertEqual(restored, spec)
        self.assertEqual(target_spec.toc_key_of(restored), "k")
        self.assertEqual(
            target_spec.expand(restored, self.root),
            target_spec.expand(spec, self.root),
        )

    def test_a_file_that_cannot_be_decoded_is_rejected_with_the_option_and_the_path(
        self,
    ):
        # Issue #64 の同種: --target-file も、非 UTF-8・深すぎる入れ子・桁数の多すぎる整数を、例外のまま漏らさない
        contents = {
            "not utf-8": b"\xff",
            "deeply nested": b"[" * 10000,
            "huge integer": b'{"key": "k", "paths": [' + b"1" * 5000 + b"]}",
        }
        for name, data in contents.items():
            path = self.root / "broken.json"
            path.write_bytes(data)
            with self.subTest(name=name):
                with self.assertRaises(TargetSpecError) as caught:
                    self.parse_command_line("--target-file", str(path))
                message = "".join(caught.exception.errors)
                self.assertIn("--target-file", message)
                self.assertIn(str(path), message)

    def test_an_all_mode_file_is_rejected_with_guidance(self):
        path = self.save({"mode": "all", "key": None, "paths": [], "dirs": []})
        with self.assertRaises(TargetSpecError) as caught:
            self.parse_command_line("--target-file", path)
        self.assertIn("--dirs .", "".join(caught.exception.errors))

    def test_other_target_arguments_are_rejected_with_the_file(self):
        path = self.save(self.parse(key="k", paths=["e.md"]).to_dict())
        for extra in (
            ["--key", "k"],
            ["--all"],
            ["--paths", "e.md"],
            ["--paths-json", '["e.md"]'],
            ["--paths-file", path],
            ["--dirs", "docs"],
            ["--dirs-json", '["docs"]'],
            ["--exclude", "b"],
            ["--exclude-json", '["b"]'],
        ):
            with self.subTest(extra=extra):
                with self.assertRaises(TargetSpecError) as caught:
                    self.parse_command_line("--target-file", path, *extra)
                self.assertIn("--target-file", caught.exception.errors[0])

    def test_unreadable_or_malformed_file_is_rejected(self):
        broken = self.root / "broken.json"
        broken.write_text("{not json", encoding="utf-8")
        cases = {
            "missing": str(self.root / "nope.json"),
            "not_json": str(broken),
            "not_object": self.save(["e.md"], "list.json"),
            "unknown_mode": self.save({"mode": "weird"}, "mode.json"),
            "no_mode": self.save({"key": "k", "paths": ["e.md"]}, "nomode.json"),
            "all_with_key": self.save({"mode": "all", "key": "k"}, "allkey.json"),
            "all_with_paths": self.save(
                {"mode": "all", "key": None, "paths": ["e.md"]}, "allpaths.json"
            ),
            "targets_without_key": self.save(
                {"mode": "targets", "key": None, "paths": ["e.md"]}, "nokey.json"
            ),
            "targets_without_targets": self.save(
                {"mode": "targets", "key": "k", "paths": [], "dirs": []}, "empty.json"
            ),
            "paths_not_strings": self.save(
                {"mode": "targets", "key": "k", "paths": [1]}, "types.json"
            ),
        }
        for name, path in cases.items():
            with self.subTest(case=name):
                with self.assertRaises(TargetSpecError):
                    self.parse_command_line("--target-file", path)

    def test_file_content_is_validated_by_the_same_rules_as_the_arguments(self):
        for data in (
            {"mode": "targets", "key": "all", "paths": ["e.md"]},
            {"mode": "targets", "key": "k", "paths": ["../outside.md"]},
            {"mode": "targets", "key": "k", "exclude": ["b"]},
        ):
            with self.subTest(data=data):
                with self.assertRaises(TargetSpecError):
                    self.parse_command_line("--target-file", self.save(data))


class ArgparseIntegrationTest(TreeTestCase):
    """`add_target_arguments` で登録した引数を `parse_namespace` で `TargetSpec` にする。"""

    def parse_command_line(self, *arguments):
        parser = argparse.ArgumentParser()
        target_spec.add_target_arguments(parser)
        return target_spec.parse_namespace(
            parser.parse_args(list(arguments)), self.root
        )

    def test_no_arguments_is_rejected(self):
        with self.assertRaises(TargetSpecError) as caught:
            self.parse_command_line()
        self.assertIn("--dirs .", "".join(caught.exception.errors))

    def test_all_flag_alone_is_rejected(self):
        with self.assertRaises(TargetSpecError) as caught:
            self.parse_command_line("--all")
        self.assertIn("--dirs .", "".join(caught.exception.errors))

    def test_repeated_options_are_extended_in_order(self):
        spec = self.parse_command_line(
            "--key", "k", "--paths", "a.md", "b.md", "--paths", "c.md"
        )
        self.assertEqual(spec.key, "k")
        self.assertEqual(spec.paths, ("a.md", "b.md", "c.md"))

    def test_dirs_exclude_and_json_options_are_combined(self):
        spec = self.parse_command_line(
            "--key",
            "k",
            "--dirs",
            "docs",
            "--dirs-json",
            '["rules"]',
            "--exclude",
            "draft",
        )
        self.assertEqual(spec.dirs, ("docs", "rules"))
        self.assertEqual(spec.exclude, ("draft",))

    def test_key_without_target_spec_is_rejected(self):
        # 指定なし（None）と空は区別される。--key だけでは対象指定が無いので拒否する
        with self.assertRaises(TargetSpecError):
            self.parse_command_line("--key", "k")

    def test_target_spec_without_key_is_rejected(self):
        with self.assertRaises(TargetSpecError):
            self.parse_command_line("--paths", "a.md")

    def test_all_with_target_spec_is_rejected(self):
        with self.assertRaises(TargetSpecError):
            self.parse_command_line("--all", "--key", "k", "--paths", "a.md")

    def test_option_without_values_is_rejected_by_argparse(self):
        parser = argparse.ArgumentParser()
        target_spec.add_target_arguments(parser)
        with self.assertRaises(SystemExit) as context:
            with contextlib.redirect_stderr(io.StringIO()):
                parser.parse_args(["--paths"])
        self.assertEqual(context.exception.code, 2)


class TocKeyTest(unittest.TestCase):
    def test_targets_mode_uses_its_key(self):
        spec = target_spec.TargetSpec(key="specs", paths=("a.md",))
        self.assertEqual(target_spec.toc_key_of(spec), "specs")

    def test_a_spec_without_a_key_has_no_toc_key(self):
        with self.assertRaises(TargetSpecError):
            target_spec.toc_key_of(target_spec.TargetSpec())


if __name__ == "__main__":
    unittest.main()
