"""セクション ID を新形式へ移す移行ステップ `dlid-comments`（0.2.12 で導入）。要件 REQ-007、設計 DES-012。

入口の script（SKILL `migrate`）が、`trial()` と `apply()` を呼ぶ。このモジュールに入口は無い。
対象は、呼び出し元が示した対象指定（`TargetSpec`）の文書だけである。外部の設定ファイルは読まない。
`trial()` は何も書かず、移行の内容と試行トークンを返す。`apply()` は、同じ対象で求め直したトークンが
渡されたトークンと一致するときだけ書く。適用後は、通常の DLID・リンク検査と索引更新を行う。
"""

import json
import re
from collections import Counter
from dataclasses import asdict, dataclass, replace
from difflib import unified_diff
from functools import cached_property
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, unquote

from markdown_it.common.utils import unescapeAll
from markdown_it.rules_block import reference as reference_rule
from markdown_it.rules_inline import link as link_rule

import content_hash
import dlid_writer
import document_replace
import markdown_reader as md
import reference_check
import state_store
from link_anchor import resolve_link
from references import extract_from_document
from target_spec import TargetSpec, expand, is_markdown


@dataclass(frozen=True)
class Issue:
    path: str
    line: int | None
    reason: str
    detail: str


@dataclass(frozen=True)
class Span:
    line: int
    start: int
    end: int


@dataclass(frozen=True)
class Site:
    """パーサーで認められた宛先と、確定できた場合だけの原文位置。"""

    kind: str
    line: int
    href: str
    title: str
    label: str | None = None
    fragment_span: Span | None = None
    record_span: Span | None = None

    @property
    def signature(self):
        return self.kind, self.line, self.href, self.title, self.label


def _literal_fragment(parser, raw: str, href: str) -> int | None:
    """原文の # が解析後の宛先の区切りと確認できる場合だけ編集する。"""
    path, sep, _fragment = href.partition("#")
    if not sep:
        return None
    for match in re.finditer("#", raw):
        index = match.start()
        if (
            parser.normalizeLink(unescapeAll(raw[:index])) == path
            and parser.normalizeLink(unescapeAll(raw[index:])) == href[len(path) :]
        ):
            return index + 1
    return None


def _fragment_offsets(parser, source, start, end, href):
    if source[start : start + 1] == "<" and source[end - 1 : end] == ">":
        start, end = start + 1, end - 1
    offset = _literal_fragment(parser, source[start:end], href)
    return (start + offset, end) if offset is not None else None


def _record_offsets(source, start, end, definition):
    record = content_hash.read_recorded_hash(definition)
    if record is None:
        return None
    raw = source[start + 1 : end - 1]
    if unescapeAll(raw) != definition.title:
        return None
    match = re.search(rf"(?<!\S){record}(?=\s+{re.escape(definition.dlid)}\s*\Z)", raw)
    return (start + 1 + match.start(), start + 1 + match.end()) if match else None


def _line_span(lines, source, first_line, start, end):
    """インラインの解析元を、該当行の連続した一意な文字列に対応づける。"""
    if "\n" in source[start:end]:
        return None
    line = first_line + source.count("\n", 0, start)
    if line >= len(lines):
        return None
    line_start = source.rfind("\n", 0, start) + 1
    line_end = source.find("\n", end)
    row = source[line_start : None if line_end < 0 else line_end]
    raw_line = lines[line].rstrip("\r\n")
    column = raw_line.find(row)
    if not row or column < 0 or raw_line.find(row, column + 1) >= 0:
        return None
    return Span(line, column + start - line_start, column + end - line_start)


