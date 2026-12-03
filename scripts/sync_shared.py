#!/usr/bin/env python3
"""Copy shared files into every skill and tool, or check that the copies are current.

Each skill must work on its own (a claude.ai upload cannot reach a sibling directory),
so shared references and scripts are copied into each skill.
Edit only the files under shared/; run this script; commit the copies.

Extra targets outside skills/ may be listed in config/private-sync.json (optional, not part of every
checkout): {"schema": 1, "copies": [{"file": "scripts/<name>.py", "folders": ["<folder>", ...]}]}.
When the file is missing only the targets below are synced.

Usage:
  python3 scripts/sync_shared.py          copy
  python3 scripts/sync_shared.py --check  exit 1 if any copy differs (used in CI)
"""
import argparse
import filecmp
import json
import logging
import os
import shutil
import sys

log = logging.getLogger("sync_shared")
LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s.%(funcName)s:%(lineno)d - %(message)s"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

REFS = ["config.md", "environment.md", "backend-github.md", "backend-connector.md", "entity-model.md", "knowledge-workflow.md"]
# (file under shared/, folders that receive a copy, relative to the repository root)
PLAN = [(f"references/{r}", [f"skills/{s}/references" for s in ("kb-note", "kb-query", "kb-ingest")])
        for r in REFS]
PLAN.append(("scripts/kbconf.py", ["skills/kb-ingest/scripts", "skills/kb-query/scripts", "skills/kb-note/scripts"]))
# git steps of a GitHub library (references/backend-github.md); needs kbconf.py next to it
PLAN.append(("scripts/kbgit.py", ["skills/kb-ingest/scripts", "skills/kb-query/scripts", "skills/kb-note/scripts"]))
PLAN.append(("scripts/kbdoctor.py", ["skills/kb-ingest/scripts", "skills/kb-query/scripts", "skills/kb-note/scripts"]))
# local search of a library: kb-query answers with it, kb-ingest reads status-card blocks with it
PLAN.append(("scripts/kbfind.py", ["skills/kb-ingest/scripts", "skills/kb-query/scripts"]))
PLAN.append(("scripts/kbindex.py", ["skills/kb-ingest/scripts", "skills/kb-query/scripts"]))
PLAN.append(("scripts/kbmodel.py", ["skills/kb-ingest/scripts", "skills/kb-query/scripts"]))
PLAN.append(("scripts/kbentity.py", ["skills/kb-ingest/scripts", "skills/kb-query/scripts"]))
PLAN.append(("scripts/kbquery.py", ["skills/kb-query/scripts"]))
PLAN.append(("scripts/kbwork.py", ["skills/kb-ingest/scripts", "skills/kb-query/scripts", "skills/kb-note/scripts"]))
# usage log core: every skill script that records events
PLAN.append(("scripts/kbusage.py", ["skills/kb-ingest/scripts", "skills/kb-query/scripts", "skills/kb-note/scripts"]))
# the converter: used by kb-ingest (scripts/convert.py)
PLAN.append(("scripts/doc2kb_core.py", ["skills/kb-ingest/scripts"]))


EXTRA = os.path.join("config", "private-sync.json")


class PlanError(Exception):
    pass


def extra_plan(root):
    """[(file under shared/, [folders])] from config/private-sync.json; empty when the file is missing."""
    path = os.path.join(root, EXTRA)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        log.debug("no %s; public targets only", EXTRA)
        return []
    except (OSError, ValueError) as e:
        raise PlanError(f"{EXTRA} unreadable: {e}")
    if not isinstance(data, dict) or data.get("schema") != 1 or not isinstance(data.get("copies"), list):
        raise PlanError(f'{EXTRA} must be {{"schema": 1, "copies": [...]}}')
    plan = []
    for item in data["copies"]:
        rel = item.get("file") if isinstance(item, dict) else None
        folders = item.get("folders") if isinstance(item, dict) else None
        if not isinstance(rel, str) or not isinstance(folders, list) or not all(isinstance(x, str) for x in folders):
            raise PlanError(f'{EXTRA}: each copy needs "file" and a list of "folders"')
        for p in [rel, *folders]:
            if os.path.isabs(p) or ".." in p.split("/"):
                raise PlanError(f"{EXTRA}: path must stay inside the tree: {p}")
        if not os.path.isfile(os.path.join(root, "shared", *rel.split("/"))):
            raise PlanError(f"{EXTRA}: shared/{rel} does not exist")
        plan.append((rel, folders))
    log.debug("%d extra targets from %s", len(plan), EXTRA)
    return plan


def copies(root=ROOT):
    """{copy path relative to the root: source path relative to the root}, "/" separated."""
    return {f"{folder}/{os.path.basename(rel)}": f"shared/{rel}"
            for rel, folders in PLAN + extra_plan(root) for folder in folders}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--log-level", default=os.environ.get("LOG_LEVEL", "INFO").upper(),
                    choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    a = ap.parse_args()
    logging.basicConfig(level=a.log_level, format=LOG_FORMAT, stream=sys.stderr)
    stale = 0
    try:
        plan = copies()
    except PlanError as e:
        log.error("%s", e)
        sys.exit(2)
    for copy, source in plan.items():
        src = os.path.join(ROOT, *source.split("/"))
        dst = os.path.join(ROOT, *copy.split("/"))
        same = os.path.isfile(dst) and filecmp.cmp(src, dst, shallow=False)
        if same:
            log.debug("current: %s", dst)
            continue
        if a.check:
            stale += 1
            print(f"stale: {copy} (edit {source} and run scripts/sync_shared.py)")
        else:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst)
            print(f"copied: {source} -> {os.path.dirname(copy)}/")
    if a.check:
        print("result: " + ("stale copies found" if stale else "all copies current"))
        sys.exit(1 if stale else 0)


if __name__ == "__main__":
    main()
