"""Anonymous temporal reducer contract tests; no production extraction claims."""
from copy import deepcopy
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'shared/scripts'))
import kbmodel as m


def source(sid='source-a', version='v1', **updates):
    return dict(source_id=sid, version=version, path='sample.md', observed_at='2026-11-14',
                candidates=[dict(key='p1', name='示例人物', verified_identifiers={'staff': 'synthetic-1'})],
                facts=[dict(candidate='p1', predicate='role', value='role-a', locator='section-a',
                            valid_from='2026-01-01', valid_to=None, single_valued=True)], **updates)


class ModelTests(unittest.TestCase):
    def test_first_identity_and_idempotent_retry(self):
        a = m.integrate(m.new_state(), source())
        b = m.integrate(a, source())
        self.assertEqual(a, b)
        retry = source()
        retry['observed_at'] = '2026-11-15'
        b = m.integrate(a, retry)
        self.assertEqual(len(next(iter(b['facts'].values()))['supports']), 1)
        self.assertEqual(len(a['entities']), 1)
        self.assertEqual(len(a['facts']), 1)
        eid = next(iter(a['entities']))
        self.assertNotIn('示例', eid)
        self.assertIn(eid, m.profile(a, eid))

    def test_homonym_and_unknown_do_not_merge(self):
        a = m.integrate(m.new_state(), source())
        batch = source('source-b')
        batch['candidates'][0]['verified_identifiers'] = {'staff': 'synthetic-2'}
        batch['candidates'][0]['decision'] = 'create'
        batch['candidates'][0]['identity_evidence'] = 'explicit distinct identity in synthetic source'
        b = m.integrate(a, batch)
        self.assertEqual(len(b['entities']), 2)
        batch = source('source-c')
        batch['candidates'][0].pop('verified_identifiers')
        c = m.integrate(b, batch)
        self.assertEqual(len(c['entities']), 2)
        self.assertEqual(len(c['pending']), 1)

    def test_multi_source_withdrawal_preserves_other_support(self):
        a = m.integrate(m.integrate(m.new_state(), source()), source('source-b'))
        self.assertEqual(len(a['facts']), 1)
        a = m.integrate(a, dict(source_id='source-a', version='v1', deleted=True))
        self.assertEqual(next(iter(a['facts'].values()))['verification_status'], 'VERIFIED')
        a = m.integrate(a, dict(source_id='source-b', version='v2', deleted=True))
        self.assertEqual(next(iter(a['facts'].values()))['verification_status'], 'UNCONFIRMED')

    def test_change_retains_history_and_conflicts(self):
        a = m.integrate(m.new_state(), source())
        batch = source('source-b')
        batch['facts'][0]['value'] = 'role-b'
        b = m.integrate(a, batch)
        self.assertEqual({r['verification_status'] for r in b['facts'].values()}, {'CONFLICTED'})
        eid = next(iter(b['entities']))
        self.assertEqual(len(m.at(b, eid, '2026-06-01')), 2)
        self.assertEqual(len(a['facts']), 1)
        b = m.integrate(b, dict(source_id='source-b', version='v2', deleted=True))
        self.assertEqual(sum(r['verification_status'] == 'VERIFIED' for r in b['facts'].values()), 1)

    def test_unknown_time_never_becomes_current(self):
        batch = source()
        batch['facts'][0]['valid_from'] = None
        a = m.integrate(m.new_state(), batch)
        eid = next(iter(a['entities']))
        self.assertEqual(m.at(a, eid, '2026-06-01'), [])
        self.assertIsNone(next(iter(a['facts'].values()))['valid_from'])

    def test_failed_association_keeps_original(self):
        a = m.integrate(m.new_state(), source())
        before = deepcopy(a)
        batch = source('source-b')
        batch['candidates'][0]['decision'] = next(iter(a['entities']))
        with self.assertRaises(ValueError):
            m.integrate(a, batch)
        self.assertEqual(a, before)
