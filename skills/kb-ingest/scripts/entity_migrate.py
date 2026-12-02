#!/usr/bin/env python3
"""Inventory all eligible files; migrate evidenced registry pages in bounded batches.

Structural extraction is deliberately conservative. Bare mentions remain candidates.
Reports record actual structural coverage, never an estimated natural-person count.
"""
import argparse
from collections import Counter
import json
import logging
from pathlib import Path
import re
import sys

import kbconf
import kbentity as store
import kbfind
import kbmodel as model

log = logging.getLogger('entity_migrate')
TYPES = {'person': 'person', '人物': 'person', '人员': 'person', '组织': 'organization',
         'organization': 'organization', '机构': 'organization', '部门': 'organization', '团队': 'organization', 'project': 'project', '项目': 'project', 'system': 'system', '系统': 'system'}
LINK = re.compile(r'\[\[([^\]|#]+)(?:[^\]]*)\]\]')


def metadata(text):
    rows = text.splitlines()
    if not rows or rows[0] != '---':
        return {}, 0
    end = next((n for n in range(1, len(rows)) if rows[n].strip() == '---'), 0)
    if not end:
        return {}, 0
    return {k.strip(): v.strip().strip('"\'') for row in rows[1:end] if ':' in row
            for k, v in [row.split(':', 1)]}, end + 1


def table_people(text, rel, version):
    """Extract explicit person-table rows only; no whole-document contact regex."""
    header, people = None, []
    labels = {'姓名', '人员姓名', '联系人姓名', 'person name', 'employee name'}
    stable_labels = {'邮箱': 'email', '电子邮箱': 'email', 'email': 'email',
                     '员工编号': 'employee', '工号': 'employee', 'employee id': 'employee'}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip().startswith('|'):
            header = None
            continue
        cells = [c.strip().strip('*').strip() for c in line.strip().strip('|').split('|')]
        if any(c.casefold() in labels for c in cells):
            header = cells
            continue
        if not header or len(cells) != len(header) or all(re.fullmatch('[: -]*', c) for c in cells):
            continue
        fields = dict(zip(header, cells))
        name = next((v for k, v in fields.items() if k.casefold() in labels), '')
        if not re.fullmatch(r'[\u3400-\u9fff]{2,5}|[A-Za-z][A-Za-z .-]{1,49}', name):
            continue
        identifiers = {}
        for key, value in fields.items():
            kind = stable_labels.get(key.casefold())
            if kind and value and value not in ('-', '无', '未知'):
                if kind == 'email' and not re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+', value):
                    continue
                identifiers[kind] = value
        organization = next((value for key, value in fields.items() if key.casefold() in ('组织', '机构', '单位', 'organization', 'company')), '')
        if 'employee' in identifiers:
            employee = identifiers.pop('employee')
            if organization:
                identifiers['employee:' + organization] = employee
        people.append({'key': model.stable_id('row', rel, number), 'name': name, 'type': 'person',
                       'identity_evidence': f'line:{number}', 'path': rel, 'version': version,
                       'verified_identifiers': identifiers, 'identity_context': {'organization': organization} if organization else {}, 'attributes': fields,
                       'definition': name, 'original_evidence': True})
    return people


def scan(root):
    cfg, ent, folder = store.settings(root)
    root = Path(root)
    names = cfg['names']
    sources = sorted(p for p in root.iterdir() if p.is_file() and not kbfind.ignored(p.name, names))
    pages = sorted((root / ent).glob('*.md')) if (root / ent).is_dir() else []
    pages = [p for p in pages if not p.stem.startswith('entity-')]
    entries, candidates, kinds = [], [], Counter()
    total_links = 0
    structured_rows = []
    for p in sources + pages:
        if p.is_symlink():
            continue
        data = p.read_bytes(); text = data.decode('utf-8', errors='replace')
        meta, end = metadata(text)
        rel = p.relative_to(root).as_posix()
        raw_kind = meta.get('entity_type', meta.get('实体类型', ''))
        kind = TYPES.get(raw_kind, raw_kind or 'unknown')
        kinds['entity-' + kind if p in pages else ('metadata' if meta else 'without-metadata')] += 1
        links = set(LINK.findall('\n'.join(text.splitlines()[:end]))) if end else set()
        total_links += len(links)
        entry = {'path': rel, 'version': store.sha(data), 'kind': kind, 'entity_page': p in pages,
                 'links': sorted(links), 'metadata': meta}
        entries.append(entry)
        if p not in pages:
            structured_rows.extend(table_people(text, rel, entry['version']))
        if p in pages and kind != 'unknown':
            body = text.splitlines()[end:]
            definition = next(((n + end + 1, row) for n, row in enumerate(body)
                               if row.strip() and not row.startswith(('#', '-', '|', '<', '`'))), None)
            # Existing registered page is an identity anchor; identity requires an actual definition.
            if definition:
                candidates.append({'key': rel, 'name': p.stem, 'type': kind, 'decision': 'create',
                                   'identity_evidence': f'line:{definition[0]}', 'definition': definition[1],
                                   'path': rel, 'version': entry['version']})
    identified_names = {c['name'] for c in candidates if c['type'] == 'person'}
    # Front matter explicitly labeled as people: no free-text name guessing.
    unresolved = []
    for entry in entries:
        if entry['entity_page']:
            continue
        for key, value in entry['metadata'].items():
            if re.search(r'person|people|人员|人物|参会|联系人', key, re.I):
                values = LINK.findall(value)
                if not values:
                    try:
                        parsed = json.loads(value)
                        values = parsed if isinstance(parsed, list) else [parsed]
                    except (ValueError, TypeError):
                        values = [x.strip(' "\'[]') for x in re.split('[,，、;；]', value)]
                for value in values:
                    if isinstance(value, str) and value.strip() and value not in ('无', 'none', '[]'):
                        # A source link navigates to a registered page, but does not independently prove identity.
                        unresolved.append({'key': model.stable_id('mention', entry['path'], key, value),
                                           'name': value, 'field': key, 'path': entry['path'],
                                           'version': entry['version'], 'known_page': value in identified_names})
    candidates.extend(c for c in structured_rows if c['verified_identifiers'])
    candidates.sort(key=lambda c: (c['type'] != 'person', c['path'], c['key']))
    unresolved.extend({'key': c['key'], 'name': c['name'], 'path': c['path'], 'version': c['version'],
                       'field': 'person-table-row', 'known_page': False} for c in structured_rows if not c['verified_identifiers'])
    report = {'structured_person_rows': len(structured_rows), 'scanned_files': len(entries), 'source_files': len(entries) - len(pages),
              'existing_entity_pages': len(pages), 'identity_anchors': len(candidates),
              'identified_person_anchors': sum(c['type'] == 'person' for c in candidates),
              'person_mentions': len(unresolved), 'unconfirmed_mentions': len(unresolved),
              'homonym_candidate_groups': sum(v > 1 for v in Counter(x['name'] for x in unresolved).values()),
              'existing_frontmatter_links': total_links, 'categories': dict(kinds),
              'semantic_body_extraction': 'not-exhaustive; body-only identities require host review',
              'body_review_required': len(sources)}
    return {'schema': 1, 'report': report, 'files': entries, 'anchors': candidates, 'mentions': unresolved}


