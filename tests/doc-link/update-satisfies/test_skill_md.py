import re
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[3] / "plugins" / "doc-link"
SKILL_DIR = PLUGIN / "skills" / "update-satisfies"

COMMAND_PREFIX = 'uv run --locked "${CLAUDE_SKILL_DIR}/scripts/'


class SkillMdTest(unittest.TestCase):
    def setUp(self):
        self.text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        _, frontmatter, self.body = self.text.split("---\n", 2)
        self.keys = {
            line.split(":", 1)[0]: line.split(":", 1)[1].strip()
            for line in frontmatter.splitlines()
        }

    def assert_stated(self, *sentences):
        for sentence in sentences:
            with self.subTest(sentence=sentence):
                self.assertIn(sentence, self.body)

    def test_frontmatter_runs_in_the_parent_context(self):
        self.assertEqual(self.keys["name"], "update-satisfies")
        self.assertEqual(set(self.keys), {"name", "description", "argument-hint"})

    def test_every_option_is_shown_and_explained(self):
        for option in (
            "--set",
            "--set-unconfirmed",
            "--clear",
            "--confirm",
            "--requests-file",
        ):
            with self.subTest(option=option):
                self.assertRegex(self.keys["argument-hint"], rf"{option} <")
                self.assertRegex(self.body, rf"\n- `{option} <")
                # 呼び出しの例に無いと、受け取った引数を script に渡し忘れる
                self.assertRegex(self.body, rf"\{{受け取った [^}}]*{option}[・ ]")

    def test_the_description_tells_the_similar_skills_apart(self):
        for skill in ("check-satisfies", "get-satisfies", "update-links", "embed-dlid"):
            with self.subTest(skill=skill):
                self.assertIn(skill, self.keys["description"])
        self.assertIn("書き込む", self.keys["description"])

    def test_declares_scope_and_does_not_call_itself(self):
        self.assert_stated(
            "このスキルは充足の宣言の書き込みのみを行う",
            "自身を Skill ツールで呼ばない",
            "このスキルからは起動しない",
        )

    def test_does_not_refer_to_development_documents(self):
        for needle in ("docs/specs", "docs/rules", "DES-", "REQ-", "ADR-", "FR-0"):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, self.text)

    def test_every_named_skill_exists(self):
        # 名前の形（小文字とハイフン）をした語のうち、SKILL の動詞で始まるもの
        names = re.findall(
            r"\b(?:get|read|resolve|list|find|check|update|index|embed)-[a-z-]+",
            self.text,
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
        self.assertEqual(script, "update_satisfies.py")
        self.assertTrue((SKILL_DIR / "scripts" / script).is_file())
        self.assertTrue((SKILL_DIR / "scripts" / f"{script}.lock").is_file())

    def test_the_launch_is_the_approval(self):
        self.assert_stated("起動を書き込みの承認とし、書き込みの前に利用者へ確認しない")
        self.assertNotIn("AskUserQuestion", self.body)

    def test_the_caller_decides_what_is_satisfied(self):
        self.assert_stated(
            "何を満たすかは、呼び出し元が決める",
            "満たしているかを判断せず、満たす先の候補も示さない",
        )

    def test_set_replaces_the_whole_declaration(self):
        self.assert_stated(
            "並べなかった満たす先は消える",
            "1 つ足すときも、残すものを全部並べる。今の並びは `get-satisfies` で得る",
            "既にある確認の記録は、満たす先の内容が変わっていても変えない",
        )

    def test_a_record_means_that_both_sections_were_read(self):
        self.assert_stated(
            "満たす先と、それを満たす節の両方を読む",
            "`--confirm` には、読んで確かめた満たす先だけを渡す",
            "読まずにまとめて渡さない",
            "読んでいない対応は、`--set-unconfirmed` で書く",
            "未確認の満たす先がある節に、`--set` を使わない",
        )

    def test_every_exit_code_has_its_handling(self):
        for code in range(6):
            self.assert_stated(f"- 終了コードが {code} のときは、")

    def test_a_document_that_was_not_reverted_is_to_be_checked(self):
        self.assert_stated("false の文書は、内容を確かめるように伝える")

    def test_the_states_and_the_deletion_of_the_result_file(self):
        self.assert_stated(
            "`completed` なら",
            "`in_progress` なら",
            "使い終えたら、呼び出し元が削除する",
        )


if __name__ == "__main__":
    unittest.main()
