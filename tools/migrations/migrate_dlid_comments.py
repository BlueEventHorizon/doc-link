# /// script
# requires-python = ">=3.15"
# dependencies = ["markdown-it-py", "PyYAML"]
#
# [tool.uv]
# exclude-newer = "3 days"
# ///
"""REQ-007 / DES-012 の一度限りの移行。プラグインには配布しない。

対話実行: uv run --locked tools/migrations/migrate_dlid_comments.py PROJECT
PROJECT の .doc_structure.yaml を読み、試行の確認後に適用する。
適用後は通常の DLID・リンク検査と索引更新を行う。
"""

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass, replace
from difflib import unified_diff
from functools import cached_property
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from urllib.parse import quote, unquote

from markdown_it.common.utils import unescapeAll
from markdown_it.rules_block import reference as reference_rule
from markdown_it.rules_inline import link as link_rule

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "plugins" / "doc-link" / "scripts"))

import content_hash
import dlid_writer
import markdown_reader as md
import reference_check
from link_anchor import resolve_link
from references import extract_from_document
from target_spec import (
    PROBLEM_MISSING,
    PROBLEM_NO_MATCH,
    TargetSpec,
    TargetSpecError,
    expand,
    is_markdown,
    normalize_path,
    normalize_pattern,
)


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


def plan_migration(texts, root=ROOT, *, disk_scanner=None):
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


def _rule_parts(rule):
    """除外の指定を、ディレクトリ名の並びにする。末尾の `/` の有無は問わない。"""
    return PurePosixPath(rule).parts


def _has_run(parts, run):
    """`run` が、`parts` の中に、ディレクトリ名の単位でそのまま連なっているか。"""
    return any(parts[i : i + len(run)] == run for i in range(len(parts) - len(run) + 1))


@dataclass(frozen=True)
class ConfiguredCategory:
    target: TargetSpec
    target_glob: str
    exclude: tuple[str, ...]

    def includes(self, path: str) -> bool:
        file = PurePosixPath(path)
        directory = file.parent
        if any(_has_run(directory.parts, _rule_parts(rule)) for rule in self.exclude):
            return False
        if self.target_glob == "**/*.md":
            return True  # 展開済みの Markdown。拡張子の大文字・小文字は問わない。
        return any(
            file.relative_to(parent).full_match(self.target_glob)
            for parent in file.parents
            if any(
                (pattern == "." and parent == PurePosixPath("."))
                or parent.full_match(pattern)
                for pattern in self.target.dirs
            )
        )


def _configured_specs(root):
    import yaml

    path = root / ".doc_structure.yaml"
    try:
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as error:
        raise ValueError(f"{path.name}: YAML を解析できない") from error
    if not isinstance(config, dict):
        raise ValueError(f"{path.name}: ルートはマッピングで指定する")

    def strings(values, field):
        if not isinstance(values, list) or not all(
            isinstance(value, str) and value.strip() for value in values
        ):
            raise ValueError(f"{path.name}: {field} は文字列のリストで指定する")
        return values

    specs = []
    for category in ("rules", "specs"):
        if category not in config:
            continue
        section = config[category]
        if not isinstance(section, dict):
            raise ValueError(f"{path.name}: {category} はマッピングで指定する")
        dirs = strings(section.get("root_dirs"), f"{category}.root_dirs")
        patterns = section.get("patterns", {})
        if not isinstance(patterns, dict):
            raise ValueError(f"{path.name}: {category}.patterns はマッピングで指定する")
        target_glob = patterns.get("target_glob", "**/*.md")
        if not isinstance(target_glob, str) or not target_glob.strip():
            raise ValueError(
                f"{path.name}: {category}.patterns.target_glob は文字列で指定する"
            )
        exclude = strings(patterns.get("exclude", []), f"{category}.patterns.exclude")
        if not all(_rule_parts(rule) for rule in exclude):
            raise ValueError(
                f"{path.name}: {category}.patterns.exclude はディレクトリ名かパスで指定する"
            )
        if dirs:
            specs.append(
                ConfiguredCategory(
                    TargetSpec(
                        key=category,
                        dirs=tuple(
                            sorted({normalize_pattern(str(root), p) for p in dirs})
                        ),
                    ),
                    target_glob,
                    tuple(sorted(set(exclude))),
                )
            )
    if not specs:
        raise ValueError(f"{path.name}: rules または specs に root_dirs を指定する")
    return tuple(specs)


