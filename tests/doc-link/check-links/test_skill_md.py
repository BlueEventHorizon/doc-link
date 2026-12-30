import re
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILL_DIR = PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "check-links"
SKILL_MD = SKILL_DIR / "SKILL.md"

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
        self.assertEqual(keys["name"], "check-links")
        self.assertTrue(keys["description"])
        self.assertRegex(keys["description"], r"[ぁ-んァ-ヶ一-龠]")

    def test_runs_in_the_parent_context(self):
        keys = {line.split(":", 1)[0] for line in self.frontmatter}
        self.assertNotIn("context", keys)
        self.assertNotIn("agent", keys)
        self.assertNotIn("context: fork", self.text)

    def test_declares_scope_and_does_not_call_itself(self):
        self.assertIn(
            "このスキルは参照の検査のみを行う。親が依頼している他の作業を引き継いではならない",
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

    def test_states_that_it_writes_nothing_and_reports_the_value_to_write(self):
        self.assertIn("何も書き込まない", self.body)
        self.assertIn("suggested_title", self.body)
        self.assertIn("suggested_title_unavailable_reason", self.body)

    def test_the_handling_is_rewrite_then_returned_references_then_index(self):
        handling = self.body[self.body.index("### 3. ") :]
        order = [handling.index(f"\n{number}. ") for number in (1, 2, 3)]
        self.assertEqual(order, sorted(order))
        rewrite, returned, index = (
            handling[start:end] for start, end in zip(order, [*order[1:], None])
        )
        self.assertIn("`update-links` を起動する", rewrite)
        self.assertIn("利用者には確認しない", rewrite)
        self.assertNotIn("承認された", rewrite)
        self.assertIn("承認された分だけを直す", returned)
        self.assertIn("索引の構築", index)

    def test_later_definitions_of_a_label_are_reported_with_their_place(self):
        (line,) = [
            line for line in self.body.splitlines() if "`duplicate_definitions`" in line
        ]
        for item in ("`source_path`", "`line`", "`label`"):
            self.assertIn(item, line)

    def test_does_not_ask_the_user(self):
        self.assertNotIn("AskUserQuestion", self.body)

    def test_arguments_are_only_key_and_target_spec(self):
        self.assertIn("ToC 識別キーと Index 対象指定だけ", self.body)
        self.assertNotIn("$ARGUMENTS", self.body)


if __name__ == "__main__":
    unittest.main()
