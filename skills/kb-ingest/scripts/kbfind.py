#!/usr/bin/env python3
"""Find the passages of a local library that answer a question, so that only those are read.

  find ROOT KEYWORD [KEYWORD ...] [--file PART] [--in FOLDER] [--all]
      Searches the Markdown files directly in ROOT (or in its subfolder FOLDER, such as the entities
      or notes folder), skipping what the skills never use as a source: other subfolders, names
      starting with an underscore or the snapshot prefix, and old versions (old suffix plus a time
      stamp). Keywords match without regard to case; a block matches when it holds any keyword (all
      of them with --all). For each match it prints the smallest block holding it (a numbered or
      bulleted item, a table row with its header row, a paragraph, the front matter), the headings
      above it and its line numbers, so the rest of that section can be read by line number.
  ask ROOT --q "WORDING|WORDING" [--q ...] [--all] [--entities] [--max-files N] [--max-chars N]
      One search for a question, everything local: each --q is one keyword with up to three of its
      wordings; the spec's Table B (old and standard forms) and Table E (names and aliases) add the
      other forms of each. It prints the matching blocks of the status card and the file index first
      (up to 15 each), then the open items, change log and glossary, then the quick notes not yet
      filed (newest first, up to 3 with 2 blocks each; unconfirmed), then the source files in the
      root, ranked: secondary sources last; files holding more of the keywords first (in the body,
      the file name or the source file name on its index line); then files that the matching status
      card blocks name (with or without .md, never by the beginning of a longer file name); then a keyword in the file name; then in the front matter; then the newer
      document date (the first dated header field; undated files after dated ones); then more
      blocks. At most --max-files with 4 blocks each, the next 30 by name in rank order, further ones
      with a keyword in their name, and a hint to narrow when many files hit. Then the entity pages of these
      keywords and which hits still wait in the consolidation queue. The file index is matched line
      by line. A wording shaped like a library file name (<partition>_<topic>_<type>_<short title>)
      also searches its short title. A wording that starts or ends with a Latin letter or digit
      matches whole words only (PA is not found in Payments). In a chat record (messages that start
      with a time and a speaker) a message is matched together with the CHAT_NEAR messages before and
      after it, and shown with them: a question and its answer are separate messages. KB_INDEX (backend-github.md) decides
      whether a private full-text index narrows the files read.
  history ROOT FILE [--words W ...] [--at HASH] [--limit N]
      Earlier versions of one knowledge file from git: the commits that changed it (git log --follow),
      the commits where each wording appeared or vanished (git log -S), and with --at the file as it
      was in that commit (blocks holding the words, else its headings).
  toc FILE
      The headings of FILE with the line range, size and number of list items or table rows of
      each section, for choosing sections by heading.

Read-only. Names come from the library's _kb.json (defaults when it has none). Output is capped
(--max-blocks, --max-per-file, --max-chars); the last line says what was left out.
stdout: the result. stderr: log. Exit code: 0 (also when nothing matched); 2 bad arguments.
"""
import argparse
import bisect
import concurrent.futures
import functools
import json
import multiprocessing
import time
import logging
import os
import re
import subprocess
import sys
import sqlite3

import kbindex

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kbconf  # noqa: E402
import kbwork  # noqa: E402

log = logging.getLogger("kbfind")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
ITEM_RE = re.compile(r"^ {0,3}(?:\d{1,4}[.)]|[-*+])\s+")
STAMP_RE = re.compile(r"\d{8}")
REPO_FILES = {"README.md", "CLAUDE.md", "AGENTS.md"}  # a GitHub library's repository files, not knowledge
CHAT_NEAR = 3  # messages before and after a chat message that are matched and shown with it
# a chat message: "09:33:11 Name: text" (time, speaker, ASCII or full-width colon)
MESSAGE_RE = re.compile(r"^\d{1,2}:\d{2}(?::\d{2})?\s+[^\s:：][^:：\n]{0,40}[:：]")
BLOCK_CHARS = 700  # characters of one block printed; the rest is left to a read by line number
FILE_NAME_RE = re.compile(r"^\d{2}_[^_\s]+_[^_\s]+_(.+?)(?:\.md)?$")  # <partition>_<topic>_<type>_<short title>
MANY_FILES = 30  # source files with hits above which the output suggests narrowing the search
NEXT_FILES = 30  # files listed by name after the ones shown with their blocks, in rank order
NAMED_FILES = 10  # files listed by name further down because a keyword is in their name
NAMES_SHARE = 8  # one part in this many of the character budget is kept for those names
LINE_CHARS = 700  # length of a line of names; Out.add cuts lines without a source above 768
NAMED_RE = re.compile(r"[^\s|｜\[\]()（）]+\.md")  # file names on a file index line
NOTES_SHOWN, NOTE_BLOCKS = 3, 2  # quick notes shown with blocks (at most --max-files), blocks per note
PARALLEL_FILES = 500  # source files from which on several processes read them; fewer are read sooner by one
MAX_PROCESSES = 4
# A header field whose value starts with a date: the first one is the document date (both metadata
# styles put it first). Used for ranking only.
DATE_FIELD_RE = re.compile(r"^\s*[^\s:：#|][^:：]{0,40}[:：]\s*[\"']?(\d{4})-(\d{2})-(\d{2})(?!\d)")


def ignored(name, names):
    """True for files the skills never use as a source (references/config.md, Ignored files)."""
    if not name.lower().endswith(".md") or name.startswith(("_", ".", names["snapshot_prefix"])):
        return True
    if name in REPO_FILES:
        return True
    stem = name[:-3]
    old = names["old_suffix"]
    return bool(old) and old in stem and bool(STAMP_RE.search(stem.split(old)[-1]))


def allowed_file(root, path):
    """Scope checks also apply to the direct-search fallback and linked folders."""
    return (os.path.isfile(path) and os.path.commonpath([os.path.realpath(root), os.path.realpath(path)])
            == os.path.realpath(root))


