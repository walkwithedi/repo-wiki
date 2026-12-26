#!/usr/bin/env python3
"""The mechanical steps of intake in few calls: fast intake of one item in two calls (references/fast.md),
and full intake of a whole batch in two calls (scan-batch, file-batch): Check 1, step 2 and step 4
before the assistant places the items, and step 4, output and delivery preparation after.

  scan SOURCE --library ROOT --work WORK --n N [--spec SPEC] [--max-heading-len N] [--no-convert]
      Copies the library's file index into WORK when it is not there yet; checks the source for a
      duplicate upload by content hash and source name (index_tool.py check); stops there on a content
      hash hit. Otherwise converts the source when the library's convert setting is on (convert.py),
      cleans it into WORK/body_N.md (clean.py), reads the document date (meta.py date) and lists the
      Table B wordings in the body (meta.py terms). Prints one card: the duplicate result, the date,
      the size, the headings with line numbers and the opening text, the term hits.
  file --n N --library ROOT --work WORK --partition P --topic T --type T --title T --orig NAME
       [--source FILE] [--same-version | --distinct] [--close-read] [--backend github|local] [--max-len N]
      Builds the file name (meta.py name) and checks it against the index copy. A name already in
      the index stops with exit 3 and the row, unless --same-version says the item is the next version
      of that file; then the row is updated. A new name whose short title differs from indexed ones
      only by a trailing version marker, date or copy number (a possible version family, index_tool.py
      family_key) stops with exit 3 and those rows, unless --distinct says it is a series item or
      different material. Assembles WORK/head_N.md and WORK/body_N.md into
      WORK/out_N/<name> (assemble.py, with the original kept when the library keeps originals), adds
      the consolidation pending mark to the head with --close-read, updates the index copy and the
      consolidation queue copy in WORK, and writes both with a short readme into WORK/out_N, ready for
      package.py preview.
  scan-batch SOURCE [SOURCE ...] --library ROOT --work WORK [--start N] [--spec SPEC] [--max-heading-len N]
       [--no-convert]
      scan for every item of a batch in one call, numbered from --start, plus for each body the Table E
      names and aliases it holds and the status-card lines that name them (in place of searching every
      name by hand), and a batch summary: duplicate uploads, items whose original must be read by
      hand, pictures against the image limit.
  unregistered --library ROOT
      The files that reached the library folder without intake: Markdown files directly in ROOT, no summary
      file, without a row in the file index. Those without metadata whose series has a registered file (same
      partition, topic and type, short titles that differ only in their digits) are to register: the metadata
      of the newest registered one is printed as the pattern for theirs. The others are only named.
  file-batch DECISIONS.json --library ROOT --work WORK --out OUT [--fast] [--backend github|local] [--max-len N]
      Files every decided item of a batch into one output folder. DECISIONS.json is a list
      of {"n", "partition", "topic", "type", "title", "orig", "source" (optional), "same_version"
      (optional), "distinct" (optional), "close_read" (optional, --fast)}; WORK/head_N.md (metadata, section labels and key conclusions)
      and WORK/body_N.md must exist. An item with "in_place": true registers a file that lies in the library
      folder under the name the item builds and has no index row: that file is its body as it is, in place of
      WORK/body_N.md, and "orig" is its own name when left out. Every name is built and checked first (too
      long, already in the index without same_version, a possible version family without distinct, with an
      indexed file or among the batch's own items, two items with one name or one content): any problem lists
      every item to decide and writes nothing. Then each topic file is assembled into OUT, the index copy in WORK is updated (only when
      every item passed) and written into OUT. With --fast (fast intake, a group of items delivered
      together) it also adds the pending mark to close_read items, updates the consolidation queue copy
      and writes queue and readme into OUT, ready for package.py preview. Without it: no consolidation queue, no readme: write the readme by
      the params sections, add entity pages and rewritten summary files, then package.py preview.

The scripts it runs are the ones next to it; their own rules apply unchanged. Nothing in the library
changes here; delivery does that. stdout: the card or the result lines. stderr: log.
Exit codes: 0 ok; 2 bad arguments or unreadable file; 3 stopped for a decision (duplicate upload,
file name in the index, possible version family, name too long, assembly refused).
"""
import argparse
import json
import logging
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import index_tool  # noqa: E402
import kbconf  # noqa: E402
import kbfind  # noqa: E402
import kbusage  # noqa: E402
import meta  # noqa: E402

log = logging.getLogger("prep")
HERE = os.path.dirname(os.path.abspath(__file__))
PENDING_MARK = "<!-- kb:conclusions-pending -->"
TEXT_EXT = (".md", ".txt", ".markdown")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
QUEUE_NOTE_EN = ("Files filed by fast intake whose key conclusions and status-card check are still due. "
                 "Consolidation (kb-ingest) removes each row when it is done.")
QUEUE_HEAD = {
    "en": ["# Consolidation queue", "", QUEUE_NOTE_EN, "",
           "| File | Source file | Filed | Close-read |", "| --- | --- | --- | --- |"],
    "zh": ["# 待整合清单", "",
           "快速入库已落库、还没有补关键结论和核对状态卡的文件。整合（kb-ingest）完成后逐行删去。", "",
           "| 文件名 | 原文件名 | 入库时间 | 精读 |", "| --- | --- | --- | --- |"],
}
YES_NO = {"en": ("yes", "no"), "zh": ("是", "否")}


