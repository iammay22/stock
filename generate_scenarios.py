#!/usr/bin/env python3
"""
台股生存戰：產生 scenarios.json

用法：
  pip install yfinance pandas
  python generate_scenarios.py                     # 用 yfinance 下載清單裡所有劇本
  python generate_scenarios.py --only 2603-2021-05 # 只重做某一檔
  python generate_scenarios.py --csv-dir csv       # 不連網，改讀 csv/<代號>.csv（欄位 date,open,high,low,close,volume）
  python generate_scenarios.py --embed app.js      # 順便把內建劇本寫進 app.js，沒有 scenarios.json 也能玩

人工微調：
  scenarios.json 裡每則快訊都有 "auto" 欄位。自己改過的快訊把 auto 改成 false，
  之後重跑腳本就不會被蓋掉。劇本的 story（結算揭曉文字）只要不是空字串也會保留。
"""
import argparse
import json
import math
import os
import random
import sys
from datetime import date, datetime, timedelta

import pandas as pd

WARMUP = 15   # 開局看得到的歷史天數
ROUNDS = 20   # 遊戲回合數
LOOKBACK = 40 # 往前多抓的天數，讓第一天就算得出 20 日均線和 RSI

# 精選劇本：start 是第一個遊戲回合的日期（實際用 >= 這天的第一個交易日）
# builtin=True 的會被 --embed 寫進 app.js 當離線劇本
CATALOG = [
    dict(id='2603-2021-05', ticker='2603.TW', name='長榮', start='2021-05-13', type='V 型反轉', builtin=True),
    dict(id='2330-2020-03', ticker='2330.TW', name='台積電', start='2020-03-09', type='高檔崩盤後反彈', builtin=True),
    dict(id='3231-2023-06', ticker='3231.TW', name='緯創', start='2023-06-14', type='主升段暴漲', builtin=True),
    dict(id='2317-2024-07', ticker='2317.TW', name='鴻海', start='2024-07-11', type='高檔崩盤', builtin=True),
    dict(id='2454-2023-08', ticker='2454.TW', name='聯發科', start='2023-08-21', type='盤整洗盤後突破', builtin=True),
    # 下面這些沒有手寫快訊，跑腳本時會自動產生
    dict(id='2330-2022-01', ticker='2330.TW', name='台積電', start='2022-01-17', type='高檔反轉'),
    dict(id='2603-2022-01', ticker='2603.TW', name='長榮', start='2022-01-05', type='高檔崩盤'),
    dict(id='2382-2023-05', ticker='2382.TW', name='廣達', start='2023-05-24', type='主升段暴漲'),
    dict(id='2317-2020-03', ticker='2317.TW', name='鴻海', start='2020-03-05', type='崩盤'),
    dict(id='2454-2020-11', ticker='2454.TW', name='聯發科', start='2020-11-10', type='主升段'),
    dict(id='3231-2024-03', ticker='3231.TW', name='緯創', start='2024-03-06', type='高檔震盪'),
]


# ---------------------------------------------------------------- 下載
def load_prices(item, csv_dir=None):
    code = item['ticker'].split('.')[0]
    if csv_dir:
        path = os.path.join(csv_dir, f'{code}.csv')
        df = pd.read_csv(path, parse_dates=['date']).set_index('date')
    else:
        import yfinance as yf
        start = datetime.strptime(item['start'], '%Y-%m-%d').date()
        df = yf.download(item['ticker'], start=start - timedelta(days=LOOKBACK * 2),
                         end=start + timedelta(days=ROUNDS * 2 + 10),
                         progress=False, auto_adjust=False)
        if df.empty:
            raise RuntimeError(f'{item["ticker"]} 抓不到資料')
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        df = df.rename(columns=str.lower)[['open', 'high', 'low', 'close', 'volume']]
    df = df[df['volume'] > 0].dropna()
    return df


# ---------------------------------------------------------------- 指標
def add_indicators(df):
    c = df['close']
    df['chg'] = c.pct_change() * 100
    df['ma5'] = c.rolling(5).mean()
    df['ma20'] = c.rolling(20).mean()
    df['vol20'] = df['volume'].rolling(20).mean()

    # KD(9,3,3)：K、D 起始 50，平滑係數 1/3（和前端看懂台股的算法一樣）
    lo9 = df['low'].rolling(9).min()
    hi9 = df['high'].rolling(9).max()
    k_list, d_list, k, d = [], [], 50.0, 50.0
    for i in range(len(df)):
        if pd.isna(lo9.iloc[i]):
            k_list.append(None); d_list.append(None); continue
        span = hi9.iloc[i] - lo9.iloc[i]
        rsv = 50.0 if span == 0 else (c.iloc[i] - lo9.iloc[i]) / span * 100
        k = k * 2 / 3 + rsv / 3
        d = d * 2 / 3 + k / 3
        k_list.append(k); d_list.append(d)
    df['k'] = k_list
    df['d'] = d_list

    # RSI(14)，Wilder 平滑
    diff = c.diff()
    gain = diff.clip(lower=0)
    loss = -diff.clip(upper=0)
    rsi = [None] * len(df)
    n = 14
    if len(df) > n:
        g = gain.iloc[1:n + 1].mean()
        l = loss.iloc[1:n + 1].mean()
        rsi[n] = 100.0 if l == 0 else 100 - 100 / (1 + g / l)
        for i in range(n + 1, len(df)):
            g = (g * (n - 1) + gain.iloc[i]) / n
            l = (l * (n - 1) + loss.iloc[i]) / n
            rsi[i] = 100.0 if l == 0 else 100 - 100 / (1 + g / l)
    df['rsi'] = rsi
    return df


