"""`link_check`（参照の照合）のテスト。

クラスは、DES-016 §4.3 の種別の表、判定材料の表、§10「参照の検査」の項目、§4.2 の一覧と読み取りの条件の順に並べる。
"""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase  # noqa: E402

import document_reading  # noqa: E402
import link_check  # noqa: E402
import markdown_files  # noqa: E402
import state_store  # noqa: E402
from content_hash import (  # noqa: E402
    document_content_hash,
    section_content_hashes,
    title_value,
)
from link_check import AnchorAfter, DlidLocation, SameNameHeading  # noqa: E402

DOC_M = "dl-00000m"
DOC_A = "dl-00000a"
DOC_B = "dl-00000b"
SEC_1 = "dl-000001"
SEC_2 = "dl-000002"
GONE = "dl-zzzzzz"
HASH = "a" * 12


def doc(dlid, body="# 題\n"):
    return f"---\ndoc_link_id: {dlid}\n---\n{body}"


def section(dlid, name="節"):
    return f"# {name}<!-- {dlid} -->\n"


A = doc(DOC_A, section(SEC_1) + "\n本文\n")


class LinkCheckTestCase(ProjectTestCase):
    def check(self, *sources, follow=False):
        return link_check.check(self.root, sources, follow_outside=follow)

    def one(self, *sources, follow=False):
        """検出事項が 1 件だけの照合の、（検出事項、判定材料、結果）。"""
        result = self.check(*sources, follow=follow)
        self.assertEqual(len(result.findings), 1, result.findings)
        self.assertEqual(len(result.evidence), 1)
        return result.findings[0], result.evidence[0], result

    def main(self, body, path="src/m.md"):
        self.write(path, doc(DOC_M, body))

    def link(self, path, target):
        """`path` に、`target`（ルート相対か絶対のパス）を指すシンボリックリンクを置く。"""
        location = self.root / path
        location.parent.mkdir(parents=True, exist_ok=True)
        location.symlink_to(self.root / target)

    def scope(self, key="k", dirs=("docs",), exclude=()):
        state_store.save_document_scope(
            self.root,
            "test",
            {"key": key, "paths": [], "dirs": list(dirs), "exclude": list(exclude)},
        )

    def unreadable(self, path):
        self.write(path, b"\xff\xfe\x00")


COMMON = {"source_path": "src/m.md", "source_doc_id": DOC_M, "line": 4}