def lang_of(cfg):
    return "zh" if str(cfg.get("language", "")).lower().startswith("zh") else "en"


def run(script, *args):
    """Run a sibling script; returns (exit code, stdout). Its log goes to our stderr."""
    cmd = [sys.executable, os.path.join(HERE, script)] + [str(x) for x in args]
    log.debug("run: %s", " ".join(cmd))
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                       encoding="utf-8", errors="replace")
    if p.stderr:
        for line in p.stderr.rstrip("\n").split("\n"):
            log.debug("%s: %s", script, line)
    return p.returncode, p.stdout


def load(lib):
    try:
        return kbconf.load_library(lib)
    except kbconf.ConfigError as e:
        log.error("%s", e)
        sys.exit(2)


def library_root(cfg):
    return os.path.dirname(cfg["_path"])


def work_copy(work, root, name, make=None):
    """WORK/<name>, copied from the library root the first time; made by make() when the library has none."""
    dst = os.path.join(work, name)
    if os.path.isfile(dst):
        return dst
    src = os.path.join(root, name)
    os.makedirs(work, exist_ok=True)
    if os.path.isfile(src):
        shutil.copy2(src, dst)
        log.info("copied %s into the work folder", name)
    elif make:
        with open(dst, "w", encoding="utf-8", newline="\n") as f:
            f.write(make())
        log.info("started %s in the work folder", name)
    else:
        return None
    return dst


def outline(text, max_headings=30, opening=300):
    lines = text.split("\n")
    heads = [(i, m.group(1), m.group(2)) for i, ln in enumerate(lines, 1) for m in [HEADING_RE.match(ln)] if m]
    body = re.sub(r"\s+", " ", " ".join(ln for ln in lines if ln.strip() and not HEADING_RE.match(ln))).strip()
    out = [f"opening: {body[:opening]}{'…' if len(body) > opening else ''}"]
    out.append(f"headings: {len(heads)}" + ("" if heads else " (none)"))
    for i, level, title in heads[:max_headings]:
        out.append(f"  line {i}: {'  ' * (len(level) - 1)}{title[:120]}")
    if len(heads) > max_headings:
        out.append(f"  ({len(heads) - max_headings} more; toc with kb-query's kbfind.py or read by line)")
    return out


# ---------- scan ----------

def scan_one(cfg, source, n, work, spec=None, max_heading_len=0, no_convert=False):
    """(exit code, card lines, pictures in the converted text) for one item."""
    root, names = library_root(cfg), cfg["names"]
    if not os.path.isfile(source):
        return 2, [f"=== Item {n}: {os.path.basename(source)} ===", f"refused: source not found: {source}"], 0
    os.makedirs(work, exist_ok=True)
    base = os.path.basename(source)
    card = [f"=== Item {n}: {base} ==="]
    pictures = 0
    index = work_copy(work, root, names["index"])
    if index:
        _, out = run("index_tool.py", "check", index, "--orig", base, "--file", source)
        dup = [ln for ln in out.split("\n") if ln.strip()]
        card += dup
        if any(ln.startswith("Content hash: HIT") for ln in dup):
            card.append("result: duplicate upload by content hash; no file, no index row (step 4)")
            return 3, card, 0
    else:
        card.append("index: not found in the library; treat as new material and mark it not de-duplicated")

    conv = cfg.get("convert") or {}
    text_path, how = None, ""
    ext = os.path.splitext(base)[1].lower()
    if conv.get("enabled") and not no_convert and ext not in TEXT_EXT:
        cdir = os.path.join(work, f"conv_{n}")
        code, out = run("convert.py", cdir, source, "--lang", lang_of(cfg),
                        "--image-limit", conv.get("image_limit", 10),
                        "--min-pdf-chars", conv.get("min_pdf_chars_per_page", 200),
                        "--min-chars-per-image", conv.get("min_chars_per_image", 100),
                        "--outline-chars", 0)
        try:
            with open(os.path.join(cdir, "convert.json"), encoding="utf-8") as f:
                res = json.load(f)["files"][0]
        except (OSError, ValueError, KeyError, IndexError):
            res = {"verdict": "fallback", "reason": f"converter did not run (exit {code})"}
        if res["verdict"] == "converted":
            text_path, how = res["md"], "converted"
            if res.get("images"):
                pictures = len(res["images"])
                card.append(f"pictures: {pictures} in {res.get('image_dir', '')} "
                            f"(limit {conv.get('image_limit', 10)} per run; references/convert.md)")
        else:
            card.append(f"conversion: {res['verdict']}, {res.get('reason', '')}: read the original "
                        "(Check 1) and write the body file by hand")
    elif ext in TEXT_EXT:
        text_path, how = source, "text"
    else:
        card.append("conversion: off or not possible for this type: read the original (Check 1) and write "
                    "the body file by hand")

    body = os.path.join(work, f"body_{n}.md")
    if text_path:
        limit = max_heading_len or kbconf.default_limits(cfg.get("language"))[0]
        if os.path.exists(body):
            os.remove(body)  # a scan run again starts from the source
        code, out = run("clean.py", text_path, body, "--max-heading-len", limit)
        if code:
            card.append(f"cleanup failed (exit {code}): clean the body by hand")
        else:
            card.append(f"body: {body} ({how}) | {out.strip()}")
    code, out = run("meta.py", "date", source, "--timezone", cfg.get("timezone") or "UTC")
    card.append("date: " + (out.strip().split(" | ", 1)[-1] if out.strip() else "not read"))
    if os.path.isfile(body):
        with open(body, encoding="utf-8") as f:
            text = f.read()
        card.append(f"size: {len(text)} characters, {text.count(chr(10))} lines")
        card += outline(text)
        spec = spec or work_copy(work, root, names["spec"])
        if spec and os.path.isfile(spec):
            code, out = run("meta.py", "terms", spec, body)
            card += ["terms: " + ln if i == 0 else "  " + ln
                     for i, ln in enumerate(l for l in out.rstrip("\n").split("\n") if l)]
        else:
            card.append("terms: spec not found; search Table B entries by hand")
    return 0, card, pictures


