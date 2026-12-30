"""`scope_registry`（[文書スコープ]の記録と[読む範囲]の確定）のテスト。AC-060。"""

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[3] / "plugins" / "doc-link" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase  # noqa: E402

import scope_registry  # noqa: E402
import state_store  # noqa: E402
import target_spec  # noqa: E402

SKILL = "test-skill"


class RegistryBase(ProjectTestCase):
    def record(self, key, paths=(), dirs=(), exclude=()):
        spec = target_spec.TargetSpec(
            key=key, paths=tuple(paths), dirs=tuple(dirs), exclude=tuple(exclude)
        )
        return scope_registry.record(self.root, SKILL, spec)

    def record_path(self, key):
        return state_store.document_scope_path(self.root, key)


class RecordTest(RegistryBase):
    def test_a_target_spec_is_recorded_with_its_key(self):
        outcome = self.record(
            "specs", paths=["docs/a.md"], dirs=["docs/specs"], exclude=["x"]
        )
        self.assertEqual(outcome.warnings, [])
        self.assertIsNone(outcome.changed)
        self.assertEqual(
            json.loads(self.record_path("specs").read_text(encoding="utf-8")),
            {
                "key": "specs",
                "paths": ["docs/a.md"],
                "dirs": ["docs/specs"],
                "exclude": ["x"],
            },
        )

    def test_the_same_content_is_not_rewritten(self):
        self.record("specs", dirs=["docs/specs"])
        path = self.record_path("specs")
        os.utime(path, ns=(1_000_000_000, 1_000_000_000))
        self.record("specs", dirs=["docs/specs"])
        self.assertEqual(path.stat().st_mtime_ns, 1_000_000_000)

    def test_a_changed_spec_replaces_the_record(self):
        self.record("specs", dirs=["docs/specs"])
        self.record("specs", dirs=["docs/other"])
        self.assertEqual(
            state_store.load_document_scope(self.root, "specs")["dirs"], ["docs/other"]
        )

    def test_a_failure_to_reload_after_saving_does_not_fail_the_operation(self):
        # Issue #65: 保存まで終えたあとに読み直さない。読み直しの失敗が、完了した操作を失敗にしてはならない
        self.record("docs", paths=["a.md"])
        real = state_store.load_document_scope
        calls = []

        def load_once(root, key):
            calls.append(key)
            if len(calls) > 1:
                raise state_store.StateStoreError(
                    state_store.KIND_UNREADABLE, "injected"
                )
            return real(root, key)

        with mock.patch.object(state_store, "load_document_scope", load_once):
            outcome = self.record("docs", paths=["b.md"])
        self.assertEqual(calls, ["docs"])
        self.assertEqual(outcome.changed["before"]["paths"], ["a.md"])
        self.assertEqual(outcome.changed["after"]["paths"], ["b.md"])
        self.assertEqual(real(self.root, "docs")["paths"], ["b.md"])

    def test_the_reported_after_is_what_was_stored_even_for_an_unordered_spec(self):
        self.record("docs", paths=["a.md"])
        outcome = self.record("docs", paths=["c.md", "b.md", "b.md"], dirs=["z", "y"])
        stored = state_store.load_document_scope(self.root, "docs")
        self.assertEqual(outcome.changed["after"], stored)
        self.assertEqual(stored["paths"], ["b.md", "c.md"])

    def test_the_first_record_and_the_same_content_do_not_warn(self):
        first = self.record("specs", dirs=["docs/specs"])
        again = self.record("specs", dirs=["docs/specs"])
        for outcome in (first, again):
            self.assertEqual(outcome.warnings, [])
            self.assertIsNone(outcome.changed)

    def test_replacing_a_record_with_another_spec_warns_with_before_and_after(self):
        self.record("specs", paths=["a.md"], dirs=["docs/specs"])
        outcome = self.record("specs", paths=["a.md"], dirs=["docs/other"])
        self.assertEqual(
            outcome.changed,
            {
                "before": {
                    "key": "specs",
                    "paths": ["a.md"],
                    "dirs": ["docs/specs"],
                    "exclude": [],
                },
                "after": {
                    "key": "specs",
                    "paths": ["a.md"],
                    "dirs": ["docs/other"],
                    "exclude": [],
                },
            },
        )
        self.assertEqual(len(outcome.warnings), 1)
        self.assertIn("specs", outcome.warnings[0])
        self.assertIn("文書スコープ", outcome.warnings[0])
        self.assertIn("変更", outcome.warnings[0])

    def test_a_change_in_another_key_does_not_warn(self):
        self.record("specs", dirs=["docs/specs"])
        outcome = self.record("rules", dirs=["docs/rules"])
        self.assertIsNone(outcome.changed)
        self.assertEqual(outcome.warnings, [])

    def test_a_broken_previous_record_is_replaced_and_warned_as_a_change(self):
        self.record("specs", dirs=["docs/specs"])
        self.record_path("specs").write_bytes(b"{broken")
        outcome = self.record("specs", dirs=["docs/specs"])
        self.assertEqual(
            state_store.load_document_scope(self.root, "specs")["dirs"], ["docs/specs"]
        )
        self.assertEqual(len(outcome.warnings), 1)
        self.assertIn("読めなかった", outcome.warnings[0])

    def test_each_key_has_its_own_record_and_no_other_file_is_written(self):
        self.record("specs", dirs=["docs/specs"])
        self.record("rules", dirs=["docs/rules"])
        self.assertEqual(state_store.list_scope_keys(self.root), ["rules", "specs"])
        written = sorted(
            str(p.relative_to(self.root)) for p in self.root.rglob("*") if p.is_file()
        )
        self.assertEqual(
            written, [".doc-link/scopes/rules.json", ".doc-link/scopes/specs.json"]
        )

    def test_a_spec_without_a_key_is_not_recorded(self):
        self.assertEqual(self.record(None, dirs=["docs"]).warnings, [])
        self.assertFalse((self.root / ".doc-link").exists())

    def test_a_failure_is_returned_as_a_warning_and_does_not_raise(self):
        failure = state_store.StateStoreError(state_store.KIND_WRITE, "書けない")
        with mock.patch.object(state_store, "save_document_scope", side_effect=failure):
            warnings = self.record("specs", dirs=["docs"]).warnings
        self.assertEqual(len(warnings), 1)
        self.assertIn("書けない", warnings[0])
        self.assertIn("操作は完了している", warnings[0])


