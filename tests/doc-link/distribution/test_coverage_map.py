"""`coverage_map.md`（要件と検証の対応の記録）が、設計書・要件定義書・実装したテストと食い違っていないことを検査する。

`coverage_map.md` は開発用の文書であり、配布物には含めない。この検査は開発リポジトリの文書を読む。

- 設計書の「要件から設計・受け入れ検証への対応」の表の全行が、`coverage_map.md` に同じ要件の欄の見出し（`## `）で
  載っている。行ごとに、表が挙げる受け入れ条件（AC）がその見出しの下に `### AC-NNN` で載っている
- 要件定義書の AC がすべて、表のどこかの行に載っている（表の抜けを検出する）
- 要件の AC の見出し（`### AC-NNN`）は、項目を 1 つ以上持つ
- 対応の各項目（見出しの下の、`- ` で始まる行）は、対応するテスト・手動確認の参照を持つか、「対応なし」と書かれている
- `<ファイル>::<クラス>::<テスト名>` の参照は、実在するテストを指す。手動確認の文書の参照は、`manual/` の
  実在するファイルを指すリンクである
- 設計書の「テストの規範」が挙げる遷移表の行のそれぞれと、「横断シナリオ」の番号・名前が、1 項目ずつ載っている
- 項目（`- ` で始まる行）は、ほかの文書と決定の ID を、リンクにせずに書かない。リンクの定義は、過不足なく書かれ、
  手動確認の文書を除き、ラベルの[セクション ID]を持つ見出しの、今のアンカーを指す
- 項目が挙げるテストのファイルは、必ず `<ファイル>::<クラス>::<テスト名>` の形で書く
- 「対応なし」の項目は、AC の下かどうかによらず、`KNOWN_GAPS` と一致する。抜けが埋まったとき、または増えたときに、記録と
  この一覧を同時に直す（抜けは利用者へ報告する）
- 受け入れ条件を ID の無い項目の並びで持つ要件（REQ-008・REQ-009）は、その「受け入れ条件」の節の項目が、入れ子の項目を
  含めて、同じ文・同じ順で 1 項目ずつ載っている
"""

import ast
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from distribution_support import PROJECT_ROOT, TESTS_ROOT  # noqa: E402

sys.path.insert(0, str(PROJECT_ROOT / "plugins" / "doc-link" / "scripts"))
from markdown_reader import read_document  # noqa: E402

COVERAGE_MAP = Path(__file__).resolve().parent / "coverage_map.md"
DESIGN = PROJECT_ROOT / "docs" / "specs" / "design" / "DES-009_verification.md"
REQUIREMENTS_DIR = PROJECT_ROOT / "docs" / "specs" / "requirement"
CONDITIONS_HEADING = "受け入れ条件"
#: 受け入れ条件を ID の無い項目の並びで持つ要件。`coverage_map.md` の見出しから、（文書、読み取れるはずの項目の数の下限）への対応
CONDITION_LISTS = {
    "REQ-008 受け入れ条件": (
        "docs/specs/reference-update/requirement/REQ-008_reference-update.md",
        20,
    ),
    "REQ-009 受け入れ条件": (
        "docs/specs/satisfies-metadata/requirement/REQ-009_satisfies-metadata.md",
        19,
    ),
}
MANUAL_DIR = TESTS_ROOT / "manual"

NO_COUNTERPART = "対応なし"
# 対応なしと記録した項目の文（「→」より前）。記録を直したときは、この一覧も同じ変更で直す
KNOWN_GAPS = {"[DLID 索引]の構築で、表に無いイベントを拒否すること"}

