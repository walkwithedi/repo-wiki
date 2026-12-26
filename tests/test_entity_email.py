"""Identities come from mail sources; non-mail sources add only user-confirmed facts. Synthetic fixtures only."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

BASE = Path(__file__).resolve().parents[1]
SCRIPTS = BASE / 'skills/kb-ingest/scripts'
sys.path.insert(0, str(SCRIPTS))

import kbwork  # noqa: E402
import kbentity as s  # noqa: E402
import entity_email  # noqa: E402
import entity_intake  # noqa: E402

MAIL = ('---\noriginal_file: "mail.eml"\n---\n\n| 字段 | 内容 |\n| --- | --- |\n'
        '| 发件人 | 张三 <zhangsan@example.com> |\n'
        '| 收件人 | 李四 <lisi@example.com>, 示例团队 <team@example.com>, 王五 <zhaoliu@example.com> |\n\n'
        '正文。\n【业务联系人】：赵六\n')
NOTE = '---\noriginal_file: "minutes.docx"\n---\n\n参会：张三、李四\n'


class EmailSourceTests(unittest.TestCase):
    def test_detection(self):
        self.assertTrue(kbwork.is_email_source(MAIL))
        self.assertTrue(kbwork.is_email_source('| From | Sample Sender |\nbody'))
        self.assertFalse(kbwork.is_email_source(NOTE))
        self.assertFalse(kbwork.is_email_source('plain notes mentioning mail.eml in text'))

    def test_extract_pairs_filters_mailboxes_and_surname_mismatch(self):
        candidates, facts = entity_email.extract(MAIL)
        named = {c['name']: c for c in candidates}
        self.assertEqual(named['张三']['verified_identifiers'], {'email': 'zhangsan@example.com'})
        self.assertIn('李四', named)
        self.assertNotIn('示例团队', named)          # shared mailbox
        self.assertNotIn('王五', named)              # address does not match the surname
        self.assertNotIn('verified_identifiers', named['赵六'])  # labelled contact, name only
        self.assertTrue(any(f['predicate'] == '文中角色' for f in facts))

    def test_misaligned_header_is_detected(self):
        seen = {'lisi@example.com': {'李四': 3}, 'zhangsan@example.com': {'张三': 3}}
        from collections import Counter
        seen = {k: Counter(v) for k, v in seen.items()}
        shifted = '| 收件人 | 张三 <lisi@example.com>, 李四 <zhangsan@example.com> |\n'
        for address, name in (('lisi@example.com', '张三'), ('zhangsan@example.com', '李四')):
            seen[address][name] += 1
        self.assertTrue(entity_email.misaligned(shifted, seen))
        self.assertFalse(entity_email.misaligned(MAIL, seen))

    def test_shared_mailbox_labels_do_not_mark_a_source_shifted(self):
        from collections import Counter
        seen = {'office@example.com': Counter({'示例公邮': 9, '综合办': 3}),
                'unit@example.com': Counter({'示例部门': 5, '示例单位': 4}),
                'chenyi@example.com': Counter({'陈一': 6})}
        text = ('| 收件人 | 综合办 <office@example.com>, 示例单位 <unit@example.com>, '
                '陈一 <chenyi@example.com> |\n')
        self.assertFalse(entity_email.misaligned(text, seen))
        named = {c['name'] for c in entity_email.extract(text, seen)[0]}
        self.assertIn('陈一', named)

    def test_shifted_names_with_unlisted_surnames_count_against_a_known_pairing(self):
        from collections import Counter
        seen = {'chenyi@example.com': Counter({'陈一': 8, '陈二': 2}),
                'wuer@example.com': Counter({'吴二': 7, '甲三': 2})}
        text = '| 收件人 | 陈二 <chenyi@example.com>, 甲三 <wuer@example.com> |\n'
        self.assertTrue(entity_email.misaligned(text, seen))

    def test_single_contradicting_pair_is_left_out(self):
        from collections import Counter
        seen = {'chenyi@example.com': Counter({'陈一': 8}),
                'lisi@example.com': Counter({'李四': 4})}
        text = '| 收件人 | 陈壹 <chenyi@example.com>, 李四 <lisi@example.com> |\n'
        self.assertFalse(entity_email.misaligned(text, seen))
        named = {c['name'] for c in entity_email.extract(text, seen)[0]}
        self.assertEqual(named, {'李四'})

    def test_a_less_frequent_personal_name_does_not_stand_in_for_a_shared_label(self):
        from collections import Counter
        seen = {'li-office@example.com': Counter({'示例公邮': 9, '李四': 2}),
                'zhang-office@example.com': Counter({'示例公邮': 7, '张三': 2}),
                'chenyi@example.com': Counter({'陈一': 6})}
        text = ('| 收件人 | 示例公邮 <li-office@example.com>, 示例公邮 <zhang-office@example.com>, '
                '陈一 <chenyi@example.com> |\n')
        self.assertIsNone(entity_email.expected_name('li-office@example.com', seen))
        self.assertFalse(entity_email.misaligned(text, seen))
        named = {c['name'] for c in entity_email.extract(text, seen)[0]}
        self.assertEqual(named, {'陈一'})

    def test_tied_names_give_no_expected_name(self):
        from collections import Counter
        seen = {'chenyi@example.com': Counter({'陈一': 3, '陈壹': 3}),
                'lisi@example.com': Counter({'李四': 2, '李思': 2})}
        self.assertIsNone(entity_email.expected_name('chenyi@example.com', seen))
        text = '| 收件人 | 陈壹 <chenyi@example.com>, 李思 <lisi@example.com> |\n'
        self.assertFalse(entity_email.misaligned(text, seen))

    def test_only_the_disagreeing_name_of_an_address_is_left_out(self):
        from collections import Counter
        seen = {'chenyi@example.com': Counter({'陈一': 8})}
        for text in ('| 收件人 | 陈一 <chenyi@example.com>, 陈壹 <chenyi@example.com> |\n',
                     '| 收件人 | 陈壹 <chenyi@example.com>, 陈一 <chenyi@example.com> |\n'):
            with self.subTest(text=text):
                self.assertFalse(entity_email.misaligned(text, seen))
                named = {c['name'] for c in entity_email.extract(text, seen)[0]}
                self.assertEqual(named, {'陈一'})


class EmailOnlyWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'library'; self.root.mkdir()
        (self.root / '_kb.json').write_text('{"schema":1}')
        self.out = Path(self.tmp.name) / 'work/out'; self.out.mkdir(parents=True)
        (self.out / '02_Mail.md').write_text(MAIL)
        (self.out / '02_Notes.md').write_text(NOTE)

    def deliver(self):
        state = entity_intake.prepare_output(self.root, self.out)
        for name in ('02_Mail.md', '02_Notes.md'):
            (self.root / name).write_text((self.out / name).read_text())
        plan, _ = s.prepare(self.root, state, Path(self.tmp.name) / 'plan')
        s.execute(plan)
        return state

    def test_intake_registers_tasks_for_mail_only(self):
        state = self.deliver()
        tasks = [t for t in state['pending'].values() if t.get('body_review_required')]
        self.assertEqual(len(tasks), 1)
        self.assertEqual(len(state['sources']), 2)
        result = s.pending_sources(self.root)
        self.assertEqual([r['path'] for r in result['selected']], ['02_Mail.md'])

    def test_pending_counts_and_retire_drops_only_non_mail_tasks(self):
        self.deliver()
        state = s.load(self.root)
        notes = state['sources'][next(k for k, v in state['sources'].items() if v['path'] == '02_Notes.md')]
        state['pending']['legacy-notes'] = {'reason': 'legacy-source-awaits-semantic-integration', 'path': '02_Notes.md',
                                            'version': notes['version'], 'body_review_required': True}
        state['pending']['mention'] = {'reason': 'needs-review', 'path': '02_Notes.md', 'version': notes['version']}
        plan, _ = s.prepare(self.root, state, Path(self.tmp.name) / 'plan2'); s.execute(plan)
        self.assertEqual(s.pending_sources(self.root)['non_email_groups'], 1)
        retired, dropped = s.retire_non_email(self.root, s.load(self.root))
        self.assertEqual(dropped, {'tasks': 1, 'mentions': 0})
        self.assertIn('mention', retired['pending'])
        self.assertTrue(any(t.get('body_review_required') for t in retired['pending'].values()))

    def with_mentions(self):
        """A delivered library whose store also holds mentions noted by the migration: of a mail, of another
        file and of a file that is gone, beside a task of that other file."""
        self.deliver()
        state = s.load(self.root)
        for key, path in (('mail', '02_Mail.md'), ('notes', '02_Notes.md'), ('gone', '02_Gone.md')):
            state['pending'][key] = {'reason': 'mention-needs-identity-evidence', 'key': key, 'name': '张三',
                                     'field': 'people', 'path': path, 'version': 'v1', 'known_page': False}
        state['pending']['task'] = {'reason': 'legacy-source-awaits-semantic-integration', 'path': '02_Notes.md',
                                    'version': 'v1', 'body_review_required': True}
        plan, _ = s.prepare(self.root, state, Path(self.tmp.name) / 'plan2')
        s.execute(plan)
        return state

    def test_retire_drops_bare_mentions_of_files_that_are_no_mail(self):
        before = self.with_mentions()
        after, dropped = s.retire_non_email(self.root, s.load(self.root))
        self.assertEqual(dropped, {'tasks': 1, 'mentions': 2})
        self.assertEqual(set(before['pending']) - set(after['pending']), {'notes', 'gone', 'task'})
        self.assertEqual({k: v for k, v in after.items() if k != 'pending'},
                         {k: v for k, v in before.items() if k != 'pending'})

    def test_retire_can_be_limited_to_one_kind(self):
        before = self.with_mentions()
        work = Path(self.tmp.name) / 'retire'
        p = subprocess.run([sys.executable, str(SCRIPTS / 'kbentity.py'), 'retire-non-email', str(self.root),
                            '--kind', 'mentions', '--work', str(work)], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout.splitlines()[0]), {'retired': {'tasks': 0, 'mentions': 2}})
        self.assertEqual(set(s.load(self.root)['pending']), set(before['pending']))  # a plan until it is applied
        s.execute(work / 'entity-plan.json')
        self.assertEqual(set(before['pending']) - set(s.load(self.root)['pending']), {'notes', 'gone'})

    def extract(self, *args):
        """Run entity_email.py for the delivery; returns its summary."""
        p = subprocess.run([sys.executable, str(SCRIPTS / 'entity_email.py'), str(self.root), *map(str, args),
                            '--out', str(self.out.parent / 'entity-extractions.json')], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def open_tasks(self, state):
        """The versions of the mails that still wait for person extraction."""
        return {t['version'] for t in state['pending'].values() if t.get('body_review_required')}

    def test_mails_of_a_delivery_are_extracted_as_they_are_delivered(self):
        self.deliver()
        # a consolidation round adds the conclusions, so the library still holds an older version of the mail
        (self.out / '02_Mail.md').write_text(MAIL.replace('正文。', '关键结论：示例。\n\n正文。'))
        (self.out / '02_Second.md').write_text(MAIL.replace('张三 <zhangsan@', '王六 <wangliu@'))
        self.assertEqual(self.extract('--delivery', self.out)['sources'], 2)
        report = {}
        state = entity_intake.prepare_output(self.root, self.out, report)
        self.assertEqual(report, {'batches': 2, 'refused': 0})
        delivered = {s.sha((self.out / n).read_bytes()) for n in ('02_Mail.md', '02_Second.md')}
        self.assertFalse(self.open_tasks(state) & delivered)
        emails = {e['identifiers'].get('email') for e in state['entities'].values()}
        self.assertLessEqual({'zhangsan@example.com', 'wangliu@example.com'}, emails)

    def test_waiting_mails_go_with_a_delivery_that_does_not_hold_them(self):
        (self.out / '02_Waiting.md').write_text(MAIL.replace('张三 <zhangsan@', '王六 <wangliu@'))
        self.deliver()
        (self.root / '02_Waiting.md').write_text((self.out / '02_Waiting.md').read_text())
        (self.out / '02_Waiting.md').unlink()
        (self.out / '02_Mail.md').write_text(MAIL + '补充。\n')
        pending = Path(self.tmp.name) / 'pending.json'
        subprocess.run([sys.executable, str(SCRIPTS / 'kbentity.py'), 'pending', str(self.root), '--out', str(pending)],
                       check=True, capture_output=True)
        self.assertEqual(self.extract('--delivery', self.out, '--pending', pending)['sources'], 2)
        report = {}
        state = entity_intake.prepare_output(self.root, self.out, report)
        self.assertEqual(report, {'batches': 2, 'refused': 0})
        self.assertIn('wangliu@example.com', {e['identifiers'].get('email') for e in state['entities'].values()})

    def test_cli_integrate_refuses_non_mail_and_clears_completed_mail_task(self):
        self.deliver()
        work = Path(self.tmp.name) / 'cli'
        pending = Path(self.tmp.name) / 'pending.json'
        run = lambda *a: subprocess.run([sys.executable, str(SCRIPTS / 'kbentity.py'), *a], capture_output=True, text=True)
        self.assertEqual(run('pending', str(self.root), '--out', str(pending)).returncode, 0)
        extraction = Path(self.tmp.name) / 'extractions.json'
        done = subprocess.run([sys.executable, str(SCRIPTS / 'entity_email.py'), str(self.root), '--pending', str(pending),
                               '--out', str(extraction)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        batches = json.loads(extraction.read_text())
        self.assertEqual([b['path'] for b in batches], ['02_Mail.md'])
        self.assertEqual(run('integrate', str(self.root), '--batch', str(extraction), '--work', str(work)).returncode, 0)
        self.assertEqual(run('apply', str(work / 'entity-plan.json')).returncode, 0)
        state = s.load(self.root)
        self.assertFalse(any(t.get('body_review_required') for t in state['pending'].values()))
        self.assertTrue(any(e['identifiers'].get('email') == 'zhangsan@example.com' for e in state['entities'].values()))
        notes = s.sha((self.root / '02_Notes.md').read_bytes())
        bad = Path(self.tmp.name) / 'bad.json'
        bad.write_text(json.dumps([{'source_id': 'x', 'version': notes, 'path': '02_Notes.md',
                                    'candidates': [{'key': 'k', 'name': '张三', 'type': 'person'}]}]))
        self.assertEqual(run('integrate', str(self.root), '--batch', str(bad), '--work', str(work / 'b')).returncode, 3)
        eid = next(k for k, e in state['entities'].items() if e['identifiers'].get('email') == 'zhangsan@example.com')
        fact = {'entity_id': eid, 'predicate': '职务', 'value': '示例岗位', 'locator': 'line:5'}
        unconfirmed = Path(self.tmp.name) / 'unconfirmed.json'
        unconfirmed.write_text(json.dumps([{'source_id': 'x', 'version': notes, 'path': '02_Notes.md', 'facts': [fact]}]))
        self.assertEqual(run('integrate', str(self.root), '--batch', str(unconfirmed), '--work', str(work / 'c')).returncode, 3)
        unknown = Path(self.tmp.name) / 'unknown.json'
        unknown.write_text(json.dumps([{'source_id': 'x', 'version': notes, 'path': '02_Notes.md', 'user_confirmed': True,
                                        'facts': [dict(fact, entity_id='entity-missing')]}]))
        self.assertEqual(run('integrate', str(self.root), '--batch', str(unknown), '--work', str(work / 'd')).returncode, 3)
        good = Path(self.tmp.name) / 'good.json'
        good.write_text(json.dumps([{'source_id': 'x', 'version': notes, 'path': '02_Notes.md', 'user_confirmed': True,
                                     'facts': [fact]}]))
        done = run('integrate', str(self.root), '--batch', str(good), '--work', str(work / 'e'))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(run('apply', str(work / 'e' / 'entity-plan.json')).returncode, 0)
        self.assertTrue(any(f['entity_id'] == eid and f['value'] == '示例岗位' for f in s.load(self.root)['facts'].values()))


if __name__ == '__main__':
    unittest.main()
