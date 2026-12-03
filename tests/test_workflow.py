"""Anonymous task/evidence integration tests; no private business examples."""
from copy import deepcopy
from datetime import date
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / 'shared/scripts'))
import kbwork as w
import kbfind


class Workflow(unittest.TestCase):
    def bundle(self):
        body = '# Example\n\nPlanned date: 2027-11-04; role A requires approval.\n'
        task = w.plan('Describe the example situation', today=date(2027, 11, 2))
        task['questions'] = [{'id': 'q1', 'question': 'What is planned?'}]
        task['sources'] = {'s1': {'path': 'sample.md', 'kind': 'raw', 'version': w.sha(body)}}
        task['claims'] = [{'id': 'c1', 'kind': 'KB_FACT', 'text': 'This source records a planned date and an approval condition.',
                           'question_ids': ['q1'], 'semantic_reviewed': True,
                           'source_refs': [{'source_id': 's1', 'start_line': 3, 'end_line': 3,
                                            'quote': 'Planned date: 2027-11-04; role A requires approval.'}]}]
        task['coverage'] = {'scope_reviewed': True, 'families': [{'scope': 'explicit example', 'reviewed': True}],
                            'unread': [], 'failures': []}
        return task, body

    def test_month_defaults_to_runtime_year_and_keeps_all_states(self):
        p = w.plan('Example month', 'timeline', date(2029, 1, 1), 11)
        self.assertEqual(p['event_window']['from'], '2029-11-01')
        self.assertIsNone(p['event_window']['status_filter'])
        self.assertEqual(w.plan('Example', today=date(2029, 1, 1), month=12, year=2026)
                         ['event_window']['to_exclusive'], '2027-01-01')
        with self.assertRaises(ValueError):
            w.plan('Example', month=13)

    def test_exact_source_and_scope_attestation_do_not_prove_global_completeness(self):
        b, body = self.bundle(); r = w.check(b, lambda s: body)
        self.assertEqual(r['status'], 'READY_FOR_REVIEW')
        self.assertEqual(r['claim_statuses']['c1'], 'VERIFIED')
        self.assertFalse(r['global_completeness_proven'])
        self.assertIn('not_independently_certified', r['semantic_judgement'])

    def test_quote_presence_without_semantic_review_is_insufficient(self):
        b, body = self.bundle(); b['claims'][0]['semantic_reviewed'] = False
        self.assertEqual(w.check(b, lambda s: body)['claim_statuses']['c1'], 'UNCONFIRMED')

    def test_stale_source_propagates_to_inference_and_draft(self):
        b, body = self.bundle()
        b['claims'].append({'id': 'i1', 'kind': 'INFERENCE', 'text': 'Example analysis',
                            'premises': ['c1'], 'semantic_reviewed': True})
        r = w.check(b, lambda s: body + 'changed')
        self.assertEqual(r['source_statuses']['s1'], 'STALE')
        self.assertEqual(r['claim_statuses']['i1'], 'UNCONFIRMED')
        self.assertEqual(r['status'], 'DRAFT_WITH_GAPS')

    def test_invalid_line_or_incorrect_quote_is_unconfirmed(self):
        for field, value in [('start_line', 0), ('end_line', 99), ('quote', 'Actual completed date')]:
            b, body = self.bundle(); b['claims'][0]['source_refs'][0][field] = value
            self.assertEqual(w.check(b, lambda s: body)['claim_statuses']['c1'], 'UNCONFIRMED')

    def test_derived_answer_cannot_confirm_business_fact_even_if_mislabelled(self):
        b, body = self.bundle(); body += '\nSource: knowledge base answer\n'
        b['sources']['s1']['version'] = w.sha(body)
        self.assertEqual(w.check(b, lambda s: body)['claim_statuses']['c1'], 'UNCONFIRMED')
        self.assertEqual(w.source_kind('A raw discussion of knowledge base answers.'), 'raw')

    def test_general_knowledge_and_proposals_keep_their_kinds(self):
        b, body = self.bundle()
        b['claims'] += [{'id': 'g', 'kind': 'GENERAL_KNOWLEDGE', 'text': 'Generic framework'},
                        {'id': 'p', 'kind': 'PROPOSAL', 'text': 'Suggested future action', 'premises': ['g']}]
        r = w.check(b, lambda s: body)
        self.assertEqual(r['claim_statuses']['g'], 'GENERAL_KNOWLEDGE')
        self.assertEqual(r['claim_statuses']['p'], 'PROPOSED')
        self.assertIn('知识清单与逐项来源', w.render(b, r))
        self.assertIn('sample.md', w.render(b, r))
        self.assertEqual(w.source_kind(w.render(b, r)), 'derived')

    def test_duplicate_sources_are_grouped_and_conflicts_preserved(self):
        b, body = self.bundle(); b['sources']['s2'] = deepcopy(b['sources']['s1'])
        b['claims'].append(dict(b['claims'][0], id='c2', conflicts_with=['c1']))
        r = w.check(b, lambda s: body)
        self.assertEqual(r['duplicate_source_groups'], [['s1', 's2']])
        self.assertEqual(r['claim_statuses']['c2'], 'CONFLICTED')

    def test_unread_scope_and_unanswered_questions_remain_gaps(self):
        b, body = self.bundle(); b['coverage']['unread'] = ['candidate']
        b['questions'].append({'id': 'q2', 'question': 'Unknown authorization'})
        r = w.check(b, lambda s: body)
        self.assertFalse(r['coverage_attested_by_host'])
        self.assertEqual(r['unanswered_questions'], ['q2'])

    def test_reasoning_cycles_and_missing_premises_are_rejected(self):
        b, body = self.bundle(); b['claims'][0]['premises'] = ['c1']
        with self.assertRaises(ValueError):
            w.check(b, lambda s: body)

    def test_general_reasoning_cannot_fill_a_missing_internal_fact(self):
        b, body = self.bundle()
        b['claims'] = [{'id': 'g', 'kind': 'GENERAL_KNOWLEDGE', 'text': 'Generic practice'},
                       {'id': 'i', 'kind': 'INFERENCE', 'text': 'Inferred authorization',
                        'premises': ['g'], 'semantic_reviewed': True, 'question_ids': ['q1']}]
        r = w.check(b, lambda s: body)
        self.assertEqual(r['claim_statuses']['i'], 'INFERRED')
        self.assertEqual(r['unanswered_questions'], ['q1'])
        b['questions'][0]['requires_verified'] = False
        self.assertEqual(w.check(b, lambda s: body)['unanswered_questions'], [])
        b['claims'][0]['premises'] = ['absent']
        with self.assertRaises(KeyError):
            w.check(b, lambda s: body)

    def test_denied_backend_never_confirms(self):
        b, _ = self.bundle()
        def denied(source):
            raise OSError('denied')
        self.assertEqual(w.check(b, denied)['source_statuses']['s1'], 'BACKEND_LIMITED')

    def test_cli_private_report_and_no_library_write(self):
        b, body = self.bundle()
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / 'library'; root.mkdir()
            (root / '_kb.json').write_text('{"schema":1}')
            (root / 'sample.md').write_text(body)
            input_file = Path(t) / 'bundle.json'; input_file.write_text(json.dumps(b))
            out = Path(t) / 'work/report.md'
            args = [sys.executable, str(BASE/'shared/scripts/kbwork.py'), 'render', str(root),
                    '--input', str(input_file), '--out', str(out)]
            p = subprocess.run(args, capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertNotIn('role A', p.stdout)
            self.assertIn('role A', out.read_text())
            self.assertEqual(out.stat().st_mode & 0o777, 0o600)
            self.assertEqual((root/'sample.md').read_text(), body)
            p = subprocess.run(args[:-1]+[str(root/'forbidden.md')], capture_output=True, text=True)
            self.assertEqual(p.returncode, 3)
            self.assertFalse((root/'forbidden.md').exists())

    def test_output_metadata_cannot_bypass_window(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t); (root/'_kb.json').write_text('{"schema":1}')
            (root/'source.md').write_text('Example evidence')
            (root/'_Consolidation-Queue.md').write_text('source.md\n')
            out = kbfind.Out(12000); out.add('metadata ' * 10000)
            self.assertLessEqual(out.used, 12000)
            self.assertEqual(out.metadata_omitted, 1)
            text = kbfind.ask(t, ['Example'], budget=400)
            self.assertLessEqual(len(text), 1400)

    def test_short_or_alias_term_does_not_open_trigram_index(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t); (root/'_kb.json').write_text('{"schema":1}')
            (root/'source.md').write_text('中文 Example')
            with patch.dict(os.environ, {'KB_INDEX': '1'}), patch('kbfind.kbindex.Index') as index:
                result = kbfind.ask(t, ['中文|Example'])
                index.assert_not_called()
                self.assertIn('中文 Example', result)

    def test_find_omission_list_is_bounded_and_explicitly_incomplete(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t); (root/'_kb.json').write_text('{"schema":1}')
            for n in range(100):
                (root/f'02_Example_source_Record-{n:03d}.md').write_text('Example fact.')
            out = kbfind.find(t, ['Example'], max_chars=400)
            self.assertLess(len(out), 1800)
            self.assertIn('Evidence incomplete', out)

    def test_private_manifest_preserves_unshown_source_locators(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)/'library'; root.mkdir(); (root/'_kb.json').write_text('{"schema":1}')
            for n in range(12):
                (root/f'source-{n}.md').write_text('# Example\n\nExample facts.\n')
            manifest = Path(t)/'work/candidates.json'
            kbfind.ask(str(root), ['Example'], max_files=1, budget=100, manifest=str(manifest))
            data = json.loads(manifest.read_text())
            self.assertEqual(len(data['candidates']), 12)
            self.assertFalse(data['coverage_complete'])
            self.assertNotIn('Example facts', manifest.read_text())
            self.assertEqual(manifest.stat().st_mode & 0o777, 0o600)
            kbfind.ask(str(root), ['Example'], mode='L1', manifest=str(manifest))
            self.assertEqual(json.loads(manifest.read_text())['scope'], 'L1 summaries only')

    def test_intake_preserves_derived_source_without_promoting_its_claims(self):
        sys.path.insert(0, str(BASE/'skills/kb-ingest/scripts'))
        import entity_intake
        with tempfile.TemporaryDirectory() as t:
            root, out = Path(t)/'library', Path(t)/'work/out'; root.mkdir(); out.mkdir(parents=True)
            (root/'_kb.json').write_text('{"schema":1}')
            body = 'Source: knowledge base answer\n| From | Sample Sender |\nExample suggested role.'
            topic = out/'02_Example_source_Snapshot.md'; topic.write_text(body)
            batch = {'path': topic.name, 'version': w.sha(body), 'semantic_complete': True,
                     'candidates': [{'key': 'p', 'name': '示例人物', 'decision': 'create',
                                     'identity_evidence': 'line 2'}],
                     'facts': [{'candidate': 'p', 'predicate': 'role', 'value': '示例职责', 'locator': 'line 2'}]}
            (out.parent/'entity-extractions.json').write_text(json.dumps([batch]))
            state = entity_intake.prepare_output(root, out)
            self.assertEqual(len(state['facts']), 0)
            self.assertTrue(state['pending'])
            self.assertEqual(next(iter(state['sources'].values()))['kind'], 'derived')
            self.assertEqual(topic.read_text(), body)
            # A reviewed derived source may complete navigation without factual
            # promotion; it must not starve later source tasks forever.
            control = {k: batch[k] for k in ('path', 'version', 'semantic_complete')}
            (out.parent/'entity-extractions.json').write_text(json.dumps([control]))
            completed = entity_intake.prepare_output(root, out)
            self.assertFalse(completed['facts'])
            self.assertFalse(completed['pending'])
            self.assertEqual(next(iter(completed['sources'].values()))['kind'], 'derived')
