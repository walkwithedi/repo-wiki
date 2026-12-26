#!/usr/bin/env python3
"""Entity persistence, anonymous metrics and recoverable, compare-and-swap batches.

Authoritative state and derived per-entity views stay inside the original library.
Plans contain private backups: store outside repositories on the same trusted host.
No personal values or source paths are written to diagnostic output.
"""
import argparse
import base64
from contextlib import contextmanager
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sys
import tempfile
import uuid

import kbconf
import kbmodel as model
import kbwork

log = logging.getLogger('kbentity')


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def safe(root, rel):
    root = Path(root).resolve()
    p = root / rel
    if Path(rel).is_absolute() or any(x in ('..', '.git', '.claude', '.agents') for x in Path(rel).parts):
        raise ValueError('unsafe path')
    if root not in p.resolve().parents or p.is_symlink():
        raise ValueError('path escapes authorized library')
    return p


def private_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def settings(root):
    cfg = kbconf.load_library(str(root))
    ent = cfg['names']['entities_dir']
    folder = ent + '/' + cfg['names'].get('entity_records_dir', kbconf.DEFAULT_NAMES['entity_records_dir'])
    safe(root, folder)
    return cfg, ent, folder


def load(root):
    _, _, folder = settings(root)
    path = safe(root, folder + '/state.json')
    if not path.exists():
        return model.new_state()
    state = json.loads(path.read_text(encoding='utf-8'))
    model.validate(state)
    return state


def cfg_records(root):
    return settings(root)[0]['names'].get('entity_records_dir', kbconf.DEFAULT_NAMES['entity_records_dir'])


def render(root, state):
    model.validate(state)
    _, ent, folder = settings(root)
    generation = sha(encoded(state))
    files = {}
    catalog = {'schema': 1, 'generation': generation, 'entities': {}, 'redirects': state['redirects']}
    # One pass over facts and relations instead of one per entity: the time stays proportional to the
    # size of the state.
    index, linked, records_dir = model.facts_by_entity(state), model.relations_by_entity(state), cfg_records(root)
    for eid, entity in state['entities'].items():
        if eid in state['redirects']:
            files[f'{ent}/{eid}.md'] = ('---\nentity_id: ' + eid + '\n---\n\n身份已合并，请读取 ' +
                                      model.canonical(state, eid) + '。\n').encode()
            continue
        facts = sorted(model.at(state, eid, index=index), key=lambda r: r['fact_id'])
        relations = linked.get(eid, [])
        source_ids = {s['source_id'] for r in facts + relations for s in r['supports']}
        sources = {sid: state['sources'][sid] for sid in source_ids}
        item = {'schema': 1, 'entity': entity, 'facts': facts,
                'relations': relations, 'sources': sources}
        path = f'{folder}/by-id/{eid}.json'
        item['version'] = sha(encoded(item))
        files[path] = encoded(item)
        files[f'{ent}/{eid}.md'] = model.profile(state, eid, records_dir, index=index, relations=linked).encode()
        catalog['entities'][eid] = {'name': entity['name'], 'aliases': entity['aliases'],
                                    'type': entity['type'], 'path': path, 'profile': f'{ent}/{eid}.md', 'sha256': sha(files[path])}
    files[folder + '/catalog.json'] = encoded(catalog)
    files[folder + '/pending.json'] = encoded({'schema': 1, 'generation': generation,
                                              'candidates': state['pending'], 'issues': state.get('issues', {})})
    # The authoritative version marker is written last by apply().
    files[folder + '/state.json'] = encoded(state)
    return files


def prepare(root, state, work, inputs=None):
    root, work = Path(root).resolve(), Path(work).resolve()
    if root == work or root in work.parents:
        raise ValueError('private transaction work folder must be outside library')
    work.mkdir(parents=True, exist_ok=True, mode=0o700)
    work.chmod(0o700)
    files = render(root, state)
    cfg, _, _ = settings(root)
    if cfg.get('sensitivity', {}).get('enabled') and any(
            kbconf.scan_class_a(data.decode('utf-8')) for data in files.values()):
        raise ValueError('class-A data requires masking before preparation')
    items = []
    for rel, data in files.items():
        p = safe(root, rel)
        old = p.read_bytes() if p.exists() else None
        if old == data:
            continue
        items.append({'path': rel, 'before': base64.b64encode(old).decode() if old is not None else None,
                      'after': base64.b64encode(data).decode()})
    plan = {'schema': 1, 'id': str(uuid.uuid4()), 'root': str(root), 'items': items,
            'inputs': inputs or {}, 'checkpoint': [], 'phase': 'prepared'}
    path = work / 'entity-plan.json'
    private_write(path, encoded(plan))
    return path, len(items)