def _inline_locations(state, silent):
    """既存の inline 規則が採用したリンクにだけ、宛先の範囲を添える。"""
    start, count = state.pos, len(state.tokens)
    matched = link_rule(state, silent)
    if not matched or silent:
        return matched
    token = next(token for token in state.tokens[count:] if token.type == "link_open")
    if "label" in token.meta:
        return matched
    finish = state.pos
    label_end = state.md.helpers.parseLinkLabel(state, start, True)
    state.pos = finish
    begin = label_end + 2
    href = token.attrGet("href")
    token.meta["source_link"] = (start, None)
    if label_end < 0 or state.src[label_end + 1 : begin] != "(":
        return matched
    while begin < finish and state.src[begin] in " \t\n":
        begin += 1
    dest = state.md.helpers.parseLinkDestination(state.src, begin, finish)
    if dest.ok and state.md.normalizeLink(dest.str) == href:
        token.meta["source_link"] = (
            start,
            _fragment_offsets(state.md, state.src, begin, dest.pos, href),
        )
    return matched


def _reference_locations(state, start_line, end_line, silent):
    """既存の reference 規則が採用した定義から、補助パーサーの入力範囲を得る。"""
    if silent:
        return reference_rule(state, start_line, end_line, silent)
    helpers = state.md.helpers
    destination, titles = [], []

    def capture_destination(source, pos, maximum):
        result = helpers.parseLinkDestination(source, pos, maximum)
        if result.ok:
            destination.append((source, pos, result.pos, result.str))
        return result

    def capture_title(source, pos, maximum, previous=None):
        result = helpers.parseLinkTitle(source, pos, maximum, previous)
        titles.append((source, pos, result.pos, result.str, result.ok))
        return result

    state.md.helpers = SimpleNamespace(
        **(
            vars(helpers)
            | {
                "parseLinkDestination": capture_destination,
                "parseLinkTitle": capture_title,
            }
        )
    )
    try:
        matched = reference_rule(state, start_line, end_line, silent)
    finally:
        state.md.helpers = helpers
    if not matched:
        return False
    token = state.tokens[-1]
    if len(destination) == 1:
        source, start, end, value = destination[0]
        if state.md.normalizeLink(value) == token.meta["url"]:
            offsets = _fragment_offsets(state.md, source, start, end, token.meta["url"])
            if offsets is not None:
                token.meta["fragment_source"] = (source, *offsets)
    if titles and titles[-1][4] and token.meta["title"] == titles[-1][3]:
        token.meta["title_source"] = (titles[-1][0], titles[0][1], titles[-1][2])
    return True


class _ExplicitAnchors(reference_check._AnchorCollector):
    """既存の明示アンカー認識を使い、別要素の同名アンカーを数える。"""

    def __init__(self):
        super().__init__()
        self.counts = Counter()

    def handle_starttag(self, tag, attrs):
        self.anchors.clear()
        super().handle_starttag(tag, attrs)
        self.counts.update(self.anchors)


@dataclass(frozen=True)
class Source:
    text: str

    @cached_property
    def doc(self):
        return md.read_document(self.text)

    @cached_property
    def syntax(self):
        parser = md._markdown_parser()
        parser.options.update(store_labels=True, inline_definitions=True)
        parser.inline.ruler.at("link", _inline_locations)
        parser.block.ruler.at("reference", _reference_locations)
        offset = self.doc.frontmatter.body_start_line
        return parser.parse("".join(self.doc.lines[offset:]))

    @cached_property
    def anchors(self):
        anchors = _ExplicitAnchors()
        for token in self.syntax:
            if token.type == "html_block":
                anchors.feed(token.content)
            for child in token.children or ():
                if child.type == "html_inline":
                    anchors.feed(child.content)
        anchors.close()
        return anchors.counts

    @cached_property
    def sites(self):
        offset = self.doc.frontmatter.body_start_line
        definitions = {d.label: d for d in self.doc.references}
        sites = []
        for token in self.syntax:
            if token.type == "definition":
                label, href, title = (token.meta[key] for key in ("id", "url", "title"))
                line = token.map[0] + offset
                definition = definitions.get(label)
                active = definition is not None and definition.start_line == line
                fragment = token.meta.get("fragment_source")
                title_source = token.meta.get("title_source")
                record = (
                    _record_offsets(*title_source, definition)
                    if title_source and active
                    else None
                )
                sites.append(
                    Site(
                        "definition" if active else "shadowed_definition",
                        line,
                        href,
                        title,
                        label,
                        _line_span(self.doc.lines, fragment[0], line, *fragment[1:])
                        if fragment
                        else None,
                        _line_span(self.doc.lines, title_source[0], line, *record)
                        if record
                        else None,
                    )
                )
            elif token.type == "inline":
                first = token.map[0] + offset
                for child in token.children or ():
                    if "source_link" not in child.meta:
                        continue
                    start, offsets = child.meta["source_link"]
                    line = first + token.content.count("\n", 0, start)
                    sites.append(
                        Site(
                            "inline",
                            line,
                            child.attrGet("href"),
                            child.attrGet("title") or "",
                            fragment_span=_line_span(
                                self.doc.lines, token.content, first, *offsets
                            )
                            if offsets
                            else None,
                        )
                    )
        return tuple(sites)

    @cached_property
    def hashes(self):
        return (
            content_hash.document_content_hash(self.text),
            content_hash.section_content_hashes(self.text),
        )

    def hash_at(self, section):
        return self.hashes[0] if section is None else self.hashes[1][section]

    def fragment_targets(self, fragment):
        return ["explicit"] * self.anchors[fragment] + [
            index
            for index, heading in enumerate(self.doc.headings)
            if fragment == heading.anchor
        ]

    @cached_property
    def formal(self):
        return {
            reference.label: reference for reference in extract_from_document(self.doc)
        }