TEST_REFERENCE = re.compile(r"`([\w./-]+\.py)::(\w+)::(\w+)`")
MANUAL_REFERENCE = re.compile(r"\[([\w-]+_manual\.md)\]\[([\w-]+)\]")
TRANSITION_RANGE = re.compile(r"([A-Z])-(\d+)〜\1-(\d+)")
TRANSITION_ITEM = re.compile(r"^- ([A-Z]-\d+) →")
TEST_FILE = re.compile(r"`[^`]*\w\.py[^`]*`")
SCENARIO_IN_DESIGN = re.compile(r"^(\d+)\. ([^：]+)：", re.M)
SCENARIO_IN_MAP = re.compile(r"^- (\d+) (.+?) →")
STATE_SECTION = "状態テストの規範（設計書の「テストの規範」）"
SCENARIO_SECTION = "横断シナリオ（設計書の「横断シナリオ」）"
# 日本語の文字に続く ID も見つけるため、語の境界は ASCII の文字だけで決める
DOCUMENT_MENTION = re.compile(
    r"\b(?:(?:REQ|DES|ADR)-\d{3}|D-\d{3})\b|設計書の|要件定義書の", re.ASCII
)
AC_RUN = re.compile(r"AC-([\d／〜]+)")


def displayed(line):
    """リファレンスリンク（`[文字][ラベル]`）を、表示される文字に戻す。設計書は要件の ID をリンクにして書く。"""
    return re.sub(r"\[([^\]]+)\]\[[^\]]*\]", r"\1", line)


def design_rows():
    """設計書の対応表の各行の（要件の欄, 受け入れ条件の ID の集合）。"""
    text = DESIGN.read_text(encoding="utf-8")
    start = text.index("## 2. 要件から設計・受け入れ検証への対応")
    end = text.index('<a id="sec-3">')
    rows = []
    for line in map(displayed, text[start:end].splitlines()):
        if not re.match(r"^\| N?FR-", line):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        rows.append((cells[0], expand_acceptance_criteria(cells[2])))
    return rows


def design_section(start, end):
    """設計書の、見出し `start` から、`end`（無ければ文書の終わり）までの本文。"""
    text = DESIGN.read_text(encoding="utf-8")
    begin = text.index(start)
    return text[begin : text.index(end, begin) if end else len(text)]


def expand_acceptance_criteria(cell):
    found = set()
    for run in AC_RUN.findall(cell):
        for part in run.split("／"):
            if not part:
                continue
            if "〜" in part:
                first, last = part.split("〜")
                found.update(f"AC-{n:03d}" for n in range(int(first), int(last) + 1))
            else:
                found.add(f"AC-{int(part):03d}")
    return found


def requirement_acceptance_criteria():
    found = set()
    for path in sorted(REQUIREMENTS_DIR.glob("REQ-*.md")):
        found.update(
            re.findall(r"^### (AC-\d+)\b", path.read_text(encoding="utf-8"), re.M)
        )
    return found


def listed_conditions(text):
    """要件の文書の「受け入れ条件」の節の項目。見出しの[セクション ID]の書式に依らず、節の範囲の中だけを読む。"""
    document = read_document(text)
    (heading,) = (
        heading
        for heading in document.headings
        if heading.text_without_id == CONDITIONS_HEADING
    )
    lines = "".join(document.lines[heading.end_line : heading.section_end_line])
    # 入れ子の項目をまとめる行（「…次を満たすこと」）は、項目として数えない
    return [
        displayed(line.strip().removeprefix("- "))
        for line in lines.splitlines()
        if line.lstrip().startswith("- ") and not line.endswith("次を満たすこと")
    ]


def parse_map():
    """`## ` ごとの `### ` の見出しと、`- ` の項目を返す。"""
    sections = {}
    current = None
    subsection = None
    for line in COVERAGE_MAP.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            sections[current] = {"acs": {}, "items": []}
            subsection = None
        elif line.startswith("### ") and current is not None:
            subsection = line[4:].strip()
            sections[current]["acs"][subsection] = []
        elif line.startswith("- ") and current is not None:
            sections[current]["items"].append(line)
            if subsection is not None:
                sections[current]["acs"][subsection].append(line)
    return sections


