"""
電腦對手：幾種常見的交易策略，每一種都是 Strategy 的子類別。

策略每天收到 MarketView（只看得到今天以前的 K 線）和自己的帳戶，
回傳想按的按鈕清單，例如 ['clear', 'allin']。按鈕和玩家在遊戲裡按的一模一樣。

大部分策略只要決定「想做多、空手還是放空」，交給 Strategy.go() 換成按鈕就好。
普通模式不能放空，想放空時會自動改成空手。
"""
from __future__ import annotations

import random
from typing import Optional

from .account import Account
from .scenario import MarketView, Scenario

LONG, FLAT, SHORT = 'long', 'flat', 'short'


class Strategy:
    key = 'base'
    name = '策略'
    desc = ''
    cheats = False   # 會偷看未來的策略要標記，報表和遊戲才不會把它當成正常對手

    def reset(self, scenario: Scenario, mode: str, rng: random.Random) -> None:
        """每一局開始前呼叫，策略可以在這裡清掉上一局的狀態。"""
        self.mode = mode
        self.rng = rng

    def decide(self, view: MarketView, account: Account) -> list[str]:
        raise NotImplementedError

    def go(self, want: Optional[str], account: Account) -> list[str]:
        """把想要的部位方向換成按鈕。want 是 None 代表維持原狀。"""
        if want is None:
            return []
        if want == SHORT and account.mode != 'risk':
            want = FLAT
        sh = account.shares
        if want == LONG:
            return (['clear'] if sh < 0 else []) + (['allin'] if sh <= 0 else [])
        if want == SHORT:
            return (['clear'] if sh > 0 else []) + (['short'] if sh >= 0 else [])
        return ['clear'] if sh else []


class BuyAndHold(Strategy):
    key, name = 'hold', '抱著不動'
    desc = '第一天全部買進，20 天都不動。'

    def decide(self, view, account):
        return self.go(LONG, account) if view.day == 0 else []


class MACross(Strategy):
    key, name = 'ma', '均線交叉'
    desc = '5 日線在 20 日線上面就做多，跌破就出場（槓桿模式改成放空）。'

    def decide(self, view, account):
        c = view.today
        if c.ma5 is None or c.ma20 is None:
            return []
        return self.go(LONG if c.ma5 > c.ma20 else SHORT, account)


class KDCross(Strategy):
    key, name = 'kd', 'KD 交叉'
    desc = 'K 往上穿過 D 就買，往下穿過就賣，其他時候不動。'

    def decide(self, view, account):
        if len(view) < 2:
            return []
        y, t = view[-2], view[-1]
        if None in (y.k, y.d, t.k, t.d):
            return []
        if y.k <= y.d and t.k > t.d:
            return self.go(LONG, account)
        if y.k >= y.d and t.k < t.d:
            return self.go(SHORT, account)
        return []


class RSIReversal(Strategy):
    key, name = 'rsi', 'RSI 抄底摸頭'
    desc = 'RSI 低於 30 覺得跌過頭就買，高於 70 覺得漲過頭就賣。'

    def decide(self, view, account):
        r = view.today.rsi
        if r is None:
            return []
        if r < 30:
            return self.go(LONG, account)
        if r > 70:
            return self.go(SHORT, account)
        return []


class Breakout(Strategy):
    key, name = 'breakout', '突破追價'
    desc = '收盤創 10 日新高就追進去，跌破 10 日新低就出場。'
    lookback = 10

    def decide(self, view, account):
        n = self.lookback
        if len(view) <= n:
            return []
        prev = [view[i] for i in range(len(view) - n - 1, len(view) - 1)]
        c = view.today.c
        if c > max(x.h for x in prev):
            return self.go(LONG, account)
        if c < min(x.l for x in prev):
            return self.go(SHORT, account)
        return []


class Monkey(Strategy):
    key, name = 'monkey', '亂按的猴子'
    desc = '每天有三成機率隨便按一顆按鈕。回測時會跑很多隻，看玩家贏過幾成的猴子。'
    press_rate = 0.3

    def decide(self, view, account):
        if self.rng.random() >= self.press_rate:
            return []
        choices = ['buy25', 'buy50', 'allin', 'half', 'clear']
        if account.mode == 'risk':
            choices.append('short')
        return [self.rng.choice(choices)]


class Oracle(Strategy):
    key, name = 'oracle', '偷看明天的作弊仔'
    desc = '知道明天會漲還是跌，照著做。這是不可能贏過的上限，用來看一段行情最多能賺多少。'
    cheats = True

    def reset(self, scenario, mode, rng):
        super().reset(scenario, mode, rng)
        self._candles = scenario.candles   # 故意拿整段資料，只有這個策略可以

    def decide(self, view, account):
        tomorrow = self._candles[len(view)]
        return self.go(LONG if tomorrow.c > view.today.c else SHORT, account)


# 遊戲結算頁要列出來比較的對手（猴子和作弊仔另外處理）
RIVALS: list[type[Strategy]] = [BuyAndHold, MACross, KDCross, RSIReversal, Breakout]
ALL: list[type[Strategy]] = RIVALS + [Monkey, Oracle]