def _heading_keys(source):
    return [
        (h.level, h.start_line, h.end_line, h.section_end_line, h.section_id)
        for h in source.doc.headings
    ]


def _migrate_headings(path, source, issues):
    lines = list(source.doc.lines)
    markups = [t.markup for t in source.syntax if t.type == "heading_open"]
    expected = list(source.doc.headings)
    if len(markups) != len(expected):
        issues.append(
            Issue(path, None, "heading_verification", "見出しの構文を対応づけられない")
        )
        return source, 0
    count = 0
    for index, (heading, markup) in enumerate(zip(expected, markups)):
        plain = heading.id_markup == heading.section_id
        if not heading.section_id or not (plain or heading.id_is_separated):
            continue
        if (
            plain
            and not markup.startswith("#")
            and heading.text.rsplit("\n", 1)[-1].strip() == heading.section_id
        ):
            issues.append(
                Issue(
                    path,
                    heading.end_line - 1,
                    "heading_position",
                    "Setext 見出しの最終行が ID だけで、コメント化すると HTML ブロックになる",
                )
            )
            continue
        try:
            line, changed = dlid_writer.edit_heading_line(
                lines, heading, markup, heading.section_id
            )
        except dlid_writer._Refused as error:
            issues.append(
                Issue(path, heading.start_line + 1, "heading_position", str(error))
            )
            continue
        lines[line] = changed
        comment = md.heading_id_comment(heading.section_id)
        before_id = heading.text[: -len(heading.id_markup)]
        if before_id.strip():
            before_id = before_id.rstrip(" \t")
        expected[index] = replace(heading, id_markup=comment, text=before_id + comment)
        count += 1
    if not count:
        return source, 0
    after = Source("".join(lines))
    if (
        _heading_keys(source) != _heading_keys(after)
        or [(h.text, h.id_markup) for h in after.doc.headings]
        != [(h.text, h.id_markup) for h in expected]
        or source.doc.frontmatter != after.doc.frontmatter
        or source.doc.links != after.doc.links
        or source.doc.references != after.doc.references
        or source.anchors != after.anchors
    ):
        issues.append(
            Issue(
                path, None, "heading_verification", "見出しの変換を再解析で確認できない"
            )
        )
        return source, 0
    return after, count


def _fragment_change(fragment, before, after):
    """（変更後のアンカー、手動確認の理由）を返す。"""
    if not fragment:
        return fragment, None
    hits = before.fragment_targets(fragment)
    if not hits:
        # 直前に空白のあるコメント形式は、GitHub のアンカーの末尾に `-` が付く。元の形で書かれたリンクは、
        # 空白を除く移行の後に同じ見出しへ解決するので、同じ見出しを一意に指すときだけ書き換えずに残す。
        hits = [
            index
            for index, heading in enumerate(before.doc.headings)
            if heading.id_is_separated and heading.anchor_before_id == fragment
        ]
    if not hits:
        return fragment, "fragment_unresolved"
    if len(hits) != 1:
        return fragment, "fragment_collision_before"
    hit = hits[0]
    new = fragment if hit == "explicit" else after.doc.headings[hit].anchor
    if not new or after.fragment_targets(new) != [hit]:
        return fragment, "fragment_collision_after"
    return new, None


