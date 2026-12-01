"""
讀 scenarios.json，並提供策略看盤用的 MarketView。

MarketView 只拿得到「今天以前」的 K 線，策略想偷看明天也拿不到，
這樣回測結果才不會因為不小心用到未來資料而好得不合理。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Optional, Sequence


@dataclass(frozen=True)
class Candle:
    t: str
    o: float
    h: float
    l: float
    c: float
    v: int
    chg: Optional[float]
    ma5: Optional[float]
    ma20: Optional[float]
    k: Optional[float]
    d: Optional[float]
    rsi: Optional[float]

    @classmethod
    def from_dict(cls, x: dict) -> 'Candle':
        return cls(**{name: x.get(name) for name in cls.__dataclass_fields__})


@dataclass(frozen=True)
class Scenario:
    id: str
    name: str
    code: str
    period: str
    type: str
    warmup: int
    rounds: int
    candles: tuple[Candle, ...]

    @classmethod
    def from_dict(cls, x: dict) -> 'Scenario':
        return cls(id=x['id'], name=x['name'], code=x['code'], period=x['period'], type=x['type'],
                   warmup=x['warmup'], rounds=x['rounds'],
                   candles=tuple(Candle.from_dict(c) for c in x['candles']))

    @property
    def game_closes(self) -> list[float]:
        """開局那天（暖身最後一天）到最後一天的收盤價，共 rounds + 1 個。"""
        return [c.c for c in self.candles[self.warmup - 1:]]

    def buy_and_hold(self) -> float:
        """遊戲結算畫面那個「第一天買進抱著不動」，只看價格、不算手續費。"""
        closes = self.game_closes
        return (closes[-1] / closes[0] - 1) * 100


def load_scenarios(path: str = 'scenarios.json') -> list[Scenario]:
    with open(path, encoding='utf-8') as f:
        return [Scenario.from_dict(s) for s in json.load(f)['scenarios']]


class MarketView:
    """策略每天看到的盤面：只有到今天為止的 K 線。"""

    def __init__(self, candles: Sequence[Candle], today: int, day: int, rounds: int):
        self._candles = candles
        self._today = today
        self.day = day            # 遊戲第幾天（0 是開局）
        self.rounds = rounds

    def __len__(self) -> int:
        return self._today + 1

    def __getitem__(self, i: int) -> Candle:
        """view[-1] 是今天，view[-2] 是昨天。用負數往回看，也可以用 0 開始的正數。"""
        n = self._today + 1
        if i < 0:
            i += n
        if not 0 <= i < n:
            raise IndexError('只能看今天以前的 K 線')
        return self._candles[i]

    @property
    def today(self) -> Candle:
        return self[-1]

    def closes(self) -> list[float]:
        return [self[i].c for i in range(len(self))]

    def highs(self) -> list[float]:
        return [self[i].h for i in range(len(self))]

    def lows(self) -> list[float]:
        return [self[i].l for i in range(len(self))]
