"""
自動找劇本：在一檔股票好幾年的日線裡，找出最有戲劇性的 20 個交易日。

做法：
1. 每個可能的起點都切一段「15 天暖身 + 20 天遊戲」，只看遊戲那 20 天的走勢
2. 算出總漲跌、最大回撤、最大漲幅、最低點和最高點落在哪一天、對數價格的直線擬合 R²、
   每日漲跌的標準差、單日漲跌超過 4% 的天數
3. 依這些特徵判斷型態（V 型反轉、倒 V、大漲、大跌、盤整…），再算一個戲劇性分數
4. 由高分往下挑，彼此不重疊的前幾名就是候選劇本

用法：
  python -m stocklab.finder --code 2330 --name 台積電 --from 2019-01-01 --to 2024-12-31
  python -m stocklab.finder --code 2330 --name 台積電 --csv-dir csv     # 不連網，讀 csv/2330.csv
  python -m stocklab.finder --check                                     # 拿現有 11 組劇本檢查型態判斷準不準
"""
from __future__ import annotations

import argparse
import math
from dataclasses import dataclass

from . import indicators as ind

WARMUP, ROUNDS = 15, 20
NEED_BEFORE = 19      # 暖身第一天就要有 20 日均線，所以前面還要再多 19 天
BIG_MOVE = 4.0        # 單日漲跌超過幾 % 算大波動


@dataclass
class Features:
    total: float          # 20 天總漲跌（%）
    max_dd: float         # 最大回撤（%）
    max_runup: float      # 最大漲幅（%）
    low_at: int           # 最低點在第幾天（0 是開局那天）
    high_at: int
    rebound: float        # 最後一天比最低點高多少（%）
    giveback: float       # 最後一天比最高點低多少（%）
    r2: float             # 對數價格直線擬合的 R²
    vol: float            # 每日漲跌的標準差（%）
    big_days: int


def features(closes: list[float]) -> Features:
    """closes 是開局那天加上 20 個遊戲日，共 21 個收盤價。"""
    rets = [(closes[i] / closes[i - 1] - 1) * 100 for i in range(1, len(closes))]
    lo, hi = min(closes), max(closes)
    _, r2 = ind.linear_fit([math.log(c) for c in closes])
    return Features(
        total=(closes[-1] / closes[0] - 1) * 100,
        max_dd=ind.max_drawdown(closes),
        max_runup=ind.max_runup(closes),
        low_at=closes.index(lo), high_at=closes.index(hi),
        rebound=(closes[-1] / lo - 1) * 100,
        giveback=(1 - closes[-1] / hi) * 100,
        r2=r2, vol=ind.stdev(rets),
        big_days=sum(abs(r) >= BIG_MOVE for r in rets),
    )


def classify(f: Features) -> str:
    """依特徵判斷型態。順序有差：先抓反轉，再看單邊趨勢，最後才是盤整。"""
    n = ROUNDS
    middle = lambda i: 2 <= i <= n - 3
    if f.max_dd >= 12 and f.rebound >= 12 and middle(f.low_at):
        return 'V 型反轉'
    if f.max_runup >= 12 and f.giveback >= 12 and middle(f.high_at):
        return '倒 V'
    if f.total >= 10 and f.r2 >= 0.6:
        return '大漲'
    if f.total <= -10 and f.r2 >= 0.6:
        return '大跌'
    if f.total >= 5 and f.r2 >= 0.4:
        return '緩漲'
    if f.total <= -5 and f.r2 >= 0.4:
        return '緩跌'
    return '盤整'


def drama(f: Features) -> float:
    """
    戲劇性分數：波動越大、反轉越明顯，玩起來越刺激。
    最大的一段漲或跌 + 一半的總漲跌 + 每個大波動日 2 分，反轉型態再加 10 分。
    """
    score = max(f.max_dd, f.max_runup) + 0.5 * abs(f.total) + 2 * f.big_days
    if classify(f) in ('V 型反轉', '倒 V'):
        score += 10
    return score


@dataclass
class Candidate:
    start_index: int
    start: str            # 第一個遊戲日
    end: str
    kind: str
    score: float
    f: Features


