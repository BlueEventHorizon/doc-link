import hashlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from markdown_samples import insert_after_heading, random_documents  # noqa: E402

import content_hash  # noqa: E402
from content_hash import (  # noqa: E402
    RECORD_LENGTH,
    document_content_hash,
    is_record_word,
    record_matches,
    remove_comment_lines,
    section_content_hashes,
    title_value,
)
from markdown_reader import read_document  # noqa: E402

ID_A = "DLID-0123456789ab"
ID_B = "DLID-abcdefghjkmn"
H1 = "a" * RECORD_LENGTH
H2 = "b" * RECORD_LENGTH


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def doc(record=None, body="本文\n", link_text="参照", dest="b.md"):
    title = f"{record} {ID_B}" if record else ID_B
    return f'# 題 {ID_A}\n\n{body}\n[{link_text}][r]\n\n[r]: {dest} "{title}"\n'


class RecordWordTest(unittest.TestCase):
    def test_valid(self):
        self.assertTrue(is_record_word(H1))
        self.assertTrue(is_record_word("0123456789abcdef"[:RECORD_LENGTH]))

    def test_invalid(self):
        n = RECORD_LENGTH
        for word in (
            None,
            "",
            "A" * n,
            "a" * (n - 1),
            "a" * (n + 1),
            "g" * n,
            "a" * (n - 1) + "G",
        ):
            with self.subTest(word=word):
                self.assertFalse(is_record_word(word))

    def test_the_full_hash_is_not_a_record_word(self):
        self.assertFalse(is_record_word(sha("x")))

    def test_title_value_is_a_record_word_taken_from_the_head_of_the_hash(self):
        full = document_content_hash("# T\n")
        self.assertEqual(len(full), 64)
        self.assertEqual(title_value(full), full[:RECORD_LENGTH])
        self.assertTrue(is_record_word(title_value(full)))

    def test_record_matches_compares_with_the_head_of_the_hash(self):
        full = document_content_hash("# T\n")
        other = document_content_hash("# U\n")
        self.assertTrue(record_matches(title_value(full), full))
        self.assertFalse(record_matches(title_value(other), full))
        self.assertFalse(record_matches(None, full))
        self.assertFalse(record_matches(full, full))

    def test_read_recorded_hash(self):
        definition = read_document(f'[r]: b.md "{H1} {ID_B}"\n').references[0]
        self.assertEqual(content_hash.read_recorded_hash(definition), H1)
        definition = read_document(f'[r]: b.md "{ID_B}"\n').references[0]
        self.assertIsNone(content_hash.read_recorded_hash(definition))
        definition = read_document(
            f'[r]: b.md "{"A" * RECORD_LENGTH} {ID_B}"\n'
        ).references[0]
        self.assertIsNone(content_hash.read_recorded_hash(definition))


