"""
技術指標，全部用 Python 內建功能自己算，不靠 pandas 或 TA-Lib。

每個函式都吃一串依日期由舊到新排好的數字，回傳一樣長的 list。
資料還不夠算的前幾天填 None，這樣第 i 個值永遠對應第 i 天，不會錯位。
"""
from __future__ import annotations

import math
from typing import Optional, Sequence

Series = list[Optional[float]]


def sma(values: Sequence[float], n: int) -> Series:
    """簡單移動平均。用滑動視窗的總和，每天只加一個、減一個，不用每天重算 n 個數。"""
    if n <= 0:
        raise ValueError('n 要大於 0')
    out: Series = [None] * len(values)
    total = 0.0
    for i, v in enumerate(values):
        total += v
        if i >= n:
            total -= values[i - n]
        if i >= n - 1:
            out[i] = total / n
    return out


def ema(values: Sequence[float], n: int) -> Series:
    """指數移動平均。第 n 天先用前 n 天的簡單平均當起點，之後每天乘上 2/(n+1) 的權重。"""
    out: Series = [None] * len(values)
    if len(values) < n:
        return out
    alpha = 2 / (n + 1)
    e = sum(values[:n]) / n
    out[n - 1] = e
    for i in range(n, len(values)):
        e = alpha * values[i] + (1 - alpha) * e
        out[i] = e
    return out


def pct_change(values: Sequence[float]) -> Series:
    """單日漲跌幅（%）。第一天沒有前一天可以比，填 None。"""
    return [None] + [(values[i] / values[i - 1] - 1) * 100 for i in range(1, len(values))]


def rsi(closes: Sequence[float], n: int = 14) -> Series:
    """
    相對強弱指標，Wilder 平滑法。
    先拿前 n 天的平均漲幅、平均跌幅當起點，之後每天用 (舊值×(n-1)+今天)/n 更新。
    """
    out: Series = [None] * len(closes)
    if len(closes) <= n:
        return out
    gains = [0.0] + [max(closes[i] - closes[i - 1], 0.0) for i in range(1, len(closes))]
    losses = [0.0] + [max(closes[i - 1] - closes[i], 0.0) for i in range(1, len(closes))]
    g = sum(gains[1:n + 1]) / n
    l = sum(losses[1:n + 1]) / n
    out[n] = _rsi_value(g, l)
    for i in range(n + 1, len(closes)):
        g = (g * (n - 1) + gains[i]) / n
        l = (l * (n - 1) + losses[i]) / n
        out[i] = _rsi_value(g, l)
    return out


def _rsi_value(avg_gain: float, avg_loss: float) -> float:
    if avg_loss == 0:
        return 100.0
    return 100 - 100 / (1 + avg_gain / avg_loss)


def kd(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
       n: int = 9, start: float = 50.0) -> tuple[Series, Series]:
    """
    台灣常用的 KD(9,3,3)。
    RSV = 今天收盤在最近 n 天高低區間裡的位置（0~100），
    K = 昨天 K × 2/3 + RSV × 1/3，D = 昨天 D × 2/3 + K × 1/3，K、D 起點都是 50。
    """
    length = len(closes)
    k_out: Series = [None] * length
    d_out: Series = [None] * length
    k = d = start
    for i in range(n - 1, length):
        hi = max(highs[i - n + 1:i + 1])
        lo = min(lows[i - n + 1:i + 1])
        rsv = 50.0 if hi == lo else (closes[i] - lo) / (hi - lo) * 100
        k = k * 2 / 3 + rsv / 3
        d = d * 2 / 3 + k / 3
        k_out[i], d_out[i] = k, d
    return k_out, d_out


def macd(closes: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[Series, Series, Series]:
    """MACD：快慢兩條 EMA 的差（DIF），DIF 再取 EMA 得到訊號線，兩者相減是柱狀體。"""
    ef, es = ema(closes, fast), ema(closes, slow)
    dif: Series = [None if a is None or b is None else a - b for a, b in zip(ef, es)]
    start = next((i for i, v in enumerate(dif) if v is not None), len(dif))
    sig_part = ema([v for v in dif[start:]], signal) if start < len(dif) else []
    sig: Series = [None] * start + sig_part
    hist: Series = [None if a is None or b is None else a - b for a, b in zip(dif, sig)]
    return dif, sig, hist


def max_drawdown(values: Sequence[float]) -> float:
    """最大回撤（%）：從之前的最高點往下掉最深的那一次，回傳正數，例如 23.5 代表最多賠掉 23.5%。"""
    peak = -math.inf
    worst = 0.0
    for v in values:
        peak = max(peak, v)
        if peak > 0:
            worst = max(worst, (peak - v) / peak * 100)
    return worst


def max_runup(values: Sequence[float]) -> float:
    """最大漲幅（%）：從之前的最低點往上漲最多的那一次，跟最大回撤對稱。"""
    trough = math.inf
    best = 0.0
    for v in values:
        trough = min(trough, v)
        if trough > 0:
            best = max(best, (v - trough) / trough * 100)
    return best


def stdev(values: Sequence[float]) -> float:
    """樣本標準差（分母 n-1）。"""
    n = len(values)
    if n < 2:
        return 0.0
    m = sum(values) / n
    return math.sqrt(sum((v - m) ** 2 for v in values) / (n - 1))


def linear_fit(ys: Sequence[float]) -> tuple[float, float]:
    """
    最小平方法把 y 對 x=0,1,2… 畫一條直線，回傳 (斜率, R²)。
    R² 越接近 1，代表走勢越像一條直線，可以拿來分辨「一路漲」和「上上下下」。
    """
    n = len(ys)
    if n < 2:
        return 0.0, 0.0
    mx = (n - 1) / 2
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in range(n))
    sxy = sum((x - mx) * (y - my) for x, y in enumerate(ys))
    slope = sxy / sxx
    ss_tot = sum((y - my) ** 2 for y in ys)
    if ss_tot == 0:
        return slope, 1.0
    ss_res = sum((y - (my + slope * (x - mx))) ** 2 for x, y in enumerate(ys))
    return slope, 1 - ss_res / ss_tot
