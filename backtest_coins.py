"""Trend 4h (parameter standar, tidak diubah) di koin yang tidak dipakai saat memilih strategi.
Jalankan: python backtest_coins.py"""
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import pandas as pd
from backtest import OUT, START
from data import DIR, _candles, _funding, load
from engine import Config, metrics, run
from strategies import trend

OLD, NEW = ["BTCUSDT", "ETHUSDT"], ["SOLUSDT", "BNBUSDT", "XRPUSDT"]
SHOW = ["return%", "CAGR%", "maxDD%", "sharpe", "trade", "win%", "PF", "biaya", "funding"]


def fetch():
    with ThreadPoolExecutor(6) as ex:
        jobs = [ex.submit(_candles, s, "4h") for s in NEW if not (DIR / f"{s}_4h.csv").exists()]
        jobs += [ex.submit(_funding, s) for s in NEW if not (DIR / f"{s}_funding.csv").exists()]
        for j in jobs:
            j.result()


def years(e):
    y = e.groupby(e.index.year).last()
    return (100 * (y / y.shift(fill_value=1000.0) - 1)).to_dict()


def boot(e, B=20, N=5000):
    r = np.log(e.resample("1D").last()).diff().dropna().values
    i = (np.random.default_rng(0).integers(0, len(r) - B, (N, len(r) // B + 1))[..., None] + np.arange(B)).reshape(N, -1)[:, :len(r)]
    t = 100 * (np.exp(r[i].sum(1)) - 1)
    return {"p5": np.percentile(t, 5), "median": np.median(t), "p95": np.percentile(t, 95), "peluang rugi": (t < 0).mean()}


def main():
    pd.set_option("display.width", 220, "display.max_columns", 30, "display.float_format", "{:.2f}".format)
    fetch()
    D = {s: load(s, "4h") for s in OLD + NEW}
    end = min(d.index[-1] for d in D.values()) + pd.Timedelta("4h")
    for s in NEW:
        d = D[s]
        f = pd.read_csv(DIR / f"{s}_funding.csv", parse_dates=["time"])
        print(s, len(d), d.index[0], d.index[-1], "gap", d.index.to_series().diff().max(), "dup", d.index.duplicated().sum(), "nan", int(d.isna().sum().sum()),
              "| funding", len(f), "gap", f.time.diff().max(), "| gerak 4h terbesar %", round(100 * d.close.pct_change().abs().max(), 1),
              "| harga", d.close.iloc[0], d.close.min(), d.close.max(), d.close.iloc[-1])
    end = end.tz_localize(None)
    E, T, rows, extra = {}, {}, {}, {}
    for s, d in D.items():
        sig = trend(d)
        E[s], T[s] = run(d, sig, START, end)
        rows[s] = metrics(E[s], T[s])
        p = T[s].pnl.sort_values(ascending=False)
        c = d.close.loc[START:str(end)]
        extra[s] = {**{str(k): v for k, v in years(E[s]).items()},
                    **{f"biaya x{m}": metrics(*run(d, sig, START, end, Config(fee=.0005 * m, slip=.0002 * m)))["return%"] for m in (2, 3)},
                    "long $": p[T[s].arah > 0].sum(), "short $": p[T[s].arah < 0].sum(), "tanpa top5 $": p.iloc[5:].sum(), "tanpa top10 $": p.iloc[10:].sum(),
                    "beli&tahan%": 100 * (c.iloc[-1] / c.iloc[0] - 1), "BH maxDD%": 100 * (c / c.cummax() - 1).min(), **boot(E[s])}
    print("\n", pd.DataFrame(rows).T[SHOW]); x = pd.DataFrame(extra).T
    print("\n", x.iloc[:, :9].to_string()); print("\n", x.iloc[:, 9:].to_string())
    P = {}
    for n, g in (("BTC+ETH", OLD), ("SOL+BNB+XRP", NEW), ("5 koin", OLD + NEW)):
        e = sum(E[s] for s in g) / len(g)
        P[n] = {**metrics(e, pd.concat([T[s] for s in g])), **{str(k): v for k, v in years(e).items()}, **boot(e)}
    print("\n", pd.DataFrame(P).T.to_string())
    print("\nKorelasi return harian strategi\n", pd.DataFrame({s: e.resample("1D").last().pct_change() for s, e in E.items()}).corr())
    pd.DataFrame(rows).T.join(x).to_csv(OUT / "ringkasan_koin.csv")
    pd.concat([t.assign(simbol=s) for s, t in T.items()]).to_csv(OUT / "trades_koin.csv", index=False)


if __name__ == "__main__":
    main()
