"""Unduh candle & funding rate Binance USDT-M Futures (data publik, tanpa API key)."""
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import pandas as pd
import requests

BASE = "https://fapi.binance.com/fapi/v1"
DIR = Path(__file__).parent / "data"
SYMBOLS = ["BTCUSDT", "ETHUSDT"]
TIMEFRAMES = ["1h", "4h"]
WARMUP = pd.Timestamp("2023-09-01", tz="UTC")  # pemanasan indikator sebelum 2024


def _get(path, **params):
    err = None
    for i in range(6):
        try:
            r = requests.get(f"{BASE}/{path}", params=params, timeout=8)
            if r.status_code == 200:
                return r.json()
            err = f"HTTP {r.status_code}"
            if r.status_code in (418, 429):  # rate limit: patuhi jeda dari server
                time.sleep(min(int(r.headers.get("Retry-After", 10)), 60))
        except requests.RequestException as e:
            err = repr(e)
        time.sleep(min(2 ** i, 8))
    raise RuntimeError(f"gagal: {path} {params} {err}")


def _paginate(path, last_time, **params):
    rows, t = [], int(WARMUP.timestamp() * 1000)
    while True:
        b = _get(path, startTime=t, limit=1000, **params)
        rows += b
        if len(b) < 1000:
            return rows
        t = last_time(b[-1]) + 1
        time.sleep(0.2)


def _candles(s, tf):
    now = int(time.time() * 1000)
    rows = _paginate("klines", lambda r: r[0], symbol=s, interval=tf)
    rows = [r[:6] for r in rows if r[6] < now]  # buang candle yang belum tutup
    df = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"]).astype(float)
    df["time"] = pd.to_datetime(df["time"].astype("int64"), unit="ms", utc=True)
    df.to_csv(DIR / f"{s}_{tf}.csv", index=False)


def _funding(s):
    rows = _paginate("fundingRate", lambda r: r["fundingTime"], symbol=s)
    f = pd.DataFrame({"time": [r["fundingTime"] for r in rows], "rate": [float(r["fundingRate"]) for r in rows]})
    f["time"] = pd.to_datetime(f["time"], unit="ms", utc=True).dt.floor("h")
    f.to_csv(DIR / f"{s}_funding.csv", index=False)


def download():
    DIR.mkdir(exist_ok=True)
    with ThreadPoolExecutor(3) as ex:
        jobs = [ex.submit(_candles, s, tf) for s in SYMBOLS for tf in TIMEFRAMES]
        jobs += [ex.submit(_funding, s) for s in SYMBOLS]
        for j in jobs:
            j.result()


def load(symbol, tf):
    df = pd.read_csv(DIR / f"{symbol}_{tf}.csv", parse_dates=["time"]).set_index("time")
    f = pd.read_csv(DIR / f"{symbol}_funding.csv", parse_dates=["time"]).set_index("time")["rate"]
    df["funding"] = f.groupby(f.index.floor(tf)).sum().reindex(df.index).fillna(0.0)
    return df


if __name__ == "__main__":
    download()
    for s in SYMBOLS:
        f = pd.read_csv(DIR / f"{s}_funding.csv", parse_dates=["time"])
        print(s, "funding", len(f), f.time.min(), f.time.max(), "gap maks", f.time.diff().max(), "mean", f.rate.mean())
        for tf in TIMEFRAMES:
            d = load(s, tf)
            print(s, tf, len(d), d.index[0], d.index[-1], "gap maks", d.index.to_series().diff().max(),
                  "dup", d.index.duplicated().sum(), "nan", d.isna().sum().sum(),
                  "ohlc rusak", int(((d.high < d[["open", "close"]].max(axis=1)) | (d.low > d[["open", "close"]].min(axis=1))).sum()))
            print(d.close.groupby(d.index.year).agg(["first", "last", "min", "max"]))
