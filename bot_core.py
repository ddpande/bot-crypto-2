"""Logika bot per koin. Tidak tahu soal internet atau waktu nyata, sehingga bisa diuji melawan backtest."""
from dataclasses import dataclass

H4 = 4 * 3600_000
STALE = 15 * 60_000  # sinyal lebih tua dari ini tidak dipakai untuk masuk


@dataclass
class Settings:
    risk: float = 0.01      # risiko per trade dari modal koin
    max_lev: float = 3.0
    max_risk: float = 0.05  # posisi di bawah minimum bursa dinaikkan ke minimum selama risikonya <= ini (dari modal koin)
    fee: float = 0.0005
    stop_atr: float = 3.0
    trail: bool = True
    target: float = 0.0     # target profit dalam kelipatan risiko; 0 = tanpa target
    bar: int = H4           # jarak antar sinyal
    stale: int = STALE
    halt_dd: float = 0.10   # tahan entry baru bila modal strategi turun sebesar ini dari puncaknya


TREND = Settings()
EMA5M = Settings(stop_atr=2.5, trail=False, target=3.0, bar=5 * 60_000, stale=5 * 60_000, halt_dd=0.15)


def new_state(cash, now):
    return {"cash": cash, "start": cash, "pos": 0, "qty": 0.0, "entry": 0.0, "stop": 0.0, "best": 0.0, "cost": 0.0, "funding": 0.0,
            "t_in": 0, "stop_id": None, "pending": None, "sync": False, "last": now, "price": 0.0}


def equity(st):
    return st["cash"] + (st["pos"] * st["qty"] * (st["price"] - st["entry"]) if st["pos"] else 0.0)


def _book(sym, st, t, px, why, cfg, on_trade):
    fee = st["qty"] * px * cfg.fee
    gross = st["pos"] * st["qty"] * (px - st["entry"])
    st["cash"] += gross - fee
    tr = {"simbol": sym, "masuk": st["t_in"], "keluar": t, "arah": st["pos"], "harga_masuk": st["entry"], "harga_keluar": px, "qty": st["qty"],
          "pnl": gross - fee - st["cost"] + st["funding"], "biaya": fee + st["cost"], "funding": st["funding"], "alasan": why}
    st.update(pos=0, qty=0.0, stop_id=None)
    on_trade(tr)


def step(sym, st, c, rate, sig, live, broker, cfg=Settings(), allow_entry=True, on_trade=lambda t: None, log=lambda m: None):
    """Proses satu candle kecil yang sudah tutup: c = (t_open, t_close, open, high, low, close).
    sig = sinyal strategi yang tutup bersamaan dengan c (atau susulan setelah bot sempat mati), selain itu None."""
    t, t_end, o, h, l, cl = c
    if st["pos"] and rate:
        x = -st["pos"] * st["qty"] * o * rate
        st["cash"] += x
        st["funding"] += x

    if live and st["pending"]:
        p, st["pending"] = st["pending"], None
        if st["pos"] and (p["xlong"] if st["pos"] > 0 else p["xshort"]):
            _book(sym, st, t, broker.close(sym, st, o), "sinyal", cfg, on_trade)
        side = int(p["long"]) - int(p["short"])
        if side and not st["pos"] and st["cash"] > 0:
            if not allow_entry:
                log(f"{sym}: sinyal masuk dilewati, bot sedang menahan entry baru")
            elif t - p["t"] > cfg.stale:
                log(f"{sym}: sinyal masuk dilewati, sudah terlambat")
            else:
                _enter(sym, st, t, o, side, p["atr"] * cfg.stop_atr, broker, cfg, on_trade, log)

    if st["pos"]:
        px = broker.stop_hit(sym, st, c)
        if px is not None:
            _book(sym, st, t, px, "stop", cfg, on_trade)
    if st["pos"] and cfg.target:  # bila stop dan target tersentuh di candle yang sama, dihitung sebagai stop
        px = broker.target_hit(st, c)
        if px is not None:
            _book(sym, st, t, px, "target", cfg, on_trade)
    if st["pos"]:
        st["best"] = max(st["best"], h) if st["pos"] > 0 else min(st["best"], l)

    if sig:
        st["sync"] = False
        if st["pos"] and cfg.trail:
            ns = st["best"] - st["pos"] * cfg.stop_atr * sig["atr"]
            if (ns - st["stop"]) * st["pos"] > 0:
                st["stop"] = ns
                px = broker.set_stop(sym, st)
                if px is not None:
                    _book(sym, st, t_end, px, "stop", cfg, on_trade)
        st["pending"] = {**sig, "t": t_end}
    elif t_end % cfg.bar == 0:
        st["sync"] = True  # sinyal terlewat saat bot mati; disusulkan begitu live lagi
    st["price"], st["last"] = cl, t_end


def _enter(sym, st, t, ref, side, dist, broker, cfg, on_trade, log):
    est = broker.estimate(sym, side, ref)
    qty = broker.round_qty(sym, min(st["cash"] * cfg.risk / dist, st["cash"] * cfg.max_lev / est), est)
    if not qty:  # naikkan ke order minimum bila risiko dan leverage masih dalam batas
        m = broker.min_qty(sym, est)
        if m * dist <= st["cash"] * cfg.max_risk and m * est <= st["cash"] * cfg.max_lev:
            qty = m
            log(f"{sym}: posisi dinaikkan ke minimum bursa, risiko {100 * m * dist / st['cash']:.1f}% modal koin")
    if not qty:
        log(f"{sym}: sinyal masuk dilewati, ukuran posisi di bawah minimum bursa")
        return
    px, qty = broker.open(sym, side, qty, ref)
    cost = qty * px * cfg.fee
    st["cash"] -= cost
    st.update(pos=side, qty=qty, entry=px, stop=px - side * dist, best=px, cost=cost, funding=0.0, t_in=t, stop_id=None,
              goal=px + side * dist * cfg.target if cfg.target else 0.0)
    log(f"{sym}: MASUK {'LONG' if side > 0 else 'SHORT'} {qty:g} @ {px:g}, stop {st['stop']:g}" + (f", target {st['goal']:g}" if cfg.target else ""))
    out = broker.set_stop(sym, st)
    if out is not None:  # stop tidak bisa dipasang, posisi sudah ditutup broker
        _book(sym, st, t, out, "stop gagal", cfg, on_trade)
