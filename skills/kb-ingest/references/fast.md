# Fast intake: file at once in groups of ten, consolidate later

Intake has two parts that need very different effort. Placing, naming, de-duplicating and writing an item is mechanical and quick; reading it closely, writing its key conclusions and comparing it with the status card takes the whole text and careful judgement. Fast intake does the first part and delivers it at once: a single item on its own, several in groups of up to 10, one delivery and one commit per group, because checking and pushing cost the same for one file as for ten. The second part waits for consolidation (references/consolidate.md), which handles many filed items in one round and asks the user once about the changes to the summary files.

## When

- _kb.json intake.mode is fast, or the key is missing; and the request does not ask for a full intake ("full intake", "完整入库"). Otherwise the five steps of SKILL.md run for every item as before.
- Every kind of material: uploads, pasted text, files on disk, quick notes (references/notes.md). Many files on disk still get a batch plan first (references/batches.md); inside a batch the files are filed and delivered in groups as below.

## Before the first item

1. Step 0, Check 2 (spec, status card, file index; other summary files only when params require them for steps 1 to 4) and Check 3 and 4 as in SKILL.md. The status card is read only to recognise names and terms; it is not compared with the material now. On disk that is the toc and one kbfind.py find per item that Check 2 describes, run after the item's scan with the names and subjects on its card; never the whole card.
2. Make a work folder and a run file path in it: <work>/run.json (package.py starts it on first use).
3. Confirm once. Say in one line how many items will be filed, that they are written into the library in groups of up to 10, searchable as soon as their group is pushed, and that key conclusions and status-card changes follow at consolidation, which shows every change for review first. Ask once, as a choice: Start (recommended) / Cancel. In Chinese: 「将收录 <n> 个文件，每 10 个写进知识库一次，写完即可查；关键结论和状态卡的改动留到整合时统一给你确认。开始吗？」 with 开始 / 取消. In batch mode the plan's Start is this confirmation. A single item still gets the question; "Start" is the confirmation for the direct-delivery preview of every item in this run, including same-name new versions, whose old copy moves to the archive folder as usual.
   With intake.confirm set to command, an explicit request to file ("intake", "file this", 「入库」「进入知识库」「收进知识库」) is this confirmation: do not ask, and go straight to the first item. It holds only when the library is clear from the request or the project instructions (step 0 needed no question) and the material makes one batch; material that makes more than one batch still gets the batch plan and its Start (references/batches.md), and material handed over without such a request still gets the question.

## Groups

Number the items 1, 2, 3 in the order they are filed and take them in groups of 10; the last group holds the rest. A group never spans two batches of a batch run. One item alone (or a group with one item left after duplicates): "Each item" below as written. A group of two or more: the same steps with these changes.

- Step 1 is one call: python3 scripts/prep.py scan-batch <file> [<file> ...] --library <library root> --work <work> --start <first n of the group> --max-heading-len <Table D>. Its cards replace the single ones.
- Steps 2 to 4 are done for every item of the group.
- Step 5 is one call. Write <work>/decisions_g<k>.json, a list of {"n", "partition", "topic", "type", "title", "orig", "source" (none for pasted text), "same_version", "distinct", "close_read"}, then:
  python3 scripts/prep.py file-batch <work>/decisions_g<k>.json --fast --library <root> --work <work> --out <work>/out_g<k> --backend github --max-len <Table D>
  "decide:" lines (exit 3) mean nothing was written: settle each as step 5 below says, fix the list and run it again. Two versions of one material in a group: file the older one in this group and the newer in the next, with same_version. An item that cannot be settled is left out of the list, reported in the run summary, and never holds up the group.
- A new entity's page goes into <work>/out_g<k>/<entities_dir>/ after file-batch (which wants an empty folder) and before the delivery.
- Step 6 is one call for the group: package.py preview <work>/out_g<k> --library <root> --plan <work>/plan_g<k>.json --in-place --run <work>/run.json --confirmed --commit "<Intake: k files (first file name and others)>"; in Chinese 「入库：<k> 个文件（<首个文件名>等）」.
- Step 7 is one line for the group: <last n>/<total>: <k> files filed, searchable now (consolidation pending). In Chinese: <已处理数>/<总数>：本组 <k> 个已入库，可查询（待整合）.
- Start the next group only after "pushed:"; never prepare two groups at once, since each starts from the index the last one wrote.

## Each item

Where commands run:

1. Scan:
   python3 scripts/prep.py scan <original file> --library <library root> --work <work> --n <n> --max-heading-len <Table D>
   It copies the file index (and the spec) into the work folder the first time, checks for a duplicate upload, converts and cleans the item into <work>/body_<n>.md, reads the document date and lists Table B wordings in the body. It prints one card.
   - Exit 3 with "duplicate upload by content hash": record it for the run summary and go to the next item.
   - A source-name hit marked "hash differs" is a lead for a new version, as in step 4.
   - "read the original": the item could not be converted (a scan, a picture, a legacy format). Read it as Check 1 says and write <work>/body_<n>.md yourself, then go on.
   - Pictures: as references/convert.md says for the run as a whole.
   Pasted text: write it to <work>/paste_<n>.txt first and scan that; there is no original file, so leave out --source below.