def _formal_section(target, reference):
    if target.doc.frontmatter.doc_link_id == reference.dlid:
        return None
    return next(
        index
        for index, heading in enumerate(target.doc.headings)
        if heading.section_id == reference.dlid
    )


class _SnapshotScanner:
    """既存の正式な参照検査に、移行中の同じスナップショットを渡す。"""

    def __init__(self, root, sources):
        self.root = str(root)
        self.sources = sources
        self.directories = {}

    def scan(self, directory):
        if directory in self.directories:
            return self.directories[directory]
        prefix = "" if directory == "." else directory + "/"
        scanned = reference_check.ScannedDirectory(
            directory,
            {
                path: reference_check.ScannedDocument(
                    path,
                    source.doc.frontmatter.doc_link_id,
                    source.doc.headings,
                    frozenset(source.anchors),
                )
                for path, source in self.sources.items()
                if path.startswith(prefix)
            },
        )
        self.directories[directory] = scanned
        return scanned


def _formal_match(scanner, source_path, reference, target_path):
    result = reference_check.check_reference(
        scanner.root, source_path, reference, scanner=scanner
    )
    return (
        result.status == reference_check.STATUS_MATCH
        and result.resolved_path == target_path
        and not result.unreadable_files
    )


def _original_formal_targets(originals, scanner, disk_scanner):
    """移行前に正式な参照のパス・DLID・フラグメントを確定する。"""
    verified = set()
    for path, source in originals.items():
        for label, reference in source.formal.items():
            target = resolve_link(path, reference.path) if reference.path else path
            if target not in originals:
                continue
            if _formal_match(scanner, path, reference, target) and (
                disk_scanner is None
                or _formal_match(disk_scanner, path, reference, target)
            ):
                verified.add((path, label))
    return verified


def _apply_spans(source, edits):
    lines = list(source.doc.lines)
    for span, value in sorted(
        edits, key=lambda edit: (edit[0].line, edit[0].start), reverse=True
    ):
        line = lines[span.line]
        lines[span.line] = line[: span.start] + value + line[span.end :]
    return Source("".join(lines))


def _verified_edits(source, edits, expected):
    after = _apply_spans(source, edits)
    if (
        [site.signature for site in after.sites] != expected
        or _heading_keys(after) != _heading_keys(source)
        or [h.anchor for h in after.doc.headings]
        != [h.anchor for h in source.doc.headings]
        or after.anchors != source.anchors
        or after.doc.frontmatter != source.doc.frontmatter
    ):
        return None
    return after


def _rewrite_fragment(raw, old, new):
    """新旧アンカーで共通する先頭部分は原文の表記をそのまま残す。"""
    for end in range(len(raw), -1, -1):
        prefix = raw[:end]
        try:
            decoded = unquote(unescapeAll(prefix), errors="strict")
        except UnicodeDecodeError:
            continue
        if old.startswith(decoded) and new.startswith(decoded):
            candidate = prefix + quote(new[len(decoded) :], safe="-._~")
            if unquote(unescapeAll(candidate)) == new:
                return candidate
    return quote(new, safe="-._~")


