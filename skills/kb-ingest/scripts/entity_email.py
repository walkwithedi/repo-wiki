#!/usr/bin/env python3
"""Person extraction batches for mail sources: name and address pairs checked against the source text.

Writes an extraction list for package.py (WORK/entity-extractions.json) or `kbentity.py integrate`,
one batch for each mail of
- the coming delivery (--delivery OUT), read there: a mail whose conclusions this round added is no
  longer the file the library holds, and is extracted in the version that is delivered;
- the private file written by `kbentity.py pending ROOT --out FILE` (--pending FILE), read in the library.

Rules:
- Only mail sources (kbwork.is_email_source) are processed; anything else is skipped.
- A person is a "name <address>" pair on one line; the address is the verified identifier.
- Shared mailboxes (teams, departments, places, companies) are not persons.
- When a common surname is known, the address must start with its romanisation.
- Sources whose header pairs disagree with the pairing found in the rest of the library
  (a name followed by the next person's address) are skipped and keep their task. Only
  person-like pairings count as evidence: the name most often seen for the address (at least
  twice, and more often than any other name) must carry a known surname that matches the
  address, so shared mailboxes with several labels never mark a source as shifted. A single
  disagreeing pair in an accepted source is left out of its candidates; a pair of the same
  address with the library's name still counts.
- Labelled contacts and signature lines without an address become name-only candidates,
  which stay pending for review.
Logs carry counts only, never names, addresses or excerpts.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import re
import sys

import kbconf
import kbwork

log = logging.getLogger('entity_email')

H = '\u4e00-\u9fa5'
PAIR = re.compile(r'"?\s*([' + H + r']{2,4}|[A-Z][a-z]+(?: [A-Z][a-z]+){1,2})\s*"?\s*<\s*([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\s*>')
NOT_PERSON = re.compile(r'公司|集团|一体化|团队|事业群|中心|部$|部门|公邮|邮箱|办公室|小组|项目|管理|一级|统筹|架构|运维|收发|研发|测试|质控|'
                        r'分行|支行|总行|系统|银行|主题|日期|附件|原始|'
                        r'北京|天津|上海|重庆|河北|山西|辽宁|吉林|黑龙江|江苏|浙江|安徽|福建|江西|山东|河南|湖北|湖南|广东|'
                        r'海南|四川|贵州|云南|陕西|甘肃|青海|内蒙古|广西|西藏|宁夏|新疆|香港|澳门|广州|深圳|成都|武汉|'
                        r'厦门|苏州|宁波|青岛|大连|杭州|南京|西安|长沙|郑州|'
                        r'Team|Group|Office|Department|Support|Admin|Mailbox|No Reply', re.I)
ROLE = re.compile(r'【?(业务联系人|主牵联系人|技术联系人|联系人|Contact)】?[：:]\s*([' + H + r']{2,3})(?![' + H + r'])')
SIGNATURE = re.compile(r'^[>\s*]*([' + H + r']{2,3})\s+(\S*?(?:团队|部门|处|中心))\s*$')
# Romanised initials of common surnames; names with other surnames skip this check.
SURNAMES = {
    '王': 'wang', '李': 'li', '张': 'zhang', '刘': 'liu', '陈': 'chen', '杨': 'yang', '黄': 'huang', '赵': 'zhao',
    '吴': 'wu', '周': 'zhou', '徐': 'xu', '孙': 'sun', '马': 'ma', '朱': 'zhu', '胡': 'hu', '郭': 'guo', '何': 'he',
    '林': 'lin', '高': 'gao', '罗': 'luo', '郑': 'zheng', '梁': 'liang', '谢': 'xie', '宋': 'song', '唐': 'tang',
    '许': 'xu', '韩': 'han', '冯': 'feng', '邓': 'deng', '曹': 'cao', '彭': 'peng', '曾': 'zeng', '肖': 'xiao',
    '田': 'tian', '董': 'dong', '袁': 'yuan', '潘': 'pan', '于': 'yu', '蒋': 'jiang', '蔡': 'cai', '余': 'yu',
    '杜': 'du', '叶': 'ye', '程': 'cheng', '苏': 'su', '魏': 'wei', '吕': 'lv', '丁': 'ding', '沈': 'shen',
    '姚': 'yao', '卢': 'lu', '姜': 'jiang', '钟': 'zhong', '陆': 'lu', '范': 'fan', '金': 'jin', '廖': 'liao',
    '夏': 'xia', '付': 'fu', '方': 'fang', '白': 'bai', '邹': 'zou', '孟': 'meng', '熊': 'xiong', '邱': 'qiu',
    '江': 'jiang', '雷': 'lei', '龙': 'long', '顾': 'gu', '毛': 'mao', '钱': 'qian', '庄': 'zhuang', '赖': 'lai',
    '洪': 'hong', '池': 'chi', '颜': 'yan', '章': 'zhang', '解': 'xie'}


def pairs(text):
    for number, line in enumerate(text.splitlines(), 1):
        for name, address in PAIR.findall(line):
            yield number, name.strip(), address.lower()


def plausible(name, address):
    if NOT_PERSON.search(name):
        return False
    initial = SURNAMES.get(name[0])
    return not initial or address.split('@')[0].startswith(initial)


def library_pairing(root):
    """Name counts per address over every mail source in the library root."""
    seen = defaultdict(Counter)
    for p in sorted(Path(root).glob('*.md')):
        text = p.read_text(encoding='utf-8', errors='replace')
        if not kbwork.is_email_source(text):
            continue
        for _, name, address in pairs(text):
            seen[address][name] += 1
    return seen


def person_like(name, address):
    """A personal name whose known surname matches the address; shared mailboxes never are."""
    if NOT_PERSON.search(name):
        return False
    initial = SURNAMES.get(name[0])
    return bool(initial) and address.split('@')[0].startswith(initial)


def expected_name(address, seen):
    """The name most often seen for an address, when it is seen at least twice, no other name is
    seen as often and it is person-like; None otherwise. A less frequent name never stands in for
    a most frequent one that is not person-like (a shared mailbox label)."""
    top = (seen.get(address) or Counter()).most_common(2)
    if not top or top[0][1] < 2 or (len(top) > 1 and top[1][1] == top[0][1]):
        return None
    name = top[0][0]
    return name if person_like(name, address) else None


def contradictions(text, seen):
    """Pairs whose name differs from the person-like name the library holds for that address."""
    found = []
    for number, name, address in pairs(text):
        expected = expected_name(address, seen)
        if expected and expected != name:
            found.append((number, name, address))
    return found


def misaligned(text, seen, threshold=2):
    """At least `threshold` pairs contradict a person-like pairing seen elsewhere in the library."""
    return len(contradictions(text, seen)) >= threshold


def extract(text, seen=None):
    candidates, facts = {}, []
    rejected = set(contradictions(text, seen)) if seen else set()   # (line, name, address)

    def by_name(name):
        keys = [k for k, c in candidates.items() if c['name'] == name]
        key = keys[0] if len(keys) == 1 else 'name:' + name
        candidates.setdefault(key, {'key': key, 'name': name, 'type': 'person'})
        return key

    for number, name, address in pairs(text):
        key = 'email:' + address
        if key in candidates or not plausible(name, address) or (number, name, address) in rejected:
            continue
        candidates[key] = {'key': key, 'name': name, 'type': 'person',
                           'verified_identifiers': {'email': address}, 'identity_evidence': f'line:{number}'}
    for number, line in enumerate(text.splitlines(), 1):
        for role, name in ROLE.findall(line):
            if not NOT_PERSON.search(name):
                facts.append({'candidate': by_name(name), 'predicate': '文中角色', 'value': role,
                              'valid_from': None, 'valid_to': None, 'locator': f'line:{number}'})
        match = SIGNATURE.match(line)
        if match and not NOT_PERSON.search(match.group(1)):
            facts.append({'candidate': by_name(match.group(1)), 'predicate': '所属机构', 'value': match.group(2),
                          'valid_from': None, 'valid_to': None, 'locator': f'line:{number}'})
    return list(candidates.values()), facts


def delivered_mails(folder):
    """Source groups, as kbentity.py pending selects them, of the mails in a delivery folder."""
    files = [p for p in sorted(Path(folder).glob('*.md')) if not p.name.startswith('_')]
    return [{'path': p.name, 'source_id': p.name, 'version': hashlib.sha256(p.read_bytes()).hexdigest()}
            for p in files if kbwork.is_email_source(p.read_text(encoding='utf-8'))]


def build(root, selected, now, delivery=None):
    seen = library_pairing(root)
    batches, skipped = [], Counter()
    delivered = delivered_mails(delivery) if delivery else []
    here = {group['path'] for group in delivered}
    for group in delivered + [g for g in selected if g['path'] not in here]:
        p = Path(delivery if group['path'] in here else root) / group['path']
        if not p.is_file():
            skipped['missing'] += 1
            continue
        data = p.read_bytes()
        if hashlib.sha256(data).hexdigest() != group['version']:
            skipped['changed'] += 1
            continue
        text = data.decode('utf-8')
        if not kbwork.is_email_source(text):
            skipped['not-email'] += 1
            continue
        if misaligned(text, seen):
            skipped['misaligned-header'] += 1
            continue
        dropped = len(contradictions(text, seen))
        if dropped:
            skipped['contradicting-pair'] += dropped
            log.debug('source %s: %d pair(s) left out against the library pairing', group['source_id'], dropped)
        candidates, facts = extract(text, seen)
        date = re.search(r'(?m)^(?:文档日期|document_date|date):\s*"?([0-9T:\- ]+)', text)
        batches.append({'source_id': group['source_id'], 'version': group['version'], 'path': group['path'],
                        'document_at': date.group(1).strip() if date else None, 'ingested_at': now,
                        'observed_at': now, 'candidates': candidates, 'facts': facts, 'relations': [],
                        'card_assertions': [], 'semantic_complete': True})
    return batches, skipped


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    kbconf.add_log_args(ap)
    ap.add_argument('root', help='library root')
    ap.add_argument('--delivery', help='out folder of the coming delivery: every mail in it is extracted')
    ap.add_argument('--pending', help='private file from kbentity.py pending --out: the waiting mails in it are too')
    ap.add_argument('--out', required=True, help='extraction list, outside the library')
    a = ap.parse_args()
    if not a.delivery and not a.pending:
        ap.error('name the mails with --delivery, --pending or both')
    kbconf.setup_logging(a.log_level)
    root, out = Path(a.root).resolve(), Path(a.out).resolve()
    if out == root or root in out.parents:
        log.error('extraction output must be outside the library')
        return 3
    try:
        selected = json.loads(Path(a.pending).read_text(encoding='utf-8'))['navigation']['selected'] if a.pending else []
    except (OSError, ValueError, KeyError):
        log.error('pending file unreadable; run kbentity.py pending ROOT --out FILE first')
        return 3
    now = datetime.now(timezone.utc).isoformat(timespec='seconds')
    batches, skipped = build(root, selected, now, a.delivery)
    out.write_text(json.dumps(batches, ensure_ascii=False, indent=1), encoding='utf-8')
    with_address = sum(1 for b in batches for c in b['candidates'] if 'verified_identifiers' in c)
    summary = {'sources': len(batches), 'candidates': sum(len(b['candidates']) for b in batches),
               'with_address': with_address, 'facts': sum(len(b['facts']) for b in batches), 'skipped': dict(skipped)}
    log.info('extraction prepared: %s', summary)
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
