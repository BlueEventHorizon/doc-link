"""`config_backend`（強制スイッチの設定の読み書きの入口 script）のテスト。FR-029・AC-050。"""

import ast
import contextlib
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILL_SCRIPTS_DIR = (
    PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "config-backend" / "scripts"
)
SCRIPT = SKILL_SCRIPTS_DIR / "config_backend.py"
sys.path.insert(0, str(SKILL_SCRIPTS_DIR))

import config_backend  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase, run_json  # noqa: E402

DOCUMENT = "---\ndoc_link_id: DLID-0123456789ab\n---\n# A DLID-00000000s001\n\nbody\n"


class ConfigBackendTestBase(ProjectTestCase):
    def setUp(self):
        super().setUp()
        self.config = self.root / ".doc-link" / "config.json"

    def put(self, data: bytes):
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.config.write_bytes(data)

    def run_main(self, *args):
        """（終了コード、標準出力の JSON）を返す。"""
        return run_json(config_backend.main, ["--project-root", str(self.root), *args])


class ShowTest(ConfigBackendTestBase):
    def test_no_file_shows_auto_and_that_there_is_no_file(self):
        code, result = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual(result["operation"], "show")
        self.assertEqual((result["backend"], result["present"]), ("auto", False))
        self.assertEqual(result["changed"], False)
        self.assertIsNone(result["previous"])
        self.assertIsNone(result["notice"])
        self.assertEqual(result["config_path"], str(self.config))

    def test_shows_the_current_value_and_that_there_is_a_file(self):
        for value in ("toc", "auto"):
            with self.subTest(value=value):
                self.put(f'{{"backend": "{value}"}}'.encode())
                code, result = self.run_main()
                self.assertEqual(code, 0)
                self.assertEqual((result["backend"], result["present"]), (value, True))

    def test_a_file_without_the_key_shows_auto(self):
        self.put(b"{}")
        code, result = self.run_main()
        self.assertEqual(code, 0)
        self.assertEqual((result["backend"], result["present"]), ("auto", True))

    def test_showing_writes_nothing(self):
        self.root.joinpath("a.md").write_text(DOCUMENT, encoding="utf-8")
        for data in (None, b'{"backend": "toc"}', b"{}"):
            with self.subTest(data=data):
                if data is not None:
                    self.put(data)
                before = self.snapshot()
                code, result = self.run_main()
                self.assertEqual((code, result["operation"]), (0, "show"))
                self.assertEqual(self.snapshot(), before)
                self.assertFalse((self.root / ".temp").exists())


