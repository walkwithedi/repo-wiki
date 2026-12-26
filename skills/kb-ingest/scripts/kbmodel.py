"""Pure temporal entity reducer. Caller owns extraction, access and transactional delivery.

No implicit identity decisions from names, confidence scores or insertion order.
All input examples and tests must be synthetic. No source values are logged.
"""
from copy import deepcopy
import hashlib
import json
import re
import uuid

import kbconf
from urllib.parse import quote
from datetime import date

SCHEMA = 1


def stable_id(prefix, *parts):
    payload = json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return prefix + '-' + hashlib.sha256(payload.encode()).hexdigest()[:32]


def new_state():
    return {'schema': SCHEMA, 'namespace': str(uuid.uuid4()), 'entities': {},
            'facts': {}, 'relations': {}, 'sources': {}, 'redirects': {}, 'pending': {}, 'resolutions': {}, 'issues': {}, 'pending_resolutions': {}}


def non_mail_problem(state, batch):
    """None when a batch from a non-mail source may be integrated, else the reason.

    Identities are anchored in mail sources only. A non-mail source (notes, minutes, lists)
    may add facts and relations to entities whose identity is already confirmed, and only
    when the user confirmed the items (user_confirmed: true); it never creates or resolves
    identities.
    """
    if not any(batch.get(k) for k in ('candidates', 'facts', 'relations', 'pending_decisions')):
        return None
    if batch.get('user_confirmed') is not True:
        return 'facts from a non-mail source need user_confirmed: true'
    if batch.get('candidates') or batch.get('pending_decisions'):
        return 'a non-mail source cannot create or resolve identities'

    def confirmed(eid):
        try:
            return state['entities'][canonical(state, eid)].get('identity_status') == 'confirmed'
        except (ValueError, KeyError, TypeError):
            return False
    for row in batch.get('facts', []):
        if 'candidate' in row or not confirmed(row.get('entity_id')):
            return 'non-mail facts must name a confirmed entity_id'
    for row in batch.get('relations', []):
        if 'candidate' in row or 'object_candidate' in row or not (
                confirmed(row.get('subject_id')) and confirmed(row.get('object_id'))):
            return 'non-mail relations must name confirmed subject_id and object_id'
    return None


def canonical(state, entity_id):
    seen = set()
    while entity_id in state['redirects']:
        if entity_id in seen:
            raise ValueError('redirect cycle')
        seen.add(entity_id)
        entity_id = state['redirects'][entity_id]['target']
    if entity_id not in state['entities']:
        raise ValueError('unknown entity')
    return entity_id


def resolve(state, candidate):
    """Stable identifiers must have evidence verified by the host, never just an LLM score.

    Organization and role are contextual, not stable identifiers. Same name, without a
    supported stable identifier, remains a candidate until explicit identity review.
    """
    identifiers = candidate.get('verified_identifiers', {})
    matches = []
    for eid, entity in state['entities'].items():
        if eid in state['redirects']:
            continue
        known = entity.get('identifiers', {})
        if identifiers and any(known.get(k) == v for k, v in identifiers.items()):
            if any(k in known and known[k] != v for k, v in identifiers.items()):
                return None, 'identifier-conflict'
            matches.append(eid)
    if len(matches) == 1:
        entity = state['entities'][matches[0]]
        known_names = {entity['name'], *entity.get('aliases', [])}
        context = candidate.get('identity_context', {})
        if any(k in entity.get('identity_context', {}) and entity['identity_context'][k] != v for k, v in context.items()) and not candidate.get('identity_continuity_evidence'):
            return None, 'identity-context-conflict'
        if candidate.get('name') not in known_names and not known_names.intersection(candidate.get('verified_aliases', [])):
            return None, 'name-identifier-conflict'
        return matches[0], 'matched'
    if matches:
        return None, 'ambiguous'
    if identifiers:
        if any(candidate.get('name') in (e['name'], *e.get('aliases', [])) for eid, e in state['entities'].items() if eid not in state['redirects']):
            return None, 'same-name-new-identifier'
        return None, 'new'
    return None, 'needs-review'