def scan_outcome(code, card):
    """(outcome, conversion reason or None) of one scanned item, read from its card, for the usage log.

    outcome: duplicate, not_found, converted, text, convert_fallback (the converter gave up), manual
    (conversion off or not possible) or cleanup_failed.
    """
    if code == 3:
        return "duplicate", None
    if code:
        return "not_found", None
    for ln in card:
        if ln.startswith("conversion: off"):
            return "manual", None
        if ln.startswith("conversion: "):
            return "convert_fallback", ln[len("conversion: "):].split(": read the original")[0][:200]
        if ln.startswith("cleanup failed"):
            return "cleanup_failed", None
    for ln in card:
        if ln.startswith("body: "):
            return ("converted" if "(converted)" in ln else "text"), None
    return "manual", None


def tally(a, source, code, card):
    """Count one scanned item into the usage event: kinds (by extension), outcomes, conversion reasons."""
    event = getattr(a, "event", None)
    if event is None:
        return
    outcome, reason = scan_outcome(code, card)
    ext = os.path.splitext(source)[1].lower().lstrip(".") or "none"
    for key, value in (("kinds", ext), ("outcomes", outcome)):
        event.setdefault(key, {})
        event[key][value] = event[key].get(value, 0) + 1
    if reason and len(event.setdefault("convert_reasons", [])) < 10:
        event["convert_reasons"].append(reason)
    log.debug("item %s: %s", ext, outcome)


def count_decisions(a, partitions, same_flags, family=0, distinct=0):
    """Record placement decisions in the usage event: partitions used, new versus next-version items, and
    items whose new name has a possible version family (family) and those filed apart anyway (distinct)."""
    event = getattr(a, "event", None)
    if event is None:
        return
    parts = {}
    for p in partitions:
        parts[str(p)] = parts.get(str(p), 0) + 1
    event["partitions"] = parts
    event["decisions"] = {"new": sum(not s for s in same_flags), "same_version": sum(bool(s) for s in same_flags),
                          "family": family, "distinct": distinct}


def check_lines(out):
    """(rows naming the file itself, rows of its possible version family) from index_tool.py check."""
    rows = out.split("\n")
    return ([ln for ln in rows if ln.startswith("File name: HIT")],
            [ln for ln in rows if ln.startswith("File name: FAMILY")])


def cmd_scan(a):
    cfg = load(a.library)
    code, card, _ = scan_one(cfg, a.source, a.n, a.work, a.spec, a.max_heading_len, a.no_convert)
    tally(a, a.source, code, card)
    if code == 0:
        card.append("next: place it (step 1), write the head file, then prep.py file")
    print("\n".join(card))
    return code


def wording_re(words):
    """One pattern for several wordings, longest first; a wording that starts or ends with a Latin letter or
    digit must not touch another one there (PA is not found in Payments), CJK wordings match anywhere."""
    alts = []
    for w in sorted(set(words), key=len, reverse=True):
        a = re.escape(w)
        if re.match(r"[A-Za-z0-9]", w):
            a = r"(?<![A-Za-z0-9])" + a
        if re.search(r"[A-Za-z0-9]$", w):
            a += r"(?![A-Za-z0-9])"
        alts.append(a)
    return re.compile("|".join(alts), re.I) if alts else None


def entity_hits(text, ents):
    """[(name, [wordings found], count)] for the Table E names and aliases that occur in text."""
    out = []
    for name, aliases in ents:
        words = [w for w in dict.fromkeys([name] + aliases) if len(w) >= 2]
        rx = wording_re(words)
        if not rx:
            continue
        found = [m.group(0) for m in rx.finditer(text)]
        if found:
            seen = {f.casefold() for f in found}
            out.append((name, [w for w in words if w.casefold() in seen], len(found)))
    return out


