"""
下載台股日線。每個函式都回傳 list[dict]：date(YYYY-MM-DD)、open、high、low、close、volume，依日期由舊到新。
generate_scenarios.py 和 stocklab.finder 共用。
"""
import csv
import json
import os
import time
import urllib.parse
import urllib.request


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
