#!/usr/bin/env python3
"""Task planning and provenance checks. Semantic relevance remains a host judgement.

Never logs request text, private paths, excerpts or personal values. Work products
are explicit private outputs, not knowledge-base writes or diagnostic logs.
"""
import argparse
from datetime import date, datetime
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import tempfile

import kbconf

KINDS = {'KB_FACT', 'INPUT_OBSERVATION', 'INFERENCE', 'GENERAL_KNOWLEDGE', 'PROPOSAL'}
SOURCE_KINDS = {'raw', 'status_card', 'derived', 'input', 'external'}


def source_kind(text, declared='raw'):
    """Conservative derived-view detection; explicit lineage still belongs to host."""
    if re.search(r'(?im)^entity_id:|^(?:source|来源)\s*[:：]\s*(?:knowledge base answer|知识库问答)|'
                 r'^source_kind:\s*derived|^\d+[.、]\s*(?:answer snapshot of|\d{4}-\d{2}-\d{2} 的问答快照)',
                 '\n'.join(text.splitlines()[:60])):
        return 'derived'
    return declared


EMAIL_FILE = re.compile(r'(?im)^[^:\n]{1,40}:\s*["\']?[^"\'\n]*\.(?:eml|msg)["\']?\s*$')
EMAIL_HEADER = re.compile(r'(?m)^\|\s*(?:发件人|From)\s*\|')


def is_email_source(text):
    """True for mail material: an .eml/.msg original in the metadata, or a sender row near the top.

    Person extraction runs only on these sources, because names there come with
    addresses that can be checked against the source text.
    """
    head = '\n'.join(text.splitlines()[:80])
    return bool(EMAIL_FILE.search(head) or EMAIL_HEADER.search(head))


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def plan(request, kind='recall', today=None, month=None, year=None):
    """Host supplies intent and month, never a product-name/backend heuristic."""
    today = today or date.today()
    if kind not in ('recall', 'timeline', 'deliverable') or not request.strip():
        raise ValueError('invalid task')
    questions = {
        'recall': ['direct facts', 'related functions and entities', 'conditions and restrictions',
                   'history and conflicting evidence'],
        'timeline': ['identifiers and scope', 'planned and actual dates', 'all recorded statuses',
                     'changes, impacts, dependencies and unresolved issues'],
        'deliverable': ['audience and purpose', 'current situation with sources',
                        'gaps and conflicting facts', 'analysis and proposed actions with assumptions']}
    result = {'schema': 1, 'request': request, 'kind': kind, 'as_of': today.isoformat(),
              'questions': [{'id': f'q{n}', 'question': q,
                             'requires_verified': not (kind == 'deliverable' and n == 4)}
                            for n, q in enumerate(questions[kind], 1)],
              'presentation': 'conclusions_with_evidence_appendix', 'missing_evidence': 'draft_with_gaps',
              'phases': ['questions', 'recall', 'verify_deduplicate_relate', 'knowledge_inventory',
                         'analysis', 'deliverable'], 'coverage': {'families': [], 'unread': [], 'failures': [],
                                                               'scope_reviewed': False},
              'sources': {}, 'claims': []}
    if month is not None:
        start = date(year if year is not None else today.year, month, 1)
        end = date(start.year + (month == 12), month % 12 + 1, 1)
        result['event_window'] = {'from': start.isoformat(), 'to_exclusive': end.isoformat(),
                                  'year_defaulted': year is None,
                                  'status_filter': None, 'date_basis': 'event_not_ingestion'}
    elif year is not None:
        raise ValueError('year requires month')
    return result