def find_summary(root, names, key):
    """The library file for a summary key: its configured name, else the first root file holding the key."""
    p = os.path.join(root, names[key])
    if os.path.isfile(p):
        return p
    k = names.get(f"{key}_key") or kbconf.search_key(names[key])
    for f in sorted(os.listdir(root)):
        if f.endswith(".md") and k in f and not f.startswith(("_", ".")):
            return os.path.join(root, f)
    return None


def card_lines(card_text, wordings, cap=8):
    rx = wording_re(wordings)
    hits = [i for i, ln in enumerate(card_text.split("\n"), 1) if rx and rx.search(ln)]
    return hits[:cap], len(hits)


def cmd_scan_batch(a):
    cfg = load(a.library)
    root, names = library_root(cfg), cfg["names"]
    spec = a.spec or work_copy(a.work, root, names["spec"])
    ents = []
    if spec and os.path.isfile(spec):
        with open(spec, encoding="utf-8") as f:
            ents = meta.entity_table(f.read().replace("\r\n", "\n")) or []
    status = find_summary(root, names, "status_card")
    status_text = ""
    if status:
        with open(status, encoding="utf-8") as f:
            status_text = f.read().replace("\r\n", "\n")
    dups, originals, ready, pictures, pic_files = [], [], [], 0, 0
    for k, source in enumerate(a.sources):
        n = a.start + k
        code, card, pics = scan_one(cfg, source, n, a.work, spec, a.max_heading_len, a.no_convert)
        tally(a, source, code, card)
        if pics:
            pictures += pics
            pic_files += 1
        body = os.path.join(a.work, f"body_{n}.md")
        if code == 3:
            dups.append(f"{n} {os.path.basename(source)}")
        elif code:
            originals.append(f"{n} {os.path.basename(source)} (not found)")
        elif not os.path.isfile(body):
            originals.append(f"{n} {os.path.basename(source)}")
        else:
            ready.append(n)
            with open(body, encoding="utf-8") as f:
                hits = entity_hits(f.read(), ents)
            if ents:
                card.append(f"entities in the body: {len(hits)}" + ("" if hits else " (none of Table E)"))
                for name, found, count in hits[:20]:
                    card.append(f"  {name} ({' / '.join(found)}): {count}x")
            if status_text and hits:
                hit_names = {name for name, _, _ in hits}  # every wording of an entity found in the body
                words = [w for name, aliases in ents if name in hit_names for w in [name] + aliases if len(w) >= 2]
                at, total = card_lines(status_text, words)
                card.append(f"status card lines naming them: {total}" + (f" (lines {', '.join(map(str, at))}"
                            + (", ..." if total > len(at) else "") + ")" if at else ""))
        print("\n".join(card))
        print()
    limit = (cfg.get("convert") or {}).get("image_limit", 10)
    print("=== Batch ===")
    print(f"items: {len(a.sources)} | ready: {len(ready)} | duplicate uploads: {len(dups)} | "
          f"read the original by hand: {len(originals)}")
    for d in dups:
        print(f"  duplicate: {d}")
    for o in originals:
        print(f"  original: {o}")
    if pictures:
        print(f"pictures: {pictures} in {pic_files} file(s); limit {limit}: "
              + ("read them" if pictures <= limit else "ask the user once (references/convert.md)"))
    if ents:
        print(f"Table E: {len(ents)} entities searched in every body")
    print("next: place every ready item (step 1), confirm term fixes (meta.py apply), write the head files, "
          "then prep.py file-batch")
    return 0


# ---------- unregistered ----------

def metadata_block(text):
    """The metadata at the start of a topic file: the front matter, else the lines up to the first blank one."""
    lines = text.split("\n")
    closing = "---" if lines[0].strip() == "---" else ""
    end = next((i for i, ln in enumerate(lines[1:], 1) if ln.strip() == closing), len(lines))
    return "\n".join(lines[:end + bool(closing)])


def cmd_unregistered(a):
    cfg = load(a.library)
    root, names = library_root(cfg), cfg["names"]
    index = find_summary(root, names, "index")
    if not index:
        print("refused: no file index in the library")
        return 2
    rows = {r[1] for r in index_tool.parse(index)[1]}
    files = [f for f in sorted(os.listdir(root)) if not kbfind.ignored(f, names)]
    newest = {index_tool.series_key(f): f for f in files if f in rows}  # sorted by name: the last one stays
    summary = set(kbfind.summary_files(root, names).values())
    series, left = {}, []
    for f in files:
        if f in rows or f in summary:
            continue
        with open(os.path.join(root, f), encoding="utf-8", errors="replace") as h:
            described = h.readline().strip() == "---"
        pattern = newest.get(index_tool.series_key(f))
        if pattern and not described:
            series.setdefault(pattern, []).append(f)
        else:
            left.append((f, "has metadata, no index row" if described else "no registered file of its series"))
    a.event["files"] = sum(map(len, series.values())) + len(left)
    print(f"unregistered: {a.event['files']} | to register: {a.event['files'] - len(left)}")
    for pattern, new in series.items():
        with open(os.path.join(root, pattern), encoding="utf-8") as h:
            block = metadata_block(h.read().replace("\r\n", "\n"))
        print("\n".join([*(f"register: {f}" for f in new), f"metadata of {pattern}, the pattern for theirs:", block]))
    for f, why in left:
        print(f"left as it is ({why}): {f}")
    return 0