def supported(row, state):
    return [s for s in row['supports'] if state['sources'].get(s['source_id'], {}).get('active')
            and state['sources'][s['source_id']]['version'] == s['version']]


def refresh_status(state):
    for collection in ('facts', 'relations'):
        for row in state[collection].values():
            row['verification_status'] = 'VERIFIED' if any(s.get('verification_status', 'VERIFIED') == 'VERIFIED'
                for s in supported(row, state)) else 'UNCONFIRMED'
    groups = {}
    for row in state['facts'].values():
        if row.get('single_valued') and row['verification_status'] != 'UNCONFIRMED':
            groups.setdefault((row['entity_id'], row['predicate']), []).append(row)
    for rows in groups.values():
        for n, a in enumerate(rows):
            for b in rows[n + 1:]:
                if a['value'] != b['value'] and (
                        not a['valid_to'] or not b['valid_from'] or a['valid_to'] > b['valid_from']) and (
                        not b['valid_to'] or not a['valid_from'] or b['valid_to'] > a['valid_from']):
                    a['verification_status'] = b['verification_status'] = 'CONFLICTED'


def integrate(state, batch, in_place=False):
    """Return new state, leaving input unchanged on validation failure. in_place=True changes state itself
    instead of a copy of it: for a caller that owns state and registers a source without extracted content.

    batch: source_id/version/observed_at plus candidates, facts and relations.
    Candidate keys are source-local, stable across retries. Explicit decisions can
    create/associate identity only with a nonempty evidence reference. Dates ISO.
    A source revision replaces its supports without erasing earlier observations.
    """
    if state.get('schema') != SCHEMA:
        raise ValueError('unsupported schema')
    sid, ver = batch['source_id'], batch['version']
    if not sid or not ver:
        raise ValueError('source identity/version required')
    out = state if in_place else deepcopy(state)
    out.setdefault('resolutions', {})
    out.setdefault('issues', {})
    prior_source = out['sources'].get(sid)
    history = deepcopy(prior_source.get('history', [])) if prior_source else []
    if prior_source and prior_source['version'] != ver:
        snapshot = {k: v for k, v in prior_source.items() if k != 'history'}
        if snapshot not in history:
            history.append(snapshot)
    out['sources'][sid] = {'version': ver, 'active': not batch.get('deleted', False),
                           'path': batch.get('path'), 'observed_at': batch.get('observed_at'),
                           'document_at': batch.get('document_at'), 'ingested_at': batch.get('ingested_at'), 'history': history,
                           'review_progress': deepcopy(batch.get('review_progress', prior_source.get('review_progress')
                               if prior_source and prior_source['version'] == ver else None)),
                           'semantic_complete': bool(batch.get('semantic_complete', prior_source.get('semantic_complete', False)
                               if prior_source and prior_source['version'] == ver else False))}
    mapping = {}
    for c in batch.get('candidates', []):
        key = c['key']
        eid, reason = resolve(out, c)
        resolution_key = stable_id('resolution', sid, key)
        prior = out['resolutions'].get(resolution_key)
        if prior and not eid and reason not in ('identifier-conflict', 'name-identifier-conflict', 'identity-context-conflict'):
            prior_id = canonical(out, prior)
            known = out['entities'][prior_id]
            proposed = c.get('verified_identifiers', {})
            conflict = any(k in known['identifiers'] and known['identifiers'][k] != v for k, v in proposed.items())
            same_name = c.get('name') in (known['name'], *known.get('aliases', []))
            if not conflict and same_name:
                eid = prior_id
            else:
                reason = 'source-identity-changed'
        if c.get('type', 'person') != 'person':
            eid = canonical(out, prior) if prior else None
            reason = 'new' if c.get('identity_evidence') else 'needs-review'
        decision = c.get('decision')
        if decision and not c.get('identity_evidence'):
            raise ValueError('identity decision requires evidence')
        if decision and decision != 'create':
            eid = canonical(out, decision)
            known = out['entities'][eid]['identifiers']
            if any(k in known and known[k] != v for k, v in c.get('verified_identifiers', {}).items()):
                raise ValueError('association conflicts with stable identifier')
        if not eid and (reason == 'new' or decision == 'create'):
            # Deterministic only within this library and stable first-appearance source/key.
            eid = 'entity-' + str(uuid.uuid5(uuid.UUID(out['namespace']), sid + '\0' + key))
            if eid in out['entities']:
                existing = out['entities'][eid]
                if existing['name'] != c['name'] or any(k in existing['identifiers'] and existing['identifiers'][k] != v
                        for k, v in c.get('verified_identifiers', {}).items()):
                    eid = 'entity-' + str(uuid.uuid5(uuid.UUID(out['namespace']), sid + '\0' + key + '\0' + ver))
            out['entities'].setdefault(eid, {'entity_id': eid, 'type': c.get('type', 'person'), 'name': c['name'],
                                             'aliases': [], 'identifiers': {}, 'identity_status': 'confirmed', 'identity_context': deepcopy(c.get('identity_context', {})),
                                             'identity_sources': [{'source_id': sid, 'version': ver,
                                                                   'locator': c.get('identity_evidence', key)}]})
        pending_key = stable_id('candidate', sid, key)
        if not eid:
            out['pending'][pending_key] = {'source_id': sid, 'version': ver, 'reason': reason, 'key': key, 'candidate': deepcopy(c),
                                            'facts': [deepcopy(x) for x in batch.get('facts', []) if x.get('candidate') == key],
                                            'relations': [deepcopy(x) for x in batch.get('relations', []) if x.get('candidate') == key]}
            continue
        out['pending'].pop(pending_key, None)
        entity = out['entities'][eid]
        entity['identifiers'].update(c.get('verified_identifiers', {}))
        entity['aliases'] = sorted(set(entity['aliases']) | set(c.get('verified_aliases', [])))
        out['resolutions'][resolution_key] = eid
        mapping[key] = eid
    for collection, idkey in (('facts', 'fact_id'), ('relations', 'relation_id')):
        for item in batch.get(collection, []):
            row = deepcopy(item)
            subject = row.pop('candidate', None)
            if subject is not None:
                if subject not in mapping:
                    continue  # unresolved candidate is retained for host review; no false identity fact
                row['entity_id' if collection == 'facts' else 'subject_id'] = mapping[subject]
            key = 'entity_id' if collection == 'facts' else 'subject_id'
            row[key] = canonical(out, row[key])
            if collection == 'relations':
                if 'object_candidate' in row:
                    object_key = row.pop('object_candidate')
                    if object_key not in mapping:
                        continue
                    row['object_id'] = mapping[object_key]
                row['object_id'] = canonical(out, row['object_id'])
            if not row.get('predicate') or not row.get('locator'):
                raise ValueError('predicate and source locator required')
            start, end = row.get('valid_from'), row.get('valid_to')
            for value_date in (start, end):
                if value_date is not None:
                    date.fromisoformat(value_date)
            if start and end and start >= end:
                raise ValueError('empty validity interval')
            value = row['value'] if collection == 'facts' else row['object_id']
            rid = stable_id('fact' if collection == 'facts' else 'relation', row[key], row['predicate'], value, start, end)
            support = {'source_id': sid, 'version': ver, 'locator': row.pop('locator'),
                       'observed_at': batch.get('observed_at'), 'verified_at': row.pop('verified_at', None),
                       'verification_status': row.pop('verification_status', 'VERIFIED')}
            saved = out[collection].setdefault(rid, {**row, idkey: rid, 'valid_from': start,
                                                     'valid_to': end, 'supports': [], 'recorded_at': batch.get('ingested_at'),
                                                     'sensitivity': row.get('sensitivity', 'private')})
            if not any((x['source_id'], x['version'], x['locator']) ==
                       (sid, ver, support['locator']) for x in saved['supports']):
                saved['supports'].append(support)
    out.setdefault('pending_resolutions', {})
    for decision in batch.get('pending_decisions', []):
        pending_id = decision['pending_id']
        if not decision.get('evidence'):
            raise ValueError('pending decision requires evidence')
        status = decision.get('status', 'resolved')
        target = mapping.get(decision.get('candidate')) or decision.get('entity_id')
        if status == 'resolved':
            target = canonical(out, target)
        elif status != 'not-person':
            raise ValueError('invalid pending decision')
        if pending_id in out['pending']:
            original = out['pending'][pending_id]
            if original.get('source_id') not in (None, sid) or original.get('version') not in (None, ver) or original.get('path') not in (None, batch.get('path')):
                raise ValueError('pending decision source mismatch')
            out['pending_resolutions'][pending_id] = {'status': status, 'entity_id': target,
                'source_id': sid, 'version': ver, 'evidence': decision['evidence']}
            out['pending'].pop(pending_id)
    for assertion in batch.get('card_assertions', []):
        eid = mapping.get(assertion.get('candidate'), assertion.get('entity_id'))
        for row in out['facts'].values():
            if row['entity_id'] == eid and row['predicate'] == assertion['predicate'] and row['value'] != assertion['value']:
                out['issues'][stable_id('card-conflict', eid, assertion['predicate'])] = {
                    'kind': 'current-card-conflict', 'entity_id': eid, 'predicate': assertion['predicate'],
                    'card_reference': assertion['source_ref'], 'fact_id': row['fact_id'], 'status': 'needs-review'}
    refresh_status(out)
    for issue in out['issues'].values():
        if issue.get('kind') == 'current-card-conflict' and issue.get('fact_id') in out['facts']:
            out['facts'][issue['fact_id']]['verification_status'] = 'CONFLICTED'
    for row in out['facts'].values():
        if row['verification_status'] == 'CONFLICTED':
            issue_id = stable_id('issue', row['entity_id'], row['predicate'])
            out['issues'][issue_id] = {'kind': 'fact-conflict', 'entity_id': row['entity_id'],
                                       'predicate': row['predicate'], 'status': 'needs-review'}
    return out


