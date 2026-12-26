#!/usr/bin/env python3
"""Evidence check for the status card: are the exact values of each item found in its basis files?

Report only; never changes a file. An item is a numbered line, or any other line that carries a basis
link ([[file]], [[file|label]], [[file#section]] or a Markdown link to a .md file); front matter, code
blocks and headings are skipped. The check takes the values a reader would rely on and looks each one
up in the linked files and in their names:

  - dates: 2026-03-05, 2026-03, 2026/3/5, 2026.3.5, 20260305, 2026年3月5日, 2026年3月, 3月5日; a date
    counts as found when the basis file has the same day (or month) in any of these forms, or writes
    the day without a year (3月5日, 3/5, 0305) and names the year somewhere
  - quotes: text in “”, 「」, 『』 or "" of at least 6 characters when it holds CJK, else 15
  - numbers: with a decimal point (5.6), thousands separators (12,000), a suffix (12%, 3万, 42K)
    or at least four digits (2026; 0305 also counts as found when the file has that day)
Small plain integers, derived values and paraphrase are not checked: the "quote or no change"
rule of the skill covers them. A value is found when it occurs in a basis file with no digit
right before or after it, after both sides are folded (full-width to half-width, spaces dropped).

A numbered item without a basis link is reported as "no basis link". A basis file that is not in the
sources folders is reported as missing, and that item's values are not judged.

  python3 evidence_check.py STATUS_CARD --sources DIR [--sources DIR ...] [--old OLD_CARD]
                            [--item N|WORDS ...] [--line L ...]

DIR holds the basis files: a work folder with copies, or the library root itself when it is on disk
(subfolders are searched too, so entity pages are found); with several, the first one that has a file
wins. --old checks only what a change brought in: items whose wording is not in OLD_CARD, and of a
changed item only the values its old wording lacks and those whose basis file is no longer linked; a
new or changed line below a section heading that has no basis link is reported too, numbered or not. --item limits the check to those items: a number,
or the opening words of an item without one; --line to the items on those lines.
stdout: one line per suspect and a summary line. stderr: log.
Exit code: 0 report printed (suspects or not); 2 bad arguments or unreadable file; 3 nothing was
checked (no item matched), which is never a pass.
"""
import argparse
import difflib
import logging
import os
import re
import sys
import unicodedata

log = logging.getLogger("evidence_check")
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s.%(funcName)s:%(lineno)d - %(message)s"

