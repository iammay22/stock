"""
回測引擎：讓每種策略在每組劇本上照遊戲規則玩一遍，算出報酬率、最大回撤、勝率、夏普值。

用法（在專案資料夾執行）：
  python -m stocklab.backtest                 # 回測全部劇本，寫出 strategies.json 和 reports/
  python -m stocklab.backtest --monkeys 2000  # 猴子多跑幾隻，分布會更平滑
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import statistics
from dataclasses import dataclass, asdict
from datetime import date

from . import indicators as ind
from .account import Account
from .scenario import MarketView, Scenario, load_scenarios
from .strategies import ALL, RIVALS, Monkey, Oracle, Strategy

MODES = ('normal', 'risk')
TRADING_DAYS = 252


@dataclass
class Result:
    strategy: str
    scenario: str
    mode: str
    ret: float            # 總報酬率（%）
    max_dd: float         # 最大回撤（%）
    trades: int
    win_rate: float | None
    sharpe: float | None
    busted: bool
    days: int             # 玩了幾天（爆倉會提早結束）


def run(strategy: Strategy, sc: Scenario, mode: str, seed: int = 0) -> Result:
    """照 app.js 的流程跑一局：每天先讓策略下單，再推進到下一天，最後自動平倉。"""
    acct = Account(mode)
    strategy.reset(sc, mode, random.Random(seed))
    W, R = sc.warmup, sc.rounds
    equity = [acct.equity(sc.candles[W - 1].c)]
    day, busted = 0, False
    while day < R:
        today = W - 1 + day
        acct.day = day
        price = sc.candles[today].c
        view = MarketView(sc.candles, today, day, R)
        for action in strategy.decide(view, acct):
            acct.act(action, price)
        day += 1
        equity.append(acct.equity(sc.candles[W - 1 + day].c))
        if acct.is_busted(sc.candles[W - 1 + day].c):
            busted = True
            break
    acct.close_all(sc.candles[W - 1 + day].c)
    equity[-1] = acct.cash
    return Result(
        strategy=strategy.key, scenario=sc.id, mode=mode,
        ret=(acct.cash / acct.rules.start_cash - 1) * 100,
        max_dd=ind.max_drawdown(equity),
        trades=len(acct.trades), win_rate=acct.win_rate,
        sharpe=sharpe(equity), busted=busted, days=day,
    )


def sharpe(equity: list[float]) -> float | None:
    """年化夏普值：每日報酬的平均 ÷ 標準差 × √252。報酬都一樣（例如一直空手）時算不出來，回傳 None。"""
    rets = [equity[i] / equity[i - 1] - 1 for i in range(1, len(equity))]
    sd = ind.stdev(rets)
    if sd < 1e-12:
        return None
    return statistics.fmean(rets) / sd * math.sqrt(TRADING_DAYS)


def quantiles(values: list[float], step: int = 5) -> list[float]:
    """0%、5%、10% … 100% 的分位數，前端用內插就能算出玩家贏過幾成的猴子。"""
    xs = sorted(values)
    out = []
    for p in range(0, 101, step):
        pos = (len(xs) - 1) * p / 100
        lo, hi = math.floor(pos), math.ceil(pos)
        out.append(xs[lo] + (xs[hi] - xs[lo]) * (pos - lo))
    return out


def beat_ratio(ret: float, qs: list[float]) -> float:
    """在分位數表裡反查：報酬率 ret 贏過幾 % 的猴子（和前端用同一個算法）。"""
    if ret <= qs[0]:
        return 0.0
    if ret >= qs[-1]:
        return 100.0
    step = 100 / (len(qs) - 1)
    for i in range(1, len(qs)):
        if ret <= qs[i]:
            span = qs[i] - qs[i - 1]
            frac = 1.0 if span == 0 else (ret - qs[i - 1]) / span
            return (i - 1 + frac) * step
    return 100.0


def monkey_returns(sc: Scenario, mode: str, n: int, base_seed: int = 0) -> list[float]:
    m = Monkey()
    return [run(m, sc, mode, seed=base_seed + i).ret for i in range(n)]


def backtest_all(scenarios: list[Scenario], monkeys: int = 1000) -> tuple[list[Result], dict]:
    results: list[Result] = []
    monkey_q: dict = {}
    for sc in scenarios:
        seed0 = sum(ord(ch) for ch in sc.id) * 10_000
        for mode in MODES:
            for cls in ALL:
                if cls is Monkey:
                    continue
                results.append(run(cls(), sc, mode))
            monkey_q[(sc.id, mode)] = quantiles(monkey_returns(sc, mode, monkeys, seed0))
    return results, monkey_q


# ------------------------------------------------------------------ 輸出
def to_game_json(scenarios: list[Scenario], results: list[Result], monkey_q: dict, monkeys: int) -> dict:
    """給遊戲讀的精簡版：每組劇本、每種模式，各策略的報酬率和猴子的分位數。"""
    table: dict = {}
    for r in results:
        table.setdefault(r.scenario, {}).setdefault(r.mode, {})[r.strategy] = round(r.ret, 1)
    for (sid, mode), qs in monkey_q.items():
        table[sid][mode]['monkey'] = [round(q, 1) for q in qs]
    return dict(
        version=1, generated=str(date.today()), monkeys=monkeys,
        strategies=[dict(key=c.key, name=c.name, desc=c.desc) for c in RIVALS + [Oracle]],
        results=table,
    )


def summarize(results: list[Result], mode: str) -> list[dict]:
    """每種策略在所有劇本上的平均表現。"""
    rows = []
    for cls in ALL:
        rs = [r for r in results if r.strategy == cls.key and r.mode == mode]
        if not rs:
            continue
        sharpes = [r.sharpe for r in rs if r.sharpe is not None]
        wrs = [r.win_rate for r in rs if r.win_rate is not None]
        rows.append(dict(
            key=cls.key, name=cls.name, cheats=cls.cheats,
            avg_ret=statistics.fmean(r.ret for r in rs),
            med_ret=statistics.median(r.ret for r in rs),
            win_scen=sum(r.ret > 0 for r in rs), n=len(rs),
            avg_dd=statistics.fmean(r.max_dd for r in rs),
            avg_trades=statistics.fmean(r.trades for r in rs),
            win_rate=statistics.fmean(wrs) * 100 if wrs else None,
            sharpe=statistics.fmean(sharpes) if sharpes else None,
            busted=sum(r.busted for r in rs),
        ))
    return rows


def fmt(v, d=1, pct=False, sign=False):
    if v is None:
        return '—'
    s = f'{v:+.{d}f}' if sign else f'{v:.{d}f}'
    return s + ('%' if pct else '')


def markdown_report(scenarios: list[Scenario], results: list[Result], monkey_q: dict, monkeys: int) -> str:
    mode_name = {'normal': '普通模式', 'risk': '槓桿模式'}
    lines = ['# 策略回測報告', '',
             f'產生日期：{date.today()}　劇本數：{len(scenarios)}　每組劇本的猴子數：{monkeys}', '',
             '每種策略都照遊戲規則交易：本金 100 萬、手續費 0.1425%（最低 20 元）、賣出交易稅 0.3%，最後一天自動平倉。',
             '「偷看明天的作弊仔」知道隔天漲跌，是這段行情理論上能賺到的上限，不算正常對手。', '']
    for mode in MODES:
        lines += [f'## {mode_name[mode]}：平均表現', '',
                  '| 策略 | 平均報酬 | 中位數 | 賺錢的劇本 | 平均最大回撤 | 平均交易次數 | 勝率 | 夏普值 | 爆倉 |',
                  '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
        for s in summarize(results, mode):
            lines.append(f"| {s['name']} | {fmt(s['avg_ret'], sign=True, pct=True)} | {fmt(s['med_ret'], sign=True, pct=True)} "
                         f"| {s['win_scen']}/{s['n']} | {fmt(s['avg_dd'], pct=True)} | {fmt(s['avg_trades'])} "
                         f"| {fmt(s['win_rate'], 0, pct=True)} | {fmt(s['sharpe'], 2)} | {s['busted']} |")
        lines.append('')
    keys = [c.key for c in RIVALS + [Oracle]]
    names = {c.key: c.name for c in ALL}
    for mode in MODES:
        lines += [f'## {mode_name[mode]}：各劇本報酬率', '',
                  '| 劇本 | 型態 | 價格漲跌 | ' + ' | '.join(names[k] for k in keys) + ' | 猴子中位數 |',
                  '|---|---|---:|' + '---:|' * (len(keys) + 1)]
        by = {(r.scenario, r.strategy): r for r in results if r.mode == mode}
        for sc in scenarios:
            cells = []
            for k in keys:
                r = by[(sc.id, k)]
                cells.append(fmt(r.ret, sign=True) + ('（爆倉）' if r.busted else ''))
            med = monkey_q[(sc.id, mode)][10]
            lines.append(f'| {sc.name} {sc.period} | {sc.type} | {fmt(sc.buy_and_hold(), sign=True)} | '
                         + ' | '.join(cells) + f' | {fmt(med, sign=True)} |')
        lines.append('')
    return '\n'.join(lines)


def svg_bar_chart(rows: list[dict], title: str) -> str:
    """不靠 matplotlib，直接寫 SVG 畫橫條圖。紅色是賺、綠色是賠（台股習慣）。"""
    rows = [r for r in rows if not r['cheats']]
    w, bar_h, gap, left, top = 640, 30, 14, 150, 56
    h = top + len(rows) * (bar_h + gap) + 30
    vmax = max(abs(r['avg_ret']) for r in rows) or 1
    half = (w - left - 60) / 2
    zero = left + half
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
           f'font-family="Arial, \'Microsoft JhengHei\', \'Noto Sans TC\', sans-serif">',
           f'<rect width="{w}" height="{h}" fill="#ffffff"/>',
           f'<text x="20" y="32" font-size="18" font-weight="bold" fill="#1f2328">{title}</text>',
           f'<line x1="{zero}" y1="{top - 8}" x2="{zero}" y2="{h - 22}" stroke="#d0d7de"/>']
    for i, r in enumerate(rows):
        y = top + i * (bar_h + gap)
        v = r['avg_ret']
        length = abs(v) / vmax * half
        x = zero if v >= 0 else zero - length
        color = '#e5484d' if v >= 0 else '#1baf7a'
        out.append(f'<text x="{left - 12}" y="{y + bar_h * 0.68}" font-size="14" text-anchor="end" fill="#1f2328">{r["name"]}</text>')
        out.append(f'<rect x="{x:.1f}" y="{y}" width="{max(length, 1):.1f}" height="{bar_h}" rx="3" fill="{color}"/>')
        tx = zero + length + 6 if v >= 0 else zero - length - 6
        anchor = 'start' if v >= 0 else 'end'
        out.append(f'<text x="{tx:.1f}" y="{y + bar_h * 0.68}" font-size="13" text-anchor="{anchor}" fill="#57606a">{v:+.1f}%</text>')
    out.append(f'<text x="{w - 20}" y="{h - 6}" font-size="11" text-anchor="end" fill="#8c959f">台股生存戰 by may22</text>')
    out.append('</svg>')
    return '\n'.join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description='台股生存戰：策略回測')
    ap.add_argument('--scenarios', default='scenarios.json')
    ap.add_argument('--out', default='strategies.json', help='給遊戲讀的結果')
    ap.add_argument('--report-dir', default='reports')
    ap.add_argument('--monkeys', type=int, default=1000, help='每組劇本、每種模式跑幾隻猴子')
    args = ap.parse_args(argv)

    scenarios = load_scenarios(args.scenarios)
    if not scenarios:
        raise SystemExit(f'{args.scenarios} 裡沒有劇本，先跑 generate_scenarios.py')
    results, monkey_q = backtest_all(scenarios, args.monkeys)

    with open(args.out, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(to_game_json(scenarios, results, monkey_q, args.monkeys), f, ensure_ascii=False, separators=(',', ':'))
    os.makedirs(args.report_dir, exist_ok=True)
    with open(os.path.join(args.report_dir, 'backtest.md'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(markdown_report(scenarios, results, monkey_q, args.monkeys) + '\n')
    with open(os.path.join(args.report_dir, 'backtest.csv'), 'w', encoding='utf-8-sig', newline='') as f:
        import csv
        w = csv.DictWriter(f, fieldnames=list(asdict(results[0]).keys()))
        w.writeheader()
        w.writerows(asdict(r) for r in results)
    for mode, label in (('normal', '普通模式'), ('risk', '槓桿模式')):
        with open(os.path.join(args.report_dir, f'avg_return_{mode}.svg'), 'w', encoding='utf-8', newline='\n') as f:
            f.write(svg_bar_chart(summarize(results, mode), f'各策略在 {len(scenarios)} 組劇本的平均報酬率（{label}）'))

    print(f'回測完成：{len(scenarios)} 組劇本 × 2 種模式，每組 {args.monkeys} 隻猴子')
    for mode, label in (('normal', '普通模式'), ('risk', '槓桿模式')):
        print(f'\n[{label}]')
        print(f'{"策略":<12}{"平均報酬":>10}{"最大回撤":>10}{"賺錢劇本":>10}')
        for s in summarize(results, mode):
            print(f'{s["name"]:<12}{s["avg_ret"]:>+9.1f}%{s["avg_dd"]:>9.1f}%{s["win_scen"]:>7}/{s["n"]}')
    print(f'\n已寫出 {args.out}、{args.report_dir}/backtest.md、backtest.csv、avg_return_*.svg')


if __name__ == '__main__':
    main()
