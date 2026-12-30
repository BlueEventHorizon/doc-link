import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[3] / "plugins" / "doc-link" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import state_store  # noqa: E402
import toc_previous  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase  # noqa: E402
import state_fixtures  # noqa: E402

KEY = "k"
SKILL = "index-docs"


class TocPreviousTest(ProjectTestCase):
    def save_toc(self, ids=("A", "B")):
        state_fixtures.save_confirmed_toc(
            self.root,
            "test",
            {
                "toc_key": KEY,
                "version": 1,
                "documents": [{"doc_link_id": i, "applied_hash": "h"} for i in ids],
                "sections": [],
                "references": [],
                "reverse_references": [],
                "last_checks": [],
            },
        )

    def save(self):
        return toc_previous.save(self.root, SKILL, KEY)

    def load(self):
        return toc_previous.load(self.root, SKILL, KEY)

    def test_nothing_is_kept_without_a_confirmed_toc(self):
        self.assertFalse(self.save())
        self.assertEqual(self.load(), {})

    def test_the_records_of_the_members_are_kept(self):
        self.save_toc()
        state_fixtures.record_path(self.root, "test", "C", "c.md")
        self.assertTrue(self.save())
        kept = self.load()
        self.assertEqual(sorted(kept), ["A", "B"])
        self.assertEqual(kept["A"], state_store.load_dlid_record(self.root, "A"))

    def test_the_first_values_stay_until_they_are_cleared(self):
        self.save_toc()
        self.save()
        state_fixtures.record_path(self.root, "test", "A", "moved.md")
        self.assertFalse(self.save())
        self.assertEqual(self.load()["A"]["path"], "A.md")
        toc_previous.clear(self.root, SKILL, KEY)
        self.assertEqual(self.load(), {})
        self.assertTrue(self.save())
        self.assertEqual(self.load()["A"]["path"], "moved.md")

    def test_a_missing_record_is_left_out(self):
        self.save_toc()
        state_store.dlid_record_path(self.root, "B").unlink()
        self.assertTrue(self.save())
        self.assertEqual(sorted(self.load()), ["A"])

    def test_a_broken_toc_is_an_error(self):
        self.save_toc()
        state_store.confirmed_toc_path(self.root, KEY).write_bytes(b"{broken")
        with self.assertRaises(state_store.StateStoreError):
            self.save()

    def test_a_broken_file_is_an_error(self):
        self.save_toc()
        self.save()
        path = toc_previous.path_of(self.root, SKILL, KEY)
        other = b'{"toc_key": "other", "records": []}'
        for data in (b"\xff", b"{", b"[]", b'{"toc_key": "k"}', other):
            with self.subTest(data=data):
                path.write_bytes(data)
                with self.assertRaises(state_store.StateStoreError) as caught:
                    self.load()
                self.assertEqual(caught.exception.kind, state_store.KIND_CORRUPT)

    def test_clearing_without_a_file_does_nothing(self):
        toc_previous.clear(self.root, SKILL, KEY)


if __name__ == "__main__":
    unittest.main()
