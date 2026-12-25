"""Bot futures untuk 5 koin. TANPA uang nyata.
  python bot.py                    paper trading, dua strategi dengan modal terpisah, tanpa API key
  python bot.py --strategy trend   hanya trend 4h (atau: ema5m = arah EMA 4h, entry 5m)
  python bot.py --mode testnet     trend 4h di Binance Futures Testnet (key di file .env)
  python bot.py --status           lihat modal, posisi, dan trade
  python bot.py --once             satu putaran lalu berhenti"""
import argparse
import csv
import json
import logging
import os
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
import pandas as pd
import requests
from bot_core import EMA5M, H4, TREND, equity, new_state, step
from brokers import ApiError, PaperBroker, TestnetBroker
from strategies import trend
from strategies_mtf import ema_bias, ema_entry

LIVE = "https://fapi.binance.com/fapi/v1"  # hanya membaca harga publik
SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"]
NAMES = {"trend": "Trend 4h", "ema5m": "EMA 4h + entry 5m"}
MIN = 60_000
HERE = Path(__file__).parent
DIR = HERE / "bot_state"
log = logging.getLogger("bot")


def public(path, base=LIVE, **p):
    for i in range(4):
        try:
            r = requests.get(f"{base}/{path}", params=p, timeout=10)
            if r.status_code == 200:
                return r.json()
            err = f"HTTP {r.status_code}"
            if r.status_code in (418, 429):
                time.sleep(min(int(r.headers.get("Retry-After", 10)), 60))
        except requests.RequestException as e:
            err = type(e).__name__
        time.sleep(1 + i)
    raise ConnectionError(f"{path}: {err}")


def filters(base):
    out = {}
    for s in public("exchangeInfo", base)["symbols"]:
        if s["symbol"] in SYMBOLS:
            f = {x["filterType"]: x for x in s["filters"]}
            out[s["symbol"]] = {"step": f["MARKET_LOT_SIZE"]["stepSize"], "tick": f["PRICE_FILTER"]["tickSize"],
                                "min_notional": float(f["MIN_NOTIONAL"]["notional"])}
    return out


def candles(sym, tf, boundary, n):
    """n candle terakhir; yang paling akhir harus tutup tepat di `boundary` (ms)."""
    k = public("klines", symbol=sym, interval=tf, endTime=boundary - 1, limit=n)
    if k[-1][6] + 1 != boundary:
        raise ConnectionError(f"{sym}: candle {tf} belum tersedia")
    return pd.DataFrame([[float(x) for x in r[1:6]] for r in k], columns=["open", "high", "low", "close", "volume"],
                        index=pd.to_datetime([r[0] for r in k], unit="ms", utc=True))


def as_signal(r):
    return {**{c: bool(r[c]) for c in ("long", "short", "xlong", "xshort")}, "atr": float(r["atr"])}


def signal(sym, boundary):
    return as_signal(trend(candles(sym, "4h", boundary, 1500)).iloc[-1])


def ema5m_signal(bias, d5):
    """bias = baris terakhir ema_bias dari candle 4h yang sudah tutup; d5 = candle 5m (minimal 400)."""
    x = pd.DataFrame({k: float(bias[k]) for k in ("up", "dn", "atr")}, index=d5.index)
    return as_signal(ema_entry(d5, x, EMA5M.stop_atr, EMA5M.target, False, "4h").iloc[-1])


BIAS, KL = {}, {}  # cache arah 4h per koin, dan candle 1m per putaran


def signal_ema5m(sym, boundary):
    b4 = boundary // H4 * H4
    if BIAS.get(sym, (0,))[0] != b4:
        BIAS[sym] = (b4, ema_bias(candles(sym, "4h", b4, 1500)).iloc[-1])
    return ema5m_signal(BIAS[sym][1], candles(sym, "5m", boundary, 500))


def minutes(sym, start):
    if (sym, start) not in KL:
        KL[sym, start] = public("klines", symbol=sym, interval="1m", startTime=start, limit=1000)
    return KL[sym, start]


