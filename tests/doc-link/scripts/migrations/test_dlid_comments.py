"""移行ステップ `dlid-comments`（セクション ID の新形式への移行）の試験。試験でも既存文書には適用しない。"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS_DIR = Path(__file__).resolve().parents[4] / "plugins" / "doc-link" / "scripts"
ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(SCRIPTS_DIR))

from migrations import Options  # noqa: E402
from migrations import dlid_comments as migration  # noqa: E402

from content_hash import document_content_hash, section_content_hashes, title_value  # noqa: E402


def plan_migration(texts, **kwargs):
    return migration.plan_migration(texts, **kwargs)


class MigrationTest(unittest.TestCase):
    def test_heading_forms_preserve_document_id_crlf_and_existing_comments(self):
        text = (
            "---\r\ndoc_link_id: dl-000001\r\n---\r\n"
            "> ## ATX dl-000002  ### \r\n\r\n"
            "Setext の最初の行\r\n最後の行 DLID-000000000003  \r\n---\r\n\r\n"
            "# Existing <!-- dl-000004 -->\r\n\r\n"
            "```\r\n# Example dl-000005\r\n```\r\n"
        )
        result = plan_migration({"a.md": text})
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
        result = plan_migration({"a.md": text})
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
        result = plan_migration({"a.md": target, "b.md": source})
        # 元の形のリンクは書き換えず、解決できないリンクとして報告もしない。空白付きのアンカーで
        # 書かれたリンクは、同じ見出しを指すように直す
        self.assertEqual(result.outputs["b.md"], "[a](a.md#概要) [b](a.md#手順)\n")
        self.assertFalse(result.issues)

    def test_query_fragment_preserves_query_and_encoded_question_mark(self):
        target = "# A dl-000001\n\n[self](?v=2#a-dl-000001)\n"
        source = (
            "[other](a.md?x=%23&v=1#a-dl-000001)\n\n[file]: a%3Fb.md?v=1#b-dl-000002\n"
        )
        result = plan_migration(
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
        result = plan_migration({"a.md": target, "b.md": source})
        self.assertFalse(result.issues)
        new = title_value(section_content_hashes(result.outputs["a.md"])[0])
        self.assertEqual(result.outputs["b.md"], f'[r]: a.md?v=1#a "{new} dl-000002"\n')

    def test_formal_section_reference_without_a_fragment_updates_the_hash(self):
        target = "---\ndoc_link_id: dl-000001\n---\n# A dl-000002\n"
        old = title_value(section_content_hashes(target)[0])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "a.md").write_text(target, encoding="utf-8")
            (root / "b.md").write_text(
                f'[r]: a.md "{old} dl-000002"\n', encoding="utf-8"
            )
            spec = migration.TargetSpec(key="k", dirs=(".",))
            plan = migration.trial(root, spec).plan
        self.assertFalse(plan.issues)
        new = title_value(section_content_hashes(plan.outputs["a.md"])[0])
        self.assertNotEqual(old, new)
        self.assertEqual(plan.outputs["b.md"], f'[r]: a.md "{new} dl-000002"\n')

    def test_isolate_setext_when_last_line_contains_only_the_id(self):
        bad = "A\ndl-000001\n===\n"
        text = "# Good dl-000002\n\n" + bad + "\n[x](#good-dl-000002)\n"
        result = plan_migration({"a.md": text})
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
        result = plan_migration({"target.md": target, "sub/a.md": text})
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
        actual = plan_migration({"a.md": text}).outputs["a.md"]
        self.assertEqual(
            actual,
            "## [同じ章](#同じ章)<!-- dl-000001 -->\n\n> [a](#同じ章)\n",
        )

    def test_fragment_preserves_mixed_literal_and_encoded_spelling(self):
        source = "# 第一章 dl-000001\n# 第一章 dl-000002\n\n"
        link = "[a](#第%e4%b8%80章-dl-000002)\n"
        result = plan_migration({"a.md": source + link})
        self.assertIn("[a](#第%e4%b8%80章-1)\n", result.outputs["a.md"])
        self.assertFalse(result.issues)

    def test_same_href_links_on_one_line_are_updated_independently(self):
        text = "# A dl-000001\n\n[a](#a-dl-000001) and [a](#a-dl-000001)\n"
        result = plan_migration({"a.md": text})
        self.assertEqual(result.statistics["inline_fragments"], 2)
        self.assertIn("[a](#a) and [a](#a)\n", result.outputs["a.md"])

    def test_explicit_and_unresolvable_anchors_are_not_rewritten(self):
        text = (
            '<a id="a-dl-000001"></a><a name="unchanged"></a>\n\n# A dl-000001\n'
            '# B dl-000002\n\n<a id="b"></a>\n\n'
            "[before](#a-dl-000001) [explicit](#unchanged) [old](#missing) "
            "[after](#b-dl-000002) [becomes_ambiguous](#b)\n"
        )
        result = plan_migration({"a.md": text})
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
        result = plan_migration({"a.md": text})
        self.assertEqual(result.outputs["a.md"], text)
        self.assertEqual(
            [x.reason for x in result.issues], ["fragment_collision_before"]
        )

    def test_ambiguous_fragment_positions_are_reported_without_changes(self):
        target = "# A dl-000001\n"
        source = "[a](a.md&#35;a-dl-000001)\n\n[def]: <a.md&#35;a-dl-000001>\n"
        result = plan_migration({"a.md": target, "b.md": source})
        self.assertEqual(result.outputs["b.md"], source)
        self.assertEqual(
            [(issue.line, issue.reason) for issue in result.issues],
            [(1, "fragment_position"), (3, "fragment_position")],
        )

    def test_shadowed_reference_definitions_remain_intact(self):
        text = (
            "# A dl-000001\n\n[link][ref]\n\n[ref]: #a-dl-000001\n[REF]: #a-dl-000001\n"
        )
        result = plan_migration({"a.md": text})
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
        result = plan_migration({"a.md": target, "b.md": text})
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
        result = plan_migration({"b.md": b, "a.md": a})
        actual_a, actual_b = result.outputs["a.md"], result.outputs["b.md"]
        self.assertIn(
            f"'{title_value(document_content_hash(actual_b))} dl-000002'", actual_a
        )
        self.assertIn(
            f"'{title_value(document_content_hash(actual_a))} dl-000001'", actual_b
        )
        self.assertEqual(result.statistics["title_hashes"], 2)
        self.assertFalse(plan_migration(result.outputs).issues)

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
        result = plan_migration({"a.md": a, "b.md": b, "c.md": c, "d.md": c})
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
        result = plan_migration({"a.md": a, "b.md": b})
        self.assertEqual(result.outputs["b.md"], b)
        self.assertEqual(
            [issue.reason for issue in result.issues], ["formal_target_unresolved"]
        )

    def test_definition_record_with_character_reference_is_not_written(self):
        a = "# A dl-000001\n"
        record = title_value(section_content_hashes(a)[0])
        encoded_record = f"&#{ord(record[0])};{record[1:]}"
        b = f"[link]: a.md#a-dl-000001 '{encoded_record} dl-000001'\n"
        result = plan_migration({"a.md": a, "b.md": b})
        self.assertEqual(result.outputs["b.md"], b.replace("#a-dl-000001", "#a"))
        self.assertEqual([issue.reason for issue in result.issues], ["record_position"])

    def test_trial_token_covers_unchanged_files_and_newly_discovered_files(self):
        original = {"a.md": "# A dl-000001", "b.md": "# B"}
        spec = migration.TargetSpec(key="k", dirs=(".",))

        def token(texts):
            return migration._fingerprint(ROOT, spec, texts, plan_migration(texts), [])

        self.assertNotEqual(token(original), token(original | {"b.md": "# B\n"}))
        self.assertNotEqual(token(original), token(original | {"c.md": ""}))
        self.assertNotEqual(token(original), token({"a.md": original["a.md"]}))

    def test_trial_shows_diff_without_calling_writer_and_apply_rejects_stale_token(
        self,
    ):
        original = {"a.md": "# A dl-000001"}
        spec = migration.TargetSpec(key="k", dirs=(".",))
        with (
            patch.object(migration, "_snapshot", return_value=(original, [], [])),
            patch.object(migration, "_apply") as writer,
        ):
            current = migration.trial(ROOT, spec)
            self.assertEqual(current.summary()["statistics"]["changed_documents"], 1)
            diff = current.detail()["diff"]["a.md"]
            self.assertIn("-# A dl-000001\n\\ No newline", diff)
            self.assertIn("+# A<!-- dl-000001 -->\n", diff)
            with self.assertRaisesRegex(ValueError, "何も書き込まない"):
                migration.apply(ROOT, spec, current.token + "0")
            writer.assert_not_called()
            migration.apply(ROOT, spec, current.token)
            writer.assert_called_once()

    def test_apply_preflight_rejects_a_changed_input_before_writing(self):
        texts = {"a.md": "# A dl-000001\n"}
        spec = migration.TargetSpec(key="k", dirs=(".",))
        with (
            patch.object(
                migration, "_snapshot", return_value=({"a.md": "# A\n"}, [], [])
            ),
            patch.object(migration.document_replace, "replace_document") as writer,
            self.assertRaisesRegex(ValueError, "何も書き込まない"),
        ):
            migration._apply(ROOT, spec, texts, plan_migration(texts).outputs)
        writer.assert_not_called()


class ApplyFailureTest(unittest.TestCase):
    """2 件目で失敗したときの、書いた 1 件目の扱い。"""

    SPEC = migration.TargetSpec(key="k", dirs=(".",))
    ORIGINALS = {"a.md": "# A dl-000001\n", "b.md": "# B dl-000002\n"}

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        for path, text in self.ORIGINALS.items():
            (self.root / path).write_text(text, encoding="utf-8")

    def read(self, path):
        return (self.root / path).read_text(encoding="utf-8")

    def apply_with(self, before_second=lambda: None, on_revert=None):
        """2 件目を書く前に `before_second` を行い、OSError を起こす。`on_revert` は戻す処理の差し替え。"""
        real = migration.document_replace.replace_document
        calls = []

        def replace_document(target, data, **options):
            calls.append(target.name)
            if len(calls) == 2:
                before_second()
                raise OSError("boom")
            if len(calls) > 2 and on_revert is not None:
                on_revert(target, data)
                return
            real(target, data, **options)

        token = migration.trial(self.root, self.SPEC).token
        with (
            patch.object(
                migration.document_replace, "replace_document", replace_document
            ),
            self.assertRaises(ValueError) as caught,
        ):
            migration.apply(self.root, self.SPEC, token)
        return str(caught.exception)

    def test_the_written_document_is_returned_to_the_original(self):
        self.assertEqual(self.apply_with(), "適用を中断: boom")
        for path, text in self.ORIGINALS.items():
            self.assertEqual(self.read(path), text)

    def test_a_document_edited_after_the_write_is_kept_and_reported(self):
        message = self.apply_with(
            before_second=lambda: (self.root / "a.md").write_text("利用者の版\n")
        )
        self.assertIn("要確認: a.md", message)
        self.assertEqual(self.read("a.md"), "利用者の版\n")

    def test_a_document_that_does_not_match_after_the_revert_is_reported(self):
        message = self.apply_with(
            on_revert=lambda target, data: target.write_bytes(data + b"extra")
        )
        self.assertIn("要確認: a.md", message)

    def test_a_document_changed_after_the_trial_is_not_overwritten(self):
        originals, _problems, _warnings = migration._snapshot(self.root, self.SPEC)
        outputs = migration.trial(self.root, self.SPEC).plan.outputs
        (self.root / "a.md").write_text("利用者の版\n", encoding="utf-8")
        with (
            patch.object(migration, "_snapshot", return_value=(originals, [], [])),
            self.assertRaisesRegex(ValueError, "a.md: 試行後に文書が変更された"),
        ):
            migration._apply(self.root, self.SPEC, originals, outputs)
        self.assertEqual(self.read("a.md"), "利用者の版\n")
        self.assertEqual(self.read("b.md"), self.ORIGINALS["b.md"])


class StepTest(unittest.TestCase):
    """入口が呼ぶ `run()`。"""

    SPEC = migration.TargetSpec(key="k", dirs=(".",))

    def run_step(self, write, spec=SPEC, token=None, texts=None):
        texts = {"a.md": "# A dl-000001"} if texts is None else texts
        with (
            patch.object(migration, "_snapshot", return_value=(texts, [], [])),
            patch.object(migration, "_apply") as writer,
        ):
            result = migration.run(ROOT, write, Options(spec=spec, token=token))
        return result, writer

    def test_the_step_is_chosen_not_required_and_needs_a_target(self):
        self.assertEqual(
            (migration.NAME, migration.REQUIRED, migration.NEEDS_TARGET),
            ("dlid-comments", False, True),
        )

    def test_a_trial_reports_the_need_and_a_token_without_writing(self):
        (summary, detail), writer = self.run_step(False)
        self.assertEqual(summary["status"], "needed")
        self.assertTrue(summary["trial_token"])
        self.assertEqual(summary["statistics"]["changed_documents"], 1)
        self.assertIn("a.md", detail["diff"])
        writer.assert_not_called()

    def test_an_apply_with_the_trial_token_writes(self):
        (trial_summary, _), _ = self.run_step(False)
        (summary, _), writer = self.run_step(True, token=trial_summary["trial_token"])
        self.assertEqual(summary["status"], "applied")
        writer.assert_called_once()

    def test_an_apply_without_a_token_or_with_a_stale_one_writes_nothing(self):
        for token, message in ((None, "--trial-token"), ("stale", "何も書き込まない")):
            with self.subTest(token=token):
                with (
                    patch.object(
                        migration, "_snapshot", return_value=({"a.md": "# A"}, [], [])
                    ),
                    patch.object(migration, "_apply") as writer,
                ):
                    with self.assertRaisesRegex(ValueError, message):
                        migration.run(ROOT, True, Options(spec=self.SPEC, token=token))
                    writer.assert_not_called()

    def test_a_run_without_a_target_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "対象指定"):
            migration.run(ROOT, False, Options())

    def test_a_document_that_needs_no_change_is_not_needed(self):
        (summary, _), _ = self.run_step(
            False, texts={"a.md": "# A<!-- dl-000001 -->\n"}
        )
        self.assertEqual(summary["status"], "not_needed")


class SymlinkedProjectRootTest(unittest.TestCase):
    """プロジェクトのパスがシンボリックリンクを含んでいても、文書を読んで移す。"""

    def test_a_project_reached_through_a_symlink_is_read_and_applied(self):
        with tempfile.TemporaryDirectory() as tmp:
            real = Path(tmp).resolve() / "real"
            (real / "docs").mkdir(parents=True)
            (real / "docs" / "a.md").write_text("# A dl-000001\n", encoding="utf-8")
            link = Path(tmp).resolve() / "link"
            link.symlink_to(real, target_is_directory=True)
            spec = migration.TargetSpec(key="k", dirs=("docs",))

            trial = migration.trial(link, spec)
            self.assertEqual(trial.problems, [])
            self.assertEqual(len(trial.originals), 1)
            self.assertTrue(trial.changed)

            migration.apply(link, spec, trial.token)
            self.assertEqual(
                (real / "docs" / "a.md").read_text(encoding="utf-8"),
                "# A<!-- dl-000001 -->\n",
            )

    def test_the_apply_puts_its_temp_file_under_its_own_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "a.md").write_text("# A dl-000001\n", encoding="utf-8")
            spec = migration.TargetSpec(key="k", dirs=(".",))
            real_replace = os.replace
            sources = []

            def recording(source, destination):
                sources.append(Path(source))
                real_replace(source, destination)

            with patch("document_replace.os.replace", recording):
                migration.apply(root, spec, migration.trial(root, spec).token)
            self.assertEqual(
                [path.parent for path in sources],
                [root / ".temp" / "doc-link" / "migrate"],
            )


class UntouchedDocumentTest(unittest.TestCase):
    """移せない文書・対象に無い文書へのリンクは、書き換えずに報告する。"""

    def issues(self, result):
        return [(issue.path, issue.reason) for issue in result.issues]

    def test_a_bom_or_an_unclosed_frontmatter_is_reported_and_left_as_it_is(self):
        texts = {
            "bom.md": "\ufeff---\ndoc_link_id: dl-000001\n---\n# A dl-000002\n",
            "ok.md": "# C dl-000005\n",
            "open.md": "---\ndoc_link_id: dl-000003\n# B dl-000004\n",
        }
        result = plan_migration(texts)
        self.assertEqual(result.outputs, {**texts, "ok.md": "# C<!-- dl-000005 -->\n"})
        self.assertEqual(
            self.issues(result),
            [
                ("bom.md", "frontmatter_unrecognized"),
                ("open.md", "frontmatter_unrecognized"),
            ],
        )

    def test_links_to_documents_outside_the_target_are_reported_and_kept(self):
        text = (
            "# A dl-000001\n\n[x](other.md#b-dl-000002)\n\n[r][r]\n\n"
            '[r]: other.md "0123456789ab dl-000003"\n'
        )
        result = plan_migration({"a.md": text})
        self.assertEqual(
            result.outputs["a.md"], text.replace("A dl-000001", "A<!-- dl-000001 -->")
        )
        self.assertEqual(
            self.issues(result), [("a.md", "target_not_selected_or_missing")] * 2
        )

    def test_a_fragment_of_a_file_that_is_not_markdown_is_ignored(self):
        text = "# A dl-000001\n\n[x](page.html#b-dl-000002)\n"
        result = plan_migration({"a.md": text})
        self.assertIn("[x](page.html#b-dl-000002)", result.outputs["a.md"])
        self.assertFalse(result.issues)

    def test_spaces_before_the_destination_and_encoded_letters_are_kept(self):
        text = "# 概要 dl-000001\n\n[a](  #%E6%A6%82要-dl-000001 )\n"
        result = plan_migration({"a.md": text})
        self.assertFalse(result.issues)
        self.assertIn("[a](  #%E6%A6%82要 )", result.outputs["a.md"])

    def test_an_explicit_anchor_in_an_html_block_is_not_rewritten(self):
        text = '# A dl-000001\n\n<div><a id="a-dl-000001"></a></div>\n\n[x](#a-dl-000001)\n'
        result = plan_migration({"a.md": text})
        self.assertIn("[x](#a-dl-000001)", result.outputs["a.md"])
        self.assertEqual(self.issues(result), [("a.md", "fragment_collision_before")])


class UnreadableTargetTest(unittest.TestCase):
    """対象に読めない文書があるときは、試行で報告し、適用しない。"""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "project"
        self.root.mkdir()
        self.outside = Path(temporary.name) / "outside.md"
        self.outside.write_text("# X dl-000009\n", encoding="utf-8")
        (self.root / "a.md").write_text("# A dl-000001\n", encoding="utf-8")

    def assert_reported_and_nothing_is_written(self, name, reason):
        spec = migration.TargetSpec(key="k", dirs=(".",), follow_symlinks=True)
        trial = migration.trial(self.root, spec)
        self.assertEqual([(p.path, p.reason) for p in trial.problems], [(name, reason)])
        with self.assertRaisesRegex(ValueError, "何も書き込まない"):
            migration.apply(self.root, spec, trial.token)
        self.assertEqual((self.root / "a.md").read_text("utf-8"), "# A dl-000001\n")
        self.assertEqual(self.outside.read_text("utf-8"), "# X dl-000009\n")

    def test_a_document_that_is_not_utf8(self):
        (self.root / "b.md").write_bytes(b"# \xff dl-000002\n")
        self.assert_reported_and_nothing_is_written("b.md", "unreadable")

    def test_a_link_to_a_document_outside_the_project(self):
        (self.root / "b.md").symlink_to(self.outside)
        self.assert_reported_and_nothing_is_written("b.md", "outside_root")


if __name__ == "__main__":
    unittest.main()
