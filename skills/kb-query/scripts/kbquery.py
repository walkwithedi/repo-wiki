#!/usr/bin/env python3
"""Read-only local query entrypoint with explicit session-scoped freshness validation."""
import argparse
import hashlib
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import time

import kbconf
import kbdoctor
import kbentity
import kbfind
import kbgit
import kbusage

log = logging.getLogger('kbquery')


def git(root, *args):
    try:
        return subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None


def output(p):
    return p.stdout.strip() if p is not None and p.returncode == 0 else ''


def fingerprint(root):
    return hashlib.sha256((output(git(root, 'rev-parse', 'HEAD')) + '\0' +
                           output(git(root, 'status', '--porcelain', '--untracked-files=all')) + '\0' +
                           output(git(root, 'remote', 'get-url', 'origin'))).encode()).hexdigest()


def connect(root, default):
    """kbgit.connect_shallow, never stopping a query: 0 when the histories still share no commit."""
    try:
        return kbgit.connect_shallow(str(root), default)
    except (kbgit.GitError, OSError, subprocess.SubprocessError) as e:
        log.warning('cannot deepen the shallow clone: %s', e)
        return 0


def sync(root, session=None, latest=False):
    head = output(git(root, 'rev-parse', 'HEAD'))
    if not head:
        return {'local_readable': True, 'remote_checked': False, 'state': 'git-unavailable'}
    before = fingerprint(root)
    cache = None
    if session:
        folder = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'kb-tools' / kbentity.sha(os.fsencode(Path(root).resolve()))
        cache = folder / ('session-' + hashlib.sha256(session.encode()).hexdigest() + '.json')
        if cache.is_file() and not latest:
            try:
                saved = json.loads(cache.read_text())
                if saved['fingerprint'] == before and saved['result']['remote_checked']:
                    return dict(saved['result'], reused=True)
            except (OSError, ValueError, KeyError):
                pass
    branch = output(git(root, 'symbolic-ref', '--short', 'HEAD'))
    default = output(git(root, 'symbolic-ref', '--short', 'refs/remotes/origin/HEAD')).removeprefix('origin/')
    if not default:
        remote = output(git(root, 'ls-remote', '--symref', 'origin', 'HEAD'))
        default = next((row.split('refs/heads/')[1].split()[0] for row in remote.splitlines()
                        if row.startswith('ref: refs/heads/')), '')
    if not default:
        return {'local_readable': True, 'remote_checked': False, 'state': 'remote-unverifiable'}
    fetched = None
    for _ in range(2):
        fetched = git(root, 'fetch', 'origin', f'+refs/heads/{default}:refs/remotes/origin/{default}')
        if fetched is not None and fetched.returncode == 0:
            break
    if fetched is None or fetched.returncode:
        return {'local_readable': True, 'remote_checked': False, 'state': 'remote-unverifiable'}
    dirty = bool(output(git(root, 'status', '--porcelain', '--untracked-files=all')))
    count = output(git(root, 'rev-list', '--left-right', '--count', f'HEAD...origin/{default}'))
    deepened = 0
    if count and all(int(n) for n in count.split()):
        # A shallow clone can lack the shared commit and look diverged though it is only behind.
        deepened = connect(root, default)
        if deepened:
            count = output(git(root, 'rev-list', '--left-right', '--count', f'HEAD...origin/{default}'))
    switched = False
    if branch != default and not dirty and count and count.split()[0] == '0':
        # A session branch with nothing of its own: read the default branch instead of a stale copy.
        ok, msg = kbgit.switch_to(str(root), branch, default)
        if ok:
            log.info('%s', msg)
            branch, switched = default, True
            count = output(git(root, 'rev-list', '--left-right', '--count', f'HEAD...origin/{default}'))
        else:
            log.info('stays on %s: %s', branch, msg)
    if not count or len(count.split()) != 2:
        result = {'local_readable': True, 'remote_checked': True, 'state': 'history-unverifiable', 'dirty': dirty}
    else:
        ahead, behind = map(int, count.split())
        result = {'local_readable': True, 'remote_checked': True, 'dirty': dirty,
                  'ahead': ahead, 'behind': behind, 'state': 'consistent'}
        if ahead and behind:
            result['state'] = 'diverged'
        elif dirty:
            result['state'] = 'dirty'
        elif branch != default:
            result['state'] = 'non-default-branch'
        elif behind:
            update = git(root, 'merge', '--ff-only', f'origin/{default}')
            result['state'] = 'updated' if update is not None and not update.returncode else 'behind'
        elif ahead:
            result['state'] = 'ahead'
    if switched:
        result['switched_from_branch'] = True
    if deepened:
        result['deepened'] = deepened
    if cache:
        kbentity.private_write(cache, kbentity.encoded({'fingerprint': fingerprint(root), 'result': result}))
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    kbconf.add_log_args(ap)
    ap.add_argument('root'); ap.add_argument('--q', action='append', required=True)
    ap.add_argument('--session', default=os.environ.get('KB_QUERY_SESSION'))
    ap.add_argument('--latest', action='store_true'); ap.add_argument('--entities', action='store_true')
    ap.add_argument('--mode', choices=('L1', 'L2', 'L3', 'L4'), default='L2')
    ap.add_argument('--diagnostic', action='store_true')
    ap.add_argument('--include-secondary', action='store_true',
                    help='rank secondary sources (_kb.json query.secondary) like any other file')
    ap.add_argument('--manifest', help='private candidate navigation JSON outside the library')
    ap.add_argument('--all', action='store_true', help='a block must hold a wording of every keyword (narrows)')
    ap.add_argument('--max-files', type=int, help='source files shown with their blocks (default: by --mode)')
    ap.add_argument('--max-chars', type=int, help='output character budget (default: by --mode)')
    a = ap.parse_args(); kbconf.setup_logging(a.log_level)
    if (a.max_files is not None and a.max_files < 0) or (a.max_chars is not None and a.max_chars < 1):
        ap.error('file budget must be nonnegative and character budget positive; expand when evidence is incomplete')
    kbusage.flush_background(a.root)
    try:
        # exit_code in the event is the code main returns: timed reads it from SystemExit
        with kbusage.timed(a.root, 'kbquery.py', session=a.session, event='query', mode=a.mode, latest=a.latest,
                           entities=a.entities, all=a.all, max_files=a.max_files, max_chars=a.max_chars,
                           q=list(a.q)) as event:
            code = query(a, event)
            if code:
                raise SystemExit(code)
        return code
    except SystemExit as e:
        return e.code


