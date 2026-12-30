import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SKILL_SCRIPTS_DIR = (
    PROJECT_ROOT / "plugins" / "doc-link" / "skills" / "index-docs" / "scripts"
)
sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))
sys.path.insert(0, str(SKILL_SCRIPTS_DIR))
sys.path.append(str(PROJECT_ROOT / "plugins/doc-link/skills/resolve-dlid/scripts"))

import dlid_index  # noqa: E402
import index_docs  # noqa: E402
import resolve_dlid  # noqa: E402
from content_hash import RECORD_LENGTH  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from project_support import ProjectTestCase, force_toc_backend, run_json, submit_args  # noqa: E402
import state_fixtures  # noqa: E402
import state_store  # noqa: E402
import toc_candidate  # noqa: E402
from toc_change import build_change_set  # noqa: E402

ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
ID_C = "DLID-pqrstvwxyz01"
S_A = "DLID-00000000s001"
S_B = "DLID-00000000s002"
S_C = "DLID-00000000s003"
RECORD = "c" * RECORD_LENGTH

A_TEXT = f"""---
doc_link_id: {ID_A}
---
# A {S_A}

[to b][b]

[b]: b.md "{RECORD} {ID_B}"
"""

B_TEXT = f"""---
doc_link_id: {ID_B}
---
# B {S_B}

body of b
"""

C_TEXT = f"""---
doc_link_id: {ID_C}
---
# C {S_C}

body of c
"""

FIXED = {
    "purpose": "目的\n\"引用符\" と 'apostrophe' と `backtick`",
    "summary": ["s1", "s2", "s3", "s4", "s5"],
    "applicable_tasks": ["t1"],
    "keywords": ["k1", "k2", "k3", "k4", "k5"],
}


class Base(ProjectTestCase):
    def setUp(self):
        force_toc_backend(self)
        super().setUp()
        self.write("docs/a.md", A_TEXT)
        self.write("docs/b.md", B_TEXT)
        self.write("docs/c.md", C_TEXT)

    def read(self, path):
        return (self.root / path).read_bytes().decode("utf-8")

    def without_random_values(self, text):
        """実行ごとに変わる値（構築 ID・一時ディレクトリのパス）を取り除く。

        数字の語（260・300 など）が現れないことを検査するとき、ランダムな値に偶然その並びが含まれて
        失敗しないようにするために使う。
        """
        text = text.replace(str(self.root), "<root>")
        return re.sub(r"BUILD-[0-9a-f]+", "<build>", text)

    def toc_bytes(self, key):
        return state_store.confirmed_toc_path(self.root, key).read_bytes()

    def run_main(self, command, *args):
        return run_json(
            index_docs.main, [command, "--project-root", str(self.root), *args]
        )

    def advance(self, key, paths, *extra):
        return self.run_main("advance", "--key", key, "--paths", *paths, *extra)

    def submit(self, key, paths, build_id, doc_id, values=None):
        return self.run_main(
            "submit",
            "--key",
            key,
            "--paths",
            *paths,
            "--build-id",
            build_id,
            *submit_args(doc_id, values or FIXED),
        )

    def build(self, key, paths, values=None):
        """AI を介さず、生成結果を固定値で差し込んで構築を完了させる。最後の（終了コード、結果）を返す。"""
        build_id = None
        for _ in range(10):
            extra = [] if build_id is None else ["--build-id", build_id]
            code, result = self.advance(key, paths, *extra)
            if code != 0 or result["action"] == "done":
                return code, result
            build_id = result["build_id"]
            for batch in result["batches"]:
                for document in batch["documents"]:
                    scode, sresult = self.submit(
                        key, paths, build_id, document["doc_link_id"], values
                    )
                    self.assertEqual(scode, 0, sresult)
        self.fail("構築が終わらない")


ALL = ["docs/a.md", "docs/b.md", "docs/c.md"]


class RestartAfterInterruptionTest(Base):
    def work_files(self):
        directory = self.root / ".temp" / "doc-link" / "index-docs"
        return {p.name for p in directory.glob("BUILD-*.json")}

    def test_restart_removes_only_the_old_build_of_the_same_key(self):
        _, interrupted = self.advance("k", ALL)
        _, other = self.advance("other", ALL)
        self.assertEqual(
            self.work_files(),
            {f"{interrupted['build_id']}.json", f"{other['build_id']}.json"},
        )
        code, restarted = self.advance("k", ALL)
        self.assertEqual(code, 0)
        self.assertNotEqual(restarted["build_id"], interrupted["build_id"])
        self.assertEqual(
            self.work_files(),
            {f"{restarted['build_id']}.json", f"{other['build_id']}.json"},
        )

    def test_unreadable_work_file_is_kept(self):
        _, interrupted = self.advance("k", ALL)
        path = (
            self.root
            / ".temp"
            / "doc-link"
            / "index-docs"
            / f"{interrupted['build_id']}.json"
        )
        path.write_bytes(b"\xff not json")
        _, restarted = self.advance("k", ALL)
        self.assertEqual(
            self.work_files(),
            {f"{interrupted['build_id']}.json", f"{restarted['build_id']}.json"},
        )


