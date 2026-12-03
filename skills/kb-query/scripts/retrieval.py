"""Bounded evidence retrieval with a host-supplied, read-only connector adapter.

The adapter supplies search(terms), tree(), read(path), history(path).
search returns paths (default-branch locators only). tree returns
(entries, complete), entries mapping path to sha and optional semantic tags.
Entries MUST already exclude ignored paths and be scoped to the configured
root plus explicitly allowed entity/note paths. No network or writes here.
A host without Python executes the equivalent reference protocol instead.
"""
from dataclasses import dataclass, field
import unicodedata


class TransientError(OSError):
    """Host marks retryable transport/rate-limit errors; denied access is not retryable."""


class Capabilities:
    def __init__(self, *, read, search=None, tree=None, history=None, extract=None):
        self.operations = dict(read=read, search=search, tree=tree, history=history, extract=extract)

    def __getattr__(self, name):
        operation = self.operations.get(name)
        if not callable(operation):
            def unavailable(*args):
                raise OSError('capability unavailable')
            return unavailable
        return operation


FAMILIES = {
    'person': ('organization', 'roster', 'attendance', 'contacts', 'mail', 'tasks', 'minutes',
               '组织', '人员', '名单', '参会', '通讯', '邮件', '分工', '纪要'),
    'project': ('requirements', 'design', 'minutes', 'tasks', 'risk', 'release', 'decision',
                '需求', '方案', '会议', '任务', '风险', '投产', '决策'),
    'system': ('architecture', 'interface', 'requirements', 'deploy', 'operation', 'incident', 'change',
               '架构', '接口', '需求', '部署', '运行', '故障', '变更'),
}
LIMITS = {'L1': 1, 'L2': 5, 'L3': 10, 'L4': 5}
CHAR_LIMITS = {'L1': 4000, 'L2': 12000, 'L3': 24000, 'L4': 16000}


def norm(text):
    return unicodedata.normalize('NFKC', text).casefold()


@dataclass
class Session:
    # Scope/ref isolation and blob SHA validation prevent stale cross-library reuse.
    cache: dict = field(default_factory=dict)
    identities: dict = field(default_factory=dict)


@dataclass
class Result:
    status: str
    evidence: list
    conflicts: bool
    unread: list
    failures: list
    calls: int
    characters: int
    search_health: str
    history: list = field(default_factory=list)

    @property
    def evidence_status(self):
        if self.conflicts:
            return 'CONFLICTED'
        return {'confirmed': 'VERIFIED', 'limited': 'BACKEND_LIMITED',
                'incomplete': 'INCOMPLETE_COVERAGE',
                'absent-in-scope': 'NOT_FOUND_IN_SEARCHED_SCOPE'}[self.status]

    @property
    def coverage_status(self):
        if self.failures:
            return 'BACKEND_LIMITED'
        if self.unread or self.search_health.endswith('incomplete'):
            return 'INCOMPLETE_COVERAGE'
        return 'SEARCHED_CANDIDATES_ONLY'



