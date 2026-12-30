"""Usage logging core: switch, spool, sequence numbers, timing and the note command."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import datetime
import time
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'shared/scripts'
sys.path.insert(0, str(SCRIPTS))
import kbconf
import kbfind
import kbusage


class UsageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / 'lib'
        self.root.mkdir()
        self.env = patch.dict(os.environ, {'XDG_CACHE_HOME': str(self.base / 'cache')})
        self.env.start(); self.addCleanup(self.env.stop)
        os.environ.pop('KB_QUERY_SESSION', None)
        os.environ.pop('CLAUDE_CODE_SESSION_ID', None)

    def raw(self, **extra):
        raw = {'schema': kbconf.SCHEMA, 'label': 'Example', 'timezone': '+08:00'}
        raw.update({k: v for k, v in extra.items() if v is not None})
        return raw

    def write_kb(self, **extra):
        (self.root / '_kb.json').write_text(json.dumps(self.raw(**extra)), encoding='utf-8')

    def spool_lines(self):
        path = kbusage.spool_dir(self.root) / 'usage-spool.jsonl'
        return [json.loads(x) for x in path.read_text(encoding='utf-8').splitlines()]

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(SCRIPTS / 'kbusage.py'), args[0], str(self.root), *args[1:]],
                              capture_output=True, text=True, env=os.environ.copy())

    def test_disabled_writes_nothing(self):
        self.write_kb(usage_log=None)
        self.assertIsNone(kbusage.record(self.root, "query", session="s1", mode="L2"))
        self.assertFalse(kbusage.spool_dir(self.root).exists())

    def test_record_common_fields_and_seq(self):
        self.write_kb(usage_log={"enabled": True})
        a = kbusage.record(self.root, "query", session="s1", mode="L2")
        b = kbusage.record(self.root, "answer", session="s1", result="answered")
        c = kbusage.record(self.root, "query", session="s2")
        self.assertEqual((a["seq"], b["seq"], c["seq"]), (1, 2, 1))
        self.assertEqual(a["session"], kbusage.session_hash("s1"))
        self.assertEqual(len(a["session"]), 16)
        self.assertTrue(a["ts"].endswith("+08:00"))
        for k in ("library", "event", "skill", "skill_version", "script", "script_sha", "entry"):
            self.assertIn(k, a)
        self.assertEqual(len(self.spool_lines()), 3)

    def test_run_id_per_spool(self):
        self.write_kb(usage_log={"enabled": True})
        a = kbusage.record(self.root, "query", session="s1")
        b = kbusage.record(self.root, "query", session="s2")
        self.assertRegex(a["run"], r'^[0-9a-f]{8}$')
        self.assertEqual(a["run"], b["run"])
        self.assertEqual((kbusage.spool_dir(self.root) / 'usage-run').read_text(encoding='utf-8'), a["run"])
        os.environ['XDG_CACHE_HOME'] = str(self.base / 'other-cache')   # a new container: seq restarts
        c = kbusage.record(self.root, "query", session="s1")
        self.assertEqual(c["seq"], 1)
        self.assertNotEqual(c["run"], a["run"])

    def test_no_session_is_unknown(self):
        self.write_kb(usage_log={"enabled": True})
        self.assertEqual(kbusage.record(self.root, "query")["session"], "unknown")

    def test_timed_records_failure_and_reraises(self):
        self.write_kb(usage_log={"enabled": True})
        with self.assertRaises(ValueError):
            with kbusage.timed(self.root, "prep.py", session="s1", subcommand="scan-batch"):
                raise ValueError("bad input\nmore")
        ev = self.spool_lines()[-1]
        self.assertEqual((ev["event"], ev["exit_code"], ev["error"]), ("script", 1, "ValueError: bad input"))
        self.assertEqual(ev["subcommand"], "scan-batch")
        self.assertGreaterEqual(ev["elapsed_ms"], 0)

    def test_timed_systemexit_code(self):
        self.write_kb(usage_log={"enabled": True})
        with self.assertRaises(SystemExit):
            with kbusage.timed(self.root, "package.py"):
                raise SystemExit(5)
        self.assertEqual(self.spool_lines()[-1]["exit_code"], 5)

    def test_timed_success_and_extra_fields(self):
        self.write_kb(usage_log={"enabled": True})
        with kbusage.timed(self.root, "prep.py", session="s1") as extra:
            extra["files"] = 3
        ev = self.spool_lines()[-1]
        self.assertEqual((ev["exit_code"], ev["error"], ev["files"]), (0, None, 3))

    def test_record_error_does_not_raise(self):
        self.write_kb(usage_log={"enabled": True})
        with patch.object(kbusage, "spool_dir", side_effect=OSError("disk full")):
            self.assertIsNone(kbusage.record(self.root, "query"))

    def test_entry_and_skill_inference(self):
        self.write_kb(usage_log={"enabled": True})
        skill = self.base / '.agents' / 'skills' / 'kb-query'
        (skill / 'scripts').mkdir(parents=True)
        (skill / 'SKILL.md').write_text('---\nname: kb-query\nVersion: 9.9.9\n---\n')
        script = skill / 'scripts' / 'x.py'
        script.write_text('print(1)\n')
        rec = kbusage.record(self.root, "query", script_path=str(script))
        self.assertEqual((rec["skill"], rec["skill_version"], rec["entry"]),
                         ("kb-query", "9.9.9", "codex"))
        self.assertEqual(len(rec["script_sha"]), 12)

    def test_note_cli_validates_event_fields(self):
        self.write_kb(usage_log={"enabled": True})
        ok = self.run_cli("note", "--event", "answer", "--session", "s1",
                          "--json", '{"result": "answered", "searches": 2}')
        self.assertEqual(ok.returncode, 0)
        self.assertEqual(json.loads(ok.stdout)["seq"], 1)
        bad = self.run_cli("note", "--event", "answer", "--json", '{"result": "maybe"}')
        self.assertEqual(bad.returncode, 2)
        fb = self.run_cli("note", "--event", "feedback", "--json", '{"type": "correction"}')
        self.assertNotEqual(fb.returncode, 0)
        task = self.run_cli("note", "--event", "task", "--json", '{"task_type": "lint"}')
        self.assertEqual(task.returncode, 0)
        fill = self.run_cli("note", "--event", "task", "--json", '{"task_type": "person_fill"}')
        self.assertEqual(fill.returncode, 0)

    def test_note_task_result_request_and_counts(self):
        self.write_kb(usage_log={"enabled": True})
        ok = self.run_cli("note", "--event", "task", "--session", "s1", "--json",
                          '{"task_type": "consolidate", "result": "partial", "request": "整合", "proposed": 3, '
                          '"accepted": 1, "modified": 1, "rejected": 1, "conflicts": 0}')
        self.assertEqual(ok.returncode, 0, ok.stderr)
        rec = json.loads(ok.stdout)
        self.assertEqual((rec["result"], rec["request"], rec["proposed"]), ("partial", "整合", 3))
        for bad in ('{"task_type": "lint", "result": "done"}', '{"task_type": "lint", "accepted": -1}',
                    '{"task_type": "lint", "files": true}', '{"task_type": "lint", "rejected": "2"}'):
            self.assertEqual(self.run_cli("note", "--event", "task", "--json", bad).returncode, 2, bad)
        fb = self.run_cli("note", "--event", "feedback", "--session", "s1", "--json",
                          '{"ref_seq": 1, "type": "revert", "summary": "改回去"}')
        self.assertEqual(fb.returncode, 0, fb.stderr)

    def test_session_inherited_within_window(self):
        self.write_kb(usage_log={"enabled": True})
        kbusage.record(self.root, "answer", session="s1")
        rec = kbusage.record(self.root, "script")
        self.assertEqual(rec["session"], kbusage.session_hash("s1"))
        self.assertIs(rec["session_inherited"], True)
        self.assertEqual(rec["seq"], 2)
        given = kbusage.record(self.root, "script", session="s2")
        self.assertNotIn("session_inherited", given)
        self.assertEqual(kbusage.record(self.root, "script")["session"], kbusage.session_hash("s2"))
        path = kbusage.spool_dir(self.root) / kbusage.LAST_SESSION_FILE
        last = json.loads(path.read_text(encoding="utf-8"))
        last["t"] -= kbusage.SESSION_INHERIT + 1
        path.write_text(json.dumps(last), encoding="utf-8")
        old = kbusage.record(self.root, "script")
        self.assertEqual(old["session"], "unknown")
        self.assertNotIn("session_inherited", old)

    def test_host_conversation_joins_records(self):
        self.write_kb(usage_log={"enabled": True})
        with patch.dict(os.environ, {'CLAUDE_CODE_SESSION_ID': 'host-1'}):
            first = kbusage.record(self.root, "script")
            given = kbusage.record(self.root, "script", session="s1")
            later = kbusage.record(self.root, "script")
        host = kbusage.session_hash('host-1')
        # no session given or used before: the host conversation is the session
        self.assertEqual((first["session"], first["host"], 'session_inherited' in first), (host, host, False))
        self.assertEqual((given["session"], given["host"]), (kbusage.session_hash("s1"), host))
        self.assertEqual((later["session"], later["session_inherited"]), (kbusage.session_hash("s1"), True))
        with patch.dict(os.environ, {'CLAUDE_CODE_SESSION_ID': 'host-2'}):
            other = kbusage.record(self.root, "script")
        # another host conversation in the same spool does not inherit the session
        self.assertEqual((other["session"], 'session_inherited' in other), (kbusage.session_hash('host-2'), False))
        self.assertIsNone(kbusage.record(self.root, "script")["host"])

    def test_answer_basis_ranks(self):
        self.write_kb(usage_log={"enabled": True})
        for name in ('00_Status-Card.md', 'a.md', 'b.md', 'c.md', 'd.md'):
            (self.root / name).write_text('x', encoding='utf-8')
        first = kbusage.save_ranking(self.root, 's1', ['a.md', 'c.md', 'b.md'], 1, ['00_Status-Card.md'])
        second = kbusage.save_ranking(self.root, 's1', ['d.md', 'x.md', 'b.md'], 1)
        kbusage.save_ranking(self.root, 'someone-else', ['c.md'], 1)
        p = self.run_cli('note', '--event', 'answer', '--session', 's1', '--json', json.dumps(
            {'result': 'answered', 'other_searches': 2,
             'basis': ['00_Status-Card.md', 'a.md', './b.md', 'c.md', 'gone.md', 'notes/n.md', 'a.md']}))
        self.assertEqual(p.returncode, 0, p.stderr)
        rec = self.spool_lines()[-1]
        self.assertEqual((rec['basis_files'], rec['other_searches']), (6, 2))
        rows = {r['file']: r for r in rec['basis']}
        self.assertEqual(rows['00_Status-Card.md'], {'file': '00_Status-Card.md', 'kind': 'summary'})
        self.assertEqual((rows['a.md']['rank'], rows['a.md']['shown'], rows['a.md']['ranking']), (1, True, first))
        self.assertEqual((rows['b.md']['rank'], rows['b.md']['shown']), (3, False))
        self.assertEqual((rows['c.md']['rank'], rows['c.md']['shown']), (2, False))   # not the other conversation's
        self.assertEqual((rows['gone.md']['rank'], rows['gone.md']['missing']), (None, True))
        self.assertEqual((rows['notes/n.md']['kind'], 'rank' in rows['notes/n.md']), ('other', False))
        self.assertNotEqual(first, second)
        bad = self.run_cli('note', '--event', 'answer', '--json', '{"result": "answered", "basis": "a.md"}')
        self.assertEqual(bad.returncode, 2)
        self.assertIn('basis must be a list', bad.stderr)

    def test_rankings_are_capped_and_follow_the_host_conversation(self):
        self.write_kb(usage_log={"enabled": True})
        with patch.object(kbusage, 'RANKINGS_KEPT', 3):
            for i in range(5):
                kbusage.save_ranking(self.root, 's1', [f'{i}.md'], 1)
        self.assertEqual([r['files'] for _, r in kbusage.rankings(self.root, 's1')], [['2.md'], ['3.md'], ['4.md']])
        with patch.dict(os.environ, {'CLAUDE_CODE_SESSION_ID': 'host-1'}):
            kbusage.save_ranking(self.root, 's2', ['z.md'], 1)
            row, = kbusage.basis_ranks(self.root, 'mistyped', ['z.md'])
        self.assertEqual((row['rank'], row['shown']), (1, True))
        self.write_kb()
        self.assertIsNone(kbusage.save_ranking(self.root, 's1', ['a.md'], 1))

    def test_note_cli_reads_json_from_stdin(self):
        self.write_kb(usage_log={"enabled": True})
        text = 'It\'s "the" a\\b\nsecond line'
        payload = json.dumps({"result": "answered", "question": text})
        r = subprocess.run([sys.executable, str(SCRIPTS / 'kbusage.py'), 'note', str(self.root),
                            '--event', 'answer', '--session', 's1', '--json', '-'],
                           input=payload + '\n', capture_output=True, text=True, env=os.environ.copy())
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["question"], text)
        self.assertEqual(self.spool_lines()[-1]["question"], text)
        bad = subprocess.run([sys.executable, str(SCRIPTS / 'kbusage.py'), 'note', str(self.root),
                              '--event', 'answer', '--json', '-'],
                             input='{"result": "it"s"}', capture_output=True, text=True, env=os.environ.copy())
        self.assertEqual(bad.returncode, 2)
        self.assertIn('invalid --json', bad.stderr)

    def test_a_note_carries_the_feedback_on_the_round_before(self):
        self.write_kb(usage_log={"enabled": True})
        feedback = {"ref_seq": 3, "type": "satisfied", "summary": "fine"}
        for event, fields in (("task", {"task_type": "consolidate", "result": "delivered"}),
                              ("answer", {"result": "answered"})):
            with self.subTest(event):
                r = self.run_cli("note", "--event", event, "--session", "s1", "--json",
                                 json.dumps({**fields, "feedback": feedback}))
                self.assertEqual(r.returncode, 0, r.stderr)
                before, note = self.spool_lines()[-2:]
                self.assertEqual((before["event"], before["ref_seq"], before["type"], before["summary"]),
                                 ("feedback", 3, "satisfied", "fine"))
                self.assertEqual((note["event"], note["result"]), (event, fields["result"]))
                self.assertNotIn("feedback", note)
                self.assertEqual([json.loads(ln)["seq"] for ln in r.stdout.splitlines()], [before["seq"], note["seq"]])

    def test_a_note_with_bad_feedback_records_nothing(self):
        self.write_kb(usage_log={"enabled": True})
        for feedback in ({"type": "satisfied"}, {"ref_seq": 1, "type": "nice"}, "satisfied", []):
            r = self.run_cli("note", "--event", "task", "--session", "s1", "--json",
                             json.dumps({"task_type": "lint", "result": "delivered", "feedback": feedback}))
            self.assertEqual(r.returncode, 2, feedback)
        r = self.run_cli("note", "--event", "feedback", "--session", "s1", "--json",
                         json.dumps({"ref_seq": 1, "type": "satisfied", "feedback": {"ref_seq": 1, "type": "satisfied"}}))
        self.assertEqual(r.returncode, 2)
        self.assertFalse((kbusage.spool_dir(self.root) / kbusage.SPOOL_FILE).exists())

    def test_note_cli_disabled_is_silent(self):
        self.write_kb(usage_log=None)
        r = self.run_cli("note", "--event", "answer", "--json", '{"result": "answered"}')
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertFalse(kbusage.spool_dir(self.root).exists())

    def test_status_cli(self):
        self.write_kb(usage_log={"enabled": True})
        kbusage.record(self.root, "query", session="s1")
        r = self.run_cli("status")
        self.assertEqual(r.returncode, 0)
        self.assertIn("1", r.stdout)

    def test_colliding_caller_keys_are_dropped(self):
        self.write_kb(usage_log={"enabled": True})
        rec = kbusage.record(self.root, "query", session="s1", ts="bad", seq=99, library="x",
                             elapsed_ms=5, exit_code=3, error="e", script_sha="z", mode="L2")
        self.assertIsNotNone(rec)
        self.assertNotEqual(rec["ts"], "bad")
        self.assertEqual((rec["seq"], rec["library"], rec["mode"]), (1, "Example", "L2"))
        self.assertEqual((rec["elapsed_ms"], rec["exit_code"], rec["error"]), (None, None, None))
        with kbusage.timed(self.root, "prep.py", session="s1", elapsed_ms=1, ts="bad") as extra:
            extra.update(session="other", script_path="/x/y.py", exit_code=7, error="no",
                         seq=50, script="z.py", files=2)
        ev = self.spool_lines()[-1]
        self.assertEqual((ev["session"], ev["exit_code"], ev["error"], ev["script"], ev["seq"], ev["files"]),
                         (kbusage.session_hash("s1"), 0, None, "prep.py", 2, 2))
        self.assertNotEqual(ev["ts"], "bad")
        self.assertNotIn("script_path", ev)
        rec = kbusage.record(self.root, "query", event="x", session="s1")
        self.assertEqual(rec["event"], "query")
        rec = kbusage.record(self.root, "q", **{"event": "y", "root": "/elsewhere"})
        self.assertEqual(rec["event"], "q")
        with kbusage.timed(self.root, "a.py", script="b.py"):
            pass
        self.assertEqual((self.spool_lines()[-1]["script"], self.spool_lines()[-1]["event"]), ("a.py", "script"))
        with kbusage.timed(self.root, "kbquery.py", session="s1", event="query"):
            pass
        self.assertEqual((self.spool_lines()[-1]["event"], self.spool_lines()[-1]["script"]), ("query", "kbquery.py"))

    def test_seq_file_written_atomically(self):
        self.write_kb(usage_log={"enabled": True})
        kbusage.record(self.root, "query", session="s1")
        real_replace = os.replace
        with patch.object(kbusage.os, "replace", side_effect=OSError("crash")) as rep:
            self.assertIsNone(kbusage.record(self.root, "query", session="s1"))
        rep.assert_called()
        seqs = json.loads((kbusage.spool_dir(self.root) / 'usage-seq.json').read_text())
        self.assertEqual(seqs[kbusage.session_hash("s1")], 1)
        self.assertIs(os.replace, real_replace)
        self.assertEqual(kbusage.record(self.root, "query", session="s1")["seq"], 2)

    def test_enabled_cached_per_root(self):
        self.write_kb(usage_log={"enabled": True}, unknown_key=1)
        with self.assertLogs('kbconf', level='WARNING') as cm:
            kbusage.record(self.root, "query")
            kbusage.record(self.root, "query")
            kbusage.record(self.root, "query")
        self.assertEqual(len(cm.output), 1)

    def test_enabled_cache_follows_config_change(self):
        self.write_kb(usage_log={"enabled": True})
        self.assertIsNotNone(kbusage.enabled(self.root))
        self.write_kb(usage_log={"enabled": False}, padding="x" * 10)
        self.assertIsNone(kbusage.enabled(self.root))

    def test_entry_from_unresolved_path(self):
        self.write_kb(usage_log={"enabled": True})
        src = self.base / 'src' / 'kb-query'
        (src / 'scripts').mkdir(parents=True)
        (src / 'SKILL.md').write_text('---\nname: kb-query\n---\n')
        (src / 'scripts' / 'x.py').write_text('print(1)\n')
        link = self.base / 'repo' / '.claude' / 'skills'
        link.mkdir(parents=True)
        (link / 'kb-query').symlink_to(src, target_is_directory=True)
        rec = kbusage.record(self.root, "query", script_path=str(link / 'kb-query' / 'scripts' / 'x.py'))
        self.assertEqual(rec["entry"], "claude-code")

    def test_validate_usage_log(self):
        self.assertEqual(kbconf.validate(self.raw(usage_log={"enabled": True, "branch": "kb-usage-log"})), [])
        self.assertTrue(kbconf.validate(self.raw(usage_log={"enabled": "yes"})))
        self.assertTrue(kbconf.validate(self.raw(usage_log={"enabled": True, "branch": "a b"})))
        self.assertTrue(kbconf.validate(self.raw(usage_log=[])))



def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], text=True, stderr=subprocess.DEVNULL).strip()


IDENTITY = 'Example <example@users.noreply.github.com>'


class FlushTests(unittest.TestCase):
    """Push to the orphan log branch of a local bare remote; no external network."""
    identity_email = 'example@users.noreply.github.com'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.remote, self.a, self.b = (self.base / x for x in ('remote', 'a', 'b'))
        self.env = patch.dict(os.environ, {'XDG_CACHE_HOME': str(self.base / 'cache'), 'GIT_TERMINAL_PROMPT': '0'})
        self.env.start(); self.addCleanup(self.env.stop)
        os.environ.pop('KB_QUERY_SESSION', None)
        os.environ.pop('CLAUDE_CODE_SESSION_ID', None)
        subprocess.run(['git', 'init', '--bare', '-q', '-b', 'main', str(self.remote)], check=True)
        subprocess.run(['git', 'clone', '-q', str(self.remote), str(self.a)], stderr=subprocess.DEVNULL, check=True)
        git(self.a, 'config', 'user.name', 'Config User'); git(self.a, 'config', 'user.email', 'config@example.com')
        (self.a / 'CLAUDE.md').write_text(f'提交作者用仓库所有者身份：{IDENTITY}\n', encoding='utf-8')
        self.write_kb(self.a, usage_log={"enabled": True, "branch": "kb-usage-log"})
        git(self.a, 'add', '.'); git(self.a, 'commit', '-qm', 'initial'); git(self.a, 'push', '-q', 'origin', 'main')
        subprocess.run(['git', 'clone', '-q', str(self.remote), str(self.b)], stderr=subprocess.DEVNULL, check=True)
        self.month = kbconf.now('+08:00').strftime('%Y-%m')

    def write_kb(self, root, **extra):
        raw = {'schema': kbconf.SCHEMA, 'label': 'Example', 'timezone': '+08:00'}
        raw.update({k: v for k, v in extra.items() if v is not None})
        (root / '_kb.json').write_text(json.dumps(raw), encoding='utf-8')

    def spool_lines(self, root):
        path = kbusage.spool_dir(root) / 'usage-spool.jsonl'
        if not path.exists():
            return []
        return [x for x in path.read_text(encoding='utf-8').splitlines() if x.strip()]

    def remote_file(self, path):
        return git(self.remote, 'show', f'kb-usage-log:{path}')

    def test_flush_creates_orphan_branch_without_touching_worktree(self):
        head, status = git(self.a, "rev-parse", "HEAD"), git(self.a, "status", "--porcelain")
        kbusage.record(self.a, "query", session="s1"); kbusage.record(self.a, "answer", session="s1", result="answered")
        r = kbusage.flush(self.a)
        self.assertEqual((r["state"], r["events"]), ("pushed", 2))
        self.assertEqual(git(self.a, "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.a, "status", "--porcelain"), status)
        self.assertEqual(git(self.a, "symbolic-ref", "--short", "HEAD"), "main")
        files = git(self.remote, "ls-tree", "-r", "--name-only", "kb-usage-log").split()
        self.assertEqual(files, [f"usage/{self.month}/{kbusage.session_hash('s1')}.jsonl"])
        self.assertEqual(git(self.remote, "rev-list", "--count", "kb-usage-log"), "1")
        self.assertEqual(self.spool_lines(self.a), [])
        subject = git(self.remote, "log", "-1", "--format=%s", "kb-usage-log")
        self.assertIn("使用记录：", subject)
        self.assertEqual(subject, f"使用记录：{kbusage.session_hash('s1')[:8]} 2 条")
        self.assertEqual(git(self.remote, "log", "-1", "--format=%ae", "kb-usage-log"), self.identity_email)
        self.assertEqual(git(self.remote, "log", "-1", "--format=%ce", "kb-usage-log"), self.identity_email)
        self.assertEqual(r["commit"], git(self.remote, "rev-parse", "kb-usage-log"))
        st = json.loads((kbusage.spool_dir(self.a) / 'usage-status.json').read_text(encoding='utf-8'))
        self.assertEqual((st["state"], st["events"], st["commit"]), ("pushed", 2, r["commit"]))

    def test_flush_creates_branch_under_translated_git(self):
        os.environ.update(LANGUAGE='zh_CN:zh', LC_ALL='zh_CN.UTF-8', LANG='zh_CN.UTF-8', LC_MESSAGES='zh_CN.UTF-8')
        kbusage.record(self.a, "query", session="s1")
        real = kbusage.subprocess.run
        envs = []

        def spy(cmd, *args, **kwargs):
            envs.append(kwargs.get('env') or {})
            return real(cmd, *args, **kwargs)

        with patch.object(kbusage.subprocess, "run", side_effect=spy):
            self.assertEqual(kbusage.flush(self.a)["state"], "pushed")
        self.assertTrue(envs)
        for env in envs:
            self.assertEqual((env.get('LC_ALL'), env.get('LANGUAGE')), ('C', 'C'))

    def test_flush_appends_to_existing_file(self):
        kbusage.record(self.a, "query", session="s1"); kbusage.record(self.a, "query", session="s1")
        self.assertEqual(kbusage.flush(self.a)["state"], "pushed")
        kbusage.record(self.a, "query", session="s1"); kbusage.record(self.a, "query", session="s1")
        self.assertEqual(kbusage.flush(self.a)["state"], "pushed")
        path = f"usage/{self.month}/{kbusage.session_hash('s1')}.jsonl"
        lines = self.remote_file(path).splitlines()
        self.assertEqual([json.loads(x)["seq"] for x in lines], [1, 2, 3, 4])
        self.assertEqual(git(self.remote, "rev-list", "--count", "kb-usage-log"), "2")

    def test_nothing_to_flush(self):
        r = kbusage.flush(self.a)
        self.assertEqual((r["state"], r["events"], r["commit"]), ("nothing", 0, None))
        with self.assertRaises(subprocess.CalledProcessError):
            git(self.remote, "rev-parse", "--verify", "kb-usage-log")

    def test_flush_leaves_fetch_head_alone(self):
        kbusage.record(self.b, "query", session="s2")
        self.assertEqual(kbusage.flush(self.b)["state"], "pushed")
        git(self.a, "fetch", "-q", "origin", "main")
        fetch_head = self.a / ".git" / "FETCH_HEAD"
        before = fetch_head.read_text(encoding="utf-8")
        kbusage.record(self.a, "query", session="s1")
        self.assertEqual(kbusage.flush(self.a)["state"], "pushed")
        self.assertEqual(fetch_head.read_text(encoding="utf-8"), before)

    def test_flush_fetches_with_git_without_no_write_fetch_head(self):
        kbusage.record(self.b, "query", session="s2")
        kbusage.flush(self.b)
        kbusage.record(self.a, "query", session="s1")
        real = kbusage.Git.run
        calls = []

        def old_git(g, *args, **kwargs):
            if args and args[0] == "fetch":
                calls.append(args)
                if "--no-write-fetch-head" in args:
                    return subprocess.CompletedProcess(args, 129, "", "error: unknown option `no-write-fetch-head'")
            return real(g, *args, **kwargs)

        with patch.object(kbusage.Git, "run", old_git):
            self.assertEqual(kbusage.flush(self.a)["state"], "pushed")
        self.assertEqual(len(calls), 2)
        self.assertNotIn("--no-write-fetch-head", calls[1])
        self.assertEqual(git(self.remote, "rev-list", "--count", "kb-usage-log"), "2")

    def test_multiple_sessions_message(self):
        kbusage.record(self.a, "query", session="s1"); kbusage.record(self.a, "query", session="s2")
        kbusage.record(self.a, "query", session="s2")
        self.assertEqual(kbusage.flush(self.a)["events"], 3)
        self.assertEqual(git(self.remote, "log", "-1", "--format=%s", "kb-usage-log"), "使用记录：2 个会话 3 条")

    def test_concurrent_sessions_both_kept(self):
        kbusage.record(self.a, "query", session="s1"); kbusage.record(self.b, "query", session="s2")
        kbusage.flush(self.a)
        self.assertEqual(kbusage.flush(self.b)["state"], "pushed")
        files = git(self.remote, "ls-tree", "-r", "--name-only", "kb-usage-log").split()
        self.assertEqual(len(files), 2)
        self.assertEqual(git(self.remote, "rev-list", "--count", "kb-usage-log"), "2")

    def test_push_rejected_then_retried(self):
        kbusage.record(self.a, "query", session="s1")
        real = kbusage.subprocess.run
        pushes = []

        def fake(cmd, *args, **kwargs):
            if 'push' in cmd:
                pushes.append(cmd)
                if len(pushes) == 1:
                    return subprocess.CompletedProcess(cmd, 1, '', ' ! [rejected] (fetch first)')
            return real(cmd, *args, **kwargs)

        with patch.object(kbusage.subprocess, "run", side_effect=fake):
            r = kbusage.flush(self.a)
        self.assertEqual((r["state"], len(pushes)), ("pushed", 2))
        self.assertEqual(self.spool_lines(self.a), [])

    def test_push_rejected_three_times_fails(self):
        kbusage.record(self.a, "query", session="s1")
        real = kbusage.subprocess.run
        pushes = []

        def fake(cmd, *args, **kwargs):
            if 'push' in cmd:
                pushes.append(cmd)
                return subprocess.CompletedProcess(cmd, 1, '', ' ! [rejected] (fetch first)')
            return real(cmd, *args, **kwargs)

        with patch.object(kbusage.subprocess, "run", side_effect=fake):
            r = kbusage.flush(self.a)
        self.assertEqual((r["state"], len(pushes)), ("failed", 3))
        self.assertEqual(len(self.spool_lines(self.a)), 1)

    def test_lines_added_during_flush_are_kept(self):
        """The spool is re-read once after a push; lines arriving during the second push stay."""
        kbusage.record(self.a, "query", session="s1")
        real = kbusage.subprocess.run

        def fake(cmd, *args, **kwargs):
            if 'push' in cmd:
                kbusage.record(self.a, "query", session="s1")
            return real(cmd, *args, **kwargs)

        with patch.object(kbusage.subprocess, "run", side_effect=fake):
            self.assertEqual(kbusage.flush(self.a)["events"], 2)
        left = self.spool_lines(self.a)
        self.assertEqual([json.loads(x)["seq"] for x in left], [3])

    def test_flush_unreachable_keeps_spool(self):
        git(self.a, "remote", "set-url", "origin", str(self.base / "missing"))
        kbusage.record(self.a, "query", session="s1")
        r = kbusage.flush(self.a, timeout=5)
        self.assertEqual(r["state"], "failed")
        self.assertTrue(r["error"])
        self.assertEqual(len(self.spool_lines(self.a)), 1)
        st = json.loads((kbusage.spool_dir(self.a) / 'usage-status.json').read_text(encoding='utf-8'))
        self.assertEqual(st["state"], "failed")

    def test_flush_timeout_is_failed(self):
        kbusage.record(self.a, "query", session="s1")
        with patch.object(kbusage.subprocess, "run",
                          side_effect=subprocess.TimeoutExpired(['git'], 1)):
            self.assertEqual(kbusage.flush(self.a, timeout=1)["state"], "failed")
        self.assertEqual(len(self.spool_lines(self.a)), 1)

    def test_corrupt_spool_line_skipped(self):
        kbusage.record(self.a, "query", session="s1")
        with open(kbusage.spool_dir(self.a) / "usage-spool.jsonl", "a") as f:
            f.write('{"ts": "2026-11\n')
        kbusage.record(self.a, "query", session="s1")
        with self.assertLogs('kbusage', level='WARNING'):
            self.assertEqual(kbusage.flush(self.a)["events"], 2)
        self.assertEqual(self.spool_lines(self.a), [])

    def test_flush_disabled_no_git(self):
        self.write_kb(self.a, usage_log=None)
        with patch.object(kbusage.subprocess, "run") as run:
            self.assertEqual(kbusage.flush(self.a)["state"], "disabled")
        run.assert_not_called()
        self.assertFalse(kbusage.spool_dir(self.a).exists())

    def test_flush_busy_lock_returns_busy(self):
        kbusage.record(self.a, "query", session="s1")
        import fcntl
        with open(kbusage.spool_dir(self.a) / 'flush.lock', 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertEqual(kbusage.flush(self.a)["state"], "busy")
            start = time.monotonic()
            self.assertEqual(kbusage.flush(self.a, timeout=0.6, wait=True)["state"], "busy")
            self.assertGreaterEqual(time.monotonic() - start, 0.3)
        self.assertEqual(len(self.spool_lines(self.a)), 1)
        self.assertEqual(kbusage.flush(self.a, wait=True)["state"], "pushed")

    def hold_flush_lock(self, root, seconds):
        """Hold the flush lock of root in a child process; returns once the lock is taken."""
        folder = kbusage.spool_dir(root)
        code = ('import fcntl, sys, time\n'
                'f = open(sys.argv[1], "a"); fcntl.flock(f, fcntl.LOCK_EX)\n'
                'print("held", flush=True); time.sleep(float(sys.argv[2]))\n')
        p = subprocess.Popen([sys.executable, '-c', code, str(folder / 'flush.lock'), str(seconds)],
                             stdout=subprocess.PIPE, text=True)
        self.addCleanup(p.stdout.close)
        self.addCleanup(p.wait)
        self.assertEqual(p.stdout.readline().strip(), "held")
        return p

    def wait_spool_empty(self, root, limit=30):
        deadline = time.monotonic() + limit
        while time.monotonic() < deadline and self.spool_lines(root):
            time.sleep(0.1)
        return self.spool_lines(root)

    def test_note_flush_sync(self):
        kbusage.record(self.a, "answer", session="s1", result="answered")
        with patch.object(kbusage, "flush_background") as bg:
            self.assertEqual(kbusage.note_flush(self.a), "sync")
        bg.assert_not_called()
        self.assertEqual(self.spool_lines(self.a), [])

    def test_note_flush_caps_sync_attempt_at_three_seconds(self):
        kbusage.record(self.a, "answer", session="s1", result="answered")
        timeouts = []
        real = kbusage.flush

        def spy(root, timeout=30.0, wait=False):
            timeouts.append(timeout)
            return real(root, timeout=timeout, wait=wait)

        with patch.object(kbusage, "flush", side_effect=spy), \
                patch.object(kbusage, "flush_background") as bg:
            kbusage.note_flush(self.a)
        self.assertEqual(timeouts, [3.0])
        bg.assert_not_called()

    def test_note_flush_timeout_goes_background(self):
        kbusage.record(self.a, "answer", session="s1", result="answered")
        real = kbusage.subprocess.run

        def slow(cmd, *args, **kwargs):
            if 'fetch' in cmd:
                raise subprocess.TimeoutExpired(cmd, kwargs.get('timeout'))
            return real(cmd, *args, **kwargs)

        with patch.object(kbusage.subprocess, "run", side_effect=slow), \
                patch.object(kbusage, "flush_background") as bg:
            start = time.monotonic()
            self.assertEqual(kbusage.note_flush(self.a), "background")
            self.assertLess(time.monotonic() - start, 3.5)
        bg.assert_called_once_with(self.a, wait=True)
        self.assertEqual(len(self.spool_lines(self.a)), 1)

    def test_note_flush_failure_goes_background(self):
        git(self.a, "remote", "set-url", "origin", str(self.base / "missing"))
        kbusage.record(self.a, "answer", session="s1", result="answered")
        with patch.object(kbusage, "flush_background") as bg:
            self.assertEqual(kbusage.note_flush(self.a), "background")
        bg.assert_called_once_with(self.a, wait=True)

    def test_note_flush_busy_lock_waits_in_background(self):
        kbusage.record(self.a, "answer", session="s1", result="answered")
        holder = self.hold_flush_lock(self.a, 1.5)
        start = time.monotonic()
        self.assertEqual(kbusage.note_flush(self.a), "background")
        self.assertLess(time.monotonic() - start, 1)
        self.assertEqual(self.wait_spool_empty(self.a), [])   # the detached flush waited for the lock
        holder.wait()
        path = f"usage/{self.month}/{kbusage.session_hash('s1')}.jsonl"
        self.assertEqual(len(self.remote_file(path).splitlines()), 1)

    def write_status(self, root, state, age):
        ts = (kbconf.now('+08:00') - datetime.timedelta(seconds=age)).isoformat(timespec='seconds')
        (kbusage.spool_dir(root) / 'usage-status.json').write_text(
            json.dumps({'ts': ts, 'state': state, 'events': 1, 'commit': None, 'error': 'x'}), encoding='utf-8')

    def test_note_flush_after_recent_failure_skips_sync(self):
        kbusage.record(self.a, "answer", session="s1", result="answered")
        self.write_status(self.a, 'failed', 60)
        with patch.object(kbusage, "flush") as fl, patch.object(kbusage, "flush_background") as bg:
            self.assertEqual(kbusage.note_flush(self.a), "background")
        fl.assert_not_called()
        bg.assert_called_once_with(self.a, wait=True)

    def test_note_flush_after_old_failure_tries_sync(self):
        kbusage.record(self.a, "answer", session="s1", result="answered")
        self.write_status(self.a, 'failed', 600)
        with patch.object(kbusage, "flush_background") as bg:
            self.assertEqual(kbusage.note_flush(self.a), "sync")
        bg.assert_not_called()
        self.write_status(self.a, 'pushed', 10)
        kbusage.record(self.a, "answer", session="s1", result="answered")
        with patch.object(kbusage, "flush_background") as bg:
            self.assertEqual(kbusage.note_flush(self.a), "sync")
        self.assertEqual(self.spool_lines(self.a), [])

    def test_flush_pushes_again_for_records_written_meanwhile(self):
        kbusage.record(self.a, "query", session="s1")
        real = kbusage.subprocess.run
        pushes = []

        def fake(cmd, *args, **kwargs):
            if 'push' in cmd:
                pushes.append(cmd)
                if len(pushes) == 1:   # the answer note arrives while the first push runs
                    kbusage.record(self.a, "answer", session="s1", result="answered")
            return real(cmd, *args, **kwargs)

        with patch.object(kbusage.subprocess, "run", side_effect=fake):
            r = kbusage.flush(self.a)
        self.assertEqual((r["state"], r["events"], len(pushes)), ("pushed", 2, 2))
        self.assertEqual(self.spool_lines(self.a), [])
        path = f"usage/{self.month}/{kbusage.session_hash('s1')}.jsonl"
        self.assertEqual([json.loads(x)["event"] for x in self.remote_file(path).splitlines()], ["query", "answer"])
        self.assertEqual(r["commit"], git(self.remote, "rev-parse", "kb-usage-log"))

    def test_retry_after_lost_push_report_adds_no_duplicates(self):
        kbusage.record(self.a, "query", session="s1")
        real = kbusage.subprocess.run
        pushes = []

        def fake(cmd, *args, **kwargs):
            p = real(cmd, *args, **kwargs)
            if 'push' in cmd:
                pushes.append(cmd)
                if len(pushes) == 1:   # reached the remote, but reported as failed
                    return subprocess.CompletedProcess(cmd, 1, '', 'fatal: the remote end hung up')
            return p

        with patch.object(kbusage.subprocess, "run", side_effect=fake):
            r = kbusage.flush(self.a)
        self.assertEqual((r["state"], len(pushes)), ("pushed", 1))
        path = f"usage/{self.month}/{kbusage.session_hash('s1')}.jsonl"
        self.assertEqual(len(self.remote_file(path).splitlines()), 1)
        self.assertEqual(git(self.remote, "rev-list", "--count", "kb-usage-log"), "1")
        self.assertEqual(self.spool_lines(self.a), [])

    def test_flush_appends_across_clones(self):
        for i, root in enumerate((self.a, self.b, self.a, self.b)):
            kbusage.record(root, "query", session="s1", n=i)
            self.assertEqual(kbusage.flush(root)["state"], "pushed")
        self.assertEqual(git(self.remote, "rev-list", "--count", "kb-usage-log"), "4")
        path = f"usage/{self.month}/{kbusage.session_hash('s1')}.jsonl"
        self.assertEqual([json.loads(x)["n"] for x in self.remote_file(path).splitlines()], [0, 1, 2, 3])
        subprocess.run(['git', '-C', str(self.remote), 'fsck', '--no-progress'], check=True,
                       capture_output=True)
        self.assertEqual(git(self.a, "rev-list", "--count", "main"), "1")   # main history untouched
        self.assertEqual(git(self.a, "status", "--porcelain"), "")

    def test_flush_keeps_clone_full(self):
        """Repeated flushes never make the library clone shallow."""
        for _ in range(5):
            kbusage.record(self.a, "query", session="s1")
            self.assertEqual(kbusage.flush(self.a)["state"], "pushed")
        self.assertEqual(git(self.a, "rev-parse", "--is-shallow-repository"), "false")
        self.assertFalse((self.a / '.git' / 'shallow').exists())
        self.assertEqual(git(self.remote, "rev-list", "--count", "kb-usage-log"), "5")

    def test_flush_log_is_capped(self):
        kbusage.record(self.a, "query", session="s1")
        log_path = kbusage.spool_dir(self.a) / 'flush.log'
        log_path.write_bytes(b'x' * (kbusage.FLUSH_LOG_MAX + 1))
        with patch.object(kbusage.subprocess, "Popen"):
            kbusage.flush_background(self.a)
        self.assertEqual(log_path.stat().st_size, 0)
        log_path.write_bytes(b'x' * 100)
        with patch.object(kbusage.subprocess, "Popen"):
            kbusage.flush_background(self.a)
        self.assertEqual(log_path.stat().st_size, 100)

    def test_flush_background_returns_immediately(self):
        kbusage.record(self.a, "query", session="s1")
        start = time.monotonic()
        self.assertIsNone(kbusage.flush_background(self.a))
        self.assertLess(time.monotonic() - start, 1)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and self.spool_lines(self.a):
            time.sleep(0.1)
        self.assertEqual(self.spool_lines(self.a), [])
        self.assertTrue(git(self.remote, "rev-parse", "--verify", "kb-usage-log"))
        self.assertTrue((kbusage.spool_dir(self.a) / 'flush.log').exists())

    def test_flush_background_empty_spool_starts_nothing(self):
        with patch.object(kbusage.subprocess, "Popen") as popen:
            kbusage.flush_background(self.a)
        popen.assert_not_called()

    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(SCRIPTS / 'kbusage.py'), *args],
                              capture_output=True, text=True, env=os.environ.copy())

    def test_flush_cli_and_note_flush(self):
        r = self.run_cli("note", str(self.a), "--event", "answer", "--session", "s1",
                         "--json", '{"result": "answered"}', "--flush")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["seq"], 1)
        self.assertEqual(self.spool_lines(self.a), [])
        kbusage.record(self.a, "query", session="s1")
        r = self.run_cli("flush", str(self.a))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["state"], "pushed")
        self.assertEqual(git(self.remote, "rev-list", "--count", "kb-usage-log"), "2")
        st = self.run_cli("status", str(self.a))
        self.assertIn("pushed", st.stdout)


class QueryEventTests(unittest.TestCase):
    """kbquery.py records one "query" event; a minimal local git library with a bare remote."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.remote, self.root = self.base / 'remote', self.base / 'lib'
        self.env = patch.dict(os.environ, {'XDG_CACHE_HOME': str(self.base / 'cache'), 'GIT_TERMINAL_PROMPT': '0'})
        self.env.start(); self.addCleanup(self.env.stop)
        os.environ.pop('KB_QUERY_SESSION', None)
        os.environ.pop('CLAUDE_CODE_SESSION_ID', None)
        subprocess.run(['git', 'init', '--bare', '-q', '-b', 'main', str(self.remote)], check=True)
        subprocess.run(['git', 'clone', '-q', str(self.remote), str(self.root)], stderr=subprocess.DEVNULL, check=True)
        git(self.root, 'config', 'user.name', 'Example'); git(self.root, 'config', 'user.email', 'example@example.com')
        self.write_kb(usage_log={"enabled": True})
        self.write('00_Status-Card.md', '# Current\n\n项目负责人：张三。\n')
        self.write('01_File-Index.md', '# Index\n\n示例项目_纪要.md 张三\n')
        self.write('示例项目_纪要.md', '# 纪要\n\n张三负责示例项目的排期。\n')
        self.write('示例项目_方案.md', '# 方案\n\n张三提出了第二版方案。\n')
        self.commit_all()

    def write(self, name, text):
        (self.root / name).write_text(text, encoding='utf-8')

    def write_kb(self, **extra):
        raw = {'schema': kbconf.SCHEMA, 'label': 'Example', 'timezone': '+08:00'}
        raw.update({k: v for k, v in extra.items() if v is not None})
        self.write('_kb.json', json.dumps(raw))

    def commit_all(self):
        git(self.root, 'add', '.'); git(self.root, 'commit', '-qm', 'update'); git(self.root, 'push', '-q', 'origin', 'main')

    def run_query(self, *args):
        return subprocess.run([sys.executable, str(SCRIPTS / 'kbquery.py'), str(self.root), *args],
                              capture_output=True, text=True, env=os.environ.copy())

    def events(self):
        path = kbusage.spool_dir(self.root) / 'usage-spool.jsonl'
        if not path.exists():
            return []
        return [json.loads(x) for x in path.read_text(encoding='utf-8').splitlines() if x.strip()]

    def test_query_event_matches_output(self):
        out = self.run_query('--q', '张三', '--mode', 'L2', '--session', 's1')
        self.assertEqual(out.returncode, 0, out.stderr)
        ev = self.events()[-1]
        self.assertEqual((ev['event'], ev['mode'], ev['q'], ev['exit_code']), ('query', 'L2', ['张三'], 0))
        self.assertEqual(ev['script'], 'kbquery.py')
        self.assertEqual(ev['session'], kbusage.session_hash('s1'))
        # output_chars is the length of the text ask() returned (trailing newline included)
        text = kbfind.ask(self.root, ['张三'], mode='L2')
        self.assertEqual(ev['output_chars'], len(text))
        self.assertIn(text, out.stdout)
        self.assertEqual((ev['sources_searched'], ev['sources_hit'], ev['sources_shown']), (2, 2, 2))
        self.assertFalse(ev['truncated_files'])
        self.assertFalse(ev['truncated_chars'])
        self.assertEqual(ev['freshness']['state'], 'consistent')
        self.assertEqual(ev['summary_hits'], {'status_card': 1, 'index': 1})
        self.assertEqual((ev['latest'], ev['entities']), (False, False))

    def test_query_event_holds_what_a_review_needs(self):
        self.write('示例项目_计划.md', '# 计划\n\n排期见附件。\n'); self.commit_all()
        self.run_query('--q', '张三', '--q', '排期', '--max-files', '2', '--session', 's1')
        ev = self.events()[-1]
        self.assertEqual(ev['shown'][0], '示例项目_纪要.md')   # holds both keywords
        self.assertEqual((len(ev['shown']), ev['sources_shown'], ev['sources_hit']), (2, 2, 3))
        self.assertEqual((ev['group_hits'], ev['shown_named']), ([2, 2], 0))
        self.assertEqual(set(ev['stages']), {'sync_ms', 'summary_ms', 'scan_ms', 'rank_ms', 'output_ms'})
        self.assertTrue(all(isinstance(v, int) and v >= 0 for v in ev['stages'].values()))
        self.assertLessEqual(sum(ev['stages'].values()), ev['elapsed_ms'] + 5)
        head = subprocess.run(['git', '-C', str(self.root), 'rev-parse', 'HEAD'], capture_output=True, text=True)
        self.assertEqual(ev['commit'], head.stdout.strip()[:12])
        self.assertGreaterEqual(ev['cpus'], 1)
        self.assertNotIn('ranked', ev); self.assertNotIn('summaries', ev)
        (rid, ranking), = kbusage.rankings(self.root, 's1')
        self.assertEqual((rid, len(ranking['files']), ranking['shown']), (ev['ranking'], 3, 2))
        self.assertIn('00_Status-Card.md', ranking['summaries'])

    @unittest.skipIf(os.name == 'nt', 'closed pipes are reported differently there')
    def test_query_whose_reader_stops_early_is_no_failure(self):
        r, w = os.pipe()
        os.close(r)
        try:
            p = subprocess.run([sys.executable, str(SCRIPTS / 'kbquery.py'), str(self.root), '--q', '张三',
                                '--session', 's1'], stdout=w, stderr=subprocess.PIPE, text=True)
        finally:
            os.close(w)
        self.assertEqual(p.returncode, 0, p.stderr)
        ev = self.events()[-1]
        self.assertEqual((ev['exit_code'], ev['error'], ev['sources_hit']), (0, None, 2))

    def test_query_truncation_flags(self):
        for i in range(5):
            self.write(f'示例项目_附件{i}.md', f'# 附件\n\n张三提交了附件{i}。\n')
        self.commit_all()
        self.run_query('--q', '张三', '--mode', 'L2', '--session', 's1')
        ev = self.events()[-1]
        self.assertEqual((ev['sources_hit'], ev['sources_shown']), (7, 5))
        self.assertTrue(ev['truncated_files'])
        self.run_query('--q', '张三', '--mode', 'L1', '--session', 's1')
        l1 = self.events()[-1]
        self.assertEqual(l1['index'], 'skipped')
        self.assertEqual(l1['sources_hit'], 0)

    def test_query_flags_pass_through_and_are_logged(self):
        for i in range(5):
            self.write(f'示例项目_附件{i}.md', f'# 附件\n\n张三提交了附件{i}。\n')
        self.commit_all()
        out = self.run_query('--q', '张三', '--max-files', '7', '--max-chars', '30000', '--session', 's1')
        self.assertEqual(out.returncode, 0, out.stderr)
        ev = self.events()[-1]
        self.assertEqual((ev['all'], ev['max_files'], ev['max_chars']), (False, 7, 30000))
        self.assertEqual((ev['sources_hit'], ev['sources_shown']), (7, 7))
        self.assertFalse(ev['truncated_files'])
        out = self.run_query('--q', '张三', '--q', '排期', '--all', '--session', 's1')
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('match: every keyword in one block', out.stdout)
        ev = self.events()[-1]
        self.assertEqual((ev['all'], ev['max_files'], ev['max_chars']), (True, None, None))
        self.assertEqual(ev['sources_hit'], 1)
        for bad in (('--max-files', '-1'), ('--max-chars', '0')):
            p = self.run_query('--q', '张三', *bad)
            self.assertEqual(p.returncode, 2)
            self.assertIn('character budget positive', p.stderr)
        self.assertFalse([e for e in self.events() if e.get('max_files') == -1 or e.get('max_chars') == 0])

    def test_ask_without_stats_unchanged(self):
        stats = {}
        self.assertEqual(kbfind.ask(self.root, ['张三']), kbfind.ask(self.root, ['张三'], stats=stats))
        self.assertEqual(stats['output_chars'], len(kbfind.ask(self.root, ['张三'])))
        for key in ('added_wordings', 'summary_hits', 'sources_searched', 'sources_hit', 'sources_shown',
                    'truncated_files', 'truncated_chars', 'omitted_blocks', 'metadata_omitted',
                    'output_chars', 'index', 'notes_hits', 'entity_hits'):
            self.assertIn(key, stats)

    def test_budget_truncation_flag(self):
        self.write('示例项目_长文.md', '# 长文\n\n张三' + '很长的内容' * 400 + '\n')
        self.commit_all()
        text_stats = {}
        kbfind.ask(self.root, ['张三'], budget=300, stats=text_stats)
        self.assertTrue(text_stats['truncated_chars'])
        self.assertGreater(text_stats['omitted_blocks'], 0)

    def test_query_unaffected_when_remote_down(self):
        self.write_kb()   # logging off: baseline for the same query
        self.commit_all()
        t = time.monotonic(); self.run_query('--q', '张三', '--session', 's1'); baseline = time.monotonic() - t
        self.write_kb(usage_log={"enabled": True}); self.commit_all()
        git(self.root, 'remote', 'set-url', 'origin', str(self.base / 'missing'))
        t = time.monotonic(); r = self.run_query('--q', '张三', '--session', 's2')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertLess(time.monotonic() - t, baseline + 2)
        self.assertEqual(self.events()[-1]['event'], 'query')

    def test_query_disabled_library_no_spool(self):
        self.write_kb(); self.commit_all()
        r = self.run_query('--q', '张三', '--session', 's1')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(kbusage.spool_dir(self.root).exists())

    def test_config_error_recorded_with_exit_code_3(self):
        raw = {'schema': kbconf.SCHEMA, 'label': 'Example', 'timezone': '+08:00', 'usage_log': {'enabled': True},
               'unknown_key': 1}
        self.write('_kb.json', json.dumps(raw))
        r = self.run_query('--q', '张三', '--session', 's1')
        self.assertEqual(r.returncode, 3)
        ev = self.events()[-1]
        self.assertEqual((ev['event'], ev['exit_code']), ('query', 3))


