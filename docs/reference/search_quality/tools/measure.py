"""ToC を使う検索の品質の測定を、同じ手順で繰り返すための補助。開発用で、配布物ではない。

検索の集まりは `queries.json` に置く。`query-docs` の script（`prepare`・`collect`）を、SKILL の手順と同じ
引数で呼ぶ。`query-worker` の起動は、この script では行わない（Agent ツールで、`prepare` が出した担当の
識別値を 1 件ずつ渡して起動する）。

使い方（プロジェクトルートで）:

    python3 docs/reference/search_quality/tools/measure.py prepare <回の名前> <実行の番号>
    （出力の担当の識別値ごとに、query-worker を起動する）
    python3 docs/reference/search_quality/tools/measure.py collect <回の名前> <実行の番号>
    python3 docs/reference/search_quality/tools/measure.py report <回の名前>

生の結果は `data/<回の名前>/run<実行の番号>/<検索の記号>.json`、集計は同じ場所の `summary.json` に置く。
実行の途中の状態（検索 ID）は `.temp/search_quality/` に置く。

変更の前の実装で測るときは、環境変数 `DOC_LINK_PLUGIN_ROOT` に、その版のプラグインのディレクトリ
（`git worktree` で取り出したものの `plugins/doc-link`）を渡す。文書と管理状態は、このリポジトリのものを使う。
"""

import argparse
import json
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
DATA = HERE.parent / "data"
STATE = ROOT / ".temp" / "search_quality"
PLUGIN_ROOT = Path(
    os.environ.get("DOC_LINK_PLUGIN_ROOT") or ROOT / "plugins" / "doc-link"
)
QUERY_DOCS = PLUGIN_ROOT / "skills" / "query-docs" / "scripts" / "query_docs.py"


def load_queries(only):
    queries = json.loads((HERE / "queries.json").read_text(encoding="utf-8"))["queries"]
    if only:
        queries = [query for query in queries if query["id"] in only]
    return queries


def run_script(arguments):
    completed = subprocess.run(
        [
            "uv",
            "run",
            "--locked",
            str(QUERY_DOCS),
            *arguments,
            "--project-root",
            str(ROOT),
        ],
        check=False,
        capture_output=True,
        text=True,
        cwd=ROOT,
    )
    try:
        return completed.returncode, json.loads(completed.stdout)
    except json.JSONDecodeError:
        return completed.returncode, {"errors": [completed.stdout, completed.stderr]}


def normalize(text):
    return unicodedata.normalize("NFKC", text).lower()


def contains_term(body, term):
    """語の前後が英数字でない位置だけを一致とする。"""
    pattern = r"(?<![a-z0-9])" + re.escape(normalize(term)) + r"(?![a-z0-9])"
    return re.search(pattern, normalize(body)) is not None


def toc_paths(key):
    toc = json.loads(
        (ROOT / ".doc-link" / "tocs" / f"{key}.json").read_text(encoding="utf-8")
    )
    paths = []
    for entry in toc["documents"]:
        doc_id = entry["doc_link_id"] if isinstance(entry, dict) else entry
        document = json.loads(
            (ROOT / ".doc-link" / "documents" / f"{doc_id}.json").read_text(
                encoding="utf-8"
            )
        )
        paths.append(document["path"])
    return toc["version"], paths


def state_file(round_name, run):
    return STATE / round_name / f"run{run}.json"


def prepare(args):
    queries = load_queries(args.only)
    state = {}
    for query in queries:
        code, result = run_script(
            ["prepare", f"--task={query['task']}", "--key", query["key"]]
        )
        if code != 0 or result.get("action") != "invoke_query_worker":
            print(
                json.dumps(
                    {"id": query["id"], "exit": code, "result": result},
                    ensure_ascii=False,
                )
            )
            return 1
        state[query["id"]] = {
            "search_id": result["search_id"],
            "workers": result["workers"],
            "toc_version": result["toc_version"],
            "freshness": result["freshness"],
        }
    path = state_file(args.round, args.run)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    for query_id, item in state.items():
        for worker in item["workers"]:
            print(f"{query_id} {worker}")
    return 0


def measure(query, result):
    version, paths = toc_paths(query["key"])
    documents = result.get("documents", [])
    by_name = {Path(item["recorded_path"]).name: item for item in documents}
    row = {
        "id": query["id"],
        "kind": query["kind"],
        "toc_version": version,
        "total": len(paths),
        "returned": len(documents),
        "yes": sum(item["relevance"] == "yes" for item in documents),
        "maybe": sum(item["relevance"] == "maybe" for item in documents),
        "expected": {
            name: (by_name[name]["relevance"] if name in by_name else "missing")
            for name in query["expected"]
        },
        "yes_documents": sorted(
            name for name, item in by_name.items() if item["relevance"] == "yes"
        ),
    }
    if query["term"]:
        with_term = sorted(
            Path(path).name
            for path in paths
            if contains_term((ROOT / path).read_text(encoding="utf-8"), query["term"])
        )
        row["documents_with_term"] = with_term
        row["yes_without_term"] = sorted(
            name for name in row["yes_documents"] if name not in with_term
        )
        row["with_term_missing"] = sorted(
            name for name in with_term if name not in by_name
        )
    return row


def collect(args):
    state = json.loads(state_file(args.round, args.run).read_text(encoding="utf-8"))
    queries = {query["id"]: query for query in load_queries(None)}
    out = DATA / args.round / f"run{args.run}"
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    failed = False
    for query_id, item in state.items():
        code, result = run_script(["collect", "--search-id", item["search_id"]])
        (out / f"{query_id}.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        if code != 0:
            failed = True
            rows.append({"id": query_id, "exit": code, "errors": result.get("errors")})
            continue
        rows.append(measure(queries[query_id], result))
    (out / "summary.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print_rows(rows)
    return 1 if failed else 0


def print_rows(rows, prefix=""):
    for row in rows:
        if "exit" in row:
            print(f"{prefix}{row['id']:3s} FAILED exit={row['exit']} {row['errors']}")
            continue
        expected = " ".join(
            f"{name}={value}" for name, value in row["expected"].items()
        )
        extra = ""
        if "yes_without_term" in row:
            extra = (
                f" yes_without_term={len(row['yes_without_term'])}"
                f" with_term_missing={len(row['with_term_missing'])}"
            )
        print(
            f"{prefix}{row['id']:3s} returned={row['returned']:2d}/{row['total']:2d}"
            f" yes={row['yes']:2d} maybe={row['maybe']:2d}{extra} | {expected}"
        )


def report(args):
    base = DATA / args.round
    for run_dir in sorted(base.glob("run*")):
        summary = run_dir / "summary.json"
        if summary.exists():
            print_rows(
                json.loads(summary.read_text(encoding="utf-8")),
                prefix=f"{run_dir.name} ",
            )
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("prepare", "collect"):
        command = commands.add_parser(name)
        command.add_argument("round")
        command.add_argument("run", type=int)
        if name == "prepare":
            command.add_argument("--only", nargs="*")
    command = commands.add_parser("report")
    command.add_argument("round")
    args = parser.parse_args(argv)
    return {"prepare": prepare, "collect": collect, "report": report}[args.command](
        args
    )


if __name__ == "__main__":
    sys.exit(main())
