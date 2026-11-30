#!/usr/bin/env python3
"""
台股生存戰：產生 scenarios.json

只用 Python 內建的功能，不需要裝任何套件（不需要 pandas，也不需要 yfinance）。
Windows 的應用程式控制原則常常會擋掉 pandas 的 DLL，所以預設改從 FinMind 抓歷史日線。

用法：
  python generate_scenarios.py --embed app.js        # 抓清單裡所有劇本，並把內建劇本寫進 app.js
  python generate_scenarios.py --only 2603-2021-05   # 只重做某一檔
  python generate_scenarios.py --csv-dir csv         # 不連網，改讀 csv/<代號>.csv（欄位 date,open,high,low,close,volume）
  python generate_scenarios.py --source yfinance     # 想用 yfinance 的話（需要自己裝好 yfinance 和 pandas）

FinMind 沒登入也能用，這份腳本只會發 11 次請求。如果有申請 token，可以設環境變數 FINMIND_TOKEN。

人工微調：
  scenarios.json 裡每則快訊都有 "auto" 欄位。自己改過的快訊把 auto 改成 false，
  之後重跑腳本就不會被蓋掉。劇本的 story（結算揭曉文字）只要不是空字串也會保留。
"""
import argparse
import csv
import json
import math
import os
import random
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

WARMUP = 15   # 開局看得到的歷史天數
ROUNDS = 20   # 遊戲回合數
LOOKBACK = 40 # 往前多抓的天數，讓第一天就算得出 20 日均線和 RSI

# 精選劇本：start 是第一個遊戲回合的日期（實際用 >= 這天的第一個交易日）
# builtin=True 的會被 --embed 寫進 app.js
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
# 每個載入函式都回傳 list[dict]：date(YYYY-MM-DD)、open、high、low、close、volume，依日期由舊到新

def clean(rows):
    rows = [r for r in rows if r['volume'] > 0 and None not in (r['open'], r['high'], r['low'], r['close'])]
    return sorted(rows, key=lambda r: r['date'])


def load_csv(code, csv_dir):
    path = os.path.join(csv_dir, f'{code}.csv')
    with open(path, encoding='utf-8-sig', newline='') as f:
        rows = [dict(date=x['date'][:10], open=float(x['open']), high=float(x['high']), low=float(x['low']),
                     close=float(x['close']), volume=float(x['volume'])) for x in csv.DictReader(f)]
    return clean(rows)


def load_finmind(code, start, end):
    q = dict(dataset='TaiwanStockPrice', data_id=code, start_date=start, end_date=end)
    token = os.environ.get('FINMIND_TOKEN')
    if token:
        q['token'] = token
    url = 'https://api.finmindtrade.com/api/v4/data?' + urllib.parse.urlencode(q)
    last_err = None
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (stock-survival)'})
            with urllib.request.urlopen(req, timeout=30) as resp:
                d = json.loads(resp.read().decode('utf-8'))
            if d.get('status') != 200:
                raise RuntimeError(f'FinMind 回應：{d.get("msg", d.get("status"))}')
            rows = [dict(date=x['date'], open=x['open'], high=x['max'], low=x['min'],
                         close=x['close'], volume=x['Trading_Volume']) for x in d.get('data', [])]
            if not rows:
                raise RuntimeError(f'{code} 在 {start} 到 {end} 沒有資料')
            return clean(rows)
        except Exception as e:  # 失敗就等一下再試一次
            last_err = e
            time.sleep(3)
    raise RuntimeError(f'{code} 抓不到資料：{last_err}')


def load_yfinance(ticker, start, end):
    import yfinance as yf  # 只有選 --source yfinance 才會用到，需要自己裝好 pandas
    df = yf.download(ticker, start=start, end=end, progress=False, auto_adjust=False)
    if df.empty:
        raise RuntimeError(f'{ticker} 抓不到資料')
    if hasattr(df.columns, 'get_level_values') and df.columns.nlevels > 1:
        df.columns = df.columns.get_level_values(0)
    df = df.rename(columns=str.lower)
    rows = [dict(date=str(ts.date()), open=float(x['open']), high=float(x['high']), low=float(x['low']),
                 close=float(x['close']), volume=float(x['volume'])) for ts, x in df.iterrows()]
    return clean(rows)


def load_prices(item, source, csv_dir=None):
    code = item['ticker'].split('.')[0]
    if csv_dir:
        return load_csv(code, csv_dir)
    start = datetime.strptime(item['start'], '%Y-%m-%d').date()
    a = (start - timedelta(days=LOOKBACK * 2)).isoformat()
    b = (start + timedelta(days=ROUNDS * 2 + 10)).isoformat()
    if source == 'yfinance':
        return load_yfinance(item['ticker'], a, b)
    rows = load_finmind(code, a, b)
    time.sleep(1)  # 對免費的服務客氣一點
    return rows