class FormalCategoryTest(LinkCheckTestCase):
    """§4.3 の、[正式な参照]の種別と項目。"""

    def formal(self, target, dlid=DOC_A, record=HASH):
        self.main(f'[r]: {target} "{record} {dlid}"\n')

    def expected(self, category, target, resolved, dlid=DOC_A, **items):
        return {
            **COMMON,
            "category": category,
            "target": target,
            "dlid": dlid,
            "recorded_hash": HASH,
            "resolved_path": resolved,
            **items,
        }

    def test_duplicate(self):
        self.write("docs/b.md", A)
        self.write("docs/a.md", A)
        self.formal("../docs/a.md")
        finding, _evidence, _result = self.one("src/m.md")
        self.assertEqual(
            finding,
            self.expected(
                "duplicate",
                "../docs/a.md",
                "docs/a.md",
                duplicate_paths=["docs/a.md", "docs/b.md"],
            ),
        )

    def test_unresolved_outside_root(self):
        self.formal("../../x.md")
        self.assertEqual(
            self.one("src/m.md")[0],
            self.expected(
                "unresolved", "../../x.md", None, unresolved_reason="outside_root"
            ),
        )

    def test_unresolved_absolute_path(self):
        self.write("docs/a.md", A)
        self.formal("/docs/a.md", GONE)
        self.assertEqual(
            self.one("src/m.md")[0],
            self.expected(
                "unresolved",
                "/docs/a.md",
                None,
                GONE,
                unresolved_reason="outside_root",
            ),
        )

    def test_unresolved_not_markdown(self):
        self.write("docs/x.html", "<p>")
        (self.root / "docs" / "dir.md").mkdir()
        for target in (
            "../docs/x.html",
            "../docs/none.txt",
            "../docs",
            "../docs/dir.md",
        ):
            with self.subTest(target=target):
                self.formal(target)
                self.assertEqual(
                    self.one("src/m.md")[0],
                    self.expected(
                        "unresolved",
                        target,
                        target[3:],
                        unresolved_reason="not_markdown",
                    ),
                )

    def test_missing_section(self):
        self.write("docs/a.md", A)
        self.write("docs/plain.md", "# P\n")
        self.unreadable("docs/bad.md")
        self.unreadable("docs/sub/bad.md")
        for path, doc_id in (("docs/a.md", DOC_A), ("docs/plain.md", None)):
            with self.subTest(path=path):
                self.formal(f"../{path}#x", GONE)
                self.assertEqual(
                    self.one("src/m.md")[0],
                    self.expected(
                        "missing_section",
                        f"../{path}#x",
                        path,
                        GONE,
                        target_doc_link_id=doc_id,
                        unreadable_files=["docs/bad.md"],
                    ),
                )

    def test_absent_shows_the_state_of_the_linked_directory(self):
        self.write("docs/a.md", A)
        self.write("docs/file.txt", "x")
        self.unreadable("docs/bad.md")
        for target, reason, unreadable in (
            ("../none/x.md", "directory_missing", []),
            ("../docs/file.txt/x.md", "not_directory", []),
            ("../docs/a.md/x.md", "not_directory", []),
            ("../docs/x.md", "not_found", ["docs/bad.md"]),
        ):
            with self.subTest(target=target):
                self.formal(target, GONE)
                self.assertEqual(
                    self.one("src/m.md")[0],
                    self.expected(
                        "absent",
                        target,
                        target[3:],
                        GONE,
                        absent_reason=reason,
                        unreadable_files=unreadable,
                    ),
                )

    def test_absent_in_an_unreadable_directory(self):
        self.write("locked/x.md", A)
        self.formal("../locked/x.md")
        real = os.listdir
        locked = str(self.root / "locked")

        def listdir(path="."):
            if os.path.realpath(path) == os.path.realpath(locked):
                raise PermissionError(13, "Permission denied")
            return real(path)

        with mock.patch.object(os, "listdir", side_effect=listdir):
            finding, _evidence, _result = self.one("src/m.md")
        self.assertEqual(finding["category"], "absent")
        self.assertEqual(finding["absent_reason"], "directory_unreadable")

    def test_path_mismatch(self):
        self.write("new/a.md", A)
        for dlid, kind in ((DOC_A, "document"), (SEC_1, "section")):
            with self.subTest(dlid=dlid):
                self.formal("../docs/a.md#節", dlid)
                self.assertEqual(
                    self.one("src/m.md")[0],
                    self.expected(
                        "path_mismatch",
                        "../docs/a.md#節",
                        "docs/a.md",
                        dlid,
                        current_path="new/a.md",
                        target_kind=kind,
                    ),
                )

    def test_path_mismatch_does_not_depend_on_where_the_target_is(self):
        self.formal("../docs/old.md")
        for path in ("docs/renamed.md", "docs/sub/deep/a.md", "far/a.md", "a.md"):
            with self.subTest(path=path):
                self.write(path, A)
                finding = self.one("src/m.md")[0]
                self.assertEqual(finding["category"], "path_mismatch")
                self.assertEqual(finding["current_path"], path)
                (self.root / path).unlink()

    def test_fragment_mismatch_of_a_section(self):
        self.write(
            "docs/a.md", '<a id="explicit"></a>\n\n' + section(SEC_1) + "\n# 別節\n"
        )
        for fragment, shown in (
            ("#old", "old"),
            ("", None),
            ("#", None),
            ("#explicit", "explicit"),
            ("#別節", "別節"),
        ):
            with self.subTest(fragment=fragment):
                self.formal(f"../docs/a.md{fragment}", SEC_1)
                self.assertEqual(
                    self.one("src/m.md")[0],
                    self.expected(
                        "fragment_mismatch",
                        f"../docs/a.md{fragment}",
                        "docs/a.md",
                        SEC_1,
                        fragment=shown,
                        current_anchor="節",
                        target_kind="section",
                    ),
                )

    def test_fragment_mismatch_of_a_document_has_no_current_anchor(self):
        self.write("docs/a.md", doc(DOC_A, '# 題\n\n```\n<a id="incode"></a>\n```\n'))
        for fragment in ("none", "incode"):
            with self.subTest(fragment=fragment):
                self.formal(f"../docs/a.md#{fragment}")
                finding = self.one("src/m.md")[0]
                self.assertEqual(finding["category"], "fragment_mismatch")
                self.assertEqual(finding["target_kind"], "document")
                self.assertIsNone(finding["current_anchor"])

    def test_an_empty_current_anchor_is_not_determined(self):
        self.write("docs/a.md", section(SEC_1, "！"))
        self.formal("../docs/a.md#x", SEC_1)
        finding = self.one("src/m.md")[0]
        self.assertEqual(finding["category"], "fragment_mismatch")
        self.assertIsNone(finding["current_anchor"])

    def test_a_reference_that_meets_several_conditions_gets_the_upper_category(self):
        self.write("docs/a.md", A)
        self.write("other/b.md", A)
        # 重複は、解決できないパス・無いパス・合わないフラグメントより先である
        for target in (
            "../../x.md",
            "../docs/x.html",
            "../none/x.md",
            "../docs/a.md#x",
        ):
            with self.subTest(target=target):
                self.formal(target)
                self.assertEqual(self.one("src/m.md")[0]["category"], "duplicate")
        (self.root / "other/b.md").unlink()
        # パスもフラグメントも合わなければ、パスの不一致である
        self.formal("../none/x.md#x")
        self.assertEqual(self.one("src/m.md")[0]["category"], "path_mismatch")

    def test_a_missing_record_is_null(self):
        self.main(f'[r]: x.md "{GONE}"\n')
        self.assertIsNone(self.one("src/m.md")[0]["recorded_hash"])

    def test_match(self):
        self.write(
            "docs/a.md",
            doc(
                DOC_A,
                '<a id="explicit"></a>\n\n<a name="legacy"></a>\n\n' + section(SEC_1),
            ),
        )
        cases = (
            ("", DOC_A, "document"),
            ("#", DOC_A, "document"),
            ("#節", DOC_A, "document"),
            ("#explicit", DOC_A, "document"),
            ("#legacy", DOC_A, "document"),
            ("#%E7%AF%80", SEC_1, "section"),
        )
        for fragment, dlid, kind in cases:
            with self.subTest(fragment=fragment):
                self.formal(f"../docs/a.md{fragment}", dlid)
                result = self.check("src/m.md")
                self.assertEqual(result.findings, [])
                self.assertEqual(
                    result.matched,
                    [
                        {
                            **COMMON,
                            "target": "../docs/a.md"
                            + fragment.replace("%E7%AF%80", "節"),
                            "dlid": dlid,
                            "resolved_path": "docs/a.md",
                            "target_kind": kind,
                        }
                    ],
                )


