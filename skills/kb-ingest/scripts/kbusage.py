#!/usr/bin/env python3
"""Usage log core: on/off switch, local spool, per-session sequence numbers, timing and notes.

A library turns logging on with "usage_log": {"enabled": true, "branch": "kb-usage-log"} in _kb.json.
While it is off nothing is written and nothing touches the network. Records go to a spool outside the
library working tree (under $XDG_CACHE_HOME/kb-tools/<library hash>/). Recording never raises and never
changes the calling script's exit code or standard output; failures are only logged as warnings.

flush() appends spooled records to usage/YYYY-MM/<session hash>.jsonl on an orphan branch of the
library's origin, built with plumbing commands and a temporary index, so the working tree, HEAD and
the current branch are never touched. A rejected push is rebuilt on the fetched branch and retried
(at most three times, never forced); on success the pushed lines leave the spool.

Every record carries "run", a random ID made once per spool directory, so sequence numbers that
restart in a new spool (another machine or container) stay distinguishable by (session, run, seq).
Lines already present in a log file are not appended again, so a retried push adds no duplicates.
A flush that pushed re-reads the spool once and pushes again if records arrived meanwhile.

note --flush pushes synchronously for at most NOTE_FLUSH_TIMEOUT seconds; when that times out,
fails, finds another flush running, or the last push failed less than RECENT_FAILURE seconds ago,
the push is left to a detached background flush instead.

A record made without a session ID inherits the session hash last used in the same spool when that was
less than SESSION_INHERIT seconds ago (and carries "session_inherited": true), so scripts run without
--session still join the conversation that called them. "host" is the hash of the conversation ID the
host program puts in the environment (HOST_SESSION_VARS), null where there is none: it stays the same
when the scripts of one conversation were given different --session values, a session is not inherited
from another host conversation, and with no session to inherit it serves as the session. With neither
the session is "unknown".

A query record names the source files shown, in rank order ("shown"); the full order goes to a ranking
file next to the spool (RANKING_DIR, at most RANKINGS_KEPT files, never pushed). An answer note may list
its basis files ("basis"); each is recorded with its best rank in the rankings of this conversation,
whether it was shown, and which query ("ranking") that was; rank null means no query found it.

A task event may carry "result" and "request" (the user's words); feedback's ref_seq points to the
answer or task event it reacts to. An answer or task note may hold the feedback on the round before
("feedback": its fields); it is recorded as an event of its own just before the note.

Without fcntl (Windows) recording and pushing are silent no-ops.

Commands:
  kbusage.py note <root> --event answer|feedback|task [--session S] --json '<object>'|- [--flush]
  kbusage.py flush <root> [--timeout SECONDS] [--wait]
  kbusage.py status <root>
"""
import argparse
import contextlib
from datetime import datetime
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time

import kbconf

try:
    import fcntl
except ImportError:   # Windows: no file locks, so usage logging stays off
    fcntl = None

log = logging.getLogger('kbusage')

DEFAULT_BRANCH = 'kb-usage-log'
SPOOL_FILE = 'usage-spool.jsonl'
SEQ_FILE = 'usage-seq.json'
LOCK_FILE = 'usage.lock'
STATUS_FILE = 'usage-status.json'   # last flush result: {"ts", "state", "events", "commit", "error"}
FLUSH_LOCK = 'flush.lock'
FLUSH_LOG = 'flush.log'
FLUSH_LOG_MAX = 256 * 1024   # flush.log is emptied before appending once it is larger than this
RUN_FILE = 'usage-run'
LAST_SESSION_FILE = 'usage-last-session'   # {"session": <hash>, "t": <epoch seconds>}
SESSION_INHERIT = 6 * 3600   # seconds a session hash is inherited by records made without one
HOST_SESSION_VARS = ('CLAUDE_CODE_SESSION_ID',)   # conversation ID set by the program running the scripts
RANKING_DIR = 'rankings'     # one JSON file per query: {"session", "host", "shown", "summaries", "files"}
RANKINGS_KEPT = 30
RUN_RE = re.compile(r'^[0-9a-f]{8}$')
NOTE_FLUSH_TIMEOUT = 3.0     # note --flush: longest synchronous push before an answer
RECENT_FAILURE = 300         # seconds: after a failed push, note --flush goes straight to the background
WAIT_STEP = 0.2
REMOTE_REF = 'refs/kb-usage/remote'
PUSH_TRIES = 3
SESSION_RE = re.compile(r'^(?:[0-9a-f]{16}|unknown)$')
MONTH_RE = re.compile(r'^\d{4}-\d{2}')
MISSING_REF = re.compile(r"couldn't find remote ref", re.I)
NO_OPTION = re.compile(r"unknown option|usage: git fetch", re.I)
COMMON = ('ts', 'library', 'session', 'host', 'run', 'seq', 'event', 'skill', 'skill_version', 'script',
          'script_sha', 'entry', 'elapsed_ms', 'exit_code', 'error')