@contextmanager
def lock(root):
    import fcntl
    cache = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'kb-tools' / sha(os.fsencode(Path(root).resolve()))
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    cache.chmod(0o700)
    path = cache / 'entity.lock'
    if path.is_symlink():
        raise ValueError('lock symlink refused')
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    with os.fdopen(fd, 'w') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def execute(path, rollback=False, fail_after=None):
    path = Path(path)
    manifest = path.read_bytes()
    plan = json.loads(manifest)
    checkpoint_path = Path(str(path) + '.checkpoint.json')
    checkpoint = {'id': plan['id'], 'manifest_sha': sha(manifest), 'mode': 'rollback' if rollback else 'apply',
                  'completed': [], 'phase': 'prepared'}
    if checkpoint_path.is_file():
        previous = json.loads(checkpoint_path.read_text())
        if previous.get('manifest_sha') == checkpoint['manifest_sha'] and previous.get('mode') == checkpoint['mode']:
            checkpoint = previous
    root = Path(plan['root']).resolve()
    settings(root)
    if plan.get('schema') != 1:
        raise ValueError('invalid transaction')
    with lock(root):
        # Preflight every target before modifying any file, including resume and rollback.
        items = plan['items']
        before, after = {}, {}
        for item in items:
            rel = item['path']
            if rel in ('AGENTS.md', 'CLAUDE.md', 'README.md', '_kb.json', '_kb-params.md') or any(
                    part.startswith('.') for part in Path(rel).parts):
                raise ValueError('repository configuration cannot be changed by a data transaction')
            before[rel] = base64.b64decode(item['before']) if item['before'] is not None else None
            after[rel] = base64.b64decode(item['after'])
            p = safe(root, rel)
            current = p.read_bytes() if p.exists() else None
            if current not in (before[rel], after[rel]):
                raise ValueError('concurrent modification: transaction refused')
        if not rollback:
            for rel, expected in plan['inputs'].items():
                p = safe(root, rel)
                if not p.is_file() or sha(p.read_bytes()) != expected:
                    raise ValueError('source changed: replan required')
        done = 0
        for item in reversed(items) if rollback else items:
            rel = item['path']
            p = safe(root, rel)
            data = before[rel] if rollback else after[rel]
            current = p.read_bytes() if p.exists() else None
            if current not in (before[rel], after[rel]):
                raise ValueError('concurrent modification during transaction')
            if data is None:
                if p.exists():
                    p.unlink()
            elif not p.exists() or p.read_bytes() != data:
                private_write(p, data)
            done += 1
            if rel not in checkpoint['completed']:
                checkpoint['completed'].append(rel)
            checkpoint['phase'] = 'rolling-back' if rollback else 'applying'
            private_write(checkpoint_path, encoded(checkpoint))
            if fail_after and done == fail_after:
                raise InterruptedError('injected interruption')
        checkpoint['phase'] = 'rolled-back' if rollback else 'applied'
        private_write(checkpoint_path, encoded(checkpoint))
    return len(items)


def check(root):
    state = load(root)
    expected = render(root, state)
    bad = sum(not safe(root, rel).exists() or safe(root, rel).read_bytes() != value for rel, value in expected.items())
    missing = 0
    for source in state['sources'].values():
        if source['active'] and source.get('path'):
            p = safe(root, source['path'])
            if not p.exists() or sha(p.read_bytes()) != source['version']:
                missing += 1
    return {'schema': 1, 'entities': len(state['entities']), 'facts': len(state['facts']),
            'relations': len(state['relations']), 'pending': len(state['pending']),
            'view_mismatches': bad, 'stale_sources': missing}