class PlainCategoryTest(LinkCheckTestCase):
    """§4.3 の、[正式な参照]でないリンクの種別と項目。"""

    def setUp(self):
        super().setUp()
        self.text = doc(
            DOC_A, f'<a id="explicit"></a>\n\n# 節 {SEC_1}\n\n## 識別子なし\n'
        )
        self.write("docs/a.md", self.text)
        self.document_title = f"{title_value(document_content_hash(self.text))} {DOC_A}"
        self.section_title = (
            f"{title_value(section_content_hashes(self.text)[0])} {SEC_1}"
        )

    def expected(self, target, kind="definition", **items):
        return {
            **COMMON,
            "category": "link_without_dlid",
            "target": target,
            "kind": kind,
            "resolved_path": "docs/a.md",
            "target_doc_link_id": DOC_A,
            **items,
        }

    def test_link_without_dlid(self):
        cases = {
            "": {"suggested_title": self.document_title},
            "#": {"suggested_title": self.document_title},
            "#explicit": {"suggested_title": self.document_title},
            f"#節-{SEC_1}": {"suggested_title": self.section_title},
            "#節": {
                "suggested_title": self.section_title,
                "current_anchor": f"節-{SEC_1}",
            },
            "#none": {"suggested_title_unavailable_reason": "fragment_unresolved"},
            "#識別子なし": {
                "suggested_title_unavailable_reason": "heading_without_dlid"
            },
        }
        for fragment, items in cases.items():
            target = f"../docs/a.md{fragment}"
            for body, kind in (
                (f"[r]: {target}\n", "definition"),
                (f'[r]: {target} "説明"\n', "definition"),
                (f"[x]({target})\n", "inline"),
            ):
                with self.subTest(body=body):
                    self.main(body)
                    self.assertEqual(
                        self.one("src/m.md")[0], self.expected(target, kind, **items)
                    )

    def test_inline_link_with_dlid(self):
        for title, recorded in ((f"{HASH} {DOC_A}", HASH), (f"説明 {DOC_A}", None)):
            with self.subTest(title=title):
                self.main(f'[x](../docs/a.md#節 "{title}")\n')
                self.assertEqual(
                    self.one("src/m.md")[0],
                    {
                        **COMMON,
                        "category": "inline_link_with_dlid",
                        "target": "../docs/a.md#節",
                        "dlid": DOC_A,
                        "recorded_hash": recorded,
                    },
                )

    def test_links_to_what_has_no_document_id_are_not_reported(self):
        self.write("docs/plain.md", "# P\n")
        self.write("docs/x.html", "<p>")
        self.write("build/a.md", self.text)
        self.main(
            "[a](../docs/plain.md) [b](../docs/none.md) [c](../docs/x.html)\n"
            "[d](../build/a.md) [e](../../out.md) [f](/docs/a.md) [g](../docs)\n\n"
            "[h]: ../docs/plain.md\n[i]: ../docs/none.md\n[j]: ../docs/x.html\n"
        )
        result = self.check("src/m.md")
        self.assertEqual(result.findings, [])
        self.assertEqual(result.unverified_links, [])

    def test_a_source_without_a_document_id_is_checked(self):
        self.write("src/m.md", "[x](../docs/a.md)\n")
        finding, _evidence, result = self.one("src/m.md")
        self.assertIsNone(finding["source_doc_id"])
        self.assertEqual(result.documents_without_id, ["src/m.md"])


class SameDocumentTest(LinkCheckTestCase):
    """同じ文書の中を指すリンクも、別の文書を指すリンクと同じに検出する。"""

    def test_every_form_is_found_the_same_way(self):
        self.write(
            "docs/m.md", doc(DOC_M, section(SEC_1) + "\n[x](#節) [y]() [z](m.md)\n")
        )
        result = self.check("docs/m.md")
        text = (self.root / "docs/m.md").read_text(encoding="utf-8")
        section_title = f"{title_value(section_content_hashes(text)[0])} {SEC_1}"
        document_title = f"{title_value(document_content_hash(text))} {DOC_M}"
        self.assertEqual(
            [
                (f["category"], f["target"], f["resolved_path"], f["suggested_title"])
                for f in result.findings
            ],
            [
                ("link_without_dlid", "#節", "docs/m.md", section_title),
                ("link_without_dlid", "", "docs/m.md", document_title),
                ("link_without_dlid", "m.md", "docs/m.md", document_title),
            ],
        )

    def test_a_document_without_an_id_has_no_findings(self):
        self.write("docs/m.md", "# 節\n\n[x](#節) [y](#none)\n")
        self.assertEqual(self.check("docs/m.md").findings, [])

    def test_a_formal_reference_with_an_empty_path(self):
        for dlid, kind in ((SEC_1, "section"), (DOC_M, "document")):
            with self.subTest(dlid=dlid):
                self.write(
                    "docs/m.md", doc(DOC_M, section(SEC_1) + f'\n[r]: #節 "{dlid}"\n')
                )
                (matched,) = self.check("docs/m.md").matched
                self.assertEqual(matched["resolved_path"], "docs/m.md")
                self.assertEqual(matched["target_kind"], kind)

    def test_a_section_moved_to_another_document_gets_a_path(self):
        self.write("docs/b.md", doc(DOC_B, section(SEC_1)))
        self.write("docs/m.md", doc(DOC_M, f'[r]: #節 "{SEC_1}"\n'))
        finding, evidence, _result = self.one("docs/m.md")
        self.assertEqual(finding["category"], "path_mismatch")
        self.assertEqual(evidence.relative_path, "b.md")