def facts_by_entity(state):
    """{canonical entity id: its fact rows in state order}: one pass over the facts, for callers that
    ask at() about many entities."""
    out = {}
    for r in state['facts'].values():
        out.setdefault(canonical(state, r['entity_id']), []).append(r)
    return out


def relations_by_entity(state):
    """{entity id: relations naming it as subject or object, by relation_id}: one pass over the relations."""
    out = {}
    for r in sorted(state['relations'].values(), key=lambda r: r['relation_id']):
        for eid in dict.fromkeys((r['subject_id'], r['object_id'])):
            out.setdefault(eid, []).append(r)
    return out


def at(state, entity_id, when=None, index=None):
    """Copies of the entity's facts (valid at when, if given); index from facts_by_entity(state) saves
    scanning every fact again."""
    eid = canonical(state, entity_id)
    rows = (facts_by_entity(state) if index is None else index).get(eid, [])
    return [deepcopy(r) for r in rows if
            (when is None or (r['valid_from'] is not None and r['valid_from'] <= when and
                              (r['valid_to'] is None or when < r['valid_to'])))]


def profile(state, entity_id, records_dir=None, index=None, relations=None):
    """Derived readable view; does not assert unknown-time observations are current.

    index (facts_by_entity) and relations (relations_by_entity) of the same state save rescanning it
    for each entity; the page is the same with or without them."""
    records_dir = records_dir or kbconf.DEFAULT_NAMES['entity_records_dir']
    eid = canonical(state, entity_id)
    entity = state['entities'][eid]
    lines = ['---', 'entity_id: ' + eid, 'schema: 1', '---', '', '# ' + entity['name'], '',
             '身份状态：' + entity['identity_status'],
             '别名：' + ('、'.join(entity.get('aliases', [])) or '暂无已核实别名'), '',
             f'[结构化档案]({records_dir}/by-id/{eid}.json)', '',
             '## 属性观察（有效时间未知时不代表当前）', '']
    facts = at(state, eid, index=index)
    linked = (relations_by_entity(state) if relations is None else relations).get(eid, [])
    for row in sorted(facts, key=lambda r: r['fact_id']):
        lines.append('- ' + json.dumps({k: row.get(k) for k in ('predicate', 'value', 'valid_from', 'valid_to',
                                                                'verification_status', 'supports')}, ensure_ascii=False, sort_keys=True))
    lines += ['', '## 关系', '']
    for row in linked:
        lines.append('- ' + json.dumps(row, ensure_ascii=False, sort_keys=True))
    lines += ['', '## 来源与证据', '']
    supports = {s['source_id'] for row in facts + linked for s in row['supports']}
    for sid in sorted(supports):
        source = state['sources'][sid]
        if source.get('path'):
            label = source['path'].replace('[', '\\[').replace(']', '\\]')
            lines.append(f"- [{label}](../{quote(source['path'], safe='/')})；当前文件状态：{'可读取，各属性须核对支持版本' if source['active'] else '需重新核实'}")
    lines += ['', '## 待确认事项', '', f'查看[待确认索引]({records_dir}/pending.json)，按来源消歧和核实时间。']
    return '\n'.join(lines) + '\n'


