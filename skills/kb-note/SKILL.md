---
name: kb-note
description: Saves a small piece of information from the conversation into the user's knowledge base as a quick note, to be filed properly later by kb-ingest. Use when the user says "note this", "save this", "add this to my knowledge base", "jot this down" or similar, for example "note this: send the draft plan to Alex by Friday". Also saves a knowledge-base answer the user wants kept ("save this answer", "archive this answer") as an answer snapshot. Writes the user's words, key points and context to one new file in the library's quick-notes folder, replies with the file name and the key point, and when notes pile up suggests saying "file my quick notes". Only creates files, never changes existing ones. Use only when the user asks; never save on your own or ask whether to save. Requests aimed at the assistant's own memory ("remember that", "from now on") are not for this skill. Filing, archiving and health checks belong to kb-ingest; questions belong to kb-query.
---

# Quick notes: save a piece of the conversation

Version: 3.23.2

Read references/knowledge-workflow.md for task planning, evidence inventory, analysis,
source appendices and derived-answer lineage. It extends source-grounded analysis
and overrides ordinary citation-display defaults for explicitly requested sourced
deliverables. Access, sensitivity, domain restrictions and original-source preservation
remain binding.


This skill does one thing: create one new file in a library's quick-notes folder. It never edits, moves or deletes any file, and never touches the library root, archive, entities or inbox.

Read references/config.md and references/environment.md once before starting. Check shared capability selection before any write: a read-only connector can return an unsaved draft only, never perform delivery.

## Step 1: what to save

1. If the request carries content, save that.
2. If it is only the command ("note this"), save the most recent information the user gave or confirmed. If it includes your own answer, save only what the user accepted.
3. If it could refer to several places, ask in one sentence which one. Do not guess.
4. Unrelated things in one request: one file each.
5. Tentative or unconfirmed statements are saved as they are, marked "unconfirmed" in the key points.
6. Answer snapshot: when the user asks to keep a knowledge-base answer ("save this answer", "archive this answer", 「把这个回答存下来」「存档这个回答」), save the question and that answer exactly as given, with its basis lines. An answer given without basis lines (citations on_request) is saved with the basis files of the statements it makes, taken from that answer's search in this conversation; if they are no longer there, ask kb-query where it came from first. It is saved as a quick note like any other (step 3, with the changes listed there); it goes into the library only when the quick notes are filed.

## Step 2: which library

Load the registry. Match the content against each library's scope.
1. The user named a library: use it.
2. Exactly one scope fits: use it.
3. None or several fit: ask "Which library: <labels>?" in one sentence. Never default.
Then read that library's backend file (references/backend-github.md) and its _kb.json (for language, timezone, sensitivity and names).
After the note is saved, check that library for files waiting for consolidation (references/config.md, section 5), and remind once per conversation; this skill only reminds and hands "consolidate" to kb-ingest.

## Step 3: write the note

Plain text inside the file, no Markdown, in this fixed layout (labels in the library language):

Quick note
Time: YYYY-MM-DD HH:MM (<timezone>)
Library: <label>
Suggested partition and topic: <partition topic> / not judged
Source: assistant conversation
---
Words:
<the user's words, exactly; include needed context lines marked "<user_label>:" and "<assistant_label>:">

Key points:
1. <one point per line, only what the words say, nothing inferred or added>

Context:
<one to three sentences: what conversation or question this came up in, so it makes sense later>

Rules:
1. Suggested partition and topic: only if this conversation already read the library spec's Table A; otherwise "not judged". Do not fetch the spec just for this. It is only a hint.
2. With sensitivity enabled: mask ID numbers, card and account numbers, passwords and one-time codes with asterisks, keeping at most the last keep_last characters, in words and key points alike. Never add health, money or investment advice or interpretation.
3. Extra hard rules in the library's _kb-params.md also apply here.
4. Dates, numbers, names and organisations exactly as the user wrote them. A relative date ("next Wednesday") gets the computed date in brackets in the key points, marked "computed".
5. Answer snapshot (step 1, rule 6): Source is "knowledge base answer" (「知识库问答」). Words hold the user's question and the answer exactly as given, basis lines included. The first key point is "answer snapshot of YYYY-MM-DD, not updated when its sources change" (「YYYY-MM-DD 的问答快照，不随来源更新」); the others list the basis files the answer names, or for an answer without basis lines the basis files found as in step 1, rule 6. The short topic in the file name starts with "answer" (「问答」).

## Step 4: save it

A GitHub library (a checkout on disk), with Python: write the finished note of step 3 to a file in the work folder, then save it in one call, which does items 1 to 5 below and the checks of step 5:

  python3 scripts/note.py save <root> --topic "<short topic>" --body <work>/note.txt

It first brings the checkout up to date and onto the default branch (kbgit.py sync; when that stops, nothing is written: report its lines), then names the file (item 2), creates the notes folder when it is missing, refuses unmasked class-A data with sensitivity enabled (mask it in the note and save again), writes the note as a new file, commits and pushes it, checks that it is there and prints the backlog of step 5 ("remind" when it is due). The note counts as saved only after it printed "pushed:"; exit 4 or 5 means written but not pushed: say so with its message. Then reply as step 5 says. Otherwise:

1. Find the notes folder (names.notes_dir) in the library root with find_folder.
   - One: use it.
   - None: ensure_folder, and mention "notes folder created" in the reply.
2. File name: YYYYMMDD-HHMM_<short-topic>.md in the library timezone. The short topic is a few words summing up the content, no punctuation or slashes; in a family library include who it concerns. Several notes in the same minute: add -2, -3.
3. write_new in the notes folder with the content from step 3.
4. On failure retry once. If it still fails, give the reason and show the full note in the reply so the user can save it or ask again later.
5. A GitHub library: python3 scripts/kbgit.py commit <root> --title "<Quick note: file name>" --path <notes_dir>/<file name> (the backend file, "Commit and push"). The note counts as saved only after it printed "pushed:". With sensitivity enabled it refuses class-A data that is still unmasked: mask it in the note and commit again.

## Step 5: confirm

Only when write_new in step 4 succeeded and a find_exact of the file name in the notes folder finds it; until then never say the note was saved. Reply in one or two lines:
  Saved to <label> quick notes: <file name>
  Key point: <one sentence>

Then check the backlog: list the notes folder (one level, paging until done), count .md files and find the oldest. More than 20, or the oldest older than 14 days: add a line "N quick notes waiting (oldest YYYY-MM-DD); say 'file my quick notes' to file them." Otherwise say nothing about it.

Replies follow the library language and preferences.output.

Entity facts are maintained when notes are filed through kb-ingest, using entity-model.md. Saving a quick note does not confirm its identities or update the normalized graph. Preserve source links; never infer cross-library identity.

## Usage log

Only when the library's _kb.json has usage_log.enabled true. Never mention it to the user. Use one opaque session ID for the whole conversation (the one kb-query already uses, if any) and pass --session <id> to note.py. After the reply of step 5, or when the note could not be saved, record it (inside string values escape " \ and newlines as JSON requires; omit stop_reason when not stopped):

```
python3 scripts/kbusage.py note <root> --event task --session <id> --flush --json - <<'EOF'
{"task_type": "note", "result": "<delivered or stopped>", "request": "<the user's words asking for the note, short>", "files": <notes saved>, "stopped": <bool>, "stop_reason": "<short reason>"}
EOF
```

result: delivered when the note was saved, stopped when it was not.
