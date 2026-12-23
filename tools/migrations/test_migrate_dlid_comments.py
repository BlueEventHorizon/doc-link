"""配布物外の一度限りの Markdown 移行。試験でも既存文書には適用しない。"""

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

MIGRATIONS = Path(__file__).resolve().parent
ROOT = MIGRATIONS.parents[1]
sys.path.insert(0, str(MIGRATIONS))

import migrate_dlid_comments as migration
from content_hash import document_content_hash, section_content_hashes, title_value


class MigrationTest(unittest.TestCase):
    def test_heading_forms_preserve_document_id_crlf_and_existing_comments(self):
        text = (
            "---\r\ndoc_link_id: dl-000001\r\n---\r\n"
            "> ## ATX dl-000002  ### \r\n\r\n"
            "Setext の最初の行\r\n最後の行 DLID-000000000003  \r\n---\r\n\r\n"
            "# Existing <!-- dl-000004 -->\r\n\r\n"
            "```\r\n# Example dl-000005\r\n```\r\n"
        )
        result = migration.plan_migration({"a.md": text})
        self.assertEqual(
            result.outputs["a.md"],
            text.replace("ATX dl-000002", "ATX<!-- dl-000002 -->")
            .replace("最後の行 DLID-000000000003", "最後の行<!-- DLID-000000000003 -->")
            .replace("Existing <!--", "Existing<!--"),
        )
        self.assertEqual(result.statistics["headings"], 3)
        self.assertFalse(result.issues)

    def test_a_separating_space_before_a_comment_is_removed_and_the_id_is_kept(self):
        # Issue #53: 直前の空白があると、GitHub のアンカーの末尾に `-` が付く
        text = (
            "# 概要 <!-- dl-000001 -->\n\n## 閉じ <!-- dl-000002 --> ##\n\n"
            "Setext <!-- dl-000003 -->\n---\n\n## 済み<!-- dl-000004 -->\n\n"
            "## 同名 <!-- dl-000005 -->\n\n## 同名 <!-- dl-000006 -->\n"
        )
        result = migration.plan_migration({"a.md": text})
        self.assertEqual(
            result.outputs["a.md"],
            text.replace("概要 <!--", "概要<!--")
            .replace("閉じ <!--", "閉じ<!--")
            .replace("Setext <!--", "Setext<!--")
            .replace("同名 <!--", "同名<!--"),
        )
        self.assertEqual(result.statistics["headings"], 5)
        self.assertFalse(result.issues)

    def test_links_to_the_original_anchor_resolve_after_removing_the_space(self):
        target = (
            "# 概要 <!-- dl-000001 -->\n\n## 手順 <!-- dl-000002 -->\n\n[c](#概要)\n"
        )
        source = "[a](a.md#概要) [b](a.md#手順-)\n"
        result = migration.plan_migration({"a.md": target, "b.md": source})
        # 元の形のリンクは書き換えず、解決できないリンクとして報告もしない。空白付きのアンカーで
        # 書かれたリンクは、同じ見出しを指すように直す
        self.assertEqual(result.outputs["b.md"], "[a](a.md#概要) [b](a.md#手順)\n")
        self.assertFalse(result.issues)

    def test_query_fragment_preserves_query_and_encoded_question_mark(self):
        target = "# A dl-000001\n\n[self](?v=2#a-dl-000001)\n"
        source = (
            "[other](a.md?x=%23&v=1#a-dl-000001)\n\n[file]: a%3Fb.md?v=1#b-dl-000002\n"
        )
        result = migration.plan_migration(
            {"a.md": target, "a?b.md": "# B dl-000002\n", "c.md": source}
        )
        self.assertFalse(result.issues)
        self.assertIn("[self](?v=2#a)", result.outputs["a.md"])
        self.assertEqual(
            result.outputs["c.md"],
            "[other](a.md?x=%23&v=1#a)\n\n[file]: a%3Fb.md?v=1#b\n",
        )

    def test_query_fragment_in_formal_reference_updates_hash(self):
        target = "---\ndoc_link_id: dl-000001\n---\n# A dl-000002\n"
        old = title_value(section_content_hashes(target)[0])
        source = f'[r]: a.md?v=1#a-dl-000002 "{old} dl-000002"\n'
        result = migration.plan_migration({"a.md": target, "b.md": source})
        self.assertFalse(result.issues)
        new = title_value(section_content_hashes(result.outputs["a.md"])[0])
        self.assertEqual(result.outputs["b.md"], f'[r]: a.md?v=1#a "{new} dl-000002"\n')

    def test_isolate_setext_when_last_line_contains_only_the_id(self):
        bad = "A\ndl-000001\n===\n"
        text = "# Good dl-000002\n\n" + bad + "\n[x](#good-dl-000002)\n"
        result = migration.plan_migration({"a.md": text})
        self.assertEqual(
            result.outputs["a.md"],
            "# Good<!-- dl-000002 -->\n\n" + bad + "\n[x](#good)\n",
        )
        self.assertEqual(
            [(i.line, i.reason) for i in result.issues], [(4, "heading_position")]
        )

    def test_inline_links_and_definitions_update_only_the_real_destinations(self):
        target = "# 章 dl-000001\n# 章 dl-000002\n# 章\n"
        text = (
            '[a [b]](<../target.md#%E7%AB%A0-dl-000001> "残す title") '
            "[b](../target.md#章-dl-000002) [c](../target.md#章)\n"
            "`[a](../target.md#章-dl-000001)` ![a](../target.md#章-dl-000001) "
            "[outside](https://example.com/target.md#章-dl-000001)\n\n"
            "[use][ref]\n\n"
            "[ref]: <../target.md#章-dl-000001>\n"
            "    '別行 title'\n\n"
            "```\n[code]: ../target.md#章-dl-000001\n```\n"
        )
        result = migration.plan_migration({"target.md": target, "sub/a.md": text})
        expected = (
            text.replace(
                "<../target.md#%E7%AB%A0-dl-000001>", "<../target.md#%E7%AB%A0>"
            )
            .replace("[b](../target.md#章-dl-000002)", "[b](../target.md#章-1)")
            .replace("[c](../target.md#章)", "[c](../target.md#章-2)")
            .replace("[ref]: <../target.md#章-dl-000001>", "[ref]: <../target.md#章>")
        )
        self.assertEqual(result.outputs["sub/a.md"], expected)
        self.assertEqual(result.statistics["inline_fragments"], 3)
        self.assertEqual(result.statistics["definition_fragments"], 1)
        self.assertFalse(result.issues)

    def test_same_document_link_and_link_in_heading(self):
        text = "## [同じ章](#同じ章-dl-000001) dl-000001\n\n> [a](#同じ章-dl-000001)\n"
        actual = migration.plan_migration({"a.md": text}).outputs["a.md"]
        self.assertEqual(
            actual,
            "## [同じ章](#同じ章)<!-- dl-000001 -->\n\n> [a](#同じ章)\n",
        )

    def test_fragment_preserves_mixed_literal_and_encoded_spelling(self):
        source = "# 第一章 dl-000001\n# 第一章 dl-000002\n\n"
        link = "[a](#第%e4%b8%80章-dl-000002)\n"
        result = migration.plan_migration({"a.md": source + link})
        self.assertIn("[a](#第%e4%b8%80章-1)\n", result.outputs["a.md"])
        self.assertFalse(result.issues)

    def test_same_href_links_on_one_line_are_updated_independently(self):
        text = "# A dl-000001\n\n[a](#a-dl-000001) and [a](#a-dl-000001)\n"
        result = migration.plan_migration({"a.md": text})
        self.assertEqual(result.statistics["inline_fragments"], 2)
        self.assertIn("[a](#a) and [a](#a)\n", result.outputs["a.md"])

    def test_explicit_and_unresolvable_anchors_are_not_rewritten(self):
        text = (
            '<a id="a-dl-000001"></a><a name="unchanged"></a>\n\n# A dl-000001\n'
            '# B dl-000002\n\n<a id="b"></a>\n\n'
            "[before](#a-dl-000001) [explicit](#unchanged) [old](#missing) "
            "[after](#b-dl-000002) [becomes_ambiguous](#b)\n"
        )
        result = migration.plan_migration({"a.md": text})
        self.assertEqual(
            result.outputs["a.md"],
            text.replace("# A dl-000001", "# A<!-- dl-000001 -->").replace(
                "# B dl-000002", "# B<!-- dl-000002 -->"
            ),
        )
        self.assertCountEqual(
            [issue.reason for issue in result.issues],
            [
                "fragment_collision_before",
                "fragment_unresolved",
                "fragment_collision_after",
                "fragment_collision_after",
            ],
        )

    def test_duplicate_explicit_anchors_are_not_unique_but_one_element_is(self):
        text = (
            '<a id="dup"></a><a name="dup"></a><a id="both" name="both"></a>\n\n'
            "[a](#dup) [b](#both)\n"
        )
        result = migration.plan_migration({"a.md": text})
        self.assertEqual(result.outputs["a.md"], text)
        self.assertEqual(
            [x.reason for x in result.issues], ["fragment_collision_before"]
        )

    def test_ambiguous_fragment_positions_are_reported_without_changes(self):
        target = "# A dl-000001\n"
        source = "[a](a.md&#35;a-dl-000001)\n\n[def]: <a.md&#35;a-dl-000001>\n"
        result = migration.plan_migration({"a.md": target, "b.md": source})
        self.assertEqual(result.outputs["b.md"], source)
        self.assertEqual(
            [(issue.line, issue.reason) for issue in result.issues],
            [(1, "fragment_position"), (3, "fragment_position")],
        )

    def test_shadowed_reference_definitions_remain_intact(self):
        text = (
            "# A dl-000001\n\n[link][ref]\n\n[ref]: #a-dl-000001\n[REF]: #a-dl-000001\n"
        )
        result = migration.plan_migration({"a.md": text})
        self.assertIn("[ref]: #a\n[REF]: #a-dl-000001", result.outputs["a.md"])
        self.assertEqual(
            [issue.reason for issue in result.issues], ["shadowed_definition"]
        )

    def test_formal_hashes_use_final_document_and_section_after_inline_edits(self):
        target = (
            "---\r\ndoc_link_id: dl-000001\r\n---\r\n\r\n"
            "# A dl-000002\r\n\r\n[同じ](#a-dl-000002)\r\n"
        )
        old_doc = title_value(document_content_hash(target))
        old_section = title_value(section_content_hashes(target)[0])
        text = (
            f"[doc]: a.md '記録 {old_doc} dl-000001'\r\n"
            f"[section]: <a.md#a-dl-000002>\r\n"
            f"    (記録 {old_section} dl-000002)\r\n"
            '[stale]: a.md#a-dl-000002 "000000000000 dl-000002"\r\n'
            '[missing]: a.md#a-dl-000002 "dl-000002"\r\n'
        )
        result = migration.plan_migration({"a.md": target, "b.md": text})
        final_target = result.outputs["a.md"]
        self.assertIn("[同じ](#a)", final_target)
        self.assertEqual(
            result.outputs["b.md"],
            text.replace("#a-dl-000002", "#a")
            .replace(old_doc, title_value(document_content_hash(final_target)))
            .replace(old_section, title_value(section_content_hashes(final_target)[0])),
        )
        self.assertEqual(result.statistics["title_hashes"], 2)
        self.assertCountEqual(
            [issue.reason for issue in result.issues],
            ["record_stale", "record_missing"],
        )

    def test_hash_cycles_do_not_depend_on_the_order_of_sources(self):
        a = "---\ndoc_link_id: dl-000001\n---\n\n# A dl-000003\n\n"
        b = "---\ndoc_link_id: dl-000002\n---\n\n# B dl-000004\n\n"
        old_a, old_b = map(title_value, map(document_content_hash, (a, b)))
        a += f"[to-b]: b.md '{old_b} dl-000002'\n"
        b += f"[to-a]: a.md '{old_a} dl-000001'\n"
        result = migration.plan_migration({"b.md": b, "a.md": a})
        actual_a, actual_b = result.outputs["a.md"], result.outputs["b.md"]
        self.assertIn(
            f"'{title_value(document_content_hash(actual_b))} dl-000002'", actual_a
        )
        self.assertIn(
            f"'{title_value(document_content_hash(actual_a))} dl-000001'", actual_b
        )
        self.assertEqual(result.statistics["title_hashes"], 2)
        self.assertFalse(migration.plan_migration(result.outputs).issues)

    def test_wrong_section_duplicate_dlid_and_colliding_anchor_do_not_refresh_formal_record(
        self,
    ):
        a = "# A dl-000001\n\n# B dl-000002\n\n<a id='b'></a>\n"
        record_a, record_b = map(title_value, section_content_hashes(a))
        c = "# C dl-000003\n"
        record_c = title_value(section_content_hashes(c)[0])
        b = (
            f"[wrong]: a.md#b-dl-000002 '{record_a} dl-000001'\n"
            f"[collision]: a.md#b-dl-000002 '{record_b} dl-000002'\n"
            f"[duplicate]: c.md#c-dl-000003 '{record_c} dl-000003'\n"
        )
        result = migration.plan_migration({"a.md": a, "b.md": b, "c.md": c, "d.md": c})
        self.assertEqual(result.outputs["b.md"], b)
        self.assertCountEqual(
            [(issue.line, issue.reason) for issue in result.issues],
            [
                (1, "fragment_collision_after"),
                (1, "formal_target_unresolved"),
                (2, "fragment_collision_after"),
                (2, "formal_target_changed"),
                (3, "formal_target_unresolved"),
            ],
        )
        self.assertEqual(result.statistics["title_hashes"], 0)

    def test_formal_section_mismatch_leaves_an_otherwise_resolvable_url_unchanged(self):
        a = "# A dl-000001\n\n# B dl-000002\n"
        record = title_value(section_content_hashes(a)[0])
        b = f"[link]: a.md#b-dl-000002 '{record} dl-000001'\n"
        result = migration.plan_migration({"a.md": a, "b.md": b})
        self.assertEqual(result.outputs["b.md"], b)
        self.assertEqual(
            [issue.reason for issue in result.issues], ["formal_target_unresolved"]
        )

    def test_definition_record_with_character_reference_is_not_written(self):
        a = "# A dl-000001\n"
        record = title_value(section_content_hashes(a)[0])
        encoded_record = f"&#{ord(record[0])};{record[1:]}"
        b = f"[link]: a.md#a-dl-000001 '{encoded_record} dl-000001'\n"
        result = migration.plan_migration({"a.md": a, "b.md": b})
        self.assertEqual(result.outputs["b.md"], b.replace("#a-dl-000001", "#a"))
        self.assertEqual([issue.reason for issue in result.issues], ["record_position"])

    def test_trial_token_covers_unchanged_files_and_newly_discovered_files(self):
        original = {"a.md": "# A dl-000001", "b.md": "# B"}
        spec = migration.TargetSpec(key="k", dirs=(".",))

        def token(texts):
            return migration._fingerprint(
                ROOT, spec, texts, migration.plan_migration(texts), []
            )

        self.assertNotEqual(token(original), token(original | {"b.md": "# B\n"}))
        self.assertNotEqual(token(original), token(original | {"c.md": ""}))
        self.assertNotEqual(token(original), token({"a.md": original["a.md"]}))

    def test_cli_dry_run_shows_diff_without_calling_writer_and_rejects_stale_token(
        self,
    ):
        def invoke(*args):
            output = io.StringIO()
            with redirect_stdout(output):
                result = migration.main(["--dirs", ".", *args])
            return result, json.loads(output.getvalue())

        original = {"a.md": "# A dl-000001"}
        with (
            patch.object(migration, "_snapshot", return_value=(original, [], [])),
            patch.object(migration, "_apply") as writer,
        ):
            status, result = invoke("--dry-run")
            self.assertEqual(status, 0)
            self.assertEqual(result["statistics"]["changed_documents"], 1)
            self.assertIn("-# A dl-000001\n\\ No newline", result["diff"]["a.md"])
            self.assertIn("+# A<!-- dl-000001 -->\n", result["diff"]["a.md"])
            status, _ = invoke("--apply", result["trial_token"] + "0")
            self.assertEqual(status, 1)
            writer.assert_not_called()

    def test_apply_preflight_rejects_a_changed_input_before_writing(self):
        texts = {"a.md": "# A dl-000001\n"}
        spec = migration.TargetSpec(key="k", dirs=(".",))
        with (
            patch.object(
                migration, "_snapshot", return_value=({"a.md": "# A\n"}, [], [])
            ),
            self.assertRaisesRegex(ValueError, "何も書き込まない"),
        ):
            migration._apply(
                ROOT,
                spec,
                texts,
                migration.plan_migration(texts).outputs,
                write=lambda *_: self.fail("writer was called"),
            )


