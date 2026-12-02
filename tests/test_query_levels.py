"""Synthetic evidence regressions; no library business content is copied here."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'shared/scripts/kbfind.py'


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
        self.assertIn('also with hits', old.stdout)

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