def prefetch(bots):
    """Ambil candle 1m semua koin sekaligus; strategi yang sama posisinya memakai data yang sama."""
    KL.clear()

    def one(a):
        try:
            minutes(*a)
        except ConnectionError:
            pass  # dicoba lagi dan dicatat saat koin itu diproses
    with ThreadPoolExecutor(5) as ex:
        list(ex.map(one, {(s, b.s["coins"][s]["last"]) for b in bots for s in SYMBOLS}))
        now = int(time.time() * 1000)

        def warm(a):  # hitung sinyal yang akan dibutuhkan putaran ini
            b, sym = a
            st = b.s["coins"][sym]
            ends = [r[6] + 1 for r in KL.get((sym, st["last"]), []) if r[6] < now - 1000]
            if ends and now - ends[-1] <= b.cfg.stale:
                bd = ends[-1] // b.cfg.bar * b.cfg.bar
                if bd > st["last"] or st["sync"]:
                    try:
                        b.get_signal(sym, bd)
                    except ConnectionError:
                        pass
        list(ex.map(warm, [(b, s) for b in bots for s in SYMBOLS]))


def files(mode, strat):
    base = mode if strat == "trend" else f"{mode}_{strat}"
    return DIR / f"{base}.json", DIR / f"{base}_trades.csv"


