"""Candle 5m dari arsip bulanan resmi Binance (paralel, bisa dilanjutkan); bulan berjalan dari API. 15m dibentuk dari 5m."""
import io
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
import pandas as pd
import requests
from data import DIR, SYMBOLS, _get

URL = "https://data.binance.vision/data/futures/um/monthly/klines/{s}/5m/{s}-5m-{m}.zip"
COLS = ["time", "open", "high", "low", "close", "volume"]
FIRST = "2023-09"


def _month(a):
    s, m = a
    f = DIR / "5m" / f"{s}-{m}.csv"
    if f.exists():
        return
    for i in range(6):
        try:
            r = requests.get(URL.format(s=s, m=m), timeout=10)
            if r.status_code == 200:
                with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                    df = pd.read_csv(z.open(z.namelist()[0]), header=None, usecols=range(6), names=COLS, dtype=str)
                df[df.time.str.isdigit()].to_csv(f, index=False)
                return
            if r.status_code == 404:
                break
        except requests.RequestException:
            pass
        time.sleep(min(2 ** i, 8))
    raise RuntimeError(f"gagal {s} {m}")


def _current(s, m):
    rows, t = [], int(pd.Timestamp(m, tz="UTC").timestamp() * 1000)
    while True:
        b = _get("klines", symbol=s, interval="5m", startTime=t, limit=1000)
        rows += b
        if len(b) < 1000:
            break
        t = b[-1][0] + 1
    now = time.time() * 1000
    return pd.DataFrame([r[:6] for r in rows if r[6] < now], columns=COLS)


def download(symbols=SYMBOLS):
    (DIR / "5m").mkdir(parents=True, exist_ok=True)
    cur = pd.Timestamp.now(tz="UTC").strftime("%Y-%m")
    months = [str(p) for p in pd.period_range(FIRST, cur, freq="M")][:-1]
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(_month, [(s, m) for s in symbols for m in months]))
        last = list(ex.map(lambda s: _current(s, cur), symbols))
    for s, c in zip(symbols, last):
        df = pd.concat([pd.read_csv(DIR / "5m" / f"{s}-{m}.csv") for m in months] + [c]).astype(float)
        df["time"] = pd.to_datetime(df["time"].astype("int64"), unit="ms", utc=True)
        df.to_csv(DIR / f"{s}_5m.csv", index=False)


def load_ltf(symbol, tf):
    df = pd.read_csv(DIR / f"{symbol}_5m.csv", parse_dates=["time"]).set_index("time")
    if tf != "5m":
        tf = tf.replace("m", "min")  # di pandas, "15m" berarti 15 bulan
        n = df.close.resample(tf).size()
        df = df.resample(tf).agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
        df = df[n == pd.Timedelta(tf) / pd.Timedelta("5min")]
    f = pd.read_csv(DIR / f"{symbol}_funding.csv", parse_dates=["time"]).set_index("time")["rate"]
    df["funding"] = f.reindex(df.index).fillna(0.0)
    return df


if __name__ == "__main__":
    download()
    from data import load
    for s in SYMBOLS:
        d, h = load_ltf(s, "5m"), load(s, "1h")
        r = d.resample("1h").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).reindex(h.index)
        print(s, len(d), d.index[0], d.index[-1], "gap maks", d.index.to_series().diff().max(), "dup", d.index.duplicated().sum(),
              "nan", int(d.isna().sum().sum()), "| 1h yang beda dari API:", int(((r / h[r.columns] - 1).abs() > 1e-9).any(axis=1).sum()))
