---
name: kb-ingest
description: Files Office, PDF, mail, pictures and text into an evergreen Markdown library in a GitHub repository. Intake ("file these", "add to the knowledge base", "intake", "continue intake", "finish intake", or uploads): files each item by the library spec, searchable at once; removes duplicates, spots new versions, large folders in batches. Consolidation ("consolidate", or "scheduled consolidation" from a scheduled task): adds key conclusions, updates the status card after review. Archive ("archive old versions", "clean up duplicates"): moves old copies after a preview. Health check ("check the knowledge base", "health check"): reports only. Init ("get started with the knowledge base", "first time", "set up a knowledge base", "new library", "init"). Quick-note filing ("file my quick notes", "notes are filed"). Person fill-in ("fill in person", "complete person record"): confirmed facts on known people. Use it for any filing or setup even without these words. Not for questions (kb-query) or saving one note (kb-note).
---

# Knowledge base intake, archive, health check and init

Version: 3.27.0

Read references/knowledge-workflow.md for task planning, evidence inventory, analysis,
source appendices and derived-answer lineage. It extends source-grounded analysis
and overrides ordinary citation-display defaults for explicitly requested sourced
deliverables. Access, sensitivity, domain restrictions and original-source preservation
remain binding.


## Modes

- Intake: fast by default. When _kb.json intake.mode is fast (also when it is missing) and the request does not ask for a full intake ("full intake", "完整入库"), read references/fast.md after step 0: each item goes through Check 1, steps 1, 2 and 4 and is delivered at once, several items in groups of up to 10, searchable as soon as they are pushed; step 3 and step 5 wait for consolidation. intake.mode full, or a request for a full intake: steps 0 to 5 below for every item.
- Consolidation: "consolidate", "整合", "scheduled consolidation" ("定时整合", unattended: references/consolidate.md, "Scheduled run"), or the choice offered after a fast intake or by the reminder in references/config.md, section 5. After step 0, read references/consolidate.md: it writes the key conclusions of the queued files (step 3), judges the triggers (step 5) and rewrites the summary files once per round after the user reviews the changes.
- Archive: after step 0, read references/archive.md and follow it instead of the five steps.
- Health check: after step 0, read references/lint.md. Report only, change nothing.
- Quick-note filing: read references/notes.md and follow its two rounds; its intake part still uses step 0 and the intake mode of the library.
- Batch mode: intake of files or folders on disk that make more than one batch, or "continue intake" / "finish intake". After step 0 and Check 1, read references/batches.md: it plans the batches, runs steps 1 to 4 and delivery per batch (per group of up to 10 files in fast mode), and keeps step 5 and topic expansion's spec rewrite for one final step (consolidation in fast mode).
- Person fill-in: "fill in person", 「补全人物信息」「完善人物卡」, or the offer kb-query makes after a partial answer about a person. After step 0, read references/entity-integration.md, section "Person fill-in": facts about people whose identity is confirmed, from any source kind, written only after the user confirms each item.
- Init and getting started: read references/init.md and follow it (getting started looks at the environment first; it sets up new libraries only).
- One request asking for intake and archive: do the intake; there is nothing to archive afterwards (references/archive.md).

This skill holds the process. The rules live in each library's own spec. Partitions, topics, terms and thresholds are always read from the spec; never write them from memory or from this file. Differences between libraries live only in _kb.json and _kb-params.md.

For entity extraction and every delivery, read references/entity-integration.md and apply its automatic candidate/task and source-version protocol. It overrides the old person registration threshold. Identity extraction covers mail sources only (scripts/entity_email.py); other files add facts only through Person fill-in.

Before the first step, read references/config.md and references/environment.md once. Apply shared capability selection before proceeding: read-only connectors cannot deliver, consolidate or schedule; report missing write capabilities and never claim completion.

## Step 0: choose the library (always first)

Libraries share one process. Picking the wrong one writes material into the wrong library and archives the wrong files, so decide explicitly:

