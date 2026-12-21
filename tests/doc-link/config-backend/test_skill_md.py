import re
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILL_DIR = PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "config-backend"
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
        self.assertEqual(keys["name"], "config-backend")
        self.assertTrue(keys["description"])
        self.assertRegex(keys["description"], r"[ぁ-んァ-ヶ一-龠]")

    def test_runs_in_the_parent_context(self):
        keys = {line.split(":", 1)[0] for line in self.frontmatter}
        self.assertNotIn("context", keys)
        self.assertNotIn("agent", keys)
        self.assertNotIn("context: fork", self.text)

    def test_declares_scope_and_does_not_call_itself(self):
        self.assertIn(
            "このスキルは検索基盤の強制スイッチと DLID の発行形式とシンボリックリンクの扱いの設定の読み書きのみを行う。親が依頼している他の作業を引き継いではならない",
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

    def test_passes_the_project_root_and_only_the_setting_arguments(self):
        self.assertIn('--project-root "${CLAUDE_PROJECT_DIR}"', self.body)
        self.assertIn(
            "任意の `--backend`（`auto` か `toc`）と、任意の `--dlid-format`（`short` か `long`）と、任意の `--symlinks`（`skip` か `follow`）だけ",
            self.body,
        )
        self.assertNotIn("$ARGUMENTS", self.body)

    def test_does_not_ask_the_user_and_leaves_the_confirmation_to_the_caller(self):
        self.assertNotIn("AskUserQuestion", self.body)
        self.assertIn(
            "利用者に確認せず、渡された値を書き込みの指示として扱う", self.body
        )

    def test_conveys_the_notice_as_it_is(self):
        self.assertIn("`notice` をそのまま伝える", self.body)


if __name__ == "__main__":
    unittest.main()
