# Changelog

Releases follow the "Version:" line of the three SKILL.md files; merging a version change to main publishes v<version> (.github/workflows/release.yml).

## 3.21.0

Entities and people get structured records, queries run in levels with a local index, an optional usage log records runs and answers, and pushes survive concurrent fetches and busy remotes.

Query
- `kbquery.py` answers in levels: an optional local full-text index (`kbindex.py`, enabled explicitly, rebuilt per changed file) and a bounded candidate retriever with an incremental cache; output stays within a soft budget and reports what was cut.
- A shared task and delivery protocol separates facts, observations from the input, inferences, general knowledge and advice. Sourced deliverables carry a knowledge appendix with source versions and locations; a derived answer never becomes an independent source.
- Read-only GitHub connectors and local checkouts follow one evidence policy; when a host cannot write, kb-note and kb-ingest return an unsaved draft and never claim a save.
- `_kb.json` may list `query.secondary` file-name prefixes: those sources are still searched but ranked after all others, and the output counts the hits moved down. `--include-secondary` turns this off for questions about who said what and when, or when other sources do not answer.
- On a clean session branch with no commits of its own, a query first switches to the default branch and checks freshness; a branch with its own commits or changes is left as it is.

Entities and people
- Identities, time-bound facts, source support and merge redirects are stored as structured records, with per-entity relation views. Intake registers candidates and integration tasks automatically; a source task clears only after its version was fully reviewed.
- Identity extraction covers mail sources only (`.eml`/`.msg` originals, or a sender table at the top): `entity_email.py` pairs "name <address>" on one line and uses the address as the verified identifier, skipping shared mailboxes and pairs whose address does not match the surname. `kbentity.py retire-non-email` drops review tasks of non-mail sources.
- Person fill-in mode in kb-ingest ("fill in person", "complete person record"): facts and relations (role, department, reporting line, responsibilities) about people whose identity is already confirmed may come from any source kind, each written only after the user confirms it in the conversation; such batches carry `user_confirmed: true`, and integration refuses non-mail batches without it, with candidates, or pointing at unconfirmed entities. kb-query offers this once after a partial answer about a person.
- Migration and delivery use hash guards, checkpoints, resumable batches and safe rollback.

Usage log
- When `_kb.json` sets `usage_log.enabled` to true, scripts and the assistant record runs, answers, follow-up feedback and tasks. Records are spooled outside the working tree and pushed to an orphan branch of the library repository (`usage_log.branch`, default `kb-usage-log`) without touching the working tree, HEAD or the default branch. Session IDs are stored only as hashes; logging errors never change a script's result. Off by default; skipped on platforms without `fcntl`.

Git and delivery
- `kbgit.py commit` fetches the default branch into `origin/<branch>` and rebases onto that ref instead of running `git pull --rebase`, so a concurrent fetch writing `.git/FETCH_HEAD` (such as the background usage-log push) can no longer break the rebase or point it at the wrong branch. The usage-log fetch itself uses `--no-write-fetch-head` where git supports it.
- A push rejected because another session pushed first is retried up to 6 times with a short random wait; a final failure prints `push failure kind: rejected|network|other`.
- `package.py` preview skips line counts for files over 2 MB.
- `index_tool.py write` also updates the entry count on "Current entries:" lines.

Documentation
- The READMEs end with a Feedback section giving the maintainer's feedback address. The sensitive-data scanner allows that one full address (PUBLIC_ADDRESSES) and still reports every other e-mail address.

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
