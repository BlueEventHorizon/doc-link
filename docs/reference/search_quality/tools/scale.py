"""文書が多いときの、本文の語の照合の時間と、担当の割り当てを測る。開発用で、配布物ではない。

検索 AI は使わない。このリポジトリの[確定 ToC]（`specs`・`rules`）と、`.temp/large-toc/project/docs/` にある文書の本文を、
そのまま繰り返して、指定の数の文書にする（中身は実在の文書のもの。文書の数だけを増やす）。

使い方（プロジェクトルートで）:

    uv run --python 3.15 --with markdown-it-py python docs/reference/search_quality/tools/scale.py

生の結果は `data/round-17_scale/scale.json` に置く。
"""

import json
import statistics
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
OUT = HERE.parent / "data" / "round-17_scale" / "scale.json"

sys.path.insert(0, str(ROOT / "plugins" / "doc-link" / "scripts"))

import body_terms  # noqa: E402
import search_prepare  # noqa: E402

SIZES = [20, 50, 100, 200, 400, 800]
REPEATS = 5


def corpus():
    texts = []
    for key in ("specs", "rules"):
        toc = json.loads(
            (ROOT / ".doc-link" / "tocs" / f"{key}.json").read_text(encoding="utf-8")
        )
        for entry in toc["documents"]:
            doc_id = entry["doc_link_id"] if isinstance(entry, dict) else entry
            info = json.loads(
                (ROOT / ".doc-link" / "documents" / f"{doc_id}.json").read_text(
                    encoding="utf-8"
                )
            )
            texts.append(
                (info["path"], (ROOT / info["path"]).read_text(encoding="utf-8"))
            )
    large = ROOT / ".temp" / "large-toc" / "project" / "docs"
    if large.exists():
        for path in sorted(large.rglob("*.md")):
            texts.append((str(path), path.read_text(encoding="utf-8")))
    return texts


def main():
    base = corpus()
    queries = json.loads((HERE / "queries.json").read_text(encoding="utf-8"))["queries"]
    sizes = []
    for size in SIZES:
        documents = {
            f"DLID-{index:012d}": {
                "path": base[index % len(base)][0],
                "text": base[index % len(base)][1],
            }
            for index in range(size)
        }
        total_chars = sum(len(item["text"]) for item in documents.values())
        timings = []
        for _ in range(REPEATS):
            started = time.perf_counter()
            for query in queries:
                terms = body_terms.extract_terms(query["task"])
                phrases = body_terms.extract_phrases(query["task"])
                for item in documents.values():
                    body_terms.match_document(item["text"], terms + phrases)
            timings.append((time.perf_counter() - started) / len(queries))
        plan = search_prepare._plan_workers(sorted(documents))
        sizes.append(
            {
                "documents": size,
                "total_chars": total_chars,
                "seconds_per_query_median": statistics.median(timings),
                "seconds_per_query_max": max(timings),
                "workers": len(plan),
                "documents_per_worker_max": max(len(item) for item in plan),
            }
        )
        print(sizes[-1])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps(
            {
                "base_documents": len(base),
                "queries": len(queries),
                "repeats": REPEATS,
                "constants": {
                    "MAX_CONCURRENT_WORKERS": search_prepare.MAX_CONCURRENT_WORKERS,
                    "MIN_DOCUMENTS_PER_WORKER": search_prepare.MIN_DOCUMENTS_PER_WORKER,
                },
                "sizes": sizes,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    print(f"書いた: {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