class FirstBuildTest(Base):
    def test_first_advance_asks_for_generation_with_only_ids_and_limits(self):
        code, result = self.advance("k", ALL)
        self.assertEqual(code, 0)
        self.assertEqual(result["action"], "invoke_toc_updater")
        self.assertEqual(result["state"], "変更確定")
        self.assertTrue(result["await_completion"])
        self.assertRegex(result["build_id"], r"^BUILD-[0-9a-f]{8}$")
        # 同じディレクトリの 3 文書は 1 件にまとまる
        self.assertEqual(len(result["batches"]), 1)
        documents = result["batches"][0]["documents"]
        self.assertEqual([d["doc_link_id"] for d in documents], [ID_A, ID_B, ID_C])
        for document in documents:
            self.assertEqual(set(document), {"doc_link_id", "limits"})
            self.assertEqual(
                document["limits"],
                {
                    "purpose": 200,
                    "summary": 10,
                    "applicable_tasks": 10,
                    "keywords": 10,
                },
            )
        # 確定する前なので、[確定 ToC]のファイルは無い
        self.assertFalse((self.root / ".doc-link" / "toc" / "k.json").exists())

    def test_target_file_builds_the_same_target_as_the_arguments(self):
        # D-063: 対象指定ファイルだけを渡して、その[ToC 識別キー]と[Index 対象指定]で構築する
        target = self.root / "target.json"
        target.write_text(
            json.dumps({"mode": "targets", "key": "k", "paths": ALL}), encoding="utf-8"
        )
        option = ("--target-file", str(target))
        build_id = None
        for _ in range(10):
            extra = [] if build_id is None else ["--build-id", build_id]
            code, result = self.run_main("advance", *option, *extra)
            self.assertEqual(code, 0, result)
            if result["action"] == "done":
                break
            build_id = result["build_id"]
            for batch in result["batches"]:
                for document in batch["documents"]:
                    scode, sresult = self.run_main(
                        "submit",
                        *option,
                        "--build-id",
                        build_id,
                        *submit_args(document["doc_link_id"], FIXED),
                    )
                    self.assertEqual(scode, 0, sresult)
        self.assertEqual(result["action"], "done")
        self.assertEqual(result["toc_key"], "k")
        from_file = state_store.load_document_scope(self.root, "k")
        shutil.rmtree(self.root / ".doc-link")
        self.assertEqual(self.build("k", ALL)[0], 0)
        self.assertEqual(from_file, state_store.load_document_scope(self.root, "k"))

    def test_target_file_with_other_target_arguments_is_rejected(self):
        target = self.root / "target.json"
        target.write_text(
            json.dumps({"mode": "targets", "key": "k", "paths": ALL}), encoding="utf-8"
        )
        code, result = self.run_main(
            "advance", "--target-file", str(target), "--key", "k", "--paths", *ALL
        )
        self.assertEqual(code, 1)
        self.assertTrue(any("--target-file" in error for error in result["errors"]))
        self.assertFalse((self.root / ".doc-link").exists())

    def test_request_does_not_contain_internal_limit_factor_or_margin(self):
        code, result = self.advance("k", ALL)

        def numbers(value):
            if isinstance(value, bool):
                return
            if isinstance(value, (int, float)):
                yield value
            elif isinstance(value, dict):
                for item in value.values():
                    yield from numbers(item)
            elif isinstance(value, list):
                for item in value:
                    yield from numbers(item)

        found = set(numbers(result["batches"])) | set(
            numbers([result["max_documents_per_agent"], result["remaining_documents"]])
        )
        # H（200 -> 260、10 -> 13）・係数 1.3 が現れない
        self.assertFalse(found & {260, 13, 1.3})
        text = self.without_random_values(json.dumps(result, ensure_ascii=False))
        self.assertNotIn("1.3", text)
        # 作業状態にも含まれない
        work = (self.root / ".temp" / "doc-link" / "index-docs").glob("*.json")
        for path in work:
            content = self.without_random_values(path.read_text(encoding="utf-8"))
            self.assertNotIn("1.3", content)
            self.assertNotIn("260", content)

    def test_values_starting_with_a_hyphen_are_accepted_when_joined_with_equals(self):
        values = {**FIXED, "keywords": ["--backend", "-x", "k3", "k4", "k5"]}
        code, result = self.build("k", ALL, values)
        self.assertEqual(code, 0, result)
        info = state_fixtures.load_document(self.root, ID_A)
        self.assertEqual(info["keywords"], ["--backend", "-x", "k3", "k4", "k5"])

    def test_fixed_values_confirm_the_toc(self):
        before = self.snapshot("docs")
        code, result = self.build("k", ALL)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["action"], "done")
        self.assertEqual(result["state"], "完了")
        self.assertEqual(result["publication_state"], "確定 ToC あり")
        self.assertEqual(result["version"], 1)
        self.assertTrue(result["published"])
        self.assertEqual(result["excluded_counts"], {"missing": 0, "duplicate": 0})
        self.assertEqual(result["generated_count"], 3)
        toc = state_store.load_confirmed_toc(self.root, "k")
        self.assertEqual(
            sorted(d["doc_link_id"] for d in toc["documents"]), [ID_A, ID_B, ID_C]
        )
        info = state_fixtures.load_document(self.root, ID_B)
        self.assertEqual(info["title"], "B")
        self.assertEqual(info["purpose"], FIXED["purpose"])
        self.assertEqual(info["tasks"], FIXED["applicable_tasks"])
        # AC-030: [Index 対象文書]はバイト単位で変わらない
        self.assertEqual(self.snapshot("docs"), before)
        # 作業状態は削除される
        self.assertEqual(
            list((self.root / ".temp" / "doc-link" / "index-docs").glob("BUILD-*")),
            [],
        )

    def test_published_toc_matches_the_same_files_in_change_set(self):
        self.build("k", ALL)
        changes = build_change_set(self.root, "k", ALL)
        self.assertTrue(all(d.unchanged for d in changes.documents))
        self.assertEqual(changes.sections, ())

    def test_reference_results_are_recorded_and_do_not_stop_the_build(self):
        broken = f"""---
doc_link_id: {ID_A}
---
# A {S_A}

[gone][g] [nodir][n] [moved][m]

[g]: missing.md "DLID-zzzzzzzzzzzz"
[n]: nodir/x.md "{ID_B}"
[m]: sub/x.md "{ID_B}"
"""
        self.write("docs/a.md", broken)
        code, result = self.build("k", ALL)
        self.assertEqual(code, 0, result)
        # ID_B は docs/b.md にあるので、リンク先のディレクトリに無くても、移動先が分かる。
        # プロジェクトルートの下のどこにも無い DLID だけが、不在になる
        self.assertEqual(
            result["reference_check"],
            {
                "summary": {"absent": 1, "path_mismatch": 2},
                **{name: 0 for name in dlid_index.REPORTED_ITEMS},
            },
        )
        findings = json.loads(Path(result["detail_path"]).read_text(encoding="utf-8"))[
            "reference_findings"
        ]
        self.assertEqual(
            sorted(
                (f["category"], f.get("absent_reason"), f.get("current_path"))
                for f in findings
            ),
            [
                ("absent", "not_found", None),
                ("path_mismatch", None, "docs/b.md"),
                ("path_mismatch", None, "docs/b.md"),
            ],
        )
        toc = state_store.load_confirmed_toc(self.root, "k")
        self.assertEqual(
            sorted(r["check"]["result"] for r in toc["references"]),
            ["absent", "path_mismatch", "path_mismatch"],
        )

    def test_moved_target_excluded_as_a_duplicate_id_is_recorded_as_duplicate(self):
        # 移動先の文書が ID 重複で[ToC]に入らなくても、参照先としては探す
        dup = "DLID-dddddddddddd"
        self.write(
            "docs/a.md",
            f"---\ndoc_link_id: {ID_A}\n---\n# A {S_A}\n\n[x][r]\n\n"
            f'[r]: ../old/x.md "{dup}"\n',
        )
        for name in ("docs/one/x.md", "docs/two/x.md"):
            self.write(name, f"---\ndoc_link_id: {dup}\n---\n# X\n")
        code, result = self.build("k", ALL + ["docs/one/x.md", "docs/two/x.md"])
        self.assertEqual(code, 0, result)
        self.assertEqual(result["excluded_counts"]["duplicate"], 2)
        self.assertEqual(result["reference_check"]["summary"], {"duplicate": 1})

    def test_no_target_is_rejected_without_building(self):
        before = self.snapshot()
        for args in (("advance",), ("advance", "--all")):
            with self.subTest(args=args):
                code, result = self.run_main(*args)
                self.assertEqual(code, 1)
                self.assertIn("--dirs .", "".join(result["errors"]))
        self.assertEqual(self.snapshot(), before)


class KeyOnlyTest(Base):
    """`--key` だけの実行は、記録された[文書スコープ]を使う。記録が無いキーは拒否する。"""

    def test_a_key_alone_without_a_record_is_rejected_without_building(self):
        before = self.snapshot()
        code, result = self.run_main("advance", "--key", "k")
        self.assertEqual(code, 1)
        self.assertIn("記録されていない", "".join(result["errors"]))
        self.assertEqual(self.snapshot(), before)

    def test_a_key_alone_builds_with_the_recorded_scope(self):
        self.build("k", ["docs/a.md", "docs/b.md"])
        code, result = self.run_main("advance", "--key", "k")
        self.assertEqual(code, 0, result)
        self.assertEqual(result["action"], "done")
        self.assertIsNone(result["scope_changed"])
        self.assertEqual(
            state_store.load_document_scope(self.root, "k")["paths"],
            ["docs/a.md", "docs/b.md"],
        )