class SetTest(ConfigBackendTestBase):
    def test_sets_toc_when_there_is_no_file(self):
        code, result = self.run_main("--backend", "toc")
        self.assertEqual(code, 0)
        self.assertEqual(result["operation"], "set")
        self.assertEqual((result["backend"], result["present"]), ("toc", True))
        self.assertEqual((result["changed"], result["previous"]), (True, "auto"))
        self.assertEqual(result["config_path"], str(self.config))
        self.assertEqual(json.loads(self.config.read_text("utf-8")), {"backend": "toc"})

    def test_sets_auto_over_toc(self):
        self.put(b'{"backend": "toc"}')
        code, result = self.run_main("--backend", "auto")
        self.assertEqual(code, 0)
        self.assertEqual(
            (result["backend"], result["changed"], result["previous"]),
            ("auto", True, "toc"),
        )
        self.assertEqual(
            json.loads(self.config.read_text("utf-8")), {"backend": "auto"}
        )

    def test_the_newline_of_the_file_is_kept(self):
        for newline in (b"\n", b"\r\n"):
            with self.subTest(newline=newline):
                self.put(b'{\n  "backend": "toc"\n}\n'.replace(b"\n", newline))
                code, _ = self.run_main("--backend", "auto")
                self.assertEqual(code, 0)
                self.assertEqual(
                    self.config.read_bytes(),
                    b'{\n  "backend": "auto"\n}\n'.replace(b"\n", newline),
                )

    def test_a_file_without_a_newline_is_written_with_lf(self):
        self.put(b'{"backend": "toc"}')
        self.run_main("--backend", "auto")
        self.assertEqual(self.config.read_bytes(), b'{\n  "backend": "auto"\n}\n')

    def test_the_notice_names_both_values_and_the_reach_of_the_setting(self):
        self.put(b'{"backend": "toc"}')
        _, result = self.run_main("--backend", "auto")
        notice = result["notice"]
        self.assertIn("`toc`", notice)
        self.assertIn("`auto`", notice)
        self.assertIn(".doc-link/config.json", notice)
        self.assertIn("すべての利用者に作用しうる", notice)
        self.assertIn("git", notice)

    def test_the_same_value_is_not_rewritten_and_says_so(self):
        original = b'{"backend":"toc"}'
        self.put(original)
        code, result = self.run_main("--backend", "toc")
        self.assertEqual(code, 0)
        self.assertEqual(result["operation"], "set")
        self.assertEqual((result["backend"], result["present"]), ("toc", True))
        self.assertEqual(result["changed"], False)
        self.assertIsNone(result["previous"])
        self.assertIsNone(result["notice"])
        self.assertEqual(self.config.read_bytes(), original)

    def test_auto_without_a_file_does_not_create_one(self):
        code, result = self.run_main("--backend", "auto")
        self.assertEqual(code, 0)
        self.assertEqual((result["backend"], result["present"]), ("auto", False))
        self.assertEqual(result["changed"], False)
        self.assertFalse(self.config.exists())

    def test_a_written_setting_is_what_show_reports_next(self):
        self.run_main("--backend", "toc")
        _, result = self.run_main()
        self.assertEqual((result["backend"], result["present"]), ("toc", True))


class UnacceptableFileTest(ConfigBackendTestBase):
    CASES = {
        "not json": b"{backend: toc",
        "not an object": b'["toc"]',
        "unknown key": b'{"backend": "toc", "port": 1}',
        "unknown value": b'{"backend": "doc-db"}',
        "not utf-8": b'\xff\xfe{"backend": "toc"}',
    }

    def test_show_returns_the_cause_and_exits_1(self):
        for name, data in self.CASES.items():
            with self.subTest(name=name):
                self.put(data)
                code, result = self.run_main()
                self.assertEqual(code, 1)
                self.assertIsInstance(result["errors"], list)
                self.assertIn(".doc-link/config.json", result["errors"][0])

    def test_set_returns_the_cause_exits_1_and_never_overwrites(self):
        for name, data in self.CASES.items():
            for value in ("toc", "auto"):
                with self.subTest(name=name, value=value):
                    self.put(data)
                    code, result = self.run_main("--backend", value)
                    self.assertEqual(code, 1)
                    self.assertIn(".doc-link/config.json", result["errors"][0])
                    self.assertEqual(self.config.read_bytes(), data)

    def test_a_directory_in_place_of_the_file_is_reported(self):
        self.config.mkdir(parents=True)
        for args in ((), ("--backend", "toc")):
            with self.subTest(args=args):
                code, result = self.run_main(*args)
                self.assertEqual(code, 1)
                self.assertIn("config.json を読めない", "".join(result["errors"]))


class WriteScopeTest(ConfigBackendTestBase):
    def test_only_the_config_file_is_written(self):
        self.root.joinpath("a.md").write_text(DOCUMENT, encoding="utf-8")
        state = self.root / ".doc-link"
        (state / "documents").mkdir(parents=True)
        (state / "toc").mkdir(parents=True)
        (state / "documents" / "DLID-x.json").write_text("{}", encoding="utf-8")
        (state / "toc" / "k.json").write_text("{}", encoding="utf-8")
        before = self.snapshot()
        code, result = self.run_main("--backend", "toc")
        self.assertEqual((code, result["changed"]), (0, True))
        after = self.snapshot()
        changed = {
            path
            for path in before.keys() | after.keys()
            if before.get(path) != after.get(path)
        }
        self.assertEqual(changed, {".doc-link/config.json"})

    def test_the_temporary_file_is_not_left_behind(self):
        code, result = self.run_main("--backend", "toc")
        self.assertEqual((code, result["changed"]), (0, True))
        work = self.root / ".temp" / "doc-link" / "config-backend"
        self.assertEqual(list(work.iterdir()), [])