ITEM_RE = re.compile(r"^\s*(?:第\s*(\d+)\s*条\s*[：:、.]?|item\s*(\d+)\s*[:.]|(\d+)\s*(?:[、．)）]|\.(?!\d)))\s*", re.I)
HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s")
LEAD_RE = re.compile(r"^[\s|>*+•-]+")   # list, table, quote and emphasis marks before the wording
WIKI_RE = re.compile(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]")
MDLINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+?\.md)(?:#[^)]*)?\)")
DATE_RES = [
    re.compile(r"(?<!\d)(?P<y>\d{4})\s*年\s*(?P<m>\d{1,2})\s*月(?:\s*(?P<d>\d{1,2})\s*[日号])?"),
    re.compile(r"(?<![\d.])(?P<y>\d{4})(?P<sep>[-/.])(?P<m>\d{1,2})(?:(?P=sep)(?P<d>\d{1,2}))?(?!\d)"),
    re.compile(r"(?<!\d)(?P<y>20\d{2})(?P<m>\d{2})(?P<d>\d{2})(?!\d)"),
    re.compile(r"(?<!\d)(?P<m>\d{1,2})\s*月\s*(?P<d>\d{1,2})\s*[日号]"),
]
MMDD_RE = re.compile(r"(?<!\d)(?P<m>\d{2})(?P<d>\d{2})(?!\d)")
# Forms that are a day only in a basis file: in a card 3/5 may be a share and 0305 is checked as a number.
SOURCE_DATE_RES = DATE_RES + [re.compile(r"(?<![\d./])(?P<m>\d{1,2})/(?P<d>\d{1,2})(?![\d/])"), MMDD_RE]
QUOTE_RE = re.compile(r"“([^”\n]+)”|「([^」\n]+)」|『([^』\n]+)』|\"([^\"\n]+)\"")
NUMBER_RE = re.compile(r"(?<![\d.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s*(%|‰|万|亿|千|百万|K|M|B)?(?![\d])")
CJK_RE = re.compile(r"[㐀-鿿]")
SPACE_RE = re.compile(r"\s+")
OPENING = 12   # characters an item keeps at its start, its subject, however much of the rest is rewritten


def read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().replace("\r\n", "\n")
    except OSError as e:
        log.error("cannot read: %s", e)
        sys.exit(2)


def fold(text):
    """Full-width to half-width (NFKC), spaces dropped: 2０26 年 ３ 月 -> 2026年3月."""
    return SPACE_RE.sub("", unicodedata.normalize("NFKC", text))


def strip_frontmatter(lines):
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                return i + 1, lines[i + 1:]
    return 0, lines


def items(text, sections=False):
    """The items of a card: (line number, item number or None, wording). Numbered lines and lines with a
    basis link; sections=True adds the other lines below a section heading (## or deeper), which state
    something without naming its basis."""
    offset, lines = strip_frontmatter(text.split("\n"))
    out, in_code, in_section = [], False, False
    for i, line in enumerate(lines, offset + 1):
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code or not line.strip():
            continue
        heading = HEADING_RE.match(line)
        if heading:
            in_section = in_section or len(heading.group(1)) > 1
            continue
        m = ITEM_RE.match(line)
        if m:
            out.append((i, next(g for g in m.groups() if g), line[m.end():].strip()))
        elif links(line) or (sections and in_section):
            out.append((i, None, LEAD_RE.sub("", line).strip()))
    return out


def links(text):
    found = [m.group(1).strip() for m in WIKI_RE.finditer(text)]
    found += [os.path.basename(m.group(1)) for m in MDLINK_RE.finditer(text)]
    seen, out = set(), []
    for name in found:
        stem = name[:-3] if name.lower().endswith(".md") else name
        if stem and stem not in seen:
            seen.add(stem)
            out.append(stem)
    return out


def dates(text, patterns):
    """The dates in text, [(as written, (year or None, month, day or None))], and text without them."""
    found = []

    def take(m):
        part = m.groupdict()
        y, mo, d = (int(part[k]) if part.get(k) else None for k in "ymd")
        if not 1 <= mo <= 12 or (d is not None and not 1 <= d <= 31):
            return m.group(0)
        found.append((m.group(0).strip(), (y, mo, d)))
        return " "
    for rx in patterns:
        text = rx.sub(take, text)
    return found, text


def candidates(text):
    """The values of one item: (kind, as written, forms that count as found, the day it names or None)."""
    body = unicodedata.normalize("NFKC", MDLINK_RE.sub(" ", WIKI_RE.sub(" ", text)))
    out = []
    for m in QUOTE_RE.finditer(body):
        q = next(g for g in m.groups() if g is not None).strip()
        if len(q) >= (6 if CJK_RE.search(q) else 15):
            out.append(("quote", q, {fold(q)}, None))
            body = body.replace(m.group(0), " ")
    found, body = dates(body, DATE_RES)
    out += [("date", written, set(), day) for written, day in found]
    for m in NUMBER_RE.finditer(body):
        whole, frac, suf = m.group(1), m.group(2) or "", m.group(3) or ""
        if not (frac or suf or "," in whole or len(whole) >= 4):
            continue
        plain = whole.replace(",", "") + frac
        forms = {fold(whole + frac + suf), fold(plain + suf)}
        if len(whole.replace(",", "")) > 3 and "," not in whole:
            forms.add(fold(f"{int(whole):,}" + frac + suf))
        written = m.group(0).strip()
        as_day = dates(written, [MMDD_RE])[0]
        out.append(("number", written, forms, as_day[0][1] if as_day else None))
    return out


def occurs(form, source):
    """form occurs in source with no digit (or decimal part) glued on either side."""
    start = 0
    while True:
        i = source.find(form, start)
        if i < 0:
            return False
        before = source[i - 1] if i > 0 else ""
        after = source[i + len(form):i + len(form) + 2]
        glued_before = before.isdigit() or (before == "." and form[:1].isdigit())
        glued_after = after[:1].isdigit() or (after[:1] in ".," and after[1:2].isdigit() and form[-1:].isdigit())
        if not (glued_before or glued_after):
            return True
        start = i + 1


def evidence(*texts):
    """What values are looked up in: the folded texts, and the dates the texts hold."""
    days = set()
    for t in texts:
        days |= {day for _, day in dates(unicodedata.normalize("NFKC", t), SOURCE_DATE_RES)[0]}
    return [fold(t) for t in texts], days


def holds(basis, forms, day):
    """basis (an evidence() pair) holds one of the forms, or names the day."""
    texts, days = basis
    if any(occurs(f, t) for f in forms for t in texts):
        return True
    if day is None:
        return False
    y, m, d = day
    if d is None:
        return any(known[:2] == (y, m) for known in days)
    if y is None:
        return any(known[1:] == (m, d) for known in days)
    return day in days or ((None, m, d) in days and any(str(y) in t for t in texts))


def index_sources(folders):
    found = {}
    for folder in folders:
        for root, _, files in os.walk(folder):
            for name in files:
                if name.lower().endswith(".md"):
                    found.setdefault(name[:-3], os.path.join(root, name))
    return found


def changed(card, old):
    """The items of card whose wording old does not have, each with the wording it was changed from: the
    one among the old wordings that are gone with the same opening, else the most alike; None for a new
    item."""
    before, now = {t for _, _, t in old}, {t for _, _, t in card}
    gone = [t for _, _, t in old if t not in now]

    def was(text):
        same = [t for t in gone if t[:OPENING] == text[:OPENING]]
        alike = same if len(same) == 1 else difflib.get_close_matches(text, gone, n=1, cutoff=0.5)
        return alike[0] if alike else None
    return [(item, was(item[2])) for item in card if item[2] not in before]


def label(line_no, num, text, n=24):
    if num:
        return f"Item {num} (line {line_no})"
    return f"Line {line_no} ({text if len(text) <= n else text[:n].rstrip() + '…'})"


def utf8_stdio():
    """Windows consoles default to a legacy code page; library names may be CJK."""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            # streams without reconfigure (redirected or replaced): keep their encoding
            pass


def main():
    utf8_stdio()
    ap = argparse.ArgumentParser(description="Evidence check: values of status-card items against their basis files")
    ap.add_argument("card", help="status card (or a draft of it) in the work folder")
    ap.add_argument("--sources", required=True, action="append",
                    help="folder holding the basis files, or the library root (repeatable; the first with a file wins)")
    ap.add_argument("--old", help="the card before the change: check only new and changed items and their new values")
    ap.add_argument("--item", action="append", default=[],
                    help="check only this item: its number, or the opening words of an item without one (repeatable)")
    ap.add_argument("--line", action="append", default=[], type=int, help="check only the item on this line (repeatable)")
    ap.add_argument("--log-level", default=os.environ.get("LOG_LEVEL", "INFO").upper(),
                    choices=["DEBUG", "INFO", "WARNING", "ERROR"], help="default: LOG_LEVEL, else INFO")
    a = ap.parse_args()
    logging.basicConfig(level=a.log_level, format=LOG_FORMAT, stream=sys.stderr)
    folders = [f for f in a.sources if os.path.isdir(f)]
    if len(folders) < len(a.sources):
        log.log(logging.WARNING if folders else logging.ERROR, "sources folder not found: %s",
                ", ".join(f for f in a.sources if f not in folders))
    if not folders:
        sys.exit(2)
    sources = index_sources(folders)
    log.info("card: %s; sources: %s (%d .md files); old card: %s; items: %s", a.card, ", ".join(folders),
             len(sources), a.old or "none", ", ".join(a.item + [f"line {n}" for n in a.line]) or "all")

    card = items(read(a.card), sections=bool(a.old))
    todo = changed(card, items(read(a.old), sections=True)) if a.old else [(item, None) for item in card]
    reason = "no new or changed item" if a.old and not todo else "no item with a basis link"
    if a.item or a.line:
        def wanted(line_no, num, text):
            return {w for w in a.item if w == num or (not num and text.startswith(w))} | {n for n in a.line if n == line_no}
        hits = [(entry, wanted(*entry[0])) for entry in todo]
        for w in [w for w in a.item + a.line if not any(w in h for _, h in hits)]:
            print(f"{'Line' if w in a.line else 'Item'} {w}: not in the card" + (" or not changed" if a.old else ""))
        todo = [entry for entry, h in hits if h]
        reason = "no such item"
    if not todo:
        print(f"Evidence check: nothing was checked: {reason}")
        sys.exit(3)

    cache = {}
    n_values = n_suspect = n_nobasis = n_missing = n_kept = 0
    for (line_no, num, text), before in todo:
        name = label(line_no, num, text)
        stems = links(text)
        if not stems:
            n_nobasis += 1
            print(f"{name}: no basis link")
            continue
        missing = [s for s in stems if s not in sources]
        if missing:
            n_missing += 1
            print(f"{name}: basis file not in sources folder: {', '.join(missing)}")
            continue
        dropped = [s for s in links(before or "") if s not in stems and s in sources]
        for s in stems + dropped:
            if s not in cache:
                cache[s] = evidence(s, read(sources[s]))
        was = evidence(before) if before else None
        for kind, written, forms, day in candidates(text):
            found = any(holds(cache[s], forms, day) for s in stems)
            lost = [s for s in dropped if holds(cache[s], forms, day)] if not found else []
            if was and not lost and holds(was, forms, day):
                n_kept += 1
                continue
            n_values += 1
            if found:
                log.debug("%s: %s %r found", name, kind, written)
                continue
            n_suspect += 1
            print(f"{name}: {kind} not found in {', '.join(stems)}: {written}"
                  + (f" (it is in {', '.join(lost)}, which the old wording linked)" if lost else ""))
    print(f"Evidence check: {len(todo)} items, {n_values} values checked, {n_suspect} not found, "
          f"{n_nobasis} without basis link, {n_missing} with basis file missing"
          + (f"; {n_kept} values kept from the old wording" if a.old else ""))
    log.info("done: %d items, %d values, %d not found", len(todo), n_values, n_suspect)


if __name__ == "__main__":
    main()