class IdempotenceTest(Base):
    def test_rerun_does_not_rewrite_toc_or_document_info(self):
        self.build("k", ALL)
        state_before = self.snapshot(".doc-link")
        code, result = self.advance("k", ALL)
        self.assertEqual(code, 0)
        self.assertEqual(result["action"], "done")
        self.assertFalse(result["published"])
        self.assertEqual(result["generated_count"], 0)
        self.assertEqual(self.snapshot(".doc-link"), state_before)

    def test_the_time_of_the_check_is_neither_saved_nor_reported(self):
        # 時点を持つと、同じ内容の再実行が保存内容を書き換える
        _, result = self.build("k", ALL)
        self.assertNotIn("checked_at", json.dumps(result))
        for path in (*(self.root / ".doc-link").rglob("*.json"), result["detail_path"]):
            self.assertNotIn("checked_at", Path(path).read_text(encoding="utf-8"))

    def test_only_changed_document_is_a_generation_target(self):
        self.build("k", ALL)
        self.write("docs/b.md", B_TEXT + "\nmore body\n")
        code, result = self.advance("k", ALL)
        self.assertEqual(code, 0)
        self.assertEqual(result["action"], "invoke_toc_updater")
        ids = [d["doc_link_id"] for b in result["batches"] for d in b["documents"]]
        self.assertEqual(ids, [ID_B])

    def test_rewriting_only_the_recorded_hash_does_not_generate(self):
        self.build("k", ALL)
        self.write("docs/a.md", A_TEXT.replace(RECORD, "d" * RECORD_LENGTH))
        # title の記録語だけの書き換えは[内容ハッシュ]に影響しない
        code, result = self.advance("k", ALL)
        self.assertEqual(code, 0)
        self.assertEqual(result["action"], "done")

    def test_moved_document_updates_path_only(self):
        self.build("k", ALL)
        info_before = state_fixtures.load_document(self.root, ID_C)
        (self.root / "docs" / "sub").mkdir()
        (self.root / "docs" / "c.md").rename(self.root / "docs" / "sub" / "c.md")
        paths = ["docs/a.md", "docs/b.md", "docs/sub/c.md"]
        code, result = self.advance("k", paths)
        self.assertEqual(code, 0, result)
        self.assertEqual(result["action"], "done")
        info = state_fixtures.load_document(self.root, ID_C)
        self.assertEqual(info["path"], "docs/sub/c.md")
        self.assertEqual(info["purpose"], info_before["purpose"])


DONE_KEYS = {
    "dlid_index",
    "action",
    "state",
    "publication_state",
    "toc_key",
    "version",
    "published",
    "generated_count",
    "change_summary",
    "detail_path",
    "reference_check",
    "excluded_counts",
    "problems",
    "warnings",
    "scope_changed",
    "backend",
    "forced",
    "startup",
    "backend_switch",
}
DOCUMENT_COUNT_KEYS = {
    "new",
    "content_changed",
    "references_changed",
    "path_changed",
    "departed",
    "unchanged",
}
SECTION_COUNT_KEYS = {
    "added",
    "deleted",
    "moved",
    "heading_changed",
    "body_changed",
}


class DetailFileTest(Base):
    """D-059: 完了結果は判断に要る項目と件数だけを返し、全件は明細ファイルへ書く。"""

    def detail_file(self, key):
        return self.root / ".temp" / "doc-link" / "index-docs" / f"detail-{key}.json"

    def read_detail(self, key):
        return json.loads(self.detail_file(key).read_text(encoding="utf-8"))

    def test_done_returns_only_decision_items_counts_and_the_detail_path(self):
        code, result = self.build("k", ALL)
        self.assertEqual(code, 0, result)
        self.assertEqual(set(result), DONE_KEYS)
        self.assertNotIn("change_set", result)
        self.assertNotIn("generated_documents", result)

    def test_first_build_counts_every_document_as_new_and_every_section_as_added(self):
        _, result = self.build("k", ALL)
        summary = result["change_summary"]
        self.assertEqual(
            set(summary),
            {"first_build", "confirmed_documents", "documents", "sections"},
        )
        self.assertTrue(summary["first_build"])
        self.assertEqual(summary["confirmed_documents"], 3)
        self.assertEqual(set(summary["documents"]), DOCUMENT_COUNT_KEYS)
        self.assertEqual(
            summary["documents"],
            {
                "new": 3,
                "content_changed": 0,
                "references_changed": 0,
                "path_changed": 0,
                "departed": 0,
                "unchanged": 0,
            },
        )
        self.assertEqual(set(summary["sections"]), SECTION_COUNT_KEYS)
        self.assertEqual(summary["sections"]["added"], 3)
        self.assertEqual(sum(summary["sections"].values()), 3)

    def test_detail_path_is_absolute_and_the_file_holds_every_item(self):
        expected = build_change_set(self.root, "k", ALL).to_dict()
        _, result = self.build("k", ALL)
        path = Path(result["detail_path"])
        self.assertTrue(path.is_absolute())
        self.assertEqual(path, self.detail_file("k"))
        detail = self.read_detail("k")
        self.assertEqual(
            set(detail),
            {
                "toc_key",
                "version",
                "generated_documents",
                "change_set",
                "reference_findings",
                *dlid_index.REPORTED_ITEMS,
            },
        )
        self.assertEqual(detail["reference_findings"], [])
        self.assertEqual(detail["toc_key"], "k")
        self.assertEqual(detail["version"], result["version"])
        self.assertEqual(sorted(detail["generated_documents"]), [ID_A, ID_B, ID_C])
        self.assertEqual(detail["change_set"], json.loads(json.dumps(expected)))

    def test_detail_file_is_kept_after_the_build_ends(self):
        self.build("k", ALL)
        self.assertTrue(self.detail_file("k").is_file())
        self.assertEqual(
            list((self.root / ".temp" / "doc-link" / "index-docs").glob("BUILD-*")),
            [],
        )

    def test_rerun_replaces_the_detail_file_with_the_unchanged_result(self):
        self.build("k", ALL)
        code, result = self.advance("k", ALL)
        self.assertEqual(code, 0)
        self.assertEqual(result["action"], "done")
        self.assertEqual(result["detail_path"], str(self.detail_file("k")))
        summary = result["change_summary"]
        self.assertFalse(summary["first_build"])
        self.assertEqual(summary["documents"]["unchanged"], 3)
        self.assertEqual(summary["documents"]["new"], 0)
        self.assertEqual(sum(summary["sections"].values()), 0)
        detail = self.read_detail("k")
        self.assertEqual(detail["generated_documents"], [])
        self.assertFalse(detail["change_set"]["first_build"])

    def test_document_with_several_kinds_is_counted_in_each_kind(self):
        self.build("k", ALL)
        # a.md に参照を足すと、本文変更と参照変更の両方に該当する
        self.write(
            "docs/a.md", A_TEXT + f'\n[to c][c]\n\n[c]: c.md "{RECORD} {ID_C}"\n'
        )
        _, result = self.build("k", ALL)
        documents = result["change_summary"]["documents"]
        self.assertEqual(documents["content_changed"], 1)
        self.assertEqual(documents["references_changed"], 1)
        self.assertEqual(documents["unchanged"], 2)
        self.assertEqual(documents["new"], 0)
        self.assertEqual(result["generated_count"], 1)

    def test_detail_files_are_kept_per_toc_key(self):
        self.build("k", ALL)
        self.build("other", ALL)
        self.assertTrue(self.detail_file("k").is_file())
        self.assertTrue(self.detail_file("other").is_file())
        self.assertEqual(self.read_detail("k")["toc_key"], "k")
        self.assertEqual(self.read_detail("other")["toc_key"], "other")

    def test_failure_to_write_the_detail_file_does_not_publish_the_toc(self):
        real = state_store.write_if_changed

        def failing(root, skill, target, data):
            if Path(target).name.startswith("detail-"):
                raise state_store.StateStoreError(
                    state_store.KIND_WRITE, "書き込めない", Path(target)
                )
            return real(root, skill, target, data)

        with mock.patch.object(state_store, "write_if_changed", side_effect=failing):
            code, result = self.build("k", ALL)
        self.assertEqual(code, 3, result)
        self.assertEqual(result["stage"], "result_detail")
        self.assertFalse(result["confirmed_toc_present"])
        self.assertNotIn("detail_path", result)
        self.assertFalse(state_store.confirmed_toc_path(self.root, "k").exists())


