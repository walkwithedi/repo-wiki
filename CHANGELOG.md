# Changelog

Releases follow the "Version:" line of the three SKILL.md files; merging a version change to main publishes v<version> (.github/workflows/release.yml).

## 3.27.0

A broad search answers faster, ranks files that hold more of the keywords first, and names the next files instead of leaving them out. Consolidation takes a file off its queue only with a quote that shows it was read. The usage log records what is needed to judge how well searches find the files an answer rests on. kb-note changes only its shared files and version line.

Querying
- `kbfind.py` finds the lines that hold a keyword by string search and maps them to blocks, instead of trying each pattern on every block. The hits stay the same; the more blocks a search hits, the more time it saves.
- Source files that hold more of the keywords now come before the ones the status card names. A card can name many files for one common keyword, and they filled the places ahead of files holding every keyword.
- After the files shown with their blocks, the output lists the next 30 by name in rank order, then up to 10 further ones with a keyword in their file name. One eighth of the character budget is kept for these names.

Consolidation
- `consolidate.py done` needs `--reads` and `--library`. The reads file gives, for each file, whether it was read in full or in part and a passage from its body; the script compares the passage with the library file. When one file fails, nothing is taken off the queue. A command that calls `done` without these options now ends with an error.
- `references/consolidate.md` says what counts as reading, lets a round take fewer files when they are long, and asks that every run of a scheduled task starts a new conversation and records one task at its end.

Usage log
- A query record adds the files shown in rank order, the number of files each keyword hit, the time of each stage and the commit of the library. The full rank order stays on the machine, for the last 30 queries, and is never pushed.
- An answer note can list the files it rests on (`basis`); each is recorded with its best rank in the searches of the conversation and whether it was shown. `other_searches` counts searches made with other commands.
- Every record carries a hash of the host program's conversation ID where there is one, so the searches and the answer of one conversation can be joined. A session is no longer inherited from another conversation.
- A consolidation task records how many files were read in full, in part or not at all.

Reading a library through a connector
- `references/backend-connector.md` covers two limits that GitHub's contents API does not report: a listing stops at 1,000 entries, and a file between 1 MB and 100 MB comes back empty. It says how to notice both and what to use instead.

## 3.26.0

The evidence check covers every item of the status card and looks only at what a change brought in. Deliveries and searches take less time in large libraries, and scheduled consolidation registers files, such as daily logs, that were put straight into the library folder. kb-note changes only its shared scripts and version line.

Evidence check
- `evidence_check.py` takes every line with a basis link as an item, numbered or not, and looks values up in the names of the basis files as well as in their text. A date counts as found in any written form, also without its year when the file names the year elsewhere.
- `--old <card before the change>` checks only new and changed items, and of a changed item only the values its old wording does not have. It names a kept value whose basis file the change no longer links, and a new line without a basis link. `--sources` can be given several times, `--line` picks the item on a line, and `--item` also takes the opening words of an item without a number.
- A run that checked nothing says so and ends with exit code 3; intake and consolidation never take it for a pass. In a scheduled run such a change becomes an open item. Health-check item 13 uses the same items.

Files put into the library folder without intake
- `prep.py unregistered` lists the Markdown files in the library folder that have no row in the file index. A file without metadata whose series has a registered file, such as a daily log named by its date, is listed for registering, with the metadata of the newest registered one as the pattern; the others are only named.
- An item with `"in_place": true` in `prep.py file-batch` registers such a file under its present name: it gets metadata, an index row and a place in the consolidation queue, and its text stays as it is.
- Scheduled consolidation registers these files before its first round and names them in its notification. It keeps one usage session per run and records one task at the end, also when there was nothing to do.

Delivery
- `package.py preview` checks the output before the entity stage, so a mistake is reported at once and nothing is generated. The file index is required only when a delivery adds a topic file.
- Registering the sources of a delivery no longer copies the entity records once per file, record files get no line count in the preview, and a push compares fewer versions of them.
- The preview says how many person-extraction batches were refused, and the log says why.
- When the reader of the output stops early, as with `| head`, a script that delivers, queries or consolidates runs on to its end with its usual exit code; only the rest of the output is dropped.

Querying
- On Linux, a search over 500 or more files is shared by up to four processes. The answer stays the same, and one process reads all files where others cannot start.