def merge(state, old, target, evidence):
    """Explicit, evidenced identity mapping; never inferred from a name."""
    if not evidence:
        raise ValueError('merge evidence required')
    old, target = canonical(state, old), canonical(state, target)
    if old == target:
        return deepcopy(state)
    if state['entities'][old]['type'] != state['entities'][target]['type']:
        raise ValueError('entity type conflict')
    a, b = state['entities'][old].get('identifiers', {}), state['entities'][target].get('identifiers', {})
    if any(k in b and b[k] != v for k, v in a.items()):
        raise ValueError('identifier conflict')
    out = deepcopy(state)
    out['redirects'][old] = {'target': target, 'evidence': deepcopy(evidence)}
    entity = out['entities'][target]
    entity['identifiers'].update(a)
    entity['aliases'] = sorted(set(entity['aliases']) | set(out['entities'][old]['aliases']) |
                               {out['entities'][old]['name']})
    for collection, idkey in (('facts', 'fact_id'), ('relations', 'relation_id')):
        merged = {}
        for row in out[collection].values():
            key = 'entity_id' if collection == 'facts' else 'subject_id'
            row[key] = canonical(out, row[key])
            if collection == 'relations':
                row['object_id'] = canonical(out, row['object_id'])
            value = row['value'] if collection == 'facts' else row['object_id']
            rid = stable_id('fact' if collection == 'facts' else 'relation', row[key], row['predicate'],
                            value, row['valid_from'], row['valid_to'])
            row[idkey] = rid
            if rid not in merged:
                merged[rid] = row
            else:
                for support in row['supports']:
                    if support not in merged[rid]['supports']:
                        merged[rid]['supports'].append(support)
        out[collection] = merged
    refresh_status(out)
    return out


def validate(state):
    if state.get('schema') != SCHEMA:
        raise ValueError('unsupported entity schema')
    uuid.UUID(state['namespace'])
    for eid, entity in state['entities'].items():
        if not re.fullmatch(r'(?:entity|person)-[0-9a-f-]{36}', eid):
            raise ValueError('invalid entity id')
        uuid.UUID(eid.split('-', 1)[1])
        if entity['entity_id'] != eid or not entity.get('name') or not entity.get('type'):
            raise ValueError('invalid entity')
        canonical(state, eid)
    for collection in ('facts', 'relations'):
        for row in state[collection].values():
            canonical(state, row['entity_id'] if collection == 'facts' else row['subject_id'])
            if collection == 'relations':
                canonical(state, row['object_id'])
            for support in row['supports']:
                if support['source_id'] not in state['sources'] or not support.get('locator'):
                    raise ValueError('missing source')
    for source in state['sources'].values():
        if not isinstance(source.get('version'), str):
            raise ValueError('invalid source version')
    return True