def retrieve(adapter, *, scope, ref, entity, attribute, kind='other', aliases=(),
             related=(), links=(), categories=(), level='L2', session=None,
             max_files=None, max_chars=None, required_sources=None, coverage_complete=False):
    """Verify literal synthetic/real facts without logging text or certifying identity.

    adapter.extract(text, forms, attribute) returns exact values only for the
    identified entity (including table headers/conditions); ambiguity must return
    no value. This semantic step belongs to the host, never a global email regex.
    Caller passes ONLY previously verified aliases, relations and source links.
    A result with evidence and unread/failures remains qualified, not complete.
    """
    if level not in LIMITS or (max_chars is not None and max_chars < 1) or (max_files is not None and max_files < 0):
        raise ValueError('invalid retrieval budget or level')
    session = session if session is not None else Session()
    key = (scope, ref, norm(entity))
    prior = session.identities.get(key, {'aliases': (), 'related': (), 'links': ()})
    forms = tuple(dict.fromkeys((entity, *aliases, *prior['aliases'])))
    related = tuple(dict.fromkeys((*related, *prior['related'])))
    links = tuple(dict.fromkeys((*links, *prior['links'])))
    calls, chars, failures = 0, 0, []
    health = 'locators-only'
    def call(name, *args):
        nonlocal calls
        operation = getattr(adapter, name, None)
        if not callable(operation):
            raise OSError('capability unavailable')
        for attempt in range(2):
            calls += 1
            try:
                return operation(*args)
            except TransientError:
                if attempt:
                    raise

    try:
        hits = list(call('search', forms))
        if not hits:
            health = 'empty-untrusted'
    except (OSError, RuntimeError):
        hits, health = [], 'unavailable'
        failures.append('search')
    try:
        entries, complete = call('tree')
    except (OSError, RuntimeError):
        failures.append('tree')
        entries, complete = {p: {} for p in (*links, *hits)}, False
    if not complete:
        health += '-incomplete'
    terms = tuple(map(norm, (*FAMILIES.get(kind, ()), *categories)))
    def rank(path):
        text = norm(path + ' ' + ' '.join(entries[path].get('tags', ())))
        return (path in links, path in hits, any(norm(x) in text for x in forms),
                any(norm(x) in text for x in related), any(t in text for t in terms))
    candidates = sorted((p for p in entries if any(rank(p))), key=lambda p: (rank(p), p), reverse=True)
    # If taxonomy provides no signal, use index navigation rather than scan everything.
    cap = LIMITS[level] if max_files is None else max_files
    char_window = CHAR_LIMITS[level] if max_chars is None else max_chars
    needed = required_sources if required_sources is not None else (1 if level == 'L1' else 2)
    evidence, unread, history = [], [], []
    read_count = 0
    for path in candidates:
        if read_count >= cap and max_files is None:
            # Initial limits are soft. Expand for verification, uncertainty and conflicts.
            cap += LIMITS[level]
        if chars >= char_window and max_chars is None:
            char_window *= 2  # soft context window; expand without changing the evidence semantics
        if read_count >= cap or (max_chars is not None and chars >= max_chars):
            unread.append(path)
            continue
        sha = entries[path].get('sha')
        cache_key = (scope, ref, path, sha)
        try:
            if sha and cache_key in session.cache:
                text = session.cache[cache_key]
            else:
                text = call('read', path)
                if sha:
                    session.cache[cache_key] = text
            read_count += 1
            chars += len(text)  # whole-file transports are counted honestly
            values = adapter.extract(text, forms, attribute)
            for value in values:
                evidence.append({'path': path, 'sha': sha, 'ref': ref, 'value': value})
        except (OSError, RuntimeError):
            failures.append(path)
            continue
        if level == 'L4':
            try:
                history.extend(call('history', path))
            except (OSError, RuntimeError):
                failures.append('history:' + path)
        # L1 can stop at exact evidence; other levels cross-check selected sources.
        if len({e['path'] for e in evidence}) >= needed and len({e['value'] for e in evidence}) == 1 and level == 'L1':
            unread.extend(p for p in candidates if p != path and p not in {e['path'] for e in evidence})
            break
    conflicts = len({e['value'] for e in evidence}) > 1
    if evidence:
        status = 'confirmed'
    elif failures:
        status = 'limited'
    elif unread or not complete or not candidates or not coverage_complete:
        status = 'incomplete'
    else:
        status = 'absent-in-scope'
    if evidence:
        session.identities[key] = {'aliases': tuple(dict.fromkeys((*prior['aliases'], *aliases))),
                                   'related': related, 'links': tuple(dict.fromkeys((*links, *(e['path'] for e in evidence))))}
    return Result(status, evidence, conflicts, unread, failures, calls, chars, health, history)