ANSWER_RESULTS = ('answered', 'partial', 'coverage_incomplete', 'not_found', 'no_search')
FEEDBACK_TYPES = ('source_request', 'correction', 'rephrase', 'followup', 'satisfied', 'revert')
TASK_TYPES = ('fast_intake', 'full_intake', 'consolidate', 'archive', 'lint', 'init',
              'note', 'note_filing', 'chat_ingest', 'person_fill')
OPTIONAL = {
    'answer': ('question', 'searches', 'other_searches', 'final_mode', 'escalated', 'basis', 'basis_files',
               'used_notes', 'used_snapshot', 'conflict', 'ref_seq'),
    'feedback': ('summary',),
    'task': ('files', 'confirm_rounds', 'stopped', 'stop_reason', 'result', 'request',
             'proposed', 'accepted', 'modified', 'rejected', 'conflicts', 'read_full', 'read_part', 'read_name'),
}
TASK_RESULTS = ('delivered', 'partial', 'stopped', 'nothing_to_do')
TASK_COUNTS = ('files', 'confirm_rounds', 'proposed', 'accepted', 'modified', 'rejected', 'conflicts',
               'read_full', 'read_part', 'read_name')


_ENABLED = {}


def config_stamp(root):
    """Cache key for a library's configuration: resolved _kb.json path with its size and mtime."""
    path = os.path.realpath(kbconf.find_kb_json(str(root)))
    try:
        st = os.stat(path)
        return path, (st.st_mtime_ns, st.st_size)
    except OSError:
        return path, None


def enabled(root):
    """{"branch", "label", "timezone"} when the library has usage logging on, else None.

    The answer is cached per process and per configuration file, so validation warnings are
    logged once; editing _kb.json invalidates the cached answer.
    """
    try:
        path, stamp = config_stamp(root)
    except Exception:  # unusable root: evaluate without caching
        return load_enabled(root)
    hit = _ENABLED.get(path)
    if hit is not None and hit[0] == stamp:
        return hit[1]
    conf = load_enabled(root)
    _ENABLED[path] = (stamp, conf)
    return conf


def load_enabled(root):
    try:
        cfg = kbconf.load_library(root)
    except Exception as e:  # unreadable or missing _kb.json means off
        log.debug('usage log off, config unreadable: %s', e)
        return None
    ul = cfg.get('usage_log')
    if not isinstance(ul, dict) or ul.get('enabled') is not True:
        return None
    branch = ul.get('branch', DEFAULT_BRANCH)
    if not kbconf.valid_branch(branch):
        log.warning('usage_log.branch %r is not a valid branch name; usage log off', branch)
        return None
    return {'branch': branch, 'label': cfg.get('label', ''), 'timezone': cfg.get('timezone', 'UTC')}


def session_hash(session):
    if not session:
        return 'unknown'
    return hashlib.sha256(str(session).encode('utf-8')).hexdigest()[:16]


def host_hash():
    """Hash of the conversation ID in the environment, or None."""
    return next((session_hash(os.environ[k]) for k in HOST_SESSION_VARS if os.environ.get(k)), None)


def spool_dir(root):
    base = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache')
    key = hashlib.sha256(os.fsencode(os.path.realpath(root))).hexdigest()[:16]
    return base / 'kb-tools' / key


def add_args(ap):
    ap.add_argument('--session', default=os.environ.get('KB_QUERY_SESSION'),
                    help='session id for the usage log (default: environment variable KB_QUERY_SESSION)')


def add_sub_args(sub):
    """Accept --session after the subcommand too; a value given there overrides the one before it."""
    for sp in sub.choices.values():
        sp.add_argument('--session', default=argparse.SUPPRESS, help=argparse.SUPPRESS)