class PreviousValuesTest(Base):
    """[DLID 索引]を新しくする前の値を控え、[ToC]の変更集合の比べる元にする。"""

    MOVED = ["docs/a.md", "docs/b.md", "docs/sub/c.md"]

    def previous_file(self, key="k"):
        return self.root / ".temp" / "doc-link" / "index-docs" / f"previous-{key}.json"

    def move_c(self):
        (self.root / "docs" / "sub").mkdir(exist_ok=True)
        (self.root / "docs" / "c.md").rename(self.root / "docs" / "sub" / "c.md")

    def edit_b(self):
        self.write("docs/b.md", B_TEXT + "\nmore body\n")

    def documents_of(self, result):
        detail = json.loads(Path(result["detail_path"]).read_text(encoding="utf-8"))
        return {d["doc_link_id"]: d for d in detail["change_set"]["documents"]}

    def test_a_move_survives_a_build_that_generates_other_documents(self):
        self.build("k", ALL)
        self.move_c()
        self.edit_b()
        _, result = self.build("k", self.MOVED)
        documents = result["change_summary"]["documents"]
        self.assertEqual(documents["path_changed"], 1)
        self.assertEqual(documents["content_changed"], 1)
        self.assertEqual(documents["references_changed"], 0)
        self.assertEqual(documents["unchanged"], 1)
        moved = self.documents_of(result)[ID_C]
        self.assertEqual(moved["kinds"], ["path_changed"])
        self.assertEqual(moved["old_path"], "docs/c.md")
        self.assertEqual(moved["new_path"], "docs/sub/c.md")
        self.assertFalse(self.previous_file().exists())

    def test_a_document_that_moved_and_changed_has_both_kinds(self):
        self.build("k", ALL)
        (self.root / "docs" / "sub").mkdir()
        (self.root / "docs" / "b.md").unlink()
        self.write("docs/sub/b.md", B_TEXT + "\nmore body\n")
        _, result = self.build("k", ["docs/a.md", "docs/sub/b.md", "docs/c.md"])
        moved = self.documents_of(result)[ID_B]
        self.assertEqual(moved["kinds"], ["path_changed", "content_changed"])
        self.assertEqual(moved["old_path"], "docs/b.md")
        self.assertEqual(moved["new_path"], "docs/sub/b.md")

    def test_a_move_is_kept_when_the_build_is_restarted_without_a_build_id(self):
        self.build("k", ALL)
        self.move_c()
        self.edit_b()
        _, first = self.advance("k", self.MOVED)
        self.assertEqual(first["action"], "invoke_toc_updater")
        self.assertTrue(self.previous_file().is_file())
        _, result = self.build("k", self.MOVED)
        self.assertEqual(result["change_summary"]["documents"]["path_changed"], 1)
        self.assertFalse(self.previous_file().exists())

    def test_a_move_that_was_undone_is_not_a_move(self):
        self.build("k", ALL)
        self.move_c()
        self.edit_b()
        self.advance("k", self.MOVED)
        (self.root / "docs" / "sub" / "c.md").rename(self.root / "docs" / "c.md")
        _, result = self.build("k", ALL)
        documents = result["change_summary"]["documents"]
        self.assertEqual(documents["path_changed"], 0)
        self.assertEqual(documents["content_changed"], 1)
        self.assertEqual(documents["unchanged"], 2)
        self.assertEqual(self.documents_of(result)[ID_C]["kinds"], [])

    def test_no_record_is_left_after_a_finished_build(self):
        self.assertEqual(self.build("k", ALL)[0], 0)
        self.assertFalse(self.previous_file().exists())
        self.edit_b()
        self.assertEqual(self.build("k", ALL)[0], 0)
        self.assertFalse(self.previous_file().exists())

    def test_the_record_is_kept_when_the_build_fails_and_used_by_the_next_one(self):
        self.build("k", ALL)
        self.move_c()
        real = state_store.write_if_changed

        def failing(root, skill, target, data):
            if Path(target).name.startswith("detail-"):
                raise state_store.StateStoreError(
                    state_store.KIND_WRITE, "書き込めない", Path(target)
                )
            return real(root, skill, target, data)

        with mock.patch.object(state_store, "write_if_changed", side_effect=failing):
            code, failed = self.build("k", self.MOVED)
        self.assertEqual(code, 3, failed)
        self.assertEqual(failed["stage"], "result_detail")
        self.assertTrue(self.previous_file().is_file())
        _, result = self.build("k", self.MOVED)
        self.assertEqual(result["change_summary"]["documents"]["path_changed"], 1)
        self.assertFalse(self.previous_file().exists())

    def test_unreadable_record_stops_the_build_before_publishing(self):
        self.build("k", ALL)
        toc_before = self.toc_bytes("k")
        self.previous_file().write_bytes(b"\xff not json")
        code, result = self.advance("k", ALL)
        self.assertEqual(code, 3, result)
        self.assertEqual(result["stage"], "previous_values")
        self.assertEqual(self.toc_bytes("k"), toc_before)
        self.assertTrue(result["dlid_index"]["ready"])

    def test_only_the_key_that_updates_the_path_records_the_move(self):
        # 複数のキーで同じ文書を使うとき、移動を報告するのは、[DLID 索引]を新しくした構築だけである
        self.build("k", ALL)
        self.build("other", ALL)
        self.move_c()
        self.edit_b()
        self.assertFalse(self.previous_file("k").exists())
        for key in ("k", "other"):
            code, result = self.advance(key, self.MOVED)
            self.assertEqual((code, result["action"]), (0, "invoke_toc_updater"))
        self.assertTrue(self.previous_file("k").is_file())
        self.assertFalse(self.previous_file("other").exists())


