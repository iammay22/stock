import os
import unittest

from stocklab import finder

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def path(*moves, start=100.0):
    """依每天的漲跌幅（%）做出一串收盤價。"""
    out = [start]
    for m in moves:
        out.append(out[-1] * (1 + m / 100))
    return out


class TestFinder(unittest.TestCase):
    def test_shapes(self):
        cases = {
            'V 型反轉': path(*([-3] * 8 + [3] * 12)),
            '倒 V': path(*([3] * 8 + [-3] * 12)),
            '大漲': path(*([1.5] * 20)),
            '大跌': path(*([-1.5] * 20)),
            '盤整': path(*([1, -1] * 10)),
        }
        for want, closes in cases.items():
            self.assertEqual(finder.classify(finder.features(closes)), want)

    def test_drama_prefers_volatile(self):
        calm = finder.features(path(*([0.3, -0.2] * 10)))
        wild = finder.features(path(*([-5] * 6 + [5] * 14)))
        self.assertGreater(finder.drama(wild), finder.drama(calm))

    def test_scan_no_overlap(self):
        closes = path(*([0.2, -0.2] * 60 + [-3] * 8 + [3] * 10 + [0.2, -0.2] * 60))
        rows = [dict(date=f'd{i:04d}', close=c) for i, c in enumerate(closes)]
        picks = finder.scan(rows, top=3)
        self.assertEqual(picks[0].kind, 'V 型反轉')
        for a in picks:
            for b in picks:
                if a is not b:
                    self.assertGreaterEqual(abs(a.start_index - b.start_index), 35)

    def test_agrees_with_hand_labels(self):
        hit, total, _ = finder.check(os.path.join(ROOT, 'scenarios.json'))
        self.assertGreaterEqual(hit / total, 0.8)


if __name__ == '__main__':
    unittest.main()
