import re
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILL_DIR = PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "list-sections"

COMMAND_PREFIX = 'uv run --locked "${CLAUDE_SKILL_DIR}/scripts/'


class SkillMdTest(unittest.TestCase):
    def setUp(self):
        self.text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        _, frontmatter, self.body = self.text.split("---\n", 2)
        self.keys = {
            line.split(":", 1)[0]: line.split(":", 1)[1].strip()
            for line in frontmatter.splitlines()
        }

    def test_frontmatter_runs_in_the_parent_context(self):
        self.assertEqual(self.keys["name"], "list-sections")
        self.assertEqual(set(self.keys), {"name", "description", "argument-hint"})

    def test_the_hint_shows_every_way_to_name_documents(self):
        for option in ("--documents ", "--documents-file "):
            with self.subTest(option=option):
                self.assertIn(option, self.keys["argument-hint"])

    def test_declares_scope_and_does_not_call_itself(self):
        self.assertIn("このスキルは節と直書きの照会のみを行う", self.body)
        self.assertIn("自身を Skill ツールで呼ばない", self.body)

    def test_does_not_refer_to_development_documents(self):
        for needle in ("docs/specs", "docs/rules", "DES-", "REQ-", "ADR-", "FR-0"):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, self.text)

    def test_code_block_only_calls_the_entry_script(self):
        (block,) = re.findall(r"```[^\n]*\n(.*?)```", self.body, flags=re.DOTALL)
        (line,) = block.strip().splitlines()
        self.assertTrue(line.startswith(COMMAND_PREFIX), line)
        script = line[len(COMMAND_PREFIX) :].split('"', 1)[0]
        self.assertTrue((SKILL_DIR / "scripts" / script).is_file())
        self.assertTrue((SKILL_DIR / "scripts" / f"{script}.lock").is_file())

    def test_states_what_it_does_not_do(self):
        self.assertIn("何も書き込まない", self.body)
        self.assertIn("ToC は読まない", self.body)
        self.assertIn("明細ファイルの全体を読み込まない", self.body)
        self.assertIn("判定は、呼び出し元が行う", self.body)


if __name__ == "__main__":
    unittest.main()