class OnlyTheEntryWritesTest(unittest.TestCase):
    """設定を書けるのは、この入口だけである。構築・検索は、書く API を使わない（FR-029・AC-050）。"""

    # 書く側の API。`config_path` は、書くための置き場の取得でもあるので、同じ扱いにする
    WRITING_API = {"save", "SaveResult", "WRITE_SKILL", "config_path"}
    ALLOWED = {"backend_config.py", "config_backend.py"}

    def plugin_files(self):
        root = PROJECT_ROOT / "plugins" / "doc-link"
        return [p for p in sorted(root.rglob("*.py")) if "__pycache__" not in p.parts]

    def uses_of_the_writing_api(self, path):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        found = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "backend_config":
                found |= {a.name for a in node.names} & self.WRITING_API
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "backend_config"
                and node.attr in self.WRITING_API
            ):
                found.add(node.attr)
        return found

    def test_only_the_module_and_the_entry_script_use_the_writing_api(self):
        files = self.plugin_files()
        self.assertGreater(len(files), 10)
        for path in files:
            if path.name in self.ALLOWED:
                continue
            with self.subTest(file=str(path.relative_to(PROJECT_ROOT))):
                self.assertEqual(self.uses_of_the_writing_api(path), set())

    def test_the_entry_script_does_use_it(self):
        self.assertEqual(
            self.uses_of_the_writing_api(SCRIPT), {"save", "SaveResult", "config_path"}
        )

    def test_only_the_module_names_the_config_file(self):
        for path in self.plugin_files():
            if path.name == "backend_config.py":
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and node.value == "config.json":
                    with self.subTest(file=str(path.relative_to(PROJECT_ROOT))):
                        self.fail(
                            f"{path.name}:{node.lineno} が設定ファイルの名前を持つ"
                        )


class ArgumentTest(ConfigBackendTestBase):
    def run_script(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--project-root", str(self.root), *args],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_a_value_outside_the_definition_exits_2_and_writes_nothing(self):
        for value in ("doc-db", "TOC", ""):
            with self.subTest(value=value):
                completed = self.run_script("--backend", value)
                self.assertEqual(completed.returncode, 2)
                self.assertEqual(completed.stdout, "")
                self.assertFalse(self.config.exists())
        self.assertFalse((self.root / ".temp").exists())

    def test_the_entry_point_returns_the_exit_code_and_a_json_result(self):
        completed = self.run_script("--backend", "toc")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout)["backend"], "toc")

    def test_an_unacceptable_file_returns_exit_1_and_an_errors_json(self):
        self.put(b"{")
        completed = self.run_script()
        self.assertEqual(completed.returncode, 1)
        self.assertIn(
            "JSON として解釈できない", "".join(json.loads(completed.stdout)["errors"])
        )