def _plan_links(path, source, originals, migrated, formal_targets, issues):
    edits, expected = [], [s.signature for s in source.sites]
    counts = Counter()
    parser = md._markdown_parser()
    for index, site in enumerate(source.sites):
        if md.has_scheme(site.href) or site.href.startswith("//"):
            continue
        link_path, fragment = md.split_destination(site.href)
        if not fragment:
            continue
        if link_path and not is_markdown(link_path):
            continue
        target = resolve_link(path, link_path) if link_path else path
        if target not in originals:
            issues.append(
                Issue(path, site.line + 1, "target_not_selected_or_missing", site.href)
            )
            continue
        new, reason = _fragment_change(fragment, originals[target], migrated[target])
        if reason:
            issues.append(Issue(path, site.line + 1, reason, site.href))
        elif new != fragment:
            if site.kind == "shadowed_definition":
                issues.append(
                    Issue(path, site.line + 1, "shadowed_definition", site.href)
                )
            elif (
                site.kind == "definition"
                and site.label in originals[path].formal
                and (path, site.label) not in formal_targets
            ):
                # title の DLID と宛先が元々食い違う正式な参照は、ハッシュの段で報告する。
                continue
            elif site.fragment_span is None:
                issues.append(
                    Issue(path, site.line + 1, "fragment_position", site.href)
                )
            else:
                span = site.fragment_span
                raw = source.doc.lines[span.line][span.start : span.end]
                replacement = _rewrite_fragment(raw, fragment, new)
                edits.append((span, replacement))
                new_href = site.href.partition("#")[0] + parser.normalizeLink(
                    "#" + unescapeAll(replacement)
                )
                expected[index] = replace(site, href=new_href).signature
                counts[site.kind] += 1
    if not edits:
        return source, counts
    after = _verified_edits(source, edits, expected)
    if after is None:
        issues.extend(
            Issue(
                path,
                span.line + 1,
                "fragment_verification",
                "編集後の Markdown が想定と異なる",
            )
            for span, _ in edits
        )
        return source, Counter()
    return after, counts


def _plan_hashes(
    path, source, originals, migrated, formal_targets, after_scanner, issues
):
    edits, expected, checks = [], [s.signature for s in source.sites], []
    for index, site in enumerate(source.sites):
        if site.kind != "definition" or site.label not in originals[path].formal:
            continue
        original = originals[path].formal[site.label]
        current = source.formal[site.label]
        target = resolve_link(path, original.path) if original.path else path
        if target not in originals:
            if not original.fragment:
                issues.append(
                    Issue(
                        path, site.line + 1, "target_not_selected_or_missing", site.href
                    )
                )
            continue
        if (path, site.label) not in formal_targets:
            issues.append(
                Issue(path, site.line + 1, "formal_target_unresolved", site.href)
            )
            continue
        section = _formal_section(originals[target], original)
        new_hash = migrated[target].hash_at(section)
        if new_hash == originals[target].hash_at(section):
            continue
        if not content_hash.record_matches(
            original.recorded_hash, originals[target].hash_at(section)
        ):
            reason = (
                "record_missing" if original.recorded_hash is None else "record_stale"
            )
            issues.append(Issue(path, site.line + 1, reason, site.href))
            continue
        old_hits = (
            originals[target].fragment_targets(original.fragment)
            if original.fragment
            else []
        )
        new_hits = (
            migrated[target].fragment_targets(current.fragment)
            if current.fragment
            else []
        )
        if (
            old_hits != new_hits
            or len(old_hits) > 1
            or not _formal_match(after_scanner, path, current, target)
        ):
            issues.append(
                Issue(path, site.line + 1, "formal_target_changed", site.href)
            )
            continue
        if site.record_span is None:
            issues.append(Issue(path, site.line + 1, "record_position", site.href))
            continue
        new_record = content_hash.title_value(new_hash)
        # 解析結果の最後から 2 語目だけを置き換え、title の残りも再解析で確認する。
        match = list(re.finditer(r"\S+", site.title))[-2]
        new_title = site.title[: match.start()] + new_record + site.title[match.end() :]
        expected[index] = replace(site, title=new_title).signature
        edits.append((site.record_span, new_record))
        checks.append((site.label, target, new_hash))
    if not edits:
        return source, 0
    after = _verified_edits(source, edits, expected)
    if (
        after is not None
        and after.hashes == source.hashes
        and all(
            _formal_match(after_scanner, path, after.formal[label], target)
            and content_hash.record_matches(after.formal[label].recorded_hash, new_hash)
            for label, target, new_hash in checks
        )
    ):
        return after, len(edits)
    issues.extend(
        Issue(
            path,
            span.line + 1,
            "record_verification",
            "title 更新後の参照先またはハッシュを確認できない",
        )
        for span, _ in edits
    )
    return source, 0