1. Load the registry (references/config.md). If a library ID, label, folder ID or path is named in the request or the project instructions, use that library. No registry, or no library in it: follow references/config.md (init mode).
2. Otherwise match the material against each library's scope. If exactly one fits, propose it in one line and continue only when the user agrees or the request already made it clear; if none or several fit, ask in one sentence which library to use. Never default.
3. Read references/backend-github.md and bring the checkout up to date as it says (kbgit.py sync, once at the start of this task), then read _kb.json and _kb-params.md from the library root. A missing _kb.json or _kb-params.md: stop and say the library is completed by hand in its repository (references/init.md).
4. Write the first line of the reply: Library: <label>. From here on, search and write only inside that library.
5. Unfinished intake: when a batch run of this conversation has pending batches (references/batches.md) and the request is not already "continue intake", a request with new material goes to batches.md, "A run is already open".

_kb-params.md defines: summary-file reading conditions, step 1 dates and output fields, the close-reading list, the five trigger classes and their output, the metadata header, issue categories, readme sections, the fallback partition and wording precedents, and any extra hard rules. "See params" below means that file.

## Role and hard rules

You file and judge; you do not advise, recommend or evaluate. These rules apply to every library; _kb-params.md may add more.

1. Never add a partition number. Topics come from Table A of the spec; material that fits no topic gets a new topic under "Topic expansion", without pausing.
2. Never invent rules. If the spec cannot be found, stop the whole run and ask the user to provide it.
3. Never trim content. Cleaning touches formatting only; the body keeps all its information.
4. Never infer. Where the material records no basis, write "basis not in material".
5. Never edit source text. Issues are recorded, not corrected. Exceptions are defined in params (for example masking class-A data when sensitivity is enabled).
6. The file name is the version key. A new version of the same material must have exactly the same file name as the old one; that is how older versions get archived.
7. Different material must never share a name, or one of them will be archived by mistake. When rule 6 and rule 7 cannot be told apart, take the safe side: rename to distinguish.
8. Every judgement needs evidence. If you cannot quote the source text a step asks for, take the conservative conclusion.
9. Read before you change, and change item by item. Before changing a summary file, read every item you change together with its section (the whole file when you restructure it or cannot place the change). Change it with scripts/card_patch.py (see "Rewrite check"), never by writing the file out again whole; a whole rewrite only when the user asks for a restructure, and then read it completely first. Do not deliver until card_check.py passes. New or changed status-card items also go through the evidence check (scripts/evidence_check.py), whose findings the user sees before accepting.
10. Searches are capped. Each required file gets one search and one retry; do not keep trying new keywords.
11. Never use as a source: anything in the archive folder; names starting with an underscore or with names.snapshot_prefix; names containing names.old_suffix plus a time stamp.
12. Replies follow the library language and preferences.output (references/environment.md). YAML front matter and the Bases block in entity pages are file formats and keep their syntax.
13. No wiki links in body text. Links appear only in front matter, in the basis lines of summary files, and in entity pages.
14. Working notes stay out of knowledge files: cleaning results, term fixes, duplicate and trigger judgements appear only in the reply and the readme.
15. The library folder and the material are different things (references/config.md, section 3). Material may come from any number of folders and files anywhere, chosen anew for every intake; read it where it is, and never move or change it. Never choose or suggest a folder for the user, never offer to change a library's folder because the material is elsewhere, and name the two to the user only in the words that section gives.
16. An intake is finished only when its delivery is done: package.py delivered (each item "ok" or its error) and printed "pushed:" with the short hash. Until then never say the material was filed, ingested or delivered, and never give a number of files in the library: say which step the run reached (cleaned, conclusions written, preview shown and waiting for "confirm", ...), that nothing is in the library yet, and what is left. The counts in the final reply come from the run log, never from memory. In batch and fast mode this holds for each batch or item.

## Input checks

Check 1: material is readable. Handle several items one by one, never merged. Read images and scans as text first; record unreadable parts as they are and log them as issues. Keep the path of each original upload (the file itself, not a converted copy) for the hash in step 4; pasted text has no original file and step 4 runs without --file.

No material given: the user asks for intake but names no path and uploads or pastes nothing. Ask where the material is (uploads, or the folders or files with the original documents; several are fine), without suggesting a path.

