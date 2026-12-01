import unittest

from stocklab.account import Account, RULES


class TestAccount(unittest.TestCase):
    def test_min_fee(self):
        a = Account()
        a.act('buy25', 10)       # 夠買很多股，手續費不是最低的那檔
        b = Account()
        b._fill(1, 10, 'test')   # 只買 1 股，手續費 0.01425 元，要收最低 20 元
        self.assertAlmostEqual(b.cash, RULES.start_cash - 10 - 20)

    def test_normal_mode_never_borrows(self):
        a = Account('normal')
        self.assertTrue(a.act('allin', 37.5))
        self.assertGreaterEqual(a.cash, 0)
        self.assertFalse(a.act('allin', 37.5))       # 錢用完了
        self.assertFalse(a.act('short', 37.5))       # 普通模式不能放空

    def test_risk_mode_leverage(self):
        a = Account('risk')
        a.act('allin', 100)
        exposure = a.shares * 100 / a.equity(100)
        self.assertAlmostEqual(exposure, 2.5, delta=0.01)

    def test_sell_tax_and_round_trip_cost(self):
        a = Account()
        a.act('allin', 100)
        a.act('clear', 100)
        cost = RULES.start_cash - a.cash
        # 價格沒變，賠掉的就是一買一賣的手續費加交易稅，大約 0.585%
        self.assertAlmostEqual(cost / RULES.start_cash * 100, 0.585, delta=0.01)
        self.assertEqual(a.shares, 0)

    def test_average_cost(self):
        a = Account('risk')
        a._fill(1000, 100, 't')
        a._fill(1000, 110, 't')
        self.assertAlmostEqual(a.avg, 105)
        a._fill(-500, 120, 't')        # 減碼不改平均成本
        self.assertAlmostEqual(a.avg, 105)

    def test_win_rate(self):
        a = Account()
        a._fill(1000, 100, 't'); a._fill(-1000, 110, 't')   # 賺
        a._fill(1000, 100, 't'); a._fill(-1000, 99, 't')    # 賠
        self.assertEqual((a.wins, a.closed), (1, 2))

    def test_half_of_one_share(self):
        a = Account()
        a._fill(1, 100, 't')
        a.act('half', 100)
        self.assertEqual(a.shares, 0)

    def test_short_and_cover(self):
        a = Account('risk')
        self.assertTrue(a.act('short', 100))
        self.assertLess(a.shares, 0)
        a.act('clear', 80)              # 跌了回補，應該賺錢
        self.assertEqual(a.shares, 0)
        self.assertGreater(a.cash, RULES.start_cash)

    def test_bust(self):
        a = Account('risk')
        a.act('allin', 100)
        self.assertFalse(a.is_busted(100))
        self.assertTrue(a.is_busted(68))   # 2.5 倍槓桿，跌三成多就會掉到 20 萬以下


if __name__ == '__main__':
    unittest.main()