@dataclass
class Plan:
    outputs: dict[str, str]
    statistics: dict[str, int]
    issues: list[Issue]


def plan_migration(texts, root, *, disk_scanner=None):
    originals = {path: Source(text) for path, text in sorted(texts.items())}
    issues = []
    headings, links, outputs = {}, {}, {}
    statistics = {
        "headings": 0,
        "definition_fragments": 0,
        "inline_fragments": 0,
        "title_hashes": 0,
    }
    protected = set()
    formal_targets = _original_formal_targets(
        originals, _SnapshotScanner(root, originals), disk_scanner
    )
    for path, source in originals.items():
        if source.text.startswith("\ufeff") or md.has_unclosed_frontmatter(
            source.doc.lines
        ):
            issues.append(
                Issue(
                    path,
                    1,
                    "frontmatter_unrecognized",
                    "BOM または閉じていない frontmatter",
                )
            )
            protected.add(path)
            headings[path] = source
        else:
            headings[path], count = _migrate_headings(path, source, issues)
            statistics["headings"] += count
    for path, source in headings.items():
        if path in protected:
            links[path] = source
        else:
            links[path], counts = _plan_links(
                path, source, originals, headings, formal_targets, issues
            )
            statistics["definition_fragments"] += counts["definition"]
            statistics["inline_fragments"] += counts["inline"]
    after_scanner = _SnapshotScanner(root, links)
    for path, source in links.items():
        if path not in protected:
            source, count = _plan_hashes(
                path, source, originals, links, formal_targets, after_scanner, issues
            )
            statistics["title_hashes"] += count
        outputs[path] = source.text
    return Plan(outputs, statistics, issues)


def _snapshot(root, spec):
    expansion = expand(spec, root)
    files, problems = (
        {},
        [Issue(x.path, None, x.reason, "対象指定") for x in expansion.problems],
    )
    real_root = root.resolve()
    for path in expansion.files:
        location = root / path
        try:
            if not location.resolve(strict=True).is_relative_to(real_root):
                problems.append(
                    Issue(path, None, "outside_root", "リンクの実体がルート外")
                )
                continue
            files[path] = location.read_bytes().decode("utf-8")
        except (OSError, UnicodeError) as error:
            problems.append(Issue(path, None, "unreadable", str(error)))
    return files, problems, expansion.warnings


def _fingerprint(root, spec, originals, plan, problems):
    payload = [
        str(root),
        spec.to_dict(),
        [
            (path, content_hash.hash_bytes(text.encode("utf-8")))
            for path, text in originals.items()
        ],
        [
            (path, content_hash.hash_bytes(text.encode("utf-8")))
            for path, text in plan.outputs.items()
        ],
        [asdict(issue) for issue in (*problems, *plan.issues)],
    ]
    return content_hash.hash_bytes(json.dumps(payload, sort_keys=True).encode("utf-8"))


def _apply(root, spec, originals, outputs):
    """文書を置き換える。途中で失敗したら、書いた文書を元へ戻す。書き込み権限は確かめず、読み取り専用の文書も書き換える。"""
    current, problems, _warnings = _snapshot(root, spec)
    if problems or current != originals:
        raise ValueError("適用の直前に対象または文書の内容が変わった。何も書き込まない")
    changed = []
    real_root = root.resolve()
    temp = {
        "temp_dir": root.joinpath(*state_store.TEMP_ROOT, "migrate"),
        "temp_prefix": "migrate_",
    }
    try:
        for path, output in outputs.items():
            if output == originals[path]:
                continue
            target = (root / path).resolve(strict=True)
            if not target.is_relative_to(real_root):
                raise ValueError(f"{path}: 試行後に文書が変更された")
            try:
                document_replace.replace_if_unchanged(
                    target,
                    output.encode("utf-8"),
                    originals[path].encode("utf-8"),
                    **temp,
                )
            except document_replace.DocumentChanged as error:
                raise ValueError(f"{path}: 試行後に文書が変更された") from error
            changed.append((path, target))
            if target.read_bytes() != output.encode("utf-8"):
                raise ValueError(f"{path}: 適用結果が試行の内容と一致しない")
    except (OSError, ValueError) as failure:
        remained = []
        for path, target in reversed(changed):
            result = document_replace.revert_document(
                target,
                originals[path].encode("utf-8"),
                outputs[path].encode("utf-8"),
                **temp,
            )
            if result.status != document_replace.REVERTED:
                remained.append(path)
        suffix = (
            f"。書き戻せなかったため要確認: {', '.join(remained)}" if remained else ""
        )
        raise ValueError(f"適用を中断: {failure}{suffix}") from failure