def _snapshot(root, spec):
    if isinstance(spec, tuple):
        if _configured_specs(root) != spec:
            raise ValueError("試行の後に .doc_structure.yaml の対象指定が変わった")
        files = set()
        configured_problems, configured_warnings = [], []
        for category in spec:
            selected = expand(category.target, root)
            files.update(path for path in selected.files if category.includes(path))
            for item in selected.problems:
                if item.reason in (PROBLEM_MISSING, PROBLEM_NO_MATCH):
                    configured_warnings.append(
                        f"{category.target.key}: 文書の置き場が見つからない: {item.path}"
                    )
                else:
                    configured_problems.append(item)
            configured_warnings.extend(selected.warnings)
        expansion = expand(TargetSpec(paths=tuple(sorted(files))), root)
        expansion.problems[:0] = configured_problems
        expansion.warnings[:0] = configured_warnings
    else:
        expansion = expand(spec, root)
    files, problems = (
        {},
        [Issue(x.path, None, x.reason, "対象指定") for x in expansion.problems],
    )
    for path in expansion.files:
        location = root / path
        try:
            if not location.resolve(strict=True).is_relative_to(root):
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


def _apply(root, spec, originals, outputs, *, write=dlid_writer._atomic_write):
    current, problems, _warnings = _snapshot(root, spec)
    if problems or current != originals:
        raise ValueError("適用の直前に対象または文書の内容が変わった。何も書き込まない")
    changed = []
    try:
        for path, output in outputs.items():
            if output == originals[path]:
                continue
            target = (root / path).resolve(strict=True)
            if not target.is_relative_to(root) or target.read_bytes() != originals[
                path
            ].encode("utf-8"):
                raise ValueError(f"{path}: 試行後に文書が変更された")
            write(root, target, output.encode("utf-8"))
            changed.append((path, target))
            if target.read_bytes() != output.encode("utf-8"):
                raise ValueError(f"{path}: 適用結果が試行の内容と一致しない")
    except (OSError, ValueError) as failure:
        remained = []
        for path, target in reversed(changed):
            try:
                if target.read_bytes() != outputs[path].encode("utf-8"):
                    remained.append(path)
                    continue
                write(root, target, originals[path].encode("utf-8"))
            except OSError:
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