class DocumentHashTest(unittest.TestCase):
    def test_known_vector(self):
        text = "# T\n"
        self.assertEqual(document_content_hash(text), sha(text))
        self.assertEqual(
            document_content_hash(""),
            "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        )

    def test_includes_frontmatter(self):
        a = f"---\ndoc_link_id: {ID_A}\n---\n# T\n"
        b = f"---\ndoc_link_id: {ID_B}\n---\n# T\n"
        self.assertEqual(document_content_hash(a), sha(a))
        self.assertNotEqual(document_content_hash(a), document_content_hash(b))

    def test_line_endings_are_kept(self):
        self.assertNotEqual(
            document_content_hash("# T\nx\n"), document_content_hash("# T\r\nx\r\n")
        )
        self.assertNotEqual(
            document_content_hash("# T\nx\n"), document_content_hash("# T\rx\r")
        )

    def test_changes_alter_hash(self):
        base = document_content_hash(doc())
        variants = {
            "body": doc(body="別の本文\n"),
            "heading": doc().replace("# 題", "# 別題"),
            "link text": doc(link_text="別の表示"),
            "link label": doc().replace("[参照][r]", "[参照][s]"),
            "dlid added": doc().replace("# 題", f"# 題 {ID_B}\n\n## 追加 {ID_A}\n# 題"),
        }
        for name, text in variants.items():
            with self.subTest(name=name):
                self.assertNotEqual(document_content_hash(text), base)

    def test_definition_line_is_removed(self):
        # 定義の行は、行末の改行ごと除く。ほかのバイトは変えない。
        body = f"# 題 {ID_A}\n\n本文\n\n[参照][r]\n\n"
        for text in (doc(), doc(record=H1)):
            with self.subTest(text=text):
                self.assertTrue(text.startswith(body))
                self.assertEqual(document_content_hash(text), sha(body))

    def test_record_rewrite_does_not_change_hash(self):
        self.assertEqual(
            document_content_hash(doc(record=H1)), document_content_hash(doc(record=H2))
        )

    def test_title_dlid_rewrite_does_not_change_hash(self):
        # 参照先の付け替えは、参照記述の違いとして別に検出する。内容ハッシュには現れない。
        self.assertEqual(
            document_content_hash(doc()),
            document_content_hash(doc().replace(ID_B, "DLID-pqrstvwxyz01")),
        )

    def test_first_title_does_not_change_hash(self):
        # title の無い定義と、title を書いた定義は、同じ値になる。
        untitled = doc().replace(f' "{ID_B}"', "")
        self.assertNotIn(ID_B, untitled)
        for text in (doc(), doc(record=H1)):
            with self.subTest(text=text):
                self.assertEqual(
                    document_content_hash(text), document_content_hash(untitled)
                )

    def test_link_destination_change_does_not_change_hash(self):
        # リンク先のパスの変更は、参照記述の違いとして別に検出する。
        self.assertEqual(
            document_content_hash(doc()), document_content_hash(doc(dest="c.md"))
        )
        self.assertEqual(
            document_content_hash(doc()), document_content_hash(doc(dest="b.md#h"))
        )

    def test_adding_or_removing_a_definition_does_not_change_hash(self):
        base = document_content_hash(doc())
        added = doc() + f'[s]: c.md "{H1} {ID_A}"\n'
        self.assertEqual(document_content_hash(added), base)
        removed = doc().replace(f'[r]: b.md "{ID_B}"\n', "")
        self.assertNotIn("[r]:", removed)
        self.assertEqual(document_content_hash(removed), base)

    def test_definition_that_is_not_a_formal_reference_is_removed(self):
        for line in (
            "[r]: b.md",
            '[r]: b.md "説明"',
            f'[r]: b.md "{H1}"',
            f'[r]: b.md "{ID_B} 後ろ"',
            "[r]: https://example.com/",
            '[r]: https://example.com/ "説明"',
            "[r]: <b c.md>",
        ):
            with self.subTest(line=line):
                self.assertEqual(
                    document_content_hash(f"前\n\n{line}\n"), sha("前\n\n")
                )

    def test_blank_lines_around_definitions_are_kept(self):
        text = f'前\n\n[r]: b.md "{ID_B}"\n\n後\n'
        self.assertEqual(document_content_hash(text), sha("前\n\n\n後\n"))

    def test_consecutive_definitions_are_removed(self):
        text = f'前\n\n[r]: b.md "{ID_B}"\n[s]: c.md\n[u]: https://example.com/\n'
        self.assertEqual(document_content_hash(text), sha("前\n\n"))

    def test_duplicate_label_definition_is_not_removed(self):
        # 2 つ目の定義はリンクの解決に使わず、解析結果に現れない（DES-008 §2 の規則 2）。
        text = "[r]: b.md\n[r]: c.md\n"
        self.assertEqual(document_content_hash(text), sha("[r]: c.md\n"))

    def test_inline_link_is_not_removed(self):
        text = f'[x](b.md "{H1} {ID_B}")\n'
        other = f'[x](b.md "{H2} {ID_B}")\n'
        self.assertEqual(document_content_hash(text), sha(text))
        self.assertNotEqual(document_content_hash(text), document_content_hash(other))
        self.assertNotEqual(
            document_content_hash("[x](b.md)\n"), document_content_hash("[x](c.md)\n")
        )

    def test_title_quote_styles(self):
        for opener, closer in (('"', '"'), ("'", "'"), ("(", ")")):
            with self.subTest(opener=opener):
                text = f"前\n\n[r]: b.md {opener}{H1} {ID_B}{closer}\n"
                self.assertEqual(document_content_hash(text), sha("前\n\n"))

    def test_title_on_the_next_line_is_removed(self):
        text = f'前\n\n[r]: b.md\n  "{H1} {ID_B}"\n後\n'
        self.assertEqual(document_content_hash(text), sha("前\n\n後\n"))

    def test_escaped_or_entity_title_is_removed(self):
        for title in (f'"a\\" {H1} {ID_B}"', f'"&#97;{"a" * 63} {ID_B}"'):
            with self.subTest(title=title):
                text = f"前\n\n[r]: b.md {title}\n"
                self.assertEqual(document_content_hash(text), sha("前\n\n"))

    def test_line_ending_of_the_definition_is_removed(self):
        text = f'前\r\n\r\n[r]: b.md "{ID_B}"\r\n後\r\n'
        self.assertEqual(document_content_hash(text), sha("前\r\n\r\n後\r\n"))

    def test_two_documents_referencing_each_other_do_not_chain(self):
        a1 = f'# A {ID_A}\n\n[b][r]\n\n[r]: b.md "{H1} {ID_B}"\n'
        a2 = f'# A {ID_A}\n\n[b][r]\n\n[r]: b.md "{H2} {ID_B}"\n'
        b1 = f'# B {ID_B}\n\n[a][r]\n\n[r]: a.md "{document_content_hash(a1)} {ID_A}"\n'
        b2 = f'# B {ID_B}\n\n[a][r]\n\n[r]: a.md "{document_content_hash(a2)} {ID_A}"\n'
        self.assertEqual(document_content_hash(a1), document_content_hash(a2))
        self.assertEqual(document_content_hash(b1), document_content_hash(b2))
        a3 = f'# A {ID_A}\n\n[b][r]\n\n[r]: b.md "{document_content_hash(b1)} {ID_B}"\n'
        self.assertEqual(document_content_hash(a3), document_content_hash(a1))


def sections_doc(first="一\n", second="二\n", prefix="前\n", record=H1):
    return (
        f"{prefix}# 見出し1 {ID_A}\n\n{first}\n"
        f'## 見出し2 {ID_B}\n\n{second}\n[r]: b.md "{record} {ID_B}"\n'
        "# 見出し3\n\n三\n"
    )


class SectionHashTest(unittest.TestCase):
    def test_range_bytes(self):
        text = sections_doc(record="c" * RECORD_LENGTH)
        document = read_document(text)
        heading = document.headings[1]
        raw = "".join(document.lines[heading.start_line : heading.section_end_line])
        definition = f'[r]: b.md "{"c" * RECORD_LENGTH} {ID_B}"\n'
        self.assertIn(definition, raw)
        self.assertEqual(
            section_content_hashes(text)[1], sha(raw.replace(definition, ""))
        )

    def test_definitions_at_the_end_do_not_alter_the_last_section(self):
        # 文書の末尾の定義は、最後のセクションの範囲に入る。足しても消しても、どのセクションも変わらない。
        base = f"# 一 {ID_A}\n\n本文\n\n## 二 {ID_B}\n\n最後\n"
        with_definitions = (
            base + f'\n[r]: b.md "{H1} {ID_B}"\n[u]: https://example.com/\n'
        )
        self.assertEqual(
            section_content_hashes(base + "\n"),
            section_content_hashes(with_definitions),
        )
        more = with_definitions + f'[s]: c.md#h "{H2} {ID_A}"\n'
        self.assertEqual(
            section_content_hashes(with_definitions), section_content_hashes(more)
        )
        self.assertEqual(
            document_content_hash(with_definitions), document_content_hash(more)
        )

    def test_outside_change_keeps_hash(self):
        base = section_content_hashes(sections_doc())
        changed = section_content_hashes(sections_doc(prefix="前の変更\n"))
        self.assertEqual(base[1], changed[1])
        self.assertEqual(base[2], changed[2])
        self.assertNotEqual(
            base[0], section_content_hashes(sections_doc(first="x\n"))[0]
        )

    def test_sibling_change_keeps_hash(self):
        base = section_content_hashes(sections_doc())
        changed = section_content_hashes(sections_doc().replace("三", "別"))
        self.assertEqual(base[:2], changed[:2])
        self.assertNotEqual(base[2], changed[2])

    def test_inside_change_alters_hash(self):
        base = section_content_hashes(sections_doc())
        changed = section_content_hashes(sections_doc(second="変更\n"))
        self.assertNotEqual(base[1], changed[1])
        self.assertNotEqual(base[0], changed[0])

    def test_record_rewrite_keeps_section_hash(self):
        a = section_content_hashes(sections_doc(record=H1))
        b = section_content_hashes(sections_doc(record=H2))
        self.assertEqual(a, b)

    def test_record_outside_range_does_not_alter_section(self):
        # 見出し1 の範囲には見出し2 の定義が入るが、見出し3 の範囲外の記録は見出し3 に影響しない
        a = section_content_hashes(sections_doc(record=H1))
        b = section_content_hashes(sections_doc(record="d" * RECORD_LENGTH))
        self.assertEqual(a[2], b[2])


#: 見出しの行以外にコメントの無い文書と、コメントを除く決まりを入れる前の計算で得た、文書・節ごとの値。
#: 値が変わると、利用者が記録したすべての[内容ハッシュ]が古くなる。計算を直しても、この値を書き直さない
VALUES_WITHOUT_COMMENTS = {
    "atx": (
        "前文\n\n# A\n\n本文\n\n## B ##\n\n子の本文\n\n# C\n",
        "e67527e5f8b088028de9804306caf6c53b4ca63b67ed4e5d829efc16dba895e7",
        [
            "4b7839a21f57d08c82a4cb701386e5156958de192665448e439af74d56a82a76",
            "e2d1e8c5fc154791d7fcc131db6f4d0feb2bbb81f6ee92a4743e41ac30e438ec",
            "75893e6adce701bd6c7f089a8f29c6692506f182e8b6c8129e5708576261fa8a",
        ],
    ),
    "setext": (
        "題\n===\n\n本文\n\n複数行の\n見出し\n---\n\n節の本文\n",
        "502554e7fe89c1c5f2083ae8ab7bdbae391d41f4bc92df8610d4d2170130b99d",
        [
            "502554e7fe89c1c5f2083ae8ab7bdbae391d41f4bc92df8610d4d2170130b99d",
            "81b912ae2d58854aeebaadc47eda0379563444269cce0cc5dbfe5e9298aa5fa5",
        ],
    ),
    "quote": (
        "# A\n\n> ## 引用の見出し\n>\n> 本文\n> 続き\n\n後\n",
        "dca79b4d5fcb429215544d6d55301f07ddffbfdaa32615e7a5bd3bce2262f2e2",
        [
            "dca79b4d5fcb429215544d6d55301f07ddffbfdaa32615e7a5bd3bce2262f2e2",
            "7e9735edad851dfb5b00dad8b9d0647323427b3bdd8822b9e9bbdedb12c8d0f3",
        ],
    ),
    "list": (
        "# A\n\n- ## 項目の見出し\n\n  本文\n- 項目\n\n1. 番号\n",
        "a0f991db13b19728c24ce7fd18acb863d6d9abdc9cdfb6ca40d045a571827e70",
        [
            "a0f991db13b19728c24ce7fd18acb863d6d9abdc9cdfb6ca40d045a571827e70",
            "7892d68885ff5c2a43a37055e925ae5c113a944c2fc87c092a1743ba9afd1212",
        ],
    ),
    "code": (
        "# A\n\n```html\n<!-- 例示 -->\n\n```\n\n    <!-- 字下げ -->\n\n`<!-- 文中 -->` の例\n",
        "61dc3a483c9139d98f0a7c5e1f33d3c58cc6c493ade2363de342495f0b8e6f6e",
        ["61dc3a483c9139d98f0a7c5e1f33d3c58cc6c493ade2363de342495f0b8e6f6e"],
    ),
    "html block": (
        "# A\n\n<div>\n本文\n</div>\n\n後\n",
        "c6fd24bb78550f52ad8eaa84ce3988a6fcfa50c66085499551ebc647237ff388",
        ["c6fd24bb78550f52ad8eaa84ce3988a6fcfa50c66085499551ebc647237ff388"],
    ),
    "definitions": (
        '# A\n\n[x][r]\n\n[r]: b.md "0123456789ab dl-0123ab"\n[s]:\n  c.md\n  "題"\n\n## B\n\n[u]: https://example.com/\n',
        "d1d29af5e7973aa27b4335263cabf57d10f3d4aabe22fdd364370a792d66bba8",
        [
            "d1d29af5e7973aa27b4335263cabf57d10f3d4aabe22fdd364370a792d66bba8",
            "fd198df26c3bacbedebd5eccecc843ebe4c0fc7ac1afb0ccb50c5ef9c0e47ca2",
        ],
    ),
    "frontmatter": (
        "---\ndoc_link_id: dl-0123ab\n---\n\n# A\n\n本文\n",
        "70ffb462e0b9049d1822880b9cfbc41c78b3ccd40bb440398ecd395b67083ddd",
        ["eaaedb444b98b1ccc95dbeb09e302ea266951248bdb639e4496a3c6653b3f7cf"],
    ),
    "crlf": (
        "# A\r\n\r\n本文\r\n\r\n## B\r\n\r\n[r]: b.md\r\n後\r\n",
        "fed38f1c87cc7786d1b1a7e0316918c9cee31e61e72d19cccaa0baea4c55af7a",
        [
            "fed38f1c87cc7786d1b1a7e0316918c9cee31e61e72d19cccaa0baea4c55af7a",
            "1f74ff1793acec375543963e61c7a7c3cd4d1cb77bf4469c0a20d5d98cffb280",
        ],
    ),
    "no final newline": (
        "# A\n\n本文\n\n## B\n\n最後",
        "5175e0c6ea8fdab511589091c3286c08292007df51bad5e0a66ca4a9add79258",
        [
            "5175e0c6ea8fdab511589091c3286c08292007df51bad5e0a66ca4a9add79258",
            "a17ba0e0ddf5faa1078a51c33c018925bbc9d915a8b4f6e5b76991502efc6927",
        ],
    ),
    "section id comments": (
        "# A<!-- dl-0123ab -->\n\n本文\n\n## B <!-- DLID-0123456789ab --> ##\n\n> C<!-- dl-abcdef -->\n> ===\n",
        "39b4ef77d118a42a71a8c91b527661ccbbc566490a9ad23fe85321e1c64d9d48",
        [
            "f7ee4c3c80f1f4b4af3c6b36023c84266c2eb6843d28a0895dc0c5fc2b0b0d1f",
            "e096774a5b9b8598190b4a035d048121f4072631cfcb98fccc223bd85c7963a0",
            "e41c885f4722a28d689d11bf24fbb2fb63bc4a9bea1f3009b7d73974a765dabe",
        ],
    ),
    "blank lines": (
        "\n\n# A\n\n\n\n本文  \n\n\n",
        "f568ad05496daa5acc5b8cd8f32148c8dc71f3518ea278e3db1d06cb008402ec",
        ["dddd070b9a7ac4c26d7b8ef14f31b21f08f16eced0609e272bd591221fdb182f"],
    ),
}


class ValuesWithoutCommentsTest(unittest.TestCase):
    def test_values_are_the_same_as_before_comments_were_removed(self):
        for name, (text, document, sections) in VALUES_WITHOUT_COMMENTS.items():
            with self.subTest(name=name):
                self.assertEqual(document_content_hash(text), document)
                self.assertEqual(section_content_hashes(text), sections)


class CommentTest(unittest.TestCase):
    def assert_hashed_as(self, text, remaining):
        self.assertEqual(document_content_hash(text), sha(remaining))

    def test_a_comment_in_a_line_is_removed_and_the_rest_is_kept(self):
        for text, remaining in (
            ("文 <!-- a --> 続き\n\n後\n", "文  続き\n\n後\n"),
            ("文 <!-- a -->\n\n後\n", "文 \n\n後\n"),
            ("<!-- a --> b <!-- c -->\n\n後\n", " b \n\n後\n"),
            ("![x <!-- a --> y](z.png)\n", "![x  y](z.png)\n"),
            ("- <!-- a -->\n\n後\n", "- \n\n後\n"),
        ):
            with self.subTest(text=text):
                self.assert_hashed_as(text, remaining)

    def test_a_line_of_only_comments_is_removed_with_the_following_blank_lines(self):
        for text, remaining in (
            ("前\n\n<!-- a -->\n\n \t\n後\n", "前\n\n後\n"),
            ("前\n\n<!-- a --> <!-- b -->\n後\n", "前\n\n後\n"),
            ("前\n\n<!-- a\n\nb -->\n\n後\n", "前\n\n後\n"),
            ("前\r\n\r\n<!-- a -->\r\n\r\n後\r\n", "前\r\n\r\n後\r\n"),
            ("> 前\n>\n> <!-- a -->\n>\n> 後\n", "> 前\n>\n> 後\n"),
            ("> <!-- a\n> b -->\n>\n> 後\n", "> 後\n"),
            ("<div>\n<!-- a -->\n</div>\n", "<div>\n</div>\n"),
        ):
            with self.subTest(text=text):
                self.assert_hashed_as(text, remaining)

    def test_a_multiline_comment_after_text_keeps_the_end_of_the_line(self):
        # コメントの文字列を消した文書（`文 ` の行が残る）と、同じ値になる
        self.assert_hashed_as("文 <!-- a\nb -->\n\n後\n", "文 \n\n後\n")
        self.assert_hashed_as("文 <!-- a\nb --> 続き\n", "文  続き\n")
        self.assert_hashed_as(
            "<div>\n<!-- a\nb --> <!-- c\nd -->\n\n後\n", "<div>\n後\n"
        )

    def test_an_unclosed_comment_is_removed_to_the_end_of_the_html_block(self):
        self.assert_hashed_as("前\n\n<!-- a\n\nb\n", "前\n\n")
        self.assert_hashed_as("<div><!-- a\nb\n\n後\n", "<div>\n\n後\n")

    def test_the_last_line_without_a_line_end(self):
        self.assert_hashed_as("# A\n<!-- a -->", "# A")
        self.assert_hashed_as("# A\r\n<!-- a -->", "# A")
        self.assert_hashed_as("# A\n<!-- a -->\n", "# A\n")
        self.assert_hashed_as("# A\n\n文 <!-- a -->", "# A\n\n文 ")
        self.assert_hashed_as("<!-- a -->", "")
        self.assertEqual(section_content_hashes("# A\n<!-- a -->"), [sha("# A")])

    def test_a_comment_in_a_heading_changes_the_hash(self):
        for text in ("# A <!-- a -->\n", "A <!-- a -->\n===\n", "> # A<!-- a -->\n"):
            with self.subTest(text=text):
                self.assert_hashed_as(text, text)

    def test_a_comment_in_code_changes_the_hash(self):
        for text in (
            "```\n<!-- a -->\n\n```\n",
            "    <!-- a -->\n\n後\n",
            "`<!-- a -->`\n\n後\n",
        ):
            with self.subTest(text=text):
                self.assert_hashed_as(text, text)

    def test_definitions_and_comments_are_both_removed(self):
        self.assert_hashed_as("# A\n\n<!-- a -->\n\n[r]: b.md\n\n後\n", "# A\n\n\n後\n")

    def test_removing_only_the_given_comment_lines(self):
        source = ["# A\n", "<!-- a -->\n", "\n", "<!-- b -->\n", "\n", "<!-- c -->"]
        for ranges, remaining in (
            ([], source),
            ([(1, 2)], ["# A\n", "", "", "<!-- b -->\n", "\n", "<!-- c -->"]),
            ([(5, 6)], ["# A\n", "<!-- a -->\n", "\n", "<!-- b -->\n", "", ""]),
            ([(5, 6), (1, 2)], ["# A\n", "", "", "<!-- b -->\n", "", ""]),
            ([(1, 2), (3, 4), (5, 6)], ["# A", "", "", "", "", ""]),
        ):
            with self.subTest(ranges=ranges):
                lines = list(source)
                remove_comment_lines(lines, source, ranges)
                self.assertEqual(lines, remaining)


class RandomDocumentsTest(unittest.TestCase):
    """コメントを加える・変える・消すとき、文書とすべての節の値が変わらない（REQ-009「通常の参照との区別」）。"""

    def hashes(self, text):
        return document_content_hash(text), section_content_hashes(text)

    def test_a_comment_line_after_a_heading_does_not_change_the_hashes(self):
        compared = 0
        for text in random_documents(1200):
            original = self.hashes(text)
            for index in range(len(original[1])):
                added = insert_after_heading(text, index, "<!-- 加えた行 -->")
                changed = insert_after_heading(text, index, "<!-- a --> <!-- b -->")
                with self.subTest(text=text, index=index):
                    self.assertIn("加えた行", added)
                    self.assertEqual(self.hashes(added), original)
                    self.assertEqual(self.hashes(changed), original)
                compared += 1
        self.assertGreater(compared, 1000)

    def test_rewriting_the_existing_comments_does_not_change_the_hashes(self):
        compared = 0
        for text in random_documents(1500, seed=2):
            document = read_document(text)
            lines = list(document.lines)
            for comment in document.comments:
                if comment.in_heading:
                    continue
                for line in range(comment.start_line, comment.end_line + 1):
                    start = comment.start_column if line == comment.start_line else 0
                    end = comment.end_column if line == comment.end_line else None
                    lines[line] = (
                        lines[line][:start]
                        + lines[line][start:end].replace("memo", "note")
                        + (lines[line][end:] if end is not None else "")
                    )
            rewritten = "".join(lines)
            if rewritten == text:
                continue
            with self.subTest(text=text):
                self.assertEqual(self.hashes(rewritten), self.hashes(text))
            compared += 1
        self.assertGreater(compared, 500)


if __name__ == "__main__":
    unittest.main()
