# Source files that come with converted text

A converter turns documents into Markdown and can pack the source files whose content is not all in that text: pictures, drawings made of shapes, charts, scans, attachments it could not read, formats it does not know. The package is a zip with those files and a list, list.csv (「清单.csv」 in Chinese), naming for each file the Markdown it belongs to and why it was taken. The Markdown itself may be in the same zip or be given separately; a large package comes in several zips, each with its own list.

The Markdown is filed first, like any material. Then the content the text lacks is read from the source files and added to the entries. The source files themselves are never filed.

## When

An upload or a named path is such a package: a zip, or a folder it was unpacked into, that holds list.csv or 清单.csv with the columns "File in the zip" and "Source path" (「包内文件」「原始路径」). With Python only; without it, say that the package cannot be used here and file the Markdown as usual.

## 1. Open

  python3 scripts/sources.py open <zip or folder> [<zip or folder> ...] --work <work>

Give every zip of the package in one call. It unpacks into <work>/sources/ and prints:
- "md: <path>": the converted text. File these through intake as usual (references/fast.md, or full intake); a Markdown file that holds many documents is treated as it would be without the package.
- "picture list: <path>": where the pictures stood in the documents. An aid for reading, never filed.
- "chat tables: <folder>": exported chat records. They are no document; use the library's own chat intake when it has one, otherwise tell the user they were left out.
- "source files: <n>" and "missing in the package: <file>" (the list names a file that is not there: report it).

A package without "md:" lines belongs to text filed earlier: go straight to section 2.

## 2. Find the entries

After the last item is delivered and before the question about consolidation, so that conclusions can use what the pictures say:

  python3 scripts/sources.py match --work <work> --library <library root>

- add <n> <entry> <- <source file> | reasons | by hash, path or name | <file on disk>: this entry gets the content.
- done: added before; nothing to do.
- ambiguous and unmatched: never guess. List them to the user with their reasons after the others are finished, and ask where they belong or whether to leave them out. An unmatched file that failed to convert, or whose format the converter does not know, has no entry yet: offer to file it as new material when you can read it (SKILL.md, Check 1).

The last line counts the pictures against convert.image_limit. "read": go on. "ask": before opening any picture ask the user once, as a choice: "<n> pictures in <m> source files. Read them all (more time and tokens) / Choose files / Leave them out". In Chinese: 「<m> 个原文件里有 <n> 张图片。全部识读（时间和用量更多）/ 只读我选的文件 / 这次不读」. The answer covers the whole package. Left out: report the count; the same package can be given again later.

## 3. Read and write

One source file at a time. Read what the entry lacks, going by the reasons, and write it to <work>/add_<n>.md:

- Pictures: python3 scripts/convert.py <work>/pics <file> --image-limit <picture count> exports them to <work>/pics/images/<name>/ with their place in the text. A PDF page is easier to read whole: render it (pdftoppm -r 110 -png).
- Drawings and flow charts: python3 scripts/sources.py links <file> prints the shapes and which shape each connector joins, in which direction. Take the direction from there; look at the rendered page (LibreOffice to PDF, when installed) for connectors that join nothing, for vector drawings and for charts.
- Scans: every page, as text.
- Embedded sheets and other attachments that could not be read: open them out of the file, and write tables as tables.

How to write:
- One paragraph per picture or drawing, in the order of the document, starting with where it is: "[Picture: page 3]", in Chinese 「[图示：第 3 页]」. Sheets and sections by name. When the entry has a numbered placeholder for the picture, name the number too: 「[图示：图 001，第 3 页]」.
- Every heading, field, button, number, message and label it shows, as text or as a table; flow charts as "A -> B (condition)" lines, one per connection. A picture that repeats an earlier one is written once and referred to.
- No interpretation, nothing the picture does not show. What cannot be made out is written "illegible" (「无法辨认」) in its place, never guessed.
- Never copy personal data of customers from a screenshot or sample (names, document and account numbers, phone numbers, addresses, balances): name the field and leave the value out. Class-A rules of params apply on top.
- A photo or decoration: leave it out. When nothing is left to add, write one line saying that the pictures hold no further content, so the file counts as done.
- Headings inside the section no higher than level 4.

## 4. Add and deliver

  python3 scripts/sources.py add --work <work> --library <library root> --out <work>/out_src<k>
  python3 scripts/package.py preview <work>/out_src<k> --library <library root> --plan <work>/plan_src<k>.json --in-place --run <work>/run.json --confirmed --commit "<Pictures added: k source files>"

In Chinese the title is 「补图：<k> 个原文件（<首个文件名>等）」. add puts each text at the end of its document inside the entry, under one heading, and marks it with the source's hash. It only adds: when anything of the entry would change or be lost it writes nothing. Never edit the text of the entry by hand here, also when a picture contradicts it: record that as an issue.

Deliver after every 5 to 10 files with a new out folder, and remove the delivered add_<n>.md files; run match again to see what is left. A run that stops loses at most the files not delivered yet: open and match on the same package go on where it ended.

--confirmed holds when the user asked for the intake of this package or answered the question of section 2. Otherwise show the preview and wait.

An entry that is no longer waiting for consolidation gets no new key conclusions here: when the added content changes what its conclusions say, say so in the report and offer a consolidation of these entries.

## 5. Report

One line per group while working: <last n>/<total>: <k> source files added. At the end: source files added and into how many entries, pictures read, left out, "illegible" places by file, ambiguous and unmatched files with the question where they belong.