class DlidFormatEntryTest(ConfigBackendTestBase):
    """`--dlid-format` で、新規に発行する DLID の形式を読み・書く（D-077）。"""

    def test_show_reports_the_default_and_the_stored_format(self):
        code, result = self.run_main()
        self.assertEqual((code, result["dlid_format"]), (0, "short"))
        self.put(b'{"dlid_format": "long"}')
        code, result = self.run_main()
        self.assertEqual(
            (code, result["dlid_format"], result["backend"]), (0, "long", "auto")
        )

    def test_set_writes_the_format_and_keeps_backend(self):
        self.put(b'{"backend": "toc"}')
        code, result = self.run_main("--dlid-format", "long")
        self.assertEqual(code, 0)
        self.assertEqual(result["operation"], "set")
        self.assertTrue(result["changed"])
        self.assertEqual(
            (result["dlid_format"], result["previous_dlid_format"]), ("long", "short")
        )
        self.assertIsNone(result["previous"])
        self.assertEqual(result["backend"], "toc")
        self.assertIn("dlid_format", result["notice"])
        self.assertEqual(
            json.loads(self.config.read_text("utf-8")),
            {"backend": "toc", "dlid_format": "long"},
        )

    def test_set_with_the_same_format_changes_nothing(self):
        code, result = self.run_main("--dlid-format", "short")
        self.assertEqual((code, result["changed"]), (0, False))
        self.assertIsNone(result["previous_dlid_format"])
        self.assertFalse(self.config.exists())

    def test_both_options_can_be_given_together(self):
        code, result = self.run_main("--backend", "toc", "--dlid-format", "long")
        self.assertEqual(code, 0)
        self.assertEqual((result["backend"], result["dlid_format"]), ("toc", "long"))
        self.assertEqual(
            (result["previous"], result["previous_dlid_format"]), ("auto", "short")
        )

    def test_a_value_outside_the_definition_exits_2_and_writes_nothing(self):
        for value in ("d~", "SHORT", "DLID", ""):
            with self.subTest(value=value):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as raised:
                        self.run_main("--dlid-format", value)
                self.assertEqual(raised.exception.code, 2)
                self.assertFalse(self.config.exists())

    def test_an_unacceptable_format_in_the_file_is_reported_and_kept(self):
        self.put(b'{"dlid_format": "d~"}')
        for args in ((), ("--dlid-format", "long")):
            with self.subTest(args=args):
                code, result = self.run_main(*args)
                self.assertEqual(code, 1)
                self.assertIn("dlid_format", result["errors"][0])
                self.assertEqual(self.config.read_bytes(), b'{"dlid_format": "d~"}')


class SymlinksEntryTest(ConfigBackendTestBase):
    """`--symlinks` で、シンボリックリンクの扱い（`skip` が既定、`follow`）を読み・書く。"""

    def test_show_reports_the_default_and_the_stored_policy(self):
        code, result = self.run_main()
        self.assertEqual((code, result["symlinks"]), (0, "skip"))
        self.put(b'{"symlinks": "follow"}')
        code, result = self.run_main()
        self.assertEqual((code, result["symlinks"]), (0, "follow"))

    def test_set_writes_the_policy_and_keeps_the_other_settings(self):
        self.put(b'{"backend": "toc"}')
        code, result = self.run_main("--symlinks", "follow")
        self.assertEqual(code, 0)
        self.assertTrue(result["changed"])
        self.assertEqual(
            (result["symlinks"], result["previous_symlinks"]), ("follow", "skip")
        )
        self.assertEqual(result["backend"], "toc")
        self.assertIn("symlinks", result["notice"])
        self.assertEqual(
            json.loads(self.config.read_text("utf-8")),
            {"backend": "toc", "symlinks": "follow"},
        )

    def test_set_with_the_same_policy_changes_nothing(self):
        code, result = self.run_main("--symlinks", "skip")
        self.assertEqual((code, result["changed"]), (0, False))
        self.assertFalse(self.config.exists())

    def test_a_value_outside_the_definition_exits_2_and_writes_nothing(self):
        for value in ("maybe", "FOLLOW", ""):
            with self.subTest(value=value):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as raised:
                        self.run_main("--symlinks", value)
                self.assertEqual(raised.exception.code, 2)
                self.assertFalse(self.config.exists())

    def test_an_unacceptable_policy_in_the_file_is_reported_and_kept(self):
        self.put(b'{"symlinks": "maybe"}')
        for args in ((), ("--symlinks", "follow")):
            with self.subTest(args=args):
                code, result = self.run_main(*args)
                self.assertEqual(code, 1)
                self.assertIn("symlinks", result["errors"][0])
                self.assertEqual(self.config.read_bytes(), b'{"symlinks": "maybe"}')


if __name__ == "__main__":
    unittest.main()