class DlidIndexFirstTest(Base):
    """[DLID 索引]は最初に完成し、[ToC]・意味検索の側がどう止まっても、[DLID]を解決できる。"""

    def statuses(self):
        code, result = run_json(
            resolve_dlid.main, ["--project-root", str(self.root), ID_A, S_B, ID_C]
        )
        self.assertEqual(code, 0, result)
        return [item["status"] for item in result["results"]]

    def assert_resolved(self, result):
        self.assertTrue(result["dlid_index"]["ready"], result)
        self.assertEqual(self.statuses(), ["resolved"] * 3)

    def test_dlids_resolve_while_the_generation_has_not_started(self):
        code, result = self.advance("k", ALL)
        self.assertEqual((code, result["action"]), (0, "invoke_toc_updater"))
        self.assertFalse((self.root / ".doc-link" / "toc").exists())
        self.assertTrue(result["dlid_index"]["published"])
        self.assert_resolved(result)

    def test_dlids_resolve_after_the_generation_failed(self):
        build_id = self.advance("k", ALL)[1]["build_id"]
        code, result = self.advance("k", ALL, "--build-id", build_id)
        self.assertEqual((code, result["stage"]), (3, "information"))
        self.assert_resolved(result)

    def test_dlids_resolve_when_the_toc_is_broken(self):
        self.build("k", ALL)
        path = state_store.confirmed_toc_path(self.root, "k")
        for data in (b"{broken", b"\xff"):
            with self.subTest(data=data):
                path.write_bytes(data)
                (self.root / "docs" / "c.md").rename(self.root / "docs" / "d.md")
                code, result = self.advance(
                    "k", ["docs/a.md", "docs/b.md", "docs/d.md"]
                )
                self.assertEqual(code, 3, result)
                self.assertEqual(path.read_bytes(), data)
                self.assert_resolved(result)
                (self.root / "docs" / "d.md").rename(self.root / "docs" / "c.md")

    def test_a_moved_document_resolves_before_the_toc_is_rebuilt(self):
        self.build("k", ALL)
        self.write("docs/b.md", B_TEXT + "\nmore\n")
        (self.root / "docs" / "c.md").rename(self.root / "docs" / "d.md")
        _, result = self.advance("k", ["docs/a.md", "docs/b.md", "docs/d.md"])
        self.assertEqual(result["action"], "invoke_toc_updater")
        self.assert_resolved(result)

    def test_a_failure_of_the_dlid_index_stops_before_the_toc(self):
        failure = dlid_index.BuildFailure(
            "publish", [dlid_index.IndexProblem(ID_A, "docs/a.md", "record", "x")]
        )
        with mock.patch.object(dlid_index, "build", side_effect=failure):
            code, result = self.advance("k", ALL)
        self.assertEqual((code, result["stage"]), (3, "dlid_index"))
        self.assertEqual(result["dlid_index"], {"ready": False})
        self.assertFalse((self.root / ".doc-link").exists())

    def test_the_toc_stage_never_writes_the_dlid_index(self):
        self.advance("k", ALL)
        before = self.snapshot(".doc-link/documents")
        self.assertEqual(self.build("k", ALL)[0], 0)
        self.assertEqual(self.snapshot(".doc-link/documents"), before)

    def test_section_and_reference_changes_are_reported_after_the_dlid_index_is_new(
        self,
    ):
        self.build("k", ALL)
        self.write("docs/b.md", B_TEXT.replace("body of b", "changed body"))
        _, result = self.build("k", ALL)
        self.assertEqual(result["change_summary"]["sections"]["body_changed"], 1)
        self.assertEqual(result["version"], 2)


class OldVersionKeptTest(Base):
    def test_candidate_validation_failure_keeps_old_toc(self):
        self.build("k", ALL)
        toc_before = self.toc_bytes("k")
        self.write("docs/b.md", B_TEXT + "\nmore\n")
        failure = toc_candidate.CandidateFailure(
            toc_candidate.FailureReport(
                toc_candidate.STAGE_VALIDATION,
                (toc_candidate.CandidateProblem(ID_B, "docs/b.md", None, "検査失敗"),),
                True,
            )
        )
        build_id = self.advance("k", ALL)[1]["build_id"]
        self.submit("k", ALL, build_id, ID_B)
        with mock.patch.object(
            toc_candidate, "validate_candidate", side_effect=failure
        ):
            code, result = self.advance("k", ALL, "--build-id", build_id)
        self.assertEqual(code, index_docs.EXIT_BUILD_FAILED)
        self.assertEqual(result["stage"], "candidate_validation")
        self.assertEqual(result["state"], "失敗")
        self.assertEqual(result["failed_from"], "参照検査確定")
        self.assertTrue(result["confirmed_toc_present"])
        self.assertEqual(self.toc_bytes("k"), toc_before)
        # 確定済みの[文書情報]は戻らない
        self.assertEqual(
            state_fixtures.load_document(self.root, ID_B)["purpose"],
            FIXED["purpose"],
        )
        # 再実行（B-09）で、生成せずに確定する
        code, result = self.advance("k", ALL)
        self.assertEqual(code, 0)
        self.assertEqual(result["action"], "done")
        self.assertEqual(result["version"], 2)

    def test_publish_failure_keeps_old_toc(self):
        self.build("k", ALL)
        toc_before = self.toc_bytes("k")
        self.write("docs/b.md", B_TEXT + "\nmore\n")
        build_id = self.advance("k", ALL)[1]["build_id"]
        self.submit("k", ALL, build_id, ID_B)
        error = state_store.StateStoreError(state_store.KIND_WRITE, "置き換え失敗")
        with mock.patch.object(state_store, "save_confirmed_toc", side_effect=error):
            code, result = self.advance("k", ALL, "--build-id", build_id)
        self.assertEqual(code, index_docs.EXIT_BUILD_FAILED)
        self.assertEqual(result["stage"], "publish")
        self.assertEqual(result["failed_from"], "候補検査済み")
        self.assertEqual(self.toc_bytes("k"), toc_before)

    def test_first_build_failure_creates_no_toc(self):
        build_id = self.advance("k", ALL)[1]["build_id"]
        for doc_id in (ID_A, ID_B, ID_C):
            self.submit("k", ALL, build_id, doc_id)
        failure = toc_candidate.CandidateFailure(
            toc_candidate.FailureReport(
                toc_candidate.STAGE_VALIDATION,
                (toc_candidate.CandidateProblem(None, None, None, "検査失敗"),),
                False,
            )
        )
        with mock.patch.object(
            toc_candidate, "validate_candidate", side_effect=failure
        ):
            code, result = self.advance("k", ALL, "--build-id", build_id)
        self.assertEqual(code, index_docs.EXIT_BUILD_FAILED)
        self.assertFalse(result["confirmed_toc_present"])
        self.assertFalse(state_store.confirmed_toc_path(self.root, "k").exists())

    def test_rejected_generation_fails_build_and_keeps_old_toc_and_saved_info(self):
        self.build("k", ALL)
        toc_before = self.toc_bytes("k")
        info_c_before = state_store.load_toc_document(self.root, ID_C)
        self.write("docs/b.md", B_TEXT + "\nmore\n")
        self.write("docs/c.md", C_TEXT + "\nmore\n")
        new_values = {**FIXED, "purpose": "新しい目的"}
        _, invoked = self.advance("k", ALL)
        build_id = invoked["build_id"]
        code, _ = self.submit("k", ALL, build_id, ID_B, new_values)
        self.assertEqual(code, 0)
        too_long = {**FIXED, "purpose": "あ" * 300}
        code, rejected = self.submit("k", ALL, build_id, ID_C, too_long)
        self.assertEqual(code, index_docs.EXIT_BUILD_FAILED)
        self.assertEqual(rejected["stage"], "information")
        self.assertEqual(rejected["problems"][0]["field"], "purpose")
        # 拒否理由に H・係数・余白・実際の長さが現れない
        text = self.without_random_values(json.dumps(rejected, ensure_ascii=False))
        self.assertNotIn("260", text)
        self.assertNotIn("300", text)
        self.assertNotIn("1.3", text)

        code, result = self.advance("k", ALL, "--build-id", build_id)
        self.assertEqual(code, index_docs.EXIT_BUILD_FAILED)
        self.assertEqual(result["stage"], "information")
        self.assertEqual([p["doc_link_id"] for p in result["problems"]], [ID_C])
        self.assertTrue(result["confirmed_toc_present"])
        self.assertEqual(self.toc_bytes("k"), toc_before)
        # 検証に通った B の[文書情報]は保存されたまま、通らなかった C は旧版のまま
        self.assertEqual(
            state_fixtures.load_document(self.root, ID_B)["purpose"], "新しい目的"
        )
        self.assertEqual(state_store.load_toc_document(self.root, ID_C), info_c_before)
        # 作業状態は削除される
        self.assertEqual(
            list((self.root / ".temp" / "doc-link" / "index-docs").glob("BUILD-*")),
            [],
        )

    def test_missing_generation_result_fails_instead_of_publishing(self):
        build_id = self.advance("k", ALL)[1]["build_id"]
        self.submit("k", ALL, build_id, ID_A)
        code, result = self.advance("k", ALL, "--build-id", build_id)
        self.assertEqual(code, index_docs.EXIT_BUILD_FAILED)
        self.assertEqual(result["stage"], "information")
        self.assertEqual(
            sorted(p["doc_link_id"] for p in result["problems"]), [ID_B, ID_C]
        )
        self.assertFalse(result["confirmed_toc_present"])
        self.assertFalse(state_store.confirmed_toc_path(self.root, "k").exists())

    def test_unreadable_document_stops_the_build(self):
        (self.root / "docs" / "b.md").write_bytes(b"\xff\xfe\x00bad\n")
        code, result = self.advance("k", ALL)
        self.assertEqual(code, index_docs.EXIT_BUILD_FAILED)
        self.assertEqual(result["stage"], "dlid_index")
        self.assertEqual(result["failed_from"], "開始")
        self.assertEqual(result["problems"][0]["path"], "docs/b.md")
        self.assertFalse((self.root / ".doc-link").exists())

    def test_unreadable_directory_stops_the_build_and_keeps_the_old_toc(self):
        if os.geteuid() == 0:
            self.skipTest("root は権限で読めなくならない")
        self.build("k", ALL)
        toc_before = self.toc_bytes("k")
        state_before = self.snapshot(".doc-link")
        self.write("docs/locked/d.md", C_TEXT.replace(ID_C, "DLID-mnpqrstvwxyz"))
        locked = self.root / "docs" / "locked"
        locked.chmod(0o000)
        self.addCleanup(locked.chmod, 0o755)
        code, result = self.run_main("advance", "--key", "k", "--dirs", "docs")
        self.assertEqual(code, index_docs.EXIT_BUILD_FAILED)
        self.assertEqual(result["stage"], "target_scope")
        self.assertEqual(result["problems"][0]["path"], "docs/locked")
        self.assertEqual(self.toc_bytes("k"), toc_before)
        self.assertEqual(self.snapshot(".doc-link"), state_before)

    def test_corrupt_confirmed_toc_stops_the_build(self):
        self.build("k", ALL)
        path = state_store.confirmed_toc_path(self.root, "k")
        path.write_bytes(b"not json")
        code, result = self.advance("k", ALL)
        self.assertEqual(code, index_docs.EXIT_BUILD_FAILED)
        self.assertEqual(result["stage"], "previous_values")
        self.assertTrue(result["dlid_index"]["ready"])
        self.assertEqual(path.read_bytes(), b"not json")


