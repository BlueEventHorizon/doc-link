import re
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILL_DIR = PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "issue-dlid"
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
        self.assertEqual(keys["name"], "issue-dlid")
        self.assertRegex(keys["description"], r"[ぁ-んァ-ヶ一-龠]")

    def test_runs_in_the_parent_context(self):
        keys = {line.split(":", 1)[0] for line in self.frontmatter}
        self.assertNotIn("context", keys)
        self.assertNotIn("agent", keys)

    def test_declares_scope_and_does_not_call_itself(self):
        self.assertIn(
            "このスキルは DLID の発行のみを行う。親が依頼している他の作業を引き継いではならない",
            self.body,
        )
        self.assertIn("自身を Skill ツールで呼ばない", self.body)

    def test_does_not_refer_to_development_documents(self):
        for needle in ("docs/specs", "docs/rules", "DES-", "REQ-", "ADR-", "D-0"):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, self.text)

    def test_code_blocks_only_call_the_entry_script_with_the_count(self):
        blocks = code_blocks(self.body)
        self.assertEqual(len(blocks), 1)
        (line,) = blocks[0].strip().splitlines()
        self.assertTrue(line.startswith(COMMAND_PREFIX), line)
        script = line[len(COMMAND_PREFIX) :].split('"', 1)[0]
        self.assertEqual(script, "issue_dlid.py")
        self.assertTrue((SKILL_DIR / "scripts" / script).is_file())
        self.assertIn("--count", line)

    def test_states_it_writes_nothing_and_the_caller_writes(self):
        self.assertIn("何も書き込まない", self.body)
        self.assertIn("書くのは、呼び出し元", self.body)
        self.assertIn("1 つの値は、1 か所にだけ書く", self.body)

    def test_states_what_it_collates_with_and_that_no_record_is_needed(self):
        for text in ("\n".join(self.frontmatter), self.body):
            self.assertIn("プロジェクトルートの下の Markdown", text)
        self.assertIn("文書スコープの記録は要らない", self.body)
        self.assertIn("渡しても結果は変わらない", self.body)
        for needle in ("読む範囲", "先に `embed-dlid`"):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, self.text)

    def test_asks_for_the_count_at_once_and_never_numbers_by_hand(self):
        self.assertIn("まとめて 1 回で受け取る", self.body)
        self.assertIn("DLID を手で採番しない", self.body)

    def test_the_flow_after_writing_rewrites_before_the_index_is_built(self):
        (line,) = [line for line in self.body.splitlines() if "いつもの流れ" in line]
        order = [
            line.index(words)
            for words in (
                "`check-links`",
                "`update-links`",
                "返された参照の確認",
                "`index-dlid`",
            )
        ]
        self.assertEqual(order, sorted(order))

    def test_does_not_ask_the_user(self):
        self.assertNotIn("AskUserQuestion", self.body)
        self.assertNotIn("$ARGUMENTS", self.body)


if __name__ == "__main__":
    unittest.main()
