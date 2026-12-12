import re
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILL_DIR = PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "find-referrers"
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
        self.assertEqual(keys["name"], "find-referrers")
        self.assertRegex(keys["description"], r"[ぁ-んァ-ヶ一-龠]")

    def test_runs_in_the_parent_context(self):
        keys = {line.split(":", 1)[0] for line in self.frontmatter}
        self.assertNotIn("context", keys)
        self.assertNotIn("agent", keys)

    def test_declares_scope_and_does_not_call_itself(self):
        self.assertIn(
            "このスキルは参照している箇所の照会のみを行う。親が依頼している他の作業を引き継いではならない",
            self.body,
        )
        self.assertIn("自身を Skill ツールで呼ばない", self.body)

    def test_does_not_refer_to_development_documents(self):
        for needle in ("docs/specs", "docs/rules", "DES-", "REQ-", "ADR-", "D-0"):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, self.text)

    def test_code_blocks_only_call_the_entry_script_with_the_dlids(self):
        blocks = code_blocks(self.body)
        self.assertEqual(len(blocks), 1)
        (line,) = blocks[0].strip().splitlines()
        self.assertTrue(line.startswith(COMMAND_PREFIX), line)
        script = line[len(COMMAND_PREFIX) :].split('"', 1)[0]
        self.assertEqual(script, "find_referrers.py")
        self.assertTrue((SKILL_DIR / "scripts" / script).is_file())
        self.assertTrue((SKILL_DIR / "scripts" / f"{script}.lock").is_file())
        self.assertIn("--dlids", line)

    def test_states_it_writes_and_reads_only_what_it_should(self):
        self.assertIn("何も書き込まない", self.body)
        self.assertIn("ToC と管理状態は読まない", self.body)
        self.assertIn("漏れの判定は、呼び出し元が行う", self.body)

    def test_explains_what_is_and_is_not_counted(self):
        self.assertIn("ラベルは問わず", self.body)
        self.assertIn("照合は完全一致である", self.body)
        self.assertIn("走査した範囲（`scope`）に無いことだけを示す", self.body)

    def test_does_not_ask_the_user(self):
        self.assertNotIn("AskUserQuestion", self.body)
        self.assertNotIn("$ARGUMENTS", self.body)


if __name__ == "__main__":
    unittest.main()
