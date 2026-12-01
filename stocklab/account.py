"""
交易帳戶：把 app.js 裡的交易規則原封不動搬到 Python，讓回測和玩家在同一套規則下比。

規則（和遊戲一致）：
- 本金 100 萬，手續費 0.1425%、最低 20 元，賣出另收 0.3% 交易稅
- 普通模式只能做多、不能借錢；槓桿模式最多 2.5 倍，可以融券放空
- 槓桿模式的資產跌破 20 萬就爆倉，遊戲直接結束
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Rules:
    start_cash: float = 1_000_000
    bust_line: float = 200_000
    fee_rate: float = 0.001425
    min_fee: float = 20
    tax_rate: float = 0.003
    leverage: dict = field(default_factory=lambda: {'normal': 1.0, 'risk': 2.5})


RULES = Rules()
ACTIONS = ('buy25', 'buy50', 'allin', 'half', 'clear', 'short')


@dataclass
class Trade:
    day: int
    qty: int      # 正數是買進或回補，負數是賣出或放空
    price: float
    kind: str


class Account:
    def __init__(self, mode: str = 'normal', rules: Rules = RULES):
        if mode not in rules.leverage:
            raise ValueError(f'不認得的模式：{mode}')
        self.mode = mode
        self.rules = rules
        self.cash = rules.start_cash
        self.shares = 0
        self.avg = 0.0          # 目前部位的平均成本
        self.closed = 0         # 平倉（或減碼）次數，算勝率用
        self.wins = 0
        self.trades: list[Trade] = []
        self.day = 0

    # ---------------------------------------------------------- 查詢
    @property
    def max_lev(self) -> float:
        return self.rules.leverage[self.mode]

    def equity(self, price: float) -> float:
        return self.cash + self.shares * price

    def fee(self, value: float) -> float:
        return max(self.rules.min_fee, value * self.rules.fee_rate)

    def max_buy_shares(self, price: float) -> int:
        room = self.max_lev * self.equity(price) - self.shares * price
        return max(0, math.floor(room / (price * (1 + self.rules.fee_rate))))

    @property
    def win_rate(self) -> float | None:
        return self.wins / self.closed if self.closed else None

    # ---------------------------------------------------------- 成交
    def _fill(self, qty: int, price: float, kind: str) -> bool:
        """實際成交一筆。qty > 0 買進（或回補），qty < 0 賣出（或放空）。"""
        if not qty:
            return False
        value = abs(qty) * price
        cost = self.fee(value) + (value * self.rules.tax_rate if qty < 0 else 0)
        prev = self.shares
        # 方向相反代表在減碼或平倉，這部分的損益拿來算勝率
        if prev and (qty > 0) != (prev > 0):
            closed_q = min(abs(qty), abs(prev))
            pnl = (price - self.avg) * closed_q * (1 if prev > 0 else -1) - cost
            self.closed += 1
            if pnl > 0:
                self.wins += 1
        self.cash -= qty * price + cost
        self.shares = prev + qty
        if self.shares == 0:
            self.avg = 0.0
        elif prev == 0 or (self.shares > 0) != (prev > 0):   # 新開倉或反手
            self.avg = price
        elif abs(self.shares) > abs(prev):                    # 同方向加碼，平均成本重算
            self.avg = (self.avg * abs(prev) + price * abs(qty)) / abs(self.shares)
        self.trades.append(Trade(self.day, qty, price, kind))
        return True

    def act(self, action: str, price: float) -> bool:
        """執行遊戲裡的一顆按鈕，回傳有沒有成交。"""
        eq = self.equity(price)
        r = self.rules
        if action in ('buy25', 'buy50', 'allin'):
            cap = self.max_buy_shares(price)
            if action == 'allin':
                q = cap
            else:
                frac = 0.25 if action == 'buy25' else 0.5
                q = min(cap, math.floor(eq * frac / (price * (1 + r.fee_rate))))
            return q > 0 and self._fill(q, price, action)
        if action in ('half', 'clear'):
            if not self.shares:
                return False
            if action == 'clear':
                q = -self.shares
            else:
                q = -int(self.shares / 2) or -self.shares     # 只剩 1 股時直接出清
            return self._fill(q, price, action)
        if action == 'short':
            if self.mode != 'risk':
                return False
            room = math.floor((self.max_lev * eq + self.shares * price) / (price * (1 + r.fee_rate + r.tax_rate)))
            q = min(room, math.floor(eq * 0.5 / price))
            return q > 0 and self._fill(-q, price, 'short')
        raise ValueError(f'不認得的動作：{action}')

    def close_all(self, price: float) -> None:
        """遊戲結束時自動平倉，把最後一筆的手續費和稅也算進去。"""
        if self.shares:
            self._fill(-self.shares, price, 'final')
            self.trades.pop()   # 遊戲不把自動平倉算進交易次數

    def is_busted(self, price: float) -> bool:
        return self.mode == 'risk' and self.equity(price) < self.rules.bust_line
