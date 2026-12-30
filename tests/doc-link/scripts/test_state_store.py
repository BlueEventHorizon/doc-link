import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[3] / "plugins" / "doc-link" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import state_fixtures  # noqa: E402
import state_store  # noqa: E402

SKILL = "test-skill"


def make_toc_info(doc_id="ABCDEFGH1234", **overrides):
    """[ToC]の文書ごとの情報（要約の 7 項目。`applied_hash` は保存時に補う）。"""
    info = {
        "doc_link_id": doc_id,
        "title": "題",
        "purpose": "目的",
        "summary": ["概要1", "概要2"],
        "tasks": ["作業"],
        "keywords": ["キー"],
        "content_hash": "0" * 64,
    }
    info.update(overrides)
    return info


def make_record(doc_id="ABCDEFGH1234", **overrides):
    """[DLID 索引]の記録（確定した事実を持たない）。"""
    record = {
        "doc_link_id": doc_id,
        "path": "docs/a.md",
        "indexed_hash": None,
        "sections": [],
        "references": [],
        "last_check": None,
    }
    record.update(overrides)
    return record


def make_toc(key="main", **overrides):
    toc = {
        "toc_key": key,
        "version": 1,
        "documents": [
            {"doc_link_id": "B", "applied_hash": "b" * 64},
            {"doc_link_id": "A", "applied_hash": "a" * 64},
        ],
        "sections": [
            {
                "doc_link_id": "A",
                "section_id": "S1",
                "heading": "見出し",
                "position": 0,
                "content_hash": "c" * 64,
            }
        ],
        "references": [
            {
                "source_doc_id": "A",
                "source_section_id": None,
                "position": 3,
                "target_doc_id": "B",
                "target_section_id": None,
                "recorded_path": "b.md",
                "kind": "document",
                "check": {
                    "scope": "docs",
                    "result": "match",
                    "found_path": None,
                },
            }
        ],
        "reverse_references": [
            {
                "target_doc_id": "B",
                "target_section_id": None,
                "source_doc_id": "A",
                "source_section_id": None,
            }
        ],
        "last_checks": [{"doc_link_id": "A", "result": "unprocessed"}],
    }
    toc.update(overrides)
    return toc


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def temp_files(self):
        base = self.root / ".temp"
        return [p for p in base.rglob("*") if p.is_file()] if base.exists() else []

    def save_members(self, toc, root=None):
        """[確定 ToC]に入れる文書の[ToC]の文書ごとの情報と記録を保存する（[確定 ToC]の保存の前提）。"""
        for entry in toc["documents"]:
            state_store.save_toc_document(
                root or self.root, SKILL, make_toc_info(entry["doc_link_id"])
            )
            state_store.save_dlid_record(
                root or self.root, SKILL, make_record(entry["doc_link_id"])
            )

    def save_toc(self, toc=None, root=None):
        """文書ごとの事実を記録へ、残りを[確定 ToC]へ保存する（本番の公開と同じ順）。"""
        toc = make_toc() if toc is None else toc
        self.save_members(toc, root)
        return state_fixtures.save_confirmed_toc(root or self.root, SKILL, toc)


