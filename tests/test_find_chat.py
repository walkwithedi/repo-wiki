"""Chat windows and the bare-wording test of kbfind.ask; synthetic messages only."""
from pathlib import Path
import random
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'shared/scripts'))
import kbfind


def chat(*messages):
    return '# chat\n\n[2026-01-01]\n\n' + '\n\n'.join(
        f'09:{n:02d}:00 Speaker{n % 2}: {m}' for n, m in enumerate(messages)) + '\n'


class ChatWindowTests(unittest.TestCase):
    def hits(self, text, *groups, need_all=True):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'x.md'
            p.write_text(text, encoding='utf-8')
            lines, hits = kbfind.file_hits(str(p), [kbfind.wording_re(g) for g in groups], need_all)
        return [('\n'.join(lines[b[0] - 1:b[1]]), got) for b, got in hits if not need_all or len(got) == len(groups)]

    def test_question_and_answer_in_separate_messages_match_together(self):
        text = chat('hello', 'who adds my GIT account?', 'wait', 'ask Zhang for the permission', 'thanks')
        found = self.hits(text, ['git'], ['permission'])
        self.assertEqual(len(found), 1)
        self.assertIn('who adds my GIT account?', found[0][0])
        self.assertIn('ask Zhang', found[0][0])

    def test_messages_further_apart_do_not_match(self):
        text = chat('git account', *['x'] * kbfind.CHAT_NEAR, 'permission')
        self.assertEqual(self.hits(text, ['git'], ['permission']), [])

    def test_single_keyword_shows_the_answer_and_stays_short(self):
        found = self.hits(chat('git account?', 'ask Zhang', 'y' * 2000), ['git'], need_all=False)
        self.assertEqual(len(found), 1)
        self.assertIn('ask Zhang', found[0][0])
        self.assertNotIn('yyy', found[0][0])
        self.assertLessEqual(len(found[0][0]), kbfind.BLOCK_CHARS)

    def test_neighbouring_hits_share_a_window(self):
        self.assertEqual(len(self.hits(chat('git a', 'git b', 'git c'), ['git'], need_all=False)), 1)

    def test_ordinary_paragraphs_keep_their_own_blocks(self):
        self.assertEqual(self.hits('git account\n\npermission\n', ['git'], ['permission']), [])


class PresentTests(unittest.TestCase):
    def test_same_answer_as_the_pattern_alone(self):
        rnd = random.Random(7)
        letters = 'giGItT \u0130\u0131\u017f\u212asSkK9-\u6743\u9650\u00e9'
        for words in (['git'], ['Sk', 'kit'], ['\u6743\u9650', 'GIT\u6743'], ['\u00e9t'], ['9-']):
            rx = kbfind.wording_re(words)
            for _ in range(4000):
                text = ''.join(rnd.choice(letters) for _ in range(8))
                self.assertEqual(kbfind.present(text, [rx])[0] is not None, bool(rx.search(text)), (words, text))

    def test_missing_pattern_keeps_its_place(self):
        a, b = kbfind.wording_re(['git']), kbfind.wording_re(['\u6743'])
        self.assertEqual(kbfind.present('\u6743', [a, None, b]), [None, None, b])

    def test_located_agrees_with_the_patterns_on_every_block(self):
        r = random.Random(7)
        bits = ['PA', 'atlas', '\u7532\u65b9', '\u65b9\u6848', 'a1', 'V2', '\uff0c', ' ', '\n', '\n\n', 'Pay',
                '\u4e2da', '\u00c9', '\u00df', '\u0130', '| ']
        words = ['PA', 'atlas', '\u7532\u65b9', '\u7532', 'a1', 'V2', '\u4e2da', 'a', '\u00c9', '\u6848P', 'x y', '.b']
        for _ in range(3000):
            text = ''.join(r.choice(bits) for _ in range(r.randint(0, 40)))
            rxs = [kbfind.wording_re(r.sample(words, r.randint(1, 3))) for _ in range(2)]
            where, lines = kbfind.located(text, rxs), text.split('\n')
            for i in range(len(lines)):
                end = min(len(lines), i + r.randint(1, 3))
                block = '\n'.join(lines[i:end])
                self.assertEqual(kbfind.groups_in(where, rxs, i + 1, end, block),
                                 frozenset(k for k, rx in enumerate(rxs) if rx.search(block)), (block, text))


if __name__ == '__main__':
    unittest.main()