class MultipleKeysTest(Base):
    def test_update_and_departure_in_one_key_do_not_rewrite_the_other(self):
        keys = {"one": ["docs/a.md", "docs/b.md"], "two": ["docs/b.md", "docs/c.md"]}
        for key, paths in keys.items():
            code, _ = self.build(key, paths)
            self.assertEqual(code, 0)
        two_before = self.toc_bytes("two")

        # key one で共有の文書 b を更新する
        self.write("docs/b.md", B_TEXT + "\nmore\n")
        code, result = self.build("one", keys["one"])
        self.assertEqual(code, 0, result)
        self.assertEqual(result["version"], 2)
        self.assertEqual(self.toc_bytes("two"), two_before)

        # key one から b が離脱する
        code, result = self.build("one", ["docs/a.md"])
        self.assertEqual(code, 0, result)
        self.assertEqual(self.toc_bytes("two"), two_before)
        self.assertEqual(
            [
                d["doc_link_id"]
                for d in state_store.load_confirmed_toc(self.root, "two")["documents"]
            ],
            sorted([ID_B, ID_C]),
        )

    def test_document_with_verified_info_from_another_key_is_not_a_target(self):
        self.build("one", ["docs/a.md", "docs/b.md"])
        code, result = self.advance("two", ["docs/b.md", "docs/c.md"])
        self.assertEqual(code, 0)
        ids = [d["doc_link_id"] for b in result["batches"] for d in b["documents"]]
        self.assertEqual(ids, [ID_C])

    def test_value_confirmed_by_one_key_is_used_by_the_other_key(self):
        self.build("one", ["docs/a.md", "docs/b.md"])
        self.build("two", ["docs/b.md", "docs/c.md"])
        self.write("docs/b.md", B_TEXT + "\nmore\n")
        self.build("one", ["docs/a.md", "docs/b.md"])
        # 同じ文書の値は 1 つである。one の構築が確定した b の値を、two も使う
        applied = {
            key: {
                d["doc_link_id"]: d["applied_hash"]
                for d in state_store.load_confirmed_toc(self.root, key)["documents"]
            }
            for key in ("one", "two")
        }
        self.assertEqual(applied["two"][ID_B], applied["one"][ID_B])
        self.assertEqual(
            applied["two"][ID_B],
            state_fixtures.load_document(self.root, ID_B)["content_hash"],
        )
        # two の再構築は、内容が同じなので版を変えず、何も書き換えない
        state_before = self.snapshot(".doc-link")
        code, result = self.advance("two", ["docs/b.md", "docs/c.md"])
        self.assertEqual(code, 0)
        self.assertEqual(result["action"], "done")
        self.assertEqual((result["version"], result["published"]), (1, False))
        self.assertEqual(self.snapshot(".doc-link"), state_before)

    def test_rebuilding_keys_that_share_a_document_writes_nothing(self):
        # 共有する文書の記録を、先に別のキーの構築が書き換えていても、内容が同じ再構築は何も書き換えない
        keys = {"one": ["docs/a.md", "docs/b.md"], "two": ["docs/b.md", "docs/c.md"]}
        for key, paths in keys.items():
            self.build(key, paths)
        self.write("docs/b.md", B_TEXT + "\nmore\n")
        self.build("one", keys["one"])
        state_before = self.snapshot(".doc-link")
        for key, paths in (*keys.items(), *keys.items()):
            code, result = self.build(key, paths)
            self.assertEqual(code, 0, result)
            self.assertFalse(result["published"], key)
        self.assertEqual(self.snapshot(".doc-link"), state_before)


