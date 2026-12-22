"""Local Git fixtures for freshness sessions; no external network or private content."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'shared/scripts'))
import kbquery


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], text=True, stderr=subprocess.DEVNULL).strip()


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.remote, self.a, self.b = (self.base / x for x in ('remote', 'a', 'b'))
        subprocess.run(['git', 'init', '--bare', '-q', '-b', 'main', str(self.remote)], check=True)
        subprocess.run(['git', 'clone', '-q', str(self.remote), str(self.a)], stderr=subprocess.DEVNULL, check=True)
        for root in (self.a,):
            git(root, 'config', 'user.name', 'Example'); git(root, 'config', 'user.email', 'example@users.noreply.github.com')
        (self.a / 'sample.md').write_text('first')
        git(self.a, 'add', 'sample.md'); git(self.a, 'commit', '-qm', 'initial'); git(self.a, 'push', '-q')
        subprocess.run(['git', 'clone', '-q', str(self.remote), str(self.b)], check=True)
        self.env = patch.dict(os.environ, {'XDG_CACHE_HOME': str(self.base / 'cache')}); self.env.start(); self.addCleanup(self.env.stop)

    def remote_update(self):
        (self.a / 'sample.md').write_text('second')
        git(self.a, 'commit', '-qam', 'update'); git(self.a, 'push', '-q')

    def test_first_session_reuse_and_latest(self):
        self.assertEqual(kbquery.sync(self.b, 'session-a')['state'], 'consistent')
        self.remote_update()
        self.assertTrue(kbquery.sync(self.b, 'session-a')['reused'])
        self.assertEqual((self.b / 'sample.md').read_text(), 'first')
        self.assertEqual(kbquery.sync(self.b, 'session-a', latest=True)['state'], 'updated')
        self.assertEqual((self.b / 'sample.md').read_text(), 'second')

    def test_dirty_and_nondefault_branch_preserve_checkout(self):
        (self.b / 'untracked.md').write_text('uncommitted')
        self.remote_update()
        self.assertEqual(kbquery.sync(self.b)['state'], 'dirty')
        self.assertEqual((self.b / 'sample.md').read_text(), 'first')
        (self.b / 'untracked.md').unlink()
        git(self.b, 'config', 'user.name', 'Example')
        git(self.b, 'config', 'user.email', 'example@users.noreply.github.com')
        git(self.b, 'switch', '-q', '-c', 'session')
        (self.b / 'own.md').write_text('session commit')
        git(self.b, 'add', 'own.md'); git(self.b, 'commit', '-qm', 'own')
        self.assertEqual(kbquery.sync(self.b)['state'], 'diverged')
        self.assertEqual(git(self.b, 'branch', '--show-current'), 'session')

    def test_session_branch_without_own_commits_switches_to_default(self):
        git(self.b, 'switch', '-q', '-c', 'session')
        self.remote_update()
        result = kbquery.sync(self.b)
        self.assertEqual(result['state'], 'updated')
        self.assertTrue(result['switched_from_branch'])
        self.assertEqual(git(self.b, 'branch', '--show-current'), 'main')
        self.assertEqual((self.b / 'sample.md').read_text(), 'second')

    def test_session_branch_ahead_is_kept(self):
        git(self.b, 'config', 'user.name', 'Example')
        git(self.b, 'config', 'user.email', 'example@users.noreply.github.com')
        git(self.b, 'switch', '-q', '-c', 'session')
        (self.b / 'own.md').write_text('session commit')
        git(self.b, 'add', 'own.md'); git(self.b, 'commit', '-qm', 'own')
        self.assertEqual(kbquery.sync(self.b)['state'], 'non-default-branch')
        self.assertEqual(git(self.b, 'branch', '--show-current'), 'session')

    def test_remote_failure_does_not_block_reads(self):
        git(self.b, 'remote', 'set-url', 'origin', str(self.base / 'missing-remote'))
        result = kbquery.sync(self.b)
        self.assertEqual(result['state'], 'remote-unverifiable')
        self.assertTrue(result['local_readable']); self.assertFalse(result['remote_checked'])
        self.assertEqual((self.b / 'sample.md').read_text(), 'first')


    def test_query_entrypoint_validates_raw_configuration(self):
        (self.b / '_kb.json').write_text('{"schema":1}')
        (self.b / '00_Status-Card.md').write_text('# Current\n\nSYNTHETIC-001 confirmed value.')
        script = Path(__file__).resolve().parents[1] / 'shared/scripts/kbquery.py'
        p = subprocess.run([sys.executable, str(script), str(self.b), '--q', 'SYNTHETIC-001',
                            '--mode', 'L1', '--session', 'fixture'], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('SYNTHETIC-001', p.stdout)


    def test_shallow_clone_cut_off_from_the_default_branch_is_only_behind(self):
        for n in range(4):
            git(self.a, 'commit', '-q', '--allow-empty', '-m', str(n))
        git(self.a, 'push', '-q')
        url = 'file://' + str(self.remote)
        shallow = self.base / 'shallow'
        subprocess.run(['git', 'clone', '-q', '--depth', '2', url, str(shallow)], check=True)
        git(shallow, 'switch', '-q', '-c', 'session')
        for n in range(4):
            git(self.a, 'commit', '-q', '--allow-empty', '-m', 'later ' + str(n))
        self.remote_update()
        git(shallow, 'fetch', '-q', '--depth', '2', 'origin', '+refs/heads/main:refs/remotes/origin/main')
        ahead, behind = git(shallow, 'rev-list', '--left-right', '--count', 'HEAD...origin/main').split()
        self.assertTrue(int(ahead) and int(behind))  # looks diverged
        result = kbquery.sync(shallow)
        self.assertIn(result['state'], ('consistent', 'updated'))
        self.assertTrue(result['deepened'] and result['switched_from_branch'])
        self.assertEqual((shallow / 'sample.md').read_text(), 'second')

    def test_diverged_branch_retains_local_history_and_content(self):
        git(self.b, 'config', 'user.name', 'Example')
        git(self.b, 'config', 'user.email', 'example@users.noreply.github.com')
        (self.b / 'sample.md').write_text('local branch content')
        git(self.b, 'commit', '-qam', 'local change')
        head = git(self.b, 'rev-parse', 'HEAD')
        self.remote_update()
        self.assertEqual(kbquery.sync(self.b)['state'], 'diverged')
        self.assertEqual(git(self.b, 'rev-parse', 'HEAD'), head)
        self.assertEqual((self.b / 'sample.md').read_text(), 'local branch content')