Mail person extraction
- `entity_email.py --delivery <folder>` extracts the mails of the coming delivery in the version that is delivered, so a mail that got its key conclusions in the same round is no longer refused. `--pending` is optional.
- `kbentity.py retire-non-email` also drops the bare name mentions an earlier migration noted for files that are no mail or are gone, and prints the number of each kind. `--kind tasks` or `--kind mentions` drops one kind only.

Summary files, version families and usage log
- `card_patch.py` has the change `{"op": "renumber", "section": "<heading line>"}`: it numbers the items of a section again in their order and corrects a count that ends the heading.
- Titles with 早报, 晚报, 每日, 每周, 每月 or 日记 count as a series, so their issues are not taken for versions of one another.
- An answer or task note can carry the feedback on the round before it, which is recorded as an event of its own.

## 3.25.0

Intake can read the pictures, drawings and scans that converted text lacks, from the source files a converter packs with it, and adds them to the filed entries. kb-query and kb-note change only their version line.

Source files that come with converted text
- A zip, or a folder it was unpacked into, that holds `list.csv` (`清单.csv`) with the columns "File in the zip" and "Source path" is taken as such a package. Its Markdown is filed first, as usual; then the entry of each listed source file is found, and what the text lacks is written at the end of that document in the entry. The source files themselves are never filed. The rules are in the new `references/sources.md`.
- The new script `sources.py` does the mechanical part. `open` unpacks one or more zips, refuses names that would leave the folder and links, and lists the Markdown, chat tables and source files. `match` finds the entries by the content hash in the file index, then the source path written in the entry, then a source file name that only one entry has. `links` prints the shapes of a docx, pptx or xlsx and which shape each connector joins, in which direction. `add` builds the delivery.
- `add` only adds: when a line of the entry would change or be lost, nothing is written. A comment with the source file's hash marks what was added, so giving the same package again goes on with what is left.
- A source file that fits several entries or none is listed for the user to decide, never guessed. When the pictures, or the files to read, exceed `convert.image_limit`, the user is asked once whether to read all, some or none.
- What cannot be made out is written as illegible, and personal data of customers in a picture is left out, naming only the field.

## 3.24.0

Queries with Latin or numeric keywords search large libraries faster, a question and its answer in neighbouring chat messages are found together, and fast intake delivers several files in groups of up to 10. kb-note changes only the shared references and its version line.

Querying
- A keyword with Latin letters or digits is first tested as a plain substring, so files that do not contain it are skipped without running the whole-word pattern; with `--all`, a file that lacks any keyword is skipped at once. The hits are the same as before.
- In a chat record (messages that start with a time and a speaker), a message is matched and shown together with up to three messages before and after it. Other files keep their own blocks.
- `kbquery.py` deepens a shallow clone that shares no commit with the fetched default branch before judging it, so a checkout that is only behind is no longer reported as diverged and read from its old copy. The fetch accepts a non-fast-forward update of the remote-tracking ref. Usage events record `ahead`, `behind` and `deepened`.

Intake
- Fast intake of two or more items delivers them in groups of up to 10, with one commit per group; a single item is delivered as before. A stopped run has at most the current group to prepare again.
- `prep.py file-batch` gains `--fast`, which also writes the consolidation queue, the pending marks and the readme, and the item field `close_read`. Two items of one batch with the same content are reported, and one has to be dropped.
- `package.py preview` refuses new change-log lines that record no change, such as classes that did not trigger. Lines already in the library pass.

Version families and entity pages
- In tables, lists and ledgers, and in files whose short title names a ledger, statistics or a snapshot, a date names the issue: such files are not taken for versions of one another at intake or in health-check item 2. Version marks (V2, draft) still make a family.
- The generated related-files list of an entity page holds at most the 200 newest files, with a last line giving the total. Run `entity_pages.py <library root> --in-place` once to shorten existing pages; otherwise a page is shortened by the next delivery that changes its list.

## 3.23.3

kb-query and kb-note change only the shared settings reference and their version line, so the three skills keep one version.

Health check
- Item 3 no longer reports structured record pages (front matter `entity_id`, kept by `kbentity.py`) as missing a Table E row or an identity line.
- Item 5 no longer takes a year-month followed by 号 or 期 (a document number or issue) or a number whose year lies more than five years beyond the current year (an identifier) for a date in the file name.
- Item 9 reads `partitions.max` as the highest partition allowed: it reports only a Table A that ends above it, not one that ends below it. The settings reference says so.