class ScopeRecordTest(Base):
    """構築の確定が[文書スコープ]を記録し、参照の検査の参照先は、記録に依らない（AC-060）。"""

    def test_a_build_records_the_key_and_the_target_spec(self):
        code, result = self.build("one", ["docs/a.md", "docs/b.md"])
        self.assertEqual(code, 0, result)
        self.assertEqual(
            state_store.load_document_scope(self.root, "one"),
            {
                "key": "one",
                "paths": ["docs/a.md", "docs/b.md"],
                "dirs": [],
                "exclude": [],
            },
        )

    def test_a_first_build_and_the_same_spec_do_not_report_a_scope_change(self):
        _, first = self.build("one", ["docs/a.md", "docs/b.md"])
        _, again = self.build("one", ["docs/a.md", "docs/b.md"])
        self.assertIsNone(first["scope_changed"])
        self.assertIsNone(again["scope_changed"])

    def test_a_build_with_another_spec_reports_the_scope_change_to_the_user(self):
        self.build("one", ["docs/a.md", "docs/b.md"])
        code, result = self.build("one", ["docs/a.md"])
        self.assertEqual(code, 0, result)
        self.assertEqual(
            result["scope_changed"]["before"]["paths"], ["docs/a.md", "docs/b.md"]
        )
        self.assertEqual(result["scope_changed"]["after"]["paths"], ["docs/a.md"])
        self.assertTrue(any("文書スコープ" in w for w in result["warnings"]))

    def test_a_build_that_waits_for_generation_has_recorded_with_the_dlid_index(self):
        code, result = self.advance("one", ALL)
        self.assertEqual((code, result["action"]), (0, "invoke_toc_updater"))
        self.assertEqual(state_store.list_scope_keys(self.root), ["one"])

    def test_rebuilding_with_the_same_spec_rewrites_nothing(self):
        self.build("one", ["docs/a.md", "docs/b.md"])
        record = state_store.document_scope_path(self.root, "one")
        os.utime(record, ns=(1_000_000_000, 1_000_000_000))
        code, _ = self.build("one", ["docs/a.md", "docs/b.md"])
        self.assertEqual(code, 0)
        self.assertEqual(record.stat().st_mtime_ns, 1_000_000_000)

    def test_a_build_that_changes_no_version_still_records(self):
        self.build("one", ["docs/a.md", "docs/b.md"])
        record = state_store.document_scope_path(self.root, "one")
        expected = record.read_bytes()
        record.unlink()
        code, result = self.build("one", ["docs/a.md", "docs/b.md"])
        self.assertEqual((code, result["published"]), (0, False), result)
        self.assertEqual(record.read_bytes(), expected)

    def test_a_reference_into_another_recorded_key_is_found(self):
        # a.md は b.md を参照する。b.md は、別のキー two の文書スコープにある
        self.build("two", ["docs/b.md", "docs/c.md"])
        code, result = self.build("one", ["docs/a.md"])
        self.assertEqual(code, 0, result)
        self.assertEqual(result["reference_check"]["summary"], {"match": 1})
        # 参照先を読むだけで、別のキーの[確定 ToC]・文書の内容は変わらない
        self.assertEqual(
            [
                d["doc_link_id"]
                for d in state_store.load_confirmed_toc(self.root, "one")["documents"]
            ],
            [ID_A],
        )

    def test_a_reference_into_a_range_nobody_recorded_is_found(self):
        code, result = self.build("one", ["docs/a.md"])
        self.assertEqual(code, 0, result)
        self.assertEqual(result["reference_check"]["summary"], {"match": 1})

    def test_a_corrupt_record_of_another_key_is_reported_and_the_build_completes(self):
        self.build("two", ["docs/b.md", "docs/c.md"])
        state_store.document_scope_path(self.root, "two").write_text("{")
        toc_before = self.toc_bytes("two")
        code, result = self.build("one", ["docs/a.md"])
        self.assertEqual(code, 0, result)
        self.assertEqual(result["action"], "done")
        self.assertEqual(result["reference_check"]["unreadable_scopes"], 1)
        self.assertTrue(any("unreadable_scopes" in w for w in result["warnings"]))
        self.assertEqual(
            state_store.document_scope_path(self.root, "two").read_text(), "{"
        )
        self.assertEqual(self.toc_bytes("two"), toc_before)


class ExcludedDocumentsTest(Base):
    def test_missing_and_duplicate_ids_are_reported_and_others_enter_the_toc(self):
        self.write("docs/noid.md", "# No id\n")
        self.write("docs/dup1.md", f"---\ndoc_link_id: {ID_C}\n---\n# dup\n")
        paths = [*ALL, "docs/noid.md", "docs/dup1.md"]
        code, result = self.build("k", paths)
        self.assertEqual(code, 0, result)
        # 標準出力は件数だけで、除外した文書の一覧は明細ファイルにある
        self.assertNotIn("excluded", result)
        self.assertEqual(result["excluded_counts"], {"missing": 1, "duplicate": 2})
        detail = json.loads(Path(result["detail_path"]).read_text(encoding="utf-8"))
        excluded = {e["path"]: e for e in detail["change_set"]["excluded"]}
        self.assertEqual(excluded["docs/noid.md"]["reason"], "missing")
        self.assertEqual(excluded["docs/c.md"]["reason"], "duplicate")
        self.assertEqual(excluded["docs/dup1.md"]["reason"], "duplicate")
        toc = state_store.load_confirmed_toc(self.root, "k")
        self.assertEqual(
            sorted(d["doc_link_id"] for d in toc["documents"]), [ID_A, ID_B]
        )


