import re
import sys
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[3] / "plugins" / "doc-link"
SKILL_DIR = PLUGIN / "skills" / "read-sections"
sys.path.insert(0, str(PLUGIN / "scripts"))

from satisfies import DOCUMENT_ID, FAULT_KINDS, NOT_SECTION  # noqa: E402
from section_lookup import RESULT_DUPLICATED, RESULT_NOT_FOUND  # noqa: E402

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
        self.assertEqual(self.keys["name"], "read-sections")
        self.assertEqual(set(self.keys), {"name", "description", "argument-hint"})

    def test_every_option_is_shown_and_explained(self):
        for option in ("--dlids", "--dlids-file", "--satisfied", "--paths-only"):
            with self.subTest(option=option):
                self.assertRegex(self.keys["argument-hint"], rf"{option}(?![\w-])")
                self.assertRegex(self.body, rf"\n *- `{option}`|`{option} <")

    def test_the_description_tells_the_similar_skills_apart(self):
        for skill in ("get-satisfies", "resolve-dlid", "list-sections"):
            with self.subTest(skill=skill):
                self.assertIn(skill, self.keys["description"])
        self.assertIn("find-referrers", self.keys["description"])

    def test_declares_scope_and_does_not_call_itself(self):
        self.assertIn("このスキルは節の内容の取り出しのみを行う", self.body)
        self.assertIn("自身を Skill ツールで呼ばない", self.body)

    def test_does_not_refer_to_development_documents(self):
        for needle in ("docs/specs", "docs/rules", "DES-", "REQ-", "ADR-", "FR-0"):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, self.text)

    def test_every_named_skill_exists(self):
        # 名前の形（小文字とハイフン）をした語のうち、SKILL の動詞で始まるもの
        names = re.findall(
            r"\b(?:get|read|resolve|list|find|check|update|index)-[a-z-]+", self.text
        )
        self.assertTrue(names)
        for name in set(names):
            with self.subTest(name=name):
                self.assertTrue((PLUGIN / "skills" / name / "SKILL.md").is_file())

    def test_code_block_only_calls_the_entry_script(self):
        (block,) = re.findall(r"```[^\n]*\n(.*?)```", self.body, flags=re.DOTALL)
        (line,) = block.strip().splitlines()
        self.assertTrue(line.startswith(COMMAND_PREFIX), line)
        script = line[len(COMMAND_PREFIX) :].split('"', 1)[0]
        self.assertEqual(script, "read_sections.py")
        self.assertTrue((SKILL_DIR / "scripts" / script).is_file())
        self.assertTrue((SKILL_DIR / "scripts" / f"{script}.lock").is_file())

    def test_states_what_it_does_not_do_and_that_no_index_is_needed(self):
        self.assertIn("何も書き込まない", self.body)
        self.assertIn("索引は要らない", self.body)
        self.assertIn("原文を要約・整形しない", self.body)

    def test_the_caller_deletes_the_result_file(self):
        self.assertIn("使い終えたら、呼び出し元が削除する", self.body)

    def test_the_table_has_every_reason(self):
        _header, *reasons = re.findall(r"^\| `(\w+)` ", self.body, flags=re.MULTILINE)
        self.assertEqual(
            sorted(reasons),
            sorted(
                [
                    RESULT_NOT_FOUND,
                    RESULT_DUPLICATED,
                    NOT_SECTION,
                    DOCUMENT_ID,
                    *FAULT_KINDS,
                ]
            ),
        )


if __name__ == "__main__":
    unittest.main()
