import os
import unittest

from stocklab import indicators as ind
from stocklab.scenario import load_scenarios

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestIndicators(unittest.TestCase):
    def test_sma(self):
        self.assertEqual(ind.sma([1, 2, 3, 4, 5], 3), [None, None, 2.0, 3.0, 4.0])

    def test_ema_starts_from_sma(self):
        out = ind.ema([2, 4, 6, 8], 3)
        self.assertEqual(out[:2], [None, None])
        self.assertAlmostEqual(out[2], 4.0)             # 前三天平均
        self.assertAlmostEqual(out[3], 0.5 * 8 + 0.5 * 4)  # alpha = 2/(3+1)

    def test_rsi_extremes(self):
        up = list(range(1, 30))
        self.assertEqual(ind.rsi(up)[-1], 100.0)
        zigzag = [10, 11] * 15
        self.assertAlmostEqual(ind.rsi(zigzag)[-1], 50, delta=5)

    def test_kd_range_and_flat(self):
        highs = [10 + (i % 5) for i in range(40)]
        lows = [h - 3 for h in highs]
        closes = [h - 1 for h in highs]
        k, d = ind.kd(highs, lows, closes)
        self.assertIsNone(k[7])
        for v in k[8:] + d[8:]:
            self.assertTrue(0 <= v <= 100)
        flat_k, _ = ind.kd([5] * 20, [5] * 20, [5] * 20)
        self.assertAlmostEqual(flat_k[-1], 50)

    def test_macd_lengths(self):
        closes = [100 + i for i in range(60)]
        dif, sig, hist = ind.macd(closes)
        self.assertEqual(len(dif), 60)
        self.assertIsNone(sig[30])
        self.assertIsNotNone(hist[-1])
        self.assertGreater(dif[-1], 0)   # 一路漲，快線在慢線上面

    def test_drawdown_and_runup(self):
        self.assertAlmostEqual(ind.max_drawdown([100, 120, 90, 130]), 25.0)
        self.assertAlmostEqual(ind.max_runup([100, 80, 120, 90]), 50.0)
        self.assertEqual(ind.max_drawdown([1, 2, 3]), 0.0)

    def test_linear_fit(self):
        slope, r2 = ind.linear_fit([3, 5, 7, 9])
        self.assertAlmostEqual(slope, 2.0)
        self.assertAlmostEqual(r2, 1.0)

    def test_matches_scenarios_json(self):
        """scenarios.json 裡的均線是 generate_scenarios.py 算的，拿同一段收盤價重算要對得上。"""
        for sc in load_scenarios(os.path.join(ROOT, 'scenarios.json')):
            closes = [c.c for c in sc.candles]
            ma5, ma20 = ind.sma(closes, 5), ind.sma(closes, 20)
            for i, c in enumerate(sc.candles):
                if i >= 4:
                    self.assertAlmostEqual(ma5[i], c.ma5, delta=0.011, msg=f'{sc.id} 第 {i} 天 MA5')
                if i >= 19:
                    self.assertAlmostEqual(ma20[i], c.ma20, delta=0.011, msg=f'{sc.id} 第 {i} 天 MA20')


if __name__ == '__main__':
    unittest.main()
