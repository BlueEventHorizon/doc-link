import re
import sys
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[3] / "plugins" / "doc-link"
SKILL_DIR = PLUGIN / "skills" / "check-satisfies"
sys.path.insert(0, str(SKILL_DIR / "scripts"))
sys.path.insert(0, str(PLUGIN / "scripts"))

from named_documents import REASONS  # noqa: E402
from satisfies_trace import ERROR_KINDS  # noqa: E402

COMMAND_PREFIX = 'uv run --locked "${CLAUDE_SKILL_DIR}/scripts/'


class SkillMdTest(unittest.TestCase):
    def setUp(self):
        self.text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        _, frontmatter, self.body = self.text.split("---\n", 2)
        self.keys = {
            line.split(":", 1)[0]: line.split(":", 1)[1].strip()
            for line in frontmatter.splitlines()
        }

    def table(self, name):
        """見出しの列が `name` の表の、1 列目の値。"""
        (rows,) = re.findall(
            rf"^\| `{name}` .*\n\|[ |-]+\n((?:\|.*\n)+)", self.body, flags=re.MULTILINE
        )
        return re.findall(r"^\| `(\w+)` ", rows, flags=re.MULTILINE)

    def test_frontmatter_runs_in_the_parent_context(self):
        self.assertEqual(self.keys["name"], "check-satisfies")
        self.assertEqual(set(self.keys), {"name", "description", "argument-hint"})

    def test_the_hint_shows_every_way_to_name_documents(self):
        for option in ("--documents ", "--documents-file "):
            with self.subTest(option=option):
                self.assertIn(option, self.keys["argument-hint"])

    def test_the_description_tells_the_similar_skills_apart(self):
        for skill in ("check-links", "check-impact", "list-sections", "get-satisfies"):
            with self.subTest(skill=skill):
                self.assertIn(skill, self.keys["description"])

    def test_declares_scope_and_does_not_call_itself(self):
        self.assertIn("このスキルは対応の照会のみを行う", self.body)
        self.assertIn("自身を Skill ツールで呼ばない", self.body)

    def test_does_not_refer_to_development_documents(self):
        for needle in ("docs/specs", "docs/rules", "DES-", "REQ-", "ADR-", "FR-0"):
            with self.subTest(needle=needle):
                self.assertNotIn(needle, self.text)

    def test_every_named_skill_exists(self):
        # 名前の形（小文字とハイフン）をした語のうち、SKILL の動詞で始まるもの。記録を更新する `update-satisfies` は、
        # 名前が正しいことだけを確かめる（実在は、その SKILL のテストが確かめる）
        names = set(
            re.findall(
                r"\b(?:get|read|resolve|list|find|check|update|index)-[a-z-]+",
                self.text,
            )
        )
        self.assertIn("update-satisfies", names)
        for name in names - {"update-satisfies"}:
            with self.subTest(name=name):
                self.assertTrue((PLUGIN / "skills" / name / "SKILL.md").is_file())

    def test_code_block_only_calls_the_entry_script(self):
        (block,) = re.findall(r"```[^\n]*\n(.*?)```", self.body, flags=re.DOTALL)
        (line,) = block.strip().splitlines()
        self.assertTrue(line.startswith(COMMAND_PREFIX), line)
        script = line[len(COMMAND_PREFIX) :].split('"', 1)[0]
        self.assertEqual(script, "check_satisfies.py")
        self.assertTrue((SKILL_DIR / "scripts" / script).is_file())
        self.assertTrue((SKILL_DIR / "scripts" / f"{script}.lock").is_file())

    def test_states_what_it_does_not_do_and_that_no_index_is_needed(self):
        self.assertIn("何も書き込まない", self.body)
        self.assertIn("索引は要らない", self.body)
        self.assertIn("漏れと断定しない", self.body)

    def test_a_changed_target_is_read_before_the_record_is_updated(self):
        steps = [
            self.body.index(needle)
            for needle in ("`read-sections` に", "必要なら節を直す", "`--confirm` に")
        ]
        self.assertEqual(steps, sorted(steps))
        self.assertIn("読まずに記録を更新しない", self.body)

    def test_the_caller_deletes_the_result_file(self):
        self.assertIn("使い終えたら、呼び出し元が削除する", self.body)

    def test_the_tables_have_every_kind_and_every_reason(self):
        self.assertEqual(sorted(self.table("kind")), sorted(ERROR_KINDS))
        self.assertEqual(sorted(self.table("reason")), sorted(REASONS))


if __name__ == "__main__":
    unittest.main()