def query(root, term, when=None):
    _, _, folder = settings(root)
    catalog = safe(root, folder + '/catalog.json')
    authority = safe(root, folder + '/state.json')
    if not catalog.exists() or not authority.exists():
        return {'status': 'UNCONFIRMED', 'matches': [], 'sources': {}}
    metadata = json.loads(catalog.read_text())
    if metadata.get('generation') != sha(authority.read_bytes()):
        raise ValueError('entity view generation is stale')
    return read_entity(lambda path: safe(root, path).read_text(encoding='utf-8'),
                       folder + '/catalog.json', term, when, catalog=metadata)


def pending_sources(root, limit=10, include_unresolved=False):
    """Bounded source navigation without returning personal candidate values."""
    if limit < 1:
        raise ValueError('positive limit required')
    state = load(root)
    groups = {}
    source_lookup = {}
    for source_id, source in state['sources'].items():
        source_lookup.setdefault((source.get('path'), source.get('version')), []).append(source_id)
    for key, item in state['pending'].items():
        sid = item.get('source_id')
        source = state['sources'].get(sid, {})
        path = item.get('path') or source.get('path')
        version = item.get('version') or source.get('version')
        if not path or not version:
            continue
        matches = source_lookup.get((path, version), [])
        sid = sid or (matches[0] if len(matches) == 1 else model.stable_id('source', state['namespace'], path))
        source = state['sources'].get(sid, source)
        safe(root, path)
        group = groups.setdefault((path, version), {'path': path, 'version': version,
                                  'source_id': sid or model.stable_id('source', state['namespace'], path),
                                  'pending_count': 0, 'review_progress': source.get('review_progress') if source.get('version') == version else None})
        group['pending_count'] += 1
    rows, deferred, non_email = [], 0, 0
    for key in sorted(groups):
        row = groups[key]
        source = state['sources'].get(row['source_id'], {})
        historical = source and source.get('version') != row['version']
        completed = source.get('semantic_complete', False)
        p = safe(root, row['path'])
        unavailable = not p.is_file()
        if (historical or completed or unavailable) and not include_unresolved:
            deferred += 1
            continue
        if not unavailable and not email_source(p):
            # Person extraction covers mail material only; other sources are never selected.
            non_email += 1
            continue
        rows.append(row)
    log.info('pending groups: %d selected, %d deferred, %d not email', len(rows), deferred, non_email)
    return {'source_groups': len(groups), 'selected': rows[:limit],
            'remaining_groups': max(0, len(rows)-limit), 'deferred_groups': deferred,
            'non_email_groups': non_email}


def email_source(path):
    try:
        return kbwork.is_email_source(Path(path).read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError):
        return False


def is_source_task(item):
    return bool(item.get('body_review_required')) and 'source-awaits-semantic-integration' in str(item.get('reason', ''))


RETIRED_KINDS = ('tasks', 'mentions')


def retire_non_email(root, state, kinds=RETIRED_KINDS):
    """Drop what nothing works on any more because its source is no mail: source-review tasks, and the bare name
    mentions noted by the historical migration, also those of files that are gone. Everything else stays: other
    candidates, entities, facts, relations. Returns (state, {kind: number dropped})."""
    state = json.loads(json.dumps(state))
    dropped = dict.fromkeys(RETIRED_KINDS, 0)
    mail = {}  # path -> whether it is a mail; None: no such file
    for key, item in list(state['pending'].items()):
        kind = ('tasks' if is_source_task(item) else
                'mentions' if item.get('reason') == 'mention-needs-identity-evidence' else None)
        path = item.get('path') or state['sources'].get(item.get('source_id'), {}).get('path')
        if kind not in kinds or not path:
            continue
        if path not in mail:
            p = safe(root, path)
            mail[path] = email_source(p) if p.is_file() else None
        if mail[path] or (kind == 'tasks' and mail[path] is None):
            continue  # mail sources stay; the task of a missing file is left to reconcile
        state['pending'].pop(key)
        dropped[kind] += 1
    log.info('retired of non-email sources: %s', dropped)
    return state, dropped


def clear_completed_tasks(state, batch):
    """Same rule as delivery: a fully reviewed source version clears its own review tasks."""
    sid = batch['source_id']
    if not state['sources'].get(sid, {}).get('semantic_complete'):
        return state
    for key, item in list(state['pending'].items()):
        if is_source_task(item) and item.get('version') == batch.get('version') and (
                item.get('source_id') == sid or item.get('path') == batch.get('path')):
            state['pending'].pop(key)
    return state


