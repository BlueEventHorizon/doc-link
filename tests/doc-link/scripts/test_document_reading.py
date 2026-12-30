import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))

import document_reading as dr  # noqa: E402
import state_store  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase  # noqa: E402


class SomeFailure(dr.ProblemsError):
    pass


class ProblemTest(unittest.TestCase):
    def test_the_path_is_shown_once_before_the_reason(self):
        self.assertEqual(dr.Problem("a.md", "理由").describe(), "a.md: 理由")

    def test_a_problem_without_a_path_is_described_by_its_reason_alone(self):
        self.assertEqual(dr.Problem(None, "理由").describe(), "理由")

    def test_the_failure_keeps_the_kind_and_every_problem_in_its_text(self):
        failure = SomeFailure(
            "kind", iter([dr.Problem("a.md", "x"), dr.Problem(None, "y")])
        )
        self.assertEqual(failure.kind, "kind")
        self.assertEqual([p.path for p in failure.problems], ["a.md", None])
        self.assertEqual(str(failure), "kind: a.md: x; y")


class StateProblemTest(unittest.TestCase):
    ERROR = state_store.StateStoreError(
        state_store.KIND_CORRUPT, "壊れている", Path("/p/x.json")
    )

    def test_the_path_of_the_state_is_shown_once(self):
        problem = dr.state_problem(self.ERROR)
        self.assertEqual(problem.describe(), "/p/x.json: 壊れている")
        self.assertEqual(problem.state_kind, state_store.KIND_CORRUPT)

    def test_the_context_comes_before_the_reason(self):
        problem = dr.state_problem(self.ERROR, "dl-aaaaaa", "記録を読めない")
        self.assertEqual(problem.describe(), "/p/x.json: 記録を読めない: 壊れている")

    def test_the_subject_is_used_only_when_the_error_has_no_path(self):
        error = state_store.StateStoreError(state_store.KIND_INVALID, "不正な ID")
        self.assertEqual(
            dr.state_problem(error, "dl-aaaaaa").describe(), "dl-aaaaaa: 不正な ID"
        )
        self.assertEqual(dr.state_problem(error).describe(), "不正な ID")


class ReadTest(ProjectTestCase):
    def test_the_texts_are_returned_in_the_given_order(self):
        self.write("a.md", "a\r\n")
        self.write("b.md", "b")
        self.assertEqual(
            dr.read_texts(self.root, iter(["b.md", "a.md"]), SomeFailure),
            [("b.md", "b"), ("a.md", "a\r\n")],
        )

    def test_every_unreadable_document_is_reported_with_its_path_once(self):
        self.write("a.md", "a")
        self.write("bad.md", b"\xff\xfe\x00")
        with self.assertRaises(SomeFailure) as caught:
            dr.read_texts(self.root, ["bad.md", "a.md", "gone.md"], SomeFailure)
        failure = caught.exception
        self.assertEqual(failure.kind, dr.FAILURE_DOCUMENT_UNREADABLE)
        self.assertEqual([p.path for p in failure.problems], ["bad.md", "gone.md"])
        self.assertIn("UTF-8", failure.problems[0].reason)
        self.assertEqual(failure.problems[1].describe().count("gone.md"), 1)


if __name__ == "__main__":
    unittest.main()