def slice_window(df, start):
    idx = df.index.searchsorted(pd.Timestamp(start))
    if idx < WARMUP or idx + ROUNDS > len(df):
        raise RuntimeError(f'{start} 前後的交易日不夠（需要前 {WARMUP} 天、後 {ROUNDS} 天）')
    return df.iloc[idx - WARMUP: idx + ROUNDS].copy()


# ---------------------------------------------------------------- 籌碼（模擬）
def simulate_chips(win, seed, traps):
    """
    外資、投信的連買連賣天數。免費資料沒有乾淨的歷史法人買賣超，
    這裡用「之後幾天的實際走勢」加上雜訊模擬：外資看 2 天、約八成準；投信看 5 天、約六成五準。
    traps 是會騙人的快訊對應的 K 棒位置，那幾天外資一定站在真實方向，老手才抓得到破綻。
    """
    rnd = random.Random(seed)
    closes = list(win['close'])
    n = len(closes)

    def future(i, h):
        j = min(i + h, n - 1)
        return closes[j] - closes[i] if j > i else closes[i] - closes[max(i - 1, 0)]

    out, f_streak, t_streak = [], 0, 0
    for i in range(n):
        f_dir = 1 if future(i, 2) >= 0 else -1
        if i not in traps and rnd.random() > 0.8:
            f_dir = -f_dir
        t_dir = 1 if future(i, 5) >= 0 else -1
        if rnd.random() > 0.65:
            t_dir = -t_dir
        if i in traps:
            nxt = closes[min(i + 1, n - 1)] - closes[i]
            f_dir = 1 if nxt >= 0 else -1
        f_streak = f_streak + f_dir if f_streak * f_dir > 0 else f_dir
        t_streak = t_streak + t_dir if t_streak * t_dir > 0 else t_dir
        out.append({'foreign': f_streak, 'trust': t_streak})
    return out


# ---------------------------------------------------------------- 自動快訊
BULL_BIG = [
    ('🔥', '利多', '法說會釋出大單，訂單能見度看到明年', '盤前就有人在喊漲停，掛單排了一長串。'),
    ('🚀', '盤勢', '族群資金湧入，同業昨天全面攻高', '這檔還沒跟上，股版有人說是「落後補漲」。'),
    ('📣', '傳聞', '內線群組：大戶這兩天在默默吃貨', '消息來源不明，但已經轉傳到第三個群組了。'),
]
BEAR_BIG = [
    ('📉', '利空', '主要客戶傳出砍單，下季營收恐怕下修', '財經台主持人語氣很凝重。'),
    ('😱', '股版', 'PTT 股版一片哀號，散戶恐慌停損中', '有人貼出對帳單，紅字（是綠字）一整排。'),
    ('🧯', '盤勢', '國際股市重挫，期貨夜盤直接摜殺', '早餐店老闆都在討論要不要賣股票。'),
]
BULL_SMALL = [
    ('📰', '產業', '法人報告維持買進評等', '內容大概跟上一份差不多，目標價微調。'),
    ('💬', '股版', '鄉民：「拉回就是買點」', '這句話每天都有人說，今天按讚比較多。'),
]
BEAR_SMALL = [
    ('📰', '產業', '法人提醒：短線漲多，留意獲利了結', '報告最後一頁寫著「僅供參考」。'),
    ('💬', '股版', '鄉民：「量縮了，要下去了吧」', '底下回覆吵成一團。'),
]
NOISE = [
    ('☕', '盤勢', '大盤量縮整理，市場在等美國數據', '今天大概又是看戲的一天。'),
    ('😶', '股版', '股版今天在吵午餐要吃什麼', '跟這檔股票沒什麼關係，但很熱鬧。'),
    ('🧊', '盤勢', '外資今天買賣超都不大，觀望氣氛濃', '成交量縮到很多人都在滑手機。'),
]


