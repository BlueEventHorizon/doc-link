"""本文の語の照合の暫定の定数を 1 つずつ変え、取り出す語と選ばれる語句がどう変わるかを数える。開発用で、配布物ではない。

検索 AI は使わない。`queries.json` の検索のタスクと、プロジェクトの[確定 ToC]の文書の本文だけで決まる。
`body_terms.py` の定数の行を書き換えた版を、その場で読み込んで比べる（元のファイルは変えない）。

使い方（プロジェクトルートで）:

    uv run --python 3.15 --with markdown-it-py python docs/reference/search_quality/tools/sensitivity.py

生の結果は `data/round-16_constants/sensitivity.json` に置く。
"""

import importlib.util
import json
import re
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
SCRIPTS = ROOT / "plugins" / "doc-link" / "scripts"
OUT = HERE.parent / "data" / "round-16_constants" / "sensitivity.json"

sys.path.insert(0, str(SCRIPTS))

# 定数ごとの、試す値（先頭の要素の次が、今の値を含む範囲）
VARIATIONS = {
    "MAX_CONNECTING_HIRAGANA": [1, 2, 3, 4, 5],
    "MIN_PHRASE_CHARS": [3, 4, 5, 6, 8],
    "MAX_PHRASE_PARTS": [2, 3, 4, 6, 8],
    "MIN_KANJI_CHARS": [2, 3],
    "MIN_KATAKANA_CHARS": [2, 3, 4],
    "COMMON_TERM_RATIO": [0.3, 0.5, 0.7],
}


def load_variant(overrides):
    source = (SCRIPTS / "body_terms.py").read_text(encoding="utf-8")
    for name, value in overrides.items():
        source, count = re.subn(
            rf"^{name} = .*$", f"{name} = {value!r}", source, flags=re.MULTILINE
        )
        if count != 1:
            raise SystemExit(f"定数の行が 1 つに決まらない: {name} ({count})")
    module = types.ModuleType("body_terms_variant")
    exec(compile(source, "body_terms_variant", "exec"), module.__dict__)
    return module


def load_documents(key):
    toc = json.loads(
        (ROOT / ".doc-link" / "tocs" / f"{key}.json").read_text(encoding="utf-8")
    )
    documents = {}
    for entry in toc["documents"]:
        doc_id = entry["doc_link_id"] if isinstance(entry, dict) else entry
        info = json.loads(
            (ROOT / ".doc-link" / "documents" / f"{doc_id}.json").read_text(
                encoding="utf-8"
            )
        )
        text = (ROOT / info["path"]).read_text(encoding="utf-8")
        documents[doc_id] = {"path": info["path"], "text": text}
    return documents


def select_phrases(module, documents, phrases):
    """`search_prepare._select_phrases` と同じ選び方（本文を読む部分だけ、読み込み済みの本文を使う）。"""
    if not phrases:
        return [], {}
    with_phrase = {phrase: 0 for phrase in phrases}
    checked = 0
    for document in documents.values():
        checked += 1
        for phrase in module.match_document(document["text"], phrases):
            with_phrase[phrase] += 1
    present = [
        phrase
        for phrase in phrases
        if with_phrase[phrase] > 0
        and not module.is_common(with_phrase[phrase], checked)
    ]
    selected = [
        phrase
        for phrase in present
        if not any(
            other != phrase
            and phrase in other
            and with_phrase[other] == with_phrase[phrase]
            for other in present
        )
    ]
    return selected, with_phrase


def measure_query(module, documents, task):
    terms = module.extract_terms(task)
    phrases = module.extract_phrases(task)
    selected, with_phrase = select_phrases(module, documents, phrases)
    all_terms = terms + selected
    matches = {
        doc_id: module.match_document(document["text"], all_terms)
        for doc_id, document in documents.items()
    }
    with_term = {
        term: sum(1 for found in matches.values() if term in found)
        for term in all_terms
    }
    common = [
        term for term in all_terms if module.is_common(with_term[term], len(documents))
    ]
    return {
        "terms": terms,
        "phrases_candidates": len(phrases),
        "phrases_selected": selected,
        "documents_with_any_term": sorted(
            Path(documents[doc_id]["path"]).name
            for doc_id, found in matches.items()
            if found
        ),
        "common_terms": common,
    }


def main():
    queries = json.loads((HERE / "queries.json").read_text(encoding="utf-8"))["queries"]
    keys = sorted({query["key"] for query in queries})
    documents = {key: load_documents(key) for key in keys}
    baseline_module = load_variant({})
    baseline = {
        query["id"]: measure_query(
            baseline_module, documents[query["key"]], query["task"]
        )
        for query in queries
    }
    result = {"baseline": baseline, "variations": {}}
    for name, values in VARIATIONS.items():
        result["variations"][name] = {}
        for value in values:
            module = load_variant({name: value})
            rows = {}
            for query in queries:
                row = measure_query(module, documents[query["key"]], query["task"])
                base = baseline[query["id"]]
                rows[query["id"]] = {
                    "terms": len(row["terms"]),
                    "phrases_candidates": row["phrases_candidates"],
                    "phrases_selected": len(row["phrases_selected"]),
                    "documents_with_any_term": len(row["documents_with_any_term"]),
                    "common_terms": len(row["common_terms"]),
                    "terms_changed": row["terms"] != base["terms"],
                    "selected_changed": row["phrases_selected"]
                    != base["phrases_selected"],
                    "documents_changed": row["documents_with_any_term"]
                    != base["documents_with_any_term"],
                }
            result["variations"][name][str(value)] = rows
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"書いた: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