def scan(rows: list[dict], top: int = 5) -> list[Candidate]:
    """rows 是依日期排好的日線（date、close…），回傳不互相重疊的前 top 名。"""
    closes = [r['close'] for r in rows]
    first = NEED_BEFORE + WARMUP
    cands = []
    for s in range(first, len(rows) - ROUNDS + 1):
        f = features(closes[s - 1:s + ROUNDS])
        cands.append(Candidate(s, rows[s]['date'], rows[s + ROUNDS - 1]['date'], classify(f), drama(f), f))
    cands.sort(key=lambda c: c.score, reverse=True)
    picked: list[Candidate] = []
    for c in cands:
        if all(abs(c.start_index - p.start_index) >= WARMUP + ROUNDS for p in picked):
            picked.append(c)
        if len(picked) == top:
            break
    return picked


# ------------------------------------------------------------------ 拿人工標記來對答案
LABEL_GROUPS = [('反彈', 'V'), ('V', 'V'), ('突破', '漲'), ('暴漲', '漲'), ('主升段', '漲'),
                ('崩盤', '跌'), ('反轉', '跌'), ('震盪', '盤整'), ('盤整', '盤整')]
KIND_GROUPS = {'V 型反轉': 'V', '倒 V': '跌', '大漲': '漲', '緩漲': '漲', '大跌': '跌', '緩跌': '跌', '盤整': '盤整'}


def label_group(label: str) -> str:
    """把人工寫的型態（例如「高檔崩盤後反彈」）歸到 V、漲、跌、盤整四大類。"""
    for word, group in LABEL_GROUPS:
        if word in label:
            return group
    return '盤整'


def check(path: str = 'scenarios.json') -> tuple[int, int, list[str]]:
    from .scenario import load_scenarios
    lines, hit = [], 0
    scenarios = load_scenarios(path)
    for sc in scenarios:
        f = features(sc.game_closes)
        kind = classify(f)
        ok = KIND_GROUPS[kind] == label_group(sc.type)
        hit += ok
        lines.append(f'{"✓" if ok else "✗"} {sc.name} {sc.period}　人工：{sc.type}　自動：{kind}'
                     f'　（漲跌 {f.total:+.1f}%、回撤 {f.max_dd:.1f}%、R² {f.r2:.2f}）')
    return hit, len(scenarios), lines


def main(argv=None):
    ap = argparse.ArgumentParser(description='台股生存戰：自動找劇本')
    ap.add_argument('--code', help='股票代號，例如 2330')
    ap.add_argument('--name', default='', help='股票名稱，只用在輸出的 CATALOG 那一行')
    ap.add_argument('--from', dest='start', default='2019-01-01')
    ap.add_argument('--to', dest='end', default='2024-12-31')
    ap.add_argument('--csv-dir', help='改讀 <資料夾>/<代號>.csv')
    ap.add_argument('--top', type=int, default=5)
    ap.add_argument('--check', action='store_true', help='拿 scenarios.json 的人工標記檢查型態判斷')
    args = ap.parse_args(argv)

    if args.check:
        hit, total, lines = check()
        print('\n'.join(lines))
        print(f'\n自動判斷和人工標記同一大類：{hit}/{total}')
        return
    if not args.code:
        ap.error('要給 --code，或用 --check')

    from .prices import load_csv, load_finmind
    rows = load_csv(args.code, args.csv_dir) if args.csv_dir else load_finmind(args.code, args.start, args.end)
    if len(rows) < NEED_BEFORE + WARMUP + ROUNDS:
        raise SystemExit(f'資料只有 {len(rows)} 天，至少要 {NEED_BEFORE + WARMUP + ROUNDS} 天')
    print(f'{args.code} 共 {len(rows)} 個交易日（{rows[0]["date"]} ~ {rows[-1]["date"]}），最有戲的 {args.top} 段：\n')
    for i, c in enumerate(scan(rows, args.top), 1):
        f = c.f
        print(f'{i}. {c.start} ~ {c.end}　{c.kind}　分數 {c.score:.0f}')
        print(f'   漲跌 {f.total:+.1f}%、最大回撤 {f.max_dd:.1f}%、最大漲幅 {f.max_runup:.1f}%、大波動 {f.big_days} 天')
        sid = f'{args.code}-{c.start[:7]}'
        print(f"   dict(id='{sid}', ticker='{args.code}.TW', name='{args.name or args.code}', start='{c.start}', type='{c.kind}'),\n")
    print('把喜歡的那一行貼進 generate_scenarios.py 的 CATALOG，再跑一次 generate_scenarios.py 就會變成新劇本。')


if __name__ == '__main__':
    main()