class EvidenceTest(LinkCheckTestCase):
    """§4.3 の、判定材料の表の各行。"""

    def test_definition_is_one_based_and_absent_for_inline_links(self):
        self.write("docs/a.md", A)
        self.main("[Ref]: ../docs/a.md#節\n")
        evidence = self.one("src/m.md")[1]
        self.assertEqual(evidence.definition.label, "Ref")
        self.assertEqual(evidence.definition.line, 4)
        self.assertFalse(evidence.definition.has_title)
        for name in ("destination", "path", "fragment", "title_position"):
            self.assertEqual(getattr(evidence.definition, name).line, 4, name)
        path = evidence.definition.path
        line = evidence.source_bytes.decode("utf-8").splitlines()[path.line - 1]
        self.assertEqual(line[path.start : path.end], "../docs/a.md")
        self.main("[x](../docs/a.md)\n")
        self.assertIsNone(self.one("src/m.md")[1].definition)

    def test_source_bytes_are_the_original_and_shared(self):
        content = (
            f'\ufeff題\r\n\r\n[a]: x.md "{GONE}"\r\n[b]: y.md "{GONE}"\r\n'
        ).encode()
        self.write("src/m.md", content)
        first, second = self.check("src/m.md").evidence
        self.assertEqual(first.source_bytes, content)
        self.assertIs(first.source_bytes, second.source_bytes)

    def test_dlid_locations(self):
        self.write("docs/a.md", doc(DOC_A, section(SEC_1) + "\n" + section(SEC_1)))
        self.write("docs/b.md", doc(SEC_1))
        self.main("[r]: ../docs/a.md#節\n")
        self.assertEqual(
            self.one("src/m.md")[1].dlid_locations,
            (
                DlidLocation("docs/a.md", "section", 4),
                DlidLocation("docs/a.md", "section", 6),
                DlidLocation("docs/b.md", "document", None),
            ),
        )

    def test_dlid_locations_use_the_first_listed_path_of_the_entity(self):
        self.write("docs/z.md", A)
        self.link("docs/b.md", "docs/z.md")
        self.main("[r]: ../docs/z.md\n")
        self.assertEqual(
            self.one("src/m.md")[1].dlid_locations,
            (DlidLocation("docs/b.md", "document", None),),
        )

    def test_same_name_headings(self):
        self.write(
            "docs/a.md",
            doc(DOC_A, section(SEC_1) + "\n# 節\n\n# 節-1\n\n" + section(SEC_2)),
        )
        for fragment, expected in (
            (
                "#節",
                (SameNameHeading(6, "節-1", None), SameNameHeading(10, "節-2", SEC_2)),
            ),
            (
                "#節-1",
                (SameNameHeading(4, "節", SEC_1), SameNameHeading(10, "節-2", SEC_2)),
            ),
            ("#節-1-1", ()),
            ("", ()),
        ):
            with self.subTest(fragment=fragment):
                self.main(f"[r]: ../docs/a.md{fragment}\n")
                self.assertEqual(self.one("src/m.md")[1].same_name_headings, expected)

    def test_same_name_headings_before_the_section_id(self):
        # 今のアンカーは違うが、付ける前は同じ名前だった
        self.write("docs/a.md", doc(DOC_A, f"# 節 {SEC_1}\n\n# 節 {SEC_2}\n"))
        self.main("[r]: ../docs/a.md#節\n")
        finding, evidence, _result = self.one("src/m.md")
        self.assertEqual(finding["current_anchor"], f"節-{SEC_1}")
        self.assertEqual(
            evidence.same_name_headings,
            (SameNameHeading(6, f"節-{SEC_2}", SEC_2),),
        )
        self.main(f"[r]: ../docs/a.md#節-{SEC_1}\n")
        self.assertEqual(self.one("src/m.md")[1].same_name_headings, ())

    def test_anchor_after(self):
        self.write("new/a.md", A)
        for target, dlid, expected in (
            ("../docs/a.md#節", SEC_1, AnchorAfter(True, None)),
            ("../docs/a.md#旧", SEC_1, AnchorAfter(False, "節")),
            ("../docs/a.md", SEC_1, AnchorAfter(False, "節")),
            ("../docs/a.md", DOC_A, AnchorAfter(True, None)),
            ("../docs/a.md#旧", DOC_A, AnchorAfter(False, None)),
        ):
            with self.subTest(target=target, dlid=dlid):
                self.main(f'[r]: {target} "{dlid}"\n')
                self.assertEqual(self.one("src/m.md")[1].anchor_after, expected)
        self.main(f'[r]: ../new/a.md#x "{SEC_1}"\n')
        self.assertIsNone(self.one("src/m.md")[1].anchor_after)

    def test_relative_path_of_a_path_mismatch(self):
        self.write("new/deep/a.md", A)
        self.main(f'[r]: ../docs/a.md "{DOC_A}"\n')
        evidence = self.one("src/m.md")[1]
        self.assertEqual(evidence.relative_path, "../new/deep/a.md")
        self.assertEqual(evidence.candidate_paths, ())

    def test_relative_path_is_absent_when_the_path_is_right(self):
        self.write("docs/a.md", A)
        self.main("[r]: ../docs/a.md\n")
        evidence = self.one("src/m.md")[1]
        self.assertIsNone(evidence.relative_path)
        self.assertEqual(evidence.candidate_paths, ())

    def test_candidate_paths_of_a_path_that_is_not_determined(self):
        self.write("new/a.md", A)
        self.link("new/b.md", "new/a.md")
        self.main(f'[r]: ../docs/a.md "{DOC_A}"\n')
        finding, evidence, _result = self.one("src/m.md")
        self.assertIsNone(finding["current_path"])
        self.assertEqual(finding["candidate_paths"], ["new/a.md", "new/b.md"])
        self.assertEqual(evidence.candidate_paths, ("new/a.md", "new/b.md"))
        self.assertIsNone(evidence.relative_path)


class SymlinkTest(LinkCheckTestCase):
    def test_references_through_links_in_the_project_match(self):
        self.write("real/a.md", A)
        self.link("docs/file.md", "real/a.md")
        self.link("docs/dir", "real")
        for follow in (False, True):
            for path in ("docs/file.md", "docs/dir/a.md", "real/a.md"):
                with self.subTest(follow=follow, path=path):
                    self.main(f'[r]: ../{path} "{DOC_A}"\n')
                    result = self.check("src/m.md", follow=follow)
                    self.assertEqual(result.findings, [])
                    self.assertEqual(result.matched[0]["resolved_path"], path)

    def test_the_entity_outside_the_root_depends_on_the_setting(self):
        inside = self.root / "project"
        self.write("outside/a.md", A)
        inside.mkdir()
        (inside / "file.md").symlink_to(self.root / "outside/a.md")
        (inside / "dir").symlink_to(self.root / "outside")
        self.root = inside
        for path in ("file.md", "dir/a.md"):
            with self.subTest(path=path):
                self.write("m.md", doc(DOC_M, f'[r]: {path} "{DOC_A}"\n'))
                self.assertEqual(len(self.check("m.md", follow=True).matched), 1)
                finding = self.one("m.md", follow=False)[0]
                self.assertEqual(finding["category"], "absent")
                self.assertEqual(finding["absent_reason"], "not_found")
                self.write("m.md", doc(DOC_M, f"[r]: {path}\n"))
                self.assertEqual(self.check("m.md", follow=False).findings, [])
                finding = self.one("m.md", follow=True)[0]
                self.assertEqual(finding["target_doc_link_id"], DOC_A)

    def test_a_moved_link_is_found_by_its_own_path(self):
        self.write("shared/a.md", A)
        self.link("docs/new/a.md", "shared/a.md")
        self.scope(dirs=["docs"])
        self.write("docs/m.md", doc(DOC_M, f'[r]: old/a.md "{DOC_A}"\n'))
        for follow in (False, True):
            with self.subTest(follow=follow):
                finding, evidence, _result = self.one("docs/m.md", follow=follow)
                self.assertEqual(finding["current_path"], "docs/new/a.md")
                self.assertEqual(evidence.relative_path, "new/a.md")

    def test_a_circular_link_ends_and_references_through_it_match(self):
        self.write("docs/a.md", A)
        self.link("docs/loop", "docs")
        self.main(f'[r]: ../docs/loop/loop/a.md "{DOC_A}"\n[s]: ../docs/loop/a.md\n')
        for follow in (False, True):
            with self.subTest(follow=follow):
                finding, _evidence, result = self.one("src/m.md", follow=follow)
                self.assertEqual(finding["resolved_path"], "docs/loop/a.md")
                self.assertEqual(
                    result.matched[0]["resolved_path"], "docs/loop/loop/a.md"
                )

    def test_a_source_reached_through_a_circular_link_gives_the_same_values(self):
        self.write("docs/a.md", doc(DOC_A, f'[r]: b.md "{DOC_B}"\n[s]: b.md\n'))
        self.write("docs/b.md", doc(DOC_B))
        self.link("docs/loop", "docs")
        plain, looped = (self.check(path) for path in ("docs/a.md", "docs/loop/a.md"))
        for found in (*looped.findings, *looped.matched):
            self.assertEqual(found.pop("source_path"), "docs/loop/a.md")
        for found in (*plain.findings, *plain.matched):
            found.pop("source_path")
        self.assertEqual(looped.findings, plain.findings)
        self.assertEqual(looped.matched, plain.matched)
        self.assertEqual(looped.evidence, plain.evidence)


