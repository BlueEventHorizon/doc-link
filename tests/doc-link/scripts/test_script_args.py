import contextlib
import io
import re
import subprocess
import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
PLUGIN = PROJECT_ROOT / "plugins" / "doc-link"
sys.path.insert(0, str(PLUGIN / "scripts"))

import script_args  # noqa: E402
import target_spec  # noqa: E402

CAUSE = "1 つの値として渡されている"
# サブコマンドを持つ script が、サブコマンドの引数解析まで進むための、最小の引数
SUBCOMMAND = {
    "embed_dlid.py": ["apply"],
    "index_docs.py": ["advance"],
    "query_docs.py": ["prepare", "--task", "x"],
    "worker_io.py": ["next", "w1"],
}


class ArgumentParserTest(unittest.TestCase):
    """`--key specs` のような、オプション名と値の連結を、原因を示して拒否する。"""

    def parser(self):
        parser = script_args.ArgumentParser(prog="demo")
        target_spec.add_target_arguments(parser)
        return parser

    def parse(self, parser, *argv):
        stderr, stdout = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(stdout):
            try:
                parser.parse_args(list(argv))
            except SystemExit as exc:
                return exc.code, stdout.getvalue(), stderr.getvalue()
        return 0, stdout.getvalue(), stderr.getvalue()

    def test_a_joined_option_is_rejected_with_its_cause(self):
        code, stdout, stderr = self.parse(self.parser(), "--key specs")
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn(CAUSE, stderr)
        self.assertIn("'--key specs'", stderr)

    def test_every_joined_form_is_rejected(self):
        for item in ("--dirs docs/rules", "--exclude-json []", "--paths a.md"):
            with self.subTest(item=item):
                code, _, stderr = self.parse(self.parser(), "--key", "k", item)
                self.assertEqual(code, 2)
                self.assertIn(CAUSE, stderr)

    def test_it_applies_without_the_target_arguments(self):
        # 対象指定を持たない script（config-backend・resolve-dlid など）でも効く
        parser = script_args.ArgumentParser(prog="demo")
        parser.add_argument("--symlinks", choices=["skip", "follow"])
        code, _, stderr = self.parse(parser, "--symlinks follow")
        self.assertEqual(code, 2)
        self.assertIn(CAUSE, stderr)

    def test_separate_arguments_are_accepted(self):
        code, _, _ = self.parse(self.parser(), "--key", "specs", "--dirs", "docs/rules")
        self.assertEqual(code, 0)

    def test_the_equals_form_with_a_spaced_value_is_a_valid_value(self):
        code, _, _ = self.parse(self.parser(), "--key=specs x")
        self.assertEqual(code, 0)

    def test_a_value_with_a_space_is_not_mistaken_for_a_joined_option(self):
        code, _, _ = self.parse(self.parser(), "--paths", "--odd name.md", "b.md")
        self.assertEqual(code, 0)

    def test_an_unknown_option_without_a_space_keeps_the_plain_message(self):
        code, _, stderr = self.parse(self.parser(), "--nope")
        self.assertEqual(code, 2)
        self.assertIn("unrecognized arguments: --nope", stderr)
        self.assertNotIn(CAUSE, stderr)

    def test_it_works_in_a_subcommand_parser(self):
        parser = script_args.ArgumentParser(prog="demo")
        sub = parser.add_subparsers(dest="command", required=True)
        target_spec.add_target_arguments(sub.add_parser("advance"))
        code, _, stderr = self.parse(parser, "advance", "--key specs")
        self.assertEqual(code, 2)
        self.assertIn(CAUSE, stderr)


class EveryScriptUsesTheSharedParserTest(unittest.TestCase):
    """素の `argparse.ArgumentParser` を使う script を、黙って残さない。"""

    def python_files(self):
        return [
            path
            for path in PLUGIN.rglob("*.py")
            if path.name != "script_args.py" and "__pycache__" not in path.parts
        ]

    def test_no_script_builds_a_plain_argparse_parser(self):
        offenders = [
            str(path.relative_to(PROJECT_ROOT))
            for path in self.python_files()
            if re.search(
                r"\bargparse\.ArgumentParser\(", path.read_text(encoding="utf-8")
            )
        ]
        self.assertEqual(
            offenders,
            [],
            "`script_args.ArgumentParser` を使う（連結した引数の誤用を、原因つきで拒否するため）",
        )

    def test_every_entry_script_rejects_a_joined_option_with_its_cause(self):
        entries = sorted(
            path
            for path in (PLUGIN / "skills").glob("*/scripts/*.py")
            if "script_args.ArgumentParser(" in path.read_text(encoding="utf-8")
        )
        self.assertGreaterEqual(len(entries), 12)
        for path in entries:
            with self.subTest(script=path.name):
                result = subprocess.run(
                    [
                        sys.executable,
                        str(path),
                        *SUBCOMMAND.get(path.name, []),
                        "--key specs",
                    ],
                    capture_output=True,
                    text=True,
                    cwd=PROJECT_ROOT,
                )
                if path.name == "resolve_dlid.py":
                    # [DLID]を位置引数で受けるので、連結した引数は値として届き、終了コード 1 の `errors` で拒否される
                    self.assertEqual(result.returncode, 1, result.stderr[-300:])
                    self.assertIn(CAUSE, result.stdout)
                    continue
                self.assertEqual(result.returncode, 2, result.stderr[-300:])
                self.assertEqual(result.stdout, "")
                self.assertIn(CAUSE, result.stderr)


if __name__ == "__main__":
    unittest.main()
