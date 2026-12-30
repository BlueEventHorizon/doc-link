import re
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILL_DIR = PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "migrate"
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
        self.keys = {
            line.split(":", 1)[0]: line.split(":", 1)[1].strip()
            for line in self.frontmatter
        }

    def test_frontmatter_has_name_and_description(self):
        self.assertEqual(self.keys["name"], "migrate")
        self.assertTrue(self.keys["description"])
        self.assertRegex(self.keys["description"], r"[ぁ-んァ-ヶ一-龠]")

    def test_is_hidden_from_the_user_and_started_by_the_model(self):
        self.assertEqual(self.keys["user-invocable"], "false")
        self.assertNotIn("disable-model-invocation", self.keys)

    def test_runs_in_the_parent_context(self):
        self.assertNotIn("context", self.keys)
        self.assertNotIn("agent", self.keys)
        self.assertNotIn("context: fork", self.text)

    def test_declares_scope_and_does_not_call_itself(self):
        self.assertIn(
            "このスキルは移行のみを行う。親が依頼している他の作業を引き継いではならない",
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

    def test_asks_before_starting_and_again_before_applying(self):
        self.assertEqual(self.body.count("AskUserQuestion"), 2)
        start = self.body.index("## 起動の前に確認する")
        trial = self.body.index("### 1. 試行する")
        self.assertLess(start, self.body.index("AskUserQuestion"))
        self.assertLess(self.body.index("AskUserQuestion"), trial)

    def test_applying_needs_the_trial_token(self):
        self.assertIn("--trial-token", self.body)
        self.assertIn("--apply", self.body)

    def test_names_every_registered_step(self):
        import sys

        sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))
        from migrations import registry

        for name in registry.names():
            with self.subTest(step=name):
                self.assertIn(f"`{name}`", self.body)

    def test_the_flow_after_applying_rewrites_before_the_index_is_built(self):
        after = self.body[self.body.index("`dlid-comments` を適用したときは") :]
        order = [
            after.index(words)
            for words in (
                "`check-links`",
                "`update-links`",
                "返された参照",
                "`index-dlid`",
            )
        ]
        self.assertEqual(order, sorted(order))

    def test_arguments_are_only_steps_and_target_spec(self):
        self.assertNotIn("$ARGUMENTS", self.body)


if __name__ == "__main__":
    unittest.main()
