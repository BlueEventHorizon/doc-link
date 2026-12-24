#!/bin/bash
# 旧配置の管理状態を持つ使い捨てプロジェクトを、作業ディレクトリに作る。
set -eu
# 評価の実行はネットワークを使えない。スクリプトの依存を、先に uv のキャッシュへ取得しておく。
PLUGIN_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
for s in resolve-dlid/scripts/resolve_dlid.py migrate/scripts/migrate.py; do
  uv run --locked "$PLUGIN_ROOT/skills/$s" --help > /dev/null 2>&1 || true
done
mkdir -p docs .doc-link/documents .doc-link/tocs
printf '%s\n' '---' 'doc_link_id: DLID-0123456789ab' '---' '# 見出し dl-000001' '' '本文。' > docs/a.md
cat > .doc-link/documents/DLID-0123456789ab.json <<'JSON'
{
  "doc_link_id": "DLID-0123456789ab",
  "path": "docs/a.md",
  "title": "題",
  "purpose": "目的",
  "summary": [
    "概要"
  ],
  "tasks": [
    "作業"
  ],
  "keywords": [
    "キー"
  ],
  "content_hash": "0000000000000000000000000000000000000000000000000000000000000000",
  "applied_hash": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "sections": [],
  "references": [],
  "last_check": {
    "result": "success"
  }
}
JSON
cat > .doc-link/tocs/one.json <<'JSON'
{
  "toc_key": "one",
  "version": 1,
  "target_spec": {
    "mode": "targets",
    "key": "one",
    "paths": [],
    "dirs": [
      "docs"
    ],
    "exclude": []
  },
  "documents": [
    "DLID-0123456789ab"
  ],
  "reverse_references": []
}
JSON
