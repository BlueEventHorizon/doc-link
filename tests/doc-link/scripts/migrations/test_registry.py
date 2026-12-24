"""移行ステップの一覧（registry）の試験。"""

import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[4] / "plugins" / "doc-link" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

from migrations import dlid_comments, registry, state_layout  # noqa: E402


class RegistryTest(unittest.TestCase):
    def test_steps_are_listed_in_the_order_they_run(self):
        self.assertEqual(registry.names(), ["state-layout", "dlid-comments"])

    def test_every_step_declares_the_interface(self):
        for step in registry.STEPS:
            for attribute in ("NAME", "SINCE", "REQUIRED", "NEEDS_TARGET", "SUMMARY"):
                self.assertTrue(hasattr(step, attribute), (step.__name__, attribute))
            self.assertTrue(callable(step.run), step.__name__)

    def test_step_names_are_unique(self):
        names = registry.names()
        self.assertEqual(len(names), len(set(names)))

    def test_get_returns_the_step_by_name(self):
        self.assertIs(registry.get("state-layout"), state_layout)
        self.assertIs(registry.get("dlid-comments"), dlid_comments)
        with self.assertRaises(KeyError):
            registry.get("unknown")

    def test_without_a_request_only_the_required_steps_are_selected(self):
        self.assertEqual(registry.select(None), [state_layout])
        self.assertEqual(registry.select([]), [state_layout])

    def test_a_requested_step_runs_after_the_required_ones(self):
        self.assertEqual(
            registry.select(["dlid-comments"]), [state_layout, dlid_comments]
        )

    def test_a_required_step_runs_once_even_when_it_is_requested(self):
        self.assertEqual(registry.select(["state-layout"]), [state_layout])

    def test_an_unknown_step_is_rejected(self):
        with self.assertRaises(KeyError):
            registry.select(["unknown"])


if __name__ == "__main__":
    unittest.main()