class ResolveTest(RegistryBase):
    def test_without_records_the_read_scope_is_the_target(self):
        scope = scope_registry.resolve(self.root, ["b.md", "a.md"])
        self.assertEqual(scope.files, ["a.md", "b.md"])
        self.assertEqual(scope.outside, [])
        self.assertEqual(scope.warnings, [])

    def test_the_union_of_the_target_and_all_recorded_scopes(self):
        self.write("docs/specs/a.md", "# T\n")
        self.write("docs/rules/r.md", "# T\n")
        self.write("docs/other/o.md", "# T\n")
        self.record("specs", dirs=["docs/specs"])
        self.record("rules", dirs=["docs/rules"])
        scope = scope_registry.resolve(self.root, ["docs/specs/a.md"])
        self.assertEqual(scope.files, ["docs/specs/a.md", "docs/rules/r.md"])
        self.assertEqual(scope.outside, ["docs/rules/r.md"])
        self.assertNotIn("docs/other/o.md", scope.files)

    def test_the_target_comes_first_and_is_not_repeated_in_outside(self):
        self.write("z.md", "# T\n")
        self.write("docs/a.md", "# T\n")
        self.record("k", dirs=["docs"], paths=["z.md"])
        scope = scope_registry.resolve(self.root, ["z.md"])
        self.assertEqual(scope.files, ["z.md", "docs/a.md"])
        self.assertEqual(scope.outside, ["docs/a.md"])

    def test_a_key_narrows_the_read_scope_to_its_record(self):
        self.write("docs/specs/a.md", "# T\n")
        self.write("docs/rules/r.md", "# T\n")
        self.record("specs", dirs=["docs/specs"])
        self.record("rules", dirs=["docs/rules"])
        scope = scope_registry.resolve(self.root, key="rules", require_scope=True)
        self.assertEqual(scope.files, ["docs/rules/r.md"])

    def test_without_any_record_a_required_scope_fails_with_guidance(self):
        with self.assertRaises(scope_registry.ScopeRegistryError) as caught:
            scope_registry.resolve(self.root, require_scope=True)
        message = "".join(caught.exception.errors)
        self.assertIn("embed-dlid", message)
        self.assertIn("index-docs", message)

    def test_a_key_without_a_record_fails_with_guidance(self):
        self.record("specs", dirs=["docs"])
        with self.assertRaises(scope_registry.ScopeRegistryError) as caught:
            scope_registry.resolve(self.root, key="rules", require_scope=True)
        self.assertIn("rules", "".join(caught.exception.errors))
        self.assertIn("index-docs", "".join(caught.exception.errors))
        self.assertEqual(caught.exception.kind, state_store.KIND_MISSING)

    def test_exclusions_of_a_record_apply(self):
        self.write("docs/a.md", "# T\n")
        self.write("docs/old/b.md", "# T\n")
        self.record("k", dirs=["docs"], exclude=["docs/old"])
        scope = scope_registry.resolve(self.root)
        self.assertEqual(scope.files, ["docs/a.md"])

    def test_fixed_exclusions_apply_to_a_recorded_scope(self):
        self.write("docs/a.md", "# T\n")
        self.write("docs/node_modules/x.md", "# T\n")
        self.record("k", dirs=["docs"])
        scope = scope_registry.resolve(self.root)
        self.assertEqual(scope.files, ["docs/a.md"])

    def test_a_removed_document_and_an_empty_scope_are_not_failures(self):
        self.record("gone", paths=["docs/missing.md"])
        self.record("empty", dirs=["nowhere"])
        scope = scope_registry.resolve(self.root, ["a.md"], require_scope=True)
        self.assertEqual(scope.files, ["a.md"])

    def test_a_corrupt_record_fails_instead_of_being_ignored(self):
        self.record("k", dirs=["docs"])
        self.record_path("k").write_text("{", encoding="utf-8")
        with self.assertRaises(scope_registry.ScopeRegistryError) as caught:
            scope_registry.resolve(self.root)
        self.assertEqual(caught.exception.kind, state_store.KIND_CORRUPT)
        self.assertIn("index-docs", "".join(caught.exception.errors))

    def test_a_record_the_target_rules_reject_fails_as_corrupt(self):
        self.record("k", dirs=["docs"])
        path = self.record_path("k")
        value = json.loads(path.read_text(encoding="utf-8"))
        value["paths"] = ["../outside.md"]
        path.write_text(json.dumps(value), encoding="utf-8")
        with self.assertRaises(scope_registry.ScopeRegistryError) as caught:
            scope_registry.resolve(self.root)
        self.assertEqual(caught.exception.kind, state_store.KIND_CORRUPT)
        self.assertIn("'k'", "".join(caught.exception.errors))
        self.assertIn("index-docs", "".join(caught.exception.errors))

    def test_an_invalid_symlinks_setting_fails(self):
        self.write(".doc-link/config.json", '{"symlinks": "maybe"}')
        with self.assertRaises(scope_registry.ScopeRegistryError):
            scope_registry.resolve(self.root)

    @unittest.skipIf(
        hasattr(os, "geteuid") and os.geteuid() == 0, "root は権限で読めなくならない"
    )
    def test_an_unreadable_directory_becomes_a_warning(self):
        self.write("locked/a.md", "# T\n")
        self.record("k", dirs=["locked"])
        locked = self.root / "locked"
        locked.chmod(0)
        self.addCleanup(locked.chmod, 0o755)
        scope = scope_registry.resolve(self.root)
        self.assertEqual(scope.files, [])
        self.assertEqual(len(scope.warnings), 1)
        self.assertTrue(scope.warnings[0].startswith("locked:"))