class CaseOnlyDifferenceTest(LinkCheckTestCase):
    """大文字小文字だけが違うパス。区別する環境でも、しない環境でも、同じ結果になる。"""

    def setUp(self):
        super().setUp()
        self.write("Docs/A.md", A)

    def test_a_formal_reference_is_a_path_mismatch_to_the_actual_path(self):
        self.main(f'[r]: ../docs/a.md#節 "{SEC_1}"\n')
        finding, evidence, _result = self.one("src/m.md")
        self.assertEqual(finding["category"], "path_mismatch")
        self.assertEqual(finding["resolved_path"], "docs/a.md")
        self.assertEqual(finding["current_path"], "Docs/A.md")
        self.assertEqual(evidence.relative_path, "../Docs/A.md")
        self.assertEqual(evidence.anchor_after, AnchorAfter(True, None))

    def test_the_actual_path_wins_over_other_paths_of_the_entity(self):
        self.link("other/x.md", "Docs/A.md")
        self.main(f'[r]: ../docs/a.md "{DOC_A}"\n')
        self.assertEqual(self.one("src/m.md")[0]["current_path"], "Docs/A.md")

    def test_a_definition_without_a_title_gets_the_actual_path(self):
        self.main("[r]: ../docs/a.md\n")
        finding, evidence, _result = self.one("src/m.md")
        self.assertEqual(finding["category"], "link_without_dlid")
        self.assertEqual(finding["target_doc_link_id"], DOC_A)
        self.assertEqual(evidence.relative_path, "../Docs/A.md")
        self.assertEqual(evidence.candidate_paths, ())

    def test_an_inline_link_has_no_path_to_write(self):
        self.main("[x](../docs/a.md)\n")
        finding, evidence, _result = self.one("src/m.md")
        self.assertEqual(finding["target_doc_link_id"], DOC_A)
        self.assertIsNone(evidence.relative_path)

    def test_a_missing_dlid_is_absent_and_not_a_missing_section(self):
        self.main(f'[r]: ../docs/a.md "{GONE}"\n')
        finding = self.one("src/m.md")[0]
        self.assertEqual(finding["category"], "absent")
        self.assertEqual(finding["absent_reason"], "directory_missing")
        self.main(f'[r]: ../Docs/a.md "{GONE}"\n')
        self.assertEqual(self.one("src/m.md")[0]["absent_reason"], "not_found")

    def test_several_actual_paths_are_not_chosen_from(self):
        # 区別しない環境では 2 つ置けないので、確認の結果を差し替える
        self.write("Docs/B.md", doc(DOC_B))
        actual = markdown_files.PathCheck(
            markdown_files.REASON_CASE_MISMATCH, ("Docs/A.md", "Docs/B.md")
        )
        self.main("[r]: ../docs/a.md\n")
        with mock.patch.object(markdown_files, "check_path", return_value=actual):
            finding, evidence, _result = self.one("src/m.md")
        self.assertIsNone(finding["resolved_path"])
        self.assertNotIn("suggested_title", finding)
        self.assertEqual(evidence.candidate_paths, ("Docs/A.md", "Docs/B.md"))


class SeveralPathsOfTheTargetTest(LinkCheckTestCase):
    """参照先に複数のパスで届くとき。"""

    def setUp(self):
        super().setUp()
        self.write("shared/a.md", A)
        self.link("docs/x.md", "shared/a.md")
        self.link("docs/y.md", "shared/a.md")
        self.main(f'[r]: ../old/a.md "{DOC_A}"\n')
        self.every = ["docs/x.md", "docs/y.md", "shared/a.md"]

    def assert_not_determined(self):
        finding, evidence, result = self.one("src/m.md")
        self.assertEqual(finding["category"], "path_mismatch")
        self.assertIsNone(finding["current_path"])
        self.assertEqual(finding["candidate_paths"], self.every)
        self.assertEqual(evidence.candidate_paths, tuple(self.every))
        return result

    def test_one_path_in_the_scopes_is_used(self):
        self.scope(dirs=["docs"], exclude=["docs/y.md"])
        finding, evidence, _result = self.one("src/m.md")
        self.assertEqual(finding["current_path"], "docs/x.md")
        self.assertNotIn("candidate_paths", finding)
        self.assertEqual(evidence.relative_path, "../docs/x.md")

    def test_an_exclusion_works_only_in_its_own_scope(self):
        self.scope(dirs=["docs"], exclude=["docs/y.md"])
        self.scope("other", dirs=["docs"])
        self.assert_not_determined()

    def test_two_paths_in_the_scopes_are_not_determined(self):
        self.scope(dirs=["docs"])
        self.assert_not_determined()

    def test_no_path_in_the_scopes_is_not_determined(self):
        self.scope(dirs=["src"])
        self.assert_not_determined()

    def test_an_unreadable_record_leaves_it_undetermined(self):
        self.scope(dirs=["docs"], exclude=["docs/y.md"])
        self.write(".doc-link/scopes/broken.json", "{")
        result = self.assert_not_determined()
        self.assertEqual([s["key"] for s in result.unreadable_scopes], ["broken"])
        self.assertTrue(result.unreadable_scopes[0]["reason"])
        (warning,) = result.warnings
        self.assertIn("1 件", warning)
        self.assertIn("unreadable_scopes", warning)

    def test_a_single_path_outside_the_scopes_is_used(self):
        (self.root / "docs/x.md").unlink()
        (self.root / "docs/y.md").unlink()
        self.write(".doc-link/scopes/broken.json", "{")
        self.assertEqual(self.one("src/m.md")[0]["current_path"], "shared/a.md")


