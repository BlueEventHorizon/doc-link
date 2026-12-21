"""`backend_config`（強制スイッチの設定ファイル `.doc-link/config.json`）のテスト。AC-037・AC-048・AC-050。"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))

import backend_config  # noqa: E402


class LoadTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def write(self, data: bytes):
        path = backend_config.config_path(self.root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def test_config_lives_at_the_project_root_under_doc_link(self):
        self.assertEqual(
            backend_config.config_path(self.root),
            self.root / ".doc-link" / "config.json",
        )

    def test_missing_file_means_auto(self):
        config = backend_config.load(self.root)
        self.assertEqual((config.backend, config.present), ("auto", False))

    def test_toc_and_auto_are_accepted(self):
        for value in ("toc", "auto"):
            with self.subTest(value=value):
                self.write(f'{{"backend": "{value}"}}'.encode())
                config = backend_config.load(self.root)
                self.assertEqual((config.backend, config.present), (value, True))

    def test_missing_key_means_auto(self):
        self.write(b"{}")
        config = backend_config.load(self.root)
        self.assertEqual((config.backend, config.present), ("auto", True))

    def test_invalid_files_are_rejected_without_falling_back_to_auto(self):
        cases = {
            "not json": b"{backend: toc",
            "not an object": b'["toc"]',
            "unknown key": b'{"backend": "toc", "port": 1}',
            "unknown value": b'{"backend": "doc-db"}',
            "not a string": b'{"backend": true}',
            "not utf-8": b'\xff\xfe{"backend": "toc"}',
        }
        for name, data in cases.items():
            with self.subTest(name=name):
                self.write(data)
                with self.assertRaises(backend_config.BackendConfigError) as raised:
                    backend_config.load(self.root)
                self.assertIsInstance(raised.exception.errors, list)
                self.assertTrue(raised.exception.errors)
                self.assertIn(".doc-link/config.json", raised.exception.errors[0])

    def test_a_directory_in_place_of_the_file_is_rejected(self):
        backend_config.config_path(self.root).mkdir(parents=True)
        with self.assertRaises(backend_config.BackendConfigError):
            backend_config.load(self.root)

    def test_config_file_does_not_disturb_the_state_listing(self):
        import state_store

        self.write(b'{"backend": "toc"}')
        self.assertEqual(state_store.list_document_ids(self.root), [])
        self.assertEqual(state_store.list_toc_keys(self.root), [])


class SaveTest(unittest.TestCase):
    """設定の書き込み（`save`）のテスト。FR-029・AC-050。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.path = backend_config.config_path(self.root)

    def put(self, data: bytes):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_bytes(data)

    def test_writes_a_new_value_when_there_is_no_file(self):
        result = backend_config.save(self.root, "toc")
        self.assertEqual(
            (result.previous, result.backend, result.changed, result.present_before),
            ("auto", "toc", True, False),
        )
        self.assertEqual(json.loads(self.path.read_text("utf-8")), {"backend": "toc"})

    def test_written_file_is_read_back_by_load(self):
        for value in ("toc", "auto"):
            with self.subTest(value=value):
                self.put(b'{"backend": "%s"}' % (b"auto" if value == "toc" else b"toc"))
                backend_config.save(self.root, value)
                config = backend_config.load(self.root)
                self.assertEqual((config.backend, config.present), (value, True))

    def test_replaces_a_different_value_and_reports_the_previous_one(self):
        self.put(b'{"backend": "toc"}')
        result = backend_config.save(self.root, "auto")
        self.assertEqual(
            (result.previous, result.backend, result.changed, result.present_before),
            ("toc", "auto", True, True),
        )
        self.assertEqual(json.loads(self.path.read_text("utf-8")), {"backend": "auto"})

    def test_the_same_value_does_not_rewrite_the_file(self):
        original = b'{"backend":"toc"}'  # 書式が違っても、値が同じなら書き換えない
        self.put(original)
        result = backend_config.save(self.root, "toc")
        self.assertEqual((result.previous, result.changed), ("toc", False))
        self.assertEqual(self.path.read_bytes(), original)

    def test_auto_without_a_file_or_a_key_does_not_create_or_rewrite_it(self):
        result = backend_config.save(self.root, "auto")
        self.assertEqual(
            (result.previous, result.changed, result.present_before),
            ("auto", False, False),
        )
        self.assertFalse(self.path.exists())
        self.put(b"{}")
        result = backend_config.save(self.root, "auto")
        self.assertEqual(
            (result.previous, result.changed, result.present_before),
            ("auto", False, True),
        )
        self.assertEqual(self.path.read_bytes(), b"{}")

    def test_a_value_outside_the_definition_is_refused_and_nothing_is_written(self):
        for value in ("doc-db", "", "TOC", None):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    backend_config.save(self.root, value)
        self.assertFalse(self.path.exists())

    def test_an_unacceptable_file_is_reported_and_never_overwritten(self):
        cases = {
            "not json": b"{backend: toc",
            "not an object": b'["toc"]',
            "unknown key": b'{"backend": "toc", "port": 1}',
            "unknown value": b'{"backend": "doc-db"}',
            "not utf-8": b'\xff\xfe{"backend": "toc"}',
        }
        for name, data in cases.items():
            for value in ("toc", "auto"):
                with self.subTest(name=name, value=value):
                    self.put(data)
                    with self.assertRaises(backend_config.BackendConfigError) as raised:
                        backend_config.save(self.root, value)
                    self.assertIn(".doc-link/config.json", raised.exception.errors[0])
                    self.assertEqual(self.path.read_bytes(), data)

    def test_a_directory_in_place_of_the_file_is_reported(self):
        self.path.mkdir(parents=True)
        with self.assertRaises(backend_config.BackendConfigError):
            backend_config.save(self.root, "toc")

    @unittest.skipIf(os.geteuid() == 0, "root では書き込みを拒否できない")
    def test_a_write_failure_is_reported_and_leaves_the_old_file(self):
        original = b'{"backend": "auto"}'
        self.put(original)
        self.path.parent.chmod(0o500)
        self.addCleanup(self.path.parent.chmod, 0o700)
        with self.assertRaises(backend_config.BackendConfigError) as raised:
            backend_config.save(self.root, "toc")
        self.assertIn(".doc-link/config.json", raised.exception.errors[0])
        self.assertEqual(self.path.read_bytes(), original)

    def test_writes_only_the_config_file_and_leaves_no_temporary_file(self):
        backend_config.save(self.root, "toc")
        self.assertEqual(
            sorted(p.name for p in self.path.parent.iterdir()), ["config.json"]
        )
        work = self.root / ".temp" / "doc-link" / "config-backend"
        self.assertTrue(work.is_dir())
        self.assertEqual(list(work.iterdir()), [])

    def test_does_not_touch_the_state_directories(self):
        (self.root / ".doc-link" / "documents").mkdir(parents=True)
        (self.root / ".doc-link" / "tocs").mkdir(parents=True)
        backend_config.save(self.root, "toc")
        self.assertEqual(list((self.root / ".doc-link" / "documents").iterdir()), [])
        self.assertEqual(list((self.root / ".doc-link" / "tocs").iterdir()), [])


