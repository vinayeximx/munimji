"""Scanner. `daily`: swing / next-session setups from daily charts, each with
that stock's own 5-year track record for the same setup. `orb` / `pdhl`:
intraday breakouts as of now (or a replayed moment via NSE_NOW)."""

import datetime

from . import core, data, ind, live, setups
from .core import num, pct, NSEError

# ---------------------------------------------------------------- daily setups


def _daily_signals(bars, i, e20, e50, e200, r14, r2, a14, avgv):
    """Setups that fire on the close of bar i. Returns [(name, side)]."""
    b, out = bars[i], []
    if None in (e20[i], e50[i], e200[i], r14[i], r2[i], a14[i], avgv[i]) or i < 21:
        return out
    prev20 = bars[i - 20:i]
    vr = b.v / avgv[i] if avgv[i] else 0
    if b.c > max(x.h for x in prev20) and vr >= 1.5 and b.c > e50[i]:
        out.append(("breakout", "long"))
    if b.c < min(x.l for x in prev20) and vr >= 1.5 and b.c < e50[i]:
        out.append(("breakdown", "short"))
    if b.c > e50[i] > e200[i] and b.l <= e20[i] * 1.005 and b.c > e20[i] and 40 <= r14[i] <= 60:
        out.append(("pullback", "long"))
    if b.c < e50[i] < e200[i] and b.h >= e20[i] * 0.995 and b.c < e20[i] and 40 <= r14[i] <= 60:
        out.append(("rally-fade", "short"))
    if r2[i] < 10 and b.c > e200[i]:
        out.append(("oversold", "long"))
    if r2[i] > 90 and b.c < e200[i]:
        out.append(("overbought", "short"))
    rng7 = [x.h - x.l for x in bars[i - 6:i + 1]]
    if (b.h - b.l) == min(rng7) and b.h < bars[i - 1].h and b.l > bars[i - 1].l:
        out.append(("nr7-inside", "long" if b.c > e50[i] else "short"))
    return out


def _indicators(bars):
    closes = [b.c for b in bars]
    vols = [b.v for b in bars]
    avg = ind.sma(vols, 20)
    avgv = [None] + avg[:-1]          # average of the 20 sessions before, not including today
    return (ind.ema(closes, 20), ind.ema(closes, 50), ind.ema(closes, 200),
            ind.rsi(closes, 14), ind.rsi(closes, 2), ind.atr(bars, 14), avgv)


def _evidence(bars, setup, side, ind_cache, hold=10, r_mult=2.0):
    """Every past time this setup fired on this stock: enter next open, stop 1 ATR,
    target 2 ATR, out after `hold` sessions. Same-day touch of both = stop."""
    e20, e50, e200, r14, r2, a14, avgv = ind_cache
    sgn = 1 if side == "long" else -1
    res, i, n = [], 0, len(bars)
    while i + hold < n:
        if (setup, side) not in _daily_signals(bars, i, e20, e50, e200, r14, r2, a14, avgv) or not a14[i]:
            i += 1
            continue
        entry, risk = bars[i + 1].o, a14[i]
        stop, tgt = entry - sgn * risk, entry + sgn * r_mult * risk
        out_r, j = None, i + 1
        for j in range(i + 1, i + hold + 1):
            b = bars[j]
            if (b.l <= stop) if side == "long" else (b.h >= stop):
                gapped = (b.o <= stop) if side == "long" else (b.o >= stop)
                out_r = sgn * ((b.o if gapped else stop) - entry) / risk
                break
            if (b.h >= tgt) if side == "long" else (b.l <= tgt):
                out_r = r_mult
                break
        if out_r is None:
            out_r = sgn * (bars[j].c - entry) / risk
        res.append(out_r)
        i = j + 1                       # one trade at a time, no overlap
    return res


def _universe(args, default):
    if args.symbols:
        return [data.clean_symbol(s) for s in args.symbols.split(",") if s.strip()]
    return [m["symbol"] for m in data.index_members(args.index or default)]


def _results_soon(days=2):
    try:
        ev = data.events(core.today_ist(), core.today_ist() + datetime.timedelta(days=days + 2))
    except NSEError:
        return None
    out = {}
    for e in ev:
        if "result" in e["purpose"].lower() or "result" in e["desc"].lower():
            out.setdefault(e["symbol"], e["date"])
    return out


def _market_context():
    try:
        _, nb = data.daily("NIFTY", "1y")
    except NSEError:
        return None
    c = [b.c for b in nb]
    e20, e50 = ind.ema(c, 20), ind.ema(c, 50)
    trend = "UP" if c[-1] > e20[-1] > e50[-1] else "DOWN" if c[-1] < e20[-1] < e50[-1] else "SIDEWAYS"
    return "Nifty 50 %s (%s today), trend %s: close %s 20-EMA %s 50-EMA %s" % (
        num(c[-1]), pct((c[-1] / c[-2] - 1) * 100), trend, num(c[-1]), num(e20[-1]), num(e50[-1]))


