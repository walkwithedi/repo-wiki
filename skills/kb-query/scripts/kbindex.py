"""Rebuildable private full-text cache; original files remain authoritative."""
import hashlib
import json
import logging
import os
from pathlib import Path
import sqlite3
import subprocess

SCHEMA = 4
ENTITY_SCHEMA = 1
log = logging.getLogger('kbindex')


def searchfold(text):
    # Preserve the superset of Python re.I Unicode matching, including its four
    # special ASCII-letter equivalents. False positives are verified by kbfind.
    return text.translate(str.maketrans({'İ': 'i', 'ı': 'i', 'ſ': 's', 'K': 'k'})).casefold()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def version(root):
    def git(*args):
        try:
            p = subprocess.run(['git', '-C', str(root), *args], capture_output=True, timeout=15)
            return digest(p.stdout) if not p.returncode else None
        except (OSError, subprocess.TimeoutExpired):
            return None
    return json.dumps([SCHEMA, ENTITY_SCHEMA, git('rev-parse', 'HEAD'),
                       git('status', '--porcelain', '-z', '--untracked-files=all')])


def cache_folder(root, cache=None):
    """The private folder holding root's index; only computed, nothing is created."""
    base = Path(cache) if cache else Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'kb-tools'
    return base.resolve() / digest(os.fsencode(Path(root).resolve()))


def is_warm(root, paths, cache=None):
    """True when this machine already holds an index covering most of paths.

    Read-only: creates no folder or file. A missing, unreadable or older-schema index,
    or one holding fewer than nine in ten of paths, is cold. Building a cold index costs
    many times one direct scan, so a caller expecting few queries scans instead.
    """
    try:
        rootpath = Path(root).resolve()
        folder = cache_folder(rootpath, cache)
        path = folder / 'fulltext.sqlite3'
        if folder == rootpath or rootpath in folder.parents or path.is_symlink() or not path.is_file():
            return False
        db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=1)
        try:
            schema = db.execute("SELECT value FROM metadata WHERE key='schema'").fetchone()
            count = db.execute('SELECT count(*) FROM files').fetchone()[0]
        finally:
            db.close()
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as e:
        log.debug('index state unreadable: %s', e)
        return False
    warm = schema == (str(SCHEMA),) and count > 0 and count >= 0.9 * len(paths)
    log.debug('index %s: %d of %d files', 'warm' if warm else 'cold', count, len(paths))
    return warm


class Index:
    """Hash changed files using inode/size/mtime/ctime as a filesystem version.

    KB_INDEX_VERIFY=1 rehashes every file on weak timestamp filesystems or latest
    requests. Neither HEAD nor mtime alone certifies content freshness.
    Caller supplies an already authorized file scope. No recursive discovery here.
    """
    def __init__(self, root, cache=None):
        self.root = Path(root).resolve()
        self.folder = cache_folder(self.root, cache)
        if self.folder == self.root or self.root in self.folder.parents:
            raise ValueError('index must be outside the library')
        self.folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.folder.chmod(0o700)
        self.path = self.folder / 'fulltext.sqlite3'
        if self.path.is_symlink():
            raise ValueError('index symlink refused')
        self.db = None
        try:
            self._open()
        except sqlite3.OperationalError:
            if self.db:
                self.db.close()
            raise  # busy/unsupported FTS is a fallback condition, never a rebuild reason
        except sqlite3.DatabaseError:
            if self.db:
                self.db.close()
            self.path.unlink(missing_ok=True)
            self._open()

    def _open(self):
        # Reserve with private permissions before sqlite opens the file.
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        self.path.chmod(0o600)
        self.db = sqlite3.connect(self.path, timeout=5)
        self.db.execute('CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT)')
        self.db.execute('CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, hash TEXT, body TEXT)')
        old = self.db.execute("SELECT value FROM metadata WHERE key='schema'").fetchone()
        if old != (str(SCHEMA),):
            self.db.execute('DELETE FROM files')
            self.db.execute('DROP TABLE IF EXISTS search')
        # Unicode trigram handles Chinese and mixed identifiers without word tokenization.
        self.db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(path UNINDEXED, text, tokenize='trigram')")
        self.db.execute('CREATE TABLE IF NOT EXISTS fingerprints (path TEXT PRIMARY KEY, signature TEXT)')
        if old != (str(SCHEMA),):
            self.db.execute('DELETE FROM fingerprints')
        self.db.execute("INSERT OR REPLACE INTO metadata VALUES ('schema', ?)", (str(SCHEMA),))
        self.db.commit()

    def refresh(self, paths):
        changed, seen = 0, set()
        prior = dict(self.db.execute('SELECT path, signature FROM fingerprints'))
        existing = self.db.execute('SELECT rowid, path, hash FROM files').fetchall()
        hashes = {path: digest for _, path, digest in existing}
        rowids = {path: rowid for rowid, path, _ in existing}
        with self.db:
            for path in paths:
                full = Path(path).resolve()
                if self.root not in full.parents or Path(path).is_symlink():
                    raise ValueError('source outside authorized root')
                rel = full.relative_to(self.root).as_posix()
                seen.add(rel)
                st = full.stat()
                signature = json.dumps([st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns])
                if prior.get(rel) == signature and rel in hashes and os.environ.get('KB_INDEX_VERIFY') != '1':
                    continue
                data = full.read_bytes()
                sha = digest(data)
                self.db.execute('INSERT OR REPLACE INTO fingerprints VALUES (?,?)', (rel, signature))
                if hashes.get(rel) == sha:
                    continue
                text = data.decode('utf-8', errors='replace').replace('\r\n', '\n')
                if rel in rowids:
                    self.db.execute('DELETE FROM search WHERE rowid=?', (rowids[rel],))
                self.db.execute('INSERT INTO files VALUES (?,?,?) ON CONFLICT(path) DO UPDATE SET hash=excluded.hash, body=excluded.body', (rel, sha, text))
                rowid = self.db.execute('SELECT rowid FROM files WHERE path=?', (rel,)).fetchone()[0]
                self.db.execute('INSERT INTO search(rowid,path,text) VALUES (?,?,?)', (rowid, rel, searchfold(rel + '\n' + text)))
                changed += 1
            for (rel,) in self.db.execute('SELECT path FROM files').fetchall():
                if rel not in seen:
                    self.db.execute('DELETE FROM fingerprints WHERE path=?', (rel,))
                    self.db.execute('DELETE FROM search WHERE rowid=?', (rowids[rel],))
                    self.db.execute('DELETE FROM files WHERE path=?', (rel,))
                    changed += 1
            self.db.execute("INSERT OR REPLACE INTO metadata VALUES ('version', ?)", (version(self.root),))
        return changed

    def candidates(self, words):
        found = set()
        for word in words:
            if not word:
                continue
            word = searchfold(word)
            # Short terms cannot use trigram. instr is exact and does not interpret SQL wildcards.
            if len(word) < 3:
                rows = self.db.execute('SELECT path FROM search WHERE instr(text,?)>0', (word,))
            else:
                quoted = '"' + word.replace('"', '""') + '"'
                rows = self.db.execute('SELECT path FROM search WHERE search MATCH ?', (quoted,))
            found.update(p for (p,) in rows)
        return found

    def close(self):
        self.db.close()
