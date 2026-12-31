import re
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILL_DIR = PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "update-links"
SKILL_MD = SKILL_DIR / "SKILL.md"
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))

import link_rewrite_plan  # noqa: E402

COMMAND_PREFIX = 'uv run --locked "${CLAUDE_SKILL_DIR}/scripts/'


def split_frontmatter(text):
    lines = text.split("\n")
    assert lines[0] == "---", "frontmatter で始まらない"
    end = lines.index("---", 1)
    return lines[1:end], "\n".join(lines[end + 1 :])


def code_blocks(body):
    return re.findall(r"```[^\n]*\n(.*?)```", body, flags=re.DOTALL)


class SkillMdTest(unittest.TestCase):
    def setUp(self):
        self.text = SKILL_MD.read_text(encoding="utf-8")
        self.frontmatter, self.body = split_frontmatter(self.text)

    def test_frontmatter_has_name_and_description(self):
        keys = {
            line.split(":", 1)[0]: line.split(":", 1)[1].strip()
            for line in self.frontmatter
        }
        self.assertEqual(keys["name"], "update-links")
        self.assertTrue(keys["description"])
        self.assertRegex(keys["description"], r"[ぁ-んァ-ヶ一-龠]")

    def test_runs_in_the_parent_context(self):
        keys = {line.split(":", 1)[0] for line in self.frontmatter}
        self.assertNotIn("context", keys)
        self.assertNotIn("agent", keys)
        self.assertNotIn("context: fork", self.text)

    def test_declares_scope_and_does_not_call_itself(self):
        self.assertIn(
            "このスキルは参照の書き直しのみを行う。親が依頼している他の作業を引き継いではならない",
            self.body,
        )
        self.assertIn("自身を Skill ツールで呼ばない", self.body)

    def test_does_not_refer_to_development_documents(self):
        for needle in ("docs/specs", "docs/rules", "DES-", "REQ-", "ADR-", "D-0"):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, self.text)

    def test_code_blocks_only_call_the_entry_script(self):
        blocks = code_blocks(self.body)
        self.assertTrue(blocks)
        for block in blocks:
            for line in block.strip().splitlines():
                with self.subTest(line=line):
                    self.assertTrue(line.startswith(COMMAND_PREFIX), line)
                    script = line[len(COMMAND_PREFIX) :].split('"', 1)[0]
                    self.assertTrue((SKILL_DIR / "scripts" / script).is_file(), script)

    def test_the_launch_is_the_approval(self):
        self.assertIn("起動を書き込みの承認とし", self.body)
        self.assertIn("書き込みの前に利用者へ確認しない", self.body)
        self.assertNotIn("AskUserQuestion", self.body)

    def test_the_counts_are_reported(self):
        for item in ("`rewritten`", "`returned`", "`returned_by_reason`"):
            self.assertIn(item, self.body)
        self.assertIn("必ず報告に含める", self.body)

    def test_the_items_that_identify_a_rewritten_definition_are_stated(self):
        start = self.body.index("書き直したものは、明細ファイルの `rewritten` にある")
        stated = self.body[start : self.body.index("\n- ", start)]
        for item in (
            "source_path",
            "line",
            "label",
            "target_before",
            "target_after",
            "title",
            "resolved_path",
        ):
            with self.subTest(item=item):
                self.assertIn(f"`{item}`", stated)

    def test_later_definitions_of_a_label_are_reported_with_their_place(self):
        (line,) = [
            line
            for line in self.body.splitlines()
            if line.startswith("- `duplicate_definitions`")
        ]
        for item in ("`source_path`", "`line`", "`label`"):
            self.assertIn(item, line)

    def test_returned_references_are_left_to_the_caller(self):
        for words in (
            "返した参照を、このスキルの中で直さない",
            "承認された分だけを直す",
            "利用者に確認できない文脈では、直さずに一覧を報告する",
            "DLID の重複（`target_duplicated`）は、分けて案内する",
        ):
            self.assertIn(words, self.body)

    def test_other_skills_are_not_launched_and_the_index_is_only_mentioned(self):
        self.assertIn("このスキルからは起動しない", self.body)
        self.assertIn("索引の更新", self.body)

    def test_the_title_does_not_mean_the_contents_were_compared(self):
        self.assertIn("内容が合っていることを確かめたという意味は持たない", self.body)

    def test_every_exit_code_has_its_handling(self):
        for code in range(6):
            self.assertIn(f"- 終了コードが {code} のときは、", self.body)

    def test_every_reason_is_explained(self):
        for name, reason in vars(link_rewrite_plan).items():
            if name.startswith("REASON_"):
                with self.subTest(reason=reason):
                    self.assertIn(f"| `{reason}`", self.body)

    def test_arguments_are_only_key_and_target_spec(self):
        self.assertIn("ToC 識別キーと Index 対象指定だけ", self.body)
        self.assertNotIn("$ARGUMENTS", self.body)


if __name__ == "__main__":
    unittest.main()