# ---------- file ----------

def queue_lines(path, lang):
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            return f.read().replace("\r\n", "\n").rstrip("\n").split("\n")
    return list(QUEUE_HEAD[lang])


def queue_row(name, orig, when, close, lang):
    yes, no = YES_NO[lang]
    return f"| {name} | {orig.replace('|', '-')} | {when} | {yes if close else no} |"


def readme(lang, name, orig, close, same):
    if lang == "zh":
        return "\n".join([
            "1. 新增文件", f"   {name}（来自 {orig}）" if not same else "   无",
            "2. 更新文件", f"   {name}（同名新版本，来自 {orig}）" if same else "   无",
            "   文件索引；待整合清单",
            "3. 变更", "   快速入库：关键结论与状态卡核对留待整合" + ("；本文件在精读清单上" if close else ""),
            "4. 读取的库文件", "   文件索引；规范（术语表）", ""])
    return "\n".join([
        "1. New files", f"   {name} (from {orig})" if not same else "   none",
        "2. Updated files", f"   {name} (same-name new version, from {orig})" if same else "   none",
        "   file index; consolidation queue",
        "3. Changes", "   Fast intake: key conclusions and the status-card check wait for consolidation"
        + ("; this file is on the close-reading list" if close else ""),
        "4. Library files read", "   file index; spec (term table)", ""])


def readme_batch(lang, plan, close):
    """One readme for a group of fast-intake items; plan rows as in cmd_file_batch, close the close-read names."""
    def rows(same, text):
        already = "库内原有文件，补登记" if lang == "zh" else "a file already in the folder"
        return [text.format(p[1], already if p[2] == p[1] else p[2]) for p in plan if p[4] == same]
    if lang == "zh":
        return "\n".join(["1. 新增文件", *(rows(False, "   {}（来自 {}）") or ["   无"]),
                          "2. 更新文件", *(rows(True, "   {}（同名新版本，来自 {}）") or ["   无"]),
                          "   文件索引；待整合清单",
                          "3. 变更", "   快速入库：关键结论与状态卡核对留待整合",
                          *([f"   在精读清单上：{'；'.join(close)}"] if close else []),
                          "4. 读取的库文件", "   文件索引；规范（术语表）", ""])
    return "\n".join(["1. New files", *(rows(False, "   {} (from {})") or ["   none"]),
                      "2. Updated files", *(rows(True, "   {} (same-name new version, from {})") or ["   none"]),
                      "   file index; consolidation queue",
                      "3. Changes", "   Fast intake: key conclusions and the status-card check wait for consolidation",
                      *([f"   on the close-reading list: {'; '.join(close)}"] if close else []),
                      "4. Library files read", "   file index; spec (term table)", ""])


