import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[3] / "plugins" / "doc-link" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import script_output  # noqa: E402


class ScriptOutputTest(unittest.TestCase):
    def test_emit_result_writes_json_and_returns_0(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = script_output.emit_result({"b": 1, "a": "日本語"})
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(buffer.getvalue()), {"a": "日本語", "b": 1})
        self.assertIn("日本語", buffer.getvalue())

    def test_emit_error_writes_errors_array_and_returns_1(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = script_output.emit_error(["失敗した"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(buffer.getvalue()), {"errors": ["失敗した"]})


class UnwritableCharacterTest(unittest.TestCase):
    """UTF-8 で書けない単独のサロゲートがあっても、JSON を書ける（Issue #64 の同種）。

    `StringIO` はサロゲートを受け付けるので、実際の標準出力と同じ strict の UTF-8 で書く。
    """

    def written(self, emit, value):
        raw = io.BytesIO()
        stream = io.TextIOWrapper(raw, encoding="utf-8", errors="strict")
        with contextlib.redirect_stdout(stream):
            code = emit(value)
        stream.flush()
        return code, raw.getvalue().decode("utf-8")

    def test_emit_result_writes_a_lone_surrogate_as_an_escape_that_reads_back(self):
        code, text = self.written(script_output.emit_result, {"path": "\ud800.md"})
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(text), {"path": "\ud800.md"})

    def test_emit_error_writes_a_lone_surrogate_as_an_escape_that_reads_back(self):
        code, text = self.written(script_output.emit_error, ["不正: \udcff"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(text), {"errors": ["不正: \udcff"]})

    def test_text_that_can_be_written_is_unchanged(self):
        code, text = self.written(script_output.emit_result, {"a": "日本語\\ud800"})
        self.assertIn("日本語", text)
        self.assertEqual(json.loads(text), {"a": "日本語\\ud800"})


if __name__ == "__main__":
    unittest.main()
