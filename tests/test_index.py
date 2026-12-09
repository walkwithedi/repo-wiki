"""Synthetic index recovery and source-version regression tests."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'shared/scripts'))
import kbindex
import kbdoctor
import kbfind


class IndexTests(unittest.TestCase):
    def test_incremental_hash_change_delete_rebuild_and_scope(self):
        with tempfile.TemporaryDirectory() as t:
            root, cache = Path(t) / 'library', Path(t) / 'cache'
            root.mkdir()
            a = root / 'sample.md'
            a.write_text('中文字段 REQ-001 alias-person-id İx', encoding='utf-8')
            i = kbindex.Index(root, cache)
            self.assertEqual(i.refresh([a]), 1)
            self.assertEqual(i.refresh([a]), 0)
            self.assertEqual(i.candidates(['中文']), {'sample.md'})
            self.assertEqual(i.candidates(['ix']), {'sample.md'})
            self.assertEqual(i.candidates(['REQ-001']), {'sample.md'})
            stamp = a.stat()
            a.write_text('新的字段 REQ-002 alias-person-id', encoding='utf-8')
            os.utime(a, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            self.assertEqual(i.refresh([a]), 1)
            self.assertEqual(i.candidates(['REQ-001']), set())
            self.assertEqual(i.candidates(['REQ-002']), {'sample.md'})
            a.unlink()
            self.assertEqual(i.refresh([]), 1)
            path = i.path
            i.close()
            path.write_bytes(b'broken index')
            i = kbindex.Index(root, cache)
            self.assertEqual(i.candidates(['中文']), set())
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            i.close()
            with self.assertRaises(ValueError):
                kbindex.Index(root, root / 'cache')

    def test_capability_fallback_requires_registry_and_actual_read(self):
        self.assertIsNone(kbdoctor.select_backend(None, registry_valid=False,
                          connector={'read': lambda: None})['backend'])
        self.assertEqual(kbdoctor.select_backend(None, registry_valid=True,
                         connector={'read': lambda: None})['backend'], 'connector')
        self.assertIsNone(kbdoctor.select_backend(None, registry_valid=True,
                          connector={'search': lambda: None})['backend'])
        with tempfile.TemporaryDirectory() as t:
            (Path(t) / '_kb.json').write_text('{}')
            self.assertEqual(kbdoctor.select_backend(t, registry_valid=True)['backend'], 'local')


class IndexModeTests(unittest.TestCase):
    """KB_INDEX unset uses only an index this machine already holds; 1 builds one; 0 never."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'library'
        self.cache = Path(self.tmp.name) / 'cache'
        self.root.mkdir()
        (self.root / '_kb.json').write_text('{"schema":1}')
        for n in range(10):
            (self.root / f'02_Example_source_Record-{n}.md').write_text(
                '# Record\n\n' + ('Example fact REQ-001.\n' if n < 3 else 'Unrelated text.\n'))
        env = patch.dict(os.environ, {'XDG_CACHE_HOME': str(self.cache)})
        env.start(); self.addCleanup(env.stop)
        os.environ.pop('KB_INDEX', None)

    def ask(self, setting=None):
        stats = {}
        with patch.dict(os.environ, {} if setting is None else {'KB_INDEX': setting}):
            text = kbfind.ask(str(self.root), ['REQ-001'], stats=stats)
        return text, stats['index']

    def test_auto_scans_directly_without_building(self):
        with patch('kbfind.kbindex.Index') as index:
            auto, state = self.ask()
            index.assert_not_called()
        self.assertEqual(state, 'cold')
        self.assertFalse(self.cache.exists())
        direct, off = self.ask('0')
        self.assertEqual(off, 'skipped')
        self.assertEqual(auto, direct)
        self.assertIn('Record-0.md', auto)

    def test_auto_uses_an_index_built_with_setting_one(self):
        built, state = self.ask('1')
        self.assertEqual(state, 'used')
        self.assertTrue(kbindex.is_warm(self.root, list(self.root.glob('02_*.md'))))
        auto, state = self.ask()
        self.assertEqual(state, 'used')
        self.assertEqual(auto, built)

    def test_is_warm_needs_most_files_and_creates_nothing(self):
        paths = sorted(self.root.glob('02_*.md'))
        self.assertFalse(kbindex.is_warm(self.root, paths, self.cache))
        self.assertFalse(self.cache.exists())
        index = kbindex.Index(self.root, self.cache)
        index.refresh(paths[:5])
        index.close()
        self.assertFalse(kbindex.is_warm(self.root, paths, self.cache))
        self.assertTrue(kbindex.is_warm(self.root, paths[:5], self.cache))
        kbindex.cache_folder(self.root, self.cache).joinpath('fulltext.sqlite3').write_bytes(b'broken index')
        self.assertFalse(kbindex.is_warm(self.root, paths[:5], self.cache))