def library_root(*candidates):
    """Library root directory for the first candidate that leads to a _kb.json, else None.

    A candidate is a library root, a path to its _kb.json, or any path inside the library (searched
    upwards). Empty candidates and paths outside any library are skipped, so a script that cannot find
    a library simply does not record.
    """
    for cand in candidates:
        if not cand:
            continue
        try:
            path = os.path.abspath(os.path.expanduser(str(cand)))
            if os.path.isfile(path) and os.path.basename(path) == kbconf.KB_JSON:
                return os.path.dirname(path)
            here = path if os.path.isdir(path) else os.path.dirname(path)
            while True:
                if os.path.isfile(os.path.join(here, kbconf.KB_JSON)):
                    return here
                parent = os.path.dirname(here)
                if parent == here:
                    break
                here = parent
        except (OSError, ValueError, TypeError):
            continue
    return None


class _ExitCode(SystemExit):
    """Carries a returned exit code through timed() so the event records it."""


def run_logged(root, script, func, /, session=None, **fields):
    """Run func(event) inside timed() and return what it returns.

    Records one "script" event; a non-zero int returned by func is recorded as the exit code, an
    exception or sys.exit() propagates unchanged. Logging problems never change the result.
    """
    flush_background(root)
    ret = None
    try:
        with timed(root, script, session=session, **fields) as event:
            ret = func(event)
            if isinstance(ret, int) and not isinstance(ret, bool) and ret:
                raise _ExitCode(ret)
    except _ExitCode:
        pass
    return ret


def skill_info(script_path):
    """(skill name, skill version, entry) inferred from the script location."""
    real = os.path.realpath(script_path)
    given = os.path.abspath(script_path)
    skill_dir = Path(real).parent.parent
    version = None
    try:
        for line in (skill_dir / 'SKILL.md').read_text(encoding='utf-8').splitlines():
            if line.startswith('Version:'):
                version = line.split(':', 1)[1].strip()
                break
    except OSError:
        pass
    entry = entry_of(given) or entry_of(real) or 'source'
    return skill_dir.name, version, entry


def entry_of(path):
    if '/.agents/' in path:
        return 'codex'
    if '/.claude/' in path:
        return 'claude-code'
    return None


def script_sha(script_path):
    try:
        return hashlib.sha256(Path(script_path).read_bytes()).hexdigest()[:12]
    except OSError:
        return None


def next_seq(folder, session):
    """Next sequence number for a session hash; the caller holds the lock."""
    path = folder / SEQ_FILE
    try:
        seqs = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        seqs = {}
    seqs[session] = int(seqs.get(session, 0)) + 1
    write_atomic(path, json.dumps(seqs))
    return seqs[session]


def run_id(folder):
    """Random ID of this spool directory, made on first use; the caller holds the lock."""
    path = folder / RUN_FILE
    try:
        run = path.read_text(encoding='utf-8').strip()
        if RUN_RE.match(run):
            return run
    except OSError:
        pass
    run = secrets.token_hex(4)
    write_atomic(path, run)
    return run


def session_for(folder, session):
    """(session hash, inherited) for a record; the caller holds the lock.

    A given session is remembered for later records without one; those inherit it for SESSION_INHERIT
    seconds, unless it belongs to another host conversation. Next comes the host conversation itself.
    """
    path = folder / LAST_SESSION_FILE
    host = host_hash()
    if session:
        h = session_hash(session)
        try:
            write_atomic(path, json.dumps({'session': h, 't': int(time.time()), 'host': host}))
        except OSError as e:
            log.debug('last session not saved: %s', e)
        return h, False
    try:
        last = json.loads(path.read_text(encoding='utf-8'))
        h, t = last['session'], last['t']
        same = not host or last.get('host') in (None, host)
        if same and SESSION_RE.match(str(h)) and h != 'unknown' and 0 <= time.time() - t < SESSION_INHERIT:
            return h, True
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        pass
    return host or 'unknown', False