class PremiseTest(Base):
    def test_unknown_build_id_is_rejected(self):
        code, result = self.advance("k", ALL, "--build-id", "BUILD-00000000")
        self.assertEqual(code, 1)
        self.assertIn("識別値に対応する構築が無い", "".join(result["errors"]))
        self.assertFalse((self.root / ".doc-link").exists())

    def test_malformed_build_id_is_rejected(self):
        code, result = self.advance("k", ALL, "--build-id", "../../x")
        self.assertEqual(code, 1)
        self.assertIn("識別値の形式が正しくない", "".join(result["errors"]))

    def test_build_id_for_another_key_or_spec_is_rejected(self):
        build_id = self.advance("k", ALL)[1]["build_id"]
        for code, result in (
            self.advance("other", ALL, "--build-id", build_id),
            self.advance("k", ["docs/a.md", "docs/b.md"], "--build-id", build_id),
            self.submit("other", ALL, build_id, ID_A),
        ):
            self.assertEqual(code, 1)
            self.assertIn("対象指定が合わない", "".join(result["errors"]))
        self.assertFalse((self.root / ".doc-link" / "toc").exists())
        self.assertEqual(state_store.list_scope_keys(self.root), ["k"])

    def test_submit_for_document_outside_the_request_is_rejected(self):
        build_id = self.advance("k", ALL)[1]["build_id"]
        code, result = self.submit("k", ALL, build_id, "DLID-zzzzzzzzzzzz")
        self.assertEqual(code, 1)
        self.assertIn("依頼に含まれない文書の結果", "".join(result["errors"]))
        self.assertFalse((self.root / ".doc-link" / "toc").exists())

    def test_submit_twice_is_rejected_and_does_not_overwrite(self):
        build_id = self.advance("k", ALL)[1]["build_id"]
        self.assertEqual(self.submit("k", ALL, build_id, ID_A)[0], 0)
        info = state_fixtures.load_document(self.root, ID_A)
        other = {**FIXED, "purpose": "別の目的"}
        code, result = self.submit("k", ALL, build_id, ID_A, other)
        self.assertEqual(code, 1)
        self.assertIn("生成対象でない文書の結果", "".join(result["errors"]))
        self.assertEqual(state_fixtures.load_document(self.root, ID_A), info)

    def test_submit_without_advance_is_rejected(self):
        code, result = self.submit("k", ALL, "BUILD-12345678", ID_A)
        self.assertEqual(code, 1)
        self.assertIn("識別値に対応する構築が無い", "".join(result["errors"]))

    def test_conflicting_target_arguments_are_rejected_with_exit_1(self):
        before = self.snapshot()
        for args, reason in (
            (("--paths", "docs/a.md"), "--key が必要"),
            (("--key", "all", "--paths", "docs/a.md"), "予約語"),
            (("--key", "k"), "記録されていない"),
            (("--key", "k", "--all", "--paths", "docs/a.md"), "廃止した"),
        ):
            with self.subTest(args=args):
                code, result = self.run_main("advance", *args)
                self.assertEqual(code, 1)
                self.assertIn(reason, "".join(result["errors"]))
                self.assertEqual(self.snapshot(), before)

    def test_unknown_argument_exits_2(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as caught:
                index_docs.main(["advance", "--unknown"])
        self.assertEqual(caught.exception.code, 2)

    def test_state_machine_rejects_skipping_a_stage(self):
        session = index_docs.bsm.BuildSession()
        with self.assertRaises(index_docs.bsm.TransitionRejected):
            session.apply(
                index_docs.bsm.EVENT_COMMIT,
                index_docs.bsm.BuildFacts(commit_succeeded=True),
            )

    def test_rejected_title_is_required_without_h1(self):
        self.write("docs/noh1.md", f"---\ndoc_link_id: {ID_C}\n---\nbody only\n")
        paths = ["docs/noh1.md"]
        _, invoked = self.advance("k", paths)
        build_id = invoked["build_id"]
        code, rejected = self.submit("k", paths, build_id, ID_C)
        self.assertEqual(code, index_docs.EXIT_BUILD_FAILED)
        self.assertEqual(rejected["problems"][0]["field"], "title")


class WaveTest(Base):
    def test_batches_split_by_directory_and_limits(self):
        paths = []
        for directory in range(2):
            for index in range(4):
                doc_id = f"DLID-d{directory}00000000{index:02d}"[:17]
                path = f"docs/dir{directory}/f{index}.md"
                self.write(path, f"---\ndoc_link_id: {doc_id}\n---\n# F{index}\n")
                paths.append(path)
        code, result = self.advance("k", paths)
        self.assertEqual(code, 0)
        sizes = [len(b["documents"]) for b in result["batches"]]
        self.assertEqual(sizes, [3, 1, 3, 1])
        self.assertEqual(result["remaining_documents"], 0)

    def test_more_than_ten_batches_are_issued_in_waves(self):
        paths = []
        for directory in range(12):
            path = f"docs/d{directory:02d}/f.md"
            doc_id = f"DLID-w{directory:02d}000000000"[:17]
            self.write(path, f"---\ndoc_link_id: {doc_id}\n---\n# F\n")
            paths.append(path)
        code, first = self.advance("k", paths)
        self.assertEqual(len(first["batches"]), 10)
        self.assertEqual(first["remaining_documents"], 2)
        build_id = first["build_id"]
        for batch in first["batches"]:
            for document in batch["documents"]:
                self.assertEqual(
                    self.submit("k", paths, build_id, document["doc_link_id"])[0], 0
                )
        code, second = self.advance("k", paths, "--build-id", build_id)
        self.assertEqual(code, 0)
        self.assertEqual(second["build_id"], build_id)
        self.assertEqual(len(second["batches"]), 2)
        self.assertEqual(second["remaining_documents"], 0)
        for batch in second["batches"]:
            for document in batch["documents"]:
                self.assertEqual(
                    self.submit("k", paths, build_id, document["doc_link_id"])[0], 0
                )
        code, done = self.advance("k", paths, "--build-id", build_id)
        self.assertEqual(code, 0)
        self.assertEqual(done["action"], "done")
        self.assertEqual(done["generated_count"], 12)


@unittest.skipUnless(shutil.which("uv"), "uv が使えない環境では実行しない")
class EntryScriptWithUvTest(Base):
    SCRIPT = SKILL_SCRIPTS_DIR / "index_docs.py"

    def setUp(self):
        super().setUp()
        # 別プロセスで動くので、基盤判定の差し替えは届かない。設定ファイルで[ToC]を強制し、実機の doc-db に触れない
        config = self.root / ".doc-link" / "config.json"
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('{"backend": "toc"}\n', encoding="utf-8")

    def uv_run(self, *args):
        return subprocess.run(
            [
                "uv",
                "run",
                "--locked",
                str(self.SCRIPT),
                *args,
            ],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_build_through_uv_keeps_values_unchanged(self):
        common = ["--project-root", str(self.root), "--key", "k", "--paths", *ALL]
        completed = self.uv_run("advance", *common)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        invoked = json.loads(completed.stdout)
        self.assertEqual(invoked["action"], "invoke_toc_updater")
        build_id = invoked["build_id"]
        values = {
            **FIXED,
            "purpose": '改行\nと "引用符" と `backtick` と 日本語 と -dash',
            "keywords": ["-先頭がハイフン", "k2", "k3", "k4", "k5"],
        }
        for batch in invoked["batches"]:
            for document in batch["documents"]:
                completed = self.uv_run(
                    "submit",
                    *common,
                    "--build-id",
                    build_id,
                    *submit_args(document["doc_link_id"], values),
                )
                self.assertEqual(completed.returncode, 0, completed.stderr)
        completed = self.uv_run("advance", *common, "--build-id", build_id)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout)["action"], "done")
        info = state_fixtures.load_document(self.root, ID_A)
        self.assertEqual(info["purpose"], values["purpose"])
        self.assertEqual(info["keywords"], values["keywords"])

    def test_rejected_target_exits_1(self):
        completed = self.uv_run(
            "advance", "--project-root", str(self.root), "--paths", "docs/a.md"
        )
        self.assertEqual(completed.returncode, 1)
        self.assertIn("--key が必要", "".join(json.loads(completed.stdout)["errors"]))

    def test_failure_exits_3(self):
        (self.root / "docs" / "b.md").write_bytes(b"\xff\xfe\x00bad\n")
        completed = self.uv_run(
            "advance",
            "--project-root",
            str(self.root),
            "--key",
            "k",
            "--paths",
            *ALL,
        )
        self.assertEqual(completed.returncode, 3, completed.stderr)
        self.assertEqual(json.loads(completed.stdout)["stage"], "dlid_index")

    def test_invalid_argument_exits_2(self):
        completed = self.uv_run("advance", "--unknown")
        self.assertEqual(completed.returncode, 2)


class BrokenWorkFileTest(Base):
    """作業状態のファイルが壊れている・合わないときは、例外で落ちずに、原因を返す。"""

    def setUp(self):
        super().setUp()
        self.build_id = self.advance("k", ALL)[1]["build_id"]
        self.path = (
            self.root / ".temp" / "doc-link" / "index-docs" / f"{self.build_id}.json"
        )

    def test_a_broken_build_file_is_rejected(self):
        for data in (b"{broken", b"\xff", b"[]", b'{"build_id": "BUILD-00000000"}'):
            with self.subTest(data=data):
                self.path.write_bytes(data)
                code, result = self.advance("k", ALL, "--build-id", self.build_id)
                self.assertEqual(code, 1, result)
                self.assertIn(self.build_id, "".join(result["errors"]))
                self.assertFalse((self.root / ".doc-link" / "toc").exists())

    def test_a_result_for_an_invalid_target_is_rejected(self):
        code, result = self.submit("all", ALL, self.build_id, ID_A)
        self.assertEqual(code, 1)
        self.assertIn("予約語", "".join(result["errors"]))

    def test_a_build_file_without_a_target_rejects_the_delivery(self):
        saved = json.loads(self.path.read_text("utf-8"))
        without_target = {k: v for k, v in saved.items() if k != "target_spec"}
        for broken in (without_target, {**saved, "toc_key": 1}):
            with self.subTest(keys=sorted(broken)):
                self.path.write_text(json.dumps(broken), encoding="utf-8")
                args = ["deliver", "--project-root", str(self.root)]
                args += ["--build-id", self.build_id, "--doc-id", ID_A]
                code, result = run_json(index_docs.main, [*args, "--exit-value", "0"])
                self.assertEqual(code, 1, result)
                self.assertIn(self.build_id, "".join(result["errors"]))


if __name__ == "__main__":
    unittest.main()
