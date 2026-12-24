"""migrate の入口 script の試験。"""

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

PROJECT_ROOT = Path(__file__).resolve().parents[3]
PLUGIN_DIR = PROJECT_ROOT / "plugins" / "doc-link"
sys.path.insert(0, str(PLUGIN_DIR / "skills" / "migrate" / "scripts"))
sys.path.insert(0, str(PLUGIN_DIR / "scripts"))

import migrate  # noqa: E402
import state_store  # noqa: E402

DOCUMENT_ID = "DLID-0123456789ab"
OLD_SECTION = "dl-000001"
OLD_TEXT = f"---\ndoc_link_id: {DOCUMENT_ID}\n---\n# 見出し {OLD_SECTION}\n"


def old_document(doc_id, path):
    """旧配置の文書ごとのファイル（パス・要約・確定した事実が同居する）。"""
    return {
        "doc_link_id": doc_id,
        "path": path,
        "title": "題",
        "purpose": "目的",
        "summary": ["概要"],
        "tasks": ["作業"],
        "keywords": ["キー"],
        "content_hash": "0" * 64,
        "applied_hash": "a" * 64,
        "sections": [],
        "references": [],
        "last_check": {"result": "success"},
    }


class MigrateTest(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))

    def write_old_layout(self):
        record = old_document("A", "docs/a.md")
        path = state_store.dlid_record_path(self.root, "A")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(state_store.serialize(record))
        toc = {
            "toc_key": "one",
            "version": 1,
            "target_spec": {
                "mode": "targets",
                "key": "one",
                "paths": [],
                "dirs": ["docs"],
                "exclude": [],
            },
            "documents": ["A"],
            "reverse_references": [],
        }
        toc_path = self.root / ".doc-link" / "tocs" / "one.json"
        toc_path.parent.mkdir(parents=True, exist_ok=True)
        toc_path.write_bytes(state_store.serialize(toc))

    def snapshot(self):
        return {
            str(p.relative_to(self.root)): p.read_bytes()
            for p in sorted(self.root.rglob("*"))
            if p.is_file() and ".temp" not in p.relative_to(self.root).parts
        }

    def run_migrate(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = migrate.main(["--project-root", str(self.root), *args])
        return code, json.loads(out.getvalue())

    def target(self):
        return ["--key", "k", "--dirs", "docs"]


class StateLayoutTest(MigrateTest):
    def test_a_project_without_state_needs_nothing_and_stays_unchanged(self):
        self.write("docs/a.md", OLD_TEXT)
        before = self.snapshot()
        code, result = self.run_migrate()
        self.assertEqual(code, 0)
        self.assertEqual(result["mode"], "trial")
        self.assertEqual(
            [(s["step"], s["status"]) for s in result["steps"]],
            [("state-layout", "not_needed")],
        )
        self.assertEqual(self.snapshot(), before)

    def test_a_trial_reports_the_need_without_writing(self):
        self.write_old_layout()
        before = self.snapshot()
        code, result = self.run_migrate()
        self.assertEqual(code, 0)
        step = result["steps"][0]
        self.assertEqual((step["status"], step["required"]), ("needed", True))
        self.assertEqual(step["counts"]["documents"], 1)
        self.assertEqual(self.snapshot(), before)

    def test_apply_migrates_and_a_second_apply_needs_nothing(self):
        self.write_old_layout()
        code, result = self.run_migrate("--apply")
        self.assertEqual((code, result["mode"]), (0, "apply"))
        self.assertEqual(result["steps"][0]["status"], "migrated")
        self.assertFalse((self.root / ".doc-link" / "tocs").exists())
        again = self.run_migrate("--apply")[1]
        self.assertEqual(again["steps"][0]["status"], "not_needed")

    def test_the_verification_leaves_nothing_outside_the_temp_root(self):
        self.write_old_layout()
        self.run_migrate()
        self.assertEqual(
            sorted(
                p.name
                for p in self.root.iterdir()
                if p.name not in (".doc-link", ".temp")
            ),
            [],
        )
        self.assertEqual(
            list((self.root / ".temp" / "doc-link" / "migrate").glob("tmp*")), []
        )


class ArgumentTest(MigrateTest):
    def assert_rejected_without_writing(self, *args):
        self.write("docs/a.md", OLD_TEXT)
        before = self.snapshot()
        code, result = self.run_migrate(*args)
        self.assertEqual(code, 1, result)
        self.assertTrue(result["errors"])
        self.assertEqual(self.snapshot(), before)
        return result["errors"]

    def test_dlid_comments_without_a_target_is_rejected(self):
        errors = self.assert_rejected_without_writing("--step", "dlid-comments")
        self.assertIn("対象指定", errors[0])

    def test_a_target_without_a_step_that_uses_it_is_rejected(self):
        errors = self.assert_rejected_without_writing(*self.target())
        self.assertIn("--step", errors[0])

    def test_a_trial_token_without_a_step_that_uses_it_is_rejected(self):
        self.assert_rejected_without_writing("--trial-token", "x")

    def test_applying_dlid_comments_without_a_token_is_rejected(self):
        errors = self.assert_rejected_without_writing(
            "--step", "dlid-comments", *self.target(), "--apply"
        )
        self.assertIn("--trial-token", errors[0])

    def test_an_unknown_step_is_refused_by_the_parser(self):
        with (
            contextlib.redirect_stderr(io.StringIO()),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            with self.assertRaises(SystemExit) as raised:
                migrate.main(["--step", "unknown"])
        self.assertEqual(raised.exception.code, 2)


class DlidCommentsTest(MigrateTest):
    def trial(self):
        code, result = self.run_migrate("--step", "dlid-comments", *self.target())
        self.assertEqual(code, 0, result)
        steps = {s["step"]: s for s in result["steps"]}
        return steps["dlid-comments"]

    def test_a_trial_reports_a_token_and_the_detail_without_writing(self):
        self.write("docs/a.md", OLD_TEXT)
        before = self.snapshot()
        step = self.trial()
        self.assertEqual(step["status"], "needed")
        self.assertTrue(step["trial_token"])
        detail = json.loads(Path(step["detail_path"]).read_text(encoding="utf-8"))
        self.assertIn("docs/a.md", detail["diff"])
        self.assertEqual(self.snapshot(), before)

    def test_apply_with_the_trial_token_rewrites_the_section_id(self):
        self.write("docs/a.md", OLD_TEXT)
        token = self.trial()["trial_token"]
        code, result = self.run_migrate(
            "--step",
            "dlid-comments",
            *self.target(),
            "--apply",
            "--trial-token",
            token,
        )
        self.assertEqual(code, 0, result)
        text = (self.root / "docs" / "a.md").read_text(encoding="utf-8")
        self.assertIn(f"# 見出し<!-- {OLD_SECTION} -->", text)

    def test_apply_after_the_document_changed_writes_nothing(self):
        self.write("docs/a.md", OLD_TEXT)
        token = self.trial()["trial_token"]
        self.write("docs/a.md", OLD_TEXT + "\n追記\n")
        before = self.snapshot()
        code, result = self.run_migrate(
            "--step",
            "dlid-comments",
            *self.target(),
            "--apply",
            "--trial-token",
            token,
        )
        self.assertEqual(code, 1, result)
        self.assertEqual(self.snapshot(), before)

    def test_dlid_comments_runs_after_the_required_state_layout_step(self):
        self.write("docs/a.md", OLD_TEXT)
        code, result = self.run_migrate("--step", "dlid-comments", *self.target())
        self.assertEqual(code, 0)
        self.assertEqual(
            [s["step"] for s in result["steps"]], ["state-layout", "dlid-comments"]
        )


if __name__ == "__main__":
    unittest.main()