def write_atomic(path, text):
    """Replace a file with text so a crash leaves either the old or the new content."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + '.', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def record(root, event, /, session=None, script_path=None, **fields):
    """Append one record to the spool and return it; None when logging is off or on any error.

    Caller fields that collide with the common fields are dropped: the common values win.
    """
    return write_record(root, event, session, script_path, {}, fields)


def write_record(root, event, session, script_path, own, fields):
    """record() body; own holds common-field values set by this module (timed)."""
    try:
        if fcntl is None:
            log.debug('usage record skipped: no fcntl on this platform')
            return None
        conf = enabled(root)
        if conf is None:
            return None
        script_path = script_path or sys.argv[0]
        skill, version, entry = skill_info(script_path)
        rec = dict.fromkeys(COMMON)
        rec.update(ts=kbconf.now(conf['timezone']).isoformat(timespec='seconds'), library=conf['label'],
                   session=session_hash(session), host=host_hash(), event=event, skill=skill, skill_version=version,
                   script=os.path.basename(script_path), script_sha=script_sha(script_path), entry=entry)
        rec.update(own)
        for k, v in fields.items():
            if k in rec or k == 'script_path':
                log.debug('usage field %r collides with a common field; dropped', k)
                continue
            rec[k] = v
        folder = spool_dir(root)
        folder.mkdir(parents=True, exist_ok=True)
        with open(folder / LOCK_FILE, 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                rec['session'], inherited = session_for(folder, session)
                if inherited:
                    rec['session_inherited'] = True
                rec['run'] = run_id(folder)
                rec['seq'] = next_seq(folder, rec['session'])
                line = json.dumps(rec, ensure_ascii=False) + '\n'
                with open(folder / SPOOL_FILE, 'a', encoding='utf-8') as f:
                    f.write(line)
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
        return rec
    except Exception as e:
        log.warning('usage record skipped: %s', e)
        return None


def save_ranking(root, session, files, shown, summaries=()):
    """Keep the full rank order of one query on this machine; returns its ID, or None when not kept."""
    try:
        if fcntl is None or enabled(root) is None:
            return None
        folder = spool_dir(root) / RANKING_DIR
        folder.mkdir(parents=True, exist_ok=True)
        rid = secrets.token_hex(4)
        write_atomic(folder / f'{time.time_ns()}-{rid}.json', json.dumps(
            {'session': session_hash(session), 'host': host_hash(), 'shown': shown,
             'summaries': list(summaries), 'files': list(files)}, ensure_ascii=False))
        for old in sorted(folder.glob('*.json'))[:-RANKINGS_KEPT]:
            old.unlink(missing_ok=True)
        return rid
    except Exception as e:
        log.warning('ranking not kept: %s', e)
        return None


def rankings(root, session):
    """[(ranking ID, ranking)] of this conversation (same host conversation, else same session), oldest first."""
    host, own, out = host_hash(), session_hash(session), []
    for path in sorted((spool_dir(root) / RANKING_DIR).glob('*.json')):
        try:
            r = json.loads(path.read_text(encoding='utf-8'))
            if (host and r['host'] == host) or (own != 'unknown' and r['session'] == own):
                r['at'] = {f: i for i, f in enumerate(r['files'], 1)}
                out.append((path.stem.split('-')[1], r))
        except (OSError, ValueError, TypeError, KeyError, IndexError) as e:
            log.debug('ranking %s not usable: %s', path.name, e)
    return out


def basis_ranks(root, session, basis):
    """Where the searches of this conversation had each basis file: one record per file.

    kind is "summary", "source" (a file of the library root) or "other" (a folder: notes, entities).
    A source file carries its best rank (shown before not shown, then the smallest), or null.
    """
    kept, out = rankings(root, session), []
    summaries = {f for _, r in kept for f in r['summaries']}
    for name in dict.fromkeys(basis):
        name = name.strip().removeprefix('./')
        row = {'file': name, 'kind': 'summary' if name in summaries else 'other' if '/' in name else 'source'}
        if not os.path.isfile(os.path.join(str(root), name)):
            row['missing'] = True   # not a file of the library: a wrong or shortened name
        if row['kind'] == 'source':
            best = min(((r['at'][name] > r['shown'], r['at'][name], rid) for rid, r in kept if name in r['at']),
                       default=None)
            row.update(rank=best[1] if best else None, shown=bool(best and not best[0]),
                       ranking=best[2] if best else None)
        out.append(row)
    return out


def exit_info(exc):
    """(exit code, error text) for an exception leaving a timed block."""
    if isinstance(exc, SystemExit):
        code = exc.code
        if code is None:
            return 0, None
        if isinstance(code, int):
            return code, None
        return 1, first_line(str(code))
    msg = first_line(str(exc))
    return 1, f'{type(exc).__name__}: {msg}' if msg else type(exc).__name__


def first_line(text):
    lines = text.strip().splitlines()
    return lines[0] if lines else ''


@contextlib.contextmanager
def timed(root, script, /, session=None, script_path=None, event='script', **fields):
    """Time a block and record one event (default "script") on exit; yields a dict for extra fields."""
    extra = dict(fields)
    start = time.perf_counter()
    code, error = 0, None
    try:
        yield extra
    except BaseException as e:
        code, error = exit_info(e)
        raise
    finally:
        own = {'script': script, 'elapsed_ms': int((time.perf_counter() - start) * 1000),
               'exit_code': code, 'error': error}
        write_record(root, event, session, script_path, own, extra)


class FlushError(Exception):
    pass


def result(state, events=0, commit=None, error=None):
    return {'state': state, 'events': events, 'commit': commit, 'error': error}


def read_spool(folder):
    """(records, byte offset) of the complete lines in the spool; bad lines are logged and dropped."""
    path = folder / SPOOL_FILE
    with open(folder / LOCK_FILE, 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            try:
                data = path.read_bytes()
            except FileNotFoundError:
                data = b''
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
    end = data.rfind(b'\n') + 1   # a line still being written stays for the next flush
    records = []
    for n, raw in enumerate(data[:end].splitlines(), 1):
        if not raw.strip():
            continue
        try:
            rec = json.loads(raw.decode('utf-8'))
        except ValueError as e:
            log.warning('spool line %d is not valid JSON; dropped: %s', n, e)
            continue
        if not isinstance(rec, dict) or not SESSION_RE.match(str(rec.get('session'))) \
                or not MONTH_RE.match(str(rec.get('ts'))):
            log.warning('spool line %d lacks a usable ts or session; dropped', n)
            continue
        records.append(rec)
    return records, end


def drop_spool_prefix(folder, offset):
    """Remove the first offset bytes of the spool, keeping lines appended since it was read."""
    path = folder / SPOOL_FILE
    with open(folder / LOCK_FILE, 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            rest = path.read_bytes()[offset:]
            write_atomic(path, rest.decode('utf-8', errors='replace'))
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def group_lines(records):
    """{log path: text to append} in spool order."""
    files = {}
    for rec in records:
        path = f"usage/{rec['ts'][:7]}/{rec['session']}.jsonl"
        files[path] = files.get(path, '') + json.dumps(rec, ensure_ascii=False) + '\n'
    return files


def commit_message(records):
    sessions = sorted({r['session'] for r in records})
    if len(sessions) == 1:
        return f'使用记录：{sessions[0][:8]} {len(records)} 条'
    return f'使用记录：{len(sessions)} 个会话 {len(records)} 条'


class Git:
    """git runner for one flush: every call is bounded by what is left of the overall timeout."""

    def __init__(self, root, deadline):
        self.root, self.deadline = str(root), deadline
        # untranslated messages: a missing remote branch is recognised by its English text
        self.env = dict(os.environ, GIT_TERMINAL_PROMPT='0', LC_ALL='C', LANGUAGE='C')

    def run(self, *args, stdin=None, env=None, check=True):
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise FlushError('timed out')
        cmd = ['git', '-C', self.root, '-c', 'core.quotepath=false', *args]
        log.debug('run: %s', ' '.join(cmd))
        try:
            p = subprocess.run(cmd, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               encoding='utf-8', errors='replace', env={**self.env, **(env or {})},
                               timeout=left)
        except subprocess.TimeoutExpired:
            raise FlushError(f'git {args[0]} timed out') from None
        if check and p.returncode:
            raise FlushError(f"git {args[0]}: {first_line(p.stderr or p.stdout) or 'exit ' + str(p.returncode)}")
        return p


def fetch_branch(g, branch):
    """Fetch the log branch into REMOTE_REF; its commit, or None when the branch does not exist yet.

    A full fetch on purpose: a shallow one would leave an entry in .git/shallow for every flush and mark
    the library clone shallow.
    """
    # --no-write-fetch-head (git 2.29+): this flush runs in the background and must not overwrite
    # .git/FETCH_HEAD under a fetch of the library's own branch; older git rejects the option
    refspec = f'+refs/heads/{branch}:{REMOTE_REF}'
    p = g.run('fetch', '--quiet', '--no-tags', '--no-write-fetch-head', 'origin', refspec, check=False)
    if p.returncode and NO_OPTION.search(p.stderr or ''):
        log.debug('git without --no-write-fetch-head; fetching without it')
        p = g.run('fetch', '--quiet', '--no-tags', 'origin', refspec, check=False)
    if p.returncode == 0:
        return g.run('rev-parse', '--verify', REMOTE_REF + '^{commit}').stdout.strip()
    if MISSING_REF.search(p.stderr or ''):
        g.run('update-ref', '-d', REMOTE_REF, check=False)
        return None
    raise FlushError(f"git fetch: {first_line(p.stderr or p.stdout) or 'exit ' + str(p.returncode)}")


def build_commit(g, parent, files, message, ident, folder):
    """Commit the parent tree plus the appended lines, using a temporary index.

    Lines already in the parent's file are skipped (a retry after a push that reached the remote but
    was reported as failed). Returns None when nothing is left to append.
    """
    fd, index = tempfile.mkstemp(dir=folder, prefix='usage-index.')
    os.close(fd)
    os.unlink(index)   # git creates the index; an empty file is not a valid one
    try:
        env = {'GIT_INDEX_FILE': index}
        if parent:
            g.run('read-tree', parent, env=env)
        added = 0
        for path, text in files.items():
            old = ''
            if parent:
                p = g.run('cat-file', '-p', f'{parent}:{path}', check=False)
                old = p.stdout if p.returncode == 0 else ''
                if old and not old.endswith('\n'):
                    old += '\n'
            have = set(old.splitlines())
            new = [line for line in text.splitlines() if line not in have]
            if len(new) < len(text.splitlines()):
                log.info('%d lines of %s are already on the log branch; not appended again',
                         len(text.splitlines()) - len(new), path)
            if not new:
                continue
            added += len(new)
            text = ''.join(line + '\n' for line in new)
            sha = g.run('hash-object', '-w', '--stdin', stdin=old + text).stdout.strip()
            g.run('update-index', '--add', '--cacheinfo', f'100644,{sha},{path}', env=env)
        if not added:
            return None
        tree = g.run('write-tree', env=env).stdout.strip()
    finally:
        with contextlib.suppress(OSError):
            os.unlink(index)
    name, email = ident
    who = {'GIT_AUTHOR_NAME': name, 'GIT_AUTHOR_EMAIL': email,
           'GIT_COMMITTER_NAME': name, 'GIT_COMMITTER_EMAIL': email}
    args = ['commit-tree', tree, '-m', message] + (['-p', parent] if parent else [])
    return g.run(*args, env=who).stdout.strip()


def write_status(folder, conf, res):
    try:
        ts = kbconf.now(conf['timezone']).isoformat(timespec='seconds')
        write_atomic(folder / STATUS_FILE, json.dumps({'ts': ts, **res}, ensure_ascii=False))
    except OSError as e:
        log.warning('usage status not written: %s', e)


def flush(root, timeout=30.0, wait=False):
    """Push spooled records to the library's log branch; returns {"state", "events", "commit", "error"}.

    state is "pushed", "nothing" (empty spool), "busy" (another flush of this library holds the lock),
    "disabled" or "failed". timeout bounds the whole call; with wait the lock is awaited within it.
    Never raises; failures leave the spool as it was.
    """
    try:
        if fcntl is None:
            log.debug('usage flush skipped: no fcntl on this platform')
            return result('disabled')
        conf = enabled(root)
        if conf is None:
            return result('disabled')
        folder = spool_dir(root)
        if not (folder / SPOOL_FILE).exists():
            return result('nothing')
        deadline = time.monotonic() + timeout
        with open(folder / FLUSH_LOCK, 'a') as lock:
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if not wait or time.monotonic() + WAIT_STEP >= deadline:
                        log.info('another flush of this library is running')
                        return result('busy')
                    time.sleep(WAIT_STEP)
            try:
                res = flush_locked(root, conf, folder, deadline)
                if res['state'] == 'pushed':
                    # records written while pushing (the answer note of a running flush) go now
                    again = flush_locked(root, conf, folder, deadline)
                    if again['state'] == 'pushed':
                        res = result('pushed', res['events'] + again['events'], again['commit'])
                    elif again['state'] == 'failed':
                        res = dict(again, events=res['events'])
                return res
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)
    except Exception as e:
        log.warning('usage flush failed: %s', e)
        return result('failed', error=str(e))


def flush_locked(root, conf, folder, deadline):
    records, offset = read_spool(folder)
    if not records:
        if offset:
            drop_spool_prefix(folder, offset)   # only unusable lines were read
        return result('nothing')
    try:
        import kbgit   # loaded here: plain recording does not need it
        name, email, _ = kbgit.identity(str(root), None)
        g = Git(root, deadline)
        files, message = group_lines(records), commit_message(records)
        for attempt in range(1, PUSH_TRIES + 1):
            parent = fetch_branch(g, conf['branch'])
            commit = build_commit(g, parent, files, message, (name, email), folder)
            if commit is None:   # every line is already on the branch
                commit = parent
                break
            p = g.run('push', '--quiet', 'origin', f"{commit}:refs/heads/{conf['branch']}", check=False)
            if p.returncode == 0:
                break
            msg = first_line(p.stderr or p.stdout) or f'exit {p.returncode}'
            log.info('usage push attempt %d rejected: %s', attempt, msg)
        else:
            raise FlushError(f'push rejected {PUSH_TRIES} times: {msg}')
    except Exception as e:
        log.warning('usage flush failed; records stay in the spool: %s', e)
        res = result('failed', len(records), error=str(e))
        write_status(folder, conf, res)
        return res
    drop_spool_prefix(folder, offset)
    res = result('pushed', len(records), commit)
    write_status(folder, conf, res)
    log.info('usage flush pushed %d records as %s', len(records), commit[:12])
    return res


def spool_has_lines(folder):
    try:
        return (folder / SPOOL_FILE).stat().st_size > 0
    except OSError:
        return False


def recent_failure(folder, conf):
    """True when the last push failed less than RECENT_FAILURE seconds ago."""
    try:
        st = json.loads((folder / STATUS_FILE).read_text(encoding='utf-8'))
        if st.get('state') != 'failed':
            return False
        age = (kbconf.now(conf['timezone']) - datetime.fromisoformat(st['ts'])).total_seconds()
        return 0 <= age < RECENT_FAILURE
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False


_DETACHED = []   # started flushes; held so a running child is not reported as leaked


def flush_background(root, wait=False):
    """Start a detached flush of a non-empty spool and return at once; never raises.

    With wait the detached flush waits for a running flush to finish instead of giving up.
    """
    try:
        if fcntl is None or enabled(root) is None:
            return None
        folder = spool_dir(root)
        if not spool_has_lines(folder):
            return None
        log_path = folder / FLUSH_LOG
        with contextlib.suppress(OSError):
            if log_path.stat().st_size > FLUSH_LOG_MAX:
                log_path.write_bytes(b'')
        cmd = [sys.executable, os.path.abspath(__file__), 'flush', str(root)] + (['--wait'] if wait else [])
        with open(log_path, 'a') as out:
            _DETACHED.append(subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                                              start_new_session=True, close_fds=True))
    except Exception as e:
        log.warning('usage background flush not started: %s', e)
    return None


def note_flush(root):
    """Push after a note without holding up the answer for long; returns how: "sync", "background" or None.

    One synchronous flush capped at NOTE_FLUSH_TIMEOUT; on a timeout, failure or busy lock, or right
    after a failed push, a detached flush (waiting for the lock) takes over.
    """
    try:
        conf = enabled(root)
        if fcntl is None or conf is None:
            return None
        folder = spool_dir(root)
        if recent_failure(folder, conf):
            log.info('last push failed recently; pushing in the background')
            flush_background(root, wait=True)
            return 'background'
        res = flush(root, timeout=NOTE_FLUSH_TIMEOUT)
        if res['state'] in ('pushed', 'nothing', 'disabled') and not (res['state'] == 'pushed'
                                                                       and spool_has_lines(folder)):
            return 'sync'
        log.info('note flush %s; pushing in the background', res['state'])
        flush_background(root, wait=True)
        return 'background'
    except Exception as e:
        log.warning('usage note flush failed: %s', e)
        return None


def positive_int(v):
    return isinstance(v, int) and not isinstance(v, bool) and v > 0


def check_note(event, data):
    """List of problems with a note payload; empty when valid."""
    if not isinstance(data, dict):
        return ['--json must be an object']
    problems = []
    if event != 'feedback' and 'feedback' in data:
        problems = [f'feedback: {p}' for p in check_note('feedback', data['feedback'])]
        data = {k: v for k, v in data.items() if k != 'feedback'}
    required = {'answer': 'result', 'feedback': 'type', 'task': 'task_type'}[event]
    allowed = {required, *OPTIONAL[event]}
    if event == 'feedback':
        allowed.add('ref_seq')
        if not positive_int(data.get('ref_seq')):
            problems.append('ref_seq is required and must be a positive integer')
    for k in data:
        if k not in allowed:
            problems.append(f'unknown field {k!r} for event {event}')
    choices = {'answer': ANSWER_RESULTS, 'feedback': FEEDBACK_TYPES, 'task': TASK_TYPES}[event]
    if data.get(required) not in choices:
        problems.append(f'{required} must be one of: {", ".join(choices)}')
    if event == 'answer' and 'ref_seq' in data and not positive_int(data['ref_seq']):
        problems.append('ref_seq must be a positive integer')
    if event == 'answer' and 'basis' in data and not (
            isinstance(data['basis'], list) and all(isinstance(x, str) and x.strip() for x in data['basis'])):
        problems.append('basis must be a list of file names')
    if event == 'task':
        if 'result' in data and data['result'] not in TASK_RESULTS:
            problems.append(f'result must be one of: {", ".join(TASK_RESULTS)}')
        for k in TASK_COUNTS:
            v = data.get(k)
            if k in data and not (isinstance(v, int) and not isinstance(v, bool) and v >= 0):
                problems.append(f'{k} must be a non-negative integer')
    return problems


def cmd_note(a):
    if enabled(a.root) is None:
        return 0
    try:
        data = json.loads(sys.stdin.read() if a.json == '-' else a.json)
    except (ValueError, OSError) as e:
        print(f'invalid --json: {e}', file=sys.stderr)
        return 2
    problems = check_note(a.event, data)
    if problems:
        for p in problems:
            print(p, file=sys.stderr)
        return 2
    before = data.pop('feedback', None) if a.event != 'feedback' else None
    if a.event == 'answer' and 'basis' in data:
        data['basis'] = basis_ranks(a.root, a.session, data['basis'])
        data.setdefault('basis_files', len(data['basis']))
    notes = ([('feedback', before)] if before else []) + [(a.event, data)]
    recs = [rec for event, fields in notes if (rec := record(a.root, event, session=a.session, **fields))]
    for rec in recs:
        print(json.dumps(rec, ensure_ascii=False))
    if recs and a.flush:
        note_flush(a.root)
    return 0


def cmd_flush(a):
    print(json.dumps(flush(a.root, timeout=a.timeout, wait=a.wait), ensure_ascii=False))
    return 0


def cmd_status(a):
    folder = spool_dir(a.root)
    try:
        with open(folder / SPOOL_FILE, encoding='utf-8') as f:
            count = sum(1 for line in f if line.strip())
    except OSError:
        count = 0
    print(f'usage log: {"on" if enabled(a.root) else "off"}')
    print(f'spooled records: {count}')
    try:
        st = json.loads((folder / STATUS_FILE).read_text(encoding='utf-8'))
        detail = st.get('error') or f'{st.get("events")} records'
        print(f'last push: {st.get("ts")} {st.get("state")} ({detail})')
    except (OSError, ValueError):
        print('last push: never')
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    kbconf.add_log_args(ap)
    sub = ap.add_subparsers(dest='cmd', required=True)
    n = sub.add_parser('note', help='record an answer, feedback or task event')
    n.add_argument('root')
    n.add_argument('--event', required=True, choices=('answer', 'feedback', 'task'))
    n.add_argument('--json', required=True, help="event fields as a JSON object; '-' reads it from standard input; "
                   'an answer or task may hold "feedback": the fields of a feedback event, recorded before it')
    n.add_argument('--flush', action='store_true',
                   help=f'push the spool right after recording (at most {NOTE_FLUSH_TIMEOUT:g} s, then in the background)')
    add_args(n)
    n.set_defaults(func=cmd_note)
    f = sub.add_parser('flush', help='push spooled records to the log branch')
    f.add_argument('root')
    f.add_argument('--timeout', type=float, default=30.0, help='overall time limit in seconds (default 30)')
    f.add_argument('--wait', action='store_true', help='wait (within the time limit) for a running flush to finish')
    f.set_defaults(func=cmd_flush)
    s = sub.add_parser('status', help='show spooled record count and last push')
    s.add_argument('root')
    s.set_defaults(func=cmd_status)
    a = ap.parse_args()
    kbconf.setup_logging(a.log_level)
    return a.func(a)


if __name__ == '__main__':
    sys.exit(main())