SKILLS = Path(__file__).resolve().parents[1] / 'skills'
SPEC = "# 00 规范（v1.0）\n\n一、表A　分区与议题\n\n01　汇总：状态卡、索引。\n02　示例分区：示例议题、会议纪要。\n03　兜底分区：其他。\n"


class ScriptEventTests(unittest.TestCase):
    """Write-side scripts record one "script" event and keep their output and exit code."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / 'lib'
        self.work = self.base / 'work'
        self.work.mkdir()
        patcher = patch.dict(os.environ, {'XDG_CACHE_HOME': str(self.base / 'cache')})
        patcher.start(); self.addCleanup(patcher.stop)
        os.environ.pop('KB_QUERY_SESSION', None)
        os.environ.pop('CLAUDE_CODE_SESSION_ID', None)
        self.env = dict(os.environ)
        self.write_kb(True)
        (self.root / '_kb-params.md').write_text('# 参数\n', encoding='utf-8')
        (self.root / '00_规范.md').write_text(SPEC, encoding='utf-8')
        (self.root / '02_示例议题_纪要_例会.md').write_text(
            '---\n分区: "02"\n议题: "示例议题"\n文档日期: 2026-09-01\n---\n\n正文。\n', encoding='utf-8')

    def write_kb(self, usage):
        raw = {'schema': 1, 'label': '示例库', 'language': 'zh', 'timezone': '+08:00', 'metadata': 'yaml',
               'partitions': {'max': 3, 'topic_start': 2, 'fallback': '03'},
               'names': {'spec': '00_规范.md', 'status_card': '00_状态卡.md', 'index': '01_索引.md',
                         'entities_dir': '实体', 'notes_dir': '随手记'}}
        if usage:
            raw['usage_log'] = {'enabled': True}
        self.root.mkdir(exist_ok=True)
        (self.root / '_kb.json').write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')

    def run_script(self, skill, name, *args):
        return subprocess.run([sys.executable, str(SKILLS / skill / 'scripts' / name), *map(str, args)],
                              capture_output=True, text=True, encoding='utf-8', env=self.env)

    def events(self):
        path = kbusage.spool_dir(self.root) / 'usage-spool.jsonl'
        if not path.exists():
            return []
        return [json.loads(x) for x in path.read_text(encoding='utf-8').splitlines()]

    def last(self):
        return self.events()[-1]

    def same_without_logging(self, skill, name, *args):
        """Run once with logging on and once off: the exit code and both streams must match."""
        on = self.run_script(skill, name, *args)
        self.write_kb(False)
        off = self.run_script(skill, name, *args)
        self.write_kb(True)
        self.assertEqual((on.returncode, on.stdout), (off.returncode, off.stdout))
        return on

    def test_lint_event_and_same_output(self):
        r = self.same_without_logging('kb-ingest', 'lint.py', self.root, '--work', self.work, '--all',
                                      '--session', 's1')
        self.assertEqual(r.returncode, 0, r.stderr)
        ev = self.last()
        self.assertEqual((ev['event'], ev['script'], ev['exit_code'], ev['skill']), ('script', 'lint.py', 0, 'kb-ingest'))
        self.assertEqual(ev['session'], kbusage.session_hash('s1'))
        self.assertGreaterEqual(ev['elapsed_ms'], 0)

    def test_lint_refusal_exit_code_recorded(self):
        inside = self.root / 'work'
        r = self.same_without_logging('kb-ingest', 'lint.py', self.root, '--work', inside, '--session', 's1')
        self.assertEqual(r.returncode, 2)
        self.assertEqual((self.last()['script'], self.last()['exit_code']), ('lint.py', 2))

    def test_disabled_library_records_nothing(self):
        self.write_kb(False)
        r = self.run_script('kb-ingest', 'lint.py', self.root, '--work', self.work, '--session', 's1')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(kbusage.spool_dir(self.root).exists())

    def test_session_from_environment(self):
        self.env['KB_QUERY_SESSION'] = 'from-env'
        self.run_script('kb-ingest', 'lint.py', self.root, '--work', self.work)
        self.assertEqual(self.last()['session'], kbusage.session_hash('from-env'))

    def test_note_save_event(self):
        body = self.base / 'note.txt'
        body.write_text('张三周五前发方案。\n', encoding='utf-8')
        r = self.run_script('kb-note', 'note.py', '--session', 's1', 'save', self.root, '--topic', '示例', '--body', body)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        ev = self.last()
        self.assertEqual((ev['script'], ev['subcommand'], ev['exit_code'], ev['files'], ev['ok'], ev['failed']),
                         ('note.py', 'save', 0, 1, 1, 0))
        self.assertEqual(ev['skill'], 'kb-note')

    def test_note_refusal_exit_code_and_output(self):
        body = self.base / 'empty.txt'
        body.write_text('\n', encoding='utf-8')
        r = self.same_without_logging('kb-note', 'note.py', 'save', self.root, '--topic', '示例', '--body', body,
                                      '--session', 's1')
        self.assertEqual(r.returncode, 3)
        ev = self.last()
        self.assertEqual((ev['exit_code'], ev['failed']), (3, 1))

    def test_session_accepted_after_subcommand(self):
        body = self.base / 'empty.txt'
        body.write_text('\n', encoding='utf-8')
        self.run_script('kb-note', 'note.py', 'save', self.root, '--topic', 'x', '--body', body, '--session', 's9')
        self.assertEqual(self.last()['session'], kbusage.session_hash('s9'))

    def test_package_preview_failure_recorded(self):
        out = self.base / 'missing-out'
        plan = self.base / 'plan.json'
        r = self.same_without_logging('kb-ingest', 'package.py', '--session', 's1', 'preview', out,
                                      '--library', self.root, '--plan', plan)
        self.assertNotEqual(r.returncode, 0)
        ev = self.last()
        self.assertEqual((ev['script'], ev['subcommand'], ev['exit_code']), ('package.py', 'preview', r.returncode))
        self.assertEqual(ev['check_errors'], {'other': 1})
        self.assertEqual(set(ev['stages']), {'check_ms'})   # stopped before the entity stage

    def test_package_preview_check_error_kinds(self):
        out = self.base / 'out'
        out.mkdir()
        (out / '02_示例_纪要_空.md').write_text('\n', encoding='utf-8')
        (out / 'notes.txt').write_text('x\n', encoding='utf-8')
        (out / 'sub').mkdir()
        r = self.run_script('kb-ingest', 'package.py', '--session', 's1', 'preview', out, '--library', self.root,
                            '--plan', self.base / 'plan.json', '--in-place')
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        ev = self.last()
        self.assertEqual(ev['check_errors'], {'missing_index': 1, 'missing_readme': 1, 'empty_file': 1,
                                              'not_md': 1, 'folder': 1})
        self.assertNotIn('空', json.dumps(ev, ensure_ascii=False))   # kinds only, no file names

    def test_package_preview_refused_extraction_recorded(self):
        out = self.base / 'work' / 'out'
        out.mkdir(parents=True)
        (out / '02_示例_通知_邮件.md').write_text('| 发件人 | 张三 |\n\n正文\n', encoding='utf-8')
        (out / '01_索引.md').write_text('索引\n', encoding='utf-8')
        (out / 'README.txt').write_text('说明\n', encoding='utf-8')
        (out.parent / 'entity-extractions.json').write_text(json.dumps([{
            'source_id': 'x', 'path': '02_示例_通知_邮件.md', 'version': '0' * 64, 'candidates': []}]), encoding='utf-8')
        r = self.run_script('kb-ingest', 'package.py', '--session', 's1', 'preview', out, '--library', self.root,
                            '--plan', self.base / 'plan.json', '--in-place')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn('Entity extraction: 1 of 1 batches refused', r.stdout)
        self.assertEqual(self.last()['extraction'], {'batches': 1, 'refused': 1})

    def test_package_preview_class_a_stop_recorded(self):
        raw = json.loads((self.root / '_kb.json').read_text(encoding='utf-8'))
        raw['sensitivity'] = {'enabled': True, 'keep_last': 4}
        (self.root / '_kb.json').write_text(json.dumps(raw, ensure_ascii=False), encoding='utf-8')
        prefix = '6222' + '0' * 14
        card = next(prefix + d for d in '0123456789' if kbconf.luhn_ok(prefix + d))
        out = self.base / 'out'
        out.mkdir()
        (out / '02_示例_纪要_卡.md').write_text(f'卡 {card}\n', encoding='utf-8')
        (out / '01_索引.md').write_text('索引\n', encoding='utf-8')
        (out / 'README.txt').write_text('说明\n', encoding='utf-8')
        r = self.run_script('kb-ingest', 'package.py', '--session', 's1', 'preview', out, '--library', self.root,
                            '--plan', self.base / 'plan.json', '--in-place')
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        ev = self.last()
        self.assertEqual(ev['class_a_candidates'], 1)
        self.assertNotIn('check_errors', ev)
        self.assertIn('scan_ms', ev['stages'])
        self.assertNotIn(card, json.dumps(ev, ensure_ascii=False))   # a count only, never the value

    def test_package_deliver_finds_library_from_plan(self):
        plan = self.base / 'plan.json'
        plan.write_text(json.dumps({'root': str(self.root)}), encoding='utf-8')
        r = self.run_script('kb-ingest', 'package.py', 'deliver', '--plan', plan, '--session', 's1')
        self.assertNotEqual(r.returncode, 0)   # an incomplete plan: the failure is the script's own
        ev = self.last()
        self.assertEqual((ev['script'], ev['subcommand'], ev['exit_code']), ('package.py', 'deliver', r.returncode))

    def test_prep_file_refusal_recorded(self):
        r = self.same_without_logging('kb-ingest', 'prep.py', '--session', 's1', 'file', '--n', 1, '--library', self.root,
                                      '--work', self.work, '--partition', '02', '--topic', 't', '--type', 'x',
                                      '--title', 'y', '--orig', 'a.docx')
        self.assertEqual(r.returncode, 2)
        ev = self.last()
        self.assertEqual((ev['script'], ev['subcommand'], ev['exit_code'], ev['files'], ev['failed']),
                         ('prep.py', 'file', 2, 1, 1))

    def test_meta_date_with_library_and_without(self):
        doc = self.work / 'a.md'
        doc.write_text('x\n', encoding='utf-8')
        r = self.same_without_logging('kb-ingest', 'meta.py', '--session', 's1', 'date', doc, '--library', self.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.last()['script'], self.last()['subcommand']), ('meta.py', 'date'))
        count = len(self.events())
        r = self.run_script('kb-ingest', 'meta.py', 'name', '--partition', '02', '--topic', 'a', '--type', 'b',
                            '--title', 'c')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(self.events()), count)   # no library named: nothing recorded, no error

    def test_consolidate_queue_inside_library(self):
        queue = self.root / '待整合清单.md'
        queue.write_text('| 文件 | 原始文件名 | 时间 | 精读 |\n|---|---|---|---|\n', encoding='utf-8')
        r = self.same_without_logging('kb-ingest', 'consolidate.py', '--session', 's1', 'list', queue)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.last()['script'], self.last()['subcommand']), ('consolidate.py', 'list'))

    def test_consolidate_library_option_for_work_copies(self):
        queue = self.work / '待整合清单.md'
        queue.write_text('| 文件 | 原始文件名 | 时间 | 精读 |\n|---|---|---|---|\n'
                         '| a.md | a.docx | 2026-11-01 10:00 | 否 |\n| b.md | b.docx | 2026-11-02 10:00 | 是 |\n',
                         encoding='utf-8')
        r = self.run_script('kb-ingest', 'consolidate.py', 'list', queue, '--limit', 1)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.events(), [])   # a work-folder copy alone names no library
        r = self.run_script('kb-ingest', 'consolidate.py', 'list', queue, '--limit', 1, '--library', self.root,
                            '--session', 's1')
        self.assertEqual(r.returncode, 0, r.stderr)
        ev = self.last()
        self.assertEqual((ev['subcommand'], ev['queue_rows'], ev['listed']), ('list', 2, 1))

    def test_prep_scan_counts_kinds_and_outcomes(self):
        src = self.work / 'note.md'
        src.write_text('# 标题\n\n正文。\n', encoding='utf-8')
        other = self.work / 'scan.xyz'
        other.write_text('x', encoding='utf-8')
        r = self.same_without_logging('kb-ingest', 'prep.py', '--session', 's1', 'scan-batch', src, other,
                                      self.work / 'missing.pdf', '--library', self.root, '--work', self.work / 'w')
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        ev = self.last()
        self.assertEqual(ev['kinds'], {'md': 1, 'xyz': 1, 'pdf': 1})
        self.assertEqual(ev['outcomes'], {'text': 1, 'manual': 1, 'not_found': 1})

    def test_prep_file_batch_records_decisions(self):
        decisions = self.work / 'decisions.json'
        decisions.write_text(json.dumps([
            {'n': 1, 'partition': '02', 'topic': 't', 'type': 'x', 'title': 'y', 'orig': 'a.docx'},
            {'n': 2, 'partition': '02', 'topic': 't', 'type': 'x', 'title': 'z', 'orig': 'b.docx',
             'same_version': True}]), encoding='utf-8')
        (self.root / '01_索引.md').write_text('| 文件 | 原始文件名 |\n|---|---|\n| 02_t_x_y-V1.md | old.docx |\n',
                                             encoding='utf-8')
        for k in ('head', 'body'):
            (self.work / f'{k}_1.md').write_text('x\n', encoding='utf-8')
        r = self.run_script('kb-ingest', 'prep.py', '--session', 's1', 'file-batch', decisions, '--library', self.root,
                            '--work', self.work, '--out', self.work / 'out')
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)   # a version family; head and body of 2 missing
        self.assertIn('item 1: 02_t_x_y.md may be a new version of an indexed file', r.stdout)
        ev = self.last()
        self.assertEqual(ev['decisions'], {'new': 1, 'same_version': 1, 'family': 1, 'distinct': 0})
        self.assertEqual(ev['partitions'], {'02': 2})
        self.assertEqual(ev['problems'], 2)

    def test_lint_records_check_counts(self):
        self.run_script('kb-ingest', 'lint.py', self.root, '--work', self.work, '--all', '--session', 's1')
        ev = self.last()
        self.assertIn('1', ev['checks'])
        self.assertTrue(all(isinstance(v, int) for v in ev['checks'].values()))
        self.assertIs(ev['scope_all'], True)

    def test_package_plan_counts(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('pkg', SKILLS / 'kb-ingest' / 'scripts' / 'package.py')
        pkg = importlib.util.module_from_spec(spec)
        sys.path.insert(0, str(SKILLS / 'kb-ingest' / 'scripts'))
        try:
            spec.loader.exec_module(pkg)
        finally:
            sys.path.pop(0)
        items = [{'exists': False, 'src': 'a'}, {'exists': True, 'src': 'b'}, {'exists': True, 'src': None}]
        self.assertEqual(pkg.plan_counts(items), {'new_files': 1, 'new_versions': 1, 'archived_only': 1})

    def test_library_root(self):
        inner = self.root / 'a' / 'b'
        inner.mkdir(parents=True)
        (inner / 'f.md').write_text('x', encoding='utf-8')
        want = str(self.root)
        self.assertEqual(kbusage.library_root(self.root), want)
        self.assertEqual(kbusage.library_root(self.root / '_kb.json'), want)
        self.assertEqual(kbusage.library_root(inner / 'f.md'), want)
        self.assertEqual(kbusage.library_root(None, '', inner), want)
        self.assertEqual(kbusage.library_root(self.work, self.root), want)   # first usable candidate wins
        self.assertIsNone(kbusage.library_root(self.work, None, self.base / 'nope'))
        self.assertIsNone(kbusage.library_root())

    def test_run_logged_returns_code_and_propagates_exit(self):
        fields = {}
        self.assertEqual(kbusage.run_logged(self.root, 'x.py', lambda ev: fields.update(ev) or 3, session='s1',
                                            subcommand='go'), 3)
        self.assertEqual((self.last()['script'], self.last()['exit_code'], self.last()['subcommand']), ('x.py', 3, 'go'))
        self.assertIsNone(kbusage.run_logged(self.root, 'x.py', lambda ev: None))
        self.assertEqual(self.last()['exit_code'], 0)
        with self.assertRaises(SystemExit) as cm:
            kbusage.run_logged(self.root, 'x.py', lambda ev: sys.exit(4))
        self.assertEqual((cm.exception.code, self.last()['exit_code']), (4, 4))
        with self.assertRaises(ValueError):
            kbusage.run_logged(self.root, 'x.py', lambda ev: (_ for _ in ()).throw(ValueError('bad')))
        self.assertEqual(self.last()['exit_code'], 1)

    def test_run_logged_without_library_is_a_no_op(self):
        self.assertEqual(kbusage.run_logged(None, 'x.py', lambda ev: 5), 5)
        self.assertFalse(kbusage.spool_dir(self.root).exists())


if __name__ == '__main__':
    unittest.main()


class NoFcntlTests(unittest.TestCase):
    """Without fcntl (Windows) every instrumented script still runs and logging is a silent no-op."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / 'lib'
        self.root.mkdir()
        raw = {'schema': kbconf.SCHEMA, 'label': 'Example', 'timezone': '+08:00', 'usage_log': {'enabled': True}}
        (self.root / '_kb.json').write_text(json.dumps(raw), encoding='utf-8')
        self.env = dict(os.environ, XDG_CACHE_HOME=str(self.base / 'cache'))

    def run_blocked(self, script, *args):
        code = ('import runpy, sys\n'
                'sys.modules["fcntl"] = None\n'
                'path = sys.argv[1]; sys.argv = sys.argv[1:]\n'
                'sys.path.insert(0, path.rsplit("/", 1)[0])\n'
                'runpy.run_path(path, run_name="__main__")\n')
        return subprocess.run([sys.executable, '-c', code, str(script), *map(str, args)],
                              capture_output=True, text=True, encoding='utf-8', env=self.env)

    def test_module_without_fcntl(self):
        code = ('import json, sys\n'
                'sys.modules["fcntl"] = None\n'
                f'sys.path.insert(0, {str(SCRIPTS)!r})\n'
                'import kbusage\n'
                'assert kbusage.fcntl is None\n'
                'root = sys.argv[1]\n'
                'out = [kbusage.record(root, "query", session="s1"), kbusage.flush(root)["state"],\n'
                '       kbusage.flush_background(root), kbusage.note_flush(root)]\n'
                'with kbusage.timed(root, "x.py") as ev:\n'
                '    ev["n"] = 1\n'
                'print(json.dumps(out))\n')
        r = subprocess.run([sys.executable, '-c', code, str(self.root)], capture_output=True, text=True,
                           env=self.env)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout), [None, 'disabled', None, None])
        self.assertFalse((self.base / 'cache').exists())

    def test_note_cli_without_fcntl(self):
        r = self.run_blocked(SCRIPTS / 'kbusage.py', 'note', self.root, '--event', 'answer',
                             '--json', '{"result": "answered"}', '--flush')
        self.assertEqual((r.returncode, r.stdout), (0, ''), r.stderr)
        self.assertFalse((self.base / 'cache').exists())

    def test_instrumented_scripts_without_fcntl(self):
        for skill, name in (('kb-query', 'kbquery.py'), ('kb-ingest', 'prep.py'), ('kb-ingest', 'package.py'),
                            ('kb-ingest', 'meta.py'), ('kb-ingest', 'lint.py'), ('kb-ingest', 'consolidate.py'),
                            ('kb-note', 'note.py')):
            with self.subTest(script=name):
                r = self.run_blocked(SKILLS / skill / 'scripts' / name, '--help')
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn('usage', r.stdout.lower())

    def test_query_without_fcntl(self):
        (self.root / '示例项目_纪要.md').write_text('# 纪要\n\n张三负责示例项目。\n', encoding='utf-8')
        r = self.run_blocked(SKILLS / 'kb-query' / 'scripts' / 'kbquery.py', self.root, '--q', '张三',
                             '--mode', 'L2', '--session', 's1')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('张三', r.stdout)
        self.assertNotIn('fcntl', r.stderr)
        self.assertFalse((self.base / 'cache').exists())