class SeveralPathsOfTheSourceTest(LinkCheckTestCase):
    """参照元に、階層の違う複数のパスで届くとき。"""

    def source(self, body):
        """`src/m.md` に置き、`deep/er/m.md` からも届くようにする。一覧では `deep/er/m.md` が先である。"""
        self.main(body)
        if not (self.root / "deep/er").exists():
            self.link("deep/er/m.md", "src/m.md")

    def both(self):
        """2 つのパスのそれぞれを対象にした結果。`source_path` のほかが同じことを確かめて返す。"""
        results = []
        for path in ("src/m.md", "deep/er/m.md"):
            result = self.check(path)
            for found in (
                *result.findings,
                *result.matched,
                *result.unverified_links,
                *result.duplicate_definitions,
            ):
                self.assertEqual(found.pop("source_path"), path)
            results.append(result)
        self.assertEqual(results[0], results[1])
        return results[0]

    def test_a_link_that_reaches_from_any_path_matches(self):
        self.write("docs/a.md", A)
        self.source(f'[r]: ../docs/a.md "{DOC_A}"\n[s]: ../../docs/a.md "{DOC_A}"\n')
        result = self.both()
        self.assertEqual(result.findings, [])
        self.assertEqual(
            [found["resolved_path"] for found in result.matched], ["docs/a.md"] * 2
        )

    def test_the_first_path_that_reaches_gives_the_values(self):
        self.write("docs/a.md", A)
        self.write("deep/docs/a.md", "# 識別子の無い文書\n")
        self.source(f'[r]: ../docs/a.md#x "{SEC_1}"\n')
        (finding,) = self.both().findings
        self.assertEqual(finding["category"], "fragment_mismatch")
        self.assertEqual(finding["resolved_path"], "docs/a.md")

    def test_a_path_mismatch_with_different_relative_paths_is_not_determined(self):
        self.write("new/a.md", A)
        self.source(f'[r]: ../docs/a.md "{DOC_A}"\n')
        result = self.both()
        self.assertEqual(result.findings[0]["current_path"], "new/a.md")
        self.assertEqual(result.findings[0]["resolved_path"], "deep/docs/a.md")
        self.assertIsNone(result.evidence[0].relative_path)

    def test_a_path_mismatch_with_the_same_relative_path_is_determined(self):
        self.write("new/a.md", A)
        self.main(f'[r]: ../docs/a.md "{DOC_A}"\n')
        self.link("lib/m.md", "src/m.md")
        self.assertEqual(self.one("src/m.md")[1].relative_path, "../new/a.md")

    def test_a_case_only_difference_uses_the_path_that_reaches(self):
        self.write("Docs/A.md", A)
        # `src/m.md` からだけ届く。`deep/er/m.md` を対象にしても、`src/m.md` から見た名前に直る
        self.source(f'[r]: ../docs/a.md "{DOC_A}"\n[s]: ../docs/a.md\n')
        result = self.both()
        formal, plain = result.findings
        self.assertEqual(formal["resolved_path"], "docs/a.md")
        self.assertEqual(formal["current_path"], "Docs/A.md")
        self.assertEqual(plain["resolved_path"], "docs/a.md")
        self.assertEqual(
            [evidence.relative_path for evidence in result.evidence],
            ["../Docs/A.md"] * 2,
        )

    def test_a_case_only_difference_with_different_names_is_not_determined(self):
        self.write("Docs/a.md", A)
        self.link("deep/DOCS", "Docs")
        self.source(f'[r]: ../docs/a.md "{DOC_A}"\n[s]: ../docs/a.md\n')
        result = self.both()
        self.assertEqual(result.findings[0]["current_path"], "deep/DOCS/a.md")
        self.assertEqual(
            [evidence.relative_path for evidence in result.evidence], [None, None]
        )
        self.assertEqual(result.findings[1]["target_doc_link_id"], DOC_A)
        self.assertEqual(
            result.evidence[1].candidate_paths, ("deep/DOCS/a.md", "Docs/a.md")
        )

    def test_a_link_that_reaches_different_documents_is_not_determined(self):
        self.write("docs/a.md", A)
        self.write("deep/docs/a.md", doc(DOC_B))
        self.source("[r]: ../docs/a.md\n\n[x](../docs/a.md)\n")
        result = self.both()
        for finding, evidence, kind in zip(
            result.findings, result.evidence, ("definition", "inline")
        ):
            self.assertEqual(finding["category"], "link_without_dlid")
            self.assertEqual(finding["kind"], kind)
            self.assertIsNone(finding["resolved_path"])
            self.assertIsNone(finding["target_doc_link_id"])
            self.assertNotIn("suggested_title", finding)
            self.assertNotIn("suggested_title_unavailable_reason", finding)
            self.assertEqual(evidence.candidate_paths, ("deep/docs/a.md", "docs/a.md"))

    def test_links_in_the_same_document_have_the_same_resolved_path(self):
        self.source(section(SEC_1) + "\n[x](#節)\n")
        (finding,) = self.both().findings
        self.assertEqual(finding["resolved_path"], "deep/er/m.md")


