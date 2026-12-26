"""Anonymous persistence, temporal relations, transactions and integration regressions."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / 'shared/scripts'))
sys.path.insert(0, str(BASE / 'skills/kb-ingest/scripts'))
import kbentity as s
import kbmodel as m
import entity_intake
import entity_migrate



# Person extraction covers mail sources only, so fixtures carry a sender row.
MAIL_SOURCE = '| From | Sample Sender |\n\nsynthetic source'

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'library'; self.root.mkdir()
        self.work = Path(self.tmp.name) / 'work'
        (self.root / '_kb.json').write_text('{"schema":1}')
        (self.root / 'sample.md').write_text(MAIL_SOURCE)

    def batch(self):
        return {'source_id': 'source-a', 'version': s.sha((self.root / 'sample.md').read_bytes()), 'path': 'sample.md',
                'candidates': [{'key': 'a', 'name': '示例人物甲', 'decision': 'create', 'identity_evidence': 'section:a'},
                               {'key': 'b', 'name': '示例组织', 'type': 'organization', 'decision': 'create', 'identity_evidence': 'section:b'}],
                'facts': [{'candidate': 'a', 'predicate': 'role', 'value': '示例职责', 'locator': 'section:a',
                           'valid_from': '2026-01-01', 'valid_to': '2026-06-01'}],
                'relations': [{'candidate': 'a', 'predicate': 'member_of', 'object_candidate': 'b', 'locator': 'section:a',
                               'valid_from': '2026-01-01', 'valid_to': '2026-06-01'}]}

    def state(self):
        return m.integrate(m.new_state(), self.batch())

    def test_plan_interrupt_resume_and_guarded_rollback(self):
        state = self.state()
        path, count = s.prepare(self.root, state, self.work)
        self.assertFalse((self.root / 'Entities').exists())
        with self.assertRaises(InterruptedError):
            s.execute(path, fail_after=2)
        s.execute(path)
        self.assertEqual(s.load(self.root), state)
        self.assertEqual(s.check(self.root)['view_mismatches'], 0)
        eid = next(e for e, x in state['entities'].items() if x['type'] == 'person')
        q = s.query(self.root, eid, '2026-05-01')
        self.assertEqual(len(q['matches'][0]['facts']), 1)
        self.assertEqual(len(q['matches'][0]['relations']), 1)
        self.assertEqual(s.query(self.root, eid, '2026-07-01')['matches'][0]['facts'], [])
        s.execute(path, rollback=True)
        self.assertFalse((self.root / 'Entities/records/state.json').exists())
        s.execute(path)
        (self.root / 'Entities' / (eid + '.md')).write_text('concurrent edit')
        with self.assertRaises(ValueError):
            s.execute(path, rollback=True)
        self.assertEqual((self.root / 'Entities' / (eid + '.md')).read_text(), 'concurrent edit')

    def test_source_change_preflight_and_support_withdrawal(self):
        state = self.state(); rel = 'sample.md'
        path, _ = s.prepare(self.root, state, self.work, {rel: s.sha((self.root / rel).read_bytes())})
        (self.root / rel).write_text('corrected source')
        with self.assertRaises(ValueError):
            s.execute(path)
        self.assertFalse((self.root / 'Entities').exists())
        state = s.reconcile(self.root, state)
        self.assertEqual(next(iter(state['facts'].values()))['verification_status'], 'UNCONFIRMED')

    def test_merge_aliases_and_relation_deduplication(self):
        a = self.state(); batch = self.batch(); batch['source_id'] = 'source-b'
        batch['candidates'][0]['name'] = '示例别名'
        b = m.integrate(a, batch)
        ids = [e for e, row in b['entities'].items() if row['type'] == 'person']
        merged = m.merge(b, ids[0], ids[1], {'source_id': 'source-b', 'locator': 'section:a'})
        self.assertEqual(m.canonical(merged, ids[0]), ids[1])
        self.assertEqual(len(merged['facts']), 1)
        self.assertIn('示例人物甲', merged['entities'][ids[1]]['aliases'])
        self.assertTrue(m.validate(merged))

    def test_automatic_intake_keeps_unresolved_and_retries_idempotently(self):
        out = self.work / 'out'; out.mkdir(parents=True)
        (out / '02_Sample_Minutes_A.md').write_text('---\noriginal_file: "mail.eml"\npeople: ["[[示例人物甲]]"]\n---\n\n原始正文保留。')
        before = (out / '02_Sample_Minutes_A.md').read_bytes()
        a = entity_intake.prepare_output(self.root, out)
        b = entity_intake.prepare_output(self.root, out)
        self.assertEqual(a, b)
        self.assertEqual((out / '02_Sample_Minutes_A.md').read_bytes(), before)
        self.assertEqual(len(a['pending']), 1)
        self.assertEqual(len(a['entities']), 0)

    def test_registering_more_files_does_not_copy_the_state_more_often(self):
        out = self.work / 'out'; out.mkdir(parents=True)

        def whole_state_copies(files):
            for i in range(files):
                (out / f'02_Sample_Minutes_{i}.md').write_text(f'text {i}')
            real, copies = m.deepcopy, []

            def spy(value, *rest):
                if isinstance(value, dict) and 'sources' in value:
                    copies.append(1)
                return real(value, *rest)
            with mock.patch.object(m, 'deepcopy', spy):
                state = entity_intake.prepare_output(self.root, out)
            self.assertEqual(sorted(x['path'] for x in state['sources'].values()),
                             [f'02_Sample_Minutes_{i}.md' for i in range(files)])
            return len(copies)
        self.assertEqual(whole_state_copies(1), whole_state_copies(9))

    def test_a_refused_batch_is_counted_and_changes_nothing(self):
        out = self.work / 'out'; out.mkdir(parents=True)
        (out / 'sample.md').write_text(MAIL_SOURCE)
        good = self.batch()
        stale = dict(self.batch(), version='0' * 64, candidates=[
            {'key': 'c', 'name': '示例人物丙', 'decision': 'create', 'identity_evidence': 'section:c'}], facts=[], relations=[])
        (self.work / 'entity-extractions.json').write_text(json.dumps([good, stale]))
        report = {}
        state = entity_intake.prepare_output(self.root, out, report)
        self.assertEqual(report, {'batches': 2, 'refused': 1})
        self.assertEqual({e['name'] for e in state['entities'].values()}, {'示例人物甲', '示例组织'})

    def test_inventory_dry_run_existing_page_and_batch_idempotence(self):
        (self.root / 'Entities').mkdir()
        (self.root / 'Entities/Example.md').write_text('---\nentity_type: "person"\n---\n\n# 示例人物\n\n具有明确来源的示例人物身份。\n')
        inventory = entity_migrate.scan(self.root)
        self.assertEqual(inventory['report']['identified_person_anchors'], 1)
        state, inputs, count = entity_migrate.batch(self.root, inventory)
        path, _ = s.prepare(self.root, state, self.work, inputs)
        self.assertEqual(count, 1); s.execute(path)
        again, _, _ = entity_migrate.batch(self.root, entity_migrate.scan(self.root))
        self.assertEqual(state, again)
        self.assertEqual(s.check(self.root)['view_mismatches'], 0)

    def test_invalid_dates_and_orphan_relations_are_rejected(self):
        batch = self.batch(); batch['facts'][0]['valid_from'] = 'not-a-date'
        with self.assertRaises(ValueError):
            m.integrate(m.new_state(), batch)
        with self.assertRaises(ValueError):
            s.safe(self.root, '../outside')


    def test_package_transaction_resumes_and_preserves_generated_views(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('package_under_test', BASE / 'skills/kb-ingest/scripts/package.py')
        package = importlib.util.module_from_spec(spec); spec.loader.exec_module(package)
        out = self.work / 'out'; out.mkdir(parents=True)
        source = out / '02_Sample_Minutes_A.md'; source.write_text('Synthetic identity context.')
        batch = self.batch(); batch['path'] = source.name; batch['version'] = s.sha(source.read_bytes())
        (self.work / 'entity-extractions.json').write_text(json.dumps([batch]))
        (out / '01_File-Index.md').write_text('# Index')
        (out / 'README.txt').write_text('Synthetic delivery')
        plan = self.work / 'delivery.json'
        p = subprocess.run([sys.executable, str(BASE / 'skills/kb-ingest/scripts/package.py'), 'preview',
                            str(out), '--library', str(self.root), '--plan', str(plan), '--in-place'],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        delivery = json.loads(plan.read_text())
        with self.assertRaises(InterruptedError):
            s.execute(delivery['transaction'], fail_after=2)
        fail, _, written, _ = package.deliver(str(plan))
        self.assertEqual(fail, 0)
        self.assertIn(source.name, written)
        self.assertEqual(s.check(self.root)['view_mismatches'], 0)
        self.assertEqual(s.check(self.root)['stale_sources'], 0)


    def test_local_connector_fact_and_history_consistency_at_same_version(self):
        state = self.state(); plan, _ = s.prepare(self.root, state, self.work); s.execute(plan)
        eid = next(eid for eid, entity in state['entities'].items() if entity['type'] == 'person')
        def read(path):
            return s.safe(self.root, path).read_text()
        for when in ('2026-05-01', '2026-07-01'):
            local = s.query(self.root, eid, when)
            remote = s.read_entity(read, 'Entities/records/catalog.json', eid, when)
            self.assertEqual(local['matches'][0]['facts'], remote['matches'][0]['facts'])
            self.assertEqual(local['matches'][0]['relations'], remote['matches'][0]['relations'])
        (self.root / 'sample.md').write_text('corrected source')
        local = s.query(self.root, eid)
        remote = s.read_entity(read, 'Entities/records/catalog.json', eid)
        self.assertEqual(local['matches'][0]['facts'][0]['verification_status'], 'UNCONFIRMED')
        self.assertEqual(remote['matches'][0]['facts'][0]['verification_status'], 'UNCONFIRMED')

    def test_structured_people_require_evidence_and_homonym_conflicts_remain_pending(self):
        text = '| 姓名 | 邮箱 | 职责 |\n| --- | --- | --- |\n| 示例甲 | user.a@example.com | 示例职责 |\n'
        rows = entity_migrate.table_people(text, 'sample.md', 'v1')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['identity_evidence'], 'line:3')
        batch = self.batch(); batch['candidates'][0]['verified_identifiers'] = {'email': 'user.a@example.com'}
        state = m.integrate(m.new_state(), batch)
        another = self.batch(); another['source_id'] = 'source-b'
        another['candidates'][0] = {'key': 'a', 'name': '示例另一人', 'verified_identifiers': {'email': 'user.a@example.com'}}
        after = m.integrate(state, another)
        self.assertEqual(sum(e['type'] == 'person' for e in after['entities'].values()), 1)
        self.assertTrue(any(x.get('reason') == 'name-identifier-conflict' for x in after['pending'].values()))


    def test_response_masking_does_not_change_stored_evidence(self):
        value = {'predicate': 'identity_number', 'value': 'INVALID-TEST-IDENTIFIER', 'sensitivity': 'class_a'}
        result = s.mask_result(value)
        self.assertNotEqual(result['value'], value['value'])
        self.assertTrue(result['redacted'])
        self.assertEqual(value['value'], 'INVALID-TEST-IDENTIFIER')


    def test_employee_identity_requires_scope_and_organization_change_is_reviewed(self):
        table = '| 姓名 | 工号 |\n| --- | --- |\n| 示例甲 | SYNTHETIC-1 |\n'
        rows = entity_migrate.table_people(table, 'sample.md', 'v1')
        self.assertEqual(rows[0]['verified_identifiers'], {})
        batch = self.batch(); batch['candidates'][0]['verified_identifiers'] = {'email': 'user.a@example.com'}
        batch['candidates'][0]['identity_context'] = {'organization': '示例机构甲'}
        state = m.integrate(m.new_state(), batch)
        changed = self.batch(); changed['source_id'] = 'source-b'
        changed['candidates'][0] = {'key': 'a', 'name': '示例人物甲',
            'verified_identifiers': {'email': 'user.a@example.com'}, 'identity_context': {'organization': '示例机构乙'}}
        result = m.integrate(state, changed)
        self.assertTrue(any(c.get('reason') == 'identity-context-conflict' for c in result['pending'].values()))


    def test_migration_normalizes_explicit_organization_relationship(self):
        text = '| 姓名 | 邮箱 | 单位 |\n| --- | --- | --- |\n| 示例甲 | user.a@example.com | 示例机构甲 |\n'
        (self.root / 'sample.md').write_text(text)
        inventory = entity_migrate.scan(self.root)
        state, inputs, count = entity_migrate.batch(self.root, inventory)
        self.assertEqual(count, 1)
        self.assertEqual(len(state['relations']), 1)
        relation = next(iter(state['relations'].values()))
        self.assertEqual(relation['predicate'], 'member_of')
        self.assertIsNone(relation['valid_from'])
        plan, _ = s.prepare(self.root, state, self.work, inputs); s.execute(plan)
        self.assertEqual(entity_migrate.batch(self.root, entity_migrate.scan(self.root))[0], state)


    def test_pending_source_completion_does_not_retry_unresolved_identity_forever(self):
        state = self.state(); sid = 'source-a'; version = state['sources'][sid]['version']
        state['sources'][sid]['review_progress']={'last_line':12}
        state['pending']['pending-example'] = {'path':'sample.md', 'version': version, 'reason': 'needs-review'}
        plan, _ = s.prepare(self.root, state, self.work); s.execute(plan)
        self.assertEqual(len(s.pending_sources(self.root)['selected']), 1)
        self.assertEqual(s.pending_sources(self.root)['selected'][0]['review_progress']['last_line'],12)
        batch = self.batch(); batch['semantic_complete'] = True
        completed = m.integrate(state, batch)
        plan, _ = s.prepare(self.root, completed, self.work / 'complete'); s.execute(plan)
        self.assertEqual(s.pending_sources(self.root)['selected'], [])
        self.assertEqual(s.pending_sources(self.root)['deferred_groups'], 1)
        self.assertEqual(len(s.pending_sources(self.root, include_unresolved=True)['selected']), 1)

    def test_contact_identifier_change_without_identity_evidence_stays_pending(self):
        batch = self.batch(); batch['candidates'][0]['verified_identifiers'] = {'email': 'user.a@example.com'}
        state = m.integrate(m.new_state(), batch)
        update = self.batch(); update['source_id'] = 'source-b'
        update['candidates'][0] = {'key': 'a', 'name': '示例人物甲', 'verified_identifiers': {'email': 'user.b@example.com'}}
        after = m.integrate(state, update)
        self.assertEqual(sum(e['type']=='person' for e in after['entities'].values()), 1)
        self.assertTrue(any(c.get('reason')=='same-name-new-identifier' for c in after['pending'].values()))

    def test_shared_indexes_give_the_same_views(self):
        state = self.state()
        index, linked = m.facts_by_entity(state), m.relations_by_entity(state)
        self.assertTrue(state['facts'])
        for eid in state['entities']:
            if eid in state['redirects']:
                continue
            self.assertEqual(m.at(state, eid, index=index), m.at(state, eid))
            self.assertEqual(m.profile(state, eid, index=index, relations=linked), m.profile(state, eid))
        self.assertEqual(sum(len(v) for v in index.values()), len(state['facts']))
        for rows in linked.values():
            ids = [r['relation_id'] for r in rows]
            self.assertEqual(ids, sorted(ids))

    def test_profile_has_verified_aliases_and_traceable_source_navigation(self):
        state = self.state(); eid = next(e for e,v in state['entities'].items() if v['type']=='person')
        state['entities'][eid]['aliases'] = ['示例别名']
        page = m.profile(state,eid)
        self.assertIn('示例别名',page)
        self.assertIn('../sample.md',page)
        self.assertIn('待确认事项',page)


    def test_partial_extraction_keeps_task_and_full_review_clears_only_source_task(self):
        out=self.work/'out';out.mkdir(parents=True)
        (out/'sample.md').write_text(MAIL_SOURCE)
        batch=self.batch();(self.work/'entity-extractions.json').write_text(json.dumps([batch]))
        partial=entity_intake.prepare_output(self.root,out)
        self.assertTrue(any(item.get('body_review_required') for item in partial['pending'].values()))
        batch['semantic_complete']=True
        (self.work/'entity-extractions.json').write_text(json.dumps([batch]))
        complete=entity_intake.prepare_output(self.root,out)
        self.assertFalse(any(item.get('body_review_required') for item in complete['pending'].values()))
        self.assertTrue(next(iter(complete['sources'].values()))['semantic_complete'])


    def test_evidenced_pending_decision_and_version_bound_review_progress(self):
        state=self.state();batch=self.batch();eid=next(e for e,v in state['entities'].items() if v['type']=='person')
        state['pending']['synthetic-mention']={'source_id':'source-a','version':batch['version'],'path':'sample.md'}
        batch['review_progress']={'last_line':12}
        batch['pending_decisions']=[{'pending_id':'synthetic-mention','entity_id':eid,'evidence':'line:3'}]
        result=m.integrate(state,batch)
        self.assertNotIn('synthetic-mention',result['pending'])
        self.assertEqual(result['pending_resolutions']['synthetic-mention']['entity_id'],eid)
        self.assertEqual(result['sources']['source-a']['review_progress']['last_line'],12)
        changed=m.integrate(result,{'source_id':'source-a','version':'new-synthetic-version','path':'sample.md'})
        self.assertIsNone(changed['sources']['source-a']['review_progress'])

    def test_checkpoint_is_small_and_manifest_backups_stay_immutable(self):
        plan,_=s.prepare(self.root,self.state(),self.work)
        before=plan.read_bytes();s.execute(plan)
        self.assertEqual(plan.read_bytes(),before)
        checkpoint=Path(str(plan)+'.checkpoint.json')
        self.assertEqual(json.loads(checkpoint.read_text())['phase'],'applied')
        self.assertLess(checkpoint.stat().st_size,plan.stat().st_size)


    def test_selected_catalog_generation_is_pinned_during_body_reads(self):
        state=self.state();plan,_=s.prepare(self.root,state,self.work);s.execute(plan)
        path='Entities/records/catalog.json';catalog=json.loads((self.root/path).read_text())
        eid=next(e for e,v in catalog['entities'].items() if v['type']=='person')
        def read(body_path):
            if body_path==path:raise RuntimeError('catalog changed concurrently; original selection must stay pinned')
            return s.safe(self.root,body_path).read_text()
        result=s.read_entity(read,path,eid,catalog=catalog)
        self.assertEqual(result['matches'][0]['facts'][0]['value'],'示例职责')
