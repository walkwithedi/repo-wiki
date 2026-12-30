"""Synthetic evidence regressions; no library business content is copied here."""
import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / 'shared/scripts/kbfind.py'
sys.path.insert(0, str(SCRIPT.parent))
import kbfind


class QueryLevels(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.write('_kb.json', '{"schema":1}')
        self.write('00_Status-Card.md', '# Current\n\nREQ-001 current: 2026-12-01; except condition X. Basis: 02_Test_rule_A.md\n')
        self.write('01_File-Index.md', '# Index\n\n02_Test_rule_A.md REQ-001\n')
        self.write('01_Change-Log.md', '# Changes\n\nREQ-001 replaced old date 2026-11-01.\n')
        self.write('02_Test_rule_A.md', '# Rule\n\nREQ-001 old: 2026-11-01.\n\n' + 'long evidence ' * 300 + ' exception: 23 units, effective 2026-12-01.\n')
        self.write('_Consolidation-Queue.md', '02_Test_rule_A.md\n')
        for i in range(6):
            self.write(f'02_Test_rule_{i}.md', '# Related\n\nREQ-001 depends on rule B.\n')

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, path, text):
        (self.root / path).write_text(text, encoding='utf-8')

    def run_query(self, *args):
        return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True)

    def test_l1_saves_reads_without_certifying_sufficiency(self):
        one = self.run_query('ask', self.root, '--q', 'REQ-001', '--mode', 'L1', '--diagnostic')
        two = self.run_query('ask', self.root, '--q', 'REQ-001', '--mode', 'L2', '--diagnostic')
        self.assertEqual(one.returncode, 0)
        self.assertIn('2026-12-01; except condition X', one.stdout)
        self.assertNotIn('== source files', one.stdout)
        self.assertIn('escalate to L2', one.stdout)
        self.assertIn('still waiting: 02_Test_rule_A.md', two.stdout)
        a, b = json.loads(one.stderr.splitlines()[-1]), json.loads(two.stderr.splitlines()[-1])
        self.assertLess(a['files_read'], b['files_read'])
        self.assertIsNone(a['actual_tokens'])

    def test_budget_expansion_recovers_full_qualification(self):
        cut = self.run_query('ask', self.root, '--q', 'long evidence', '--max-chars', 10)
        self.assertIn('Evidence incomplete', cut.stdout)
        self.assertIn('lines 5-5', cut.stdout)
        full = self.run_query('read', self.root, '02_Test_rule_A.md', '--start', 5, '--end', 5)
        self.assertIn('exception: 23 units, effective 2026-12-01.', full.stdout)
        self.assertGreater(len(full.stdout), 700)

    def test_levels_and_old_arguments(self):
        for mode in ('L2', 'L3', 'L4'):
            p = self.run_query('ask', self.root, '--q', 'REQ-001', '--mode', mode)
            self.assertEqual(p.returncode, 0)
            self.assertIn('2026-11-01', p.stdout)
            self.assertIn('2026-12-01', p.stdout)
        old = self.run_query('ask', self.root, '--q', 'REQ-001', '--max-files', 0)
        self.assertEqual(old.returncode, 0)
        self.assertIn('next in rank (blocks): ', old.stdout)

    def test_no_hit_missing_checkout_and_read_boundary(self):
        self.assertIn('no match in the library', self.run_query('ask', self.root, '--q', 'MISSING-ID').stdout)
        self.assertEqual(self.run_query('ask', self.root/'missing', '--q', 'x').returncode, 2)
        self.assertEqual(self.run_query('read', self.root, '../outside.md', '--start', 1, '--end', 2).returncode, 2)
        (self.root / 'Archive').mkdir()
        self.write('Archive/old.md', 'old evidence')
        self.assertEqual(self.run_query('read', self.root, 'Archive/old.md', '--start', 1, '--end', 2).returncode, 2)
        self.assertEqual(self.run_query('read', self.root, '_kb.json', '--start', 1, '--end', 2).returncode, 2)


    def test_direct_fallback_does_not_follow_out_of_scope_symlinks(self):
        import os
        outside = self.root.parent / (self.root.name + '-outside.md')
        outside.write_text('SYNTHETIC-PRIVATE-OUTSIDE')
        self.addCleanup(lambda: outside.unlink(missing_ok=True))
        (self.root / '02_Sample_Source_Link.md').symlink_to(outside)
        p = subprocess.run([sys.executable, str(SCRIPT), 'ask', str(self.root), '--q', 'SYNTHETIC-PRIVATE-OUTSIDE'],
                           capture_output=True, text=True, env=dict(os.environ, KB_INDEX='0'))
        self.assertEqual(p.returncode, 0)
        self.assertNotIn('= 02_Sample_Source_Link.md', p.stdout)