def cmd_file(a):
    cfg = load(a.library)
    root, names, lang = library_root(cfg), cfg["names"], lang_of(cfg)
    head_p, body_p = (os.path.join(a.work, f"{k}_{a.n}.md") for k in ("head", "body"))
    for p in (head_p, body_p):
        if not os.path.isfile(p):
            print(f"refused: {p} not found")
            return 2
    count_decisions(a, [a.partition], [a.same_version])
    args = ["name", "--partition", a.partition, "--topic", a.topic, "--type", a.type, "--title", a.title]
    args += ["--max-len", a.max_len] if a.max_len else ["--language", cfg.get("language", "en")]
    code, out = run("meta.py", *args)
    if code:
        print(out.strip())
        return 3
    name = out.strip().split(" | ")[0]
    index = work_copy(a.work, root, names["index"])
    if not index:
        print("refused: no file index in the library or the work folder")
        return 2
    _, out = run("index_tool.py", "check", index, "--orig", a.orig, "--name", name)
    hit, family = check_lines(out)
    family = [] if hit else family
    count_decisions(a, [a.partition], [a.same_version], family=int(bool(family)),
                    distinct=int(bool(family) and a.distinct))
    if hit and not a.same_version:
        print(f"name: {name}")
        print("\n".join(hit))
        print("decide (step 4): the next version of that file -> run again with --same-version; "
              "different material -> run again with a short title that tells them apart")
        return 3
    if a.same_version and not hit:
        print(f"refused: --same-version, but {name} is not in the index")
        return 3
    if family and not a.distinct:
        print(f"name: {name}")
        print("\n".join(family))
        print("decide (step 4, version family): the next version of one of these -> run again with its short "
              "title and --same-version (the old version stays in git history); a series item or different "
              "material -> run again with --distinct")
        return 3

    out_dir = os.path.join(a.work, f"out_{a.n}")
    if os.path.isdir(out_dir):
        print(f"refused: {out_dir} exists; this item was prepared already (deliver it, or remove the folder)")
        return 3
    with open(head_p, encoding="utf-8") as f:
        head = f.read().replace("\r\n", "\n")
    if a.close_read and PENDING_MARK not in head:
        head = head.rstrip("\n") + "\n\n" + PENDING_MARK + "\n"
    head_ready = os.path.join(a.work, f"head_{a.n}.ready.md")
    with open(head_ready, "w", encoding="utf-8", newline="\n") as f:
        f.write(head)
    target = os.path.join(out_dir, name)
    os.makedirs(out_dir)
    asm = ["assemble.py", head_ready, body_p, target]
    if a.source and kbconf.keeps_sources(cfg, a.backend):
        asm += ["--source", a.source, "--sources-dir", os.path.join(out_dir, names["sources_dir"]),
                "--max-mb", (cfg.get("sources") or {}).get("max_mb", 50)]
    code, out = run(*asm)
    if code:
        print(out.strip())
        shutil.rmtree(out_dir, ignore_errors=True)
        return 3
    lines = [out.strip()]
    sub = "update" if a.same_version else "add"
    idx = [sub, index, "--name", name, "--orig", a.orig] + (["--file", a.source] if a.source else [])
    code, out = run("index_tool.py", *idx)
    if code:
        print(out.strip() or f"index {sub} failed (exit {code})")
        shutil.rmtree(out_dir, ignore_errors=True)
        return 3
    lines.append(out.strip())
    try:
        today = kbconf.now(cfg["timezone"])
    except kbconf.ConfigError as e:  # this Python cannot resolve the library's time zone name
        print(f"refused: {e}")
        shutil.rmtree(out_dir, ignore_errors=True)
        return 3
    run("index_tool.py", "write", index, "--out", os.path.join(out_dir, names["index"]),
        "--date", today.strftime("%Y-%m-%d"))

    queue = os.path.join(a.work, names["consolidation_queue"])
    if not os.path.isfile(queue) and os.path.isfile(os.path.join(root, names["consolidation_queue"])):
        shutil.copy2(os.path.join(root, names["consolidation_queue"]), queue)
    q = [ln for ln in queue_lines(queue, lang) if not ln.startswith(f"| {name} |")]
    q.append(queue_row(name, a.orig, today.strftime("%Y-%m-%d %H:%M"), a.close_read, lang))
    text = "\n".join(q) + "\n"
    for p in (queue, os.path.join(out_dir, names["consolidation_queue"])):
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    with open(os.path.join(out_dir, names["readme"]), "w", encoding="utf-8", newline="\n") as f:
        f.write(readme(lang, name, a.orig, a.close_read, a.same_version))
    lines.append(f"queued: {name} ({'close-read, conclusions pending' if a.close_read else 'status-card check pending'})")
    lines.append(f"ready: {out_dir} -> package.py preview with --run")
    print("\n".join(lines))
    return 0


# ---------- file-batch (full intake) ----------

