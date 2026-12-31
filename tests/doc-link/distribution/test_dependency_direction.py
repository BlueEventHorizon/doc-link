"""依存の向きの検査。依存は[ToC]→[DLID 索引]の一方向だけで、DLID 側（DLID 索引・その SKILL）は[ToC]に依存しない。"""

import ast
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[3] / "plugins" / "doc-link"
SCRIPTS = PLUGIN / "scripts"
SKILLS = PLUGIN / "skills"

# DLID 側の共通モジュール
DLID_MODULES = (
    "change_set",
    "content_hash",
    "definition_position",
    "dlid",
    "dlid_change",
    "dlid_index",
    "dlid_index_check",
    "dlid_writer",
    "document_reading",
    "document_replace",
    "embed_plan",
    "embed_state_machine",
    "impact_candidates",
    "link_anchor",
    "link_check",
    "link_rewrite_plan",
    "markdown_files",
    "markdown_reader",
    "named_documents",
    "project_documents",
    "references",
    "satisfies",
    "scope_registry",
    "section_lookup",
    "target_spec",
)
# DLID 側の入口 script（SKILL の script）
DLID_ENTRIES = (
    "check-dlid/scripts/check_dlid.py",
    "check-dlid-index/scripts/check_dlid_index.py",
    "check-impact/scripts/check_impact.py",
    "check-links/scripts/check_links.py",
    "check-satisfies/scripts/check_satisfies.py",
    "check-satisfies/scripts/satisfies_trace.py",
    "embed-dlid/scripts/embed_dlid.py",
    "find-referrers/scripts/find_referrers.py",
    "get-satisfies/scripts/get_satisfies.py",
    "index-dlid/scripts/index_dlid.py",
    "issue-dlid/scripts/issue_dlid.py",
    "list-sections/scripts/list_sections.py",
    "read-sections/scripts/read_sections.py",
    "resolve-dlid/scripts/resolve_dlid.py",
    "update-links/scripts/link_writer.py",
    "update-links/scripts/update_links.py",
    "update-satisfies/scripts/satisfies_plan.py",
    "update-satisfies/scripts/satisfies_writer.py",
    "update-satisfies/scripts/update_satisfies.py",
)
# [ToC]・検索の側のモジュール。`backend_config`（設定ファイル `.doc-link/config.json` の読み書き）は、DLID の形式・
# シンボリックリンクの扱いも持つ共通の設定なので含めない
TOC_MODULES = frozenset(
    {
        "backend_select",
        "build_state_machine",
        "docdb_client",
        "docdb_contract",
        "docdb_identity",
        "docdb_runtime",
        "docdb_search",
        "docdb_sync",
        "search_prepare",
        "toc_candidate",
        "toc_change",
        "toc_check",
        "toc_previous",
        "update_plan",
    }
)
# [ToC]の管理状態を読み書きする操作（`state_store`）
TOC_STATE_OPERATIONS = (
    "load_confirmed_toc",
    "save_confirmed_toc",
    "load_toc_document",
    "save_toc_document",
    "confirmed_toc_path",
    "toc_document_path",
    "list_toc_keys",
    "list_toc_document_ids",
    "derive_reverse_references",
)


def imported(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module.split(".")[0])
    return found


def sources():
    for name in DLID_MODULES:
        yield f"scripts/{name}.py", SCRIPTS / f"{name}.py"
    for entry in DLID_ENTRIES:
        yield f"skills/{entry}", SKILLS / entry


class DependencyDirectionTest(unittest.TestCase):
    def test_every_dlid_side_file_exists(self):
        for label, path in sources():
            with self.subTest(file=label):
                self.assertTrue(path.is_file(), f"{label} が無い")

    def test_dlid_side_never_imports_a_toc_module(self):
        for label, path in sources():
            with self.subTest(file=label):
                self.assertEqual(imported(path) & TOC_MODULES, set())

    def test_dlid_side_never_reads_or_writes_the_toc_state(self):
        for label, path in sources():
            text = path.read_text(encoding="utf-8")
            for operation in TOC_STATE_OPERATIONS:
                with self.subTest(file=label, operation=operation):
                    self.assertNotIn(operation, text)

    def test_toc_side_depends_on_the_dlid_side(self):
        # 向きの確認: [ToC]側は[DLID 索引]の結果を使う
        self.assertIn("dlid_index", imported(SCRIPTS / "toc_candidate.py"))
        self.assertIn("dlid_change", imported(SCRIPTS / "dlid_index.py"))
        self.assertIn("change_set", imported(SCRIPTS / "toc_change.py"))

    def test_toc_side_never_writes_the_dlid_index(self):
        # [DLID 索引]を書くのは `dlid_index.build` だけである。`index-docs` は、それを最初に呼ぶ
        paths = [SCRIPTS / f"{name}.py" for name in sorted(TOC_MODULES)]
        paths.append(SKILLS / "index-docs/scripts/index_docs.py")
        for path in paths:
            text = path.read_text(encoding="utf-8")
            for operation in ("save_dlid_record", "publish_records("):
                with self.subTest(file=path.name, operation=operation):
                    self.assertNotIn(operation, text)


if __name__ == "__main__":
    unittest.main()