class SaveLoadTest(StoreTestCase):
    def test_record_roundtrip_one_file_per_document(self):
        state_store.save_dlid_record(self.root, SKILL, make_record("ID1"))
        state_store.save_dlid_record(self.root, SKILL, make_record("ID2"))
        self.assertEqual(
            state_store.load_dlid_record(self.root, "ID1")["doc_link_id"], "ID1"
        )
        files = sorted(
            p.name for p in (self.root / ".doc-link" / "documents").iterdir()
        )
        self.assertEqual(files, ["ID1.json", "ID2.json"])
        self.assertEqual(state_store.list_dlid_ids(self.root), ["ID1", "ID2"])
        self.assertEqual(
            [r["doc_link_id"] for r in state_store.load_all_dlid_records(self.root)],
            ["ID1", "ID2"],
        )

    def test_toc_document_roundtrip_one_file_per_document(self):
        state_store.save_toc_document(self.root, SKILL, make_toc_info("ID1"))
        state_store.save_toc_document(self.root, SKILL, make_toc_info("ID2"))
        loaded = state_store.load_toc_document(self.root, "ID1")
        self.assertEqual(loaded["title"], "題")
        self.assertIsNone(loaded["applied_hash"])
        files = sorted(
            p.name for p in (self.root / ".doc-link" / "toc" / "documents").iterdir()
        )
        self.assertEqual(files, ["ID1.json", "ID2.json"])
        self.assertEqual(state_store.list_toc_document_ids(self.root), ["ID1", "ID2"])

    def test_confirmed_toc_roundtrip_one_file_per_key(self):
        self.save_toc(make_toc("k1"))
        self.save_toc(make_toc("k2"))
        loaded = state_store.load_confirmed_toc(self.root, "k1")
        self.assertEqual(loaded["toc_key"], "k1")
        files = sorted(p.name for p in (self.root / ".doc-link" / "toc").iterdir())
        self.assertEqual(files, ["documents", "k1.json", "k2.json"])
        self.assertEqual(state_store.list_toc_keys(self.root), ["k1", "k2"])

    def test_confirmed_toc_with_empty_arrays_roundtrips(self):
        # 参照が 1 件も無い文書集合など、空の配列を持つ[確定 ToC]も保存・読取りできる
        empty = make_toc(
            "empty",
            documents=[],
            sections=[],
            references=[],
            reverse_references=[],
            last_checks=[],
        )
        state_store.save_confirmed_toc(self.root, SKILL, empty)
        self.assertEqual(state_store.load_confirmed_toc(self.root, "empty"), empty)

    def test_confirmed_toc_array_fields_must_be_lists(self):
        for name in (
            "documents",
            "sections",
            "references",
            "reverse_references",
            "last_checks",
        ):
            for bad in ("abc", None, {}, 0):
                with self.subTest(field=name, value=bad):
                    with self.assertRaises(state_store.StateStoreError) as ctx:
                        state_store.save_confirmed_toc(
                            self.root, SKILL, make_toc("bad", **{name: bad})
                        )
                    self.assertEqual(ctx.exception.kind, "invalid")

    def test_unknown_fields_are_rejected(self):
        for save, value in (
            (state_store.save_dlid_record, make_record(extra="x")),
            (state_store.save_toc_document, make_toc_info(extra="x")),
            (state_store.save_confirmed_toc, make_toc(document_infos=[])),
        ):
            with self.subTest(save=save.__name__):
                with self.assertRaises(state_store.StateStoreError) as ctx:
                    save(self.root, SKILL, value)
                self.assertEqual(ctx.exception.kind, "invalid")

    def test_missing_field_rejected(self):
        info = make_toc_info()
        del info["title"]
        with self.assertRaises(state_store.StateStoreError) as ctx:
            state_store.save_toc_document(self.root, SKILL, info)
        self.assertEqual(ctx.exception.kind, "invalid")
        record = make_record()
        del record["path"]
        with self.assertRaises(state_store.StateStoreError) as ctx:
            state_store.save_dlid_record(self.root, SKILL, record)
        self.assertEqual(ctx.exception.kind, "invalid")