Consolidation and intake
- The change log records only the triggered changes, one entry each: the item, its class, the old and new wording, the basis file and section, and the date. Trigger-class lines, classes that did not trigger and per-batch statistics stay in the reply or the round's notes and are never written into a library file.
- A revision note for a partition expansion has one line per change and does not list the tables or sections left unchanged.

## 3.23.2

kb-query and kb-note behave as before; their version lines move so the three skills keep one version.

Version families
- A date mark never starts inside a longer number. A title that ends in a year and month, such as Budget201001 or Budget201101, keeps that month, so the two are no longer taken for versions of one material: `prep.py` does not ask for `--distinct` for them, and health-check item 2 does not list them.

## 3.23.1

kb-query and kb-note change only their version line, so the three skills keep one version.

Mail person extraction
- An address is evidence of a shifted recipient list only through the name it carries most often in the library: seen at least twice, more often than any other name, and person-like (a known surname that matches the address). When the most frequent name is not person-like, as with a shared mailbox, a less frequent personal name no longer stands in for it, and the address gives no evidence; two names seen equally often give none either.
- When one line pairs an address with two names, only the pair that disagrees with the library is left out; the pair that agrees is still extracted.

## 3.23.0

Queries in a new session no longer wait for an index to be built, sources are ranked by how directly they answer, quick notes are always searched and answers open with the conclusion. Intake asks before filing what may be another version of a filed document, and the health check lists these version families.

Querying
- `KB_INDEX` has three settings. Unset or `auto`: an index already on the machine is used when it is usable (same structure version, covering at least nine in ten of the files to search) and refreshed incrementally; otherwise the files are searched directly and no cache is built, and the usage log records the index as `cold`. `1`: an index is built when there is none, as before. `0`: no index. `kbindex.py` adds `is_warm`, a read-only check that creates no folder or file.
- `kbquery.py` gains `--all` (every keyword must appear in the same hit block), `--max-files` and `--max-chars` (they override the file and character windows of `--mode`; a file count below 0 or a character count below 1 exits with code 2), and query events record `all`, `max_files` and `max_chars`. SKILL.md and query-policy.md search only through `kbquery.py`, never `kbfind.py ask` directly.
- Source files are ranked: secondary sources last; the rest by whether a hit block of the status card names the file (with or without its extension, by its complete name only, never by the beginning of a longer file name), then by the number of keyword groups matched (a file-name index line that names the file adds its keywords), keywords in the file name, keywords in the front matter, document date from newest (the first YYYY-MM-DD date field of the front matter; files without one come after) and the number of hit blocks. Files the status card names are marked "named in the status card", and a search with too many matching files suggests another keyword or `--all`.
- The quick-notes folder is searched on every query, not only when the rest of the library has no match. Matching notes are listed after the summary files and before the source files, marked as not yet filed and not checked, at most 3 notes with at most 2 hit blocks each, at L1 as well. "no match in the library" refers to the summary and source files only. Connector backends search quick notes every time too.

Answers
- kb-query step 4, rule 12: the first sentence gives the conclusion, and a factual question gets the shortest complete form; background and analysis follow when the user asks. A length, format or structure the user asks for is followed and kept for similar answers in the same conversation. The sourced draft of knowledge-workflow.md is for analyses, reports and plans; direct questions are answered as in step 4.

Intake
- `index_tool.py` finds version families (`family_key`): files of one partition, topic and type whose short names are equal once trailing version marks, dates and copy numbers are removed. Recurring material (daily, weekly and monthly reports, minutes and the like) keeps its dates and forms no family; years, year-months and issue numbers are kept. `check` prints a "File name: FAMILY" line for the other members of a family.
- `prep.py file` stops with exit code 3 at a version family when `--same-version` is not given, and lists the members. The next version of the same material takes that member's short name with `--same-version`; recurring material or a different document takes the new `--distinct` (not together with `--same-version`). `file-batch` checks the same, also between the items of one batch: two or more unmarked items of one family must be cut to one, and series items or different documents are marked `"distinct": true`. Placement decisions in the usage log record `family` and `distinct`.
- When the output check of `package.py preview` fails, the usage log records `check_errors`, counted by kind (missing_index, missing_readme, empty_file, not_utf8, not_md, forbidden_file, repo_file, folder, entity, other) and never by file name. A stop for sensitive-data candidates records `class_a_candidates`, a count only. `stages` adds `entity_ms`, `check_ms`, `related_ms`, `scan_ms` and `plan_ms` beside `write_ms` and `push_ms`.