def _diff(path, original, output):
    lines = unified_diff(
        md.split_lines(original),
        md.split_lines(output),
        fromfile=f"a/{path}",
        tofile=f"b/{path}",
    )
    return "".join(
        line
        if line.endswith(("\n", "\r"))
        else line + "\n\\ No newline at end of file\n"
        for line in lines
    )


@dataclass(frozen=True)
class Trial:
    """試行の結果。何も書いていない。"""

    root: Path
    spec: TargetSpec
    originals: dict[str, str]
    problems: list[Issue]
    warnings: list[str]
    plan: Plan
    token: str

    @property
    def changed(self):
        return [p for p, text in self.originals.items() if text != self.plan.outputs[p]]

    @property
    def issues(self):
        return sorted(
            [*self.problems, *self.plan.issues],
            key=lambda issue: (issue.path, issue.line or 0, issue.reason, issue.detail),
        )

    def summary(self):
        issues = self.issues
        return {
            "trial_token": self.token,
            "statistics": {
                **self.plan.statistics,
                "documents": len(self.originals),
                "changed_documents": len(self.changed),
                "unresolved": len(issues),
                "unresolved_by_reason": dict(Counter(x.reason for x in issues)),
            },
            "warnings": self.warnings,
        }

    def detail(self):
        return {
            "unresolved": [asdict(issue) for issue in self.issues],
            "diff": {
                path: _diff(path, self.originals[path], self.plan.outputs[path])
                for path in self.changed
            },
        }


def trial(root: Path, spec: TargetSpec) -> Trial:
    """対象の文書を読み、移行の内容と試行トークンを求める。何も書かない。"""
    originals, problems, warnings = _snapshot(root, spec)
    plan = plan_migration(
        originals, root, disk_scanner=reference_check.DirectoryScanner(root, originals)
    )
    return Trial(
        root,
        spec,
        originals,
        problems,
        warnings,
        plan,
        _fingerprint(root, spec, originals, plan, problems),
    )


def apply(root: Path, spec: TargetSpec, token: str) -> Trial:
    """求め直した試行トークンが `token` と一致するときだけ書く。一致しない・対象を読めないときは何も書かない。"""
    current = trial(root, spec)
    if current.token != token or current.problems:
        raise ValueError(
            "試行のトークン不一致、または対象の読み取りに失敗した。何も書き込まない"
        )
    _apply(root, spec, current.originals, current.plan.outputs)
    return current


NAME = "dlid-comments"
SINCE = "0.2.12"
REQUIRED = False
NEEDS_TARGET = True
SUMMARY = "旧形式のセクション ID を、見出しの末尾のコメント形式に移す（対象の文書を書き換える）"


def run(root: Path, write: bool, options) -> tuple[dict, dict | None]:
    """入口から呼ぶ。（ステップの結果, 明細）を返す。`options.spec` と、適用では `options.token` が要る。"""
    if options.spec is None:
        raise ValueError(f"{NAME}: 対象指定（--key と --paths・--dirs など）が要る")
    if write:
        if not options.token:
            raise ValueError(f"{NAME}: 適用には、試行が返した --trial-token が要る")
        current = apply(root, options.spec, options.token)
    else:
        current = trial(root, options.spec)
    status = "not_needed" if not current.changed else ("applied" if write else "needed")
    return {"status": status, **current.summary()}, current.detail()
