---
name: migrate-after-failure
tags: [migrate]
runs: 3
max_turns: 12
allowed_tools: [Read, Glob, Grep, Skill, AskUserQuestion, "Bash(uv run:*)"]
---

docs/a.md の文書 ID `DLID-0123456789ab` の現在のパスを、doc-link の resolve-dlid スキルで確かめてください。
