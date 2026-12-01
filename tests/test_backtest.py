import os
import unittest
from dataclasses import replace

from stocklab import backtest as bt
from stocklab import strategies as st
from stocklab.scenario import MarketView, load_scenarios

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCENARIOS = load_scenarios(os.path.join(ROOT, 'scenarios.json'))


class TestBacktest(unittest.TestCase):
    def test_hold_close_to_price_change(self):
        """抱著不動的報酬 = 價格漲跌扣掉一次買賣成本，差距不會超過 1.5%。"""
        for sc in SCENARIOS:
            r = bt.run(st.BuyAndHold(), sc, 'normal')
            self.assertLess(r.ret, sc.buy_and_hold())
            self.assertAlmostEqual(r.ret, sc.buy_and_hold(), delta=1.5)

    def test_view_hides_future(self):
        sc = SCENARIOS[0]
        v = MarketView(sc.candles, 20, 6, sc.rounds)
        self.assertEqual(v.today, sc.candles[20])
        with self.assertRaises(IndexError):
            v[21]

    def test_no_lookahead(self):
        """把第 k 根以後的 K 線全部亂改，正常策略在這之前的交易不能有任何不同。"""
        sc = SCENARIOS[2]
        k = sc.warmup + 8
        fake = tuple(c if i < k else replace(c, c=c.c * 3, h=c.h * 3, l=c.l * 3, ma5=1, ma20=999, k=1, d=99, rsi=1)
                     for i, c in enumerate(sc.candles))
        sc2 = replace(sc, candles=fake)
        for cls in st.RIVALS:
            self.assertEqual(self._early_trades(cls, sc, k), self._early_trades(cls, sc2, k), cls.name)
        # 反過來確認這個測試抓得到作弊：會偷看明天的策略在亂改後一定會不一樣
        self.assertNotEqual(self._early_trades(st.Oracle, sc, k), self._early_trades(st.Oracle, sc2, k))

    def _early_trades(self, cls, sc, k):
        from stocklab.account import Account
        import random
        acct, s = Account('risk'), cls()
        s.reset(sc, 'risk', random.Random(0))
        out = []
        for day in range(k - sc.warmup + 1):
            i = sc.warmup - 1 + day
            for a in s.decide(MarketView(sc.candles, i, day, sc.rounds), acct):
                acct.act(a, sc.candles[i].c)
                out.append((day, a))
        return out

    def test_only_oracle_cheats(self):
        self.assertEqual([c for c in st.ALL if c.cheats], [st.Oracle])

    def test_monkey_reproducible(self):
        sc = SCENARIOS[0]
        a = bt.monkey_returns(sc, 'normal', 20, 5)
        b = bt.monkey_returns(sc, 'normal', 20, 5)
        self.assertEqual(a, b)
        self.assertGreater(len(set(a)), 5)     # 不同的猴子玩出不同結果

    def test_quantiles_and_beat_ratio(self):
        qs = bt.quantiles(list(range(101)))
        self.assertEqual(len(qs), 21)
        self.assertEqual((qs[0], qs[10], qs[-1]), (0, 50, 100))
        self.assertEqual(bt.beat_ratio(-5, qs), 0)
        self.assertEqual(bt.beat_ratio(500, qs), 100)
        self.assertAlmostEqual(bt.beat_ratio(37, qs), 37)

    def test_game_json_shape(self):
        results, mq = bt.backtest_all(SCENARIOS[:2], monkeys=30)
        js = bt.to_game_json(SCENARIOS[:2], results, mq, 30)
        row = js['results'][SCENARIOS[0].id]['risk']
        for cls in st.RIVALS + [st.Oracle]:
            self.assertIn(cls.key, row)
        self.assertEqual(len(row['monkey']), 21)
        self.assertEqual(row['monkey'], sorted(row['monkey']))


if __name__ == '__main__':
    unittest.main()