def check(bundle, read):
    """read(source) must enforce authorized scope and a pinned backend revision.

    Exact quote, location and version checks do not prove entailment. The host
    must read complete relevant context and explicitly record semantic_reviewed.
    Completion of source families is also a host attestation, never inferred here.
    """
    if bundle.get('schema') != 1:
        raise ValueError('unknown work schema')
    sources, claims = bundle['sources'], bundle['claims']
    if not isinstance(sources, dict) or not isinstance(claims, list):
        raise ValueError('invalid work collections')
    ids = [c['id'] for c in claims]
    if len(ids) != len(set(ids)):
        raise ValueError('duplicate claim ID')
    by_id = {c['id']: c for c in claims}
    bodies, source_status, groups = {}, {}, {}
    for sid, source in sources.items():
        if source.get('kind') not in SOURCE_KINDS:
            raise ValueError('invalid source kind')
        try:
            body = read(source)
            if sha(body) != source['version']:
                source_status[sid] = 'STALE'
            else:
                bodies[sid] = body
                source_status[sid] = 'AVAILABLE'
                groups.setdefault(source['version'], []).append(sid)
        except (OSError, RuntimeError, KeyError):
            source_status[sid] = 'BACKEND_LIMITED'
    visiting, statuses = set(), {}

    def evaluate(cid):
        if cid in visiting:
            raise ValueError('cyclic reasoning')
        if cid in statuses:
            return statuses[cid]
        claim = by_id[cid]
        if claim.get('kind') not in KINDS or not str(claim.get('text', '')).strip():
            raise ValueError('invalid claim')
        visiting.add(cid)
        premises = [evaluate(p) for p in claim.get('premises', [])]
        supported = False
        for ref in claim.get('source_refs', []):
            sid = ref['source_id']
            source = sources[sid]
            if sid not in bodies:
                continue
            lines = bodies[sid].replace('\r\n', '\n').splitlines()
            first, last = ref.get('start_line'), ref.get('end_line')
            if type(first) is not int or type(last) is not int or not (1 <= first <= last <= len(lines)):
                continue
            excerpt = '\n'.join(lines[first-1:last])
            quote = ref.get('quote', '')
            # A saved answer or generated report is never independent factual support.
            suitable = source_kind(bodies[sid], source['kind']) in ({'raw', 'status_card'} if claim['kind'] == 'KB_FACT'
                                         else {'input', 'raw', 'status_card', 'external'})
            supported |= bool(suitable and quote.strip() and quote in excerpt)
        reviewed = claim.get('semantic_reviewed') is True
        kind = claim['kind']
        if claim.get('conflicts_with'):
            if any(x not in by_id for x in claim['conflicts_with']):
                raise ValueError('missing conflicting claim')
            status = 'CONFLICTED'
        elif kind in ('KB_FACT', 'INPUT_OBSERVATION'):
            status = 'VERIFIED' if supported and reviewed else 'UNCONFIRMED'
        elif kind == 'GENERAL_KNOWLEDGE':
            status = 'GENERAL_KNOWLEDGE'  # never turns into an internal business fact
        elif kind == 'PROPOSAL':
            status = 'PROPOSED'
        else:
            status = 'INFERRED' if reviewed and premises and all(p in ('VERIFIED', 'INFERRED', 'GENERAL_KNOWLEDGE')
                                                                for p in premises) else 'UNCONFIRMED'
        visiting.remove(cid)
        statuses[cid] = status
        return status

    for cid in ids:
        evaluate(cid)
    coverage = bundle.get('coverage', {})
    families = coverage.get('families', [])
    coverage_attested = bool(coverage.get('scope_reviewed') is True and families and
                             all(f.get('reviewed') is True and f.get('scope') for f in families) and
                             not coverage.get('unread') and not coverage.get('failures'))
    gaps = [cid for cid, status in statuses.items() if status in ('UNCONFIRMED', 'CONFLICTED')]
    questions = {q['id'] for q in bundle.get('questions', [])}
    if len(questions) != len(bundle.get('questions', [])):
        raise ValueError('duplicate question ID')
    requirements = {q['id']: q.get('requires_verified', True) for q in bundle.get('questions', [])}
    addressed = set()
    for c in claims:
        linked = set(c.get('question_ids', []))
        if not linked <= questions:
            raise ValueError('unknown question reference')
        for qid in linked:
            if statuses[c['id']] == 'VERIFIED' or (statuses[c['id']] == 'INFERRED' and not requirements[qid]):
                addressed.add(qid)
    unanswered = sorted(questions-addressed)
    limited = any(s != 'AVAILABLE' for s in source_status.values())
    duplicate_claims = {}
    for claim in claims:
        semantic = {key: value for key, value in claim.items()
                    if key not in ('id', 'source_refs', 'question_ids', 'semantic_reviewed')}
        key = json.dumps(semantic, sort_keys=True, ensure_ascii=False)
        duplicate_claims.setdefault(key, []).append(claim['id'])
    return {'schema': 1, 'status': 'DRAFT_WITH_GAPS' if gaps or unanswered or limited or not coverage_attested
            else 'READY_FOR_REVIEW', 'claim_statuses': statuses, 'source_statuses': source_status,
            'gap_claims': gaps, 'unanswered_questions': unanswered,
            'coverage_attested_by_host': coverage_attested, 'global_completeness_proven': False,
            'duplicate_source_groups': [v for v in groups.values() if len(v) > 1],
            'duplicate_claim_groups': [v for v in duplicate_claims.values() if len(v) > 1],
            'semantic_judgement': 'host_review_not_independently_certified'}