2. Clean: masking (step 2.2) and the term fixes the card lists (step 2.3), one place at a time in the body file, as in SKILL.md. Read only what these need: the lines the card points to, and for masking a search of the body for the class-A patterns of params.
3. Place (step 1): from the card's outline and opening text, the file name, and the body's first section where these do not settle it. Topic expansion as in SKILL.md. In batch mode a new topic is used at once and recorded with batch_plan.py add --kind topic, as batches.md says, and the spec is rewritten at consolidation; outside batch mode the spec is rewritten at once and delivered with the item (rare, and the next items need it). In YAML mode map entities with meta.py entities as entity-yaml.md says; a new entity's page is written into <work>/out_<n>/<entities_dir>/ before step 5.
   Decide here whether the item is on the params close-reading list (by its type and the card; no reading for this).
   Missing date: when params ask for a date taken from the material (a document date, an event date) and neither the material nor this conversation gives one, ask once before writing, as a choice: the dates the conversation makes likely (today, a date the user mentioned) and "Not known, leave it empty" (「不知道，空着」), with free text for any other date. Every item of the run that lacks it goes into the same question. The answer is written into the head with the note params use for a date not taken from the material (for example "date given by the user"); left empty, the line is left out as before. This saves a second commit to add the date later. Never fill in a date the user did not give.
4. Head: write <work>/head_<n>.md with the metadata only (front matter per entity-yaml.md, or the text header of params) and any section labels params put before the body. No key conclusions.
5. File:
   python3 scripts/prep.py file --n <n> --library <root> --work <work> --partition <nn> --topic "<topic>" --type "<type>" --title "<short title>" --orig "<source file name>" --source <original file> [--close-read] [--same-version | --distinct] --backend github --max-len <Table D>
   - Exit 3 with a file-name hit: judge step 4 with the evidence it asks for. Next version of that file: run again with --same-version (the change log entry waits for consolidation). Different material, or not enough evidence: rename to distinguish, run again with the new short title.
   - Exit 3 with version family rows (SKILL.md step 4, "Version family"): next version of one of them: run again with that file's short title and --same-version; a series item or different material: run again with --distinct.
   - Exit 3 with "too long": shorten the short title and run again.
   It assembles the topic file into <work>/out_<n>/, adds the pending mark for a close-read item, updates the index copy and the consolidation queue copy in the work folder, and puts both and a short readme into <work>/out_<n>/.
6. Deliver <work>/out_<n>/ at once:
   package.py preview <work>/out_<n> --library <root> --plan <work>/plan_<n>.json --in-place --run <work>/run.json --confirmed --commit "<Intake: file name>" delivers, commits and pushes the item in one call (references/backend-github.md).
7. One progress line, nothing else for this item:
   <n>/<total> <file name>: filed, searchable now (consolidation pending)
   In Chinese: <n>/<总数> <文件名>：已入库，可查询（待整合）
   Duplicates: <n>/<total> <source file name>: already in the library (duplicate upload).

Without Python: do the same steps by hand: compare the source name with the index, clean by eye, write the head and the topic file, add the index row and the queue row (columns: file, source file, filed time, close-read yes or no; a close-read item gets the line <!-- kb:conclusions-pending --> at the end of its head, before the body), and deliver as the backend file says. Note "not script-checked" in the run summary.

## Files already in the library folder

Another assistant, a script or a person may put a file straight into the library folder. It is found by searches, but it has no metadata and no index row, and consolidation never sees it. In every scheduled run, and when a health check or the user points to such files, register them; name, place and text of the file stay as they are.

1. python3 scripts/prep.py unregistered --library <library root>
   "register:" files belong to a series that has a registered file (a daily log named by its date); that file's metadata is printed as the pattern for theirs. Files "left as it is" are only named: with the user present, ask what they are; a scheduled run leaves them alone.
2. python3 scripts/prep.py scan-batch <library root>/<file> [...] as for a group, for the cards.
3. Write <work>/head_<n>.md after the pattern: the same fields in the same order, each value taken from this file; leave out what it does not say. No term fixes and no masking: the text is not touched. Class-A data in it: tell the user; a scheduled run leaves the file out and names it in its notification.
4. File and deliver them as a group of their own, each item with "in_place": true and the four parts of its present file name (no orig, no source; close_read as usual). file-batch takes the text from the library folder and stops at an item whose name is not in the folder or has an index row. Commit title: "<Register: k files>"; in Chinese 「补登记：<k> 个文件」.

They then wait for consolidation like any other item.

## Interruptions

A run can stop at any point. At most the current group (up to 10 items) has to be prepared again. Every delivered item is in the library index with its content hash, so filing the same material again finds it as a duplicate upload and goes on with the rest. In batch mode, batch_plan.py next reports such files as "filed: <path> as <name>". An item or group stopped before its delivery left nothing in the library; prepare it again in a fresh work folder.

## After the last item

1. Run summary in a few lines: items filed, duplicates, renamed to distinguish (old name, new name, reason), new versions, topics and entities added (please review), anything to check by hand.
   When the material came with source files (references/sources.md), do its sections 2 to 5 now, before the next question.
2. Then ask once, as a choice: Consolidate now (recommended) / Later. In Chinese: 「这次入库的 <n> 个文件还没整合：关键结论和状态卡都还没更新。现在整合吗？」 with 现在整合 / 稍后再说. Later: the queue keeps them, and the next conversation reminds (references/config.md, section 5).