class ProjectMigrationTest(unittest.TestCase):
    CONFIG = """\
rules:
  root_dirs: [docs/shared]
  patterns:
    target_glob: "**/keep*.md"
specs:
  root_dirs: ["docs/**/design/", docs/plan]
  patterns:
    exclude: [plan, archived/design]
"""
    ORIGINAL = "# A dl-000001\n"
    MIGRATED = "# A<!-- dl-000001 -->\n"

    def setUp(self):
        project = TemporaryDirectory()
        self.addCleanup(project.cleanup)
        self.root = Path(project.name)
        self.config = self.root / ".doc_structure.yaml"
        self.config.write_text(self.CONFIG, encoding="utf-8")

    def document(self, path, text=None):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(self.ORIGINAL if text is None else text, encoding="utf-8")
        return file

    def invoke(self, answer=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            redirect_stdout(stdout),
            redirect_stderr(stderr),
            patch.object(
                migration.sys.stdin, "isatty", return_value=answer is not None
            ),
            patch("builtins.input", side_effect=answer) as prompt,
        ):
            status = migration.main([str(self.root)])
            if answer is None:
                prompt.assert_not_called()
        return status, stdout.getvalue(), stderr.getvalue()

    def test_project_alone_previews_and_applies_only_configured_documents(self):
        included = [
            self.document("docs/design/a.md"),
            self.document("docs/feature/design/b.md", "# B dl-000002\n"),
            self.document("docs/shared/keep.md", "# C dl-000003\n"),
            self.document("docs/shared/plan/keep.md", "# D dl-000004\n"),
        ]
        excluded = [
            self.document("docs/plan/a.md"),
            self.document("docs/feature/archived/design/a.md"),
            self.document("docs/shared/skip.md"),
            self.document("README.md"),
        ]
        for answer in (None, lambda _: ""):
            status, out, err = self.invoke(answer)
            self.assertEqual((status, err), (0, ""))
            self.assertIn("4 文書を検査、4 文書に変更予定", out)
            self.assertNotIn("<!-- dl-", out)
            self.assertNotIn("<!-- dl-", included[0].read_text())

        status, out, err = self.invoke(["d", "y"])
        self.assertEqual((status, err), (0, ""))
        self.assertIn(f"+{self.MIGRATED}", out)
        self.assertIn("適用完了: 4 文書", out)
        self.assertTrue(all("<!-- dl-" in file.read_text() for file in included))
        self.assertTrue(all(file.read_text() == self.ORIGINAL for file in excluded))
        self.assertIn("0 文書に変更予定", self.invoke()[1])

    def checked_documents(self, exclude, paths):
        self.config.write_text(
            f"specs:\n  root_dirs: [docs/]\n  patterns:\n    exclude: [{exclude}]\n",
            encoding="utf-8",
        )
        for number, path in enumerate(paths, 1):
            self.document(path, f"# Sample dl-{number:06d}\n")
        status, out, err = self.invoke()
        self.assertEqual((status, err), (0, ""))
        return out

    def test_exclude_path_matches_whole_directory_names_with_or_without_slash(self):
        paths = [
            "docs/draft/note.md",
            "docs/draft/sub/note.md",
            "docs/drafts/note.md",
            "docs/old-draft/note.md",
            "docs/guide/note.md",
        ]
        for exclude in ("docs/draft", "docs/draft/"):
            with self.subTest(exclude=exclude):
                out = self.checked_documents(exclude, paths)
                self.assertIn("3 文書を検査、3 文書に変更予定", out)

    def test_exclude_name_with_trailing_slash_matches_directory_name(self):
        out = self.checked_documents(
            "plan/", ["docs/plan/a.md", "docs/planning/a.md", "docs/guide/a.md"]
        )
        self.assertIn("2 文書を検査、2 文書に変更予定", out)

    def test_exclude_that_names_no_directory_is_rejected(self):
        self.config.write_text(
            "specs:\n  root_dirs: [docs/]\n  patterns:\n    exclude: [./]\n",
            encoding="utf-8",
        )
        doc = self.document("docs/guide/a.md")
        status, _, error = self.invoke()
        self.assertEqual(status, 1)
        self.assertIn("patterns.exclude", error)
        self.assertEqual(doc.read_text(), self.ORIGINAL)

    def test_missing_or_invalid_config_does_not_fall_back_to_all(self):
        doc = self.document("README.md")
        self.config.unlink()
        self.assertEqual(self.invoke()[0], 1)
        self.config.write_text("specs: [", encoding="utf-8")
        status, _, error = self.invoke()
        self.assertEqual(status, 1)
        self.assertIn("YAML", error)
        self.assertEqual(doc.read_text(), self.ORIGINAL)

    def test_rejects_configuration_or_files_changed_during_confirmation(self):
        doc = self.document("docs/design/a.md")

        def change_config(_):
            self.config.write_text(self.CONFIG.replace("docs/plan", "docs/new"))
            return "y"

        def add_document(_):
            self.document("docs/design/new.md", "# New\n")
            return "y"

        for change in (change_config, add_document):
            self.config.write_text(self.CONFIG)
            status, _, error = self.invoke(change)
            self.assertEqual(status, 1)
            self.assertIn("変わった", error)
            self.assertEqual(doc.read_text(), self.ORIGINAL)


if __name__ == "__main__":
    unittest.main()