class ReadRecordedScopesTest(RegistryBase):
    """記録を 1 件ずつ読み、読めた指定と、読めなかった記録を分ける（DES-016 §4.2）。"""

    def read(self):
        return scope_registry.read_recorded_scopes(self.root)

    def test_without_records_both_are_empty(self):
        self.assertEqual(self.read(), scope_registry.RecordedScopes((), ()))

    def test_every_record_is_returned_as_a_spec(self):
        self.record("specs", dirs=["docs/specs"], exclude=["old"])
        self.record("rules", paths=["docs/r.md"])
        self.assertEqual(
            self.read().specs,
            (
                target_spec.TargetSpec(key="rules", paths=("docs/r.md",)),
                target_spec.TargetSpec(
                    key="specs", dirs=("docs/specs",), exclude=("old",)
                ),
            ),
        )
        self.assertEqual(self.read().unreadable, ())

    def test_a_broken_record_does_not_hide_the_others(self):
        for key in ("a", "b", "c"):
            self.record(key, dirs=[key])
        self.record_path("b").write_text("{", encoding="utf-8")
        result = self.read()
        self.assertEqual([spec.key for spec in result.specs], ["a", "c"])
        (broken,) = result.unreadable
        self.assertEqual(broken.key, "b")
        self.assertIn("JSON として読めない", broken.reason)
        self.assertIn("b.json", broken.reason)

    def test_a_record_the_target_rules_reject_is_unreadable(self):
        self.record("a", dirs=["a"])
        self.record("b", dirs=["../outside"])
        result = self.read()
        self.assertEqual([spec.key for spec in result.specs], ["a"])
        (rejected,) = result.unreadable
        self.assertEqual(rejected.key, "b")
        self.assertIn("外に出る", rejected.reason)

    def test_a_place_that_cannot_be_read_is_not_an_empty_result(self):
        self.write(".doc-link/scopes", "not a directory")
        result = self.read()
        self.assertEqual(result.specs, ())
        (place,) = result.unreadable
        self.assertIsNone(place.key)
        self.assertIn("ディレクトリを読めない", place.reason)

    def test_the_symlinks_setting_is_not_read(self):
        self.record("k", dirs=["docs"])
        self.write(".doc-link/config.json", "{broken")
        result = self.read()
        self.assertEqual([spec.key for spec in result.specs], ["k"])
        self.assertEqual(result.unreadable, ())

    def test_a_record_spelled_differently_contains_the_actual_path(self):
        self.write("docs/a.md", "# T\n")
        if not (self.root / "DOCS").exists():
            self.skipTest("大文字小文字を区別する環境では、別の名前は別の実体である")
        self.record("k", dirs=["Docs"])
        (spec,) = self.read().specs
        self.assertTrue(
            target_spec.PathMembership(self.root, spec).contains("docs/a.md")
        )