def _interactive(root, spec, originals, plan, problems, warnings):
    changes = [p for p, text in originals.items() if plan.outputs[p] != text]
    issues = [*problems, *plan.issues]
    status = "試行失敗" if problems else "試行完了"
    print(
        f"対象プロジェクト: {root}\n"
        f"{status}（書き込みなし）: {len(originals)} 文書を検査、"
        f"{len(changes)} 文書に変更予定、未解決 {len(issues)} 件\n"
        f"  見出し {plan.statistics['headings']} 件、"
        f"リンク {plan.statistics['definition_fragments'] + plan.statistics['inline_fragments']} 件、"
        f"参照ハッシュ {plan.statistics['title_hashes']} 件"
    )
    for warning in warnings:
        print(f"注意: {warning}")
    for reason, count in sorted(Counter(issue.reason for issue in issues).items()):
        print(f"  {reason}: {count} 件")
    if problems:
        for issue in problems:
            print(f"  {issue.path}: {issue.reason}")
        print("対象を読み取れなかったため、書き込みません。", file=sys.stderr)
        return 1
    if not changes and not issues:
        return 0
    if not sys.stdin.isatty():
        print("書き込まず終了しました。詳細の確認と適用は端末で実行してください。")
        return 0
    prompt = "詳細を表示 [d] / 終了 [Enter]: "
    if changes:
        prompt = "詳細を表示 [d] / 適用 [y] / 終了 [Enter]: "
    while True:
        try:
            answer = input(prompt).strip().lower()
        except EOFError:
            answer = ""
        if answer == "d":
            for issue in issues:
                print(
                    f"{issue.path}:{issue.line or '-'}: {issue.reason}: {issue.detail}"
                )
            for path in changes:
                print(_diff(path, originals[path], plan.outputs[path]), end="")
        elif answer == "y" and changes:
            current, current_problems, _ = _snapshot(root, spec)
            if (
                current_problems
                or current != originals
                or plan
                != plan_migration(
                    current,
                    root,
                    disk_scanner=reference_check.DirectoryScanner(root, current),
                )
            ):
                raise ValueError(
                    "試行の後に対象または移行内容が変わった。何も書き込まない"
                )
            _apply(root, spec, originals, plan.outputs)
            print(f"適用完了: {len(changes)} 文書を書き換えました。")
            return 0
        elif answer in ("", "n"):
            print("書き込まず終了しました。")
            return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "project", nargs="?", type=Path, help="対話実行するプロジェクトのルート"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run", action="store_true", help="書き込まず差分と未解決箇所を示す"
    )
    mode.add_argument("--apply", metavar="TRIAL_TOKEN", help="一致する試行を適用する")
    parser.add_argument("--root", type=Path)
    parser.add_argument("--dirs", nargs="+", default=[])
    parser.add_argument("--paths", nargs="+", default=[])
    parser.add_argument(
        "--summary-only", action="store_true", help="差分を省き、集計・明細のみ出す"
    )
    args = parser.parse_args(argv)
    if args.project is not None and (
        args.root is not None
        or args.dirs
        or args.paths
        or args.dry_run
        or args.apply is not None
        or args.summary_only
    ):
        parser.error("対話実行にはプロジェクトのパスだけを指定する")
    if args.project is None and not (args.dry_run or args.apply is not None):
        parser.error("プロジェクトのパス、または --dry-run / --apply を指定する")
    if args.project is None and not (args.dirs or args.paths):
        parser.error(
            "--dirs / --paths で対象範囲を指定する（プロジェクト全体は --dirs .）"
        )
    try:
        root = (args.project or args.root or ROOT).expanduser().resolve(strict=True)
        if not root.is_dir():
            raise ValueError(f"ディレクトリではない: {root}")
        spec = (
            _configured_specs(root)
            if args.project is not None
            else TargetSpec(
                dirs=tuple(
                    sorted({normalize_path(str(root), path) for path in args.dirs})
                ),
                paths=tuple(
                    sorted({normalize_path(str(root), path) for path in args.paths})
                ),
            )
        )
        originals, problems, warnings = _snapshot(root, spec)
        plan = plan_migration(
            originals,
            root,
            disk_scanner=reference_check.DirectoryScanner(root, originals),
        )
        if args.project is not None:
            return _interactive(root, spec, originals, plan, problems, warnings)
        token = _fingerprint(root, spec, originals, plan, problems)
        changed = [
            path for path, text in originals.items() if text != plan.outputs[path]
        ]
        if args.apply is not None:
            if token != args.apply or problems:
                raise ValueError(
                    "試行のトークン不一致、または対象の読み取りに失敗した。何も書き込まない"
                )
            _apply(root, spec, originals, plan.outputs)
        issues = sorted(
            [*problems, *plan.issues],
            key=lambda issue: (issue.path, issue.line or 0, issue.reason, issue.detail),
        )
        result = {
            "mode": "dry-run" if args.dry_run else "apply",
            "trial_token": token,
            "statistics": {
                **plan.statistics,
                "documents": len(originals),
                "changed_documents": len(changed),
                "unresolved": len(issues),
                "unresolved_by_reason": dict(Counter(x.reason for x in issues)),
            },
            "unresolved": [asdict(issue) for issue in issues],
            "warnings": warnings,
        }
        if args.dry_run and not args.summary_only:
            result["diff"] = {
                path: _diff(path, originals[path], plan.outputs[path])
                for path in changed
            }
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, ValueError, TargetSpecError) as error:
        if args.project is not None:
            print(f"移行を中断: {error}", file=sys.stderr)
        else:
            print(json.dumps({"errors": [str(error)]}, ensure_ascii=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