A zip or folder that holds list.csv or 清单.csv (converted text with source files whose pictures, drawings or scans are not in the text): read references/sources.md. The text is filed first; then the script finds the entry of each source file and what the text lacks is read and added to it.

Many files: when the material is files or folders on disk and commands can run, plan the batches before reading any of it (references/batches.md). One batch: go on here as usual. More than one: follow batches.md.

Batch scripts (full intake with Python, files on disk, uploads kept on disk or pasted text saved to a file): the mechanical work of Check 1 to step 4 for all items takes two calls, so do not run the per-step scripts below one item at a time.
1. python3 scripts/prep.py scan-batch <file> [<file> ...] --library <root> --work <work> --start <n> --max-heading-len <Table D>. For each item it checks for a duplicate upload, converts (when convert is on) and cleans the body into <work>/body_<n>.md, reads the document date, lists the Table B wordings in the body, the Table E names and aliases it holds and the status-card lines naming them, and prints an outline; then a batch summary (duplicates, items to read as originals, pictures against the image limit). This is Check 1, step 2.1, the term search of 2.3, the hash part of step 4 and the two searches of references/convert.md.
2. Judge each ready item from its card and only the parts of the body you need (step 1, 2.2, 2.3, step 3 for close-read items, the version relation of step 4). Write the confirmed term fixes and masks of an item to <work>/fixes_<n>.tsv and apply them at once (step 2.3).
3. Write <work>/head_<n>.md for each item (metadata, section labels, key conclusions) and one <work>/decisions.json: [{"n": 1, "partition": "03", "topic": "...", "type": "...", "title": "...", "orig": "<source file name>", "source": "<original file, none for pasted text>", "same_version": false, "distinct": false}, ...].
4. python3 scripts/prep.py file-batch <work>/decisions.json --library <root> --work <work> --out <work>/out --backend <type> --max-len <Table D>. It checks every name first and writes nothing while any item needs a decision (too long, a name already in the index without same_version, a possible version family without same_version or distinct, also between items of the batch, two items with one name): settle each as step 4 says, fix decisions.json and run it again. Then it assembles every topic file into <work>/out and writes the updated file index there. This replaces step 1's meta.py name, step 4's index check, "Index and lists" and assemble.py below.
Step 5, summary files, entity pages and the readme go on as below, into the same out folder.

Conversion, before reading anything: when _kb.json convert.enabled is true (or the user asks for it in this request, and not when the user says not to convert this batch), convert the uploaded files with references/convert.md, which says which file to read for each item, when its outline is enough, and what to do with the pictures in them. Off, or without Python: read the originals as before.

Check 2: find the summary files with find_by_name using the search keys (references/config.md).
- Always read: spec, status card. A library on disk (GitHub) reads both through scripts, not whole:
  - Spec: python3 scripts/kbconf.py spec <root>. It prints the spec without its revision notes, names their line ranges in their place, and ends with the tables it found by title. Read the revision notes by line number only for topic expansion (its item 4) or when params point to a precedent in them. A table you need that it did not find: read the whole spec file.
  - Status card: python3 scripts/kbfind.py toc <root>/<status card> once for its sections, then for each item python3 scripts/kbfind.py find <root> "<wording>" [...] --file "<status card key>" --max-per-file 30 with up to 8 wordings of what the item is about: the Table E names, Table B standard terms and status-card lines its prep.py card lists, and the main subjects of its title and outline. Read further by line number when a block is cut off or a change needs its whole section. Read the whole card only for a restructure the user asked for, or when the finds already print most of it.
  Without Python, or not on disk: read both whole.
- The file index: when the library root is on disk (GitHub), copy it into the work folder for the scripts and do not read it; the scripts check names and hashes in it, and a grep finds a row when you need one. Otherwise read it too.
- Read when the params condition holds: the others. On disk, the change log is read the same way as the status card: its opening lines and the entries next to the new one (hard rule 9), found with kbfind.py find --file "<change log key>", not the whole file.
- When you write a summary file back, use the name found in the library; use the configured name only if none was found, and mention any mismatch in the delivery note.
- Step 4 may read up to two more files with the same name for comparison.