class Bot:
    def __init__(self, mode, capital, strat="trend"):
        self.mode, self.strat, self.cfg = mode, strat, {"trend": TREND, "ema5m": EMA5M}[strat]
        self.file, self.csv = files(mode, strat)
        if self.file.exists():
            self.s = json.loads(self.file.read_text())
        else:
            now = int(public("time")["serverTime"]) // MIN * MIN
            self.s = {"coins": {s: new_state(capital / len(SYMBOLS), now) for s in SYMBOLS}, "peak": capital, "halt": False}
        self.cache, self.recorded = {}, None
        if mode == "paper":
            self.broker = PaperBroker(filters(LIVE))
        else:
            key, sec = os.environ.get("BINANCE_TESTNET_KEY"), os.environ.get("BINANCE_TESTNET_SECRET")
            if not key or not sec:
                sys.exit("API key testnet belum diisi. Salin .env.example menjadi .env, lalu isi key dari testnet Anda.")
            self.broker = TestnetBroker(filters("https://testnet.binancefuture.com/fapi/v1"), key, sec, self.save, log.warning)
            bal = self.broker.setup(SYMBOLS, self.cfg.max_lev)
            need = sum(c["cash"] for c in self.s["coins"].values())
            log.info("Saldo testnet tersedia %.2f USDT, dipakai bot %.2f", bal, need)
            if bal < need and not any(c["pos"] for c in self.s["coins"].values()):
                log.warning("Saldo testnet lebih kecil dari modal bot; sebagian order bisa ditolak")
        self.save()

    def save(self):
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.s, indent=1))
        for i in range(20):  # Windows menolak penggantian selama file sedang dibaca program lain
            try:
                return os.replace(tmp, self.file)
            except PermissionError:
                if i == 19:
                    raise
                time.sleep(0.05)

    def record(self, eq):
        """Catat modal tiap 5 menit untuk grafik dashboard."""
        t = int(time.time()) // 300 * 300
        if t != self.recorded:
            with open(self.file.with_name(self.file.stem + "_equity.csv"), "a") as f:
                f.write(f"{t},{eq:.4f}\n")
            self.recorded = t

    def say(self, msg, *a):
        log.info(f"[{self.strat}] {msg}", *a)

    def on_trade(self, t):
        new = not self.csv.exists()
        iso = lambda ms: datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M")
        with open(self.csv, "a", newline="") as f:
            w = csv.DictWriter(f, list(t))
            if new:
                w.writeheader()
            w.writerow({**t, "masuk": iso(t["masuk"]), "keluar": iso(t["keluar"])})
        self.say("%s: KELUAR (%s) @ %g, hasil %+.2f USDT", t["simbol"], t["alasan"], t["harga_keluar"], t["pnl"])

    def get_signal(self, sym, boundary):
        if self.cache.get(sym, (0,))[0] != boundary:
            x = (signal if self.strat == "trend" else signal_ema5m)(sym, boundary)
            self.cache[sym] = (boundary, x)
            arah = "turun" if x["xlong"] else "naik" if x["xshort"] else "lemah"
            self.s.setdefault("arah", {})[sym] = arah
            if x["long"] or x["short"] or boundary % H4 == 0:
                self.say("%s: tren 4h %s, sinyal %s", sym, arah, "LONG" if x["long"] else "SHORT" if x["short"] else "tidak ada")
        return self.cache[sym][1]

    def update(self, sym):
        st = self.s["coins"][sym]
        while True:
            now = int(time.time() * 1000)
            k = [r for r in minutes(sym, st["last"]) if r[6] < now - 1000]
            if not k:
                return
            rates = {}
            if st["pos"] and any(r[0] % (60 * MIN) == 0 for r in k):
                rates = {int(f["fundingTime"]) // MIN * MIN: float(f["fundingRate"])
                         for f in public("fundingRate", symbol=sym, startTime=k[0][0], endTime=k[-1][6], limit=1000)}
            for r in k:
                c = (r[0], r[6] + 1, *(float(x) for x in r[1:5]))
                live, sig = now - c[1] <= self.cfg.stale, None
                if live and c[1] % self.cfg.bar == 0:
                    sig = self.get_signal(sym, c[1])
                elif live and st["sync"]:  # susulan: hanya geser stop / keluar, tidak membuka posisi
                    sig = {**self.get_signal(sym, c[1] // self.cfg.bar * self.cfg.bar), "long": False, "short": False}
                step(sym, st, c, rates.get(c[0], 0.0), sig, live, self.broker, self.cfg, not self.s["halt"], self.on_trade, self.say)
            self.save()
            if len(k) < 900:
                return

    def cycle(self):
        self.broker.refresh()
        for s in SYMBOLS:
            if self.mode == "testnet" and self.broker.amt.get(s) and not self.s["coins"][s]["pos"]:
                log.error("%s: ada posisi %s di testnet yang tidak tercatat dan TIDAK dijaga stop bot. Periksa dan tutup manual.", s, self.broker.amt[s])
            try:
                self.update(s)
            except (ApiError, ConnectionError, requests.RequestException) as e:
                log.error("[%s] %s dilewati putaran ini: %s", self.strat, s, e)
            finally:
                self.save()
        eq = sum(equity(c) for c in self.s["coins"].values())
        self.s["peak"] = max(self.s["peak"], eq)
        halt = eq < self.s["peak"] * (1 - self.cfg.halt_dd)
        if halt and not self.s["halt"]:
            self.s["halt"] = True  # tetap menahan sampai pengguna menjalankan --resume
            log.warning("[%s] Modal turun %.0f%% dari puncak. Entry baru DITAHAN; posisi lama tetap dijaga.", self.strat, self.cfg.halt_dd * 100)
        self.save()
        try:
            self.record(eq)
        except OSError as e:
            log.warning("[%s] Riwayat modal tidak tercatat: %s", self.strat, e)

    def summary(self):
        c = self.s["coins"]
        self.say("Aktif. Modal %.2f USDT, posisi: %s", sum(equity(x) for x in c.values()),
                 ", ".join(f"{s[:-4]} {'long' if x['pos'] > 0 else 'short'}" for s, x in c.items() if x["pos"]) or "tidak ada")


def run(bots):
    hour = None
    while True:
        prefetch(bots)
        for b in bots:
            try:
                b.cycle()
            except Exception:
                log.exception("[%s] Putaran gagal, dicoba lagi menit berikutnya", b.strat)
        if (h := time.gmtime().tm_hour) != hour:
            hour = h
            for b in bots:
                b.summary()
        time.sleep(60 - time.time() % 60 + 3)


def status(mode, strat):
    """Cetak satu strategi; return (modal sekarang, modal awal)."""
    f, t = files(mode, strat)
    print(f"\n== {NAMES[strat]} ({mode}) ==")
    if not f.exists():
        print("  Belum pernah dijalankan.")
        return 0.0, 0.0
    s = json.loads(f.read_text())
    if s["halt"]:
        print("  ENTRY BARU DITAHAN")
    for k, c in s["coins"].items():
        p = f"{'LONG' if c['pos'] > 0 else 'SHORT'} {c['qty']:g} @ {c['entry']:g}, stop {c['stop']:g}" if c["pos"] else "tanpa posisi"
        if c["pos"] and c.get("goal"):
            p += f", target {c['goal']:g}"
        print(f"  {k:8} modal {equity(c):9.2f}  harga {c['price']:<10g} {p}")
    a, b = sum(equity(c) for c in s["coins"].values()), sum(c["start"] for c in s["coins"].values())
    print(f"  TOTAL    {a:.2f} USDT ({100 * (a / b - 1):+.2f}%), turun dari puncak {100 * (1 - a / max(s['peak'], a)):.2f}%")
    print("  Data terakhir:", datetime.fromtimestamp(min(c["last"] for c in s["coins"].values()) / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
    if t.exists():
        d = pd.read_csv(t)
        print(f"  Trade selesai {len(d)}, menang {100 * (d.pnl > 0).mean():.0f}%, total {d.pnl.sum():+.2f} USDT\n", d.tail(10).to_string(index=False))
    return a, b


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--mode", choices=["paper", "testnet"], default="paper")
    a.add_argument("--strategy", choices=["semua", *NAMES], default=None, help="default: semua di paper, trend di testnet")
    a.add_argument("--capital", type=float, default=5000, help="modal awal USDT per strategi, dibagi rata 5 koin (hanya saat pertama kali)")
    a.add_argument("--once", action="store_true")
    a.add_argument("--status", action="store_true")
    a.add_argument("--resume", action="store_true", help="izinkan entry lagi setelah penahanan karena penurunan modal")
    a = a.parse_args()
    if a.mode == "testnet" and a.strategy not in (None, "trend"):
        sys.exit("Mode testnet hanya mendukung strategi trend: dua strategi di satu akun akan saling mengubah posisi.")
    strats = [a.strategy] if a.strategy in NAMES else ["trend"] if a.mode == "testnet" else list(NAMES)
    if a.status:
        tot = [status(a.mode, s) for s in strats]
        if len(tot) > 1 and all(t[1] for t in tot):
            x, y = (sum(t[i] for t in tot) for i in (0, 1))
            print(f"\nGABUNGAN {x:.2f} USDT ({100 * (x / y - 1):+.2f}%)")
        return
    DIR.mkdir(exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    for h in (logging.StreamHandler(sys.stdout), RotatingFileHandler(DIR / f"{a.mode}.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")):
        h.setFormatter(fmt)
        log.addHandler(h)
    log.setLevel(logging.INFO)
    lock = socket.socket()  # cegah dua bot dengan mode sama berjalan bersamaan
    try:
        lock.bind(("127.0.0.1", 47811 if a.mode == "paper" else 47812))
    except OSError:
        sys.exit(f"Bot mode {a.mode} sudah berjalan.")
    if (env := HERE / ".env").exists():
        for line in env.read_text(encoding="utf-8-sig").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip("\"'"))
    bots = [Bot(a.mode, a.capital, s) for s in strats]
    if a.resume:
        for b in bots:
            b.s["halt"], b.s["peak"] = False, sum(equity(c) for c in b.s["coins"].values())
    log.info("Bot mulai, mode %s, strategi %s, koin %s", a.mode, " dan ".join(NAMES[s] for s in strats), ", ".join(SYMBOLS))
    if a.once:
        prefetch(bots)
        for b in bots:
            b.cycle()
            b.summary()
        return
    try:
        run(bots)
    except KeyboardInterrupt:
        for b in bots:
            b.save()
        log.info("Bot dihentikan. Posisi dan modal tersimpan.")


if __name__ == "__main__":
    main()