class DeterminismTest(StoreTestCase):
    def test_second_save_does_not_rewrite(self):
        self.assertTrue(state_store.save_dlid_record(self.root, SKILL, make_record()))
        path = state_store.dlid_record_path(self.root, "ABCDEFGH1234")
        os.utime(path, ns=(1_000_000_000, 1_000_000_000))
        before = path.stat().st_mtime_ns
        self.assertFalse(state_store.save_dlid_record(self.root, SKILL, make_record()))
        self.assertEqual(path.stat().st_mtime_ns, before)
        self.assertTrue(
            state_store.save_dlid_record(self.root, SKILL, make_record(path="別.md"))
        )
        self.assertNotEqual(path.stat().st_mtime_ns, before)

    def test_same_toc_does_not_rewrite(self):
        self.assertTrue(self.save_toc())
        self.assertFalse(self.save_toc())

    def test_same_bytes_regardless_of_order(self):
        other = Path(tempfile.mkdtemp(dir=self.root))
        a = make_toc_info("A")
        b = make_toc_info("B")
        state_store.save_toc_document(self.root, SKILL, a)
        state_store.save_toc_document(self.root, SKILL, b)
        state_store.save_toc_document(other, SKILL, dict(reversed(list(b.items()))))
        state_store.save_toc_document(other, SKILL, dict(reversed(list(a.items()))))
        for name in ("A", "B"):
            self.assertEqual(
                state_store.toc_document_path(self.root, name).read_bytes(),
                state_store.toc_document_path(other, name).read_bytes(),
            )

    def test_toc_set_lists_are_order_independent(self):
        other = Path(tempfile.mkdtemp(dir=self.root))
        toc = make_toc()
        shuffled = make_toc(documents=list(reversed(toc["documents"])))
        self.save_toc(toc)
        self.save_toc(shuffled, other)
        self.assertEqual(
            state_store.confirmed_toc_path(self.root, "main").read_bytes(),
            state_store.confirmed_toc_path(other, "main").read_bytes(),
        )

    def test_record_set_lists_are_order_independent(self):
        other = Path(tempfile.mkdtemp(dir=self.root))
        toc = make_toc()
        extra = {**toc["references"][0], "position": 9, "recorded_path": "c.md"}
        self.save_toc(make_toc(references=[*toc["references"], extra]))
        self.save_toc(make_toc(references=[extra, *toc["references"]]), other)
        for name in ("A", "B"):
            self.assertEqual(
                state_store.dlid_record_path(self.root, name).read_bytes(),
                state_store.dlid_record_path(other, name).read_bytes(),
            )

    def test_last_checks_order_does_not_change_the_bytes(self):
        other = Path(tempfile.mkdtemp(dir=self.root))
        checks = [
            {"doc_link_id": "A", "result": "unprocessed"},
            {"doc_link_id": "B", "result": "success"},
        ]
        self.save_toc(make_toc(last_checks=checks))
        self.save_toc(make_toc(last_checks=list(reversed(checks))), other)
        self.assertEqual(
            state_store.confirmed_toc_path(self.root, "main").read_bytes(),
            state_store.confirmed_toc_path(other, "main").read_bytes(),
        )
        for name in ("A", "B"):
            self.assertEqual(
                state_store.dlid_record_path(self.root, name).read_bytes(),
                state_store.dlid_record_path(other, name).read_bytes(),
            )

    def test_output_format(self):
        state_store.save_toc_document(self.root, SKILL, make_toc_info(title="日本語"))
        raw = state_store.toc_document_path(self.root, "ABCDEFGH1234").read_bytes()
        text = raw.decode("utf-8")
        self.assertIn("日本語", text)
        self.assertTrue(text.endswith("}\n"))
        self.assertIn('\n  "content_hash"', text)
        keys = [
            line.split('"')[1] for line in text.splitlines() if line.startswith('  "')
        ]
        self.assertEqual(keys, sorted(keys))


class AtomicWriteTest(StoreTestCase):
    def test_replace_failure_keeps_old_file_and_leaves_no_temp(self):
        state_store.save_dlid_record(self.root, SKILL, make_record())
        path = state_store.dlid_record_path(self.root, "ABCDEFGH1234")
        old = path.read_bytes()
        with mock.patch("state_store.os.replace", side_effect=OSError("boom")):
            with self.assertRaises(state_store.StateStoreError) as ctx:
                state_store.save_dlid_record(self.root, SKILL, make_record(path="新"))
        self.assertEqual(ctx.exception.kind, "write")
        self.assertEqual(path.read_bytes(), old)
        self.assertEqual(self.temp_files(), [])

    def test_write_failure_midway_leaves_no_temp_and_no_target(self):
        self.save_members(make_toc())
        with mock.patch("state_store.os.fsync", side_effect=OSError("disk")):
            with self.assertRaises(state_store.StateStoreError) as ctx:
                state_store.save_confirmed_toc(self.root, SKILL, make_toc())
        self.assertEqual(ctx.exception.kind, "write")
        self.assertFalse(state_store.confirmed_toc_path(self.root, "main").exists())
        self.assertEqual(self.temp_files(), [])

    def test_temp_file_is_inside_project_temp_dir(self):
        seen = []
        real_replace = os.replace

        def spy(src, dst):
            seen.append(Path(src))
            real_replace(src, dst)

        with mock.patch("state_store.os.replace", side_effect=spy):
            state_store.save_dlid_record(self.root, SKILL, make_record())
        self.assertEqual(seen[0].parent, self.root / ".temp" / "doc-link" / SKILL)
        self.assertEqual(self.temp_files(), [])

    def test_invalid_skill_name_rejected(self):
        for bad in ("", "../x", "a/b", ".hidden"):
            with self.assertRaises(state_store.StateStoreError) as ctx:
                state_store.save_dlid_record(self.root, bad, make_record())
            self.assertEqual(ctx.exception.kind, "invalid")