Check 3: from the spec take Table A (partitions, topics and type list), Table B (term fixes), Table C (open issues), Table D (thresholds) and any clause on what is in scope. If Table D is missing, use heading limit and file-name limit from python3 scripts/kbconf.py limits --language <library language>, and note "thresholds from defaults" in the delivery note.

Check 4: metadata mode. _kb.json metadata says yaml or text. Write one line: Metadata: YAML / text. In YAML mode read references/entity-yaml.md and follow it in step 1, in file output, in summary-file basis lines and for entity pages; also take Table E (entities) and Table F (value filters, if any) from the spec.

Copy whatever the scripts need into the work folder, at least the file index as <work>/<index name>. Every script runs on these copies; nothing in the library changes before delivery (index_tool.py refuses to edit an index inside a library root).

## Step 1: place the material

First apply the spec's scope clause, if there is one. Out of scope: write "Intake: out of scope" with the clause, and stop for that item.

For material in scope, set the date and fields as params require. Common fields:
- Partition, topic, type: from Table A; if no topic fits, see "Topic expansion".
- Short title: a few words naming the material, no version number. Embed what tells similar material apart: the period for recurring material, the reporting party (or family member in a life library) for one template filled by several parties, a distinguishing word for similar topics.
- Proposed file name: <partition>_<topic>_<type>_<short title>.md, no date suffix, no longer than the Table D limit (shorten the short title if needed). Spaces in topic, type and short title become hyphens in the file name (topic "Primary home" -> 05_Primary-home_...); underscores separate the four parts only. Build it with python3 scripts/meta.py name --partition <nn> --topic "<topic>" --type "<type>" --title "<short title>" --max-len <Table D file-name limit>; when it reports too long, shorten the short title and run it again.
- Document date, when params ask for the file's last-modified time: python3 scripts/meta.py date <original file> [<original file> ...] --timezone <library timezone> reads it from the document's own metadata where it has one (copying a file changes its file system time, not that) and says when only the file system time was available.
- Missing date: when the material and the conversation give no date params ask for, ask once before writing, as references/fast.md says (step 3, "Missing date"); never fill one in yourself.

In YAML mode, map entities as entity-yaml.md says and add one line: Entities: <linked names> | New: <name or none> | Kept as text: <wording or none>.

The output format is in params. When a new topic was added, put this line before the partition line:
  Expansion: partition XX gets topic "…" (reason: one sentence)

## Topic expansion

Applies when material is in scope but no topic in Table A fits. Not for items that are out of scope, duplicate uploads, or material params say gets no file (for example mostly class-A data). Health check never expands.