class UnreadableTest(LinkCheckTestCase):
    def test_a_formal_reference_to_an_unreadable_document(self):
        self.unreadable("docs/a.md")
        self.main(f'[r]: ../docs/a.md "{DOC_A}"\n')
        finding, _evidence, result = self.one("src/m.md")
        self.assertEqual(finding["category"], "absent")
        self.assertEqual(finding["unreadable_files"], ["docs/a.md"])
        self.assertEqual(
            [found["path"] for found in result.unsearched_documents], ["docs/a.md"]
        )
        (warning,) = result.warnings
        self.assertIn("1 件", warning)
        self.assertIn("unsearched_documents", warning)
        self.assertEqual(result.unverified_links, [])
        # 別の場所で見つかれば、パスの不一致である
        self.write("new/a.md", A)
        finding = self.one("src/m.md")[0]
        self.assertEqual(finding["category"], "path_mismatch")
        self.assertEqual(finding["current_path"], "new/a.md")

    def test_a_link_without_dlid_to_an_unreadable_document_is_unverified(self):
        self.unreadable("docs/a.md")
        self.main("[r]: ../docs/a.md#x\n")
        result = self.check("src/m.md")
        self.assertEqual(result.findings, [])
        self.assertEqual(result.evidence, [])
        (link,) = result.unverified_links
        self.assertTrue(link.pop("reason"))
        self.assertEqual(
            link,
            {
                **COMMON,
                "kind": "definition",
                "target": "../docs/a.md#x",
                "resolved_path": "docs/a.md",
            },
        )

    def test_an_unreadable_directory_is_reported(self):
        self.write("locked/a.md", A)
        self.main("[r]: ../locked/a.md\n[s]: ../locked/a.html\n")
        real = os.scandir, os.listdir
        locked = os.path.realpath(self.root / "locked")

        def guard(function):
            def call(path="."):
                if os.path.realpath(path) == locked:
                    raise PermissionError(13, "Permission denied")
                return function(path)

            return call

        with (
            mock.patch.object(os, "scandir", guard(real[0])),
            mock.patch.object(os, "listdir", guard(real[1])),
        ):
            result = self.check("src/m.md")
        self.assertEqual(result.findings, [])
        self.assertEqual(
            [link["target"] for link in result.unverified_links], ["../locked/a.md"]
        )
        self.assertEqual(
            [found["path"] for found in result.unsearched_documents], ["locked"]
        )

    def test_an_unreadable_document_does_not_change_a_match(self):
        self.write("docs/a.md", A)
        self.unreadable("docs/bad.md")
        self.main(f'[r]: ../docs/a.md "{DOC_A}"\n')
        result = self.check("src/m.md")
        self.assertEqual(result.findings, [])
        self.assertEqual(len(result.matched), 1)
        self.assertEqual(
            [found["path"] for found in result.unsearched_documents], ["docs/bad.md"]
        )

    def test_an_unreadable_source_is_kept_apart(self):
        self.unreadable("src/bad.md")
        self.main("本文\n")
        result = self.check("src/bad.md", "src/m.md", "src/none.md")
        self.assertEqual(
            [found["path"] for found in result.unreadable_documents],
            ["src/bad.md", "src/none.md"],
        )
        for found in result.unreadable_documents:
            self.assertTrue(found["reason"])


class DuplicateDlidTest(LinkCheckTestCase):
    """重複した[DLID]は、パスとフラグメントが合う参照でも重複になる。"""

    def assert_duplicate(self, paths):
        self.main(f'[r]: ../docs/a.md#節 "{SEC_1}"\n')
        finding, _evidence, _result = self.one("src/m.md")
        self.assertEqual(finding["category"], "duplicate")
        self.assertEqual(finding["duplicate_paths"], paths)

    def test_in_one_document(self):
        # 2 つ目は、リンク先のパスに文書が無く、離れた 1 つの文書の中で重複している
        for path in ("docs/a.md", "far/a.md"):
            with self.subTest(path=path):
                self.write(path, section(SEC_1) + "\n" + section(SEC_1))
                self.assert_duplicate([path])
                (self.root / path).unlink()

    def test_in_the_same_directory(self):
        self.write("docs/a.md", section(SEC_1))
        self.write("docs/b.md", section(SEC_1))
        self.assert_duplicate(["docs/a.md", "docs/b.md"])

    def test_in_distant_directories(self):
        self.write("docs/a.md", section(SEC_1))
        self.write("far/away/b.md", section(SEC_1))
        self.assert_duplicate(["docs/a.md", "far/away/b.md"])

    def test_other_paths_of_the_same_entity_are_not_duplicates(self):
        self.write("docs/a.md", section(SEC_1))
        self.link("docs/b.md", "docs/a.md")
        self.link("other", "docs")
        self.main(f'[r]: ../docs/a.md#節 "{SEC_1}"\n')
        self.assertEqual(self.check("src/m.md").findings, [])

    def test_a_duplicate_that_no_reference_shows_is_not_reported(self):
        self.write("docs/a.md", A)
        self.write("docs/b.md", doc(DOC_B, section(SEC_1)))
        self.main(f'[r]: ../docs/a.md "{DOC_A}"\n')
        self.assertEqual(self.check("src/m.md").findings, [])