class ReadFailureTest(StoreTestCase):
    def test_missing(self):
        for load, key in (
            (state_store.load_dlid_record, "X"),
            (state_store.load_toc_document, "X"),
            (state_store.load_confirmed_toc, "X"),
        ):
            with self.assertRaises(state_store.StateStoreError) as ctx:
                load(self.root, key)
            self.assertEqual(ctx.exception.kind, "missing")

    def test_corrupt_json(self):
        state_store.save_dlid_record(self.root, SKILL, make_record())
        path = state_store.dlid_record_path(self.root, "ABCDEFGH1234")
        path.write_bytes(b"{not json")
        with self.assertRaises(state_store.StateStoreError) as ctx:
            state_store.load_dlid_record(self.root, "ABCDEFGH1234")
        self.assertEqual(ctx.exception.kind, "corrupt")
        # 理由はパスを含まず、例外の文はパスを 1 回だけ持つ
        self.assertEqual(ctx.exception.path, path)
        self.assertNotIn(str(path), ctx.exception.reason)
        self.assertEqual(str(ctx.exception).count(str(path)), 1)

    def test_corrupt_utf8(self):
        state_store.save_toc_document(self.root, SKILL, make_toc_info())
        state_store.toc_document_path(self.root, "ABCDEFGH1234").write_bytes(
            b"\xff\xfe"
        )
        with self.assertRaises(state_store.StateStoreError) as ctx:
            state_store.load_toc_document(self.root, "ABCDEFGH1234")
        self.assertEqual(ctx.exception.kind, "corrupt")

    def test_corrupt_schema(self):
        self.save_toc()
        state_store.confirmed_toc_path(self.root, "main").write_text(
            '{"toc_key": "main"}'
        )
        with self.assertRaises(state_store.StateStoreError) as ctx:
            state_store.load_confirmed_toc(self.root, "main")
        self.assertEqual(ctx.exception.kind, "corrupt")

    def test_corrupt_last_check_result_of_unhashable_type_is_corrupt(self):
        # result が list・dict でも、TypeError ではなく corrupt（読取り）・invalid（保存）で失敗する
        for bad in ([], {}):
            with self.subTest(bad=bad):
                toc = make_toc(last_checks=[{"doc_link_id": "A", "result": bad}])
                with self.assertRaises(state_store.StateStoreError) as ctx:
                    state_store.save_confirmed_toc(self.root, SKILL, toc)
                self.assertEqual(ctx.exception.kind, "invalid")
                self.save_toc()
                # 最終検査状態は、その文書の[DLID 索引]の記録のファイルにある
                path = state_store.dlid_record_path(self.root, "A")
                text = path.read_text(encoding="utf-8").replace(
                    '"result": "unprocessed"', f'"result": {json.dumps(bad)}'
                )
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(state_store.StateStoreError) as ctx:
                    state_store.load_confirmed_toc(self.root, "main")
                self.assertEqual(ctx.exception.kind, "corrupt")

    def test_a_record_in_the_old_layout_says_it_needs_the_migration(self):
        old_form = {
            **make_record("A"),
            **make_toc_info("A"),
            "applied_hash": None,
        }
        path = state_store.dlid_record_path(self.root, "A")
        path.parent.mkdir(parents=True)
        path.write_bytes(state_store.serialize(old_form))
        with self.assertRaises(state_store.StateStoreError) as ctx:
            state_store.load_dlid_record(self.root, "A")
        self.assertEqual(ctx.exception.kind, "corrupt")
        self.assertIn("移行", str(ctx.exception))

    def test_corrupt_id_mismatch(self):
        state_store.save_dlid_record(self.root, SKILL, make_record("A"))
        state_store.dlid_record_path(self.root, "B").write_bytes(
            state_store.dlid_record_path(self.root, "A").read_bytes()
        )
        with self.assertRaises(state_store.StateStoreError) as ctx:
            state_store.load_dlid_record(self.root, "B")
        self.assertEqual(ctx.exception.kind, "corrupt")

    def test_unreadable_when_path_is_directory(self):
        path = state_store.dlid_record_path(self.root, "D")
        path.mkdir(parents=True)
        with self.assertRaises(state_store.StateStoreError) as ctx:
            state_store.load_dlid_record(self.root, "D")
        self.assertEqual(ctx.exception.kind, "unreadable")

    @unittest.skipIf(os.geteuid() == 0, "root は権限で拒否されない")
    def test_unreadable_when_permission_denied(self):
        state_store.save_dlid_record(self.root, SKILL, make_record())
        path = state_store.dlid_record_path(self.root, "ABCDEFGH1234")
        path.chmod(0)
        self.addCleanup(path.chmod, stat.S_IRUSR | stat.S_IWUSR)
        with self.assertRaises(state_store.StateStoreError) as ctx:
            state_store.load_dlid_record(self.root, "ABCDEFGH1234")
        self.assertEqual(ctx.exception.kind, "unreadable")

    def test_list_ignores_files_that_are_not_json(self):
        self.assertEqual(state_store.list_dlid_ids(self.root), [])
        state_store.save_dlid_record(self.root, SKILL, make_record("ID1"))
        state_store.save_toc_document(self.root, SKILL, make_toc_info("ID1"))
        for directory in (
            self.root / ".doc-link" / "documents",
            self.root / ".doc-link" / "toc",
            self.root / ".doc-link" / "toc" / "documents",
        ):
            directory.mkdir(parents=True, exist_ok=True)
            for name in (".DS_Store", "stray.txt", "x.json.orig"):
                (directory / name).write_text("x")
        self.assertEqual(state_store.list_dlid_ids(self.root), ["ID1"])
        self.assertEqual(state_store.list_toc_document_ids(self.root), ["ID1"])
        self.assertEqual(state_store.list_toc_keys(self.root), [])