class SeveralProcesses(unittest.TestCase):
    """A large library is read by several processes; what comes out must not depend on that."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'lib'
        self.root.mkdir()
        self.pids = Path(tmp.name) / 'pids'
        self.manifest = Path(tmp.name) / 'work' / 'manifest.json'
        self.write('_kb.json', '{"schema":1}')
        self.write('00_Status-Card.md', '# Current\n\n1. Alpha runs from May. Basis: 02_T_rule_3.md\n')
        self.write('01_File-Index.md', '# Index\n\n02_T_mail_7.md Alpha notice\n')
        for n in range(24):
            self.write(f'02_T_rule_{n}.md', f'---\ndate: 2026-05-{n + 1:02d}\n---\n# Rule {n}\n\n'
                       + ('Alpha needs Beta.\n' if n % 3 == 0 else 'Beta only.\n' if n % 3 == 1 else 'Nothing.\n'))
            self.write(f'02_T_mail_{n}.md', f'# Mail {n}\n\nno wording here\n')
            self.write(f'03_T_chat_{n}.md', f'# Chat\n\n[2026-04-{n + 1:02d}]\n\n09:00:00 Zhang San: Alpha?\n\n'
                                            '09:01:00 Li Si: Beta.\n')
        self.write('02_T_note_Alpha.md', '# Note\n\nfound by its name\n')
        env = patch.dict(os.environ, {'KB_INDEX': '0'})
        env.start()
        self.addCleanup(env.stop)

    def write(self, name, text):
        (self.root / name).write_text(text, encoding='utf-8')

    def ask(self, processes, in_worker=lambda: None, **options):
        """(answer text, counters, manifest, processes that read files)"""
        real, own = kbfind.file_hits, os.getpid()

        def noted(path, *args):
            with open(self.pids, 'a') as f:
                f.write(f'{os.getpid()}\n')
            if os.getpid() != own:
                in_worker()
            return real(path, *args)

        self.pids.write_text('')
        stats = {}
        with patch.object(kbfind, 'file_hits', noted), patch.object(kbfind, 'PARALLEL_FILES', 10), \
                patch.object(kbfind, 'processes', lambda: processes):
            text = kbfind.ask(str(self.root), ['Alpha', 'Beta|Gamma'], stats=stats, manifest=str(self.manifest), **options)
        self.assertEqual((stats.pop('cpus'), len(stats.pop('stages'))), (processes, 4))   # these differ by run
        return text, stats, self.manifest.read_text(encoding='utf-8'), len(set(self.pids.read_text().split()))

    @unittest.skipUnless(sys.platform.startswith('linux'), 'one process elsewhere')
    def test_same_answer_from_several_processes_as_from_one(self):
        for options in ({}, {'need_all': True}, {'max_files': 30, 'budget': 60000}):
            with self.subTest(options):
                one, several = self.ask(1, **options), self.ask(3, **options)
                self.assertEqual(one[3], 1)
                self.assertGreater(several[3], 1)
                self.assertEqual(several[:3], one[:3])
                self.assertIn('02_T_rule_3.md', one[0])

    def test_search_goes_on_alone_where_no_process_can_start(self):
        one = self.ask(1)
        with patch.object(concurrent.futures, 'ProcessPoolExecutor', side_effect=OSError('not allowed here')):
            self.assertEqual(self.ask(3), one)

    def test_a_process_that_dies_does_not_end_the_search(self):
        one = self.ask(1)
        self.assertEqual(self.ask(3, in_worker=lambda: os._exit(9))[:3], one[:3])
