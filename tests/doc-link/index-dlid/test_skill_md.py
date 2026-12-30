import re
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILL_DIR = PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "index-dlid"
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
        self.assertEqual(keys["name"], "index-dlid")
        self.assertTrue(keys["description"])
        self.assertRegex(keys["description"], r"[ぁ-んァ-ヶ一-龠]")

    def test_runs_in_the_parent_context(self):
        keys = {line.split(":", 1)[0] for line in self.frontmatter}
        self.assertNotIn("context", keys)
        self.assertNotIn("agent", keys)
        self.assertNotIn("context: fork", self.text)

    def test_declares_scope_and_does_not_call_itself(self):
        self.assertIn(
            "このスキルは DLID 索引の構築・更新のみを行う。親が依頼している他の作業を引き継いではならない",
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

    def test_says_it_does_not_read_the_toc(self):
        self.assertIn("ToC を読まない", self.body)

    def test_does_not_ask_the_user(self):
        self.assertNotIn("AskUserQuestion", self.body)

    def test_arguments_are_only_key_and_target_spec(self):
        self.assertIn("ToC 識別キーと Index 対象指定だけ", self.body)
        self.assertNotIn("$ARGUMENTS", self.body)

    def test_tells_the_human_when_the_scope_is_changed(self):
        # 同じキーの文書スコープを違う指定で置き換えたとき、親が人間の利用者へ伝える
        self.assertIn("`scope_changed`", self.body)
        self.assertIn("人間の利用者へ伝える", self.body)
        self.assertIn("再構築が要りうる", self.body)

    def test_the_steps_before_the_build_are_rewrite_then_returned_references(self):
        steps = self.body[self.body.index("### 0. ") : self.body.index("### 1. ")]
        lines = [line for line in steps.splitlines() if line[:3] in ("3. ", "4. ")]
        rewrite, returned = lines
        self.assertLess(steps.index("2. `check-links`"), steps.index(rewrite))
        self.assertIn("`update-links` を起動する", rewrite)
        self.assertIn("利用者には確認しない", rewrite)
        self.assertIn("書き直した件数", rewrite)
        for words in (
            "承認された分だけを直す",
            "利用者に確認できない文脈では、直さずに",
            "先に重複を直す",
        ):
            self.assertIn(words, returned)

    def test_document_errors_and_what_could_not_be_read_are_reported(self):
        for item, fields in (
            ("duplicate_definitions", ("`source_path`", "`line`", "`label`")),
            ("unverified_links", ("`source_path`", "`line`", "`reason`")),
            ("unsearched_documents", ("`path`", "`reason`")),
            ("unreadable_scopes", ("`key`", "`reason`")),
        ):
            with self.subTest(item=item):
                (line,) = [
                    line
                    for line in self.body.splitlines()
                    if line.startswith(f"  - `{item}`")
                ]
                for field in fields:
                    self.assertIn(field, line)


if __name__ == "__main__":
    unittest.main()