class DocumentScopeTest(StoreTestCase):
    """[文書スコープ]の保存・読取り・一覧（DES-003 §2、AC-060）。"""

    def scope(self, key="specs", **overrides):
        value = {"key": key, "paths": [], "dirs": ["docs"], "exclude": []}
        value.update(overrides)
        return value

    def test_save_then_load_returns_the_normalized_scope(self):
        self.assertTrue(
            state_store.save_document_scope(
                self.root,
                SKILL,
                self.scope(paths=["b.md", "a.md", "a.md"], exclude=["z", "y"]),
            )
        )
        self.assertEqual(
            state_store.load_document_scope(self.root, "specs"),
            {
                "key": "specs",
                "paths": ["a.md", "b.md"],
                "dirs": ["docs"],
                "exclude": ["y", "z"],
            },
        )

    def test_the_same_content_is_not_rewritten_and_a_change_is(self):
        self.assertTrue(state_store.save_document_scope(self.root, SKILL, self.scope()))
        self.assertFalse(
            state_store.save_document_scope(
                self.root, SKILL, self.scope(dirs=["docs", "docs"])
            )
        )
        self.assertTrue(
            state_store.save_document_scope(self.root, SKILL, self.scope(dirs=["x"]))
        )

    def test_the_record_lives_under_scopes_with_an_encoded_key(self):
        state_store.save_document_scope(self.root, SKILL, self.scope(key="a/b"))
        path = state_store.document_scope_path(self.root, "a/b")
        self.assertEqual(path.parent, self.root / ".doc-link" / "scopes")
        self.assertTrue(path.is_file())
        self.assertEqual(state_store.list_scope_keys(self.root), ["a/b"])

    def test_the_list_is_sorted_and_empty_without_records(self):
        self.assertEqual(state_store.list_scope_keys(self.root), [])
        for key in ("rules", "specs", "design"):
            state_store.save_document_scope(self.root, SKILL, self.scope(key=key))
        self.assertEqual(
            state_store.list_scope_keys(self.root), ["design", "rules", "specs"]
        )

    def test_a_missing_record_is_missing(self):
        with self.assertRaises(state_store.StateStoreError) as caught:
            state_store.load_document_scope(self.root, "none")
        self.assertEqual(caught.exception.kind, state_store.KIND_MISSING)

    def test_a_broken_record_is_corrupt(self):
        state_store.save_document_scope(self.root, SKILL, self.scope())
        path = state_store.document_scope_path(self.root, "specs")
        for text in (
            "{",
            '{"key": "specs"}',
            '{"key": "other", "paths": [], "dirs": [], "exclude": []}',
        ):
            with self.subTest(text=text):
                path.write_text(text, encoding="utf-8")
                with self.assertRaises(state_store.StateStoreError) as caught:
                    state_store.load_document_scope(self.root, "specs")
                self.assertEqual(caught.exception.kind, state_store.KIND_CORRUPT)

    def test_an_invalid_scope_is_not_saved(self):
        for scope in (
            self.scope(key=""),
            self.scope(paths="a.md"),
            self.scope(dirs=[1]),
            {"key": "k", "paths": [], "dirs": []},
            {**self.scope(), "extra": 1},
        ):
            with self.subTest(scope=scope):
                with self.assertRaises(state_store.StateStoreError) as caught:
                    state_store.save_document_scope(self.root, SKILL, scope)
                self.assertEqual(caught.exception.kind, state_store.KIND_INVALID)
        self.assertEqual(state_store.list_scope_keys(self.root), [])