def daily_rows(syms, cfg, want="both"):
    """Daily setups for the given symbols. Returns {rows, errs, ctx, as_of}."""
    now = core.now_ist()
    phase, _ = core.market_phase(now)
    got, errs = data.many(lambda s: data.daily(s, "5y")[1], syms)
    soon = _results_soon(cfg.get("block_results_days", 1) + 1)
    ctx = _market_context()
    rows = []
    for sym, bars in got.items():
        if bars and bars[-1].t.date() == now.date() and phase in ("open", "pre-open"):
            bars = bars[:-1]               # today's bar is still forming
        if len(bars) < 230:
            continue
        b = bars[-1]
        turnover = ind.mean([x.c * x.v for x in bars[-20:]]) / 1e7
        if b.c < cfg["min_price"] or turnover < cfg["min_turnover_cr"]:
            continue
        ic = _indicators(bars)
        sig = _daily_signals(bars, len(bars) - 1, *ic)
        for name, side in sig:
            if want != "both" and side != want:
                continue
            ev = _evidence(bars[:-1], name, side, tuple(x[:-1] for x in ic))
            wins = sum(1 for r in ev if r >= 1.99)
            exp = ind.mean(ev)
            rows.append({"symbol": sym, "setup": name, "side": side, "close": b.c,
                         "chg": (b.c / bars[-2].c - 1) * 100, "rsi": ic[3][-1],
                         "atr_pct": ic[5][-1] / b.c * 100, "vol_x": b.v / ic[6][-1] if ic[6][-1] else None,
                         "turnover_cr": turnover, "n": len(ev),
                         "win_pct": 100.0 * wins / len(ev) if ev else None, "exp_r": exp,
                         "results": soon.get(sym).isoformat() if soon and sym in soon else None,
                         "as_of": b.t.date().isoformat()})
    rows.sort(key=lambda r: (r["n"] >= 10 and r["exp_r"] is not None, r["exp_r"] or -9, r["vol_x"] or 0),
              reverse=True)
    return {"rows": rows, "errs": errs, "ctx": ctx, "as_of": rows[0]["as_of"] if rows else "-",
            "scanned": len(syms)}


def run_daily(args, cfg):
    syms = _universe(args, "nifty200")
    print("Scanning %d stocks on daily charts (5 years each)..." % len(syms))
    res = daily_rows(syms, cfg, args.side or "both")
    rows, errs, ctx, as_of = res["rows"], res["errs"], res["ctx"], res["as_of"]
    print(core.hr("Daily setups, close of %s" % as_of))
    if ctx:
        print(ctx)
    print("History test per stock (5y): enter next open, stop 1 ATR, target 2 ATR, max 10 sessions.")
    print("Breakeven win rate at 2:1 is ~33% before charges. 'n' = past signals on this stock.\n")
    print("%-12s %-11s %-5s %9s %7s %5s %5s %5s %4s %5s %6s  %s" % (
        "symbol", "setup", "side", "close", "chg", "rsi", "atr%", "volx", "n", "win%", "exp R", "note"))
    for r in rows[:args.top]:
        note = []
        if r["results"]:
            note.append("RESULTS %s" % r["results"])
        if r["n"] < 10:
            note.append("few samples")
        print("%-12s %-11s %-5s %9s %6.1f%% %5.0f %5.1f %5s %4d %5s %6s  %s" % (
            r["symbol"], r["setup"], r["side"], num(r["close"]), r["chg"], r["rsi"] or 0, r["atr_pct"],
            num(r["vol_x"], 1), r["n"], num(r["win_pct"], 0), num(r["exp_r"], 2), ", ".join(note)))
    if not rows:
        print("No setups today in this universe. That is a valid answer: no trade is a position.")
    if errs:
        print("\n%d symbols failed to load: %s" % (len(errs), ", ".join(sorted(errs)[:8])))
    print("\nNext: python -m nse analyze SYMBOL, then python -m nse news SYMBOL")
    if args.write:
        core.write_json(core.trader_path("scan.json"), {"mode": "daily", "as_of": as_of, "rows": rows})
        print("Saved trader/scan.json")


# ---------------------------------------------------------------- intraday


def _nifty_line(now):
    """Index context. Yahoo reports no volume for indices, so no VWAP here."""
    try:
        n = live.load("NIFTY", now)
        lv = setups.opening_range(n.bars, n.day_open)
        p = n.bars[-1].c
        if not n.live and not core.is_replay():
            # after the close, show NSE's official close (the last 30 minutes' average),
            # not the 15:10 bar
            p = next((b.c for b in n.daily if b.t.date() == n.day), p)
        pc = n.prev_day.c if n.prev_day else None
        where = ("above its opening range: tailwind for longs" if p > lv["hi"] else
                 "below its opening range: tailwind for shorts" if p < lv["lo"] else
                 "inside its opening range: no market help")
        return "Nifty 50 %s (%s) | range %s-%s | %s" % (
            num(p), pct((p / pc - 1) * 100) if pc else "-", num(lv["lo"]), num(lv["hi"]), where)
    except Exception as e:
        return "Nifty 50 context unavailable (%s)" % e