def cmd_file_batch(a):
    """Every decided item of a batch assembled into one output folder, one index; with --fast one queue too."""
    cfg = load(a.library)
    root, names, lang = library_root(cfg), cfg["names"], lang_of(cfg)
    try:
        with open(a.decisions, encoding="utf-8") as f:
            items = json.load(f)
        if not isinstance(items, list) or not items:
            raise ValueError("expected a non-empty JSON list")
    except (OSError, ValueError) as e:
        print(f"refused: cannot read {a.decisions}: {e}")
        return 2
    getattr(a, "event", {})["files"] = len(items)
    index = work_copy(a.work, root, names["index"])
    if not index:
        print("refused: no file index in the library or the work folder")
        return 2
    if os.path.isdir(a.out) and os.listdir(a.out):
        print(f"refused: {a.out} is not empty (one output folder per batch)")
        return 3

    # Round 1: every check before anything is written, so a refusal leaves nothing half done.
    plan, problems, seen, batch, contents, close = [], [], {}, [], {}, set()
    families = distincts = 0
    for it in items:
        try:
            n = int(it["n"])
            in_place = bool(it.get("in_place"))
            fields = {k: str(it[k]) for k in ("partition", "topic", "type", "title") + (() if in_place else ("orig",))}
        except (AttributeError, KeyError, TypeError, ValueError) as e:
            problems.append(f"item {it!r}: missing or bad field {e}")
            continue
        head_p, body_p = (os.path.join(a.work, f"{k}_{n}.md") for k in ("head", "body"))
        missing = [p for p in ((head_p,) if in_place else (head_p, body_p)) if not os.path.isfile(p)]
        if missing:
            problems.append(f"item {n}: not found: {', '.join(missing)}")
            continue
        args = ["name", "--partition", fields["partition"], "--topic", fields["topic"],
                "--type", fields["type"], "--title", fields["title"]]
        args += ["--max-len", a.max_len] if a.max_len else ["--language", cfg.get("language", "en")]
        code, out = run("meta.py", *args)
        if code:
            problems.append(f"item {n}: {out.strip()} (shorten the short title)")
            continue
        name = out.strip().split(" | ")[0]
        if name in seen:
            problems.append(f"item {n}: same file name as item {seen[name]}: {name} (rename to distinguish)")
            continue
        seen[name] = n
        same, distinct = bool(it.get("same_version")), bool(it.get("distinct"))
        orig = str(it.get("orig") or name)
        _, out = run("index_tool.py", "check", index, "--orig", orig, "--name", name)
        hit, family = check_lines(out)
        if in_place:
            body_p = os.path.join(root, name)
            if hit or not os.path.isfile(body_p):
                problems.append(f"item {n}: in_place, but {name} " + ("has an index row" if hit else
                                "is no file in the library folder: give the four parts of its present name"))
                continue
        family = [] if hit or in_place else family
        families += bool(family)
        distincts += bool(family) and distinct
        if not hit and not same and not in_place:
            batch.append((n, name, distinct, bool(family)))
        if hit and not same:
            problems.append(f"item {n}: {name} is in the index ({hit[0]}): the next version of that file -> "
                            "\"same_version\": true; different material -> a short title that tells them apart")
            continue
        if same and not hit:
            problems.append(f"item {n}: same_version, but {name} is not in the index")
            continue
        if family and not distinct:
            rows = "; ".join(ln.split("  ", 2)[-1] for ln in family[:3]) + (" ..." if len(family) > 3 else "")
            problems.append(f"item {n}: {name} may be a new version of an indexed file ({rows}): the next version "
                            "of one of them -> its short title and \"same_version\": true; a series item or "
                            "different material -> \"distinct\": true")
            continue
        source = it.get("source") or (body_p if in_place else "")
        if source and not os.path.isfile(source):
            problems.append(f"item {n}: source not found: {source}")
            continue
        content = index_tool.file_hash(source) if source else None
        if content and content in contents:
            problems.append(f"item {n}: same content as item {contents[content]} (a duplicate upload: drop one)")
            continue
        if content:
            contents[content] = n
        if a.fast and it.get("close_read"):
            close.add(name)
        plan.append((n, name, orig, source, same, head_p, body_p))
    # Versions of one material among the batch's own new names: the index does not hold them yet, so
    # compare the items with each other; two or more not filed as distinct would enter together.
    groups = {}
    for n, name, distinct, flagged in batch:
        key = index_tool.family_key(name)
        if key:
            groups.setdefault(key, []).append((n, name, distinct, flagged))
    for members in (m for m in groups.values() if len(m) > 1):
        families += sum(1 for m in members if not m[3])   # the index check counted the others
        distincts += sum(1 for m in members if not m[3] and m[2])
        undecided = [m for m in members if not m[2]]
        for n, name, _, flagged in (undecided if len(undecided) > 1 else ()):
            if flagged:  # already asked about its family in the index
                continue
            others = ", ".join(f"item {k} ({other})" for k, other, _, _ in undecided if k != n)
            problems.append(f"item {n}: {name} may be a version of the same material as {others}: keep one "
                            "version of a material per batch and drop the others (a later run files the next as a "
                            "same-name new version); a series item or different material -> \"distinct\": true")
    count_decisions(a, [it.get("partition") for it in items if isinstance(it, dict)],
                    [isinstance(it, dict) and it.get("same_version") for it in items],
                    family=families, distinct=distincts)
    if problems:
        getattr(a, "event", {})["problems"] = len(problems)
        for p in problems:
            print(f"decide: {p}")
        print(f"Result: {len(problems)} item(s) to decide; nothing written. Fix decisions.json and run again.")
        return 3

    # Round 2: assemble into the output folder and update a temporary index copy; keep it only when all pass.
    os.makedirs(a.out, exist_ok=True)
    tmp_index = index + ".batch"
    shutil.copy2(index, tmp_index)
    written, lines = [], []
    try:
        for n, name, orig, source, same, head_p, body_p in plan:
            target = os.path.join(a.out, name)
            if name in close:
                with open(head_p, encoding="utf-8") as f:
                    head = f.read().replace("\r\n", "\n")
                if PENDING_MARK not in head:
                    head = head.rstrip("\n") + "\n\n" + PENDING_MARK + "\n"
                head_p = os.path.join(a.work, f"head_{n}.ready.md")
                with open(head_p, "w", encoding="utf-8", newline="\n") as f:
                    f.write(head)
            asm = ["assemble.py", head_p, body_p, target]
            if source and kbconf.keeps_sources(cfg, a.backend):
                asm += ["--source", source, "--sources-dir", os.path.join(a.out, names["sources_dir"]),
                        "--max-mb", (cfg.get("sources") or {}).get("max_mb", 50)]
            code, out = run(*asm)
            if code:
                raise RuntimeError(f"item {n}: assembly refused: {out.strip()}")
            written.append(target)
            idx = ["update" if same else "add", tmp_index, "--name", name, "--orig", orig]
            idx += ["--file", source] if source else []
            code, out = run("index_tool.py", *idx)
            if code:
                raise RuntimeError(f"item {n}: index {idx[0]} failed: {out.strip()}")
            lines.append(f"  {'~' if same else '+'} {name} (from {orig}{', same-name new version' if same else ''})")
        now = kbconf.now(cfg["timezone"])
        today = now.strftime("%Y-%m-%d")
        code, out = run("index_tool.py", "write", tmp_index, "--out", os.path.join(a.out, names["index"]),
                        "--date", today)
        if code:
            raise RuntimeError(f"index write failed: {out.strip()}")
    except (RuntimeError, kbconf.ConfigError) as e:
        for p in written:
            if os.path.isfile(p):
                os.remove(p)
        shutil.rmtree(os.path.join(a.out, names["sources_dir"]), ignore_errors=True)
        os.remove(tmp_index)
        print(f"refused: {e}")
        print("Result: nothing kept; the index copy is unchanged.")
        return 3
    os.replace(tmp_index, index)
    if a.fast:
        queue = work_copy(a.work, root, names["consolidation_queue"]) or \
            os.path.join(a.work, names["consolidation_queue"])
        filed = {p[1] for p in plan}
        q = [ln for ln in queue_lines(queue, lang) if not any(ln.startswith(f"| {n} |") for n in filed)]
        q += [queue_row(name, orig, now.strftime("%Y-%m-%d %H:%M"), name in close, lang)
              for _, name, orig, *_ in plan]
        for p, text in ((queue, "\n".join(q) + "\n"),
                        (os.path.join(a.out, names["consolidation_queue"]), "\n".join(q) + "\n"),
                        (os.path.join(a.out, names["readme"]), readme_batch(lang, plan, sorted(close)))):
            with open(p, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
    new = sum(1 for p in plan if not p[4])
    print(f"=== Batch filed into {a.out} ===")
    print("\n".join(lines))
    print(f"index: {new} added, {len(plan) - new} updated -> {os.path.join(a.out, names['index'])}")
    if a.fast:
        print(f"queued: {len(plan)} ({len(close)} close-read)")
        print(f"ready: {a.out} -> package.py preview with --run")
        return 0
    print("next: entity pages and rewritten summary files into the same folder, the readme (params sections), "
          "then package.py preview")
    return 0


def main():
    kbconf.utf8_stdio()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    kbconf.add_log_args(ap)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("scan")
    p.add_argument("source")
    p.add_argument("--library", required=True, help="library root or its _kb.json")
    p.add_argument("--work", required=True)
    p.add_argument("--n", required=True, type=int)
    p.add_argument("--spec", help="the spec, if not <work>/<spec name> or the library's")
    p.add_argument("--max-heading-len", type=int, default=0, help="Table D heading limit")
    p.add_argument("--no-convert", action="store_true", help="the user asked not to convert this time")
    p = sub.add_parser("file")
    p.add_argument("--n", required=True, type=int)
    p.add_argument("--library", required=True)
    p.add_argument("--work", required=True)
    for k in ("--partition", "--topic", "--type", "--title", "--orig"):
        p.add_argument(k, required=True)
    p.add_argument("--source", help="the original file (hash, kept original); none for pasted text")
    which = p.add_mutually_exclusive_group()
    which.add_argument("--same-version", action="store_true", help="the next version of the file of this name")
    which.add_argument("--distinct", action="store_true",
                       help="not a version of the possible version family that check lists: a series item or "
                            "different material")
    p.add_argument("--close-read", action="store_true", help="on the params close-reading list")
    p.add_argument("--backend", choices=["github", "local"], default="github")
    p.add_argument("--max-len", type=int, default=0, help="Table D file name limit")
    p = sub.add_parser("scan-batch")
    p.add_argument("sources", nargs="+")
    p.add_argument("--library", required=True, help="library root or its _kb.json")
    p.add_argument("--work", required=True)
    p.add_argument("--start", type=int, default=1, help="number of the first item (items are numbered across a run)")
    p.add_argument("--spec", help="the spec, if not <work>/<spec name> or the library's")
    p.add_argument("--max-heading-len", type=int, default=0, help="Table D heading limit")
    p.add_argument("--no-convert", action="store_true", help="the user asked not to convert this time")
    p = sub.add_parser("unregistered")
    p.add_argument("--library", required=True, help="library root or its _kb.json")
    p = sub.add_parser("file-batch")
    p.add_argument("decisions", help="JSON list: n, partition, topic, type, title, orig, source, in_place, "
                                     "same_version, distinct")
    p.add_argument("--library", required=True)
    p.add_argument("--work", required=True)
    p.add_argument("--out", required=True, help="output folder of this batch, empty or new")
    p.add_argument("--fast", action="store_true", help="fast intake: also write the consolidation queue, the "
                                                       "pending marks and the readme")
    p.add_argument("--backend", choices=["github", "local"], default="github")
    p.add_argument("--max-len", type=int, default=0, help="Table D file name limit")
    kbusage.add_args(ap)
    kbusage.add_sub_args(sub)
    a = ap.parse_args()
    kbconf.setup_logging(a.log_level)
    cmd = {"scan": cmd_scan, "file": cmd_file, "scan-batch": cmd_scan_batch, "unregistered": cmd_unregistered,
           "file-batch": cmd_file_batch}[a.cmd]

    def dispatch(event):
        a.event = event
        event["files"] = len(a.sources) if a.cmd == "scan-batch" else 1
        code = cmd(a)
        event["ok"] = event["files"] if not code else 0
        event["failed"] = event["files"] - event["ok"]
        return code
    root = kbusage.library_root(a.library)
    return kbusage.run_logged(root, "prep.py", dispatch, session=a.session, subcommand=a.cmd)


if __name__ == "__main__":
    sys.exit(main())