class DlidFormatTest(unittest.TestCase):
    """新規に発行する DLID の形式（`dlid_format`）の読み書き（D-077）。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def put(self, data: bytes):
        path = backend_config.config_path(self.root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def stored(self):
        return json.loads(backend_config.config_path(self.root).read_text("utf-8"))

    def test_the_default_is_short_without_a_file_or_a_key(self):
        self.assertEqual(backend_config.load(self.root).dlid_format, "short")
        self.put(b"{}")
        self.assertEqual(backend_config.load(self.root).dlid_format, "short")
        self.put(b'{"backend": "toc"}')
        self.assertEqual(backend_config.load(self.root).dlid_format, "short")

    def test_short_and_long_are_accepted(self):
        for value in ("short", "long"):
            with self.subTest(value=value):
                self.put(f'{{"dlid_format": "{value}"}}'.encode())
                config = backend_config.load(self.root)
                self.assertEqual((config.dlid_format, config.backend), (value, "auto"))

    def test_invalid_values_are_rejected(self):
        for raw in ('"d~"', '"SHORT"', '"DLID"', "true", "1", "null", '""'):
            with self.subTest(raw=raw):
                self.put(f'{{"dlid_format": {raw}}}'.encode())
                with self.assertRaises(backend_config.BackendConfigError) as raised:
                    backend_config.load(self.root)
                self.assertIn("dlid_format", raised.exception.errors[0])

    def test_saving_one_key_keeps_the_other(self):
        self.put(b'{"backend": "toc"}')
        result = backend_config.save(self.root, dlid_format="long")
        self.assertTrue(result.changed)
        self.assertEqual(
            (result.previous_dlid_format, result.dlid_format), ("short", "long")
        )
        self.assertEqual(self.stored(), {"backend": "toc", "dlid_format": "long"})
        backend_config.save(self.root, backend="auto")
        self.assertEqual(self.stored(), {"backend": "auto", "dlid_format": "long"})

    def test_saving_the_default_without_a_file_does_not_create_one(self):
        result = backend_config.save(self.root, dlid_format="short")
        self.assertFalse(result.changed)
        self.assertFalse(backend_config.config_path(self.root).exists())

    def test_the_same_value_does_not_rewrite_the_file(self):
        self.put(b'{"dlid_format":"long"}')
        before = backend_config.config_path(self.root).read_bytes()
        result = backend_config.save(self.root, dlid_format="long")
        self.assertFalse(result.changed)
        self.assertEqual(backend_config.config_path(self.root).read_bytes(), before)

    def test_both_keys_can_be_written_at_once(self):
        result = backend_config.save(self.root, "toc", "long")
        self.assertTrue(result.changed)
        self.assertEqual(self.stored(), {"backend": "toc", "dlid_format": "long"})

    def test_invalid_arguments_write_nothing(self):
        for kwargs in ({}, {"dlid_format": "d~"}, {"backend": "toc", "dlid_format": 1}):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    backend_config.save(self.root, **kwargs)
                self.assertFalse(backend_config.config_path(self.root).exists())

    def test_an_unacceptable_file_is_never_overwritten_by_a_format_change(self):
        self.put(b'{"dlid_format": "d~"}')
        before = backend_config.config_path(self.root).read_bytes()
        with self.assertRaises(backend_config.BackendConfigError):
            backend_config.save(self.root, dlid_format="long")
        self.assertEqual(backend_config.config_path(self.root).read_bytes(), before)


class SymlinksTest(unittest.TestCase):
    """シンボリックリンクの扱い（`symlinks`。`skip` が既定、`follow` でたどる）の読み書き。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def put(self, data: bytes):
        path = backend_config.config_path(self.root)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def stored(self):
        return json.loads(backend_config.config_path(self.root).read_text("utf-8"))

    def test_the_default_is_skip_without_a_file_or_a_key(self):
        self.assertEqual(backend_config.load(self.root).symlinks, "skip")
        self.put(b"{}")
        self.assertEqual(backend_config.load(self.root).symlinks, "skip")

    def test_skip_and_follow_are_accepted(self):
        for value in ("skip", "follow"):
            with self.subTest(value=value):
                self.put(f'{{"symlinks": "{value}"}}'.encode())
                self.assertEqual(backend_config.load(self.root).symlinks, value)

    def test_invalid_symlink_values_are_rejected(self):
        for raw in ('"maybe"', '"FOLLOW"', "true", "1", "null", '""'):
            with self.subTest(raw=raw):
                self.put(f'{{"symlinks": {raw}}}'.encode())
                with self.assertRaises(backend_config.BackendConfigError) as raised:
                    backend_config.load(self.root)
                self.assertIn("symlinks", raised.exception.errors[0])

    def test_saving_symlinks_keeps_the_other_keys(self):
        self.put(b'{"backend": "toc", "dlid_format": "long"}')
        result = backend_config.save(self.root, symlinks="follow")
        self.assertTrue(result.changed)
        self.assertEqual(
            (result.previous_symlinks, result.symlinks), ("skip", "follow")
        )
        self.assertEqual(
            self.stored(),
            {"backend": "toc", "dlid_format": "long", "symlinks": "follow"},
        )

    def test_saving_the_default_without_a_file_does_not_create_one(self):
        result = backend_config.save(self.root, symlinks="skip")
        self.assertFalse(result.changed)
        self.assertFalse(backend_config.config_path(self.root).exists())

    def test_an_invalid_symlinks_argument_writes_nothing(self):
        with self.assertRaises(ValueError):
            backend_config.save(self.root, symlinks="maybe")
        self.assertFalse(backend_config.config_path(self.root).exists())

    def test_an_unacceptable_file_is_never_overwritten_by_a_symlinks_change(self):
        self.put(b'{"symlinks": "maybe"}')
        before = backend_config.config_path(self.root).read_bytes()
        with self.assertRaises(backend_config.BackendConfigError):
            backend_config.save(self.root, symlinks="follow")
        self.assertEqual(backend_config.config_path(self.root).read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