def intraday_rows(syms, cfg, mode="orb", side=None, min_rvol=1.0):
    """Intraday breakouts as of now. Returns {rows, near, errs, day, last_t, label, nifty}."""
    now = core.now_ist()
    sides = ["long", "short"] if (side or ("both" if cfg["allow_short"] else "long")) == "both" \
        else [side or "long"]
    last_entry = core.parse_hhmm(cfg["entry_window"][1])
    got, errs = data.many(lambda s: live.load(s, now), syms)
    days = sorted(set(s.day for s in got.values()))
    if not days:
        raise NSEError("no intraday data loaded")
    day = days[-1]
    soon = _results_soon(1)
    rows, near = [], []
    for sym, ss in got.items():
        if ss.day != day or len(ss.bars) < 4:
            continue
        lv = setups.levels(mode, ss.bars, ss.day_open, ss.prev_day)
        if not lv:
            continue
        price = ss.bars[-1].c
        for side in sides:
            trig = setups.find_trigger(ss.bars, lv, side, last_entry, True, ss.history, min_rvol)
            if trig:
                i, tb, vw = trig
                rv = setups.rel_volume(tb, ss.history)
                lvl = lv["hi"] if side == "long" else lv["lo"]
                rows.append({"symbol": sym, "side": side, "trigger": tb.t.strftime("%H:%M"),
                             "entry": tb.c, "level": lvl, "over_pct": (tb.c / lvl - 1) * 100,
                             "rvol": rv, "now": price, "since_pct": (price / tb.c - 1) * 100,
                             "range_pct": (lv["hi"] - lv["lo"]) / lv["mid"] * 100,
                             "results": bool(soon and sym in soon)})
            else:
                lvl = lv["hi"] if side == "long" else lv["lo"]
                gap = (lvl - price) / price * 100 if side == "long" else (price - lvl) / price * 100
                if 0 <= gap <= 0.3:
                    near.append((sym, side, lvl, price, gap))
    rows.sort(key=lambda r: (r["rvol"] or 0), reverse=True)
    last_t = max(s.bars[-1].t for s in got.values() if s.bars and s.day == day).strftime("%H:%M")
    return {"rows": rows, "near": [{"symbol": s, "side": sd, "level": l, "price": p, "gap_pct": g}
                                   for s, sd, l, p, g in sorted(near, key=lambda x: x[4])],
            "errs": errs, "day": day.isoformat(), "last_t": last_t, "label": core.mode_label(day, now),
            "nifty": _nifty_line(now), "scanned": len(got)}


def run_intraday(args, cfg):
    syms = _universe(args, "nifty100")
    print("Scanning %d stocks, %s setup, 5-minute bars..." % (len(syms), args.mode))
    res = intraday_rows(syms, cfg, args.mode, args.side, args.min_rvol)
    rows, errs = res["rows"], res["errs"]
    near = [(x["symbol"], x["side"], x["level"], x["price"], x["gap_pct"]) for x in res["near"]]
    as_of = "%s %s" % (res["day"], res["last_t"])
    print(core.hr("%s breakouts, %s, bars to %s (%s)" % (args.mode.upper(), res["day"], res["last_t"],
                                                          res["label"])))
    print(res["nifty"])
    print("Trigger = first completed 5-min close beyond the level and VWAP. rvol = that bar's")
    print("volume vs the same time of day over the last 20 sessions (>1.5 is strong).\n")
    print("%-12s %-5s %7s %9s %9s %6s %5s %9s %7s  %s" % (
        "symbol", "side", "trigger", "level", "entry", "over", "rvol", "now", "since", "note"))
    for r in rows[:args.top]:
        print("%-12s %-5s %7s %9s %9s %5.2f%% %5s %9s %6.2f%%  %s" % (
            r["symbol"], r["side"], r["trigger"], num(r["level"]), num(r["entry"]), r["over_pct"],
            num(r["rvol"], 1), num(r["now"]), r["since_pct"], "RESULTS SOON" if r["results"] else ""))
    if not rows:
        print("Nothing triggered.")
    if near:
        print("\nWithin 0.3% of the level, not triggered yet: " + ", ".join(
            "%s %s@%s" % (s, sd, num(l)) for s, sd, l, _, _ in sorted(near, key=lambda x: x[4])[:10]))
    if errs:
        print("\n%d symbols failed: %s" % (len(errs), ", ".join(sorted(errs)[:8])))
    print("\n%d of %d stocks triggered. Next: python -m nse entry check SYMBOL --setup %s" % (
        len(rows), res["scanned"], args.mode))
    if args.write:
        core.write_json(core.trader_path("scan.json"), {"mode": args.mode, "as_of": as_of, "rows": rows})
        print("Saved trader/scan.json")


def run(args):
    cfg = core.load_config()
    if args.mode == "daily":
        run_daily(args, cfg)
    else:
        run_intraday(args, cfg)