Health check
- Check 2 of `lint.py` becomes "Version families": the number of families and of extra files, and the file names of each family (up to 10). It reports only and changes nothing.

Entities and quick notes
- Entity pages are built from facts and relations grouped by entity instead of a pass over every fact for each entity; the output is unchanged.
- kb-note task events record `result` (delivered or stopped) and `request`.

## 3.22.1

kb-query and kb-note change only their version line, so the three skills keep one version.

Mail person extraction
- `entity_email.py` treats a source as having a shifted recipient list only on evidence from personal pairings: the name an address carries at least twice elsewhere in the library counts only when its surname is known and matches the address. Shared mailboxes with several labels no longer mark a source as shifted.
- Two or more pairs that disagree with those pairings still skip the whole source and keep its task. A single disagreeing pair is left out of the candidates and the rest of the source is extracted; the summary reports it under `skipped` as `contradicting-pair`.

## 3.22.0

The usage log covers intake and consolidation the way it covers queries: scripts record their own counts, the assistant records the outcome and the user's request, and the user's reaction to a delivery is recorded as feedback.

Usage log
- `prep.py scan` and `scan-batch` record file kinds by extension, the outcome of each item (converted, text, convert_fallback, manual, cleanup_failed, duplicate, not_found) and up to 10 conversion failure reasons; `file` and `file-batch` record placement decisions (new files and next versions), items per partition and how many items were sent back to decide again.
- `package.py` preview and delivery record new files, new versions and old copies only archived; `lint.py` records the first count of each check and whether every topic file was checked; `consolidate.py list` records the queue size and the rows listed.
- `consolidate.py` accepts `--library <library root>` (before or after the subcommand), so runs on work-folder copies of the queue are recorded too.
- Task events take optional `result` (delivered, partial, stopped, nothing_to_do), `request` (the user's words) and, for consolidation, quick-note filing and person fill-in, `proposed`, `accepted`, `modified`, `rejected` and `conflicts`; counts must be non-negative integers.
- Feedback gains the type `revert` (undo or put back a delivery), and its `ref_seq` may point to a task. kb-ingest records feedback on a new message about the previous delivery or report, including changes asked for at a preview.
- A record made without a session ID inherits the session last used in the same spool within 6 hours and carries `session_inherited: true`; after that it is still `unknown`.

## 3.21.0

Queries are tiered with output budgets and a session freshness check, entities are stored as structured, time-bound records, and person facts can be added from non-mail sources after confirmation.

Querying
- `kbquery.py` is the query entrypoint: it checks freshness once per conversation (`--session`), optionally reads entities, and searches in tiers (`--mode L1` to `L4`) with soft file and character budgets; truncated output lists what was left out and how to read it.
- On a branch with no commits of its own and a clean working tree (a cloud session branch), `kbquery.py` switches to the default branch before reading. A branch with its own commits or a dirty tree is left as it is, and the answer says the library may not be current.
- `_kb.json` `query.secondary` lists file-name prefixes of bulky secondary sources (for example exported chat logs). Their files are still searched but listed after every other source file; `--include-secondary` turns this off for questions about who said what or when.
- An optional, rebuildable full-text index outside the repository narrows candidate files; a missing or broken index falls back to direct file search. Short wordings skip the index.
- Read-only connectors and local queries share one evidence policy and a four-state coverage check; empty search results never prove absence.
- A partial answer about a confirmed person ends with one offer to fill in that person's record.

Entities
- Entities have library-namespaced IDs; facts and relations carry validity intervals, exact source locators and version-bound supports. Per-entity views and a catalog are rebuilt from the authoritative state; `kbentity.py` integrates, applies, rolls back, reconciles, merges and checks them with hash guards and checkpoints.
- Identities (new people, candidates, identity decisions) come from mail sources only, where names come with addresses that can be checked. `entity_email.py` pairs names with addresses; `kbentity.py retire-non-email` drops review tasks of non-mail sources.
- New kb-ingest mode "Person fill-in" ("fill in person", "complete person record"): facts and relations about people whose identity is already confirmed (role, team, reporting line, responsibilities) can come from any source kind. Each item is shown with its source and written only after the user confirms it in that conversation; integrate refuses a non-mail batch without `user_confirmed: true`, with candidates or identity decisions, or naming an unconfirmed entity.
- Entity candidate tasks continue when the ordinary consolidation queue is empty; a source task is cleared only after a full semantic review of that source version.

Delivery and sync
- `kbgit.py commit` fetches the default branch and rebases onto it instead of `git pull --rebase`. A push rejected because another session pushed first is retried up to 6 times with a short random wait; a final failure prints `push failure kind: rejected|network|other`.
- `package.py preview` skips line counts for files over 2 MB.
- `index_tool.py write` also updates an entry count written as "Current entries:".
- The entity records folder name defaults to the configured name (`entity_records_dir`) in every script.

Usage log
- With `_kb.json` `usage_log.enabled` true, the scripts and the assistant record runs, answers, feedback and tasks, and push them to an orphan branch of the library repository (`usage_log.branch`, default `kb-usage-log`) without touching the working tree or the default branch. Sessions are stored as hashes; recording errors never change a script's result.

Repository
- The READMEs end with a Feedback section giving the maintainer's feedback address. The sensitive-data scanner allows that one full address (PUBLIC_ADDRESSES) and still reports every other e-mail address. walkwithedi/edi-lab#206.

## 3.8.0

- All three skills support Claude Code and Codex with the same workflows and confirmation points. Explicit skill loading, cloud uploads, credentials and separately configured schedules are documented so a missing host capability is reported rather than assumed.
- `kbdoctor.py` checks Python 3.9+, Git, library configuration and optional PDF tools without changing files, accessing the network or testing push permissions.
- Initialization includes an AGENTS.md entrypoint that reads the single registry in CLAUDE.md and loads skills from `.agents/skills/`.
- Git rebase conflict detection and abort handling work in linked worktrees as well as ordinary checkouts.
- Unsupported local-folder libraries point to ask-local-files.
- Checks isolate test repositories from Git hook environment variables so linked-worktree tests also run during a commit.

## 3.5.0

Searches rank files by their names, read the file index line by line, and writing tasks look up the occasion behind the text.

- `kbfind.py ask` matches the file index line by line and prints only the matching lines, also when its entries are not separated by blank lines.
- Source files are ordered: files the status card or index name first, then files with a keyword in their name, then in their front matter, then by keywords and blocks matched. A file whose name holds a keyword is listed even when its body does not, with its opening block.
- Beyond the display limit, files with a keyword in their name are listed apart (up to 30); when more than 30 files hit, the output suggests adding a keyword for the subject or occasion, or using `--all`.
- A wording shaped like a library file name (`<partition>_<topic>_<type>_<short title>`) also searches its short title, so a file is found after its partition or topic was renamed.
- kb-query writing tasks also search the occasion behind the text (the meeting, assignment, project or trip) by its subject words, not only by the category of the request. When every hit is incidental, the keyword is retried like a search that found nothing, preferring subject, people or occasion words. A file name the user gives is searched by its short title.

## 3.4.1

- `kbgit.py sync` in a shallow clone: when the fetched default branch shares no commit with the local branch, it deepens the fetch in steps (500 commits, at most 10 times) until they connect, then judges behind, ahead or diverged as before. A local branch that is only behind now fast-forwards instead of being reported as diverged; if they still do not connect, it is treated as diverged. No commit is reset or dropped.

## 3.4.0

An explicit request to file can serve as the confirmation, missing dates are asked for before writing, and consolidation can run on a schedule.

- `_kb.json` intake key `confirm`: `ask` (default, unchanged) or `command`. With `command`, an explicit request to file ("intake", "file this") is the confirmation of a fast intake when the library is clear and the material makes one batch, so the item is written and pushed without a question; material that makes more than one batch still gets the batch plan first.
- Missing dates: when params ask for a date and neither the material nor the conversation gives one, fast and full intake ask once before writing (including "Not known, leave it empty"), record the answer with the note params use for a date not taken from the material, and never fill one in; each item still makes one commit.
- Scheduled consolidation ("scheduled consolidation", "定时整合"): a scheduled task runs consolidation unattended and never asks. An empty queue makes no commit and no notification. At most `intake.scheduled_rounds` rounds (default 3), one commit each. Changes are accepted, except that a change the evidence check flags becomes an open item instead of reaching the status card, and disputed items stay open items. A failed sync, conflict, push or check stops the run where it is, with no drop-local and no force push. When files were consolidated or the run failed, one push notification gives the library, file counts, change counts with status-card item names, commit short hashes and the failure.
- kbconf.py checks `intake.confirm` (`ask` or `command`) and `intake.scheduled_rounds` (a positive integer).
- The Chinese description of kb-ingest names 「定时整合」.

## 3.3.0

Citations can be given on request, and writing tasks are checked against the library.

- Registry preference `preferences.citations`: `always` (default, unchanged: every fact names its basis file) or `on_request`. With `on_request`, kb-query answers as plain statements: no basis files, no library label, no consolidation reminder and no words about knowledge bases, searching or sources. Nothing found is stated as no record; general knowledge goes in a separate paragraph. When sources disagree, the current value comes first, then one sentence with the other version and its date. Unconsolidated files, answer snapshots and git history get no notice of their own; quick notes are marked unconfirmed. Asked where something came from, kb-query lists the full basis file names for each statement of the previous answer, searching again only when the earlier results are no longer in the conversation.
- kb-query also runs before a writing task (trim, polish, draft, translate, reply) whose content falls in a library's scope: it searches the names, terms, numbers and dates, does the task as asked without changing the meaning, and lists anything that differs from the records in a closing "to check" section.
- kb-note: an answer snapshot of an answer given without basis lines records the basis files from that answer's search.
- kbconf.py rejects any `preferences.citations` value other than `always` or `on_request`.

## 3.2.0

Reads stay in the local checkout and only writes reach the remote; the mechanical steps run as scripts.

- Sync and commit (scripts/kbgit.py, in every skill): sync finds the remote's default branch (git ls-remote --symref origin HEAD, else main), switches a checkout on another branch to it when no tracked file has uncommitted changes and the branch holds no commits of its own, fetches and fast-forwards; kb-query falls back to the local copy and says it may not be current, the writing skills stop. commit stages only the paths of the round, refuses repository files and anything else staged, commits as the identity the repository instructions name, drops assistant trailers, scans for class-A data when sensitivity is on, rebases and pushes to the default branch only, retries network errors and pulls again when another session pushed first. A rebase conflict keeps the commit local; drop-local resets to the remote after the user confirms.
- When to sync: kb-query before the first read of a conversation and when the user asks for the latest state; kb-ingest at the start of every task (a health check read-only); kb-note inside note.py save, which writes nothing when the sync stops.
- kb-query (scripts/kbfind.py, now shared with kb-ingest): ask searches the whole library in one call, adding the spec's Table B and Table E forms of each keyword, and prints only matching blocks; history lists the versions of a file and the commits where a wording appeared or vanished.
- kb-note: note.py save names, writes, commits and pushes a note in one call and reports the backlog.
- kb-ingest reads less: kbconf.py spec prints the spec without its revision notes (their line ranges are named) and lists the tables found by title; the status card and change log are read as matching blocks (kbfind.py toc and find), not whole. Table titles are found by position and length, with punctuation inside brackets allowed.
- kb-ingest scripts: prep.py scan-batch and file-batch file a batch in two calls; meta.py apply writes confirmed term fixes and masks at once; card_patch.py changes summary files item by item and checks the result; package.py preview --confirmed --commit delivers, commits and pushes; lint.py runs the health check in one call; entity_pages.py keeps the related-files list of each entity page between its markers.
- kbconf.py scan-a lists class-A candidates (ID, card and account numbers, unmasked passwords and codes), starred.
- The Google Drive backend and its archive scripts are removed; the registry accepts only github libraries.

## 2.3.0

First release of repo-wiki: the skills, setup and documentation for a library kept in a private GitHub repository and used from Claude Code.

- Init sets up a new library in a checked-out repository: it takes the repository from the origin remote, accepts a root that holds only README.md, CLAUDE.md, AGENTS.md, dot files and non-Markdown files, creates no empty folders, writes the registry and the instructions line as one block into the repository's CLAUDE.md (one repository holds one library), reminds you that the repository must be private, and commits and pushes once.
- Every delivery round (intake batch, quick note, consolidation, filing quick notes) is one commit with its run log, pushed to the default branch after a rebase; it counts as done only when the push succeeded. No branches, pull requests or force-pushes.
- A new version overwrites the old one in place; there is no archive folder, and archive mode is declined. Earlier versions come from git history, cited by commit date and short hash.
- Searches, reads and health checks skip README.md, CLAUDE.md, AGENTS.md and dot files.