def query(a, event):
    """Run the query, filling the usage event; return the exit code."""
    try:
        cfg = kbconf.load_library(a.root)
        if kbconf.validate(json.loads(Path(cfg["_path"]).read_text())):
            raise ValueError('invalid configured library')
        backend = kbdoctor.select_backend(a.root, registry_valid=True)
        if backend['backend'] != 'local':
            print('BACKEND_LIMITED: use an actually authorized connector if available'); return 3
        start = time.perf_counter()
        freshness = sync(a.root, a.session, a.latest)
        sync_ms = int((time.perf_counter() - start) * 1000)
        if kbusage.enabled(a.root):
            event['commit'] = output(git(a.root, 'rev-parse', '--short=12', 'HEAD')) or None
        event['freshness'] = {'state': freshness.get('state'), 'reused': bool(freshness.get('reused'))}
        # counts only: they tell a real divergence from a shallow clone that lacked the shared commit
        event['freshness'].update({k: freshness[k] for k in ('ahead', 'behind', 'deepened') if k in freshness})
        if a.latest:
            os.environ['KB_INDEX_VERIFY'] = '1'
        if freshness['state'] not in ('consistent', 'updated'):
            print('Freshness: ' + json.dumps(freshness, sort_keys=True))
        # Entities accelerate navigation but never suppress fallback to original materials.
        if a.entities:
            for group in a.q:
                for term in group.split('|'):
                    try:
                        result = kbentity.query(a.root, term)
                        if result['matches']:
                            print('Entity evidence: ' + json.dumps(kbentity.mask_result(result, int(cfg.get('sensitivity', {}).get('keep_last', 4))), ensure_ascii=False))
                    except (OSError, ValueError, KeyError):
                        print('Entity index unavailable; continuing original-file search')
        windows = {'L1': (1, 4000), 'L2': (5, 12000), 'L3': (10, 24000), 'L4': (5, 16000)}
        files, chars = windows[a.mode]
        files = files if a.max_files is None else a.max_files
        chars = chars if a.max_chars is None else a.max_chars
        stats = {}
        try:
            print(kbfind.ask(a.root, a.q, need_all=a.all, entities=a.entities, max_files=files, budget=chars, mode=a.mode,
                             diagnostic=a.diagnostic, manifest=a.manifest, stats=stats,
                             include_secondary=a.include_secondary))
        finally:
            ranked, summaries = stats.pop('ranked', []), stats.pop('summaries', [])
            stats['stages'] = {'sync_ms': sync_ms, **stats.get('stages', {})}
            event.update(stats)
            # the names shown go into the record; the full order stays on this machine, where the answer
            # note looks its basis files up
            event['shown'] = ranked[:files]
            event['ranking'] = kbusage.save_ranking(a.root, a.session, ranked, files, summaries)
        if a.diagnostic:
            print(json.dumps({'backend': backend['backend'], 'freshness': freshness, 'tokens': None}), file=sys.stderr)
        return 0
    except (OSError, ValueError, kbconf.ConfigError):
        log.error('query could not validate local configuration; use authorized fallback or report BACKEND_LIMITED')
        return 3


if __name__ == '__main__':
    sys.exit(main())