class RangeTest(LinkCheckTestCase):
    def test_a_reference_that_goes_out_of_the_root_gets_the_new_path(self):
        self.write("docs/a.md", A)
        self.write("m.md", doc(DOC_M, f'[r]: ../docs/a.md "{DOC_A}"\n'))
        finding, evidence, _result = self.one("m.md")
        self.assertEqual(finding["category"], "path_mismatch")
        self.assertIsNone(finding["resolved_path"])
        self.assertEqual(finding["current_path"], "docs/a.md")
        self.assertEqual(evidence.relative_path, "docs/a.md")

    def test_a_reference_to_what_is_not_markdown_gets_the_new_path(self):
        self.write("docs/a.md", A)
        self.main(f'[r]: ../docs/a.html "{DOC_A}"\n')
        self.assertEqual(self.one("src/m.md")[0]["current_path"], "docs/a.md")

    def test_documents_outside_the_targets_and_excluded_ones_are_read(self):
        self.write("docs/a.md", A)
        self.write("skipped/b.md", doc(DOC_B))
        self.scope(dirs=["src"], exclude=["skipped"])
        self.main(f'[r]: ../docs/a.md "{DOC_A}"\n[s]: ../skipped/b.md "{DOC_B}"\n')
        self.assertEqual(len(self.check("src/m.md").matched), 2)

    def test_fixed_exclusions_are_not_read(self):
        self.write("build/a.md", A)
        self.main(f'[r]: ../build/a.md "{DOC_A}"\n')
        finding, _evidence, result = self.one("src/m.md")
        self.assertEqual(finding["category"], "absent")
        self.assertEqual(finding["absent_reason"], "not_found")
        self.assertEqual(result.searched_documents, 1)
        self.write("docs/a.md", A)
        self.assertEqual(self.one("src/m.md")[0]["category"], "path_mismatch")

    def test_a_document_moved_into_a_fixed_exclusion_is_not_found(self):
        self.write("docs/build/a.md", A)
        self.write("docs/build/sub/a.md", A)
        for target in ("../docs/old.md", "../docs/build/old.md"):
            with self.subTest(target=target):
                self.main(f'[r]: {target} "{DOC_A}"\n')
                self.assertEqual(self.one("src/m.md")[0]["category"], "absent")

    def test_the_result_does_not_depend_on_the_range_of_the_targets(self):
        self.write("docs/a.md", A)
        self.write("other/a.md", doc(DOC_B, f'[r]: ../none.md "{GONE}"\n'))
        self.main(
            f'[r]: ../old/a.md "{DOC_A}"\n[s]: ../docs/a.md#節\n[t]: ../docs/a.md "{DOC_A}"\n'
        )
        alone = self.check("src/m.md")
        for scope in ((), ("docs",), ("other",)):
            if scope:
                self.scope(dirs=scope)
            for others in ((), ("docs/a.md",), ("docs/a.md", "other/a.md")):
                with self.subTest(scope=scope, others=others):
                    result = self.check(*others, "src/m.md")
                    mine = [
                        (finding, evidence)
                        for finding, evidence in zip(result.findings, result.evidence)
                        if finding["source_path"] == "src/m.md"
                    ]
                    self.assertEqual(mine, list(zip(alone.findings, alone.evidence)))
                    self.assertEqual(result.matched, alone.matched)


class DuplicateDefinitionTest(LinkCheckTestCase):
    def test_later_definitions_are_a_warning_and_not_a_finding(self):
        self.write("docs/a.md", A)
        self.main(
            f'[Ref]: ../docs/a.md "{DOC_A}"\n[REF]: ../none.md "{GONE}"\n[ref]: ../docs/a.md\n'
        )
        result = self.check("src/m.md")
        self.assertEqual(result.findings, [])
        self.assertEqual(
            result.duplicate_definitions,
            [
                {"source_path": "src/m.md", "line": 5, "label": "REF"},
                {"source_path": "src/m.md", "line": 6, "label": "ref"},
            ],
        )
        (warning,) = result.warnings
        for word in ("2 件", "duplicate_definitions", "消すか", "別のラベル"):
            self.assertIn(word, warning)


class ReadingTest(LinkCheckTestCase):
    """§4.2 の、一覧を作る条件と、全文を読む条件。どちらも起動ごとに 1 回だけである。"""

    def counted(self, *sources):
        """（結果、一覧を作った回数、読んだ文書のパス）。"""
        with (
            mock.patch.object(
                markdown_files, "list_markdown", wraps=markdown_files.list_markdown
            ) as listed,
            mock.patch.object(
                document_reading, "read_text", wraps=document_reading.read_text
            ) as read,
        ):
            result = self.check(*sources)
        return result, listed.call_count, sorted(c.args[1] for c in read.call_args_list)

    def test_the_list_and_each_document_are_read_once(self):
        self.write("docs/a.md", A)
        self.write("docs/b.md", doc(DOC_B, '[r]: a.md "dl-00000a"\n[s]: a.md\n'))
        self.link("docs/c.md", "docs/a.md")
        self.main(
            f'[r]: ../docs/a.md "{DOC_A}"\n[s]: ../docs/c.md\n[t]: ../docs/b.md\n'
            f'[u]: ../none.md "{GONE}"\n'
        )
        result, listed, read = self.counted("src/m.md", "docs/b.md")
        self.assertEqual(listed, 1)
        self.assertEqual(len(read), 3)
        self.assertEqual(result.searched_documents, 3)

    def test_no_list_without_links(self):
        self.write("docs/a.md", A)
        self.main("本文 [web](https://example.com/a.md)\n\n[r]: https://example.com\n")
        result, listed, read = self.counted("src/m.md")
        self.assertEqual((listed, read), (0, ["src/m.md"]))
        self.assertEqual(result.searched_documents, 0)

    def test_the_other_documents_are_not_read_without_references_or_findings(self):
        self.write("docs/a.md", A)
        self.write("docs/plain.md", "# P\n")
        self.main("[r]: ../docs/plain.md\n[s]: ../none.md\n")
        result, listed, read = self.counted("src/m.md")
        self.assertEqual((listed, read), (1, ["docs/plain.md", "src/m.md"]))
        self.assertEqual(result.searched_documents, 0)

    def test_a_matching_reference_or_a_finding_reads_every_document(self):
        self.write("docs/a.md", A)
        self.write("docs/plain.md", "# P\n")
        for body in (
            f'[r]: ../docs/a.md "{DOC_A}"\n',
            "[r]: ../docs/a.md\n",
            f'[x](../docs/a.md "{DOC_A}")\n',
        ):
            with self.subTest(body=body):
                self.main(body)
                result, listed, read = self.counted("src/m.md")
                self.assertEqual(listed, 1)
                self.assertEqual(read, ["docs/a.md", "docs/plain.md", "src/m.md"])
                self.assertEqual(result.searched_documents, 3)

    def test_nothing_is_written(self):
        self.write("docs/a.md", A)
        self.main(f'[r]: ../old/a.md "{DOC_A}"\n')
        before = self.snapshot()
        self.check("src/m.md")
        self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
