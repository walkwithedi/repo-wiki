"""Synthetic index recovery and source-version regression tests."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'shared/scripts'))
import kbindex
import kbdoctor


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