def auto_news(win, seed):
    """第 i 則快訊在第 i 天盤前出現，預告的是下一根 K 棒（win 的 WARMUP+i 位置）。"""
    rnd = random.Random(seed)
    news, traps = [], set()
    for i in range(ROUNDS):
        row = win.iloc[WARMUP + i]
        chg = row['chg']
        spike = row['volume'] > 2 * row['vol20'] if not pd.isna(row['vol20']) else False
        big = abs(chg) > 4 or spike
        trap = rnd.random() < (0.4 if big else 0.25)
        up = chg >= 0
        if abs(chg) < 1 and not spike:
            pool, truth = NOISE, 'noise'
        else:
            bullish = up != trap
            pool = (BULL_BIG if bullish else BEAR_BIG) if big else (BULL_SMALL if bullish else BEAR_SMALL)
            truth = 'trap' if trap else 'real'
            if trap:
                traps.add(WARMUP + i - 1)
        icon, tag, title, body = rnd.choice(pool)
        news.append(dict(day=i + 1, date=str(row.name.date()), icon=icon, tag=tag,
                         title=title, body=body, truth=truth, auto=True))
    return news, traps


# ---------------------------------------------------------------- 組合
def r(v, d=2):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    return round(float(v), d)


def build(item, df, old=None):
    df = add_indicators(df)
    win = slice_window(df, item['start'])
    seed = sum(ord(ch) for ch in item['id'])
    news, traps = auto_news(win, seed)

    # 保留人工改過的快訊與揭曉文字
    if old:
        old_news = {n['day']: n for n in old.get('news', [])}
        for i, n in enumerate(news):
            o = old_news.get(n['day'])
            if o and o.get('auto') is False:
                news[i] = o
        traps = {WARMUP + n['day'] - 2 for n in news if n.get('truth') == 'trap'}

    chips = simulate_chips(win, seed, traps)
    candles = []
    for (ts, row), ch in zip(win.iterrows(), chips):
        candles.append(dict(
            t=str(ts.date()), o=r(row['open']), h=r(row['high']), l=r(row['low']), c=r(row['close']),
            v=int(round(row['volume'] / 1000)),  # 張
            chg=r(row['chg']), ma5=r(row['ma5']), ma20=r(row['ma20']),
            k=r(row['k'], 1), d=r(row['d'], 1), rsi=r(row['rsi'], 1),
            fi=ch['foreign'], it=ch['trust'],
        ))
    first, last = candles[WARMUP]['t'], candles[-1]['t']
    y, m = first[:4], int(first[5:7])
    return dict(
        id=item['id'], code=item['ticker'].split('.')[0], name=item['name'],
        period=f'{y} 年 {m} 月', start=first, end=last, type=item['type'],
        story=(old or {}).get('story', ''), builtin=bool(item.get('builtin')),
        warmup=WARMUP, rounds=ROUNDS, chipsSimulated=True,
        candles=candles, news=news,
    )


def embed(app_js, scenarios):
    with open(app_js, encoding='utf-8') as f:
        src = f.read()
    a, b = '/*BUILTIN_START*/', '/*BUILTIN_END*/'
    if a not in src or b not in src:
        sys.exit(f'{app_js} 裡找不到 {a} … {b} 標記')
    data = json.dumps([s for s in scenarios if s.get('builtin')], ensure_ascii=False, separators=(',', ':'))
    head, rest = src.split(a, 1)
    _, tail = rest.split(b, 1)
    with open(app_js, 'w', encoding='utf-8') as f:
        f.write(head + a + data + b + tail)
    print(f'已寫入 {app_js} 的內建劇本')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='scenarios.json')
    ap.add_argument('--csv-dir')
    ap.add_argument('--only', nargs='*')
    ap.add_argument('--builtin-only', action='store_true', help='只做 builtin 的劇本')
    ap.add_argument('--embed', metavar='APP_JS')
    args = ap.parse_args()

    old = {}
    if os.path.exists(args.out):
        with open(args.out, encoding='utf-8') as f:
            old = {s['id']: s for s in json.load(f).get('scenarios', [])}

    result = dict(old)
    for item in CATALOG:
        if args.only and item['id'] not in args.only:
            continue
        if args.builtin_only and not item.get('builtin'):
            continue
        try:
            df = load_prices(item, args.csv_dir)
            result[item['id']] = build(item, df, old.get(item['id']))
            print(f'OK  {item["id"]}')
        except Exception as e:  # 一檔失敗不影響其他檔
            print(f'略過 {item["id"]}：{e}')

    order = [c['id'] for c in CATALOG]
    scenarios = sorted(result.values(), key=lambda s: order.index(s['id']) if s['id'] in order else 999)
    out = dict(version=1, generated=str(date.today()), scenarios=scenarios)
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f'共 {len(scenarios)} 組劇本 → {args.out}')
    if args.embed:
        embed(args.embed, scenarios)


if __name__ == '__main__':
    main()