def batch(root, inventory, offset=0, limit=25):
    if offset < 0 or limit < 1:
        raise ValueError('invalid batch')
    state = store.reconcile(root, store.load(root))
    inputs = {}
    selected = inventory['anchors'][offset:offset + limit]
    for candidate in selected:
        rel = candidate['path']; p = store.safe(root, rel)
        if store.sha(p.read_bytes()) != candidate['version']:
            raise ValueError('inventory source changed')
        sid = model.stable_id('source', state['namespace'], rel)
        c = {k: candidate[k] for k in ('key', 'name', 'type', 'decision', 'identity_evidence', 'verified_identifiers', 'identity_context') if k in candidate}
        # Idempotent anchor identity is preserved by source-local resolution, never by matching a name.
        facts = [{'candidate': c['key'], 'predicate': 'identity_definition',
                  'value': candidate['definition'], 'locator': c['identity_evidence'],
                  'valid_from': None, 'valid_to': None,
                  'verification_status': 'VERIFIED' if candidate.get('original_evidence') else 'UNCONFIRMED'}]
        for predicate, value in candidate.get('attributes', {}).items():
            facts.append({'candidate': c['key'], 'predicate': predicate, 'value': value,
                          'locator': c['identity_evidence'], 'valid_from': None, 'valid_to': None})
        candidates, relations = [c], []
        organization = candidate.get('identity_context', {}).get('organization')
        if organization:
            org_key = model.stable_id('organization', organization)
            candidates.append({'key': org_key, 'name': organization, 'type': 'organization',
                               'decision': 'create', 'identity_evidence': c['identity_evidence']})
            relations.append({'candidate': c['key'], 'predicate': 'member_of', 'object_candidate': org_key,
                              'locator': c['identity_evidence'], 'valid_from': None, 'valid_to': None})
        state = model.integrate(state, {'source_id': sid, 'version': candidate['version'], 'path': rel,
                                       'candidates': candidates, 'facts': facts, 'relations': relations})
        inputs[rel] = candidate['version']
    for mention in inventory['mentions']:
        pid = mention['key']
        if state.get('pending_resolutions', {}).get(pid, {}).get('version') == mention['version']:
            continue
        state['pending'].setdefault(pid, {'reason': 'mention-needs-identity-evidence', **mention})
    return state, inputs, len(selected)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0]); kbconf.add_log_args(ap)
    ap.add_argument('root'); ap.add_argument('--work', required=True)
    ap.add_argument('--inventory', action='store_true'); ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--offset', type=int, default=0); ap.add_argument('--limit', type=int, default=25)
    a = ap.parse_args(); kbconf.setup_logging(a.log_level)
    try:
        inventory = scan(a.root)
        work = Path(a.work).resolve()
        if Path(a.root).resolve() in work.parents or work == Path(a.root).resolve():
            raise ValueError('work folder must be outside library')
        store.private_write(work / 'inventory.json', store.encoded(inventory))
        print(json.dumps(inventory['report'], ensure_ascii=False))
        if a.inventory:
            return 0
        state, inputs, count = batch(a.root, inventory, a.offset, a.limit)
        store.private_write(work / 'batch-summary.json', store.encoded({'offset': a.offset, 'count': count,
            'next_offset': a.offset + count, 'remaining_anchors': max(0, len(inventory['anchors'])-a.offset-count),
            'pending': len(state['pending']), 'dry_run': a.dry_run}))
        _, files = store.prepare(a.root, state, work, inputs)
        print(json.dumps({'batch_items': count, 'planned_files': files, 'dry_run': a.dry_run}))
        return 0
    except (OSError, ValueError, KeyError, TypeError):
        log.error('migration refused; inspect private checkpoint inputs without publishing values')
        return 3


if __name__ == '__main__':
    sys.exit(main())
