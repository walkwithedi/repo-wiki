"""Anonymous connector contract tests; never load knowledge repository content."""
import importlib.util
from pathlib import Path
import sys
import unittest

PATH = Path(__file__).resolve().parents[1] / 'skills/kb-query/scripts/retrieval.py'
SPEC = importlib.util.spec_from_file_location('retrieval', PATH)
m = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = m
SPEC.loader.exec_module(m)


class Connector:
    def __init__(self, files, hits=(), denied=(), complete=True):
        self.files, self.hits, self.denied, self.complete = files, hits, denied, complete
        self.reads = []

    def search(self, terms):
        return self.hits

    def tree(self):
        import hashlib
        return {p: {'sha': hashlib.sha256(t.encode()).hexdigest()} for p, t in self.files.items()}, self.complete

    def read(self, path):
        self.reads.append(path)
        if path in self.denied:
            raise OSError('unavailable')
        return self.files[path]

    def extract(self, text, forms, attribute):
        # Fixture rows: entity | field | exact value. No regex for personal data.
        return [v for row in text.splitlines() if len(parts := row.split(' | ')) == 3
                for name, field, v in [parts] if name in forms and field == attribute]

    def history(self, path):
        return [{'path': path, 'ref': 'synthetic-old', 'superseded': True}]


class RetrievalTests(unittest.TestCase):
    def query(self, c, **kw):
        return m.retrieve(c, scope='fixture', ref='synthetic', entity='测试用户A',
                          attribute=kw.pop('attribute', 'email'), kind=kw.pop('kind', 'person'),
                          coverage_complete=kw.pop('coverage_complete', True), **kw)

    def test_normal_and_empty_search_body_only(self):
        for hits in [('roster.md',), ()]:
            c = Connector({'roster.md': '测试用户A | email | user.a@example.com'}, hits)
            r = self.query(c)
            self.assertEqual(r.status, 'confirmed')
            self.assertEqual(r.evidence[0]['value'], 'user.a@example.com')
            self.assertEqual(r.calls, 3)

    def test_scattered_relations_and_incremental_cache(self):
        c = Connector({'organization.md': '测试用户A | team | 示例团队A',
                       'roster.md': '测试用户A | email | user.a@example.com',
                       'minutes.md': '测试用户A | project | 示例项目P'})
        s = m.Session()
        a = self.query(c, attribute='team', session=s, related=('示例团队A',))
        self.assertEqual(a.status, 'confirmed')
        c.reads.clear()
        b = self.query(c, session=s)
        self.assertEqual(b.status, 'confirmed')
        self.assertEqual(c.reads, [])
        self.assertEqual(b.calls, 2)
        c.files['roster.md'] = '测试用户A | email | user.b@example.com'
        self.assertEqual(self.query(c, session=s).evidence[0]['value'], 'user.b@example.com')
        self.assertEqual(c.reads, ['roster.md'])

    def test_duplicate_and_conflicting_values(self):
        c = Connector({'roster.md': '测试用户A | email | user.a@example.com',
                       'attendance.md': '测试用户A | email | user.a@example.com'})
        r = self.query(c)
        self.assertEqual(len(r.evidence), 2)
        self.assertFalse(r.conflicts)
        c.files['attendance.md'] = '测试用户A | email | user.b@example.com'
        self.assertTrue(self.query(c).conflicts)

    def test_absence_only_in_enumerated_scope(self):
        c = Connector({'roster.md': '测试用户B | phone | INVALID-TEST-PHONE'})
        self.assertEqual(self.query(c).status, 'absent-in-scope')
        c.complete = False
        self.assertEqual(self.query(c).status, 'incomplete')
        self.assertEqual(self.query(Connector({'unclassified.md': 'data'})).status, 'incomplete')

    def test_denied_and_budgets_do_not_prove_absence(self):
        c = Connector({'roster.md': 'data', 'attendance.md': 'data'}, denied=('roster.md',))
        self.assertEqual(self.query(c).status, 'limited')
        self.assertEqual(self.query(c, max_files=0).status, 'incomplete')
        self.assertEqual(self.query(Connector({'roster.md': 'data', 'attendance.md': 'data'}), max_chars=1).status, 'incomplete')

    def test_l1_l2_l3_l4_and_cost(self):
        c = Connector({'roster.md': '测试用户A | email | user.a@example.com',
                       **{f'unrelated-{i}.md': 'irrelevant ' * 1000 for i in range(100)}})
        for level in m.LIMITS:
            r = self.query(c, level=level)
            self.assertEqual(r.calls, 4 if level == 'L4' else 3)
            self.assertLess(r.characters, 100)
            self.assertEqual(bool(r.history), level == 'L4')
        self.assertTrue(all(p == 'roster.md' for p in c.reads))

    def test_dynamic_taxonomy_other_entity_and_alias(self):
        c = Connector({'inventory.md': '测试用户B | email | user.a@example.com'})
        self.assertEqual(self.query(c, kind='other', categories=('inventory',),
                                    aliases=('测试用户B',)).status, 'confirmed')

    def test_scope_and_ref_cache_isolation(self):
        c = Connector({'roster.md': '测试用户A | email | user.a@example.com'})
        s = m.Session()
        self.query(c, session=s)
        c.reads.clear()
        m.retrieve(c, scope='other', ref='other', entity='测试用户A', attribute='email', kind='person', session=s)
        self.assertEqual(c.reads, ['roster.md'])

    def test_search_and_tree_failure(self):
        c = Connector({})
        def fail(*args):
            raise OSError('unavailable')
        c.search = fail
        self.assertEqual(self.query(c).status, 'limited')
        c.tree = fail
        self.assertEqual(self.query(c).status, 'limited')


    def test_soft_budget_expands_and_conflicts_are_explicit(self):
        c = Connector({f'roster-{n}.md': f'测试用户A | email | value-{n}' for n in range(9)})
        r = self.query(c, level='L2')
        self.assertEqual(len(c.reads), 9)
        self.assertEqual(r.evidence_status, 'CONFLICTED')
        c.reads.clear()
        r = self.query(c, level='L2', max_files=2)
        self.assertEqual(len(c.reads), 2)
        self.assertEqual(r.coverage_status, 'INCOMPLETE_COVERAGE')


    def test_tree_failure_keeps_known_source_and_no_uncertified_absence(self):
        c = Connector({'roster.md': '测试用户A | email | synthetic-value'}, hits=('roster.md',))
        def fail():
            raise OSError('unavailable')
        c.tree = fail
        r = self.query(c)
        self.assertEqual(r.evidence[0]['value'], 'synthetic-value')
        self.assertEqual(r.coverage_status, 'BACKEND_LIMITED')
        self.assertEqual(self.query(Connector({'roster.md': 'data'}), coverage_complete=False).status, 'incomplete')


    def test_transient_retry_is_bounded_and_denial_not_retried(self):
        c = Connector({'roster.md': '测试用户A | email | synthetic-value'})
        attempts = []
        original = c.search
        def transient(forms):
            attempts.append(1)
            if len(attempts) == 1:
                raise m.TransientError('retryable')
            return original(forms)
        c.search = transient
        self.assertEqual(self.query(c).evidence_status, 'VERIFIED')
        self.assertEqual(len(attempts), 2)
        attempts.clear()
        def denied(forms):
            attempts.append(1); raise OSError('denied')
        c.search = denied
        self.query(c)
        self.assertEqual(len(attempts), 1)