class FileNameMappingTest(StoreTestCase):
    def test_roundtrip_for_awkward_ids(self):
        for value in ("a/b", "..", ".", "日本語", "A b%c", "con:x?*", "a\\b", "\x00"):
            encoded = state_store.encode_name(value)
            self.assertRegex(encoded, r"^[A-Za-z0-9_%-]+$")
            self.assertEqual(state_store.decode_name(encoded), value)

    def test_injective_and_safe_for_save(self):
        ids = ["a/b", "a%2Fb", "..", "日本語"]
        for doc_id in ids:
            state_store.save_dlid_record(self.root, SKILL, make_record(doc_id))
        self.assertEqual(sorted(state_store.list_dlid_ids(self.root)), sorted(ids))
        for doc_id in ids:
            self.assertEqual(
                state_store.load_dlid_record(self.root, doc_id)["doc_link_id"], doc_id
            )
        self.assertEqual(
            [p.parent for p in (self.root / ".doc-link" / "documents").iterdir()],
            [self.root / ".doc-link" / "documents"] * len(ids),
        )

    def test_empty_and_too_long_rejected(self):
        for bad in ("", "x" * 201, "日" * 70):
            with self.assertRaises(state_store.StateStoreError) as ctx:
                state_store.encode_name(bad)
            self.assertEqual(ctx.exception.kind, "invalid")

    def test_case_collision_is_not_silently_overwritten(self):
        state_store.save_dlid_record(self.root, SKILL, make_record("abc"))
        path_lower = state_store.dlid_record_path(self.root, "abc")
        # 大文字小文字を区別しない環境を模す: 別 ID の要求が既存ファイルに当たる
        with mock.patch("state_store.dlid_record_path", return_value=path_lower):
            with self.assertRaises(state_store.StateStoreError) as ctx:
                state_store.save_dlid_record(self.root, SKILL, make_record("ABC"))
        self.assertEqual(ctx.exception.kind, "invalid")
        self.assertEqual(
            state_store.load_dlid_record(self.root, "abc")["doc_link_id"], "abc"
        )


