"""Secondary sources (_kb.json query.secondary) are searched but ranked last; synthetic files only."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'shared/scripts'))
import kbconf
import kbfind


class SecondaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        env = patch.dict(os.environ, {'XDG_CACHE_HOME': str(self.root / '.cache'), 'KB_INDEX': '0'})
        env.start(); self.addCleanup(env.stop)
        (self.root / '_kb.json').write_text(json.dumps({'schema': 1, 'query': {'secondary': ['02_Chat_']}}))
        (self.root / '02_Chat_log-2026-01.md').write_text('SYNTH-777 mentioned in a chat line.\n')
        (self.root / '03_Topic_plan.md').write_text('SYNTH-777 is the agreed plan.\n')

    def test_secondary_ranked_last_by_default(self):
        stats = {}
        text = kbfind.ask(str(self.root), ['SYNTH-777'], max_files=1, stats=stats)
        self.assertIn('03_Topic_plan.md', text)
        self.assertNotIn('chat line', text)
        self.assertIn('secondary sources ranked last: 1', text)
        self.assertEqual(stats['secondary_hits'], 1)
        self.assertEqual(stats['sources_hit'], 2)

    def test_include_secondary_restores_plain_order(self):
        stats = {}
        text = kbfind.ask(str(self.root), ['SYNTH-777'], max_files=1, stats=stats, include_secondary=True)
        self.assertIn('chat line', text)
        self.assertEqual(stats['secondary_hits'], 0)
        self.assertTrue(stats['include_secondary'])

    def test_validation(self):
        self.assertEqual(kbconf.validate({'schema': 1, 'query': {'secondary': ['x_']}}), [])
        self.assertTrue(kbconf.validate({'schema': 1, 'query': {'secondary': ['']}}))
        self.assertTrue(kbconf.validate({'schema': 1, 'query': {'other': 1}}))


if __name__ == '__main__':
    unittest.main()