class ParseNamespaceTest(RegistryBase):
    """`--key` だけの実行は、記録された指定を使う（AC-064）。それ以外は `target_spec` に任せる。"""

    def namespace(self, *argv):
        import argparse

        parser = argparse.ArgumentParser()
        target_spec.add_target_arguments(parser)
        return parser.parse_args(list(argv))

    def parse(self, *argv):
        return scope_registry.parse_namespace(self.namespace(*argv), self.root)

    def test_is_key_only_tells_a_key_alone_from_every_other_form(self):
        ns = self.namespace
        self.assertTrue(scope_registry.is_key_only(ns("--key", "k")))
        self.assertFalse(scope_registry.is_key_only(ns("--key", "k", "--dirs", "docs")))
        self.assertFalse(scope_registry.is_key_only(ns("--key", "k", "--exclude", "x")))
        self.assertFalse(scope_registry.is_key_only(ns("--key", "k", "--all")))
        self.assertFalse(scope_registry.is_key_only(ns("--key", "all")))
        self.assertFalse(scope_registry.is_key_only(ns("--dirs", "docs")))
        self.assertFalse(scope_registry.is_key_only(ns()))

    def test_a_key_alone_uses_the_recorded_spec(self):
        self.write("docs/a.md", "# T\n")
        self.record("specs", paths=["docs/a.md"], dirs=["docs"], exclude=["x"])
        spec = self.parse("--key", "specs")
        self.assertEqual(spec.key, "specs")
        self.assertEqual(spec.paths, ("docs/a.md",))
        self.assertEqual(spec.dirs, ("docs",))
        self.assertEqual(spec.exclude, ("x",))

    def parse_writer(self, *argv):
        return scope_registry.parse_writer_namespace(self.namespace(*argv), self.root)

    def test_a_writer_with_a_key_alone_uses_the_recorded_spec(self):
        self.write("docs/a.md", "# T\n")
        self.record("specs", paths=["docs/a.md"], dirs=["docs"], exclude=["x"])
        spec = self.parse_writer("--key", "specs")
        self.assertEqual(spec.key, "specs")
        self.assertEqual(spec.paths, ("docs/a.md",))
        self.assertEqual(spec.dirs, ("docs",))
        self.assertEqual(spec.exclude, ("x",))

    def test_a_writer_with_another_target_uses_the_given_one_to_replace_the_record(
        self,
    ):
        self.write("docs/a.md", "# T\n")
        self.record("specs", dirs=["docs"])
        spec = self.parse_writer("--key", "specs", "--dirs", "other")
        self.assertEqual(spec.dirs, ("other",))

    def test_a_writer_with_a_key_alone_and_no_record_is_rejected_with_guidance(self):
        with self.assertRaises(target_spec.TargetSpecError) as caught:
            self.parse_writer("--key", "specs")
        self.assertIn("記録されていない", "".join(caught.exception.errors))

    def test_a_writer_still_rejects_no_arguments_all_and_the_reserved_key(self):
        self.record("specs", dirs=["docs"])
        for argv in ((), ("--all",), ("--key", "all"), ("--dirs", "docs")):
            with self.subTest(argv=argv):
                with self.assertRaises(target_spec.TargetSpecError):
                    self.parse_writer(*argv)

    def test_the_same_target_as_the_record_is_accepted(self):
        self.record("specs", paths=["docs/a.md"], dirs=["docs"], exclude=["x"])
        spec = self.parse(
            "--key", "specs", "--dirs", "docs", "--paths", "docs/a.md", "--exclude", "x"
        )
        self.assertEqual(spec.key, "specs")
        self.assertEqual(spec.paths, ("docs/a.md",))
        self.assertEqual(spec.dirs, ("docs",))

    def test_the_same_target_is_accepted_whatever_the_order(self):
        self.record("specs", dirs=["docs", "design"])
        spec = self.parse("--key", "specs", "--dirs", "design", "--dirs", "docs")
        self.assertEqual(set(spec.dirs), {"docs", "design"})

    def test_a_target_different_from_the_record_is_rejected_with_both_specs(self):
        self.record("specs", dirs=["docs"])
        with self.assertRaises(target_spec.TargetSpecError) as caught:
            self.parse("--key", "specs", "--paths", "docs/b.md")
        message = "".join(caught.exception.errors)
        self.assertIn("記録された文書スコープ", message)
        self.assertIn("dirs=['docs']", message)
        self.assertIn("paths=['docs/b.md']", message)
        self.assertIn("index-docs", message)

    def test_a_narrower_target_than_the_record_is_rejected(self):
        self.record("specs", dirs=["docs", "design"])
        with self.assertRaises(target_spec.TargetSpecError):
            self.parse("--key", "specs", "--dirs", "docs")

    def test_an_explicit_target_without_a_record_is_used_and_not_recorded(self):
        spec = self.parse("--key", "fresh", "--paths", "docs/b.md")
        self.assertEqual(spec.key, "fresh")
        self.assertEqual(spec.paths, ("docs/b.md",))
        self.assertFalse(self.record_path("fresh").exists())

    def test_an_explicit_target_with_a_corrupt_record_fails(self):
        self.record("specs", dirs=["docs"])
        self.record_path("specs").write_bytes(b"{broken")
        with self.assertRaises(target_spec.TargetSpecError) as caught:
            self.parse("--key", "specs", "--dirs", "docs")
        self.assertIn("specs.json", "".join(caught.exception.errors))
        self.assertIn("index-docs", "".join(caught.exception.errors))

    def parse_all_scopes(self, *argv):
        return scope_registry.parse_namespace(
            self.namespace(*argv), self.root, allow_all_scopes=True
        )

    def test_without_a_key_every_recorded_scope_is_used(self):
        self.write("docs/a.md", "# T\n")
        self.write("rules/r.md", "# T\n")
        self.record("specs", dirs=["docs"])
        self.record("rules", dirs=["rules"])
        spec = self.parse_all_scopes()
        self.assertEqual(len(spec.scopes), 2)
        self.assertEqual(
            target_spec.expand(spec, self.root).files, ["docs/a.md", "rules/r.md"]
        )
        self.assertEqual(target_spec.label_of(spec), "all")
        self.assertIsNone(spec.to_dict()["key"])
        self.assertEqual(len(spec.to_dict()["scopes"]), 2)

    def test_an_exclude_of_one_scope_does_not_remove_documents_of_another(self):
        self.write("docs/a.md", "# T\n")
        self.write("docs/plan/p.md", "# T\n")
        self.write("rules/plan/r.md", "# T\n")
        self.record("specs", dirs=["docs"], exclude=["plan"])
        self.record("rules", dirs=["rules"])
        spec = self.parse_all_scopes()
        self.assertEqual(
            target_spec.expand(spec, self.root).files,
            ["docs/a.md", "rules/plan/r.md"],
        )

    def test_a_document_in_two_scopes_is_counted_once(self):
        self.write("docs/a.md", "# T\n")
        self.record("specs", dirs=["docs"])
        self.record("wide", dirs=["docs"], paths=["docs/a.md"])
        spec = self.parse_all_scopes()
        self.assertEqual(target_spec.expand(spec, self.root).files, ["docs/a.md"])

    def test_without_a_key_and_without_any_record_fails_with_guidance(self):
        with self.assertRaises(target_spec.TargetSpecError) as caught:
            self.parse_all_scopes()
        self.assertIn("1 つも記録されていない", "".join(caught.exception.errors))

    def test_without_a_key_a_corrupt_record_fails(self):
        self.record("specs", dirs=["docs"])
        self.record_path("specs").write_bytes(b"{broken")
        with self.assertRaises(target_spec.TargetSpecError) as caught:
            self.parse_all_scopes()
        self.assertIn("specs.json", "".join(caught.exception.errors))
        self.assertIn("index-docs", "".join(caught.exception.errors))

    def test_the_removed_and_keyless_target_forms_are_still_rejected(self):
        self.record("specs", dirs=["docs"])
        for argv in (
            ("--all",),
            ("--key", "all"),
            ("--dirs", "docs"),
            ("--paths", "a.md"),
        ):
            with self.subTest(argv=argv):
                with self.assertRaises(target_spec.TargetSpecError):
                    self.parse_all_scopes(*argv)

    def test_the_default_still_rejects_a_run_without_a_key(self):
        self.record("specs", dirs=["docs"])
        with self.assertRaises(target_spec.TargetSpecError):
            self.parse()

    def test_a_key_without_a_record_fails_with_guidance(self):
        with self.assertRaises(target_spec.TargetSpecError) as caught:
            self.parse("--key", "specs")
        self.assertIn("記録されていない", "".join(caught.exception.errors))
        self.assertIn("index-dlid", "".join(caught.exception.errors))

    def test_a_corrupt_record_fails(self):
        self.record("specs", dirs=["docs"])
        self.record_path("specs").write_bytes(b"{broken")
        with self.assertRaises(target_spec.TargetSpecError) as caught:
            self.parse("--key", "specs")
        self.assertIn("specs.json", "".join(caught.exception.errors))
        self.assertIn("index-docs", "".join(caught.exception.errors))

    def test_the_removed_forms_are_still_rejected(self):
        self.record("specs", dirs=["docs"])
        for argv in (
            (),
            ("--all",),
            ("--key", "all"),
            ("--key", "specs", "--all"),
            ("--dirs", "docs"),
            ("--key", "specs", "--exclude", "x"),
        ):
            with self.subTest(argv=argv):
                with self.assertRaises(target_spec.TargetSpecError):
                    self.parse(*argv)

    def test_a_target_file_is_not_combined_with_a_key(self):
        self.record("specs", dirs=["docs"])
        with self.assertRaises(target_spec.TargetSpecError):
            self.parse("--key", "specs", "--target-file", "x.json")

    def test_nothing_is_written(self):
        self.record("specs", dirs=["docs"])
        before = {
            str(p.relative_to(self.root)): p.read_bytes()
            for p in self.root.rglob("*")
            if p.is_file()
        }
        self.parse("--key", "specs")
        after = {
            str(p.relative_to(self.root)): p.read_bytes()
            for p in self.root.rglob("*")
            if p.is_file()
        }
        self.assertEqual(before, after)


class SymlinkTest(RegistryBase):
    def link(self):
        self.write("real/a.md", "# T\n")
        (self.root / "docs").mkdir()
        os.symlink(self.root / "real", self.root / "docs" / "linked")

    def test_links_are_skipped_by_default(self):
        self.link()
        self.record("k", dirs=["docs"])
        self.assertEqual(scope_registry.resolve(self.root).files, [])

    def test_links_are_followed_when_the_setting_says_so(self):
        self.link()
        self.write(".doc-link/config.json", '{"symlinks": "follow"}')
        self.record("k", dirs=["docs"])
        self.assertEqual(scope_registry.resolve(self.root).files, ["docs/linked/a.md"])


class DedupeTest(RegistryBase):
    def test_the_same_entity_is_kept_once_with_the_target_path_first(self):
        self.write("real/a.md", "# T\n")
        (self.root / "docs").mkdir()
        os.symlink(self.root / "real", self.root / "docs" / "linked")
        self.write(".doc-link/config.json", '{"symlinks": "follow"}')
        self.record("k", dirs=["docs", "real"])
        scope = scope_registry.resolve(self.root, ["real/a.md"])
        self.assertEqual(scope.files, ["real/a.md"])


if __name__ == "__main__":
    unittest.main()