def render(bundle, result):
    """Full private appendix; never truncate critical evidence for a presentation budget."""
    lines = ['---', 'source_kind: derived', 'work_schema: 1', '---', '',
             '# 工作材料草稿', '', bundle['request'], '', '状态：' + result['status'], '',
             '## 结论、分析与建议', '']
    for c in bundle['claims']:
        lines += [f"- [{c['id']}; {c['kind']}; {result['claim_statuses'][c['id']]}] {c['text']}"]
        if c.get('assumptions'):
            lines += ['  前提：' + '; '.join(c['assumptions'])]
    lines += ['', '## 缺口与覆盖范围', '', '未充分回答：' + ', '.join(result['unanswered_questions']),
              '待核实或冲突：' + ', '.join(result['gap_claims']),
              '覆盖为执行者声明，不构成全库完整性证明。', '', '<details>', '<summary>知识清单与逐项来源</summary>', '']
    for c in bundle['claims']:
        lines += ['### ' + c['id'], '', c['text'], '']
        for ref in c.get('source_refs', []):
            source = bundle['sources'][ref['source_id']]
            lines += [f"来源：{source.get('path', source.get('url', ref['source_id']))}；版本：{source['version']}；"
                      f"位置：{ref.get('start_line')}-{ref.get('end_line')}；来源状态：{result['source_statuses'][ref['source_id']]}",
                      '原文：' + ref.get('quote', ''), '']
        if c.get('premises'):
            lines += ['推理依据：' + ', '.join(c['premises']), '']
    lines += ['</details>', '']
    return '\n'.join(lines)


def private_output(path, text, root):
    target, root = Path(path).resolve(), Path(root).resolve()
    if target == root or root in target.parents:
        raise ValueError('work products must be outside the library')
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, temporary = tempfile.mkstemp(dir=target.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(text)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('command', choices=('plan', 'check', 'render'))
    ap.add_argument('root'); ap.add_argument('--input', required=True); ap.add_argument('--out', required=True)
    ap.add_argument('--kind', choices=('recall', 'timeline', 'deliverable'), default='recall')
    ap.add_argument('--month', type=int); ap.add_argument('--year', type=int)
    kbconf.add_log_args(ap); a = ap.parse_args(); kbconf.setup_logging(a.log_level)
    try:
        cfg = kbconf.load_library(a.root)
        raw = Path(a.input).read_text(encoding='utf-8')
        if a.command == 'plan':
            today = datetime.now(kbconf.tzinfo(cfg['timezone'])).date()
            value = plan(raw, a.kind, today, a.month, a.year)
            text = json.dumps(value, ensure_ascii=False, indent=2)
            summary = {'status': 'PLANNED', 'questions': len(value['questions'])}
        else:
            bundle = json.loads(raw)
            root = Path(a.root).resolve()

            def read(source):
                p = root / source['path']
                rel = p.relative_to(root)
                allowed_dirs = {cfg['names']['entities_dir'], cfg['names']['notes_dir']}
                if (root not in p.resolve().parents or p.is_symlink() or '..' in rel.parts or
                    any(part.startswith(('.', '_')) for part in rel.parts) or p.suffix != '.md' or
                    p.name in ('README.md', 'CLAUDE.md', 'AGENTS.md') or
                    (len(rel.parts) > 1 and rel.parts[0] not in allowed_dirs)):
                    raise OSError('scope denied')
                if p.name.startswith(cfg['names']['snapshot_prefix']) or (
                    cfg['names']['old_suffix'] and cfg['names']['old_suffix'] in p.stem and
                    re.search(r'\d{8}', p.stem.split(cfg['names']['old_suffix'])[-1])):
                    raise OSError('superseded scope requires explicit history reader')
                return p.read_text(encoding='utf-8')

            result = check(bundle, read)
            text = render(bundle, result) if a.command == 'render' else json.dumps(result, indent=2)
            # Match the existing library output sensitivity policy; never mutate originals.
            if a.command == 'render' and cfg.get('sensitivity', {}).get('enabled') and kbconf.scan_class_a(text):
                raise ValueError('render requires host redaction of sensitive output')
            summary = {'status': result['status'], 'claims': len(bundle['claims']),
                       'gaps': len(result['gap_claims']), 'unanswered': len(result['unanswered_questions'])}
        private_output(a.out, text, a.root)
        print(json.dumps(summary))
        return 0
    except (OSError, ValueError, KeyError, TypeError, kbconf.ConfigError):
        logging.getLogger('kbwork').error('work validation failed; review private inputs and source versions')
        return 3


if __name__ == '__main__':
    raise SystemExit(main())
