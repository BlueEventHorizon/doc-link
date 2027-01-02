English | [日本語](ja/README.ja.md)

[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

# doc-link

<img src="docs/images/logo.png" alt="The doc-link logo: a blue-haired woman connects two documents with blue thread." width="640">

doc-link is a Claude Code plugin for finding relevant Markdown documents and tracking references between them. Give it a task and it searches by meaning, so a document can be relevant even if it uses different words. When searching with the built-in index (ToC), AI uses each document's purpose, summary, applicable tasks, and keywords to assess relevance.

doc-link tracks documents and sections by stable IDs (DLIDs), not by file paths. It can identify documents after a move or rename, detect broken links, duplicate IDs, and stale indexes, and tell your project agent which references may need review when a document changes. It is intended to replace [DocAdvisor](https://github.com/BlueEventHorizon/DocAdvisor).

For the background and design rationale, see the [project overview (Japanese)](docs/overview.md).

![Find documents by meaning: check the index, assess relevance, and return matching sections.](docs/images/semantic-search.en.svg)

## Installation

In a Claude Code session, add this repository as a marketplace and install the plugin:

```text
/plugin marketplace add BlueEventHorizon/doc-link
/plugin install doc-link@doc-link
/reload-plugins
```

In Claude Code v2.1.275 or later, you can also use the following command. Claude Code asks for confirmation before adding a new marketplace.

```text
/plugin install doc-link --marketplace BlueEventHorizon/doc-link
```

### Installation scope

| Scope     | Where it is enabled       | Settings file                 | Shared through Git?      |
| --------- | ------------------------- | ----------------------------- | ------------------------ |
| `user`    | All your projects         | `~/.claude/settings.json`     | No                       |
| `project` | Collaborators on the repo | `.claude/settings.json`       | Only the enabled setting |
| `local`   | Your copy of the repo     | `.claude/settings.local.json` | No                       |

In a session, `/plugin install` opens the plugin details, where you can choose the scope. The shell command defaults to `user` unless you pass `--scope`:

```bash
claude plugin install doc-link@doc-link --scope project   # user | project | local
```

Project scope shares the enabled setting, not the plugin itself. Each collaborator runs the installation command once.

For Codex CLI or a copy-based installation that does not use a marketplace, use `/meta:generate-plugin-installer` to generate the installer.

### Requirements

- [uv](https://docs.astral.sh/uv/). The skills run scripts with `uv run`; uv supplies Python 3.15 or later and the `markdown-it-py` dependency.
- Optional: doc-db (`doc-db-mcp-server`). When doc-link uses this search backend, it skips AI-generated document metadata. The OpenAI inference option in doc-db requires an API key.

### Upgrading

A project created with an older version may need a migration. The migrations ship with the plugin, in the `migrate` skill. You do not run it from the `/` menu: Claude starts it when you ask for the section ID migration, or, after a skill fails on the old layout, once you confirm. The state-layout migration, which writes only the state files, goes through once you answer the confirmation. The section ID migration first runs a trial that writes nothing and shows what would change, and it applies the migration only after you approve. You are asked once.

- **State layout (required).** In 0.2.13, doc-link stores its state (`.doc-link/`) in a new layout: the DLID index (`documents/`) and the ToC (`toc/`) are separate. A project that still has the old layout (a ToC in `tocs/`) fails with a message that a migration is needed. The `migrate` skill, which Claude starts once you confirm, moves it once and writes only managed state; the recorded values do not change.
- **Section IDs as comments (optional).** In 0.2.12, section IDs moved from plain text at the end of a heading to an HTML comment. To migrate documents written before that, ask Claude to migrate the section IDs of a set of documents (for example `docs/specs`). Claude never starts this one on its own, because old IDs are still readable. This rewrites the section IDs in the target documents, and also the link fragments and reference-title content hashes that the change affects.

No migration is needed for the following change, but some documents are reported as changed once. Content hashes no longer include HTML comments, except those on heading lines (where section IDs are) and those shown in code. A document with any other HTML comment therefore gets a new content hash after you update from a version that included comments, even if nobody edited it. Other documents are not affected.

- `check-dlid-index` returns `update_needed` and `check-toc` returns `rebuild_needed`, counting the document as `content_changed`. Until the DLID index is updated, `check-impact` returns that result instead of impact candidates.
- Run `index-docs` for each key (or `index-dlid` if you do not use search). The document is then up to date and is not reported again. With ToC as the search backend, `index-docs` regenerates the AI metadata of these documents.
- After that, `check-impact` lists the references to such a document, and to its sections that contain a comment, because their titles hold the old hash. `update-links` does not change them. If `check-impact` returned nothing before the update and the target has not been edited since, only the calculation changed, so replace the hash in the title with `current_hash`. Otherwise, review the reference as usual first.

## Usage

Run skills as `/doc-link:<name>`. Most skills take `--key` (a name for a set of documents) and a target selection (`--dirs` or `--paths`):

```text
/doc-link:index-docs --key specs --dirs docs/specs/
```

### Terms

| Term                  | Meaning                                                                                                                                                                                                                            |
| --------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| DLID                  | A stable identifier. A document ID is in the frontmatter (`doc_link_id`); a section ID is at the end of a heading line.                                                                                                            |
| DLID index            | Per-document records of DLIDs, paths, content hashes, sections, and references. Built by `index-dlid` or `index-docs`. `resolve-dlid` and `check-impact` read it, not the ToC.                                                     |
| ToC                   | The index for search, kept per `--key`. It holds each document's purpose, summary, applicable tasks, and keywords. Built by `index-docs`.                                                                                          |
| Search backend        | What answers searches: ToC or doc-db. See [Search backends](#search-backends-doc-db-and-toc).                                                                                                                                      |
| Document scope        | The `--key` and target recorded when `embed-dlid`, `index-dlid` or `index-docs` succeeds, in `.doc-link/scopes/`.                                                                                                                  |
| Satisfies declaration | A comment line under a heading that lists the sections this section satisfies, such as the requirements a design section meets. See [Recording which sections a section satisfies](#recording-which-sections-a-section-satisfies). |

### Skills

#### DLIDs

| Skill          | What it does                                                                                                                                                                                           |
| -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `check-dlid`   | Finds missing or duplicate document and section IDs without editing documents.                                                                                                                         |
| `embed-dlid`   | Adds DLIDs to Markdown frontmatter and headings. If a DLID appears in more than one place, it asks you which one is the original and gives the others new DLIDs. It changes nothing else in documents. |
| `issue-dlid`   | Issues new DLIDs without writing to documents or managed state.                                                                                                                                        |
| `resolve-dlid` | Resolves a DLID to the current path and content hash without changing documents or managed state.                                                                                                      |

#### DLID index

| Skill              | What it does                                                               |
| ------------------ | -------------------------------------------------------------------------- |
| `index-dlid`       | Builds the DLID index (paths, hashes, sections, references) without a ToC. |
| `check-dlid-index` | Checks whether the DLID index matches the current documents.               |

#### Search index (ToC or doc-db)

| Skill        | What it does                                                                                                                                                                                                                    |
| ------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `index-docs` | Completes the DLID index first, then builds or updates the search index (the ToC). DLIDs resolve even if the ToC build stops or fails. With doc-db as the search backend, it also syncs doc-db and skips AI-generated metadata. |
| `check-toc`  | Checks whether the ToC matches the current documents without editing them.                                                                                                                                                      |
| `query-docs` | Checks index freshness, then finds documents relevant to a task.                                                                                                                                                                |

#### References

| Skill            | What it does                                                                                                                                                |
| ---------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `check-links`    | Checks references and reports suggested paths or missing title values without editing them.                                                                 |
| `update-links`   | Rewrites link definitions when the new title, path, or fragment can be determined from the target document. Returns the rest with a reason.                 |
| `check-impact`   | Compares the content hash recorded in each reference title with the current target hash. Reads the DLID index.                                              |
| `find-referrers` | Finds direct uses of a DLID and writes the full list of matches to a detail file (JSON).                                                                    |
| `list-sections`  | Lists every section, directly written DLID and DLID used by a link in the documents you name. Writes the full list to a new detail file (JSON) on each run. |

`find-referrers` counts full, collapsed, and shortcut reference links whose definition title contains the exact target DLID. The label does not matter. It does not count definition lines, headings, frontmatter, inline links, undefined labels, code, or a bare DLID. It reads the documents themselves, not the index or managed state. You can use it to check whether a spec section is referenced; the caller decides whether a missing reference is a problem.

`list-sections` takes document IDs or file paths and returns each section (section ID, heading, level, line range, whether it has child headings) and each DLID written directly in the body, with its line and enclosing section. It does not count a heading's own section ID, frontmatter, definition lines, links, code, or satisfies declarations. It also returns each DLID that a reference link in the body points to (under the same conditions as `find-referrers`), and each DLID it did not count because it is inside inline code, a code block, or a link or image, with the reason. A link's own target is not repeated among the uncounted DLIDs. It reads only the documents you name, which can be any Markdown under the project root (see [What doc-link reads](#what-doc-link-reads)). No recorded document scope is needed, and a document named by its path does not need to be indexed. Documents it could not examine are listed with a reason. You can name up to 500 documents per run; a larger request fails without reading any document, so split it. Its detail files are not replaced by later runs, so delete them when you are done.

#### Satisfies declarations

| Skill              | What it does                                                                                                                                                                                                                                                |
| ------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `update-satisfies` | Writes, replaces, or removes the declaration of a section, and updates the confirmation record of targets you have checked. Can also write targets as not confirmed yet. If any value you pass is wrong, it writes nothing.                                 |
| `get-satisfies`    | Returns the section IDs that each given section satisfies, without editing documents.                                                                                                                                                                       |
| `read-sections`    | Returns the paths and the original text of the sections or documents that DLIDs point to. With `--satisfied`, returns the sections that the given sections satisfy instead. The text goes to a result file (JSON).                                          |
| `check-satisfies`  | For the documents you name, lists every section with the sections it satisfies and the sections that satisfy it. Also returns targets that changed after they were confirmed, targets not confirmed yet, and declaration errors, without editing documents. |

See [Recording which sections a section satisfies](#recording-which-sections-a-section-satisfies) for how to use them together.

#### Migration

| Skill     | What it does                                                                                                                                     |
| --------- | ------------------------------------------------------------------------------------------------------------------------------------------------ |
| `migrate` | Moves a project from an older version's layout or format. Runs a trial first and applies only what you approve. Claude starts it; see Upgrading. |

#### Settings

| Skill            | What it does                                                                                                                                                       |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `config-backend` | Shows or changes `.doc-link/config.json`: the search backend, the format of newly issued DLIDs, and symlink handling. Writes only that file, never your documents. |

### Arguments

| Skills                                                          | `--key`                  | Target (`--paths` or `--dirs`)                                                                                                                                                                                                              |
| --------------------------------------------------------------- | ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `embed-dlid`, `index-dlid`, `index-docs`                        | Required                 | Optional once the key has a recorded scope: with `--key` alone, that scope is used (a key with no scope is rejected). A target replaces the scope. Use `--dirs .` for the whole project.                                                    |
| `check-dlid`, `check-links`, `check-dlid-index`, `check-impact` | Optional                 | Omit both and every recorded document scope is used. With `--key` alone, only that key's scope is used. A target is needed only when no scope is recorded yet (the first check). A target that differs from the recorded scope is rejected. |
| `update-links`                                                  | Required                 | Optional once the key has a recorded scope. A target that differs from the recorded scope is rejected. A target for a key with no scope is used, but not recorded.                                                                          |
| `check-toc`                                                     | Optional                 | The target rule is the same as above. Without `--key`, every key that has a ToC is checked, with one result per key.                                                                                                                        |
| `find-referrers`                                                | Optional, plus `--dlids` | Same as the checks above.                                                                                                                                                                                                                   |
| `list-sections`                                                 | Not accepted             | Not accepted. Takes document IDs or file paths with `--documents` or `--documents-file`.                                                                                                                                                    |
| `update-satisfies`                                              | Not accepted             | Not accepted. Takes section IDs with `--set`, `--set-unconfirmed`, `--clear`, `--confirm` or `--requests-file`. The sections to write must be in documents within a recorded scope.                                                         |
| `get-satisfies`                                                 | Not accepted             | Not accepted. Takes section IDs with `--sections` or `--sections-file`.                                                                                                                                                                     |
| `read-sections`                                                 | Not accepted             | Not accepted. Takes DLIDs with `--dlids` or `--dlids-file`.                                                                                                                                                                                 |
| `check-satisfies`                                               | Not accepted             | Not accepted. Takes document IDs or file paths with `--documents` or `--documents-file`, up to 500 per run.                                                                                                                                 |
| `query-docs`                                                    | Required, plus the task  | Optional.                                                                                                                                                                                                                                   |
| `issue-dlid`                                                    | Not needed               | Not needed. Takes the number of DLIDs. A key and a target are accepted, but they do not change the result.                                                                                                                                  |
| `resolve-dlid`                                                  | Not accepted             | Not accepted. Takes DLIDs only.                                                                                                                                                                                                             |
| `config-backend`                                                | Not accepted             | Not accepted. Takes setting flags only; no arguments shows the current settings.                                                                                                                                                            |

The recorded document scope is the only definition of which documents a key covers, so the checks and `update-links` never use a target that differs from it. To change the range, run `embed-dlid`, `index-dlid` or `index-docs` with the new target. For the skills that take a target, a run with neither a recorded scope nor a target is rejected without reading or writing any document (`issue-dlid` needs neither). A successful `embed-dlid`, `index-dlid` or `index-docs` run records the key and target as a document scope. Of your documents, `embed-dlid` and `update-links` write only to the target: the one you name, or the recorded scope when you pass `--key` alone. `update-satisfies` takes no target: it writes only to the sections you pass, and only in documents within a recorded document scope, whichever key it belongs to.

### What doc-link reads

The key and the target decide which documents are processed: checked for references, indexed, or written. They do not limit where a reference may point. To follow references and to avoid issuing a DLID that is already in use, doc-link reads all Markdown under the project root, including documents that are not indexed and documents excluded with `--exclude`. It does not write to documents outside the target, and does not report them as checked. The four skills for satisfies declarations also look up DLIDs in all of that Markdown each time they run. They use neither the DLID index nor the ToC.

It does not read documents under the fixed exclusions (directories such as `.git`, `node_modules` and `build`). A symlink that leads outside the project root is read only when symlinks are followed (`/doc-link:config-backend --symlinks follow`). Outside the target, a document or directory that cannot be read is skipped and reported.

### DLID formats

DLIDs identify documents in frontmatter (`doc_link_id`) and sections in HTML comments at the ends of heading lines, for example `## Design<!-- dl-7k3m2x -->`. The comment follows the heading text with no space, because GitHub keeps a trailing space in the heading and adds `-` to its anchor. Legacy IDs written as plain text at the end of headings, and comments written with a space before them, still work and are not automatically converted. Before writing comment-form IDs in a shared project, update all copies of doc-link that read its documents. If you want to convert existing IDs, ask Claude to migrate them (see [Upgrading](#upgrading)).

The default ID format is `dl-` followed by six lowercase letters or digits. Use `config-backend --dlid-format long` to issue the `DLID-` format with 12 lowercase letters or digits. The setting is stored as `dlid_format` in `.doc-link/config.json`. Short and long IDs can coexist, and changing the setting does not rewrite issued IDs.

![A DLID is a stable identifier in document frontmatter or at the end of a heading.](docs/images/what-is-dlid.en.svg)

![Path-based links can break when a file moves, while a DLID still identifies the same document.](docs/images/move-rename.en.svg)

New IDs are checked against the IDs in all Markdown under the project root (see [What doc-link reads](#what-doc-link-reads)) and the IDs issued in the same run, and retried on collision. `issue-dlid` needs no key, target, or recorded document scope. `issue-dlid` does not reserve the ID after returning it, so run `check-dlid` to detect duplicates that might arise from concurrent edits across branches. Update all users of the project before issuing short DLIDs: older versions do not recognize the short format or accept the `dlid_format` setting.

### Writing references that track changes

`check-impact` and `find-referrers` follow only reference links: a link label in the body, and a definition whose title holds the content hash of the target and its DLID (`find-referrers` reads only the DLID). You or your project agent write the body link and the definition. You can leave the title out: `update-links` adds it when the target can be determined.

```markdown
See [the design policy][design-policy] for details.

[design-policy]: ../design/DES-001_overview.md#design-policy "0123456789ab dl-7k3m2x"
```

- Write the body link as `[text][label]`, `[label][]` or `[label]`, and the definition `[label]: path#fragment "title"` anywhere in the same document. The label can be anything.
- The title is the content hash, one space, then the DLID: `"<content hash> <DLID>"`.
- To reference a section, use the section's DLID and the section's content hash, and point the fragment at its heading anchor. To reference a whole document, use the document's DLID (`doc_link_id`) and the document's content hash.
- To add the titles, write definitions without a title, such as `[design-policy]: ../design/DES-001_overview.md#design-policy`, and run `update-links`. If you prefer to write a title yourself, `check-links` returns the exact value as `suggested_title`, and `resolve-dlid` returns the current content hash of a document or section.
- A hash that `update-links` writes records what the target contained when tracking started. It does not mean that anyone has checked that the two documents agree.
- An ordinary inline link, `[text](path "title")`, is not a reference and `check-impact` does not follow it. `check-links` reports inline links that point to a document with an ID. `update-links` does not rewrite them; rewrite them as definitions yourself.
- After the target changes, `check-impact` lists the references whose recorded hash differs from the current one. Read each, decide whether the referring document needs a fix, then replace the hash in that title with `current_hash`. Do not refresh hashes you did not check.

When a document moves or a heading is renamed, `update-links` finds the target by its DLID and fixes the path and the fragment in the definition. It never changes an existing title, so the old hash stays. If the content of the target also changed, `check-impact` keeps listing that reference until you review it (the target must be in the DLID index).

`update-links` writes a value only when there is exactly one candidate. It returns the other references with a reason and the candidates it found: for example, when another heading in the target has the same text, when a DLID appears in more than one place, or when a DLID is not found. If the path can be determined but the fragment cannot, it fixes the path and returns the reference.

New section IDs are written with no space before the comment, so adding them does not change a heading's anchor and existing `#fragment` links keep working. The anchor can change when a legacy ID (plain text at the end of a heading) or a comment with a space before it is reissued, and when you rename a heading. `embed-dlid` does not check links. After it completes, run `check-links` without a key or a target to check every recorded document scope. Then run `update-links` for each key to fix the ones that can be determined. After such an ID is reissued, also compare the headings before and after in the `git` diff (a document that git does not track is not in the diff; compare it with the document it was copied from): the new anchor cannot be derived from the old one, and where headings share the same text, a link that now reaches a different heading may not be reported.

### Recording which sections a section satisfies

A section can declare that, as a whole, it satisfies sections of another document: for example, that a design section meets certain requirements. The declaration is a comment line under the heading, so it does not appear in the rendered document.

```markdown
## Change detection<!-- dl-7k3m2x -->

<!-- satisfies: dl-4w6t8z(72167b) dl-9p2r5v -->

Body text.
```

- List the section IDs of the sections it satisfies (the targets), separated by spaces. Document IDs are not accepted. The declaration applies only to that section, not to its parent or child sections.
- The value in parentheses is the confirmation record: the first 6 digits of the target's content hash when someone read both sections and confirmed the match. `update-satisfies` calculates and writes it. A target without one is valid, but counts as not confirmed yet.
- Use a declaration when the whole section satisfies the target. Use a reference link when the text cites another document as a basis or background. `check-impact`, `check-links`, `update-links` and `find-referrers` follow links, not declarations. Changes to the target of a declaration are returned by `check-satisfies`.
- doc-link does not judge whether a section really satisfies its targets, and does not suggest targets. You or your project agent decide.

Use the skills in this order:

1. **Write.** Read both sections, then pass the section and everything it satisfies to `update-satisfies`: `/doc-link:update-satisfies --set dl-7k3m2x dl-4w6t8z dl-9p2r5v`. `--set` replaces the whole declaration. It adds a record to new targets and to targets that have none, and keeps existing records. To record matches you have not read yet, use `--set-unconfirmed` instead: it adds no records, so `check-satisfies` returns them as `unconfirmed` until you read them and pass them to `--confirm`. Do not use `--set` on a section that still has unconfirmed targets; it would record every one you list as confirmed. `--clear` removes the declaration. Content hashes do not include the declaration, so writing one does not make the index stale or add impact candidates.
2. **Check.** Pass the requirements and the designs together to `check-satisfies`: `/doc-link:check-satisfies --documents docs/requirements.md docs/design.md`. It returns the errors, the targets not confirmed yet, and the number of sections that no section satisfies. Sections such as an overview may need no counterpart, so whether one is missing is for you to decide. The number covers every document you passed, including the designs, so do not read it as the number of missing requirements; in the result file, look only at the sections of the requirements. A recorded match does not mean that everything in the target section is satisfied; doc-link does not judge that.
3. **Review after a change.** When a requirement changes, `check-satisfies` returns it as `changed`. Read the requirement and the section that satisfies it (`read-sections` returns the text of both), fix the section if needed, then update the record: `/doc-link:update-satisfies --confirm dl-7k3m2x dl-4w6t8z`. Do not confirm targets you did not read; the change would no longer be returned.

### Typical workflow

1. Prepare the documents, then build or update the index:
   1. Run `check-dlid` and use `embed-dlid` to assign missing IDs.
   2. Run `check-links` to inspect references.
   3. If some can be fixed, run `update-links`. It writes without asking for confirmation, because it writes only values with a single candidate.
   4. Review the references that `update-links` returns. Your project agent reads them, shows you a list of proposed edits, and applies only the ones you approve. When a DLID appears in more than one place, fix that first.
   5. Build the index: `index-docs` for the search index (it completes the DLID index first), or `index-dlid` if you only need the DLID index and do not search.
2. Run `query-docs` to find documents relevant to the task. When searching with ToC, the skill checks whether the ToC is stale and can ask whether to rebuild it.
3. After editing a document, repeat step 1, then run `check-impact`. Review each affected reference against the changed content before refreshing its recorded hash. If the DLID index is stale, `check-impact` reports that instead of returning impact candidates; `check-dlid-index` gives the same check on its own.

Other skills fit into this flow when you need them:

- `issue-dlid`: get DLIDs while writing a new document, then write them into headings and frontmatter yourself.
- `resolve-dlid`: get the current path and content hash of a document or section from its DLID. The full result is also written to a file (`detail_path`), so a calling skill can pass the file to its own script. The caller deletes the file.
- `find-referrers`: check whether a section is referenced.
- `list-sections`: get section lists, directly written DLIDs and the DLIDs each section links to for your own scripts, without parsing headings or DLIDs yourself.
- `read-sections`: get the text of a section or document from its DLID.
- `update-satisfies`, `get-satisfies`, `check-satisfies`: record which requirements a design section satisfies, and find requirements without a design and designs to review after a requirement changes (see [Recording which sections a section satisfies](#recording-which-sections-a-section-satisfies)).

![After an edit, doc-link identifies affected references so your project agent can decide what to update.](docs/images/change-impact.en.svg)

### Search backends: doc-db and ToC

- In `auto` mode, doc-link uses doc-db when available. It syncs the document list to doc-db instead of generating document metadata with AI. Searches return only the top results, all labeled `maybe`. If doc-db is installed but not reachable, doc-link asks before starting it. It does not stop doc-db or set it up as a service. If startup fails, it reports the command and lets you retry or use ToC for that run.
- If doc-db is not installed, doc-link uses ToC without asking. Choosing ToC instead of starting doc-db applies only to that run; the next run tries doc-db again.
- With doc-db, doc-link always requests reranking. If reranking fails and doc-db returns the original order, doc-link reports a search failure and does not return those results.
- If an installed doc-db fails to sync or search, doc-link does not silently switch to ToC. It retries once if there was no response. If the operation still fails, you can fix the cause and retry or choose ToC for that run. If there is no response after the 600-second operation timeout, doc-link reports that doc-db itself may have a problem.
- When doc-db fails, the report includes the error text doc-db returned, such as `推論 API が HTTP 401 を返しました`, unchanged. doc-link adds no guesses of its own to that text. Keeping API keys out of that text is doc-db's responsibility.
- To keep using ToC, run `/doc-link:config-backend --backend toc`. This writes `{"backend": "toc"}` to `.doc-link/config.json`. The supported values are `auto` (the default) and `toc`. Run `config-backend` without arguments to see the current setting. An invalid `backend` value stops the ToC build and search with an error, but DLIDs keep working: `index-docs` still completes the DLID index first. A file that is not valid JSON, an unknown key, or an invalid value in another setting also stops the DLID skills that read the settings. There is no per-call backend setting.
- Of your documents, doc-link writes only to the target, and only through `embed-dlid` and `update-links` (or through `migrate`, after you approve a trial). The exception is `update-satisfies`, which takes no target and writes to the sections you pass, in documents within a recorded document scope. The target is the files and directories you name (`--paths`, `--dirs`), or the recorded document scope when you pass `--key` alone, minus `--exclude` and the fixed exclusions. Symlinks are not part of the target by default; run `/doc-link:config-backend --symlinks follow` to include them (written as `{"symlinks": "follow"}`). Exclusions apply to both the link path and the real path. For the documents that doc-link reads outside the target, see [What doc-link reads](#what-doc-link-reads).
- Search and indexing do not write configuration. A Git-tracked `.doc-link/config.json` can affect everyone using the project.
- **Run doc-db outside the sandbox.** A sandboxed Claude Code session can interfere with doc-db's OpenAI connection, for example through a TLS proxy. doc-link does not inspect or change sandbox settings.

### What doc-link writes

In normal use, three skills edit your Markdown:

- `embed-dlid` writes only DLIDs, in the frontmatter and at the ends of heading lines.
- `update-links` writes only the title, path, and fragment of link definitions, and only when there is one candidate for the value. It does not change an existing title.
- `update-satisfies` writes only satisfies declarations and the blank lines around them, in the sections you pass.

None of them changes body text, heading text, HTML anchors, link text, link labels, or inline links. The exception is `migrate`: its section ID step rewrites section IDs, link fragments, and reference-title content hashes in the documents you target, and it applies only after you approve a trial. You or your project agent decide how to edit everything else.

Outside your documents, the skills write the following:

- `embed-dlid`: the document scope
- `index-dlid`: the DLID index and the document scope, plus a detail file
- `index-docs`: the ToC, the DLID index and the document scope, plus detail and working files. With doc-db, it also syncs doc-db
- `query-docs`: detail and working files, a result file for each search (the caller deletes it), and the target file it hands to `index-docs`. With doc-db, it also syncs doc-db
- `migrate`: managed state, plus detail and working files
- `config-backend`: only the configuration file
- `update-links`, `check-dlid`, `check-dlid-index`, `check-toc`, `check-links`, `check-impact`, `find-referrers` and `list-sections`: only detail files
- `resolve-dlid`, `update-satisfies`, `get-satisfies`, `read-sections` and `check-satisfies`: only a result file for each call (the caller deletes it)
- `issue-dlid`: nothing

Detail files, result files and working files go under `.temp/doc-link/`.

## License

[MIT](LICENSE)
