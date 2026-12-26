"""Automatic candidate registration during preview; source preservation is unconditional.

Semantic facts are supplied by the host in work-folder extraction batches. This hook
never guesses identities from matching names or overwrites current conclusion cards.
"""
import json
import logging
from pathlib import Path
import re

import kbentity as store
import kbmodel as model
import entity_migrate
import kbwork


def prepare_output(root, out, report=None):
    """Register every new or changed topic file of out, integrate the extraction batches beside it and write
    the records that change into out; returns the state. report, a dict when given, gets the number of
    extraction batches and of those refused."""
    cfg, ent, folder = store.settings(root)
    root, out = Path(root), Path(out)
    state = store.load(root)
    staged = out / folder / 'state.json'
    if staged.is_file() and not (root / folder / 'state.json').exists():
        state['namespace'] = json.loads(staged.read_text())['namespace']
    state = store.reconcile(root, state)
    # An optional extraction file belongs in the private work folder, never in the delivery.
    extraction = out.parent / 'entity-extractions.json'
    try:
        batches = json.loads(extraction.read_text()) if extraction.is_file() else []
    except (ValueError, OSError):
        batches = []
        logging.getLogger('entity_intake').warning('extraction unreadable; preserving sources and retry tasks')
    if isinstance(batches, dict):
        batches = [batches]
    if not isinstance(batches, list):
        batches = []
    summary_names = {cfg['names'][k] for k in ('spec', 'index', 'status_card', 'open_items', 'changelog', 'glossary')}
    changed = False
    for p in sorted(out.glob('*.md')):
        if p.name in summary_names or p.name.startswith('_'):
            continue
        text = p.read_text(encoding='utf-8'); version = store.sha(p.read_bytes())
        sid = model.stable_id('source', state['namespace'], p.name)
        old = state['sources'].get(sid)
        if old and old['version'] == version and old['active']:
            continue
        # reconcile returned a copy of its own, so registering needs no further one for each file
        state = model.integrate(state, {'source_id': sid, 'version': version, 'path': p.name}, in_place=True)
        state['sources'][sid]['kind'] = kbwork.source_kind(text)
        meta, end = entity_migrate.metadata(text)
        candidates = []
        for key, value in meta.items():
            if re.search(r'person|people|人员|人物|参会|联系人', key, re.I):
                candidates += [{'name': name, 'field': key} for name in entity_migrate.LINK.findall(value)]
        if not kbwork.is_email_source(text):
            # Person extraction is limited to mail sources; other files are registered as sources only.
            changed = True
            continue
        task = model.stable_id('task', sid, version)
        state['pending'][task] = {'reason': 'source-awaits-semantic-integration', 'source_id': sid,
                                 'version': version, 'candidate_mentions': candidates, 'body_review_required': True}
        changed = True
    refused = 0
    for batch in batches:
        try:
            p = store.safe(out, batch['path'])
            if not p.is_file():
                p = store.safe(root, batch['path'])
            if store.sha(p.read_bytes()) != batch['version']:
                raise ValueError('extraction source version mismatch')
            text = p.read_text(encoding='utf-8')
            kind = kbwork.source_kind(text)
            if not kbwork.is_email_source(text):
                problem = model.non_mail_problem(state, batch)
                if problem:
                    raise ValueError(problem)
            if kind == 'derived' and any(batch.get(key) for key in (
                    'candidates', 'facts', 'relations', 'pending_decisions', 'card_assertions')):
                raise ValueError('derived answers require original-source extraction')
            batch = dict(batch, source_id=model.stable_id('source', state['namespace'], batch['path']))
            state = model.integrate(state, batch)
            state['sources'][batch['source_id']]['kind'] = kind
            if state['sources'][batch['source_id']].get('semantic_complete'):
                for task_id, task in list(state['pending'].items()):
                    if task.get('source_id') == batch['source_id'] and task.get('version') == batch['version'] and task.get('body_review_required'):
                        state['pending'].pop(task_id, None)
            else:
                task_id = model.stable_id('task', batch['source_id'], batch['version'])
                state['pending'].setdefault(task_id, {'reason': 'source-awaits-semantic-integration',
                    'source_id': batch['source_id'], 'path': batch['path'], 'version': batch['version'],
                    'body_review_required': True})
            changed = True
        except (OSError, KeyError, ValueError, TypeError) as e:
            refused += 1
            logging.getLogger('entity_intake').warning('refused batch, its source and retry task are kept: %s',
                                                       e if isinstance(e, ValueError) else type(e).__name__)
    if report is not None:
        report.update(batches=len(batches), refused=refused)
    if changed or (root / folder / 'state.json').exists():
        for rel, data in store.render(root, state).items():
            target = out / rel
            # Do not cause unrelated profiles to be delivered again.
            current = root / rel
            if not current.exists() or current.read_bytes() != data:
                store.private_write(target, data)
    return state