# ---------------------------------------------------------------- 指標
def add_indicators(rows):
    n_rows = len(rows)
    closes = [r['close'] for r in rows]

    def mean(vals):
        return sum(vals) / len(vals)

    for i, r in enumerate(rows):
        r['chg'] = (closes[i] / closes[i - 1] - 1) * 100 if i > 0 else None
        r['ma5'] = mean(closes[i - 4:i + 1]) if i >= 4 else None
        r['ma20'] = mean(closes[i - 19:i + 1]) if i >= 19 else None
        r['vol20'] = mean([x['volume'] for x in rows[i - 19:i + 1]]) if i >= 19 else None

    # KD(9,3,3)：K、D 起始 50，平滑係數 1/3（和前端看懂台股的算法一樣）
    k = d = 50.0
    for i, r in enumerate(rows):
        if i < 8:
            r['k'] = r['d'] = None
            continue
        w = rows[i - 8:i + 1]
        hi, lo = max(x['high'] for x in w), min(x['low'] for x in w)
        rsv = 50.0 if hi == lo else (r['close'] - lo) / (hi - lo) * 100
        k = k * 2 / 3 + rsv / 3
        d = d * 2 / 3 + k / 3
        r['k'], r['d'] = k, d

    # RSI(14)，Wilder 平滑
    n = 14
    for r in rows:
        r['rsi'] = None
    if n_rows > n:
        gain = [0.0] + [max(closes[i] - closes[i - 1], 0) for i in range(1, n_rows)]
        loss = [0.0] + [max(closes[i - 1] - closes[i], 0) for i in range(1, n_rows)]
        g, l = mean(gain[1:n + 1]), mean(loss[1:n + 1])
        rows[n]['rsi'] = 100.0 if l == 0 else 100 - 100 / (1 + g / l)
        for i in range(n + 1, n_rows):
            g = (g * (n - 1) + gain[i]) / n
            l = (l * (n - 1) + loss[i]) / n
            rows[i]['rsi'] = 100.0 if l == 0 else 100 - 100 / (1 + g / l)
    return rows


def slice_window(rows, start):
    idx = next((i for i, r in enumerate(rows) if r['date'] >= start), len(rows))
    if idx < WARMUP or idx + ROUNDS > len(rows):
        raise RuntimeError(f'{start} 前後的交易日不夠（需要前 {WARMUP} 天、後 {ROUNDS} 天）')
    return rows[idx - WARMUP: idx + ROUNDS]


# ---------------------------------------------------------------- 籌碼（模擬）
def simulate_chips(win, seed, traps):
    """
    外資、投信的連買連賣天數。免費資料沒有乾淨的歷史法人買賣超，
    這裡用「之後幾天的實際走勢」加上雜訊模擬：外資看 2 天、約八成準；投信看 5 天、約六成五準。
    traps 是會騙人的快訊對應的 K 棒位置，那幾天外資一定站在真實方向，老手才抓得到破綻。
    """
    rnd = random.Random(seed)
    closes = [r['close'] for r in win]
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
        row = win[WARMUP + i]
        chg = row['chg']
        spike = row['volume'] > 2 * row['vol20'] if row['vol20'] is not None else False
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
        news.append(dict(day=i + 1, date=row['date'], icon=icon, tag=tag,
                         title=title, body=body, truth=truth, auto=True))
    return news, traps


# ---------------------------------------------------------------- 組合
def r(v, d=2):
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    return round(float(v), d)


def build(item, rows, old=None):
    rows = add_indicators(rows)
    win = slice_window(rows, item['start'])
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
    for row, ch in zip(win, chips):
        candles.append(dict(
            t=row['date'], o=r(row['open']), h=r(row['high']), l=r(row['low']), c=r(row['close']),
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
    # newline='' 讓換行符號維持原樣，不然在 Windows 上整份 app.js 的換行都會被改掉
    with open(app_js, encoding='utf-8', newline='') as f:
        src = f.read()
    a, b = '/*BUILTIN_START*/', '/*BUILTIN_END*/'
    if a not in src or b not in src:
        sys.exit(f'{app_js} 裡找不到 {a} … {b} 標記')
    data = json.dumps([s for s in scenarios if s.get('builtin')], ensure_ascii=False, separators=(',', ':'))
    head, rest = src.split(a, 1)
    _, tail = rest.split(b, 1)
    with open(app_js, 'w', encoding='utf-8', newline='') as f:
        f.write(head + a + data + b + tail)
    print(f'已寫入 {app_js} 的內建劇本')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default='scenarios.json')
    ap.add_argument('--source', choices=['finmind', 'yfinance'], default='finmind')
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
            rows = load_prices(item, args.source, args.csv_dir)
            result[item['id']] = build(item, rows, old.get(item['id']))
            print(f'OK  {item["id"]}')
        except Exception as e:  # 一檔失敗不影響其他檔
            print(f'略過 {item["id"]}：{e}')

    order = [c['id'] for c in CATALOG]
    scenarios = sorted(result.values(), key=lambda s: order.index(s['id']) if s['id'] in order else 999)
    out = dict(version=1, generated=str(date.today()), scenarios=scenarios)
    with open(args.out, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f'共 {len(scenarios)} 組劇本，已寫入 {args.out}')
    if args.embed:
        embed(args.embed, scenarios)


if __name__ == '__main__':
    main()
