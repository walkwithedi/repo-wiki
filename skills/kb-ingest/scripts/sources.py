#!/usr/bin/env python3
"""Source files that came with converted text: find their entries and add what the text lacks.

A converter turns documents into Markdown and packs the source files whose content is not all in
it (pictures, drawings, scans, unreadable formats) into zips with a list, "list.csv" ("清单.csv").
This script does the mechanical part; reading the pictures is the assistant's (references/sources.md).

  open   unpack the packages into <work>/sources and print what is in them: the Markdown to file
         first, chat tables, source files. Folders already unpacked are taken as they are.
  match  find the library entry of every listed source file. One line each:
           add        <n> <entry> <- <source file> | reasons, pictures
           done       its content was added before
           ambiguous  several entries fit; ask the user
           unmatched  no entry fits; ask the user
         then the picture total against the image limit: "read" or "ask".
         Order of evidence: content hash in the file index, source path written in the entry,
         source file name in the file index (only when a single entry has it).
  links  print the shapes with text and the connections between them, slide by slide (docx, pptx,
         xlsx, xlsm), so the direction of an arrow is read from the file and not guessed.
  add    build a delivery in <out> (changed entries, file index, readme) from <work>/add_<n>.md. The
         text goes to the end of its document as one section; nothing of the entry is changed or removed, which is checked. A
         comment with the source's hash marks it, so a second run finds it done.

State: <work>/sources.json. stdout: result lines; stderr: log lines.
Exit codes: 0 done, 1 nothing to do or an input that cannot be used, 2 wrong usage.
"""
import argparse
import csv
import io
import json
import logging
import os
import re
import shutil
import stat
import sys
import xml.etree.ElementTree as ET
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kbconf  # noqa: E402

log = logging.getLogger("sources")

LISTS = ("list.csv", "清单.csv")
# the columns used, in both list languages
COLUMNS = {"file": ("File in the zip", "包内文件"), "md": ("Markdown file", "对应md"),
           "title": ("Document in it", "md内文档"), "path": ("Source path", "原始路径"),
           "why": ("Code", "原因代码"), "reason": ("Reason", "收集原因"),
           "pictures": ("Pictures", "图片数"), "sha": ("SHA-256", "SHA-256")}
NO_TEXT = {"failed", "format"}      # reasons that mean the package holds no Markdown for the file
PICTURE_LIST = ("_image-list.md", "_图片清单.md")     # where pictures stand; not a document
CHAT_TABLE = "chat_record.csv"
HEADING = {"en": "### Pictures and drawings of the source file", "zh": "### 图示说明（据原文件补充）"}
MARK = "<!-- kb:source-read %s -->"
STATE = "sources.json"
# "> Source path: a/b.docx", "Source path: ...", 原始路径: "..."
PATH_LINE = re.compile(r"^(?:>\s*)?[^\s:：>#|`][^:：|]{0,30}[:：]\s*(\S.*?)\s*$")


# ---------------------------------------------------------------- open

def unpack(path, dest):
    """Unpack a zip into dest; members that would leave it, and links, are refused."""
    root = os.path.realpath(dest)
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            target = os.path.realpath(os.path.join(root, *name.split("/")))
            if name.startswith("/") or os.path.commonpath([root, target]) != root \
                    or stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError("unsafe name in the package: %s" % name)
            if info.is_dir():
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(info) as src, open(target, "wb") as out:
                for block in iter(lambda: src.read(1 << 20), b""):
                    out.write(block)