class SplitStorageTest(StoreTestCase):
    """[DLID 索引]の記録・[ToC]の文書ごとの情報・[確定 ToC]のファイルは、それぞれ自分の値だけを持つ。"""

    def test_toc_file_holds_only_key_level_values(self):
        self.save_toc()
        stored = json.loads(
            state_store.confirmed_toc_path(self.root, "main").read_text("utf-8")
        )
        # 対象指定は持たない（対象範囲の唯一の定義は[文書スコープ]）
        self.assertEqual(sorted(stored), ["documents", "toc_key", "version"])
        self.assertEqual(stored["documents"], ["A", "B"])

    def test_a_toc_file_that_still_holds_a_target_spec_is_corrupt(self):
        # 対象指定を[確定 ToC]が持つ旧配置は、読まずに失敗する（移行ツールが、[文書スコープ]へ移して除く）
        self.save_toc()
        path = state_store.confirmed_toc_path(self.root, "main")
        stored = json.loads(path.read_text("utf-8"))
        path.write_bytes(
            state_store.serialize({**stored, "target_spec": {"dirs": ["docs"]}})
        )
        with self.assertRaises(state_store.StateStoreError) as caught:
            state_store.load_confirmed_toc(self.root, "main")
        self.assertEqual(caught.exception.kind, state_store.KIND_CORRUPT)

    def test_the_record_holds_the_facts(self):
        self.save_toc()
        record_a = state_store.load_dlid_record(self.root, "A")
        self.assertEqual(record_a["indexed_hash"], "a" * 64)
        self.assertEqual(
            record_a["sections"],
            [
                {
                    "section_id": "S1",
                    "heading": "見出し",
                    "position": 0,
                    "content_hash": "c" * 64,
                }
            ],
        )
        self.assertEqual(len(record_a["references"]), 1)
        self.assertNotIn("source_doc_id", record_a["references"][0])
        self.assertEqual(record_a["references"][0]["target_doc_id"], "B")
        self.assertEqual(record_a["last_check"], {"result": "unprocessed"})
        record_b = state_store.load_dlid_record(self.root, "B")
        self.assertEqual(record_b["indexed_hash"], "b" * 64)
        self.assertEqual(record_b["sections"], [])
        self.assertEqual(record_b["references"], [])
        self.assertIsNone(record_b["last_check"])

    def test_the_toc_document_holds_the_applied_hash_and_no_facts(self):
        self.save_toc()
        info = state_store.load_toc_document(self.root, "A")
        self.assertEqual(info["applied_hash"], "a" * 64)
        self.assertEqual(
            sorted(info),
            sorted(
                [
                    "doc_link_id",
                    "title",
                    "purpose",
                    "summary",
                    "tasks",
                    "keywords",
                    "content_hash",
                    "applied_hash",
                ]
            ),
        )

    def test_the_record_is_readable_without_any_toc(self):
        state_store.save_dlid_record(self.root, SKILL, make_record("N"))
        self.assertFalse((self.root / ".doc-link" / "toc").exists())
        self.assertEqual(
            state_store.load_dlid_record(self.root, "N")["path"], "docs/a.md"
        )

    def test_loaded_toc_is_assembled_from_the_infos_and_records(self):
        toc = make_toc()
        self.save_toc(toc)
        loaded = state_store.load_confirmed_toc(self.root, "main")
        self.assertEqual(sorted(loaded), sorted(state_store.CONFIRMED_TOC_FIELDS))
        for name in ("documents", "sections", "references", "last_checks"):
            self.assertCountEqual(loaded[name], toc[name])
        self.assertEqual(loaded["version"], 1)

    def test_reverse_references_are_derived_from_the_references(self):
        bogus = make_toc(
            reverse_references=[
                {
                    "target_doc_id": "X",
                    "target_section_id": None,
                    "source_doc_id": "Y",
                    "source_section_id": None,
                }
            ]
        )
        self.save_toc(bogus)
        loaded = state_store.load_confirmed_toc(self.root, "main")
        self.assertEqual(loaded["reverse_references"], make_toc()["reverse_references"])
        self.assertEqual(
            state_store.derive_reverse_references(make_toc()["references"]),
            make_toc()["reverse_references"],
        )

    def test_value_of_a_shared_document_is_the_same_from_every_key(self):
        self.save_toc(make_toc("one"))
        two = make_toc(
            "two",
            documents=[{"doc_link_id": "A", "applied_hash": "f" * 64}],
            sections=[],
            references=[],
            reverse_references=[],
            last_checks=[],
        )
        state_fixtures.save_confirmed_toc(self.root, SKILL, two)
        for key in ("one", "two"):
            loaded = state_store.load_confirmed_toc(self.root, key)
            applied = {d["doc_link_id"]: d["applied_hash"] for d in loaded["documents"]}
            self.assertEqual(applied["A"], "f" * 64)
            self.assertEqual(
                [s for s in loaded["sections"] if s["doc_link_id"] == "A"], []
            )
        # キーごとに決まる値（所属）は、ほかのキーの保存で変わらない
        one = state_store.load_confirmed_toc(self.root, "one")
        self.assertEqual(sorted(d["doc_link_id"] for d in one["documents"]), ["A", "B"])

    def test_saving_summary_fields_keeps_the_applied_hash(self):
        self.save_toc()
        state_store.save_toc_document(self.root, SKILL, make_toc_info("A", title="新"))
        info = state_store.load_toc_document(self.root, "A")
        self.assertEqual(info["title"], "新")
        self.assertEqual(info["applied_hash"], "a" * 64)

    def test_saving_the_path_keeps_the_facts(self):
        self.save_toc()
        record = state_store.load_dlid_record(self.root, "A")
        record["path"] = "moved/a.md"
        state_store.save_dlid_record(self.root, SKILL, record)
        loaded = state_store.load_dlid_record(self.root, "A")
        self.assertEqual(loaded["path"], "moved/a.md")
        self.assertEqual(loaded["indexed_hash"], "a" * 64)
        self.assertEqual(len(loaded["sections"]), 1)

    def test_a_toc_document_not_yet_in_any_toc_has_no_applied_hash(self):
        state_store.save_toc_document(self.root, SKILL, make_toc_info("N"))
        self.assertIsNone(state_store.load_toc_document(self.root, "N")["applied_hash"])

    def test_saving_a_toc_without_a_members_files_fails_and_writes_nothing(self):
        for missing in ("toc_document", "record"):
            with self.subTest(missing=missing):
                root = Path(tempfile.mkdtemp(dir=self.root))
                if missing == "toc_document":
                    state_store.save_dlid_record(root, SKILL, make_record("A"))
                else:
                    state_store.save_toc_document(root, SKILL, make_toc_info("A"))
                with self.assertRaises(state_store.StateStoreError) as ctx:
                    state_store.save_confirmed_toc(
                        root,
                        SKILL,
                        make_toc(
                            documents=[{"doc_link_id": "A", "applied_hash": "a" * 64}],
                            sections=[],
                            references=[],
                            reverse_references=[],
                            last_checks=[],
                        ),
                    )
                self.assertEqual(ctx.exception.kind, "invalid")
                self.assertFalse(state_store.confirmed_toc_path(root, "main").exists())

    def test_values_of_a_document_outside_the_toc_are_rejected(self):
        self.save_members(make_toc())
        for name, entry in (
            ("sections", {**make_toc()["sections"][0], "doc_link_id": "X"}),
            ("references", {**make_toc()["references"][0], "source_doc_id": "X"}),
            (
                "last_checks",
                {"doc_link_id": "X", "result": "success"},
            ),
        ):
            with self.subTest(field=name):
                with self.assertRaises(state_store.StateStoreError) as ctx:
                    state_store.save_confirmed_toc(
                        self.root, SKILL, make_toc(**{name: [entry]})
                    )
                self.assertEqual(ctx.exception.kind, "invalid")
        self.assertFalse(state_store.confirmed_toc_path(self.root, "main").exists())

    def test_failure_while_writing_keeps_the_old_toc_file(self):
        self.save_toc()
        old = state_store.confirmed_toc_path(self.root, "main").read_bytes()
        changed = make_toc(
            version=2,
            documents=[
                {"doc_link_id": "B", "applied_hash": "d" * 64},
                {"doc_link_id": "A", "applied_hash": "e" * 64},
            ],
        )
        with mock.patch("state_store.os.replace", side_effect=OSError("boom")):
            with self.assertRaises(state_store.StateStoreError) as ctx:
                state_store.save_confirmed_toc(self.root, SKILL, changed)
        self.assertEqual(ctx.exception.kind, "write")
        self.assertEqual(
            state_store.confirmed_toc_path(self.root, "main").read_bytes(), old
        )
        self.assertEqual(self.temp_files(), [])

    def test_a_missing_file_of_a_member_is_not_reported_as_an_unbuilt_toc(self):
        for victim, path_of in (
            ("toc_document", state_store.toc_document_path),
            ("record", state_store.dlid_record_path),
        ):
            with self.subTest(victim=victim):
                root = Path(tempfile.mkdtemp(dir=self.root))
                self.save_toc(root=root)
                path_of(root, "B").unlink()
                with self.assertRaises(state_store.StateStoreError) as ctx:
                    state_store.load_confirmed_toc(root, "main")
                self.assertEqual(ctx.exception.kind, "corrupt")
                self.assertEqual(ctx.exception.path, path_of(root, "B"))

    def test_member_without_an_applied_hash_is_corrupt(self):
        self.save_toc()
        info = state_store.load_toc_document(self.root, "B")
        info["applied_hash"] = None
        state_store.save_toc_document(self.root, SKILL, info)
        with self.assertRaises(state_store.StateStoreError) as ctx:
            state_store.load_confirmed_toc(self.root, "main")
        self.assertEqual(ctx.exception.kind, "corrupt")

    def test_load_all_dlid_records_includes_documents_outside_every_toc(self):
        self.save_toc()
        state_store.save_dlid_record(self.root, SKILL, make_record("N"))
        records = state_store.load_all_dlid_records(self.root)
        self.assertEqual([r["doc_link_id"] for r in records], ["A", "B", "N"])
        self.assertIsNone(records[-1]["indexed_hash"])

    def test_a_broken_record_fails_the_whole_listing(self):
        self.save_toc()
        state_store.dlid_record_path(self.root, "B").write_bytes(b"{broken")
        with self.assertRaises(state_store.StateStoreError) as ctx:
            state_store.load_all_dlid_records(self.root)
        self.assertEqual(ctx.exception.kind, "corrupt")


class DecodeNameTest(unittest.TestCase):
    def test_a_name_that_is_not_the_encoded_form_is_corrupt(self):
        # 符号化の形でない、UTF-8 でない、符号化しなくてよい文字を符号化している
        for name in ("a b", "%zz", "%FF", "%61"):
            with self.subTest(name=name):
                with self.assertRaises(state_store.StateStoreError) as caught:
                    state_store.decode_name(name)
                self.assertEqual(caught.exception.kind, state_store.KIND_CORRUPT)


if __name__ == "__main__":
    unittest.main()