def read_lines(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read().replace("\r\n", "\n").split("\n")


def doc_date(lines):
    """YYYY-MM-DD of the first header field holding a date (front matter, else the first 15 lines), or ""."""
    head = lines[:15]
    if lines and lines[0].strip() == "---":
        end = next((j for j in range(1, len(lines)) if lines[j].strip() == "---"), 0)
        head = lines[1:end]
    for line in head:
        m = DATE_FIELD_RE.match(line)
        if m:
            return "-".join(m.groups())
    return ""


def is_table_row(line):
    s = line.strip()
    return s.startswith("|") or (s.count(" | ") >= 1 and not ITEM_RE.match(line))


def is_separator(line):
    return bool(re.match(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$", line))


def blocks(lines):
    """[(first line, last line, heading path, kind, table header line or None)], line numbers from 1.
    Headings start sections; within one, a block is a list item with its continuation lines, a table
    row, a paragraph or the front matter."""
    out, path, i, n = [], [], 0, len(lines)
    if n and lines[0].strip() == "---":
        end = next((j for j in range(1, n) if lines[j].strip() == "---"), None)
        if end is not None:
            out.append((1, end + 1, (), "front matter", None))
            i = end + 1
    header = None  # the header row of the table being read
    while i < n:
        line = lines[i]
        m = HEADING_RE.match(line)
        if m:
            level = len(m.group(1))
            path = [p for p in path if p[0] < level] + [(level, m.group(2))]
            out.append((i + 1, i + 1, tuple(t for _, t in path[:-1]), "heading", None))
            header, i = None, i + 1
            continue
        if not line.strip():
            header, i = None, i + 1
            continue
        heads = tuple(t for _, t in path)
        if is_table_row(line):
            if header is None:
                header = i + 1
                out.append((i + 1, i + 1, heads, "table header", None))
            elif not is_separator(line):
                out.append((i + 1, i + 1, heads, "table row", header))
            i += 1
            continue
        header = None
        start, kind = i, "item" if ITEM_RE.match(line) else "paragraph"
        i += 1
        while i < n and lines[i].strip() and not HEADING_RE.match(lines[i]) and not ITEM_RE.match(lines[i]) \
                and not is_table_row(lines[i]):
            i += 1
        out.append((start + 1, i, heads, kind, None))
    return out


def secondary_prefixes(root):
    """File-name prefixes the library ranks after other sources (_kb.json query.secondary)."""
    for path in (root, os.path.dirname(os.path.normpath(root))):
        if os.path.isfile(os.path.join(path, kbconf.KB_JSON)):
            try:
                return tuple(kbconf.load_library(path).get("query", {}).get("secondary", []) or ())
            except (OSError, ValueError, kbconf.ConfigError) as e:
                log.warning("cannot read %s: %s; no secondary sources", kbconf.KB_JSON, e)
    return ()


def library_names(root):
    """The library's names; root may be the library or one of its folders."""
    for path in (root, os.path.dirname(os.path.normpath(root))):
        if os.path.isfile(os.path.join(path, kbconf.KB_JSON)):
            try:
                return kbconf.load_library(path)["names"]
            except (OSError, ValueError, kbconf.ConfigError) as e:
                log.warning("cannot read %s: %s; using the default names", kbconf.KB_JSON, e)
    return kbconf.resolve_names()


def shown(lines, b):
    text = "\n".join(lines[b[0] - 1:b[1]])
    if b[4]:
        text = lines[b[4] - 1] + "\n" + text
    if len(text) > BLOCK_CHARS:
        text = text[:BLOCK_CHARS].rstrip() + f" ... (block continues to line {b[1]})"
    return text


def find(root, keywords, part="", folder="", need_all=False, max_blocks=30, max_per_file=10, max_chars=12000):
    names = library_names(root)
    where = os.path.join(root, folder) if folder else root
    keys = [k.casefold() for k in keywords if k.strip()]
    files = sorted(f for f in os.listdir(where)
                   if allowed_file(root, os.path.join(where, f)) and not ignored(f, names)
                   and (not part or part.casefold() in f.casefold()))
    found = []
    for f in files:
        lines = read_lines(os.path.join(where, f))
        hits = []
        for b in blocks(lines):
            text = "\n".join(lines[b[0] - 1:b[1]]).casefold()
            got = [k for k in keys if k in text]
            if got and (not need_all or len(got) == len(keys)):
                hits.append(b)
        if hits:
            found.append((f, lines, hits))
    found.sort(key=lambda x: (-len(x[2]), x[0]))
    total = sum(len(h) for _, _, h in found)
    out = [f"keywords: {', '.join(keywords)}{' (all)' if need_all else ''} | folder: {folder or '(library root)'}"
           f" | files searched: {len(files)} | files with hits: {len(found)} | blocks: {total}"]
    used, printed, left_files = len(out[0]), 0, []
    for f, lines, hits in found:
        if printed >= max_blocks or used >= max_chars:
            left_files.append(f"{f} ({len(hits)})")
            continue
        size = sum(len(x) + 1 for x in lines)
        head = f"\n== {f} | {len(hits)} blocks | {size} characters, {len(lines)} lines"
        out.append(head)
        used += len(head)
        for k, b in enumerate(hits):
            if k >= max_per_file or printed >= max_blocks or used >= max_chars:
                out.append(f"({len(hits) - k} more blocks in this file; narrow the keywords or read by line number)")
                break
            where_in = " > ".join(b[2]) or "(no heading)"
            lines_txt = f"line {b[0]}" if b[0] == b[1] else f"lines {b[0]}-{b[1]}"
            text = f"-- {lines_txt} | {where_in}" + ("" if b[3] in ("item", "paragraph", "table row") else
                                                     f" | {b[3]}") + "\n" + shown(lines, b)
            out.append(text)
            used += len(text)
            printed += 1
    if left_files:
        locations = ', '.join(left_files[:8])[:700]
        out.append(f"\nnot shown (cap reached): {locations}; omitted files: {len(left_files)}"
                   "\nEvidence incomplete: narrow the query or read the listed full line ranges.")
    if not found:
        out.append("no match")
    return "\n".join(out) + "\n"


# ---------- ask: one local search for a question ----------

SUMMARY_ORDER = ("status_card", "index", "open_items", "changelog", "glossary", "spec")


def wording_re(words):
    """Several wordings in one pattern, longest first, without regard to case; a wording that starts or ends
    with a Latin letter or digit must not touch another one there, CJK wordings match anywhere."""
    alts = []
    for w in sorted({w for w in words if w}, key=len, reverse=True):
        a = re.escape(w)
        if re.match(r"[A-Za-z0-9]", w):
            a = r"(?<![A-Za-z0-9])" + a
        if re.search(r"[A-Za-z0-9]$", w):
            a += r"(?![A-Za-z0-9])"
        alts.append(a)
    if not alts:
        return None
    rx = re.compile("|".join(alts), re.I)
    # Latin wordings make the pattern slow (it looks around at every position), so a file is first
    # tested for the bare wordings. Only ASCII and CJK wordings: their case folding is known here.
    if all(c.isascii() or c.lower() == c.upper() for w in words for c in w):
        LITERALS[rx] = tuple({w.lower() for w in words if w})
    return rx


ALNUM = frozenset("abcdefghijklmnopqrstuvwxyz0123456789")


def located(text, rxs):
    """For every pattern the sorted line indexes (from 0) of text holding a match, found by string search
    with the boundary rule of wording_re; None for a pattern that must be tried on each block."""
    low, starts, out = None, None, []
    for rx in rxs:
        if rx is None:
            out.append([])
            continue
        words = LITERALS.get(rx)
        if words is None:
            out.append(None if rx.search(text) else [])
            continue
        if low is None:
            low = folded(text)
            if len(low) != len(text):  # positions would not fit the lines
                return [None if r is not None and r.search(text) else [] for r in rxs]
        got = set()
        for w in words:
            i = low.find(w)
            if i < 0:
                continue
            if starts is None:
                starts = [0]
                at = text.find("\n")
                while at >= 0:
                    starts.append(at + 1)
                    at = text.find("\n", at + 1)
            head, tail, n, size = w[0] in ALNUM, w[-1] in ALNUM, len(w), len(low)
            while i >= 0:
                j = i + n
                if (head and i and low[i - 1] in ALNUM) or (tail and j < size and low[j] in ALNUM):
                    i = low.find(w, i + 1)
                    continue
                k = bisect.bisect_right(starts, i) - 1
                got.add(k)
                i = low.find(w, starts[k + 1]) if k + 1 < len(starts) else -1
        out.append(sorted(got))
    return out


def groups_in(where, rxs, first, last, text):
    """The groups with a match in lines first..last (from 1); where is what located returned, text the block."""
    got = []
    for k, rows in enumerate(where):
        if rows is None:
            if rxs[k] is not None and rxs[k].search(text):
                got.append(k)
        elif rows:
            i = bisect.bisect_left(rows, first - 1)
            if i < len(rows) and rows[i] < last:
                got.append(k)
    return frozenset(got)


LITERALS = {}  # compiled wording pattern -> its lower-case wordings, for present()


def folded(text):
    """Lower case as re.IGNORECASE compares ASCII letters, with the non-ASCII letters it equates to them."""
    if not text.isascii():
        text = text.replace("\u0130", "i").replace("\u0131", "i").replace("\u017f", "s")
    return text.lower()


def present(text, rxs):
    """The patterns with a match somewhere in text, None in place of the others (positions kept)."""
    low, out = None, []
    for rx in rxs:
        if rx is not None and rx in LITERALS:
            if low is None:
                low = folded(text)
            if not any(w in low for w in LITERALS[rx]):
                rx = None
        out.append(rx if rx is not None and rx.search(text) else None)
    return out


def summary_files(root, names):
    """{key: file name} of the summary files found in the root: the configured name, else a name with its key."""
    files = [f for f in os.listdir(root) if f.endswith(".md") and allowed_file(root, os.path.join(root, f))]
    out = {}
    for key in SUMMARY_ORDER:
        if names[key] in files:
            out[key] = names[key]
            continue
        k = names.get(f"{key}_key") or kbconf.search_key(names[key])
        hit = sorted(f for f in files if k in f and not ignored(f, names))
        if hit:
            out[key] = hit[0]
    return out


def expand(groups, spec_text):
    """[(wordings, notes)] per keyword group: the user's wordings plus the Table B and Table E forms."""
    pairs = kbconf.term_pairs(spec_text) or [] if spec_text else []
    ents = kbconf.entity_list(spec_text) or [] if spec_text else []
    out = []
    for g in groups:
        words = [w.strip() for w in g.split("|") if w.strip()]
        notes = []
        low = {w.casefold() for w in words}
        for w in list(words):  # a file name: its short title also finds it after a partition or topic rename
            m = FILE_NAME_RE.match(w)
            if m and m.group(1).casefold() not in low:
                words.append(m.group(1))
                low.add(m.group(1).casefold())
                notes.append(f"{m.group(1)} (short title of a file name)")
        for orig, fixed in pairs:
            if orig.casefold() in low or (fixed and fixed.casefold() in low):
                for w, why in ((orig, "old form, Table B"), (fixed, "standard form, Table B")):
                    if w and w.casefold() not in low:
                        words.append(w)
                        low.add(w.casefold())
                        notes.append(f"{w} ({why})")
        for name, aliases in ents:
            forms = [name] + aliases
            if any(f.casefold() in low for f in forms):
                for f in forms:
                    if f.casefold() not in low and len(f) >= 2:
                        words.append(f)
                        low.add(f.casefold())
                        notes.append(f"{f} (Table E: {name})")
        out.append((words, notes))
    return out


def chat_windows(parts, texts, direct):
    """Hits of a chat record: each message holding a wording, together with its neighbours.

    parts are the message blocks in order, texts their texts, direct the groups each holds itself. The
    groups of up to CHAT_NEAR messages on either side count for a message; the block printed runs from
    the first to the last message needed for them, widened by neighbours while it stays within
    BLOCK_CHARS. A message whose groups an earlier window already shows gets no window of its own."""
    out, last, last_got = [], -1, frozenset()
    for i, own in enumerate(direct):
        if not own:
            continue
        lo, hi = max(0, i - CHAT_NEAR), min(len(parts) - 1, i + CHAT_NEAR)
        near = sorted(range(lo, hi + 1), key=lambda k: abs(k - i))
        got, first, end = own, i, i
        for k in near:
            if direct[k] - got:
                got, first, end = got | direct[k], min(first, k), max(end, k)
        if i <= last and got <= last_got:
            continue
        size = sum(len(texts[k]) + 2 for k in range(first, end + 1))
        grow = True
        while grow:
            grow = False
            for k in (end + 1, first - 1):  # the answer usually follows
                if lo <= k <= hi and size + len(texts[k]) + 2 <= BLOCK_CHARS:
                    size, first, end, grow = size + len(texts[k]) + 2, min(first, k), max(end, k), True
        out.append(((parts[first][0], parts[end][1], parts[i][2], "messages", None), got))
        last, last_got = end, got
    return out


def file_hits(path, rxs, need_all=False):
    """(lines, [(block, groups hit)]) for the blocks holding a wording of at least one group. With
    need_all a file that lacks a group altogether has no hits: no block of it can hold them all."""
    lines = read_lines(path)
    hits = []
    whole = "\n".join(lines)
    where = located(whole, rxs)
    rxs = [rx if rows is None or rows else None for rx, rows in zip(rxs, where)]
    # most files: no wording at all (or not every keyword), no need to split
    if not any(rxs) or (need_all and not all(rxs)):
        return lines, hits
    chat = ([], [], [])  # message blocks, their texts, the groups each holds
    for b in blocks(lines):
        if b[3] == "heading" and b[0] == b[1]:
            text = lines[b[0] - 1]
        else:
            text = "\n".join(lines[b[0] - 1:b[1]])
        got = groups_in(where, rxs, b[0], b[1], text)
        if MESSAGE_RE.match(text):
            for part, value in zip(chat, (b, text, got)):
                part.append(value)
        elif got:
            hits.append((b, got))
    if chat[0]:
        hits = sorted(hits + chat_windows(*chat), key=lambda h: h[0][:2])
    return lines, hits


def line_hits(path, rxs):
    """(lines, [(block, groups hit)]) with one block per matching line, for files of one entry per line
    (the file index) whose entries are not separated by blank lines."""
    lines = read_lines(path)
    hits = []
    whole = "\n".join(lines)
    where = located(whole, rxs)
    if not any(rows is None or rows for rows in where):
        return lines, hits
    for i, line in enumerate(lines):
        got = groups_in(where, rxs, i + 1, i + 1, line)
        if got and line.strip():
            hits.append(((i + 1, i + 1, (), "line", None), got))
    return lines, hits


def enough(count, need_all, got):
    """Whether a block or name holding the groups got (of count) is a hit."""
    return len(got) == count if need_all else bool(got)


def scan_source(root, rxs, need_all, job):
    """(hits, document date) of one source file; job is its name and the groups its name or index line holds."""
    f, name_got = job
    lines, hits = file_hits(os.path.join(root, f), rxs, need_all)
    hits = [h for h in hits if enough(len(rxs), need_all, h[1])]
    if not hits and name_got and enough(len(rxs), need_all, name_got):  # by its name alone: show its opening block
        first = next((b for b in blocks(lines) if b[3] != "heading"), None) or (1, 1, (), "line", None)
        hits = [(first, name_got)]
    return hits, doc_date(lines) if hits else ""


def processes():
    """How many processes may read the source files: one where a process cannot start as a copy of this one."""
    return min(MAX_PROCESSES, len(os.sched_getaffinity(0))) if sys.platform.startswith("linux") else 1


def scan_sources(root, rxs, need_all, jobs):
    """scan_source of every job, in their order. In a large library several processes share the files; where
    they cannot run, or one of them dies, this one reads them all."""
    one = functools.partial(scan_source, root, rxs, need_all)
    n = processes() if len(jobs) >= PARALLEL_FILES else 1
    if n > 1:
        try:
            with concurrent.futures.ProcessPoolExecutor(n, multiprocessing.get_context("fork")) as pool:
                return list(pool.map(one, jobs, chunksize=32))
        except (OSError, ImportError, NotImplementedError, concurrent.futures.BrokenExecutor) as e:
            log.info("one process reads all files: %s", e)
    return [one(job) for job in jobs]


def block_text(lines, b):
    where_in = " > ".join(b[2]) or "(no heading)"
    lines_txt = f"line {b[0]}" if b[0] == b[1] else f"lines {b[0]}-{b[1]}"
    return f"-- {lines_txt} | {where_in}\n" + shown(lines, b)


def cited(text, stem, stems):
    """Whether text names the file with this stem, with or without .md. An occurrence does not count
    where a longer file name of the library (stems: every source file's stem, sorted) starts at the
    same place: a name is not credited to a file whose name is only its beginning."""
    i = bisect.bisect_right(stems, stem)
    longer = []
    while i < len(stems) and stems[i].startswith(stem):
        longer.append(stems[i])
        i += 1
    start = text.find(stem)
    while start >= 0:
        if text.startswith(".md", start + len(stem)) or not any(text.startswith(t, start) for t in longer):
            return True
        start = text.find(stem, start + 1)
    return False


class Out:
    """Output with a character budget; what does not fit is counted for the last line."""

    def __init__(self, budget):
        self.parts, self.used, self.budget, self.left = [], 0, budget, []
        self.metadata_omitted = 0

    def add(self, text, what=None):
        # Evidence is never silently clipped. Metadata is bounded too; long queues
        # must not consume the context reserved for actual evidence.
        room = max(0, self.budget - self.used - 1)
        if len(text) > room and what:
            self.left.append(what)
            return False
        if what is None and len(text) > min(room, 768):
            self.metadata_omitted += 1
            text = text[:max(0, min(room, 768) - 30)] + ' ... (metadata shortened)'
            text = text[:room]
        if text:
            self.parts.append(text)
            self.used += len(text) + 1
        return True

    def names(self, title, names):
        """File names, comma separated, in lines of at most LINE_CHARS; those that do not fit are left out
        without a note (they are no evidence), and some room stays for the lines that follow."""
        room, line = self.budget - self.used - LINE_CHARS // 2, title
        for k, name in enumerate(names):
            if room < len(line) + len(name) + 3:
                break
            if len(line) + len(name) + 2 > LINE_CHARS and line.strip() and line != title:
                self.add(line.rstrip())
                room, line = room - len(line), "  "
            line += name + (", " if k + 1 < len(names) else "")
        if line.strip() and line != title:
            self.add(line.rstrip().rstrip(","))


def ask(root, groups, need_all=False, entities=False, max_files=5, per_file=4, per_summary=8, budget=12000, mode="L2", diagnostic=False, manifest=None, stats=None, include_secondary=False):
    """Search the library and return the evidence text.

    When stats is a dict it is filled with counters about the search (for usage logging), the time of
    each stage, and two name lists: "ranked", every source file with hits in the order found, and
    "summaries", the summary files read. The returned text does not depend on it.
    """
    started = time.monotonic()
    marks = {}  # stage -> milliseconds
    lap = [time.perf_counter()]

    def mark(stage):
        now = time.perf_counter()
        marks[stage] = marks.get(stage, 0) + int((now - lap[0]) * 1000)
        lap[0] = now
    read_paths = set()
    names = library_names(root)
    summ = summary_files(root, names)
    spec_text = "\n".join(read_lines(os.path.join(root, summ["spec"]))) if "spec" in summ else ""
    if "spec" in summ:
        read_paths.add(summ["spec"])
    expanded = expand(groups, spec_text)
    rxs = [wording_re(w) for w, _ in expanded]
    keep = functools.partial(enough, len(rxs), need_all)
    out = Out(budget)
    summary_hits, searched, found, secondary_hits = {}, 0, [], 0
    index_state, notes_hits, entity_hits = "skipped", 0, 0
    group_hits, shown_named = [0] * len(rxs), 0
    out.add(f"library: {root}")
    for k, (words, notes) in enumerate(expanded, 1):
        out.add(f"keyword {k}: {' | '.join(words)}" + (f"  [added: {'; '.join(notes)}]" if notes else ""))
    out.add(f"match: {'every keyword in one block' if need_all else 'any keyword'}")

    def finish():
        if out.left or out.metadata_omitted:
            # Bounded control footer is separate from the expandable evidence window.
            locations = '; '.join(out.left[:8])[:700]
            footer = ('\nnot shown (output cap): ' + locations +
                      f'; omitted blocks: {len(out.left)}; shortened metadata: {out.metadata_omitted}' +
                      '\nEvidence incomplete: expand the budget or read the listed full line ranges.')
            out.parts.append(footer)
        if diagnostic:
            print(json.dumps({"mode": mode, "backend": "local", "script_invocations": 1,
                              "files_read": len(read_paths), "escalation": "agent-managed",
                              "omitted_blocks": len(out.left), "elapsed_seconds": round(time.monotonic()-started, 6),
                              "actual_tokens": None}, sort_keys=True), file=sys.stderr)
        text = "\n".join(out.parts) + "\n"
        mark("output_ms")
        if stats is not None:
            stats.update(added_wordings=sum(len(n) for _, n in expanded), summary_hits=summary_hits,
                         sources_searched=searched, sources_hit=len(found),
                         sources_shown=min(len(found), max_files), truncated_files=len(found) > max_files,
                         truncated_chars=bool(out.left), omitted_blocks=len(out.left),
                         metadata_omitted=out.metadata_omitted, output_chars=len(text), index=index_state,
                         notes_hits=notes_hits, entity_hits=entity_hits, secondary_hits=secondary_hits,
                         include_secondary=include_secondary, group_hits=group_hits, shown_named=shown_named,
                         stages=marks, cpus=processes(), summaries=sorted(summ.values()),
                         ranked=[x[0] for x in found])
        return text

    card_text = ""     # every status card block holding the keywords: the files it names rank first
    index_groups = {}  # file -> keyword groups its file index lines hold (canonical or source file name)
    any_hit = False
    for key in SUMMARY_ORDER:
        if key == "spec" or key not in summ:
            continue
        read_paths.add(summ[key])
        lines, hits = (line_hits if key == "index" else file_hits)(os.path.join(root, summ[key]), rxs)
        hits = [h for h in hits if keep(h[1])]
        summary_hits[key] = len(hits)
        if key == "status_card":
            card_text = "\n".join("\n".join(lines[b[0] - 1:b[1]]) for b, _ in hits)
        elif key == "index":
            for b, got in hits:
                for f in NAMED_RE.findall(lines[b[0] - 1]):
                    index_groups[f] = index_groups.get(f, frozenset()) | got
        cap = 15 if key in ("status_card", "index") else per_summary
        out.add(f"\n== {key}: {summ[key]} | {len(hits)} blocks | {len(lines)} lines")
        for k, (b, _) in enumerate(hits):
            if k >= cap:
                out.add(f"({len(hits) - k} more blocks; read by line number)")
                break
            out.add(block_text(lines, b), f"{summ[key]} lines {b[0]}-{b[1]}")
        any_hit = any_hit or bool(hits)
    missing = [k for k in SUMMARY_ORDER if k not in summ]
    if missing:
        out.add("summary files not found: " + ", ".join(names[k] for k in missing))

    # Quick notes are searched every time: a note taken today is not filed yet. They come before the
    # sources, apart, and stay unconfirmed until filed.
    notes_dir = os.path.join(root, names["notes_dir"])
    if os.path.isdir(notes_dir):
        nfound = []
        for f in sorted(os.listdir(notes_dir), reverse=True):  # YYYYMMDD-HHMM names: newest first
            if f.endswith(".md") and allowed_file(root, os.path.join(notes_dir, f)):
                read_paths.add(names["notes_dir"] + "/" + f)
                lines, hits = file_hits(os.path.join(notes_dir, f), rxs)
                hits = [h for h in hits if keep(h[1])]
                if hits:
                    nfound.append((f, lines, hits))
        notes_hits = len(nfound)
        shown_notes = min(NOTES_SHOWN, max(1, max_files))
        out.add(f"\n== quick notes (not yet filed, unconfirmed) | {len(nfound)} with hits")
        for f, lines, hits in nfound[:shown_notes]:
            where = f"{names['notes_dir']}/{f}"
            out.add(f"\n= {where} | {len(hits)} blocks | {len(lines)} lines")
            for k, (b, _) in enumerate(hits):
                if k >= NOTE_BLOCKS:
                    out.add(f"({len(hits) - k} more blocks in this note)")
                    break
                out.add(block_text(lines, b), f"{where} lines {b[0]}-{b[1]}")
        if len(nfound) > shown_notes:
            out.add("also in the quick notes: " + ", ".join(f for f, _, _ in nfound[shown_notes:shown_notes + 15])
                    + (" ..." if len(nfound) > shown_notes + 15 else ""))
    mark("summary_ms")

    if mode == "L1":
        if manifest:
            kbwork.private_output(manifest, json.dumps({'schema': 1, 'root': os.path.realpath(root),
                'scope': 'L1 summaries only', 'coverage_complete': False, 'summaries': summ,
                'candidates': []}, ensure_ascii=False), root)
        out.add("L1 summary window only: verify sufficiency; escalate to L2 for sources, conflicts or missing evidence.")
        return finish()

    skip = set(summ.values())
    files = [f for f in os.listdir(root) if allowed_file(root, os.path.join(root, f)) and not ignored(f, names)
             and f not in skip]
    searched = len(files)
    # The optional cache only narrows candidates; original matching and evidence stay authoritative.
    candidates = None
    index = None
    words = [w for forms, _ in expanded for w in forms if w]
    # A short OR term requires full text scanning in trigram FTS; reading the
    # database and then source files duplicates work. Direct search preserves recall.
    use_index = bool(words) and all(len(kbindex.searchfold(w)) >= 3 for w in words)
    # KB_INDEX: unset or "auto" uses an index this machine already holds and otherwise scans
    # directly (a fresh checkout answers one or two questions, far fewer than a build costs);
    # "1" also builds a cold one, for a checkout that stays; "0" never uses one.
    setting = os.environ.get("KB_INDEX", "auto")
    paths = [os.path.join(root, f) for f in files]
    if setting != "0" and use_index:
        if setting != "1" and not kbindex.is_warm(root, paths):
            index_state = "cold"
            log.info("no warm index on this machine; scanning %d files directly", len(files))
        else:
            try:
                index = kbindex.Index(root)
                index.refresh(paths)
                candidates = index.candidates([w for words, _ in expanded for w in words])
                index_state = "used"
            except (OSError, ValueError, sqlite3.Error):
                index_state = "degraded"
                log.warning("index unavailable; using direct file search")
            finally:
                if index:
                    index.close()
    rank = {}  # file -> (keyword groups it holds anywhere, its document date)
    jobs = []  # (file, keyword groups its name or index line holds)
    for f in files:
        if candidates is not None and f not in candidates and f not in index_groups:
            continue
        read_paths.add(f)
        name_got = frozenset(k for k, rx in enumerate(rxs) if rx and rx.search(f[:-3]))
        jobs.append((f, name_got | index_groups.get(f, frozenset())))
    for (f, name_got), (hits, date) in zip(jobs, scan_sources(root, rxs, need_all, jobs)):
        if hits:
            in_meta = any(b[3] == "front matter" for b, _ in hits)
            held = name_got.union(*(got for _, got in hits))
            rank[f] = (len(held), date)
            for k in held:
                group_hits[k] += 1
            found.append((f, hits, bool(name_got), in_meta))
    mark("scan_ms")
    stems = sorted(f[:-3] for f in files if f.endswith(".md")) if card_text else []
    named = {x[0] for x in found if card_text and cited(card_text, x[0][:-3], stems)}
    # secondary sources last (unless asked for); then more keywords held; then files the status card
    # names (after the keywords: a card names many files for one common keyword, and they would fill the
    # window ahead of files holding every keyword); then a keyword in the file name (or its source file name in the index); then in the front
    # matter; then the newer document date (undated after dated); then more blocks; then by name
    secondary = () if include_secondary else secondary_prefixes(root)
    secondary_hits = sum(1 for x in found if secondary and x[0].startswith(secondary))

    def order(x):
        f = x[0]
        groups, date = rank[f]
        return (bool(secondary) and f.startswith(secondary), -groups, f not in named, not x[2], not x[3],
                not date, -int(date.replace("-", "")) if date else 0, -len(x[1]), f)
    found.sort(key=order)
    shown_named = sum(x[0] in named for x in found[:max_files])
    mark("rank_ms")
    if manifest:
        # Preserve full navigation outside the short conversational window.
        inventory = {'schema': 1, 'root': os.path.realpath(root), 'scope': 'eligible root source files',
                     'coverage_complete': False, 'summaries': summ,
                     'candidates': [{'path': f, 'text_sha256': kbwork.sha('\n'.join(read_lines(os.path.join(root, f)))),
                                     'blocks': [{'start_line': b[0], 'end_line': b[1]} for b, _ in hits]}
                                    for f, hits, _, _ in found]}
        kbwork.private_output(manifest, json.dumps(inventory, ensure_ascii=False, indent=2), root)
    log.debug("source files with hits: %d (in the name: %d, in the front matter: %d)",
              len(found), sum(x[2] for x in found), sum(x[3] for x in found))
    out.add(f"\n== source files | {len(files)} searched | {len(found)} with hits"
            + (f" (showing {min(len(found), max_files)})" if found else ""))
    if secondary_hits:
        out.add(f"secondary sources ranked last: {secondary_hits} with hits; rerun with --include-secondary "
                "when the question is about who said what or when, or the other sources do not answer it")
    # names only, so that the reader can open the next files instead of searching again; part of the
    # budget is kept for them, since a broad question is where the blocks use it up
    after = found[max_files:]
    following = [f"{f} ({len(h)})" for f, h, _, _ in after[:NEXT_FILES]]
    kept = min(budget // NAMES_SHARE, sum(len(x) + 2 for x in following) + LINE_CHARS // 2) if following else 0
    out.budget -= kept
    for f, hits, in_name, in_meta in found[:max_files]:
        lines = read_lines(os.path.join(root, f))
        tag = (" | named in the status card" if f in named else "") + (" | keyword in the file name"
               if in_name else " | keyword in the front matter" if in_meta else "")
        out.add(f"\n= {f} | {len(hits)} blocks | {len(lines)} lines{tag}")
        for k, (b, _) in enumerate(hits):
            if k >= per_file:
                out.add(f"({len(hits) - k} more blocks in this file)")
                break
            out.add(block_text(lines, b), f"{f} lines {b[0]}-{b[1]}")
    out.budget += kept
    if following:
        out.names("next in rank (blocks): ", following)
        by_name = [x[0] for x in after[NEXT_FILES:] if x[2]]
        if by_name:
            out.names("further down, with a keyword in the file name: ", by_name[:NAMED_FILES])
            if len(by_name) > NAMED_FILES:
                out.add(f"({len(by_name) - NAMED_FILES} more with a keyword in the file name)")
    if len(found) > MANY_FILES:
        out.add(f"many files hit ({len(found)}): add a keyword for the subject or occasion, or rerun with --all "
                "(every keyword in one block) to narrow")
    any_hit = any_hit or bool(found)

    ents = kbconf.entity_list(spec_text) or [] if spec_text else []
    ent_dir = os.path.join(root, names["entities_dir"])
    if os.path.isdir(ent_dir):
        pages = [f"{names['entities_dir']}/{n}.md" for n, al in ents
                 if allowed_file(root, os.path.join(ent_dir, f"{n}.md")) and any(rx and any(rx.fullmatch(x) for x in [n] + al) for rx in rxs)]
        entity_hits += len(pages)
        if pages:
            out.add("entity pages for these keywords: " + ", ".join(pages))
        if entities:
            for f in sorted(os.listdir(ent_dir)):
                if not f.endswith(".md") or not allowed_file(root, os.path.join(ent_dir, f)):
                    continue
                read_paths.add(names["entities_dir"] + "/" + f)
                lines, hits = file_hits(os.path.join(ent_dir, f), rxs)
                hits = [h for h in hits if keep(h[1])]
                if hits:
                    entity_hits += 1
                    out.add(f"\n= {names['entities_dir']}/{f} | {len(hits)} blocks")
                    for b, _ in hits[:per_file]:
                        out.add(block_text(lines, b), f"{f} lines {b[0]}-{b[1]}")

    queue = os.path.join(root, names["consolidation_queue"])
    if allowed_file(root, queue):
        read_paths.add(names["consolidation_queue"])
        qtext = "\n".join(read_lines(queue))
        waiting = [x[0] for x in found if x[0] in qtext]
        out.add(f"consolidation queue: present; files above still waiting: {', '.join(waiting) or 'none'}")
    if not any_hit:
        out.add("\nno match in the library" + (" (only in the quick notes above)" if notes_hits else ""))
    return finish()



# ---------- history: earlier versions from git ----------

def git_out(root, *args):
    p = subprocess.run(["git", "-C", root, "-c", "core.quotepath=false", *args], stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout).strip())
    return p.stdout


def history(root, name, words=(), at="", limit=20):
    names = library_names(root)
    if ignored(os.path.basename(name), names) or "/" in name.strip("/") and not name.startswith(names["entities_dir"] + "/"):
        return f"not a knowledge file of this library: {name}\n"
    out = []
    if at:
        text = git_out(root, "show", f"{at}:{name}")
        lines = text.replace("\r\n", "\n").split("\n")
        date = git_out(root, "log", "-1", "--format=%h %ad", "--date=short", at).strip()
        out.append(f"{name} as of {date} (superseded version unless it is the current one) | {len(lines)} lines")
        rx = wording_re(words)
        if rx:
            hits = [b for b in blocks(lines) if rx.search("\n".join(lines[b[0] - 1:b[1]]))]
            out.append(f"blocks with {' | '.join(words)}: {len(hits)}")
            out += [block_text(lines, b) for b in hits[:15]]
        else:
            out.append("(no words given: the headings)")
            out += [f"  line {i}: {ln}" for i, ln in enumerate(lines, 1) if HEADING_RE.match(ln)][:60]
        return "\n".join(out) + "\n"
    log_fmt = ["--format=%h %ad %s", "--date=short"]
    versions = git_out(root, "log", "--follow", f"-n{limit}", *log_fmt, "--", name).strip().split("\n")
    versions = [v for v in versions if v]
    out.append(f"{name}: {len(versions)} version(s) (newest first, at most {limit})")
    out += [f"  {v}" for v in versions]
    for w in words:
        found = git_out(root, "log", "--follow", "-S", w, *log_fmt, "--", name).strip().split("\n")
        found = [x for x in found if x]
        out.append(f"commits where \"{w}\" appeared or vanished: {len(found)}")
        out += [f"  {x}" for x in found[:limit]]
    out.append("next: history ROOT FILE --at <hash> [--words ...] shows that version")
    return "\n".join(out) + "\n"


def toc(path):
    lines = read_lines(path)
    size = sum(len(x) + 1 for x in lines)
    heads = [(i + 1, len(m.group(1)), m.group(2)) for i, ln in enumerate(lines)
             for m in [HEADING_RE.match(ln)] if m]
    out = [f"{os.path.basename(path)} | {size} characters, {len(lines)} lines | headings: {len(heads)}"]
    starts = [1] + [h[0] for h in heads]
    ends = [h[0] - 1 for h in heads] + [len(lines)]
    titles = [(0, "(before the first heading)")] + [(lv, t) for _, lv, t in heads]
    for start, end, (level, title) in zip(starts, ends, titles):
        body = lines[start - 1:end] if level == 0 else lines[start:end]
        if level == 0 and not any(x.strip() for x in body):
            continue
        chars = sum(len(x) + 1 for x in body)
        items = sum(1 for x in body if ITEM_RE.match(x))
        rows = sum(1 for x in body if is_table_row(x) and not is_separator(x))
        extra = (f" | {items} items" if items else "") + (f" | {rows} table rows" if rows else "")
        out.append(f"{start}-{end} | {'#' * level + ' ' if level else ''}{title} | {chars} characters{extra}")
    return "\n".join(out) + "\n"



def read_range(root, name, start, end):
    """Read complete evidence lines; never silently cut a qualification at a character cap."""
    path = os.path.realpath(os.path.join(root, name))
    base = os.path.realpath(root)
    if os.path.commonpath([base, path]) != base or not os.path.isfile(path):
        raise ValueError("not a file inside this library")
    names = library_names(root)
    relative = os.path.relpath(path, base).replace(os.sep, "/").split("/")
    if (ignored(os.path.basename(path), names) or
            (len(relative) > 1 and (len(relative) != 2 or relative[0] not in
                                   (names["entities_dir"], names["notes_dir"])))):
        raise ValueError("not a knowledge file in the allowed root/entities/notes scope")
    if start < 1 or end < start:
        raise ValueError("invalid line range")
    lines = read_lines(path)
    return "\n".join(f"{i}: {lines[i-1]}" for i in range(start, min(end, len(lines))+1)) + "\n"

def main():
    kbconf.utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("find", help="matching blocks of the library's files")
    p.add_argument("root", help="library root folder")
    p.add_argument("keywords", nargs="+")
    p.add_argument("--file", default="", help="only files whose name contains this")
    p.add_argument("--in", dest="folder", default="", help="a subfolder of the library instead of its root")
    p.add_argument("--all", action="store_true", help="a block must hold every keyword")
    p.add_argument("--max-blocks", type=int, default=30)
    p.add_argument("--max-per-file", type=int, default=10)
    p.add_argument("--max-chars", type=int, default=12000)
    p = sub.add_parser("toc", help="sections of one file with line ranges")
    p.add_argument("file")
    p = sub.add_parser("ask", help="one search for a question: summary files, index, sources, notes")
    p.add_argument("root", help="library root folder")
    p.add_argument("--q", action="append", required=True, metavar="WORDING[|WORDING...]",
                   help="one keyword with its wordings, separated by | (repeatable)")
    p.add_argument("--all", action="store_true", help="a block must hold a wording of every keyword")
    p.add_argument("--entities", action="store_true", help="also search the entities folder")
    p.add_argument("--mode", choices=["L1", "L2", "L3", "L4"], default="L2")
    p.add_argument("--diagnostic", action="store_true")
    p.add_argument("--manifest", help="private source-locator JSON outside the library")
    p.add_argument("--max-files", type=int, default=None)
    p.add_argument("--max-chars", type=int, default=None)
    p.add_argument("--include-secondary", action="store_true",
                   help="rank secondary sources (_kb.json query.secondary) like any other file")
    p = sub.add_parser("read", help="complete evidence lines inside a library")
    p.add_argument("root")
    p.add_argument("file")
    p.add_argument("--start", type=int, required=True)
    p.add_argument("--end", type=int, required=True)
    p = sub.add_parser("history", help="earlier versions of one file from git")
    p.add_argument("root")
    p.add_argument("file", help="file name relative to the library root")
    p.add_argument("--words", nargs="*", default=[], help="when a wording appeared or vanished; with --at, its blocks")
    p.add_argument("--at", default="", help="a commit: show the file as it was then")
    p.add_argument("--limit", type=int, default=20)
    kbconf.add_log_args(ap)
    a = ap.parse_args()
    kbconf.setup_logging(a.log_level)
    if a.cmd == "ask":
        if not os.path.isdir(a.root):
            print(f"not a library folder: {a.root}", file=sys.stderr)
            return 2
        defaults = {"L1": (1, 4000), "L2": (5, 12000), "L3": (10, 24000), "L4": (5, 16000)}
        files, chars = defaults[a.mode]
        if (a.max_files is not None and a.max_files < 0) or (a.max_chars is not None and a.max_chars < 1):
            ap.error("file budget must be nonnegative and character budget positive; expand when evidence is incomplete")
        sys.stdout.write(ask(a.root, a.q, a.all, a.entities,
                             a.max_files if a.max_files is not None else files,
                             budget=a.max_chars if a.max_chars is not None else chars,
                             mode=a.mode, diagnostic=a.diagnostic, manifest=a.manifest,
                             include_secondary=a.include_secondary))
        return 0
    if a.cmd == "read":
        try:
            sys.stdout.write(read_range(a.root, a.file, a.start, a.end))
        except (ValueError, OSError) as e:
            print(str(e), file=sys.stderr)
            return 2
        return 0
    if a.cmd == "history":
        try:
            sys.stdout.write(history(a.root, a.file, a.words, a.at, a.limit))
        except RuntimeError as e:
            print(f"git failed: {e}")
            return 3
        return 0
    if a.cmd == "toc":
        if not os.path.isfile(a.file):
            print(f"not a file: {a.file}", file=sys.stderr)
            return 2
        sys.stdout.write(toc(a.file))
        return 0
    where = os.path.join(a.root, a.folder) if a.folder else a.root
    if not os.path.isdir(where) or (a.folder and (os.path.isabs(a.folder) or ".." in a.folder.replace("\\", "/").split("/"))):
        print(f"not a library folder: {where}", file=sys.stderr)
        return 2
    sys.stdout.write(find(a.root, a.keywords, a.file, a.folder, a.all, a.max_blocks, a.max_per_file, a.max_chars))
    return 0


if __name__ == "__main__":
    sys.exit(main())