def reconcile(root, state):
    """Withdraw changed/deleted source versions without deleting historical observations."""
    state = json.loads(json.dumps(state))
    for sid, source in list(state['sources'].items()):
        if not source.get('path') or not source['active']:
            continue
        p = safe(root, source['path'])
        actual = sha(p.read_bytes()) if p.is_file() else None
        if actual != source['version']:
            state = model.integrate(state, {'source_id': sid, 'version': actual or source['version'],
                                           'path': source['path'], 'deleted': True})
            state['issues'][model.stable_id('issue', sid)] = {'kind': 'source-needs-reintegration', 'source_id': sid}
            if actual:
                state['pending'][model.stable_id('task', sid, actual)] = {
                    'reason': 'source-awaits-semantic-integration', 'source_id': sid,
                    'path': source['path'], 'version': actual, 'body_review_required': True}
    return state


def mask_result(value, keep=4):
    """Mask class-A response fields; storage and internal evidence retain their ACLs."""
    if isinstance(value, list):
        return [mask_result(x, keep) for x in value]
    if isinstance(value, dict):
        out = {k: mask_result(v, keep) for k, v in value.items()}
        high = value.get('sensitivity') in ('class_a', 'A', 'high') or re.search(
            r'^(password|passcode|otp|identity_number|bank_card|account_number|身份证号|证件号码|银行账号|密码|验证码)$',
            str(value.get('predicate', '')), re.I)
        if high and 'value' in value:
            raw = str(value['value'])
            n = min(keep, len(raw) // 2)
            out['value'] = '*' * max(4, len(raw) - n) + (raw[-n:] if n else '')
            out['redacted'] = True
        return out
    if isinstance(value, str):
        for pattern in (kbconf.ID18_RE, kbconf.LONG_RE, kbconf.GROUPED_RE):
            value = pattern.sub(lambda m: kbconf.shown(m.group(1), keep), value)
        return value
    return value


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    kbconf.add_log_args(ap)
    sub = ap.add_subparsers(dest='command', required=True)
    for command in ('check', 'reconcile', 'integrate', 'merge', 'query', 'pending', 'retire-non-email'):
        p = sub.add_parser(command)
        p.add_argument('root')
        if command in ('reconcile', 'integrate', 'merge', 'retire-non-email'):
            p.add_argument('--work', required=True)
        if command == 'retire-non-email':
            p.add_argument('--kind', action='append', choices=RETIRED_KINDS,
                           help='drop only this kind (repeatable; default: both)')
        if command == 'integrate':
            p.add_argument('--batch', required=True)
        if command == 'merge':
            p.add_argument('--old', required=True); p.add_argument('--target', required=True)
            p.add_argument('--evidence', required=True)
        if command == 'pending':
            p.add_argument('--limit', type=int, default=10)
            p.add_argument('--include-unresolved', action='store_true')
            p.add_argument('--out')
        if command == 'query':
            p.add_argument('--term', required=True); p.add_argument('--at')
    for command in ('apply', 'rollback'):
        p = sub.add_parser(command); p.add_argument('plan')
    a = ap.parse_args()
    kbconf.setup_logging(a.log_level)
    try:
        if a.command in ('apply', 'rollback'):
            print(json.dumps({'files': execute(a.plan, a.command == 'rollback'), 'phase': a.command}))
            return 0
        if a.command == 'check':
            result = check(a.root); print(json.dumps(result))
            return 3 if result['view_mismatches'] or result['stale_sources'] else 0
        if a.command == 'pending':
            result = pending_sources(a.root, a.limit, a.include_unresolved)
            if a.out:
                work = Path(a.out).resolve(); root = Path(a.root).resolve()
                if work == root or root in work.parents:
                    raise ValueError('pending work must be outside library')
                state = load(root)
                keys = {(item['path'], item['version']) for item in result['selected']}
                selected = {}
                for key, item in state['pending'].items():
                    source = state['sources'].get(item.get('source_id'), {})
                    if (item.get('path') or source.get('path'), item.get('version') or source.get('version')) in keys:
                        selected[key] = item
                private_write(work, encoded({'navigation': result, 'pending': selected}))
                print(json.dumps({'selected_sources': len(result['selected']), 'deferred_groups': result['deferred_groups'], 'saved': True}))
            else:
                print(json.dumps(result, ensure_ascii=False))
            return 0
        if a.command == 'query':
            # Query output is authorized evidence, not diagnostic logging. Host masks by policy.
            print(json.dumps(mask_result(query(a.root, a.term, a.at)), ensure_ascii=False)); return 0
        state = load(a.root)
        inputs = {}
        if a.command == 'integrate':
            batches = json.loads(Path(a.batch).read_text())
            for batch in batches if isinstance(batches, list) else [batches]:
                if batch.get('path') and not batch.get('deleted'):
                    p = safe(a.root, batch['path']); actual = sha(p.read_bytes())
                    if actual != batch['version']:
                        raise ValueError('source version mismatch')
                    if not email_source(p):
                        problem = model.non_mail_problem(state, batch)
                        if problem:
                            log.error('refused batch: %s', problem)
                            raise ValueError(problem)
                    inputs[batch['path']] = actual
                    batch = dict(batch, source_id=model.stable_id('source', state['namespace'], batch['path']))
                state = model.integrate(state, batch)
                if batch.get('path'):
                    state = clear_completed_tasks(state, batch)
        elif a.command == 'retire-non-email':
            state, dropped = retire_non_email(a.root, state, a.kind or RETIRED_KINDS)
            print(json.dumps({'retired': dropped}))
        elif a.command == 'merge':
            state = model.merge(state, a.old, a.target, json.loads(Path(a.evidence).read_text()))
        else:
            state = reconcile(a.root, state)
        _, count = prepare(a.root, state, a.work, inputs)
        print(json.dumps({'planned_files': count, 'status': 'prepared'}))
        return 0
    except (OSError, ValueError, KeyError, TypeError):
        log.error('entity operation refused; inspect private inputs and versions without publishing their values')
        return 3




def read_entity(read, catalog_path, term, when=None, catalog=None):
    """Connector-friendly per-entity reads. Host pins read to one authorized ref.

    Catalog is a derived locator, so every shard hash and active source version is
    checked. History-aware hosts may separately verify superseded supports via Git.
    No search or tree capability is assumed, and no full graph is downloaded.
    """
    catalog = json.loads(read(catalog_path)) if catalog is None else catalog
    if catalog.get('schema') != 1:
        raise ValueError('unknown catalog schema')
    ids = [eid for eid, row in catalog['entities'].items() if term in (eid, row['name'], *row['aliases'])]
    if term in catalog.get('redirects', {}):
        current, seen = term, set()
        while current in catalog['redirects']:
            if current in seen:
                raise ValueError('redirect cycle')
            seen.add(current); current = catalog['redirects'][current]['target']
        ids = [current]
    matches, sources = [], {}
    source_cache = {}
    for eid in ids:
        row = catalog['entities'][eid]
        raw = read(row['path'])
        if sha(raw.encode()) != row['sha256']:
            raise ValueError('stale entity shard')
        shard = json.loads(raw)
        if shard.get('schema') != 1 or shard['entity']['entity_id'] != eid:
            raise ValueError('invalid entity shard')
        facts = []
        for fact in shard['facts'] + shard['relations']:
            if when and (not fact['valid_from'] or fact['valid_from'] > when or
                         (fact['valid_to'] and when >= fact['valid_to'])):
                continue
            confirmed = False
            for support in fact['supports']:
                source = shard['sources'][support['source_id']]
                key = (source.get('path'), support['version'])
                if key not in source_cache:
                    try:
                        source_cache[key] = bool(source.get('active') and source.get('path') and
                            source['version'] == support['version'] and sha(read(source['path']).encode()) == support['version'])
                    except (OSError, RuntimeError):
                        source_cache[key] = False
                confirmed |= source_cache[key] and support.get('verification_status', 'VERIFIED') == 'VERIFIED'
            if not confirmed:
                fact['verification_status'] = 'UNCONFIRMED'
            if 'fact_id' in fact:
                facts.append(fact)
        relations = [r for r in shard['relations'] if not when or (r.get('valid_from') and r['valid_from'] <= when and
                      (not r.get('valid_to') or when < r['valid_to']))]
        matches.append({'entity': shard['entity'], 'facts': facts, 'relations': relations})
        sources.update(shard['sources'])
    return {'status': 'VERIFIED' if len(ids) == 1 else 'UNCONFIRMED', 'matches': matches, 'sources': sources}


if __name__ == '__main__':
    sys.exit(main())