def read_list(path):
    """Rows of a list as dicts with the keys of COLUMNS; [] when it is another kind of table."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    if not rows:
        return []
    col = {}
    for key, names in COLUMNS.items():
        for n in names:
            if n in rows[0]:
                col[key] = rows[0].index(n)
    if "file" not in col or "path" not in col:
        return []
    return [{k: (r[i].strip() if i < len(r) else "") for k, i in col.items()} for r in rows[1:] if r]


def cmd_open(a):
    base = os.path.join(a.work, "sources")
    os.makedirs(base, exist_ok=True)
    folders = []
    for p in a.package:
        if os.path.isdir(p):
            folders.append(os.path.abspath(p))
            continue
        stem = os.path.splitext(os.path.basename(p))[0]
        dest, n = os.path.join(base, stem), 1
        while os.path.exists(dest):
            n += 1
            dest = os.path.join(base, "%s_%d" % (stem, n))
        try:
            unpack(p, dest)
        except (OSError, ValueError, zipfile.BadZipFile, RuntimeError) as e:
            print("not a usable package: %s (%s)" % (p, e))
            return 1
        folders.append(os.path.abspath(dest))
    items, md, chats, missing = {}, [], set(), []
    for folder in folders:
        lists = []
        for d, _dirs, files in os.walk(folder):
            lists += [os.path.join(d, n) for n in files if n in LISTS]
            if CHAT_TABLE in files:
                chats.add(d)
        packed = []
        for lp in sorted(lists):
            for r in read_list(lp):
                src = os.path.join(os.path.dirname(lp), *r["file"].split("/"))
                packed.append(os.path.dirname(src))
                if not os.path.isfile(src):
                    missing.append(r["file"])
                    continue
                key = (r["path"], r.get("sha", ""))
                old = items.get(key)
                if old is None or (r.get("md") and not old.get("md")):
                    items[key] = dict(r, src=src, list=lp)
        tops = {os.path.join(os.path.dirname(lp), r["file"].split("/")[0]) for lp in lists for r in read_list(lp)}
        for d, _dirs, files in os.walk(folder):
            if any(d == t or d.startswith(t + os.sep) for t in tops):
                continue        # a source file that is Markdown itself is no converted text
            md += [os.path.join(d, n) for n in files if n.lower().endswith(".md")]
    rows = [dict(r, n=i) for i, r in enumerate(items.values(), 1)]
    save(a.work, {"items": rows})
    for p in sorted(md):
        print("%s: %s" % ("picture list" if p.endswith(PICTURE_LIST) else "md", p))
    for d in sorted(chats):
        print("chat tables: %s" % d)
    for m in missing:
        print("missing in the package: %s" % m)
    print("source files: %d" % len(rows))
    return 0 if rows or md or chats else 1


def state_path(work):
    return os.path.join(work, STATE)


def save(work, data):
    with open(state_path(work), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def load(work):
    data = kbconf.load_json(state_path(work)) if os.path.isfile(state_path(work)) else None
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise ValueError("%s is missing: run open first" % state_path(work))
    return data


# ---------------------------------------------------------------- match

def head_and_quotes(text):
    """(line number, value) of the lines that can name a source path: front matter and quote lines
    anywhere, other "label: value" lines only at the top."""
    lines = text.split("\n")
    front = 0
    if lines and lines[0].strip() == "---":
        front = next((i for i, x in enumerate(lines[1:], 1) if x.strip() == "---"), 0)
    for i, x in enumerate(lines):
        if i > max(front, 40) and not x.startswith(">"):
            continue
        m = PATH_LINE.match(x)
        if m:
            yield i, m.group(1).strip("\"'")


def entries_by_path(root, names, wanted):
    """{source path: [(entry, line number of the last line naming it)]} over the topic files."""
    out = {}
    skip = {names["index"], names["consolidation_queue"], "README.md", "CLAUDE.md", "AGENTS.md"}
    for fn in sorted(os.listdir(root)):
        if not fn.endswith(".md") or fn.startswith(("_", ".")) or fn in skip:
            continue
        with open(os.path.join(root, fn), encoding="utf-8", errors="replace") as f:
            text = f.read()
        found = {}
        for i, value in head_and_quotes(text):
            if value in wanted:
                found[value] = i
        for value, i in found.items():
            out.setdefault(value, []).append((fn, i))
    return out


def index_rows(path):
    """(entry, source name, hash) rows of the file index."""
    rows = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for ln in f:
                p = [x.strip() for x in re.split(r"\s*[|｜]\s*", ln.strip().strip("|｜"))]
                if len(p) >= 2 and p[0].endswith(".md"):
                    rows.append((p[0], p[1], p[2] if len(p) > 2 else ""))
    except OSError as e:
        log.warning("file index not read: %s", e)
    return rows


def cmd_match(a):
    data = load(a.work)
    cfg = kbconf.load_library(a.library)
    names = cfg["names"]
    items = data["items"]
    rows = index_rows(os.path.join(a.library, names["index"]))
    by_hash, by_name = {}, {}
    for entry, src, digest in rows:
        if len(digest) >= 12:
            by_hash.setdefault(digest.lower(), set()).add(entry)
        by_name.setdefault(src, set()).add(entry)
    paths = entries_by_path(a.library, names, {it["path"] for it in items})
    total = count = 0
    for it in items:
        sha = it.get("sha", "").lower()
        found = sorted({e for d, es in by_hash.items() if sha and sha.startswith(d) for e in es})
        how = "hash"
        if not found:
            found, how = sorted({e for e, _ in paths.get(it["path"], [])}), "path"
        if not found and not set(it.get("why", "").split(";")) & NO_TEXT:
            found, how = sorted(by_name.get(os.path.basename(it["path"]), ())), "name"
        found = [e for e in found if os.path.isfile(os.path.join(a.library, e))]
        label = "%d %s" % (it["n"], it["path"])
        note = it.get("reason") or it.get("why", "")
        it.update(entry="", how=how, state="unmatched")
        if len(found) > 1:
            it["state"] = "ambiguous"
            print("ambiguous\t%s | %s | entries: %s%s" % (label, note, "; ".join(found[:10]),
                                                          " ... (%d)" % len(found) if len(found) > 10 else ""))
        elif not found:
            print("unmatched\t%s | %s" % (label, note))
        else:
            it["entry"] = found[0]
            with open(os.path.join(a.library, found[0]), encoding="utf-8", errors="replace") as f:
                done = MARK % sha[:16] in f.read()
            it["state"] = "done" if done else "add"
            if done:
                print("done\t%s" % label)
                continue
            count += 1
            total += int(it.get("pictures") or 0)
            print("add\t%d %s <- %s | %s | by %s | %s" % (it["n"], found[0], it["path"], note, how, it["src"]))
    save(a.work, data)
    limit = a.image_limit if a.image_limit is not None else cfg.get("convert", {}).get("image_limit", 10)
    states = [it["state"] for it in items]
    print("total: %d to add, %d done, %d ambiguous, %d unmatched | pictures: %d in %d files, limit %d: %s" % (
        states.count("add"), states.count("done"), states.count("ambiguous"), states.count("unmatched"),
        total, count, limit, "ask" if max(total, count) > limit else "read"))
    return 0


# ---------------------------------------------------------------- links

def local(tag):
    return tag.rsplit("}", 1)[-1]


def shape_text(el):
    """The text of one shape, without that of shapes grouped inside it."""
    out = []
    for p in el.iter():
        if local(p.tag) == "p" and any(local(x.tag) == "t" for x in p.iter()):
            out.append("".join(x.text or "" for x in p.iter() if local(x.tag) == "t"))
    return " / ".join(t.strip() for t in out if t.strip())


def part_links(root):
    """(texts, links) of one slide, drawing or document part. A link is (from, to, arrow at the start,
    arrow at the end, its own text)."""
    skip = set()
    for alt in root.iter():
        if local(alt.tag) == "Fallback":        # the older copy of the same drawing
            skip.update(id(x) for x in alt.iter())
    names, texts, links = {}, [], []
    for el in root.iter():
        kind = local(el.tag)
        if id(el) in skip or kind not in ("sp", "wsp", "cxnSp", "pic", "graphicFrame"):
            continue
        ident = next((x for x in el.iter() if local(x.tag) == "cNvPr"), None)
        text = shape_text(el) if kind != "graphicFrame" else ""      # a table is in the converted text
        if ident is not None:
            names.setdefault(ident.get("id"), text or ident.get("descr") or ident.get("name") or "?")
        ends = {local(x.tag): x.get("id") for x in el.iter() if local(x.tag) in ("stCxn", "endCxn")}
        if ends:
            heads = {local(x.tag): x.get("type", "none") != "none" for x in el.iter()
                     if local(x.tag) in ("headEnd", "tailEnd")}
            links.append((ends.get("stCxn"), ends.get("endCxn"), heads.get("headEnd", False),
                          heads.get("tailEnd", False), text))
        elif text:
            texts.append(text)
    return texts, [(names.get(s, "?"), names.get(e, "?"), h, t, x) for s, e, h, t, x in links]


def cmd_links(a):
    try:
        z = zipfile.ZipFile(a.file)
    except (OSError, zipfile.BadZipFile) as e:
        print("not readable: %s" % e)
        return 1
    parts = []
    with z:
        for n in z.namelist():
            m = re.match(r"(?:ppt/slides/slide(\d+)|(word)/document|xl/drawings/drawing(\d+))\.xml$", n)
            if m:
                parts.append((int(m.group(1) or m.group(3) or 0), n))
        shown = 0
        for no, n in sorted(parts):
            try:
                texts, links = part_links(ET.fromstring(z.read(n)))
            except ET.ParseError as e:
                print("%s: not readable: %s" % (n, e))
                continue
            if not links and not (texts and not n.startswith("word/")):
                continue
            shown += 1
            print("== %s" % n)
            for t in texts:
                print("shape: %s" % t)
            for s, e, head, tail, label in links:
                arrow = "<->" if head and tail else "<-" if head else "->" if tail else "--"
                print("link: %s %s %s%s" % (s, arrow, e, " (%s)" % label if label else ""))
    if not shown:
        print("no shapes with text or connections")
    return 0


# ---------------------------------------------------------------- add

def section_end(lines, start, paths):
    """Line index where the document whose source path stands on line start ends: before the heading
    of the next document in the same entry, else the end of the text."""
    for i, value in head_and_quotes("\n".join(lines)):
        if i > start and lines[i].startswith(">") and value != paths and re.search(r"[/\\]|\.\w{2,5}$", value) \
                and same_label(lines[start], lines[i]):
            j = i
            while j > start and not lines[j].startswith("# "):
                j -= 1
            if j > start:
                while j - 1 > start and lines[j - 1].strip() in ("", "---"):
                    j -= 1
                return j
    end = len(lines)
    while end and not lines[end - 1].strip():
        end -= 1
    return end


def same_label(a, b):
    return re.split(r"[:：]", a.lstrip("> "), maxsplit=1)[0] == re.split(r"[:：]", b.lstrip("> "), maxsplit=1)[0]


def is_addition(old, new):
    """Every line of old is in new, in order."""
    it = iter(new)
    return all(any(x == y for y in it) for x in old)


def cmd_add(a):
    data = load(a.work)
    cfg = kbconf.load_library(a.library)
    heading = HEADING.get(cfg.get("language"), HEADING["en"])
    os.makedirs(a.out, exist_ok=True)
    todo, done, changed, rc = {}, [], [], 0
    for it in data["items"]:
        path = os.path.join(a.work, "add_%d.md" % it["n"])
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as f:
            text = f.read().strip()
        if it.get("state") != "add" or not text:
            print("skipped: add_%d.md (%s)" % (it["n"], it.get("state") if text else "empty"))
            rc = 1
            continue
        todo.setdefault(it["entry"], []).append((it, text))
    for entry, adds in todo.items():
        with open(os.path.join(a.library, entry), encoding="utf-8", newline="") as f:
            raw = f.read()
        old = raw.split("\n")
        lines = list(old)
        for it, text in adds:
            mark = MARK % it.get("sha", "").lower()[:16]
            if mark in raw:
                print("done: %s" % it["path"])
                continue
            where = [i for i, v in head_and_quotes("\n".join(lines)) if v == it["path"] and lines[i].startswith(">")]
            end = section_end(lines, where[-1], it["path"]) if where else section_end(lines, len(lines), "")
            lines[end:end] = ["", heading, "", mark] + text.split("\n")
            done.append(it)
        if lines == old:
            continue
        if not is_addition(old, lines):
            print("refused: %s would lose text" % entry)
            return 1
        out = "\n".join(lines)
        with open(os.path.join(a.out, entry), "w", encoding="utf-8", newline="") as f:
            f.write(out if out.endswith("\n") else out + "\n")
        changed.append(entry)
        print("entry: %s (+%d characters)" % (entry, len(out) - len(raw)))
    print("added: %d source files into %d entries" % (len(done), len(changed)))
    if not changed:
        return 1
    # package.py wants these two in every delivery; no entry is new, so the index stays as it is
    names = cfg["names"]
    shutil.copyfile(os.path.join(a.library, names["index"]), os.path.join(a.out, names["index"]))
    with open(os.path.join(a.out, names["readme"]), "w", encoding="utf-8", newline="\n") as f:
        f.write("%s\n\n" % heading.lstrip("# ") + "".join("%s <- %s\n" % (it["entry"], it["path"]) for it in done))
    return rc


def main(argv=None):
    kbconf.utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    kbconf.add_log_args(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("open", help="unpack packages and list what is in them")
    p.add_argument("package", nargs="+", help="zip, or a folder it was unpacked into")
    p.add_argument("--work", required=True)
    p = sub.add_parser("match", help="find the library entry of every source file")
    p.add_argument("--work", required=True)
    p.add_argument("--library", required=True)
    p.add_argument("--image-limit", type=int)
    p = sub.add_parser("links", help="shapes and connections of a docx, pptx or xlsx")
    p.add_argument("file")
    p = sub.add_parser("add", help="build the changed entries from <work>/add_<n>.md")
    p.add_argument("--work", required=True)
    p.add_argument("--library", required=True)
    p.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    kbconf.setup_logging(a.log_level)
    try:
        return {"open": cmd_open, "match": cmd_match, "links": cmd_links, "add": cmd_add}[a.cmd](a)
    except (ValueError, kbconf.ConfigError) as e:
        print("error: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