def link_definitions(text):
    """大文字にそろえたラベルごとの、リンクの定義（title の有無を問わない）。"""
    return {
        definition.label.upper(): definition
        for definition in read_document(text).references
    }


def test_methods():
    """テストのファイルごとの {クラス名: {メソッド名}}。"""
    found = {}
    for path in TESTS_ROOT.rglob("test_*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        classes = {
            node.name: {
                child.name for child in node.body if isinstance(child, ast.FunctionDef)
            }
            for node in tree.body
            if isinstance(node, ast.ClassDef)
        }
        found[str(path.relative_to(TESTS_ROOT))] = classes
    return found


class CoverageMapTest(unittest.TestCase):
    def setUp(self):
        self.rows = design_rows()
        self.sections = parse_map()

    def test_design_table_is_read(self):
        self.assertGreaterEqual(len(self.rows), 12)

    def test_every_design_row_is_in_the_map_with_its_acceptance_criteria(self):
        for requirement, criteria in self.rows:
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, self.sections)
                self.assertLessEqual(
                    criteria,
                    set(self.sections[requirement]["acs"]),
                    "AC の見出しが無い",
                )

    def test_every_requirement_acceptance_criterion_is_in_the_design_table(self):
        in_table = set().union(*(criteria for _, criteria in self.rows))
        self.assertEqual(requirement_acceptance_criteria() - in_table, set())

    def test_every_requirement_acceptance_criterion_is_in_the_map(self):
        in_map = {ac for section in self.sections.values() for ac in section["acs"]}
        self.assertEqual(
            {ac for ac in requirement_acceptance_criteria() if ac not in in_map}, set()
        )

    def test_every_acceptance_criterion_in_the_map_has_an_item(self):
        for requirement, section in self.sections.items():
            for heading, items in section["acs"].items():
                with self.subTest(requirement=requirement, heading=heading):
                    self.assertTrue(items)

    def test_every_item_has_a_counterpart_or_says_there_is_none(self):
        for requirement, section in self.sections.items():
            for item in section["items"]:
                with self.subTest(requirement=requirement, item=item[:60]):
                    self.assertTrue(
                        TEST_REFERENCE.search(item)
                        or MANUAL_REFERENCE.search(item)
                        or NO_COUNTERPART in item
                    )

    def test_every_test_reference_points_at_an_existing_test(self):
        methods = test_methods()
        references = TEST_REFERENCE.findall(COVERAGE_MAP.read_text(encoding="utf-8"))
        self.assertGreater(len(references), 100)
        for path, class_name, test_name in references:
            with self.subTest(reference=f"{path}::{class_name}::{test_name}"):
                self.assertIn(path, methods)
                self.assertIn(class_name, methods[path])
                self.assertIn(test_name, methods[path][class_name])

    def test_every_manual_reference_points_at_an_existing_document(self):
        text = COVERAGE_MAP.read_text(encoding="utf-8")
        references = MANUAL_REFERENCE.findall(text)
        self.assertTrue(references)
        self.assertEqual(
            len(re.findall(r"\w_manual\.md\b", re.sub(r"^\[.*", "", text, flags=re.M))),
            len(references),
            "リンクにしていない手動確認の文書がある",
        )
        definitions = link_definitions(text)
        for name, label in references:
            with self.subTest(manual=name):
                target = COVERAGE_MAP.parent / definitions[label.upper()].path
                self.assertEqual(target.resolve(), MANUAL_DIR / name)
                self.assertTrue(target.is_file())

    def test_items_without_a_counterpart_match_the_known_gaps(self):
        gaps = {
            item.removeprefix("- ").split(" → ")[0]
            for section in self.sections.values()
            for item in section["items"]
            if NO_COUNTERPART in item
        }
        self.assertEqual(gaps, KNOWN_GAPS)

    def test_every_transition_of_the_design_has_its_own_item(self):
        rules = design_section("## 1. テストの規範", "## 2. ")
        expected = [
            f"{table}-{number:02d}"
            for table, first, last in TRANSITION_RANGE.findall(rules)
            for number in range(int(first), int(last) + 1)
        ]
        self.assertGreaterEqual(len(expected), 34)
        items = map(TRANSITION_ITEM.match, self.sections[STATE_SECTION]["items"])
        self.assertEqual(
            sorted(found.group(1) for found in items if found), sorted(expected)
        )

    def test_every_condition_of_a_list_has_its_own_item(self):
        for section, (path, minimum) in CONDITION_LISTS.items():
            with self.subTest(section=section):
                text = (PROJECT_ROOT / path).read_text(encoding="utf-8")
                expected = listed_conditions(text)
                self.assertGreaterEqual(len(expected), minimum)
                written = [
                    item.removeprefix("- ").split(" → ")[0]
                    for item in self.sections[section]["items"]
                ]
                self.assertEqual(written, expected)

    def test_only_the_items_of_the_conditions_section_are_read(self):
        for section_id in ("", "<!-- dl-0123ab -->", " <!-- DLID-0123456789ab -->"):
            text = (
                f"# 要件\n\n- 前の節\n\n## 受け入れ条件{section_id}\n\n"
                "- [用語]と[表示][r]の条件\n- 次を満たすこと\n  - 入れ子の条件\n\n"
                "## 後の節\n\n- 後の項目\n\n[r]: a.md\n"
            )
            for source in (text, text.replace("## 後の節\n\n- 後の項目\n\n", "")):
                with self.subTest(source=source):
                    self.assertEqual(
                        listed_conditions(source),
                        ["[用語]と表示の条件", "入れ子の条件"],
                    )

    def test_every_test_file_is_written_with_its_class_and_test(self):
        for section in self.sections.values():
            for item in section["items"]:
                for mention in TEST_FILE.findall(item):
                    with self.subTest(mention=mention):
                        self.assertRegex(mention, TEST_REFERENCE)

    def test_the_scenarios_have_the_numbers_and_names_of_the_design(self):
        expected = SCENARIO_IN_DESIGN.findall(
            design_section("## 3. 横断シナリオ", None)
        )
        self.assertGreaterEqual(len(expected), 9)
        written = [
            SCENARIO_IN_MAP.match(item).groups()
            for item in self.sections[SCENARIO_SECTION]["items"]
        ]
        self.assertEqual(written, expected)

    def test_other_documents_are_mentioned_only_by_links(self):
        lines = COVERAGE_MAP.read_text(encoding="utf-8").splitlines()
        for item in (line for line in lines if line.startswith("- ")):
            text = re.sub(r"`[^`]*`|\[[^\]]+\]\[[^\]]+\]", "", item)
            with self.subTest(item=item[:60]):
                self.assertEqual(DOCUMENT_MENTION.findall(text), [])

    def test_every_link_points_at_the_current_anchor_of_its_section(self):
        text = COVERAGE_MAP.read_text(encoding="utf-8")
        definitions = link_definitions(text)
        used = {
            label.upper()
            for label in re.findall(r"\]\[([^\]]+)\]", re.sub(r"`[^`]*`", "", text))
        }
        self.assertTrue(used)
        self.assertEqual(set(definitions), used)
        manual = {label.upper() for _, label in MANUAL_REFERENCE.findall(text)}
        for label in set(definitions) - manual:
            with self.subTest(label=label):
                definition = definitions[label]
                target = (COVERAGE_MAP.parent / definition.path).read_text("utf-8")
                anchors = [
                    heading.anchor
                    for heading in read_document(target).headings
                    if (heading.section_id or "").upper() == label
                ]
                self.assertEqual(anchors, [definition.fragment])

    def test_map_is_not_a_distributed_document(self):
        self.assertNotIn(
            PROJECT_ROOT / "plugins", COVERAGE_MAP.parents, "配布物に含めない"
        )


if __name__ == "__main__":
    unittest.main()