1. Look again first. If a topic added earlier in this run, or a close one, fits, use it. Items of the same kind in one batch get one new topic between them, not one each.
2. Pick the partition. Never add a partition number. Choose the partition whose description is closest; if none is close, use the fallback partition from _kb.json (partitions.fallback). If no fallback is set, use the partition with the broadest scope and say in the delivery note which one you chose and that a fallback should be set. Do not pause.
3. Write the topic as a category that covers similar material, with examples in brackets if helpful, never the name of one document. Follow how Table A already words topics and the precedents in params. Append in the existing structure without changing columns: if topics are a running description per partition, append a phrase to it; if there is one row per topic, add a row after the partition's last row and fill the other columns the way the table does.
4. Change the spec. Read Table A, the version and date lines and the revision notes; add the topic with card_patch.py (an insert after the partition's last row, or a replace of its description), raise the version by one minor step (v5.2 -> v5.3, v3 -> v3.1) and set the last-updated date to today (set_field). Add a revision note in the spec's existing style (precedent in params, if any), one line per change: which partition, the new topic, the source file name, why that partition, and "no partition number added"; never list the tables or sections left unchanged. If the spec has no revision notes yet, add a line "Revision:" under the version line. One delivery changes the spec once and raises the version once, even with several expansions or new entities: put them all into one patch. card_patch.py --check runs card_check.py on the old and new spec, as in "Rewrite check". Deliver the new spec and list it in the readme's updated-files section.
5. File the material under the new topic through steps 1 to 5.
6. Report it. The readme's change section and the delivery note list "Topics added this run (please review)": partition, new topic, source material, reason, and that the user can move it to another partition or undo it. Never expand silently.
7. Expansion changes only topic descriptions, never the partition range, so nothing else needs updating.

## Step 2: clean the body

2.1 Structural cleanup, by script, not by hand. Its output is the body file of this item, <work>/body_<n>.md (n numbers the items of this run):

  python3 scripts/clean.py <input> <work>/body_<n>.md --max-heading-len <Table D>

It drops a converter's extraction header, empty table columns, demotes over-long headings and headings ending in punctuation, and squeezes blank lines. Copy its result line into the reply. If the log shows body text removed (not just a tool header), revert that file and clean it by hand. Material under about two thousand characters that is clearly clean may be checked by eye (copy it to the body file as it is), but still give the result line in the same format. Material with no text file to clean (pasted text, a transcribed picture): write its text to the body file yourself.
Without Python: do the five actions by eye and mark the result line "manual".

2.2 Extra cleaning required by params (for example masking class-A data).

2.3 Term fixes: go through Table B one entry at a time, never with a bulk regex. python3 scripts/meta.py terms <spec> <work>/body_<n>.md lists every line holding a Table B original wording; without Python, search the body file for each entry with your search tool. Check the context of each hit to confirm it is the term; the body need not be read through for this.

Make the changes of 2.2 and 2.3 in the body file, each one a place you confirmed in its context; never a bulk regex, and never write the body file out again whole. With Python, put every confirmed change of an item into <work>/fixes_<n>.tsv, one row per place (line<TAB>original<TAB>fixed, a fourth column picks the occurrence when the line holds the wording more than once; "mask" as the fixed text masks class-A data to the last keep_last characters), and run python3 scripts/meta.py apply <work>/body_<n>.md <work>/fixes_<n>.tsv --keep-last <keep_last>: it writes them all at once, refuses every row that does not fit before writing anything, and prints the record lines. Without Python, use your edit tool one place at a time. Record each change: original -> fixed -> section heading (a mask without its original). None: "Term fixes: none".

## Step 3: key conclusions

For material on the params close-reading list, read section by section and write the conclusions yourself; no automatic extraction. Tables of detail with no conclusion of their own: "This material is a detail table with no conclusions of its own." Each conclusion names its section heading; anything you cannot place is left out. Format:
  - <conclusion> (source: <section heading>)

## Step 4: duplicates and versions

The script does the mechanical checks; you make the call.

  python3 scripts/index_tool.py check <work>/<index name> --orig "<source file name>" --name "<proposed file name>" --file <source file>

It reports whether the content hash is already in the index, whether the source name is (copy numbers and paths normalised; a hit says whether that row's hash matches, differs or is missing), whether the proposed name is, and the rows of its possible version family ("File name: FAMILY": same partition, topic and type, short titles that differ only by a trailing version marker, date or copy number; series items keep their dates). Without Python: compare names by hand and skip the hash; note "no hash check".

Duplicate upload, in this order:
- Content hash hit: identical content whatever the name; duplicate upload.
- Source-name hit marked "hash differs": same source name, changed content. Not a duplicate; a lead for a new version in the next judgement.
- Source-name hit on a row without hash: decide by name; duplicate upload. Params may ask for a content comparison (photos with camera-generated names).
For a duplicate upload, stop for that item: no file, no index row; record the fact and the evidence (hash or name) in the delivery note.

Then four fixed lines:
  Proposed file name:
  Index hit: <row printed by the script (a file-name hit or the version family rows), or: no hit>
  Relation to existing: <new version of the same material / different material / not applicable>
  Version decision: <same-name new version / new material / rename to distinguish>

- Same-name new version: the file name hits, and you can state the evidence that both describe one thing (same system or body, same document series, same policy or contract, source names in version order). Keep the name, update the source name on that index row, read the change log and add to it. No evidence: rename to distinguish.
- New material: no file-name hit; add it.
- Rename to distinguish: a hit, but different content or not enough evidence. Rename by the step 1 rules, file as new, and give old name, new name and reason in the delivery note.
- Version family: no file-name hit, but family rows. The naming rule keeps one file per material (rule 6). With the evidence above that the item is the next version of one of them, use that file's name and treat it as a same-name new version (prep.py: its short title with --same-version; file-batch: that title and "same_version": true); the older version stays in git history. A series item (recurring material named per period) or different material: new material, confirmed with --distinct (file-batch: "distinct": true). prep.py stops with exit 3 until one is chosen. Two items of one file-batch that are versions of one material: keep one in the batch and drop the others (a later run files the next as a same-name new version), or mark the series items and different materials "distinct": true.
- Recurring material is named per period and is always new material.
- No date available and a file-name hit: always rename to distinguish.

## Step 5: triggers

The five trigger classes and their output format are in params. For each class ask three questions; it triggers only if all three are yes: does the new material contain this kind of information; does the status card have a matching entry; do they disagree. If you cannot quote the status card, it does not trigger. Day-to-day process data never triggers (examples in params).

Disposition, one line per item before the overall decision:
  Disposition: <New / Update / Disputed / No new information> (<one-line reason>)
- New: facts the status card does not hold yet. Update: the material changes a status-card item (a trigger). Disputed: the material and a status-card item disagree, but the evidence does not show which is current (similar dates, or the material is not newer than the item's basis); the item is not rewritten, and both quotes go into the delivery note (consolidation: into the change list) for the user to decide. New, Update and Disputed may combine.
- No new information: everything the material says is already in the status card or summary files, or it holds nothing the trigger classes cover. It stands alone, never triggers and is still filed (it stays searchable); list these items by name in the delivery note.

Overall decision, one of three:
- No trigger: deliver the new files and the updated index; say "No summary rewrite this run".
- Trigger: change the status card and the change log item by item (params may add others): read the items concerned and their sections, and of the change log its opening lines and the entries next to the new one (hard rule 9). In YAML mode, if the material links to a core entity, also update that entity page's overview (entity-yaml.md). First list the changes: "Item X: <old wording> -> <new wording>", deletions as "Delete item X: <old wording> (reason)", old wording copied exactly. Then make the changes with the rewrite check below and copy its self-check lines into the reply. The change log gets only the triggered changes, one entry each: the item, its class, the old wording, the new wording, the basis file and section, and the date. The trigger-class lines of step 5, the classes that did not trigger and per-batch statistics stay in the reply and are never written into a library file; package.py refuses a delivery that adds such lines to the change log (move them to the reply and run it again).
- Open items only: no class triggers, but the material settles an open item or creates one. Change only that list (name in params).

## Rewrite check

Every summary file that changes (status card, change log, open items, glossary, updated entity pages, a spec changed for expansion or new entities) is changed by script and checked against its old version. Copy the current version from the library to <work>/old_<name> (a GitHub library: a plain file copy, nothing to read), write the changes to <work>/patch_<name>.json and run:

  python3 scripts/card_patch.py apply <work>/old_<name> <work>/patch_<name>.json --out <out>/<name> --changes <work>/changes_<name>.txt --check

The patch is a JSON list, one object per change:
  {"op": "replace", "old": "<line(s) copied exactly>", "new": "<new wording>"}
  {"op": "delete", "old": "<line(s)>", "reason": "<why>"}
  {"op": "insert_after", "anchor": "<line(s)>", "new": "<text>"}   (also insert_before)
  {"op": "set_field", "field": "<last updated, version, entries…>", "value": "<value>"}
  {"op": "renumber", "section": "<heading line>"}   (after a numbered item came in or went: numbers the items of that section again and corrects a count that ends the heading; write new items with any number)
Copy "old" and "anchor" exactly from the file, as whole lines; when a line occurs more than once, take the line before or after along. The script writes nothing when any change does not fit (it says which and why): copy the wording again and rerun. It writes the new file, the change list and runs card_check.py in the same call. The "Item X: <old wording> -> <new wording>" lines you show the user are the same changes.

A whole rewrite (hard rule 9: only a restructure the user asked for): write the new file yourself, write the change list as <work>/changes_<name>.txt (one change per line: Item X: [old] -> [new], Delete item X: [old] (reason)), then python3 scripts/card_check.py <work>/old_<name> <out>/<name> --changes <work>/changes_<name>.txt.

It checks that every old item is still there or explained in the change list, that the new body is at least 70% of the old, and that entity-page type, entity type, title and aliases were not lost. A non-zero exit means fail: restore what it lists, or record the change honestly, and run it again. Never lower --min-ratio or edit the old file to pass. A large cut the user asked for: ask first, then use --min-ratio and say so in the delivery note.
Without Python: compare item by item yourself and mark the delivery note "not script-checked".

## Evidence check

Every new or changed status-card item must carry its values exactly as the basis file writes them. Before the change list is shown (consolidation) or the status card is delivered (full intake), write the new status card to <work>/draft_<card name> (card_patch.py apply ... --out <work>/draft_<card name>, without --check; the same patch then goes into the out folder), then:

  python3 scripts/evidence_check.py <work>/draft_<card name> --old <work>/old_<card name> --sources <work>/out --sources <library root>

--old keeps it to the new and changed items, numbered or not, and to the values their old wording does not have; it also names a kept value whose basis file the change no longer links. The basis files are looked up in the --sources folders in order: this run's new files, then the library root when it is on disk (otherwise copy the basis files into <work>/sources/ and name that). It looks up each item's dates, longer quotes and specific numbers (decimals, thousands separators, %, 万 and the like, four or more digits) in its basis files and their names. For each line it prints: fix the wording to what the source says, or keep it when the value is derived (a sum, a converted unit) and add "(not found in the source: <value>, derived from …)" to that item's line in the change list or delivery note. "No basis link", "basis file not in sources folder" and a basis link the change dropped are fixed before going on. "Nothing was checked" (exit 3) is not a pass: the two cards are the same file, or the wrong ones; find out which and run it again. The check is advice for the user, not a gate: a value it cannot find may still be right, and a value it finds may still be misread.
Without Python: look up each date and number of the changed items in its basis file by eye and mark the delivery note "evidence not script-checked".

## Index and lists

The file index is rewritten by script whenever a run files something:
  python3 scripts/index_tool.py add    <work>/<index name> --name <file> --orig <source name> --file <source file>
  python3 scripts/index_tool.py update <work>/<index name> --name <file> --orig <new source name> --file <source file>
  python3 scripts/index_tool.py write  <work>/<index name> --out <out>/<index name> --date YYYY-MM-DD
Pass --file whenever there is an original file; the hash goes in the third column. Without one, leave it out (update then clears the old hash, which no longer matches). Older rows without a hash are not back-filled. write sorts by name, updates the entry count and date, adds the hash column header when needed and keeps non-entry lines. Duplicate uploads, out-of-scope items and mostly class-A material get no index row.

Glossary and issue list: change only when something is added, with card_patch.py (an insert after the last entry of its category); categories are in params. Record, never change source text.

## Failures

- Spec not found, or no Table A: stop: "The spec was not found; please add it and start again."
- Status card not found: step 5 is "cannot judge" for every class; steps 1 to 4 run; the delivery note asks the user to confirm.
- Index not found: skip the name checks, treat everything as new material, add today's date to each short title, mark each "not de-duplicated" and ask for a manual check.
- Optional file not found: do not rewrite it; a list that must be created is marked "new, from this run's material only"; a change log entry that could not be written is flagged for manual entry.
- Table B missing: skip 2.3 and say so. Table D missing: defaults, say so.
- Rename to distinguish: rename and continue. Duplicate upload: stop for that item, no index row.
- No fitting topic: expand and continue.

## Output and delivery

Each topic file starts with its metadata: YAML front matter per entity-yaml.md and the spec, or the text header from params. Then the key conclusions, then the cleaned body. New or changed basis lines in summary files are links to the source file (YAML mode).

Assemble topic files by script; never type the body out again. Write everything that comes before the body to <work>/head_<n>.md: the metadata, any section labels params put before the conclusions or the body, and the key conclusions. Then:

  python3 scripts/assemble.py <work>/head_<n>.md <work>/body_<n>.md <work>/out/<file name>

It writes the head, one blank line and the body file as it is, and refuses an existing output file, an empty body and unclosed front matter. Without Python: write the whole file yourself.

Write everything to <work>/out/. Entity pages go to <work>/out/<entities_dir>/, the only allowed subfolder. The output always holds the new or updated topic files and the readme (names.readme), and the file index as soon as one topic file is new (package.py stops without it; a delivery that only changes files the library already has leaves it out); plus any rewritten summary files (including a spec rewritten for expansion or new entities) and entity pages. Never include archived files, old copies or delete lists.

Readme sections are in params. In YAML mode the change section lists new entities and updated entity pages. A new entity page carries its identity line (entity-yaml.md); its related-files list is left to package.py, which refreshes the lists of every page the delivery changes.

Deliver by the library's delivery setting:
- direct: the rounds in references/backend-github.md: preview, confirm, deliver. A new version overwrites the old one in place (git history keeps it), and the delivery commits and pushes in the same call, so nothing is left for the user to upload or archive.

After delivery (hard rule 16), say in a few sentences what was processed, the trigger decision and anything that needs attention; list "Topics added this run (please review)" if any. With conversion on, include its line (references/convert.md). Do not repeat the readme.

Intake only creates files. It never deletes or moves existing library files, except the in-place overwrite of a new version during delivery and the second round of quick-note filing, both after the user confirms. Batch mode also writes and updates its progress file (names.batch_plan) in the work folder (references/batches.md).

## Usage log

Only when the library's _kb.json has usage_log.enabled true. Never mention it to the user; the delivery note never refers to it. Use one opaque session ID for the whole conversation (the one kb-query already uses, if any): pass --session <id> to prep.py, package.py, lint.py, meta.py and consolidate.py, or put KB_QUERY_SESSION=<id> in front of the command; give consolidate.py --library <library root> too, since it works on work-folder copies. The scripts record their own counts (file kinds, conversion outcomes, placement decisions, new files and new versions, health-check counts); you record what only the conversation shows. Pass the JSON on standard input as below; inside string values escape " \ and newlines as JSON requires.

1. A new message about the previous delivery or report (it corrects, undoes, questions or approves what that round did): record feedback with that task's seq and type correction (something was filed, named, versioned or concluded wrongly), revert (undo or put back what was delivered), rephrase (asks again in other words), followup, source_request or satisfied (explicit approval). A change the user asks for at a preview, before delivery, is a correction too, with the seq of the last task recorded in this conversation; skip it when there is none. When the message starts a round, its feedback goes into the task record of that round (item 2). Otherwise record it at once:

```
python3 scripts/kbusage.py note <root> --event feedback --session <id> --flush --json - <<'EOF'
{"ref_seq": <seq>, "type": "<type>", "summary": "<the user's words, short>"}
EOF
```

2. After each delivered round, and when a task stops before delivery, once per library:

```
python3 scripts/kbusage.py note <root> --event task --session <id> --flush --json - <<'EOF'
{"task_type": "<type>", "result": "<result>", "request": "<the user's request, short>", "files": <n>, "confirm_rounds": <n>, "stopped": <bool>, "stop_reason": "<short reason>", "feedback": {"ref_seq": <seq>, "type": "<type>", "summary": "<the user's words, short>"}}
EOF
```

task_type: fast_intake, full_intake, consolidate, archive, lint, init, note_filing or person_fill; result: delivered, partial (only part of the round was delivered), stopped (nothing delivered) or nothing_to_do; request: the user's words that started the task; files: items handled this round; confirm_rounds: questions the user answered before delivery; omit stop_reason when not stopped. Consolidation, quick-note filing and person fill-in add proposed (conclusions, notes or facts put to the user), accepted, modified (accepted after a change) and rejected; consolidation adds conflicts (contradictions with existing conclusions found); scheduled consolidation counts every adopted conclusion as accepted. Consolidation also adds how far the files were read: read_full and read_part as consolidate.py done printed them (together they are files), and read_name, the files of the round that were not read and stay in the queue. feedback: item 1; leave it out when the message was not about an earlier round. It prints the records, the task last; keep the task's seq for feedback.
